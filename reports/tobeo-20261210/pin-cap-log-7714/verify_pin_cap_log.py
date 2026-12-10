#!/usr/bin/env python3
"""Verify Issue #7714 pin-by-need cap logging on Windows 11 CUDA across unset/auto/44/0."""

import datetime
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

REPO = Path(r"E:\Coder\LLM\Strata")
TERMINAL = REPO / "terminal"
PYTHON = REPO / ".venv" / "Scripts" / "python.exe"
CUDA_BIN_X64 = REPO / "build-native-baseline" / "toolchains" / "cuda-13.2.0" / "bin" / "x64"
CUDA_BIN = REPO / "build-native-baseline" / "toolchains" / "cuda-13.2.0" / "bin"
ENGINE_DIR = REPO / "build-native-baseline" / "build-pr-pin-cap-log-cuda132-sm120"
ENGINE_EXE = ENGINE_DIR / "strata.exe"
EXPERT_PROFILE = TERMINAL / "data" / "expert-profile.bin"

IQ3S_PACK = Path(r"D:\Models\Qwen\Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S\strata-pack")
IQ3S_NATIVE = Path(
    r"D:\Models\Qwen\Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S\Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
)
MODEL_NAME = "qwen3.8-flash-next-gsq-rco-iq3_s"
OUT_ROOT = REPO / "reports" / "tobeo-20261210" / "pin-cap-log-7714"

ARMS = [
    ("pbn1_unset", {"STRATA_PIN_BY_NEED": "1"}, False),
    ("pbn1_auto", {"STRATA_PIN_BY_NEED": "1", "STRATA_ARENA_PIN_GIB": "auto"}, True),
    ("pbn1_44", {"STRATA_PIN_BY_NEED": "1", "STRATA_ARENA_PIN_GIB": "44"}, False),
    ("pbn1_0", {"STRATA_PIN_BY_NEED": "1", "STRATA_ARENA_PIN_GIB": "0"}, False),
]


def check_preflight():
    for dll in ("cublas64_13.dll", "cublasLt64_13.dll", "cudart64_13.dll"):
        if not (CUDA_BIN_X64 / dll).is_file():
            raise RuntimeError(f"Missing CUDA DLL: {dll}")
    if not ENGINE_EXE.is_file():
        raise RuntimeError(f"Missing engine binary: {ENGINE_EXE}")


def http_json(url, payload=None, timeout=180):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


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


def run_arm(run_dir: Path, name: str, extra_env: dict, smoke_req: bool, port: int):
    arm_dir = run_dir / name
    arm_dir.mkdir(parents=True, exist_ok=True)
    engine_log = arm_dir / "engine.log"
    srv_out = arm_dir / "server.stdout.log"
    srv_err = arm_dir / "server.stderr.log"
    cfg_path = arm_dir / "server.json"

    engine_args = [
        "--pack", str(IQ3S_PACK),
        "--native", str(IQ3S_NATIVE),
        "--expert-profile", str(EXPERT_PROFILE),
        "--expert-cache", "auto",
        "--prefill", "auto",
        "--max-context", "131072",
        "--kv", "int8",
        "--kv-resident", "32768",
        "--spec", "2",
        "--vram-reserve-mib", "1536",
        "--prompt-cache", "0",
        "--conversation-cache-mib", "0",
        "--ple-io", "direct",
    ]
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
    env.update(extra_env)

    cmd = [str(PYTHON), "-u", "-m", "serve.server", "--engine", "strata", "--config", str(cfg_path), "--port", str(port), "--no-api-key"]
    f_out = open(srv_out, "w", encoding="utf-8")
    f_err = open(srv_err, "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=str(TERMINAL), env=env, stdout=f_out, stderr=f_err)

    base = f"http://127.0.0.1:{port}"
    res = {"arm": name, "env": extra_env, "pin_lines": [], "smoke": None}
    try:
        deadline = time.time() + 300
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"Arm {name} exited early rc={proc.returncode}\n{engine_log.read_text(encoding='utf-8', errors='replace')[-1500:] if engine_log.is_file() else ''}")
            try:
                h = http_json(f"{base}/health", timeout=5)
                if h.get("status") == "ok" or h.get("ok") is True:
                    break
            except Exception:
                pass
            time.sleep(2)
        else:
            raise RuntimeError(f"Arm {name} timed out waiting for /health")

        if engine_log.is_file():
            for ln in engine_log.read_text(encoding="utf-8", errors="replace").splitlines():
                if any(k in ln for k in ("STRATA_ARENA_PIN_GIB", "pin by need:", "expert arena:")):
                    res["pin_lines"].append(ln)

        if smoke_req:
            t0 = time.perf_counter()
            resp = http_json(
                f"{base}/v1/chat/completions",
                payload={
                    "model": MODEL_NAME,
                    "messages": [{"role": "user", "content": "Reply with exactly: OK."}],
                    "max_tokens": 16,
                    "temperature": 0,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
                timeout=120,
            )
            dt = time.perf_counter() - t0
            msg = resp["choices"][0]["message"].get("content", "")
            timings = resp.get("timings") or {}
            res["smoke"] = {
                "wall_s": round(dt, 3),
                "content": msg.strip(),
                "cache_n": timings.get("cache_n"),
                "predicted_per_second": timings.get("predicted_per_second"),
            }
    finally:
        kill_tree(proc)
        f_out.close()
        f_err.close()
        time.sleep(2)
    return res


def main():
    check_preflight()
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = OUT_ROOT / f"runs-{ts}"
    run_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for idx, (name, extra_env, smoke_req) in enumerate(ARMS):
        print(f"=== Running {name} env={extra_env} ===", flush=True)
        r = run_arm(run_dir, name, extra_env, smoke_req, port=18110 + idx)
        for ln in r["pin_lines"]:
            print("  ", ln, flush=True)
        if r["smoke"]:
            print("  smoke:", r["smoke"], flush=True)
        results.append(r)

    summary = {"timestamp": ts, "engine": str(ENGINE_EXE), "arms": results}
    (OUT_ROOT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved summary to {OUT_ROOT / 'summary.json'}", flush=True)


if __name__ == "__main__":
    main()
