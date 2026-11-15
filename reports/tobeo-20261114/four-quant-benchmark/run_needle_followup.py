"""Fill only needle cases skipped or interrupted in the 2026-11-15 run."""

import datetime as dt
import json
from pathlib import Path
import traceback

import run_comprehensive as work


work.OUT = Path(__file__).resolve().parent / "needle-followup-runs"
work.OUT.mkdir(exist_ok=True)
work.RUN_ID = dt.datetime.now().strftime("needle-followup-%Y%m%d-%H%M%S")
work.COUNTS = {}


def main() -> None:
    if work.health() is not None:
        raise RuntimeError(f"port {work.PORT} occupied; preserving existing server")
    plan = [("Q2_0", 262144, "256k", "needles-256k"),
            ("IQ2_XS", 262144, "256k", "needles-256k"),
            ("IQ3_XXS", 131072, "32k,128k", "needles-128k-utf8"),
            ("IQ3_XXS", 262144, "256k", "needles-256k"),
            ("IQ3_S", 262144, "256k", "needles-256k")]
    work.write(work.OUT / "run-plan.json", {"run_id": work.RUN_ID,
               "original": "../comprehensive-runs", "plan": plan,
               "reason": "262k label exceeded context; IQ3_XXS failed while printing GBK text"})
    for quant, context, lengths, label in plan:
        proc = None
        try:
            config = work.cfg_for(quant, context, label)
            proc, _ = work.start(quant, label, config)
            work.measure(quant, "warmup", label, f"[{work.RUN_ID}-{quant}] Return the integer 7.", 16)
            work.status("measuring", quant=quant, stage=label)
            work.run_needle(quant, lengths, label)
            data = work.OUT / quant / f"{label}.json"
            if data.exists():
                rows = json.loads(data.read_text(encoding="utf-8"))
                work.add(quant, "summary", {"label": label, "attempted": len(rows),
                          "found": sum(bool(x.get("found")) for x in rows)})
        except Exception as exc:
            work.add(quant, "failures", {"label": label, "error": repr(exc),
                                         "traceback": traceback.format_exc()})
        finally:
            work.stop(proc)
    work.status("finished")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        work.status("failed", error=repr(exc), traceback=traceback.format_exc())
        raise
