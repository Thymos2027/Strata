"""Continue remaining pack and smoke work without overwriting the failed IQ2 run."""

import prepare_and_smoke as work


work.OUT = work.OUT.parent / "remaining-preparation-runs"
work.QUANTS = ("IQ3_XXS", "IQ3_S")


if __name__ == "__main__":
    try:
        work.main()
    except Exception as exc:
        import traceback
        work.status("failed", error=str(exc), traceback=traceback.format_exc())
        raise
