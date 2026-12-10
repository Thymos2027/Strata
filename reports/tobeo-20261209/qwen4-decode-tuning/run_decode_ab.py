#!/usr/bin/env python3
"""Controlled decode tuning A/B for Qwen4-35B-A3B-UD-IQ3_XXS on RTX 5060 Ti 16 GB (strata 0.1.78)."""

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
ENGINE_DIR = REPO / "build-native-baseline" / "build-q4lite-3c18849d1-cuda132-sm120"
ENGINE_EXE = ENGINE_DIR / "strata.exe"

PREP = Path(r"D:\Models\Qwen\Qwen4-35B-A3B-UD-IQ3_XXS-GGUF\strata-prepared")
PACK = PREP / "pack-trunk40"
TRUNK = PREP / "trunk40.gguf"
PLE = Path(r"D:\Models\Qwen\Qwen4-35B-A3B-UD-IQ3_XXS-GGUF\UD-IQ3_XXS\Qwen4-35B-A3B-UD-IQ3_XXS-00002-of-00002.gguf")
MTP = PREP / "mtp-rt-blk40"
DFLASH2_PACK = PREP / "dflash2" / "qwen4-35b-a3b-dflash2.q4_0-selq4.pack"
PROFILE = TERMINAL / "data" / "qwen4_strp_ranks.bin"
DRAFT_VOCAB = TERMINAL / "data" / "draft_vocab.bin"
MODEL_NAME = "qwen4-35b-a3b-ud-iq3_xxs"

OUT_ROOT = REPO / "reports" / "tobeo-20261209" / "qwen4-decode-tuning"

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


def build_arms():
    return {
        "mtp_base": {
            "vram_reserve": 1536,
            "extra_args": ["--mtp", str(MTP), "--spec", "3", "--spec-min-p", "0.5"],
            "env": {},
        },
        "mtp_lowres": {
            "vram_reserve": 512,
            "extra_args": ["--mtp", str(MTP), "--mtp-draft-vocab", str(DRAFT_VOCAB), "--spec", "3", "--spec-min-p", "0.5"],
            "env": {},
        },
        "mtp_tuned": {
            "vram_reserve": 512,
            "extra_args": [
                "--mtp", str(MTP),
                "--mtp-draft-vocab", str(DRAFT_VOCAB),
                "--spec", "4",
                "--spec-min-p", "0.45",
                "--pcie-frac", "0.50",
                "--pool-affinity", "p-cores",
            ],
            "env": {"STRATA_ADAPT_OVERLAP": "1"},
        },
        "mtp_tuned_cost": {
            "vram_reserve": 512,
            "extra_args": [
                "--mtp", str(MTP),
                "--mtp-draft-vocab", str(DRAFT_VOCAB),
                "--spec", "4",
                "--spec-min-p", "0.45",
                "--pcie-frac", "0.50",
                "--pool-affinity", "p-cores",
            ],
            "env": {"STRATA_ADAPT_OVERLAP": "1", "STRATA_SPEC_COST": "1"},
        },
        "df2_c035": {
            "vram_reserve": 512,
            "extra_args": [
                "--draft", "dflash2",
                "--draft-model", str(DFLASH2_PACK),
                "--draft-tap", "block-input",
                "--draft-fallback", "none",
                "--mtp-draft-vocab", str(DRAFT_VOCAB),
                "--spec", "6",
                "--draft-conf", "0.35",
            ],
            "env": {},
        },
        "df2_c050": {
            "vram_reserve": 512,
            "extra_args": [
                "--draft", "dflash2",
                "--draft-model", str(DFLASH2_PACK),
                "--draft-tap", "block-input",
                "--draft-fallback", "none",
                "--mtp-draft-vocab", str(DRAFT_VOCAB),
                "--spec", "6",
                "--draft-conf", "0.5",
            ],
            "env": {},
        },
        "df2_c035_tuned": {
            "vram_reserve": 512,
            "extra_args": [
                "--draft", "dflash2",
                "--draft-model", str(DFLASH2_PACK),
                "--draft-tap", "block-input",
                "--draft-fallback", "none",
                "--mtp-draft-vocab", str(DRAFT_VOCAB),
                "--spec", "6",
                "--draft-conf", "0.35",
                "--pcie-frac", "0.50",
                "--pool-affinity", "p-cores",
            ],
            "env": {"STRATA_ADAPT_OVERLAP": "1"},
        },
        "df2_c050_tuned": {
            "vram_reserve": 512,
            "extra_args": [
                "--draft", "dflash2",
                "--draft-model", str(DFLASH2_PACK),
                "--draft-tap", "block-input",
                "--draft-fallback", "none",
                "--mtp-draft-vocab", str(DRAFT_VOCAB),
                "--spec", "6",
                "--draft-conf", "0.5",
                "--pcie-frac", "0.50",
                "--pool-affinity", "p-cores",
            ],
            "env": {"STRATA_ADAPT_OVERLAP": "1"},
        },
    }


def check_preflight(arms_to_run):
    for dll in ("cublas64_13.dll", "cublasLt64_13.dll", "cudart64_13.dll"):
        if not (CUDA_BIN_X64 / dll).is_file():
            raise RuntimeError(f"Missing CUDA DLL: {dll}")
    if not ENGINE_EXE.is_file():
        raise RuntimeError(f"Missing engine: {ENGINE_EXE}")
    if any(a.startswith("df2_") for a in arms_to_run) and not DFLASH2_PACK.is_file():
        raise RuntimeError(f"Missing DFlash2 pack: {DFLASH2_PACK}")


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


def run_arm(arm_dir: Path, arm_name: str, spec: dict, port: int, reps: int):
    arm_dir.mkdir(parents=True, exist_ok=True)
    engine_log = arm_dir / "engine.log"
    srv_out = arm_dir / "server.stdout.log"
    srv_err = arm_dir / "server.stderr.log"
    cfg_path = arm_dir / "server.json"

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
        "--vram-reserve-mib", str(spec["vram_reserve"]),
        "--prompt-cache", "0",
        "--conversation-cache-mib", "0",
    ] + list(spec["extra_args"])

    cfg = {
        "exe": str(ENGINE_EXE),
        "args": engine_args,
        "cwd": str(ENGINE_DIR),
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
    env["PATH"] = f"{ENGINE_DIR};{CUDA_BIN_X64};{CUDA_BIN};{env.get('PATH', '')}"
    env["PYTHONUTF8"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    for k in list(env.keys()):
        if k.startswith("STRATA_"):
            env.pop(k, None)
    env.update(spec["env"])

    cmd = [str(PYTHON), "-u", "-m", "serve.server", "--engine", "strata", "--config", str(cfg_path), "--port", str(port), "--no-api-key"]
    f_out = open(srv_out, "w", encoding="utf-8")
    f_err = open(srv_err, "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=str(TERMINAL), env=env, stdout=f_out, stderr=f_err)

    res = {
        "arm": arm_name,
        "vram_reserve_mib": spec["vram_reserve"],
        "env": spec["env"],
        "gpu_after_load": None,
        "slots": None,
        "vram_free_loaded_mib": None,
        "drafter_lines": [],
        "runs": [],
    }
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 240
        while time.time() < deadline:
            if proc.poll() is not None:
                err_tail = srv_err.read_text(encoding="utf-8", errors="replace")[-1200:] if srv_err.is_file() else ""
                eng_tail = engine_log.read_text(encoding="utf-8", errors="replace")[-1200:] if engine_log.is_file() else ""
                raise RuntimeError(f"Arm {arm_name} exited during load rc={proc.returncode}\nSTDERR:\n{err_tail}\nENGINE:\n{eng_tail}")
            try:
                h = http_json(f"{base}/health", timeout=5)
                if h.get("status") == "ok" or h.get("ok") is True:
                    break
            except Exception:
                pass
            time.sleep(2)
        else:
            raise RuntimeError(f"Arm {arm_name} timed out waiting for /health")

        res["gpu_after_load"] = query_gpu()
        if engine_log.is_file():
            for ln in engine_log.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.search(r"expert cache (\d+) slots", ln)
                if m:
                    res["slots"] = int(m.group(1))
                m2 = re.search(r"(\d+) MiB of VRAM free with everything loaded", ln)
                if m2:
                    res["vram_free_loaded_mib"] = int(m2.group(1))
                if any(k in ln.lower() for k in ("dflash2", "draft layer", "selector codebooks", "draft head", "adaptive overlap", "spec_cost", "expert cache ")):
                    res["drafter_lines"].append(ln)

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

        for rep in range(1, reps + 1):
            for pkey, ptext in PROMPTS:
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
                content = (resp["choices"][0]["message"].get("content") or "")
                timings = resp.get("timings") or {}
                d_n = timings.get("draft_n", 0) or 0
                d_acc = timings.get("draft_n_accepted", 0) or 0
                rec = {
                    "rep": rep,
                    "prompt": pkey,
                    "prompt_n": timings.get("prompt_n"),
                    "cache_n": timings.get("cache_n", 0),
                    "predicted_n": timings.get("predicted_n"),
                    "prompt_per_second": timings.get("prompt_per_second"),
                    "predicted_per_second": timings.get("predicted_per_second"),
                    "draft_n": d_n,
                    "draft_n_accepted": d_acc,
                    "accept_pct": round(100.0 * d_acc / d_n, 1) if d_n else None,
                    "wall_s": round(wall_s, 3),
                    "text_sha16": hashlib.sha256(content.encode("utf-8")).hexdigest()[:16],
                }
                res["runs"].append(rec)
                print(
                    f"  [{arm_name}] r{rep} {pkey:5s}: dec={rec['predicted_per_second']:6.1f} tok/s "
                    f"n={rec['predicted_n']} cache={rec['cache_n']} acc={d_acc}/{d_n} ({rec['accept_pct']}%) "
                    f"hash={rec['text_sha16']}",
                    flush=True,
                )
    finally:
        kill_tree(proc)
        f_out.close()
        f_err.close()
        time.sleep(2)

    (arm_dir / "result.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", default="mtp_base,mtp_lowres,mtp_tuned,mtp_tuned_cost,df2_c035,df2_c050,df2_c035_tuned,df2_c050_tuned")
    ap.add_argument("--port", type=int, default=18090)
    ap.add_argument("--reps", type=int, default=2)
    args = ap.parse_args()

    all_arms = build_arms()
    chosen = [a.strip() for a in args.arms.split(",") if a.strip()]
    check_preflight(chosen)

    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_root = OUT_ROOT / f"sweep-{ts}"
    run_root.mkdir(parents=True, exist_ok=True)

    summary = {"timestamp": ts, "reps": args.reps, "arms": {}}
    for idx, name in enumerate(chosen, 1):
        print(f"=== Arm {idx}/{len(chosen)}: {name} ===", flush=True)
        res = run_arm(run_root / f"i{idx:02d}-{name}", name, all_arms[name], args.port, args.reps)
        by_prompt = {}
        all_dec = []
        for pkey, _ in PROMPTS:
            vals = [r["predicted_per_second"] for r in res["runs"] if r["prompt"] == pkey and r["predicted_per_second"] is not None]
            accs = [r["accept_pct"] for r in res["runs"] if r["prompt"] == pkey and r["accept_pct"] is not None]
            hashes = sorted({r["text_sha16"] for r in res["runs"] if r["prompt"] == pkey})
            by_prompt[pkey] = {
                "median_tok_s": round(statistics.median(vals), 1) if vals else None,
                "values_tok_s": vals,
                "median_accept_pct": round(statistics.median(accs), 1) if accs else None,
                "hashes": hashes,
            }
            all_dec.extend(vals)
        summary["arms"][name] = {
            "slots": res["slots"],
            "vram_free_loaded_mib": res["vram_free_loaded_mib"],
            "overall_median_tok_s": round(statistics.median(all_dec), 1) if all_dec else None,
            "by_prompt": by_prompt,
        }
        print(
            f"  --> {name}: slots={res['slots']} free={res['vram_free_loaded_mib']}MiB "
            f"code={by_prompt['code']['median_tok_s']} prose={by_prompt['prose']['median_tok_s']} "
            f"json={by_prompt['json']['median_tok_s']} overall={summary['arms'][name]['overall_median_tok_s']} tok/s",
            flush=True,
        )

    (run_root / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("=== FINAL SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
