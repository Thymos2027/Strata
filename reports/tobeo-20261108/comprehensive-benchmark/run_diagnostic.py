"""Bounded quality diagnosis after the first benchmark's 0/12 sanity result."""

import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback
import urllib.request

import run_phase1 as base


ROOT = base.ROOT
OUT = Path(__file__).resolve().parent / "diagnostic-runs"
base.RUNS = OUT
base.PORT = 18191
base.URL = "http://127.0.0.1:18191"
CASES = ["sanity-I1", "sanity-T1"]


def write(name, value):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def send(body):
    req = urllib.request.Request(base.URL + "/v1/chat/completions",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as response:
        return json.load(response)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if base.health() is not None:
        raise RuntimeError("diagnostic port already occupied")
    original = json.loads((base.RUNS.parent / "runs" / "benchmark.config.json").read_text(encoding="utf-8"))
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(Path(original["exe"]).parent), str(base.CUDA_BIN), env.get("PATH", "")))
    for needed in ("cublas64_13.dll", "cublasLt64_13.dll"):
        if not (base.CUDA_BIN / needed).is_file():
            raise RuntimeError("missing " + needed)
    fixtures = {case: json.loads((ROOT / "bench/prompts/standard-v1/requests" / (case + ".json"))
                                 .read_text(encoding="utf-8")) for case in CASES}
    rows = []
    for mtp in (True, False):
        label = "mtp-on" if mtp else "mtp-path-off"
        cfg = json.loads(json.dumps(original))
        cfg["port"] = base.PORT
        cfg["log"] = str(OUT / f"{label}.server.log")
        if not mtp:
            pos = cfg["args"].index("--mtp")
            del cfg["args"][pos:pos + 2]
        cfg["args"] += ["--prompt-cache", "0"]
        path = OUT / f"{label}.config.json"
        write(path.name, cfg)
        proc = None
        try:
            base.save_status(label + "-loading")
            proc, ready = base.start_server(path, env, label)
            for think in (False, True):
                for case in CASES:
                    fixture = fixtures[case]
                    for repetition in (1, 2):
                        body = {"model": ready["model"], "messages": fixture["messages"],
                                "tools": fixture["tools"], "tool_choice": fixture["tool_choice"],
                                "stream": False, "seed": repetition,
                                "max_tokens": 2048 if think else 256,
                                "temperature": 1.0 if think else 0,
                                "reasoning_effort": "xhigh" if think else "none",
                                "chat_template_kwargs": {"enable_thinking": think,
                                                         "preserve_thinking": think}}
                        if think:
                            body.update({"top_p": 0.95, "top_k": 20, "min_p": 0.0,
                                         "presence_penalty": 0.0, "repetition_penalty": 1.0,
                                         "reasoning_budget_tokens": 0})
                        else:
                            body.pop("tool_choice", None) if fixture["tool_choice"] is None else None
                        if body["tools"] is None:
                            body.pop("tools")
                            body.pop("tool_choice", None)
                        base.save_status("running", condition=label, thinking=think,
                                         case=case, repetition=repetition, completed=len(rows))
                        answer = send(body)
                        item = {"condition": label, "thinking": think, "case": case,
                                "repetition": repetition, "request": body, "response": answer,
                                "at": dt.datetime.now().astimezone().isoformat()}
                        rows.append(item)
                        write("responses.json", rows)
            gpu = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.free",
                                  "--format=csv,noheader,nounits"], capture_output=True,
                                 text=True, check=True, env=env)
            (OUT / f"{label}.gpu.txt").write_text(gpu.stdout, encoding="utf-8")
        finally:
            base.stop(proc)
    base.save_status("finished", requests=len(rows), note="Review output text and tool calls; no quality claim yet")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        base.save_status("failed", error=str(exc), traceback=traceback.format_exc())
        raise
