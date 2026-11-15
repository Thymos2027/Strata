"""Bounded IQ2_XS quality diagnosis; preserve the failed preparation run."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

import prepare_and_smoke as prep


HERE = Path(__file__).resolve().parent
ORIGINAL = HERE / "preparation-runs/IQ2_XS.config.json"
MANIFEST = prep.ROOT / "reports/tobeo-20261112/qwen38-four-quants/manifest.json"
prep.OUT = HERE / "iq2-diagnostic-runs"
prep.PORT = 18195
prep.URL = "http://127.0.0.1:18195"


def main():
    cfg0 = json.loads(ORIGINAL.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for item in manifest["files"]:
        if item["quant"] != "IQ2_XS":
            continue
        prep.status("hashing", file=item["name"])
        with Path(item["destination"]).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != item["sha256"]:
            raise RuntimeError(f"{item['name']} SHA-256 mismatch")
    if prep.get_health() is not None:
        raise RuntimeError("port 18195 already in use")
    for dll in ("cublas64_13.dll", "cublasLt64_13.dll"):
        if not (prep.CUDA_BIN / dll).is_file():
            raise RuntimeError("missing " + dll)
    rows = []
    for label, changes in (("mtp-path-off", {}),
                           ("mtp-path-off-route0", {"STRATA_ROUTE_TAIL_SKIP": "0"}),
                           ("mtp-path-off-route0-cpu0", {"STRATA_ROUTE_TAIL_SKIP": "0",
                                                        "STRATA_PREFILL_CPU_SHARE": "0"})):
        cfg = json.loads(json.dumps(cfg0))
        at = cfg["args"].index("--mtp")
        del cfg["args"][at:at + 2]
        cfg["port"] = prep.PORT
        cfg["log"] = str(prep.OUT / f"{label}.server.log")
        config = prep.OUT / f"{label}.config.json"
        prep.write(config.name, cfg)
        env = os.environ.copy()
        env["PATH"] = os.pathsep.join((str(Path(cfg["exe"]).parent), str(prep.CUDA_BIN), env.get("PATH", "")))
        env.update(changes)
        proc = None
        try:
            prep.status("loading", condition=label, completed=rows)
            with (prep.OUT / f"{label}.engine.log").open("w", encoding="utf-8") as log:
                proc = subprocess.Popen([sys.executable, str(prep.ROOT / "serve/server.py"),
                                         "--engine", "strata", "--config", str(config),
                                         "--port", str(prep.PORT)], cwd=prep.ROOT, env=env,
                                        stdout=log, stderr=subprocess.STDOUT,
                                        creationflags=prep.FLAGS)
            end = time.monotonic() + 1800
            while time.monotonic() < end:
                if proc.poll() is not None:
                    raise RuntimeError(f"{label} exited {proc.returncode}")
                health = prep.get_health()
                if health and health.get("status") == "ok" and health.get("loaded"):
                    break
                time.sleep(3)
            else:
                raise RuntimeError(f"{label} load timeout")
            answers = [prep.request(health["model"], prompt) for prompt in
                       ("Return only the result of 17 times 19.",
                        "Return only a JSON object with ok set to true and count set to the integer 3. No other keys.")]
            a = (answers[0]["response"]["choices"][0]["message"].get("content") or "").strip()
            b = (answers[1]["response"]["choices"][0]["message"].get("content") or "").strip()
            try:
                good_b = json.loads(b) == {"ok": True, "count": 3}
            except ValueError:
                good_b = False
            row = {"condition": label, "environment_changes": changes, "answers": answers,
                   "arithmetic_ok": a == "323", "instruction_ok": good_b}
            rows.append(row)
            prep.write("responses.json", rows)
            prep.status("checked", condition=label, completed=[{k: v for k, v in r.items() if k != "answers"} for r in rows])
            if row["arithmetic_ok"] and row["instruction_ok"]:
                break
        finally:
            prep.stop(proc)
    prep.status("finished", completed=[{k: v for k, v in r.items() if k != "answers"} for r in rows])


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        prep.status("failed", error=str(exc), traceback=traceback.format_exc())
        raise
