"""Complete only the sixth short-prompt arm after the long prompt failed."""

import importlib.util
import json
import os
from pathlib import Path
import traceback


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("cache_budget_original", HERE / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)

run.OUT = HERE / "runs-resume-06"
run.helper.OUT = run.OUT
run.STATE = {"phase": "starting", "revision": run.helper.REV, "arms": [], "started_at": None,
             "supplement_to": "runs/status.json", "scope": "sixth 1500-budget short request only"}
run.helper.STATE = run.STATE
run.PROMPTS = {"short": run.PROMPTS["short"]}


def main():
    run.OUT.mkdir(parents=True, exist_ok=True)
    if (run.OUT / "status.json").exists():
        raise RuntimeError("supplement status exists")
    run.STATE.update(pid=os.getpid(), started_at=run.helper.stamp())
    run.helper.stage("preflight")
    try:
        base = run.helper.preflight()
        actual = json.loads((run.OUT / "identity.json").read_text(encoding="utf-8"))
        if actual != run.EXPECTED:
            raise RuntimeError("model or binary identity changed")
        run.helper.stage("identity-and-link-checked")
        run.server(6, 1500, base)
        run.helper.stage("completed", finished_at=run.helper.stamp())
    except BaseException as exc:
        run.helper.stage("failed", error=repr(exc), traceback=traceback.format_exc(), finished_at=run.helper.stamp())
        raise


if __name__ == "__main__":
    main()
