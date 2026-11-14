"""A controlled two-by-two I1 check for thinking and temperature."""

import datetime as dt
import json
import os
from pathlib import Path
import traceback

import run_phase1 as base
from run_diagnostic import send, write
import run_diagnostic as diag


OUT = Path(__file__).resolve().parent / "factor-runs"
base.RUNS = OUT
base.PORT = 18192
base.URL = "http://127.0.0.1:18192"
diag.OUT = OUT


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if base.health() is not None:
        raise RuntimeError("factor-check port already occupied")
    cfg = json.loads((OUT.parent / "diagnostic-runs/mtp-path-off.config.json").read_text(encoding="utf-8"))
    cfg["port"] = base.PORT
    cfg["log"] = str(OUT / "server.log")
    path = OUT / "config.json"
    write(path.name, cfg)
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(Path(cfg["exe"]).parent), str(base.CUDA_BIN), env.get("PATH", "")))
    fixture = json.loads((base.ROOT / "bench/prompts/standard-v1/requests/sanity-I1.json").read_text(encoding="utf-8"))
    proc = None
    rows = []
    try:
        base.save_status("loading")
        proc, ready = base.start_server(path, env, "factor")
        for thinking, temperature in ((False, 0.0), (False, 1.0),
                                      (True, 0.0), (True, 1.0)):
            for repetition in (1, 2):
                body = {"model": ready["model"], "messages": fixture["messages"],
                        "stream": False, "seed": repetition, "max_tokens": 2048,
                        "temperature": temperature, "top_p": 0.95, "top_k": 20,
                        "min_p": 0.0, "presence_penalty": 0.0,
                        "repetition_penalty": 1.0,
                        "reasoning_effort": "xhigh" if thinking else "none",
                        "reasoning_budget_tokens": 0,
                        "chat_template_kwargs": {"enable_thinking": thinking,
                                                 "preserve_thinking": thinking}}
                base.save_status("running", thinking=thinking, temperature=temperature,
                                 repetition=repetition, completed=len(rows))
                answer = send(body)
                rows.append({"thinking": thinking, "temperature": temperature,
                             "repetition": repetition, "request": body, "response": answer,
                             "at": dt.datetime.now().astimezone().isoformat()})
                write("responses.json", rows)
    finally:
        base.stop(proc)
    base.save_status("finished", requests=len(rows))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        base.save_status("failed", error=str(exc), traceback=traceback.format_exc())
        raise
