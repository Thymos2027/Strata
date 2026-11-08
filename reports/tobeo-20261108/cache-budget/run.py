"""Detached, bounded expert-cache budget comparison on the local GPU."""

import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import time
import traceback
import urllib.request


HERE = Path(__file__).resolve().parent
PRIOR = HERE.parents[1] / "tobeo-20261107" / "pcie-resilience"
spec = importlib.util.spec_from_file_location("pcie_budget_helpers", PRIOR / "run.py")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
helper.OUT = HERE / "runs"
helper.PORT = 18187
helper.STATE = {"phase": "starting", "revision": helper.REV, "arms": [], "started_at": None}
OUT, STATE = helper.OUT, helper.STATE
EXPECTED = json.loads((PRIOR / "runs" / "identity.json").read_text(encoding="utf-8"))
ORDER = (1500, 2300, 2500, 2500, 2300, 1500)
LONG_NOTE = (
    "The project reads CSV configuration files with quoted fields, doubled quote escapes, "
    "commas inside quotes, CRLF line endings, and embedded newlines inside quotes. "
    "A parser state machine has FIELD_START, UNQUOTED, QUOTED, and AFTER_QUOTE states. "
    "Input errors need a one based physical line number. A row is emitted only after an "
    "unquoted line ending. Blank physical lines do not become records. The implementation "
    "uses the Python standard library. A regression test compares complete fields and "
    "checks errors at end of input. Existing behavior must be preserved while handling "
    "malformed quotes and BOM prefixes. This paragraph is fixed workload context.\n"
)
PROMPTS = {
    "short": helper.PROMPTS["sequence"],
    "long": LONG_NOTE * 20 + "\nAfter reading the fixed context above, " + helper.PROMPTS["sequence"],
}


def gpu():
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.free,power.draw,temperature.gpu",
            "--format=csv,noheader,nounits", "-i", "0"], capture_output=True, text=True,
            timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        return {"returncode": p.returncode, "raw": p.stdout.strip(), "error": p.stderr.strip()}
    except Exception as exc:
        return {"error": repr(exc)}


def request(label, prompt, limit=384):
    body = {"model": "qwen3.8-flash-next-iq3_s", "messages": [{"role": "user", "content": prompt}],
        "temperature": 0, "max_tokens": limit, "stream": True,
        "chat_template_kwargs": {"enable_thinking": False}}
    req = urllib.request.Request(f"http://127.0.0.1:{helper.PORT}/v1/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{helper.PORT}"})
    start = time.monotonic()
    parts, ttft, last = [], None, None
    with urllib.request.urlopen(req, timeout=900) as response:
        for line in response:
            if not line.startswith(b"data: "):
                continue
            data = line[6:].strip()
            if data == b"[DONE]":
                break
            item = json.loads(data)
            if item.get("error"):
                raise RuntimeError(f"{label}: {item['error']}")
            content = item["choices"][0]["delta"].get("content") or ""
            if content and ttft is None:
                ttft = time.monotonic() - start
            parts.append(content)
            last = item
    elapsed = time.monotonic() - start
    if last is None or last["choices"][0].get("finish_reason") is None:
        raise RuntimeError(f"{label}: incomplete stream")
    content = "".join(parts)
    row = {"name": label, "at": helper.stamp(), "elapsed_s": elapsed, "ttft_s": ttft,
        "usage": last.get("usage"), "timings": last.get("timings"),
        "finish_reason": last["choices"][0]["finish_reason"],
        "output_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "output_chars": len(content), "gpu_after": gpu()}
    helper.save(f"{label}.response.json", {"request": body, "result": row, "content": content})
    if ttft is None or not row["usage"] or not row["timings"]:
        raise RuntimeError(f"{label}: missing first token, usage or timings")
    return row


def server(index, budget, base):
    name = f"{index:02d}-budget-{budget}"
    cfg = copy.deepcopy(base)
    cfg["host"], cfg["port"], cfg["open_browser"] = "127.0.0.1", helper.PORT, False
    cfg["log"] = str(OUT / f"{name}.engine.log")
    for flag, value in (("--expert-cache", budget), ("--prefill", 4096), ("--vram-reserve-mib", 1024)):
        helper.set_arg(cfg["args"], flag, value)
    cfg["args"] += ["--ple-io", "ram", "--conversation-cache-mib", "0", "--prompt-cache", "0"]
    helper.save(f"{name}.config.json", cfg)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("STRATA_", "DS4_"))}
    env["PATH"] = os.pathsep.join((str(Path(cfg["exe"]).parent), str(helper.CUDA_BIN),
        str(helper.PYTHON.parent / "Scripts"), str(helper.PYTHON.parent / "Library" / "bin"), env.get("PATH", "")))
    env["STRATA_COMPONENTS_DIR"] = r"D:\Models\Strata\components"
    with (OUT / f"{name}.stdout.log").open("wb") as stdout, (OUT / f"{name}.stderr.log").open("wb") as stderr:
        proc = subprocess.Popen([str(helper.PYTHON), "-u", "-m", "serve.server", "--engine", "strata",
            "--config", str(OUT / f"{name}.config.json"), "--port", str(helper.PORT)],
            cwd=helper.SOURCE, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    row = {"name": name, "budget": budget, "started_at": helper.stamp(), "server_pid": proc.pid,
        "requests": []}
    STATE["arms"].append(row)
    helper.stage(f"loading-{name}")
    try:
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"{name}: server exited {proc.returncode}")
            try:
                health = helper.api("/health", timeout=3)
                if health.get("loaded") and health.get("status") == "ok":
                    row["health"] = health
                    break
            except Exception:
                pass
            time.sleep(5)
        else:
            raise TimeoutError(f"{name}: engine did not load")
        log = Path(cfg["log"]).read_text(encoding="utf-8", errors="replace")
        slots = re.findall(r"expert cache (\d+) slots", log)
        free = re.findall(r"(\d+) MiB of VRAM free with everything loaded", log)
        row["slots"] = int(slots[-1]) if slots else None
        row["startup_free_mib"] = int(free[-1]) if free else None
        row["gpu_loaded"] = gpu()
        if row["slots"] is None or row["startup_free_mib"] is None or row["startup_free_mib"] < 1100:
            raise RuntimeError(f"{name}: placement gate ({row['slots']} slots, {row['startup_free_mib']} MiB free)")
        helper.stage(f"requesting-{name}")
        for case, prompt in (("warmup", "Say ready in one sentence."), *PROMPTS.items()):
            result = request(f"{name}-{case}", prompt, 48 if case == "warmup" else 384)
            row["requests"].append(result)
            helper.stage(f"requesting-{name}")
            if case == "long" and result["usage"]["prompt_tokens"] < 2000:
                raise RuntimeError(f"{name}: long prompt only {result['usage']['prompt_tokens']} tokens")
            if case != "warmup" and result["usage"]["completion_tokens"] < 128:
                raise RuntimeError(f"{name}-{case}: unexpectedly short output")
        row["completed_at"] = helper.stamp()
        return row
    finally:
        helper.stop_tree(proc)
        helper.stage(f"stopped-{name}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "status.json").exists():
        raise RuntimeError("existing status; preserve it before another run")
    STATE.update(pid=os.getpid(), started_at=helper.stamp())
    helper.stage("preflight")
    try:
        base = helper.preflight()
        if json.loads((OUT / "identity.json").read_text(encoding="utf-8")) != EXPECTED:
            raise RuntimeError("model/binary identity changed")
        helper.stage("checked-identity-and-link")
        for index, budget in enumerate(ORDER, 1):
            server(index, budget, base)
        helper.stage("completed", finished_at=helper.stamp())
    except BaseException as exc:
        helper.stage("failed", error=repr(exc), traceback=traceback.format_exc(), finished_at=helper.stamp())
        raise


if __name__ == "__main__":
    main()
