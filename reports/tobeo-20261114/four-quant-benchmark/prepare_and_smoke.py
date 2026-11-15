"""Prepare three native packs and run bounded quality/resource smoke checks."""

import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import urllib.request


ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent / "preparation-runs"
MODEL_ROOT = Path(r"D:\Models\Qwen")
SOURCE = ROOT / "build-native-baseline/merge-c4d90462/qwen38.config.json"
CUDA_BIN = ROOT / "build-native-baseline/toolchains/cuda-13.2.0/bin/x64"
PORT = 18194
URL = f"http://127.0.0.1:{PORT}"
QUANTS = ("Q2_0", "IQ2_XS", "IQ3_XXS", "IQ3_S")
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def write(name, data):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def status(phase, **kw):
    write("status.json", {"phase": phase, "at": dt.datetime.now().astimezone().isoformat(), **kw})


def get_health():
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


def request(model, prompt):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "stream": False, "temperature": 0, "max_tokens": 96,
            "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as response:
        return {"request": body, "response": json.load(response)}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if get_health() is not None:
        raise RuntimeError(f"port {PORT} occupied; existing service preserved")
    for dll in ("cublas64_13.dll", "cublasLt64_13.dll"):
        if not (CUDA_BIN / dll).is_file():
            raise RuntimeError("missing CUDA DLL " + dll)
    base = json.loads(SOURCE.read_text(encoding="utf-8"))
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(Path(base["exe"]).parent), str(CUDA_BIN), env.get("PATH", "")))
    manifest = json.loads((ROOT / "reports/tobeo-20261112/qwen38-four-quants/manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        path = Path(entry["destination"])
        if not path.is_file() or path.stat().st_size != entry["size"]:
            raise RuntimeError("model file missing or wrong size: " + str(path))
    results = []
    for quant in QUANTS:
        folder = MODEL_ROOT / f"Qwen3.8-Flash-Next-GSQ-RCO-{quant}"
        first = folder / f"Qwen3.8-Flash-Next-GSQ-RCO-{quant}-00001-of-00002.gguf"
        second = folder / f"Qwen3.8-Flash-Next-GSQ-RCO-{quant}-00002-of-00002.gguf"
        pack = folder / "strata-pack"
        if quant != "IQ3_S":
            status("packing", quant=quant, completed=results)
            with (OUT / f"{quant}.pack.stdout.log").open("w", encoding="utf-8") as stdout, \
                 (OUT / f"{quant}.pack.stderr.log").open("w", encoding="utf-8") as stderr:
                rc = subprocess.run([sys.executable, str(ROOT / "tools/iq_pack.py"),
                                     "--gguf", str(first), "--out", str(pack)],
                                    cwd=ROOT, env=env, stdout=stdout, stderr=stderr,
                                    creationflags=FLAGS, check=False).returncode
            if rc:
                raise RuntimeError(f"{quant} pack exited {rc}")
        for name in ("index.txt", "native_experts.txt", "conversions.json", "tokenizer/vocab.json",
                     "tokenizer/chat_template.jinja"):
            if not (pack / name).is_file():
                raise RuntimeError(f"{quant} pack missing {name}")
        cfg = json.loads(json.dumps(base))
        args = cfg["args"]
        for flag, value in (("--pack", pack), ("--native", first), ("--ple-gguf", second),
                            ("--expert-cache", "1500")):
            args[args.index(flag) + 1] = str(value)
        args.extend(["--prompt-cache", "0"])
        cfg["model_name"] = f"qwen3.8-flash-next-{quant.lower()}"
        cfg["tokenizer"] = str(pack / "tokenizer")
        cfg["port"] = PORT
        cfg["log"] = str(OUT / f"{quant}.server.log")
        config_path = OUT / f"{quant}.config.json"
        write(config_path.name, cfg)
        proc = None
        try:
            status("loading", quant=quant, completed=results)
            with (OUT / f"{quant}.engine.log").open("w", encoding="utf-8") as log:
                proc = subprocess.Popen([sys.executable, str(ROOT / "serve/server.py"),
                                         "--engine", "strata", "--config", str(config_path),
                                         "--port", str(PORT)], cwd=ROOT, env=env,
                                        stdout=log, stderr=subprocess.STDOUT, creationflags=FLAGS)
            deadline = time.monotonic() + 1800
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"{quant} engine exited {proc.returncode}")
                health = get_health()
                if health and health.get("status") == "ok" and health.get("loaded"):
                    break
                time.sleep(3)
            else:
                raise RuntimeError(f"{quant} load timeout")
            status("smoke", quant=quant, completed=results)
            arithmetic = request(health["model"], "Return only the result of 17 times 19.")
            instruction = request(health["model"],
                                  "Return only a JSON object with ok set to true and count set to the integer 3. No other keys.")
            gpu = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used,memory.free",
                                            "--format=csv,noheader,nounits"], text=True, env=env)
            log_text = (OUT / f"{quant}.server.log").read_text(encoding="utf-8", errors="replace")
            slots = re.findall(r"expert cache (\d+) slots", log_text)
            row = {"quant": quant, "health": health, "arithmetic": arithmetic,
                   "instruction": instruction, "gpu_used_free_mib": gpu.strip(),
                   "actual_expert_slots": int(slots[-1]) if slots else None}
            write(f"{quant}.smoke.json", row)
            a = (arithmetic["response"]["choices"][0].get("message") or {}).get("content") or ""
            b = (instruction["response"]["choices"][0].get("message") or {}).get("content") or ""
            try:
                instruction_ok = json.loads(b) == {"ok": True, "count": 3}
            except ValueError:
                instruction_ok = False
            free = int(gpu.split(",")[1].strip())
            if a.strip() != "323" or not instruction_ok or free < 1100 or row["actual_expert_slots"] is None:
                raise RuntimeError(f"{quant} smoke gate: arithmetic={a[:40]!r}, I1={b[:80]!r}, free={free}, slots={row['actual_expert_slots']}")
            for result in (arithmetic, instruction):
                if not result["response"].get("usage") or not result["response"].get("timings"):
                    raise RuntimeError(f"{quant} lacks usage or timings")
            results.append({"quant": quant, "gpu_free_mib": free,
                            "actual_expert_slots": row["actual_expert_slots"], "passed": True})
            status("smoke-passed", quant=quant, completed=results)
        finally:
            stop(proc)
    status("preparation-finished", completed=results,
           note="Four packs and short requests passed; long matrix requires separate acceptance")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        status("failed", error=str(exc), traceback=traceback.format_exc())
        raise
