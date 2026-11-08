"""Pilot-gated, bounded agent-workload drift experiment."""

import importlib.util
import json
import os
from pathlib import Path
import statistics
import traceback


HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "request-drift"
spec = importlib.util.spec_from_file_location("request_drift_previous", OLD / "run.py")
drift = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drift)

OUT = HERE / "runs"
drift.OUT = OUT
drift.prior.OUT = OUT
drift.prior.PORT = 18186
drift.STATE = {"phase": "starting", "revision": drift.prior.REV, "runs": [], "started_at": None}
drift.prior.STATE = drift.STATE
STATE = drift.STATE
EXPECTED_SHA = "7b214da29633c1412c0f82ae0e00613d41538ed359495fbd63a0235159cb8ab8"

SYSTEM = (
    "You are a coding assistant reviewing a local Python CSV parser. Reply in plain text, "
    "without code fences, in three short bullets. Give one concrete diagnosis, one minimal "
    "change, and one test. Keep the whole answer under 100 words. Complete every bullet."
)
CONTEXT = (
    "Repository context: This is a Python 3 package for reading configuration CSV files. "
    "The parser accepts comma separated fields, double quoted fields, doubled quotes inside "
    "quoted fields, CRLF line endings, and embedded newlines only inside quotes. It exposes "
    "parse_rows(text) yielding lists of strings. Blank physical lines must not silently become "
    "data rows. Invalid quoting raises ParseError with a one based physical line number. "
    "The package uses only the standard library and the public behavior must remain stable. "
    "The current implementation has a state enum for FIELD_START, UNQUOTED, QUOTED, and "
    "AFTER_QUOTE. It accumulates the current field in a list, appends a row at an unquoted "
    "line ending, and has a helper to normalize CRLF. A previous patch introduced a bug "
    "around transitions or line accounting. We want the smallest safe correction and a "
    "focused regression test, not a rewrite or a new dependency."
)
SCENARIOS = (
    "A quoted field contains a comma, then a doubled quote, then CRLF. The next field begins immediately after the closing quote. Check quote handling.",
    "An unquoted field ends at CRLF. The line counter increments twice and ParseError points one line too far ahead. Check newline accounting.",
    "An empty quoted field is followed by a comma and another empty field. The parser drops the first empty field. Check field finalization.",
    "The input ends inside a quoted field. The parser yields a partial row instead of reporting an error. Check end of input handling.",
    "A quote appears after plain unquoted text. The parser accepts it as a new quoted field. Check the state transition and error boundary.",
    "A file begins with a UTF-8 BOM and a quoted first field. The BOM becomes data. Decide the narrowest place to handle that input.",
)


def task(i):
    return (f"Review step {i} of this coding-agent session. {CONTEXT} "
            f"Current issue: {SCENARIOS[(i - 1) % len(SCENARIOS)]} "
            "Return the diagnosis, minimal change, and regression test in the requested three short bullets.")


def history():
    return [{"role": "system", "content": SYSTEM}]


def valid_agent(row, content):
    n = row["usage"]["completion_tokens"]
    return (row["finish_reason"] == "stop" and n >= 20 and n <= 256
            and len(content.strip()) >= 70 and "```" not in content
            and "An error occurred while processing" not in content)


def agent_turn(run, chat, i, label):
    chat.append({"role": "user", "content": task(i)})
    row, content = drift.add(run, f"{label}-agent-{i:02d}", chat, 256)
    row["quality_valid"] = valid_agent(row, content)
    drift.prior.stage(f"checked-{label}-agent-{i:02d}")
    if not row["quality_valid"]:
        raise RuntimeError(f"{label} agent {i}: invalid answer ({row['usage']['completion_tokens']} tokens, {row['finish_reason']})")
    chat.append({"role": "assistant", "content": content})
    return row


def baseline(run, label):
    drift.add(run, f"{label}-warmup", [{"role": "user", "content": "Say ready in one sentence."}], 48)
    drift.probe(run, f"{label}-cold-probe", EXPECTED_SHA)
    for i in range(1, 4):
        drift.probe(run, f"{label}-stabilize-{i:02d}", EXPECTED_SHA)
    for i in range(1, 4):
        drift.probe(run, f"{label}-baseline-{i:02d}", EXPECTED_SHA)


def run_server(label, base, work):
    proc = None
    try:
        proc, row = drift.server(label, base)
        work(row)
        row["completed_at"] = drift.prior.stamp()
        drift.prior.stage(f"finished-{label}")
        return row
    finally:
        drift.prior.stop_tree(proc)
        drift.prior.stage(f"stopped-{label}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "status.json").exists():
        raise RuntimeError("existing status; preserve prior run")
    STATE.update(pid=os.getpid(), started_at=drift.prior.stamp())
    drift.prior.stage("preflight")
    try:
        base = drift.prior.preflight()
        actual = json.loads((OUT / "identity.json").read_text(encoding="utf-8"))
        if actual != drift.EXPECTED:
            raise RuntimeError("model or binary identity changed")
        drift.prior.stage("identity-and-link-checked")

        def pilot(row):
            chat = history()
            for i in range(1, 7):
                agent_turn(row, chat, i, "pilot")
            row["last_prompt_tokens"] = row["requests"][-1]["usage"]["prompt_tokens"]

        run_server("pilot", base, pilot)
        drift.prior.stage("pilot-passed")

        def continuous(row):
            baseline(row, "continuous")
            chat = history()
            for i in range(1, 25):
                agent_turn(row, chat, i, "continuous")
                if i % 4 == 0:
                    drift.probe(row, f"checkpoint-{i:02d}", EXPECTED_SHA)
            row["last_prompt_tokens"] = next(r for r in row["requests"] if r["name"] == "continuous-agent-24")["usage"]["prompt_tokens"]
            if row["last_prompt_tokens"] < 6000:
                raise RuntimeError(f"continuous workload only reached {row['last_prompt_tokens']} prompt tokens")

        full = run_server("continuous", base, continuous)
        base_rows = [r for r in full["requests"] if r["name"].startswith("continuous-baseline-")]
        checks = [r for r in full["requests"] if r["name"].startswith("checkpoint-")]
        base_speeds = [r["timings"]["predicted_per_second"] for r in base_rows]
        late = [r["timings"]["predicted_per_second"] for r in checks[-3:]]
        threshold = 0.85 * statistics.median(base_speeds)
        candidate = all(x < threshold and x < min(base_speeds) for x in late)
        STATE["drift_rule"] = {"baseline": base_speeds, "late": late, "threshold": threshold, "candidate": candidate}
        drift.prior.stage("drift-rule-evaluated")
        if candidate:
            run_server("restarted", base, lambda row: baseline(row, "restarted"))
        drift.prior.stage("completed", finished_at=drift.prior.stamp())
    except BaseException as exc:
        drift.prior.stage("failed", error=repr(exc), traceback=traceback.format_exc(), finished_at=drift.prior.stamp())
        raise


if __name__ == "__main__":
    main()
