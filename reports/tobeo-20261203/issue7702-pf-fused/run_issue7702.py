#!/usr/bin/env python3
"""Issue #7702 reproduction & diagnostic harness on Windows sm_120 (engine 0.1.72)."""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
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

MODELS = {
    "iq4xs": {
        "name": "qwen3.8-flash-next-ud-iq4_xs-v31",
        "pack": Path(r"D:\Models\Qwen\Qwen3.8-Flash-Next-Unsloth-UD-IQ4_XS-v31\strata-pack"),
        "native": Path(
            r"D:\Models\Qwen\Qwen3.8-Flash-Next-Unsloth-UD-IQ4_XS-v31\UD-IQ4_XS\Qwen3.8-Flash-Next-UD-IQ4_XS-00001-of-00004.gguf"
        ),
    },
    "iq3s": {
        "name": "qwen3.8-flash-next-gsq-rco-iq3_s",
        "pack": Path(r"D:\Models\Qwen\Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S\strata-pack"),
        "native": Path(
            r"D:\Models\Qwen\Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S\Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
        ),
    },
}

OUT_ROOT = REPO / "reports" / "tobeo-20261203" / "issue7702-pf-fused"


def check_preflight():
    for dll in ("cublas64_13.dll", "cublasLt64_13.dll", "cudart64_13.dll"):
        p = CUDA_BIN_X64 / dll
        if not p.is_file():
            raise RuntimeError(f"Missing required CUDA DLL: {p}")
    if not ENGINE_EXE.is_file():
        raise RuntimeError(f"Missing engine binary: {ENGINE_EXE}")


def query_gpu():
    out = subprocess.check_output(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,memory.used,memory.free,driver_version",
            "--format=csv,noheader",
        ],
        text=True,
    ).strip()
    return out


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


def make_needle_prompt(target_tokens: int, run_tag: str, code: str) -> str:
    # Deterministic varied filler (~13-15 tokens per sentence) with unique prefix to prevent cache reuse.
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
    # Roughly 26 tokens per line -> target_lines (unique run_tag in header/needle guarantees cache_n == 0)
    target_lines = max(4, int((target_tokens - 60) / 26))
    mid = target_lines // 2
    lines = []
    for i in range(target_lines):
        if i == mid:
            lines.append(needle)
        t = topics[(i + hash(run_tag)) % len(topics)]
        lines.append(f"Entry {i:05d}: {t}\n")
    return header + "".join(lines) + footer


def run_start(
    arm_dir: Path,
    model_key: str,
    port: int,
    extra_env: dict,
    prefill_arg: str,
    expert_cache: int,
    max_context: int,
    use_mtp: bool,
    requests_plan: list,
):
    arm_dir.mkdir(parents=True, exist_ok=True)
    m = MODELS[model_key]
    engine_log = arm_dir / "engine.log"
    srv_out = arm_dir / "server.stdout.log"
    srv_err = arm_dir / "server.stderr.log"
    cfg_path = arm_dir / "server.json"

    engine_args = [
        "--pack", str(m["pack"]),
        "--native", str(m["native"]),
        "--ple-io", "direct",
        "--expert-profile", str(EXPERT_PROFILE),
        "--prefill", prefill_arg,
        "--max-context", str(max_context),
        "--kv", "int8",
        "--kv-resident", "32768",
        "--vram-reserve-mib", "1536",
        "--prompt-cache", "0",
        "--conversation-cache-mib", "0",
        "--adapt-async", "1",
    ]
    if expert_cache > 0:
        engine_args += ["--expert-cache", str(expert_cache)]
    if use_mtp:
        engine_args += ["--spec", "4", "--mtp", str(MTP_DIR)]

    cfg = {
        "exe": str(ENGINE_EXE),
        "args": engine_args,
        "cwd": str(ENGINE_DIR),
        "tokenizer": str(m["pack"] / "tokenizer"),
        "model_name": m["name"],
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

    result = {
        "started_at": datetime.datetime.now().isoformat(),
        "model": model_key,
        "extra_env": extra_env,
        "engine_args": engine_args,
        "gpu_before": gpu_before,
        "gpu_after_load": None,
        "startup_highlights": [],
        "requests": [],
        "crash_detected": False,
        "crash_lines": [],
    }
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 600
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"Server exited during load with rc={proc.returncode}")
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

        result["gpu_after_load"] = query_gpu()
        if engine_log.is_file():
            txt = engine_log.read_text(encoding="utf-8", errors="replace")
            for line in txt.splitlines():
                if any(
                    k in line.lower()
                    for k in (
                        "prompt kernels:",
                        "fused int8",
                        "expert cache:",
                        "pin by need:",
                        "expert arena:",
                        "prompt chunk",
                        "free vram",
                        "slots",
                    )
                ):
                    result["startup_highlights"].append(line)

        for idx, (label, target_toks, max_new) in enumerate(requests_plan, 1):
            tag = f"{arm_dir.name}-r{idx:02d}-{int(time.time())}"
            code = f"K{idx:02d}9472"
            prompt = (
                f"[{tag}] Reply with exactly STRATA_OK and nothing else."
                if target_toks == 0
                else make_needle_prompt(target_toks, tag, code)
            )
            payload = {
                "model": m["name"],
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_new,
                "temperature": 0,
                "chat_template_kwargs": {"enable_thinking": False},
            }
            t0 = time.perf_counter()
            rec = {"index": idx, "label": label, "target_tokens": target_toks, "tag": tag, "expected_code": code if target_toks else "STRATA_OK"}
            try:
                resp = http_json(f"{base}/v1/chat/completions", payload=payload, timeout=900)
                dt = time.perf_counter() - t0
                choice = resp["choices"][0]
                msg = choice.get("message", {})
                content = (msg.get("content") or "").strip()
                timings = resp.get("timings") or {}
                usage = resp.get("usage") or {}
                rec.update(
                    {
                        "ok": True,
                        "wall_s": round(dt, 3),
                        "finish_reason": choice.get("finish_reason"),
                        "content": content[:200],
                        "needle_hit": (rec["expected_code"] in content),
                        "prompt_n": timings.get("prompt_n", usage.get("prompt_tokens")),
                        "cache_n": timings.get("cache_n", 0),
                        "predicted_n": timings.get("predicted_n", usage.get("completion_tokens")),
                        "prompt_ms": timings.get("prompt_ms"),
                        "prompt_per_second": timings.get("prompt_per_second"),
                        "predicted_per_second": timings.get("predicted_per_second"),
                    }
                )
            except Exception as exc:
                dt = time.perf_counter() - t0
                rec.update({"ok": False, "wall_s": round(dt, 3), "error": str(exc)})
                result["crash_detected"] = True
            result["requests"].append(rec)
            print(
                f"  [{arm_dir.name}] #{idx} {label}: ok={rec['ok']} wall={rec['wall_s']}s "
                f"prompt_n={rec.get('prompt_n')} cache_n={rec.get('cache_n')} "
                f"pf={rec.get('prompt_per_second')} dec={rec.get('predicted_per_second')} "
                f"hit={rec.get('needle_hit')} err={rec.get('error', '')}",
                flush=True,
            )

            # Check engine log for fatal CUDA errors even if server auto-restarted
            if engine_log.is_file():
                elog = engine_log.read_text(encoding="utf-8", errors="replace")
                bad = [
                    ln
                    for ln in elog.splitlines()
                    if any(
                        tok in ln.lower()
                        for tok in (
                            "illegal memory access",
                            "strata_pf_sync_debug",
                            "dequant launch:",
                            "experts_native:",
                            "take the unstaged kernel",
                        )
                    )
                ]
                if bad:
                    result["crash_detected"] = True
                    result["crash_lines"] = bad[-20:]
                    print(f"  [!] Detected engine fault/fallback lines: {bad[-3:]}", flush=True)
                    if not rec["ok"]:
                        break
    finally:
        kill_tree(proc)
        f_out.close()
        f_err.close()
        time.sleep(2)

    result["finished_at"] = datetime.datetime.now().isoformat()
    (arm_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["preflight", "repro", "sync_debug", "tile64", "tile128_debug", "fused0", "iq3s_repro"], required=True)
    ap.add_argument("--port", type=int, default=18088)
    ap.add_argument("--prefill", default="auto:32768")
    ap.add_argument("--expert-cache", type=int, default=1500)
    ap.add_argument("--max-context", type=int, default=131072)
    ap.add_argument("--starts", type=int, default=2)
    ap.add_argument("--rounds", type=int, default=2)
    args = ap.parse_args()

    check_preflight()
    base_env = {
        "STRATA_MMQ_KQ": "1",
        "STRATA_HC_Q8": "1",
        "STRATA_EXCHANGE_ROTATE": "1",
        "STRATA_PF_FUSED": "1",
    }

    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    if args.mode == "preflight":
        plan = [("smoke", 0, 16), ("1k", 1024, 16)]
        run_start(
            OUT_ROOT / f"preflight-{ts}",
            "iq4xs",
            args.port,
            base_env,
            args.prefill,
            args.expert_cache,
            args.max_context,
            True,
            plan,
        )
        return

    plan = []
    for r in range(args.rounds):
        plan.extend([(f"r{r+1}_1k_a", 1024, 16), (f"r{r+1}_1k_b", 1024, 16), (f"r{r+1}_40k", 40000, 16)])

    model_key = "iq4xs"
    extra = dict(base_env)
    if args.mode == "sync_debug":
        extra["STRATA_PF_SYNC_DEBUG"] = "1"
    elif args.mode == "tile64":
        extra["STRATA_PF_FUSED_TILE"] = "64"
    elif args.mode == "tile128_debug":
        extra["STRATA_PF_FUSED_TILE"] = "128"
        extra["STRATA_PF_TILE_DEBUG"] = "1"
        extra["STRATA_PF_SYNC_DEBUG"] = "1"
    elif args.mode == "fused0":
        extra["STRATA_PF_FUSED"] = "0"
    elif args.mode == "iq3s_repro":
        model_key = "iq3s"

    summary = []
    for s in range(1, args.starts + 1):
        d = OUT_ROOT / f"{args.mode}-s{s}-{ts}"
        print(f"=== Issue #7702 mode={args.mode} start {s}/{args.starts} ({d.name}) ===", flush=True)
        res = run_start(d, model_key, args.port, extra, args.prefill, args.expert_cache, args.max_context, True, plan)
        summary.append({"dir": str(d), "crash_detected": res["crash_detected"], "crash_lines": res["crash_lines"]})
        if res["crash_detected"] and args.mode == "sync_debug":
            break
    (OUT_ROOT / f"summary-{args.mode}-{ts}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
