"""Detached, bounded normal-link PCIe-share comparison. Never reproduces TDR."""

import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import traceback
import urllib.request

import psutil


REPO = Path(__file__).resolve().parents[3]
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "runs"
BASE = REPO / "build-native-baseline" / "merge-c4d90462" / "qwen38.config.json"
SOURCE = REPO / "build-native-baseline" / "src-main-c4d90462"
PYTHON = Path(r"D:\Program Files\Anaconda\python.exe")
CUDA_BIN = REPO / "build-native-baseline" / "toolchains" / "cuda-13.2.0" / "bin" / "x64"
PROBE = REPO / "reports" / "tobeo-20261024" / "pcie-root-cause" / "transfer_probe.exe"
REV = "c4d90462228d18e474451528e79b340c58a00058"
PORT = 18184
ARMS = ("zero", "auto", "high", "high", "auto", "zero")
CACHE_BUDGET = 2300  # largest-blob equivalents; native profile may fit more actual experts
PROMPTS = {
    "sequence": "Print consecutive integers from 1 to 300, one number per line. No introduction or explanation.",
    "code": "Write a Python 3 module that implements a small CSV parser without importing csv. Include a docstring, a parser function, and at least twelve distinct test cases. Output code only and continue until the tests are complete.",
}
STATE = {"phase": "starting", "revision": REV, "arms": [], "started_at": None}


def stamp():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat()


def save(name, value):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def stage(phase, **fields):
    STATE.update(phase=phase, updated_at=stamp(), **fields)
    save("status.json", STATE)
    print(stamp(), phase, flush=True)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            h.update(block)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": h.hexdigest()}


def api(path, data=None, timeout=15):
    url = f"http://127.0.0.1:{PORT}{path}"
    request = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(),
        headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{PORT}"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def stop_tree(proc):
    if proc is None:
        return
    try:
        parent = psutil.Process(proc.pid)
        children = parent.children(recursive=True)
        for child in reversed(children):
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        parent.kill()
        psutil.wait_procs(children + [parent], timeout=30)
    except psutil.NoSuchProcess:
        pass


def set_arg(args, flag, value):
    i = args.index(flag)
    args[i + 1] = str(value)


def preflight():
    if subprocess.check_output(["git", "-C", str(SOURCE), "rev-parse", "HEAD"], text=True).strip() != REV:
        raise RuntimeError("source revision changed")
    if subprocess.check_output(["git", "-C", str(SOURCE), "status", "--porcelain", "--untracked-files=no"], text=True).strip():
        raise RuntimeError("source tree is modified")
    if any(p.info["name"] and p.info["name"].lower() in
           ("strata.exe", "strata-q36.exe", "strata-dsv41.exe") for p in psutil.process_iter(["name"])):
        raise RuntimeError("another Strata engine is running")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", PORT))
    cfg = json.loads(BASE.read_text(encoding="utf-8"))
    files = [Path(cfg["exe"]), PROBE]
    if not (CUDA_BIN / "cublas64_13.dll").is_file():
        raise FileNotFoundError(CUDA_BIN / "cublas64_13.dll")
    for flag in ("--native", "--ple-gguf", "--expert-profile"):
        files.append(Path(cfg["args"][cfg["args"].index(flag) + 1]))
    files.append(Path(cfg["args"][cfg["args"].index("--pack") + 1]) / "index.txt")
    mtp = Path(cfg["args"][cfg["args"].index("--mtp") + 1])
    files.extend((mtp / "dense.bin", mtp / "experts.bin"))
    for path in files:
        if not path.is_file():
            raise FileNotFoundError(path)
    stage("hashing-model-files")
    save("identity.json", {"revision": REV, "files": [digest(p) for p in files]})
    stage("checking-link")
    probe = subprocess.run([str(PROBE)], capture_output=True, text=True, timeout=180,
        creationflags=subprocess.CREATE_NO_WINDOW)
    (OUT / "probe.stdout.log").write_text(probe.stdout, encoding="utf-8")
    (OUT / "probe.stderr.log").write_text(probe.stderr, encoding="utf-8")
    if probe.returncode:
        raise RuntimeError(f"transfer probe exited {probe.returncode}")
    readings = [json.loads(line) for line in probe.stdout.splitlines() if line.startswith("{")]
    h2d = next((x["event_GBps"] for x in readings if x.get("test") == "pinned_H2D"), None)
    STATE["probe_h2d_GBps"] = h2d
    if h2d is None or not 15 <= h2d <= 35:
        raise RuntimeError(f"link is outside normal range: {h2d} GB/s")
    return cfg


def run_arm(index, arm, base):
    name = f"{index:02d}-{arm}"
    cfg = copy.deepcopy(base)
    cfg["host"] = "127.0.0.1"
    cfg["port"] = PORT
    cfg["open_browser"] = False
    cfg["log"] = str(OUT / f"{name}.engine.log")
    set_arg(cfg["args"], "--expert-cache", CACHE_BUDGET)
    set_arg(cfg["args"], "--prefill", 4096)
    set_arg(cfg["args"], "--vram-reserve-mib", 1024)
    cfg["args"] += ["--ple-io", "ram", "--conversation-cache-mib", "0"]
    cfg["args"] += [] if arm == "auto" else ["--pcie-frac", "0" if arm == "zero" else "0.55"]
    save(f"{name}.config.json", cfg)
    row = {"name": name, "arm": arm, "started_at": stamp(), "requests": []}
    STATE["arms"].append(row)
    stage("loading-" + name)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("STRATA_", "DS4_"))}
    env["PATH"] = os.pathsep.join((str(Path(cfg["exe"]).parent), str(CUDA_BIN),
        str(PYTHON.parent / "Scripts"), str(PYTHON.parent / "Library" / "bin"), env.get("PATH", "")))
    env["STRATA_COMPONENTS_DIR"] = r"D:\Models\Strata\components"
    proc = None
    try:
        with (OUT / f"{name}.stdout.log").open("wb") as stdout, (OUT / f"{name}.stderr.log").open("wb") as stderr:
            proc = subprocess.Popen([str(PYTHON), "-u", "-m", "serve.server", "--engine", "strata",
                "--config", str(OUT / f"{name}.config.json"), "--port", str(PORT)],
                cwd=SOURCE, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        row["server_pid"] = proc.pid
        stage("waiting-" + name)
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"server exited {proc.returncode}")
            try:
                health = api("/health", timeout=3)
                if health.get("loaded") and health.get("status") == "ok":
                    row["health"] = health
                    break
            except Exception:
                pass
            time.sleep(5)
        else:
            raise TimeoutError("model did not become ready")
        log = Path(cfg["log"]).read_text(encoding="utf-8", errors="replace")
        slots = re.findall(r"expert cache (\d+) slots", log)
        headroom = re.findall(r"(\d+) MiB of VRAM free with everything loaded", log)
        row["slots"] = int(slots[-1]) if slots else None
        row["startup_vram_free_mib"] = int(headroom[-1]) if headroom else None
        if row["slots"] is None or row["slots"] < 128 or row["startup_vram_free_mib"] is None or row["startup_vram_free_mib"] < 700:
            raise RuntimeError(f"placement/headroom gate: {row['slots']} slots, {row['startup_vram_free_mib']} MiB free")
        if len(STATE["arms"]) > 1 and row["slots"] != STATE["arms"][0]["slots"]:
            raise RuntimeError(f"actual slots changed: {row['slots']} vs first arm {STATE['arms'][0]['slots']}")
        stage("requesting-" + name)
        cases = {"warmup": "Say ready in one sentence.", **PROMPTS}
        for case, prompt in cases.items():
            body = {"model": cfg["model_name"], "messages": [{"role": "user", "content": prompt}],
                "temperature": 0, "max_tokens": 48 if case == "warmup" else 384,
                "stream": False, "chat_template_kwargs": {"enable_thinking": False}}
            began = time.monotonic()
            result = api("/v1/chat/completions", body, timeout=600)
            elapsed = time.monotonic() - began
            save(f"{name}.{case}.response.json", result)
            output = ((result.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            request = {"case": case, "elapsed_s": elapsed, "usage": result.get("usage"),
                "timings": result.get("timings"), "output_sha256": hashlib.sha256(output.encode()).hexdigest(),
                "output_chars": len(output)}
            row["requests"].append(request)
            stage("requesting-" + name)
            if case != "warmup" and int((result.get("usage") or {}).get("completion_tokens") or 0) < 128:
                raise RuntimeError(f"{name}/{case} produced fewer than 128 tokens")
        row["completed_at"] = stamp()
    finally:
        stop_tree(proc)
        stage("stopped-" + name)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "status.json").exists():
        raise RuntimeError("existing run status; preserve it before another run")
    STATE.update(pid=os.getpid(), started_at=stamp())
    stage("preflight")
    try:
        base = preflight()
        for i, arm in enumerate(ARMS, 1):
            run_arm(i, arm, base)
        stage("completed", finished_at=stamp())
    except BaseException as exc:
        stage("failed", error=repr(exc), traceback=traceback.format_exc(), finished_at=stamp())
        raise


if __name__ == "__main__":
    main()
