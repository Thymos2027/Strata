"""Run the first benchmark batch in a detached process; keep its evidence local."""

import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
import urllib.request


ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
SOURCE = ROOT / "build-native-baseline/merge-c4d90462/qwen38.config.json"
CUDA_BIN = ROOT / "build-native-baseline/toolchains/cuda-13.2.0/bin/x64"
PORT = 18190
URL = f"http://127.0.0.1:{PORT}"
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def save_status(phase, **details):
    data = {"phase": phase, "at": dt.datetime.now().astimezone().isoformat(), **details}
    RUNS.mkdir(parents=True, exist_ok=True)
    temp = RUNS / "status.tmp"
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(RUNS / "status.json")


def call(label, args, env):
    save_status(label, command=args)
    with (RUNS / f"{label}.stdout.log").open("w", encoding="utf-8") as out, \
         (RUNS / f"{label}.stderr.log").open("w", encoding="utf-8") as err:
        result = subprocess.run(args, cwd=ROOT, env=env, stdout=out, stderr=err,
                                creationflags=FLAGS, check=False)
    if result.returncode:
        raise RuntimeError(f"{label} exited {result.returncode}; inspect its logs")


def health():
    try:
        with urllib.request.urlopen(URL + "/health", timeout=3) as response:
            return json.load(response)
    except Exception:
        return None


def stop(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def start_server(cfg, env, label):
    log = (RUNS / f"{label}.engine.log").open("w", encoding="utf-8", errors="replace")
    args = [sys.executable, str(ROOT / "serve/server.py"), "--engine", "strata",
            "--config", str(cfg), "--port", str(PORT)]
    proc = subprocess.Popen(args, cwd=ROOT, env=env, stdout=log,
                            stderr=subprocess.STDOUT, creationflags=FLAGS)
    log.close()
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"{label} engine exited {proc.returncode}")
        result = health()
        if result and result.get("loaded") and result.get("status") == "ok":
            return proc, result
        time.sleep(3)
    raise RuntimeError(f"{label} engine load timed out")


def preflight(cfg, env):
    proc = None
    try:
        save_status("preflight-start")
        proc, ready = start_server(cfg, env, "preflight")
        body = {"model": ready.get("model", "strata"), "messages": [
            {"role": "user", "content": "Return only the result of 17 times 19."}],
            "stream": False, "temperature": 0, "max_tokens": 64,
            "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}
        req = urllib.request.Request(URL + "/v1/chat/completions",
                                     data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=180) as response:
            answer = json.load(response)
        (RUNS / "preflight-response.json").write_text(
            json.dumps(answer, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        choice = answer.get("choices", [{}])[0]
        content = (choice.get("message") or {}).get("content") or ""
        timings = answer.get("timings") or {}
        if "323" not in content or not answer.get("usage") or not timings:
            raise RuntimeError("preflight answer, usage or engine timings failed validation")
        gpu = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.free",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True,
                             check=True, env=env)
        (RUNS / "preflight-gpu.txt").write_text(gpu.stdout, encoding="utf-8")
        free = int(gpu.stdout.split(",")[1].strip())
        if free < 1100:
            raise RuntimeError(f"only {free} MiB GPU memory free after preflight")
        save_status("preflight-passed", gpu_free_mib=free,
                    cache_n=timings.get("cache_n"), output=content)
    finally:
        stop(proc)


def main():
    RUNS.mkdir(parents=True, exist_ok=True)
    if health() is not None:
        raise RuntimeError(f"port {PORT} already has a server; it was left untouched")
    required = [CUDA_BIN / name for name in ("cublas64_13.dll", "cublasLt64_13.dll")]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError("missing CUDA DLLs: " + ", ".join(missing))
    cfg = json.loads(SOURCE.read_text(encoding="utf-8"))
    cache_index = cfg["args"].index("--expert-cache") + 1
    cfg["args"][cache_index] = "1500"
    cfg["port"] = PORT
    cfg["log"] = str(RUNS / "server.engine.log")
    config_path = RUNS / "benchmark.config.json"
    config_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(Path(cfg["exe"]).parent), str(CUDA_BIN), env.get("PATH", "")))
    (RUNS / "source-revision.txt").write_text(
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip() + "\n",
        encoding="utf-8")
    preflight(config_path, env)
    call("community-suite", [sys.executable, str(ROOT / "tools/strata_bench.py"),
                             "--config", str(config_path), "--port", str(PORT),
                             "--runs", "3", "--clients", "4", "--long",
                             "--out", str(RUNS / "community-results")], env)
    proc = None
    try:
        save_status("standard-start")
        proc, _ = start_server(config_path, env, "standard")
        call("standard-suite", [sys.executable, str(ROOT / "strata.py"), "bench", "run",
                                "--url", URL, "--optional-concurrency", "--track", "custom",
                                "--track-notes", "local 0.1.58 source build, existing IQ3_S config",
                                "--quantization", "IQ3_S", "--out", str(RUNS / "standard-results")], env)
    finally:
        stop(proc)
    save_status("phase1-finished", note="Review both suites before planning long-context extensions")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        save_status("failed", error=str(exc), traceback=traceback.format_exc())
        raise
