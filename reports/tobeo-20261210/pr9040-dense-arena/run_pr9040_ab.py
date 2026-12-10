#!/usr/bin/env python3
"""Independent Windows 11 sm_120 (RTX 5060 Ti 16 GB) verification for PR #9040 (STRATA_NATIVE_DENSE_ARENA)."""

import argparse
import datetime
import hashlib
import json
import os
import re
import statistics
import subprocess
import time
import urllib.request
from pathlib import Path

REPO = Path(r"E:\Coder\LLM\Strata")
TERMINAL = REPO / "terminal"
PYTHON = REPO / ".venv" / "Scripts" / "python.exe"
CUDA_BIN_X64 = REPO / "build-native-baseline" / "toolchains" / "cuda-13.2.0" / "bin" / "x64"
CUDA_BIN = REPO / "build-native-baseline" / "toolchains" / "cuda-13.2.0" / "bin"

STOCK_DIR = REPO / "build-native-baseline" / "build-q4lite-3c18849d1-cuda132-sm120"
PR_DIR = REPO / "build-native-baseline" / "build-pr9040-17d22434-cuda132-sm120"

PREP = Path(r"D:\Models\Qwen\Qwen4-35B-A3B-UD-IQ3_XXS-GGUF\strata-prepared")
PACK = PREP / "pack-trunk40"
TRUNK = PREP / "trunk40.gguf"
PLE = Path(r"D:\Models\Qwen\Qwen4-35B-A3B-UD-IQ3_XXS-GGUF\UD-IQ3_XXS\Qwen4-35B-A3B-UD-IQ3_XXS-00002-of-00002.gguf")
DFLASH2_PACK = PREP / "dflash2" / "qwen4-35b-a3b-dflash2.q4_0-selq4.pack"
PROFILE = TERMINAL / "data" / "qwen4_strp_ranks.bin"
DRAFT_VOCAB = TERMINAL / "data" / "draft_vocab.bin"
MODEL_NAME = "qwen4-35b-a3b-ud-iq3_xxs"
OUT_ROOT = REPO / "reports" / "tobeo-20261210" / "pr9040-dense-arena"

PROMPTS = [
    (
        "code",
        "Write a concise Python implementation of a thread-safe LRU cache using collections.OrderedDict and briefly explain its time complexity.",
    ),
    (
        "prose",
        "Explain clearly how PCIe DMA, page-locked host memory, and GPU expert caching interact when serving a sparse MoE language model on a 16 GB GPU with 128 GB of system RAM.",
    ),
    (
        "json",
        "Output a JSON object containing a schema and 5 realistic task entries for a distributed GPU job scheduler with fields id, priority, vram_mib, status, and retries.",
    ),
]


def check_preflight():
    for dll in ("cublas64_13.dll", "cublasLt64_13.dll", "cudart64_13.dll"):
        if not (CUDA_BIN_X64 / dll).is_file():
            raise RuntimeError(f"Missing CUDA DLL: {dll}")
    for d in (STOCK_DIR, PR_DIR):
        if not (d / "strata.exe").is_file():
            raise RuntimeError(f"Missing engine binary: {d / 'strata.exe'}")


def query_gpu():
    return subprocess.check_output(
        ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,memory.free", "--format=csv,noheader"],
        text=True,
    ).strip()


def kill_tree(proc):
    if proc is None:
        return
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    except Exception:
        pass
    try:
        proc.wait(timeout=10)
    except Exception:
        pass


def http_json(url, payload=None, timeout=300):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_instance(inst_dir: Path, label: str, engine_dir: Path, extra_env: dict, port: int, prompts: list):
    inst_dir.mkdir(parents=True, exist_ok=True)
    engine_log = inst_dir / "engine.log"
    srv_out = inst_dir / "server.stdout.log"
    srv_err = inst_dir / "server.stderr.log"
    cfg_path = inst_dir / "server.json"

    engine_args = [
        "--pack", str(PACK),
        "--native", str(TRUNK),
        "--native-dense-gguf", str(TRUNK),
        "--ple-gguf", str(PLE),
        "--ple-io", "direct",
        "--expert-profile", str(PROFILE),
        "--expert-cache", "auto",
        "--prefill", "4096",
        "--max-context", "131072",
        "--kv", "int8",
        "--kv-resident", "32768",
        "--vram-reserve-mib", "1280",
        "--prompt-cache", "0",
        "--conversation-cache-mib", "0",
        "--draft", "dflash2",
        "--draft-model", str(DFLASH2_PACK),
        "--draft-tap", "block-input",
        "--draft-fallback", "none",
        "--mtp-draft-vocab", str(DRAFT_VOCAB),
        "--spec", "6",
        "--draft-conf", "0.35",
    ]
    cfg = {
        "exe": str(engine_dir / "strata.exe"),
        "args": engine_args,
        "cwd": str(engine_dir),
        "tokenizer": str(PACK / "tokenizer"),
        "model_name": MODEL_NAME,
        "arch": "qwen4exp_q4_lite",
        "log": str(engine_log),
        "host": "127.0.0.1",
        "port": port,
        "drafting": "manual",
        "backend": "cuda",
        "gpu": 0,
        "open_browser": False,
    }
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    env = os.environ.copy()
    env["PATH"] = f"{engine_dir};{CUDA_BIN_X64};{CUDA_BIN};{env.get('PATH', '')}"
    env["PYTHONUTF8"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    for k in list(env.keys()):
        if k.startswith("STRATA_"):
            env.pop(k, None)
    env.update(extra_env)

    cmd = [str(PYTHON), "-u", "-m", "serve.server", "--engine", "strata", "--config", str(cfg_path), "--port", str(port), "--no-api-key"]
    f_out = open(srv_out, "w", encoding="utf-8")
    f_err = open(srv_err, "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=str(TERMINAL), env=env, stdout=f_out, stderr=f_err)

    base = f"http://127.0.0.1:{port}"
    res = {
        "label": label,
        "engine_dir": str(engine_dir),
        "env": extra_env,
        "gpu_after_load": None,
        "slots": None,
        "vram_free_loaded_mib": None,
        "dense_lines": [],
        "runs": [],
    }
    try:
        deadline = time.time() + 240
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"{label} exited rc={proc.returncode}\n{engine_log.read_text(encoding='utf-8', errors='replace')[-1500:] if engine_log.is_file() else ''}")
            try:
                h = http_json(f"{base}/health", timeout=5)
                if h.get("status") == "ok" or h.get("ok") is True:
                    break
            except Exception:
                pass
            time.sleep(2)
        else:
            raise RuntimeError(f"{label} timed out waiting for /health")

        res["gpu_after_load"] = query_gpu()
        if engine_log.is_file():
            for ln in engine_log.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.search(r"expert cache (\d+) slots", ln)
                if m:
                    res["slots"] = int(m.group(1))
                m2 = re.search(r"(\d+) MiB of VRAM free with everything loaded", ln)
                if m2:
                    res["vram_free_loaded_mib"] = int(m2.group(1))
                if any(k in ln.lower() for k in ("native dense", "dense_arena", "dense arena", "slab", "expert cache ", "vram free")):
                    res["dense_lines"].append(ln)

        # Warm-up 1 short request
        http_json(
            f"{base}/v1/chat/completions",
            payload={
                "model": MODEL_NAME,
                "messages": [{"role": "user", "content": "Say READY."}],
                "max_tokens": 16,
                "temperature": 0,
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=120,
        )

        for pkey, ptext in prompts:
            t0 = time.perf_counter()
            resp = http_json(
                f"{base}/v1/chat/completions",
                payload={
                    "model": MODEL_NAME,
                    "messages": [{"role": "user", "content": ptext}],
                    "max_tokens": 256,
                    "temperature": 0,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
                timeout=240,
            )
            wall_s = time.perf_counter() - t0
            msg = resp["choices"][0]["message"].get("content", "")
            timings = resp.get("timings") or {}
            usage = resp.get("usage") or {}
            sha = hashlib.sha256(msg.encode("utf-8")).hexdigest()[:16]
            rec = {
                "prompt": pkey,
                "wall_s": round(wall_s, 3),
                "prompt_n": timings.get("prompt_n") or usage.get("prompt_tokens"),
                "cache_n": timings.get("cache_n", 0),
                "predicted_n": timings.get("predicted_n") or usage.get("completion_tokens"),
                "prompt_per_second": timings.get("prompt_per_second"),
                "predicted_per_second": timings.get("predicted_per_second"),
                "draft_accepted": timings.get("draft_accepted"),
                "draft_total": timings.get("draft_total"),
                "sha16": sha,
            }
            res["runs"].append(rec)
    finally:
        kill_tree(proc)
        f_out.close()
        f_err.close()
        time.sleep(2)
    return res


def main():
    check_preflight()
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    sweep_dir = OUT_ROOT / f"sweep-{ts}"
    sweep_dir.mkdir(parents=True, exist_ok=True)

    # 1. Unset invariance check: stock 3c18849d1 vs PR #9040 17d22434 (unset)
    print("=== Step 1: Unset invariance check (stock vs PR #9040 unset) ===", flush=True)
    stock_inv = run_instance(sweep_dir / "inv_stock", "stock_unset", STOCK_DIR, {}, 18200, [PROMPTS[0]])
    pr_inv = run_instance(sweep_dir / "inv_pr_unset", "pr9040_unset", PR_DIR, {}, 18201, [PROMPTS[0]])
    inv_match = stock_inv["runs"][0]["sha16"] == pr_inv["runs"][0]["sha16"]
    print(f"Invariance SHA match={inv_match} stock={stock_inv['runs'][0]['sha16']} pr={pr_inv['runs'][0]['sha16']} slots={stock_inv['slots']} vs {pr_inv['slots']}", flush=True)

    # 2. Interleaved ABBA (off, on, on, off)
    print("=== Step 2: Interleaved ABBA (STRATA_NATIVE_DENSE_ARENA=0 vs 1) ===", flush=True)
    order = [
        ("ab_01_off", {"STRATA_NATIVE_DENSE_ARENA": "0"}),
        ("ab_02_on", {"STRATA_NATIVE_DENSE_ARENA": "1"}),
        ("ab_03_on", {"STRATA_NATIVE_DENSE_ARENA": "1"}),
        ("ab_04_off", {"STRATA_NATIVE_DENSE_ARENA": "0"}),
    ]
    abba = []
    for i, (lbl, env) in enumerate(order):
        print(f"--- Running {lbl} env={env} ---", flush=True)
        r = run_instance(sweep_dir / lbl, lbl, PR_DIR, env, 18210 + i, PROMPTS)
        toks = [x["predicted_per_second"] for x in r["runs"] if x["predicted_per_second"]]
        mean_tps = statistics.mean(toks) if toks else 0.0
        print(f"  slots={r['slots']} free_mib={r['vram_free_loaded_mib']} mean_decode={mean_tps:.2f} tok/s", flush=True)
        for ln in r["dense_lines"]:
            if any(k in ln.lower() for k in ("native dense", "dense_arena", "dense arena", "slab")):
                print("  ", ln, flush=True)
        abba.append(r)

    summary = {
        "timestamp": ts,
        "invariance": {
            "sha_match": inv_match,
            "stock": stock_inv,
            "pr_unset": pr_inv,
        },
        "abba": abba,
    }
    (sweep_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (OUT_ROOT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved summary to {OUT_ROOT / 'summary.json'}", flush=True)


if __name__ == "__main__":
    main()
