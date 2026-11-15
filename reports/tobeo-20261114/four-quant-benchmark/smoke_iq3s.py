"""Run the remaining IQ3_S smoke without overwriting earlier failures."""

import prepare_and_smoke as work


work.OUT = work.OUT.parent / "iq3s-preparation-runs"
work.QUANTS = ("IQ3_S",)


if __name__ == "__main__":
    try:
        work.main()
    except Exception as exc:
        import traceback
        work.status("failed", error=str(exc), traceback=traceback.format_exc())
        raise
