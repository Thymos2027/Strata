"""Start the existing CUDA build and verify one request, leaving the server running."""
import datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8080"


def write(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def status(phase, **fields):
    write("status.json", dict(phase=phase, at=datetime.datetime.now().astimezone().isoformat(), **fields))


def main():
    proc = None
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 8080))
        cfg = json.loads((ROOT / "reports/tobeo-20261114/four-quant-benchmark/iq3s-preparation-runs/IQ3_S.config.json").read_text(encoding="utf-8"))
        cuda = ROOT / "build-native-baseline/toolchains/cuda-13.2.0/bin/x64"
        for name in ("cublas64_13.dll", "cublasLt64_13.dll"):
            if not (cuda / name).is_file():
                raise RuntimeError("Missing CUDA DLL: " + name)
        if not Path(cfg["exe"]).is_file():
            raise RuntimeError("Missing engine: " + cfg["exe"])
        cfg.update(port=8080, host="127.0.0.1", log=str(OUT / "engine.log"))
        # Normal interactive use retains prompt reuse; benchmark settings disabled it.
        i = cfg["args"].index("--prompt-cache")
        del cfg["args"][i:i + 2]
        write("config.json", cfg)
        env = os.environ.copy()
        env["PATH"] = os.pathsep.join((str(Path(cfg["exe"]).parent), str(cuda), env.get("PATH", "")))
        env["PYTHONUTF8"] = "1"
        with (OUT / "server.stdout.log").open("w", encoding="utf-8") as stdout, (OUT / "server.stderr.log").open("w", encoding="utf-8") as stderr:
            proc = subprocess.Popen([sys.executable, "-u", "-m", "serve.server", "--engine", "strata", "--config", str(OUT / "config.json"), "--port", "8080"], cwd=ROOT, env=env, stdout=stdout, stderr=stderr, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        status("loading", server_pid=proc.pid, url=URL)
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"Server exited: {proc.returncode}")
            try:
                with urllib.request.urlopen(URL + "/health", timeout=3) as response:
                    health = json.load(response)
                if health.get("loaded") and health.get("status") == "ok":
                    break
            except (OSError, ValueError):
                pass
            time.sleep(3)
        else:
            raise RuntimeError("Load timeout")
        status("checking", server_pid=proc.pid, health=health)
        body = {"model": cfg["model_name"], "messages": [{"role": "user", "content": "Return only the result of 17 times 19."}], "temperature": 0, "max_tokens": 32, "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}, "stream": False}
        request = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        started = time.monotonic()
        with urllib.request.urlopen(request, timeout=180) as response:
            result = json.load(response)
        gpu = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"], text=True).strip()
        write("smoke.json", dict(health=health, request=body, response=result, elapsed_seconds=time.monotonic() - started, gpu_used_free_mib=gpu))
        if result["choices"][0]["message"]["content"].strip() != "323":
            raise RuntimeError("Smoke answer was not 323")
        status("ready", server_pid=proc.pid, url=URL, health=health, gpu_used_free_mib=gpu)
    except Exception as exc:
        if proc is not None and proc.poll() is None:
            proc.terminate()
        status("failed", error=str(exc))
        raise


if __name__ == "__main__":
    main()
