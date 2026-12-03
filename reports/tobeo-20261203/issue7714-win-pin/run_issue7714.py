#!/usr/bin/env python3
"""Issue #7714 Windows pin-by-need benchmark on 128 GB RAM + RTX 5060 Ti 16 GB (CUDA 13.2, engine 0.1.72)."""

import argparse
import datetime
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
ENGINE_DIR = REPO / "build-native-baseline" / "build-main-03bb4f48b-cuda132-sm120"
ENGINE_EXE = ENGINE_DIR / "strata.exe"
EXPERT_PROFILE = TERMINAL / "data" / "expert-profile.bin"

IQ3S_PACK = Path(r"D:\Models\Qwen\Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S\strata-pack")
IQ3S_NATIVE = Path(
    r"D:\Models\Qwen\Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S\Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
)
MODEL_NAME = "qwen3.8-flash-next-gsq-rco-iq3_s"

OUT_ROOT = REPO / "reports" / "tobeo-20261203" / "issue7714-win-pin"

# Matches #7714's four prompt sizes (~646, ~2564, ~5205, ~10833 tokens)
PROMPT_TARGETS = [
    ("650", 650),
    ("2560", 2560),
    ("5200", 5200),
    ("10800", 10800),
]

ARMS = {
    "cuda_default": {},
    "pbn1_unset": {"STRATA_PIN_BY_NEED": "1"},
    "pbn1_auto": {"STRATA_PIN_BY_NEED": "1", "STRATA_ARENA_PIN_GIB": "auto"},
    "pbn1_44": {"STRATA_PIN_BY_NEED": "1", "STRATA_ARENA_PIN_GIB": "44"},
}


def check_preflight():
    for dll in ("cublas64_13.dll", "cublasLt64_13.dll", "cudart64_13.dll"):
        p = CUDA_BIN_X64 / dll
        if not p.is_file():
            raise RuntimeError(f"Missing required CUDA DLL: {p}")
    if not ENGINE_EXE.is_file():
        raise RuntimeError(f"Missing engine binary: {ENGINE_EXE}")


def query_gpu():
    return subprocess.check_output(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,memory.used,memory.free,driver_version",
            "--format=csv,noheader",
        ],
        text=True,
    ).strip()


def kill_tree(proc):
    if proc is None:
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    except Exception:
        pass
    try:
        proc.wait(timeout=10)
    except Exception:
        pass


def http_json(url, payload=None, timeout=600):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def make_fresh_prompt(target_tokens: int, nonce: str) -> str:
    # ~18 tokens per line, unique nonce at the start so prompt cache / prefix reuse is always 0.
    sentences = [
        "Distributed storage nodes replicate append-only segments across independent power domains to tolerate sudden rack failures.",
        "Thermal sensors on the south manifold recorded a steady drift after the coolant valve narrowed by four percent.",
        "Compilers reorder independent loads around loop invariants only when alias analysis proves the pointers never overlap.",
        "Coastal tide gauges calibrate barometric offsets every fifteen minutes before transmitting hourly summaries inland.",
        "Packet schedulers balance low-latency control frames against bulk transfers by enforcing strict deficit round-robin quotas.",
        "Spectroscopy logs from the mountain observatory archived clean absorption lines throughout the dry autumn window.",
        "Hydraulic actuators in the test rig require fresh calibration tables whenever ambient shop temperature shifts noticeably.",
        "Index compaction merges small sorted runs in the background while preserving snapshot isolation for active readers.",
    ]
    n_lines = max(5, int((target_tokens - 45) / 26))
    body = [f"Run {nonce} archival log block:\n"]
    for i in range(n_lines):
        body.append(f"L{i:04d}: {sentences[(i + len(nonce)) % len(sentences)]}\n")
    body.append("Reply with exactly OK.")
    return "".join(body)


def run_instance(inst_dir: Path, arm_name: str, port: int, expert_cache: int, prompts_per_size: int):
    inst_dir.mkdir(parents=True, exist_ok=True)
    engine_log = inst_dir / "engine.log"
    srv_out = inst_dir / "server.stdout.log"
    srv_err = inst_dir / "server.stderr.log"
    cfg_path = inst_dir / "server.json"

    engine_args = [
        "--pack", str(IQ3S_PACK),
        "--native", str(IQ3S_NATIVE),
        "--ple-io", "direct",
        "--expert-profile", str(EXPERT_PROFILE),
        "--prefill", "auto",
        "--spec", "2",
        "--max-context", "131072",
        "--kv", "int8",
        "--kv-resident", "32768",
        "--vram-reserve-mib", "1536",
        "--prompt-cache", "0",
        "--conversation-cache-mib", "0",
    ]
    if expert_cache > 0:
        engine_args += ["--expert-cache", str(expert_cache)]

    cfg = {
        "exe": str(ENGINE_EXE),
        "args": engine_args,
        "cwd": str(ENGINE_DIR),
        "tokenizer": str(IQ3S_PACK / "tokenizer"),
        "model_name": MODEL_NAME,
        "log": str(engine_log),
        "host": "127.0.0.1",
        "port": port,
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
    env.update(ARMS[arm_name])

    gpu_before = query_gpu()
    cmd = [str(PYTHON), "-u", "-m", "serve.server", "--engine", "strata", "--config", str(cfg_path), "--port", str(port), "--no-api-key"]
    f_out = open(srv_out, "w", encoding="utf-8")
    f_err = open(srv_err, "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=str(TERMINAL), env=env, stdout=f_out, stderr=f_err)

    res = {
        "arm": arm_name,
        "arm_env": ARMS[arm_name],
        "engine_args": engine_args,
        "gpu_before": gpu_before,
        "gpu_after_load": None,
        "pin_lines": [],
        "measurements": [],
    }
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 600
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"Server exited during load rc={proc.returncode}")
            try:
                h = http_json(f"{base}/health", timeout=5)
                if h.get("status") == "ok" or h.get("ok") is True:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(2)
        if not ready:
            raise RuntimeError("Timed out waiting for /health")

        res["gpu_after_load"] = query_gpu()
        if engine_log.is_file():
            for ln in engine_log.read_text(encoding="utf-8", errors="replace").splitlines():
                if any(
                    k in ln.lower()
                    for k in ("pin by need", "expert arena", "expert cache", "locked", "holes", "registered", "shared-memory", "prompt chunk", "free vram", "slots")
                ):
                    res["pin_lines"].append(ln)

        # Warm-up 1 tiny prompt (not recorded in summary)
        http_json(
            f"{base}/v1/chat/completions",
            payload={
                "model": MODEL_NAME,
                "messages": [{"role": "user", "content": f"[warmup-{inst_dir.name}] Say OK."}],
                "max_tokens": 8,
                "temperature": 0,
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=180,
        )

        for label, target in PROMPT_TARGETS:
            for rep in range(1, prompts_per_size + 1):
                nonce = f"{inst_dir.name}-{label}-p{rep}-{int(time.time()*1000)%100000}"
                prompt = make_fresh_prompt(target, nonce)
                payload = {
                    "model": MODEL_NAME,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 16,
                    "temperature": 0,
                    "chat_template_kwargs": {"enable_thinking": False},
                }
                t0 = time.perf_counter()
                resp = http_json(f"{base}/v1/chat/completions", payload=payload, timeout=600)
                wall_s = time.perf_counter() - t0
                timings = resp.get("timings") or {}
                usage = resp.get("usage") or {}
                row = {
                    "size_label": label,
                    "rep": rep,
                    "prompt_n": timings.get("prompt_n", usage.get("prompt_tokens")),
                    "cache_n": timings.get("cache_n", 0),
                    "predicted_n": timings.get("predicted_n", usage.get("completion_tokens")),
                    "prompt_ms": timings.get("prompt_ms"),
                    "predicted_ms": timings.get("predicted_ms"),
                    "prompt_per_second": timings.get("prompt_per_second"),
                    "predicted_per_second": timings.get("predicted_per_second"),
                    "wall_s": round(wall_s, 3),
                }
                res["measurements"].append(row)
                print(
                    f"  [{inst_dir.name}] size={label} rep={rep}: prompt_n={row['prompt_n']} cache_n={row['cache_n']} "
                    f"prompt_ms={row['prompt_ms']} pf={row['prompt_per_second']} dec={row['predicted_per_second']}",
                    flush=True,
                )
    finally:
        kill_tree(proc)
        f_out.close()
        f_err.close()
        time.sleep(2)

    # Also parse serve.stdout.log `[strata] request ... prompt_read X ms` lines
    if srv_out.is_file():
        serve_reads = []
        for ln in srv_out.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.search(
                r"request prompt (\d+) cached (\d+) output (\d+) prompt_read (\d+) ms total (\d+) ms prefill ([0-9.]+) tok/s decode ([0-9.]+)",
                ln,
            )
            if m:
                serve_reads.append(
                    {
                        "prompt": int(m.group(1)),
                        "cached": int(m.group(2)),
                        "output": int(m.group(3)),
                        "prompt_read_ms": int(m.group(4)),
                        "total_ms": int(m.group(5)),
                        "prefill_tok_s": float(m.group(6)),
                        "decode_tok_s": float(m.group(7)),
                    }
                )
        res["serve_request_lines"] = serve_reads

    (inst_dir / "result.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["preflight", "full"], required=True)
    ap.add_argument("--port", type=int, default=18089)
    ap.add_argument("--expert-cache", type=int, default=0, help="0 lets engine auto-size")
    ap.add_argument("--prompts-per-size", type=int, default=2)
    args = ap.parse_args()

    check_preflight()
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    if args.mode == "preflight":
        run_instance(OUT_ROOT / f"preflight-{ts}", "pbn1_unset", args.port, args.expert_cache, 1)
        return

    order = ["pbn1_unset", "pbn1_auto", "pbn1_44", "cuda_default", "cuda_default", "pbn1_44", "pbn1_auto", "pbn1_unset"]
    run_root = OUT_ROOT / f"sweep-{ts}"
    run_root.mkdir(parents=True, exist_ok=True)
    all_res = []
    for idx, arm in enumerate(order, 1):
        inst_dir = run_root / f"i{idx:02d}-{arm}"
        print(f"=== Issue #7714 instance {idx}/{len(order)}: arm={arm} ===", flush=True)
        r = run_instance(inst_dir, arm, args.port, args.expert_cache, args.prompts_per_size)
        all_res.append(r)

    # Aggregate median prompt_ms (from serve prompt_read_ms or timings prompt_ms) per arm and size
    agg = {}
    for arm in ARMS:
        agg[arm] = {}
        for label, _ in PROMPT_TARGETS:
            vals = []
            toks = []
            for r in all_res:
                if r["arm"] != arm:
                    continue
                # Use serve_request_lines skipping warmup if aligned, else timings prompt_ms
                for row in r["measurements"]:
                    if row["size_label"] == label and row.get("prompt_ms") is not None:
                        vals.append(float(row["prompt_ms"]))
                        toks.append(int(row["prompt_n"]))
            agg[arm][label] = {
                "n": len(vals),
                "median_prompt_n": statistics.median(toks) if toks else None,
                "median_prompt_ms": round(statistics.median(vals), 1) if vals else None,
                "values_ms": [round(v, 1) for v in vals],
            }
    summary = {"timestamp": ts, "order": order, "aggregate": agg}
    (run_root / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("=== SUMMARY ===", flush=True)
    print(json.dumps(agg, indent=2), flush=True)


if __name__ == "__main__":
    main()
