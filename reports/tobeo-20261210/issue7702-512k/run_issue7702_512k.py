#!/usr/bin/env python3
"""Issue #7702 follow-up: 512K context + --resident-budget-gib 64 + --conversation-cache-mib 8192 on UD-IQ4_XS-v31 (RTX 5060 Ti 16 GB)."""

import datetime
import json
import os
import subprocess
import time
import urllib.error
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
MTP_DIR = Path(r"D:\Models\Qwen\Qwen3.8-Flash-Next-shared\mtp\rt")

MODEL_NAME = "qwen3.8-flash-next-ud-iq4_xs-v31"
MODEL_PACK = Path(r"D:\Models\Qwen\Qwen3.8-Flash-Next-Unsloth-UD-IQ4_XS-v31\strata-pack")
MODEL_NATIVE = Path(
    r"D:\Models\Qwen\Qwen3.8-Flash-Next-Unsloth-UD-IQ4_XS-v31\UD-IQ4_XS\Qwen3.8-Flash-Next-UD-IQ4_XS-00001-of-00004.gguf"
)
OUT_ROOT = REPO / "reports" / "tobeo-20261210" / "issue7702-512k"


def check_preflight():
    for dll in ("cublas64_13.dll", "cublasLt64_13.dll", "cudart64_13.dll"):
        if not (CUDA_BIN_X64 / dll).is_file():
            raise RuntimeError(f"Missing CUDA DLL: {dll}")
    if not ENGINE_EXE.is_file():
        raise RuntimeError(f"Missing engine binary: {ENGINE_EXE}")


def query_gpu():
    return subprocess.check_output(
        ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,memory.free,driver_version", "--format=csv,noheader"],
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


def http_json(url, payload=None, timeout=600):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def make_needle_prompt(target_tokens: int, run_tag: str, code: str) -> str:
    topics = [
        "Distributed storage nodes replicate append-only segments across independent power domains to tolerate sudden rack failures.",
        "Thermal sensors on the south manifold recorded a steady drift after the coolant valve narrowed by four percent.",
        "Compilers reorder independent loads around loop invariants only when alias analysis proves the pointers never overlap.",
        "Coastal tide gauges calibrate barometric offsets every fifteen minutes before transmitting hourly summaries inland.",
        "Packet schedulers balance low-latency control frames against bulk transfers by enforcing strict deficit round-robin quotas.",
        "Spectroscopy logs from the mountain observatory archived clean absorption lines throughout the dry autumn window.",
        "Hydraulic actuators in the test rig require fresh calibration tables whenever ambient shop temperature shifts noticeably.",
        "Index compaction merges small sorted runs in the background while preserving snapshot isolation for active readers.",
    ]
    header = f"[Nonce {run_tag}] Read the archive carefully and find the single verification code.\n\n"
    needle = f"\nIMPORTANT RECORD ({run_tag}): The verification code is {code}.\n\n"
    footer = "\nQuestion: What is the exact verification code stated above? Reply with only the code."
    target_lines = max(4, int((target_tokens - 60) / 26))
    mid = target_lines // 2
    lines = []
    for i in range(target_lines):
        if i == mid:
            lines.append(needle)
        t = topics[(i + hash(run_tag)) % len(topics)]
        lines.append(f"Entry {i:05d}: {t}\n")
    return header + "".join(lines) + footer


def run_start(start_dir: Path, start_idx: int, port: int):
    start_dir.mkdir(parents=True, exist_ok=True)
    engine_log = start_dir / "engine.log"
    srv_out = start_dir / "server.stdout.log"
    srv_err = start_dir / "server.stderr.log"
    cfg_path = start_dir / "server.json"

    engine_args = [
        "--pack", str(MODEL_PACK),
        "--native", str(MODEL_NATIVE),
        "--ple-io", "direct",
        "--expert-profile", str(EXPERT_PROFILE),
        "--prefill", "auto:32768",
        "--max-context", "524288",
        "--kv", "int8",
        "--kv-resident", "32768",
        "--resident-budget-gib", "64",
        "--conversation-cache-mib", "8192",
        "--vram-reserve-mib", "1536",
        "--prompt-cache", "0",
        "--spec", "4",
        "--mtp", str(MTP_DIR),
    ]
    extra_env = {
        "STRATA_PF_FUSED": "1",
        "STRATA_PF_SYNC_DEBUG": "1",
    }
    cfg = {
        "exe": str(ENGINE_EXE),
        "args": engine_args,
        "cwd": str(ENGINE_DIR),
        "tokenizer": str(MODEL_PACK / "tokenizer"),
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

    gpu_before = query_gpu()
    cmd = [str(PYTHON), "-u", "-m", "serve.server", "--engine", "strata", "--config", str(cfg_path), "--port", str(port), "--no-api-key"]
    f_out = open(srv_out, "w", encoding="utf-8")
    f_err = open(srv_err, "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=str(TERMINAL), env=env, stdout=f_out, stderr=f_err)

    res = {
        "start_idx": start_idx,
        "gpu_before": gpu_before,
        "gpu_after_load": None,
        "highlights": [],
        "requests": [],
        "crash_detected": False,
        "crash_lines": [],
    }
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 600
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"Start {start_idx} exited rc={proc.returncode}")
            try:
                h = http_json(f"{base}/health", timeout=5)
                if h.get("status") == "ok" or h.get("ok") is True:
                    break
            except Exception:
                pass
            time.sleep(2)
        else:
            raise RuntimeError("Timed out waiting for /health")

        res["gpu_after_load"] = query_gpu()
        plan = [
            ("short_1", 1100, f"S{start_idx}A-7102"),
            ("short_2", 1100, f"S{start_idx}B-8419"),
            ("long_40k", 41000, f"S{start_idx}L-5931"),
        ]
        for tag, tgt, code in plan:
            prompt = make_needle_prompt(tgt, f"r{start_idx}_{tag}_{int(time.time())}", code)
            t0 = time.perf_counter()
            req_rec = {"tag": tag, "expected": code, "ok": False}
            try:
                resp = http_json(
                    f"{base}/v1/chat/completions",
                    payload={
                        "model": MODEL_NAME,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 32,
                        "temperature": 0,
                        "chat_template_kwargs": {"enable_thinking": False},
                    },
                    timeout=600,
                )
                wall_s = time.perf_counter() - t0
                msg = resp["choices"][0]["message"].get("content", "").strip()
                timings = resp.get("timings") or {}
                req_rec.update({
                    "ok": True,
                    "wall_s": round(wall_s, 3),
                    "prompt_n": timings.get("prompt_n"),
                    "cache_n": timings.get("cache_n", 0),
                    "prompt_per_second": timings.get("prompt_per_second"),
                    "predicted_per_second": timings.get("predicted_per_second"),
                    "reply": msg,
                    "needle_hit": code in msg,
                })
            except Exception as exc:
                req_rec["error"] = str(exc)
                res["crash_detected"] = True
            res["requests"].append(req_rec)
            print(f"  start {start_idx} {tag}: ok={req_rec['ok']} prompt_n={req_rec.get('prompt_n')} cache_n={req_rec.get('cache_n')} pp={req_rec.get('prompt_per_second')} hit={req_rec.get('needle_hit')}", flush=True)
            if not req_rec["ok"]:
                break

        if engine_log.is_file():
            for ln in engine_log.read_text(encoding="utf-8", errors="replace").splitlines():
                low = ln.lower()
                if any(k in low for k in ("illegal memory", "sync_debug", "failed", "fault", "exception", "unrecoverable")):
                    res["crash_lines"].append(ln)
                    if "illegal memory" in low or "sync_debug" in low:
                        res["crash_detected"] = True
                if any(k in low for k in ("prefill", "expert cache", "resident", "fused", "vram free", "conversation cache", "524288")):
                    if len(res["highlights"]) < 60:
                        res["highlights"].append(ln)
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
    starts = []
    for idx in (1, 2):
        print(f"=== Issue #7702 512K start {idx}/2 ===", flush=True)
        r = run_start(run_dir / f"start-{idx}", idx, port=18410 + idx)
        starts.append(r)

    summary = {"timestamp": ts, "engine": str(ENGINE_EXE), "starts": starts}
    (OUT_ROOT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved summary to {OUT_ROOT / 'summary.json'}", flush=True)


if __name__ == "__main__":
    main()
