"""Detached, bounded same-server request-drift experiment."""

import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import urllib.request

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parents[1] / "tobeo-20261107" / "pcie-resilience"
spec = importlib.util.spec_from_file_location("pcie_prior_runner", PRIOR / "run.py")
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)

prior.OUT = HERE / "runs"
prior.PORT = 18185
prior.STATE = {"phase": "starting", "revision": prior.REV, "runs": [], "started_at": None}
OUT = prior.OUT
STATE = prior.STATE
PROBE_PROMPT = prior.PROMPTS["sequence"]
EXPECTED = json.loads((PRIOR / "runs" / "identity.json").read_text(encoding="utf-8"))


def gpu():
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.free,power.draw,temperature.gpu",
            "--format=csv,noheader,nounits", "-i", "0"], capture_output=True, text=True,
            timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        return {"returncode": p.returncode, "raw": p.stdout.strip(), "error": p.stderr.strip()}
    except Exception as exc:
        return {"error": repr(exc)}


def request(name, messages, max_tokens=384):
    body = {"model": "qwen3.8-flash-next-iq3_s", "messages": messages, "temperature": 0,
        "max_tokens": max_tokens, "stream": True, "chat_template_kwargs": {"enable_thinking": False}}
    wire = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{prior.PORT}/v1/chat/completions", data=wire,
        headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{prior.PORT}"})
    began = time.monotonic()
    parts, reasoning, last, ttft = [], [], None, None
    with urllib.request.urlopen(req, timeout=900) as response:
        for line in response:
            if not line.startswith(b"data: "):
                continue
            data = line[6:].strip()
            if data == b"[DONE]":
                break
            item = json.loads(data)
            if item.get("error"):
                raise RuntimeError(f"{name}: {item['error']}")
            delta = item["choices"][0]["delta"]
            content = delta.get("content") or ""
            if content and ttft is None:
                ttft = time.monotonic() - began
            parts.append(content)
            reasoning.append(delta.get("reasoning_content") or "")
            last = item
    elapsed = time.monotonic() - began
    if last is None or last["choices"][0].get("finish_reason") is None:
        raise RuntimeError(f"{name}: stream ended without finish reason")
    content = "".join(parts)
    row = {"name": name, "at": prior.stamp(), "elapsed_s": elapsed, "ttft_s": ttft,
        "usage": last.get("usage"), "timings": last.get("timings"),
        "finish_reason": last["choices"][0]["finish_reason"],
        "output_sha256": hashlib.sha256(content.encode()).hexdigest(), "output_chars": len(content),
        "gpu_after": gpu()}
    prior.save(f"{name}.response.json", {"request": body, "result": row, "content": content,
        "reasoning": "".join(reasoning)})
    if ttft is None or not row["timings"] or not row["usage"]:
        raise RuntimeError(f"{name}: missing first content, timings or usage")
    return row, content


def server(label, base):
    cfg = copy.deepcopy(base)
    cfg["host"], cfg["port"], cfg["open_browser"] = "127.0.0.1", prior.PORT, False
    cfg["log"] = str(OUT / f"{label}.engine.log")
    for flag, value in (("--expert-cache", 2300), ("--prefill", 4096), ("--vram-reserve-mib", 1024)):
        prior.set_arg(cfg["args"], flag, value)
    cfg["args"] += ["--ple-io", "ram", "--conversation-cache-mib", "0"]
    prior.save(f"{label}.config.json", cfg)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("STRATA_", "DS4_"))}
    env["PATH"] = os.pathsep.join((str(Path(cfg["exe"]).parent), str(prior.CUDA_BIN),
        str(prior.PYTHON.parent / "Scripts"), str(prior.PYTHON.parent / "Library" / "bin"), env.get("PATH", "")))
    env["STRATA_COMPONENTS_DIR"] = r"D:\Models\Strata\components"
    with (OUT / f"{label}.stdout.log").open("wb") as stdout, (OUT / f"{label}.stderr.log").open("wb") as stderr:
        proc = subprocess.Popen([str(prior.PYTHON), "-u", "-m", "serve.server", "--engine", "strata",
            "--config", str(OUT / f"{label}.config.json"), "--port", str(prior.PORT)],
            cwd=prior.SOURCE, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        row = {"name": label, "server_pid": proc.pid, "started_at": prior.stamp(), "requests": []}
        STATE["runs"].append(row)
        prior.stage(f"loading-{label}")
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"{label}: server exited {proc.returncode}")
            try:
                health = prior.api("/health", timeout=3)
                if health.get("loaded") and health.get("status") == "ok":
                    row["health"] = health
                    break
            except Exception:
                pass
            time.sleep(5)
        else:
            raise TimeoutError(f"{label}: model did not load")
        log = Path(cfg["log"]).read_text(encoding="utf-8", errors="replace")
        slots = re.findall(r"expert cache (\d+) slots", log)
        free = re.findall(r"(\d+) MiB of VRAM free with everything loaded", log)
        row["slots"] = int(slots[-1]) if slots else None
        row["startup_vram_free_mib"] = int(free[-1]) if free else None
        row["gpu_loaded"] = gpu()
        if row["slots"] is None or row["slots"] < 128 or row["startup_vram_free_mib"] is None or row["startup_vram_free_mib"] < 700:
            raise RuntimeError(f"{label}: placement/headroom gate failed: {row['slots']}, {row['startup_vram_free_mib']}")
        if len(STATE["runs"]) > 1 and row["slots"] != STATE["runs"][0]["slots"]:
            raise RuntimeError(f"{label}: actual slots changed")
        return proc, row
    except BaseException:
        prior.stop_tree(proc)
        raise


def add(row, name, messages, max_tokens=384):
    result, content = request(name, messages, max_tokens)
    row["requests"].append(result)
    prior.stage(f"requesting-{name}")
    return result, content


def probe(row, name, expected):
    result, _ = add(row, name, [{"role": "user", "content": PROBE_PROMPT}])
    if result["usage"]["completion_tokens"] != 384 or result["output_sha256"] != expected:
        raise RuntimeError(f"{name}: probe output identity changed")
    # --conversation-cache-mib 0 does not disable prompt checkpoints. Reused
    # prefix tokens are recorded; decode remains comparable for identical output.


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "status.json").exists():
        raise RuntimeError("existing status; preserve previous run")
    STATE.update(pid=os.getpid(), started_at=prior.stamp())
    prior.stage("preflight")
    try:
        base = prior.preflight()
        actual = json.loads((OUT / "identity.json").read_text(encoding="utf-8"))
        if actual != EXPECTED:
            raise RuntimeError("model/binary identity differs from 2026-11-07 run")
        prior.stage("checked-identity-and-link")
        expected_sha = "7b214da29633c1412c0f82ae0e00613d41538ed359495fbd63a0235159cb8ab8"
        for label in ("continuous", "restarted"):
            proc = None
            try:
                proc, row = server(label, base)
                add(row, f"{label}-warmup", [{"role": "user", "content": "Say ready in one sentence."}], 48)
                probe(row, f"{label}-cold-probe", expected_sha)
                for i in range(3):
                    probe(row, f"{label}-stabilize-{i + 1:02d}", expected_sha)
                for i in range(3):
                    probe(row, f"{label}-baseline-{i + 1:02d}", expected_sha)
                if label == "continuous":
                    history = [{"role": "system", "content": "You are a coding assistant. Keep the working plan consistent across turns. Answer each task with concrete Python code or checks. Do not refer to earlier requests unless needed."}]
                    tasks = [
                        "Draft a Python function that parses a CSV row with quoted fields and escaped quotes. Include examples and edge cases.",
                        "Add a streaming parser for multiple CSV lines. Handle CRLF and embedded newlines in quoted fields.",
                        "Write twelve tests for the parser, including empty fields, commas and quote escaping.",
                        "Review the parser for malformed input and add explicit error messages with line numbers.",
                        "Refactor the parser into a small state machine and explain each transition in comments.",
                        "Add property style tests for round trip encoding and decoding using only the standard library.",
                    ]
                    for i in range(1, 25):
                        task = tasks[(i - 1) % len(tasks)] + f" This is iteration {i}; provide a revised implementation or a new test scenario."
                        history.append({"role": "user", "content": task})
                        result, content = add(row, f"agent-{i:02d}", history)
                        if result["usage"]["completion_tokens"] < 64 or content.startswith("An error occurred while processing this response."):
                            result["quality_flag"] = "short_or_error_like_answer"
                            prior.stage(f"quality-flag-agent-{i:02d}")
                        history.append({"role": "assistant", "content": content})
                        if i % 4 == 0:
                            probe(row, f"checkpoint-{i:02d}", expected_sha)
            finally:
                prior.stop_tree(proc)
                prior.stage(f"stopped-{label}")
        prior.stage("completed", finished_at=prior.stamp())
    except BaseException as exc:
        prior.stage("failed", error=repr(exc), traceback=traceback.format_exc(), finished_at=prior.stamp())
        raise


if __name__ == "__main__":
    main()
