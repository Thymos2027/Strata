"""Detached, failure-isolated four-quant local benchmark. Run only on this host."""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import urllib.request

import psutil

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
OUT = HERE / "comprehensive-runs"
OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT / "tools"))
from strata_bench import chat, digest, long_prompt  # noqa: E402

BASE = json.loads((ROOT / "build-native-baseline/merge-c4d90462/qwen38.config.json").read_text(encoding="utf-8"))
CUDA = ROOT / "build-native-baseline/toolchains/cuda-13.2.0/bin/x64"
MODEL_ROOT = Path(r"D:\Models\Qwen")
PORT = 18196
URL = f"http://127.0.0.1:{PORT}"
QUANTS = ("Q2_0", "IQ2_XS", "IQ3_XXS", "IQ3_S")
SIZES = (128, 512, 1024, 4096, 32768, 64000, 127999)
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
ENV = os.environ.copy()
ENV["PATH"] = os.pathsep.join((str(Path(BASE["exe"]).parent), str(CUDA), ENV.get("PATH", "")))
RUN_ID = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
COUNTS: dict[str, dict[str, int]] = {}


def stamp() -> str:
    return dt.datetime.now().astimezone().isoformat()


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def status(phase: str, **kw: object) -> None:
    write(OUT / "status.json", {"phase": phase, "at": stamp(), "run_id": RUN_ID,
                                "pid": os.getpid(), "counts": COUNTS, **kw})
    print(stamp(), phase, kw.get("quant", ""), kw.get("stage", ""), flush=True)


def add(quant: str, stage: str, row: dict) -> None:
    path = OUT / quant / f"{stage}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": stamp(), **row}, ensure_ascii=False) + "\n")
    c = COUNTS.setdefault(quant, {})
    c[stage] = c.get(stage, 0) + 1
    status("running", quant=quant, stage=stage, last=row.get("label"))


def health() -> dict | None:
    try:
        with urllib.request.urlopen(URL + "/health", timeout=3) as r:
            return json.load(r)
    except Exception:
        return None


def gpu() -> str:
    try:
        return subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used,memory.free",
                                        "--format=csv,noheader,nounits"], text=True, timeout=12,
                                       creationflags=FLAGS).strip()
    except Exception as e:
        return f"unavailable: {e}"


def guard() -> None:
    if psutil.virtual_memory().available < 8 * 1024**3:
        raise RuntimeError("less than 8 GiB available system memory")
    parts = gpu().split(",")
    if len(parts) >= 2 and parts[1].strip().isdigit() and int(parts[1].strip()) < 850:
        raise RuntimeError("less than 850 MiB free VRAM")


def cfg_for(quant: str, context: int, label: str, *, mtp: bool = True,
            prompt_cache: bool = False, cpu_share: bool = True) -> Path:
    folder = MODEL_ROOT / f"Qwen3.8-Flash-Next-GSQ-RCO-{quant}"
    stem = f"Qwen3.8-Flash-Next-GSQ-RCO-{quant}"
    cfg = json.loads(json.dumps(BASE))
    args = cfg["args"]
    for flag, value in (("--pack", folder / "strata-pack"),
                        ("--native", folder / (stem + "-00001-of-00002.gguf")),
                        ("--ple-gguf", folder / (stem + "-00002-of-00002.gguf")),
                        ("--expert-cache", "1500"), ("--max-context", str(context))):
        args[args.index(flag) + 1] = str(value)
    if not mtp:
        at = args.index("--mtp")
        del args[at:at + 2]
    if not prompt_cache:
        args.extend(["--prompt-cache", "0"])
    cfg["port"] = PORT
    cfg["host"] = "127.0.0.1"
    cfg["model_name"] = f"qwen3.8-flash-next-{quant.lower()}"
    cfg["tokenizer"] = str(folder / "strata-pack/tokenizer")
    cfg["log"] = str(OUT / quant / f"{label}.server.log")
    path = OUT / quant / f"{label}.config.json"
    write(path, cfg)
    return path


def stop(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        parent = psutil.Process(proc.pid)
        children = parent.children(recursive=True)
        for p in [parent, *children]:
            p.terminate()
        _, alive = psutil.wait_procs([parent, *children], timeout=20)
        for p in alive:
            p.kill()
    except psutil.Error as e:
        print("stop warning:", e, flush=True)


def start(quant: str, label: str, config: Path, extra_env: dict | None = None) -> tuple[subprocess.Popen, dict]:
    if health() is not None:
        raise RuntimeError(f"port {PORT} is already serving; refusing to use an existing server")
    env = {**ENV, **(extra_env or {})}
    log = (OUT / quant / f"{label}.engine.log").open("w", encoding="utf-8")
    try:
        proc = subprocess.Popen([sys.executable, str(ROOT / "serve/server.py"), "--engine", "strata",
                                 "--config", str(config), "--port", str(PORT)], cwd=ROOT,
                                env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=FLAGS)
    finally:
        log.close()
    try:
        status("loading", quant=quant, stage=label, server_pid=proc.pid)
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"server exited {proc.returncode}")
            h = health()
            if h and h.get("status") == "ok" and h.get("loaded"):
                log_path = OUT / quant / f"{label}.server.log"
                log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
                slots = re.findall(r"expert cache (\d+) slots", log_text)
                facts = {"health": h, "gpu_used_free_mib": gpu(),
                         "ram_available_gib": round(psutil.virtual_memory().available / 1024**3, 2),
                         "actual_expert_slots": int(slots[-1]) if slots else None,
                         "server_pid": proc.pid, "config": str(config), "at": stamp()}
                write(OUT / quant / f"{label}.load.json", facts)
                guard()
                return proc, h
            time.sleep(3)
        raise RuntimeError("server load timeout")
    except Exception:
        stop(proc)
        raise


def measure(quant: str, stage: str, label: str, prompt: str, cap: int = 256,
            *, timeout: float = 1800, tools: list | None = None) -> dict:
    guard()
    raw = chat(URL, "", [{"role": "user", "content": prompt}], cap,
               False, tools=tools, timeout=timeout)
    row = {"label": label, "max_tokens": cap, "client": digest(raw), "text": raw["text"],
           "raw_usage": raw["usage"], "raw_timings": raw["timings"], "error": raw["err"],
           "gpu_used_free_mib": gpu(),
           "ram_available_gib": round(psutil.virtual_memory().available / 1024**3, 2)}
    add(quant, stage, row)
    if raw["err"]:
        raise RuntimeError(raw["err"])
    return row


def calibrate(quant: str) -> tuple[float, float]:
    points = []
    for words in (200, 800):
        row = measure(quant, "calibration", str(words), f"[{RUN_ID}-{quant}-{words}]\n" + long_prompt(words), 1)
        points.append(row["client"].get("prompt_tokens"))
    if not all(isinstance(x, int) and x > 0 for x in points) or points[1] <= points[0]:
        raise RuntimeError(f"prompt-token calibration failed: {points}")
    slope = (points[1] - points[0]) / 600
    overhead = max(0, points[0] - slope * 200)
    write(OUT / quant / "calibration.json", {"tokens_per_word": slope, "overhead": overhead})
    return slope, overhead


def prompt_for(quant: str, target: int, rep: int, slope: float, overhead: float) -> str:
    words = max(50, int((target - overhead - 30) / slope))
    return f"[bench {RUN_ID}-{quant}-{target}-{rep}]\n" + long_prompt(words)


def run_speed(quant: str, sizes: tuple[int, ...], slope: float, overhead: float) -> None:
    for target in sizes:
        for rep in range(3):
            label = f"{target}-{rep + 1}"
            try:
                row = measure(quant, "speed", label, prompt_for(quant, target, rep, slope, overhead))
                actual = row["client"].get("prompt_tokens")
                if actual and (actual > target * 1.04 or actual < target * 0.96):
                    add(quant, "notes", {"label": label, "warning": f"actual prompt {actual} differs from target {target}"})
            except Exception as e:
                add(quant, "failures", {"label": label, "error": repr(e)})
                if "memory" in str(e).lower() or "VRAM" in str(e):
                    return


def language_and_quality(quant: str, slope: float, overhead: float) -> None:
    cases = {
        "arithmetic": "Return only the result of 17 times 19.",
        "strict-json": "Return only a JSON object with ok set to true and count set to the integer 3. No other keys.",
        "japanese": "日本語だけで、桜について二文で説明してください。",
        "english": "Explain in two sentences why the sky appears blue.",
        "tool-json": "A weather tool has returned {\"temp_c\": 21, \"rain\": false}. Reply with only a JSON object containing temperature_c and umbrella_needed.",
        "code": "Write a Python function that returns the longest common prefix of a list of strings. Include a docstring and two tests.",
    }
    for label, prompt in cases.items():
        for rep in range(3):
            try:
                row = measure(quant, "quality", f"{label}-{rep + 1}", prompt, 256)
                if label == "arithmetic":
                    row["score"] = row["text"].strip() == "323"
                elif label == "strict-json":
                    try:
                        row["score"] = json.loads(row["text"]) == {"ok": True, "count": 3}
                    except ValueError:
                        row["score"] = False
                # The original response is already in quality.jsonl; keep scoring independent.
                if "score" in row:
                    add(quant, "quality-scores", {"label": row["label"], "passed": row["score"]})
            except Exception as e:
                add(quant, "failures", {"label": f"quality-{label}-{rep + 1}", "error": repr(e)})
    for lang, instruction in (("en", "Answer in English."), ("ja", "日本語のみで答えてください。")):
        for rep in range(3):
            prompt = prompt_for(quant, 4096, rep, slope, overhead) + "\n" + instruction
            try:
                measure(quant, "language", f"{lang}-{rep + 1}", prompt)
            except Exception as e:
                add(quant, "failures", {"label": f"language-{lang}-{rep + 1}", "error": repr(e)})


def run_needle(quant: str, lengths: str, label: str) -> None:
    out = OUT / quant / f"{label}.json"
    cmd = [sys.executable, str(ROOT / "tools/needle_bench.py"), "--url", URL,
           "--lengths", lengths, "--depths", "10,50,90", "--out", str(out)]
    result = subprocess.run(cmd, cwd=ROOT, env={**ENV, "PYTHONIOENCODING": "utf-8"},
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=4 * 3600, creationflags=FLAGS)
    write(OUT / quant / f"{label}.process.json", {"returncode": result.returncode,
          "stdout": result.stdout, "stderr": result.stderr})
    if result.returncode:
        add(quant, "failures", {"label": label, "error": f"needle exited {result.returncode}"})


def run_standard(quant: str) -> None:
    out = OUT / quant / "standard-v1"
    cmd = [sys.executable, str(ROOT / "strata.py"), "bench", "run", "--url", URL,
           "--out", str(out), "--skip-model-hash", "--quantization", quant,
           "--track", "custom", "--track-notes", "local source c4d90462, fixed 1500 expert budget, prompt cache off"]
    with (OUT / quant / "standard.stdout.log").open("w", encoding="utf-8") as so, \
         (OUT / quant / "standard.stderr.log").open("w", encoding="utf-8") as se:
        try:
            rc = subprocess.run(cmd, cwd=ROOT, env=ENV, stdout=so, stderr=se,
                                timeout=3 * 3600, creationflags=FLAGS).returncode
        except Exception as e:
            rc = -1
            add(quant, "failures", {"label": "standard", "error": repr(e)})
    write(OUT / quant / "standard.process.json", {"returncode": rc, "at": stamp()})


def concurrency(quant: str) -> None:
    for rep in range(3):
        prompts = [f"[{RUN_ID}-{quant}-burst-{rep}-{i}] Explain a practical use of a hash table in two sentences."
                   for i in range(4)]
        t0 = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(chat, URL, "", [{"role": "user", "content": p}], 128, False, None, 600)
                       for p in prompts]
            responses = [f.result() for f in futures]
        add(quant, "concurrency", {"label": f"burst-{rep + 1}",
            "wall_s": round(time.perf_counter() - t0, 3),
            "requests": [{"client": digest(x), "text": x["text"]} for x in responses]})


def run_variant(quant: str, label: str, **options: object) -> None:
    cpu_share = bool(options.pop("cpu_share", True))
    cfg = cfg_for(quant, 32768, label, **options)
    proc = None
    try:
        proc, _ = start(quant, label, cfg,
                        extra_env={} if cpu_share else {"STRATA_PREFILL_CPU_SHARE": "0"})
        for rep in range(3):
            measure(quant, label, f"512-{rep + 1}", f"[{RUN_ID}-{quant}-{label}-{rep}] " + long_prompt(450), 128)
        if label == "cache-on":
            p = f"[{RUN_ID}-{quant}-cache] " + long_prompt(3800)
            for rep in range(3):
                measure(quant, label, f"repeat-{rep + 1}", p, 64)
    finally:
        stop(proc)


def soak(quant: str) -> None:
    deadline = time.monotonic() + 3600
    rep = 0
    while time.monotonic() < deadline:
        rep += 1
        target = (512, 4096, 32768)[(rep - 1) % 3]
        try:
            measure(quant, "soak", f"{target}-{rep}", f"[{RUN_ID}-{quant}-soak-{rep}] " + long_prompt(int(target / 1.2)), 64)
        except Exception as e:
            add(quant, "failures", {"label": f"soak-{rep}", "error": repr(e)})
            break


def main() -> None:
    if health() is not None:
        raise RuntimeError(f"port {PORT} already used by a Strata server")
    for dll in ("cublas64_13.dll", "cublasLt64_13.dll"):
        if not (CUDA / dll).is_file():
            raise RuntimeError(f"missing CUDA DLL: {dll}")
    if not Path(BASE["exe"]).is_file():
        raise RuntimeError("engine executable missing")
    for quant in QUANTS:
        folder = MODEL_ROOT / f"Qwen3.8-Flash-Next-GSQ-RCO-{quant}"
        for name in ("index.txt", "native_experts.txt", "tokenizer/vocab.json"):
            if not (folder / "strata-pack" / name).is_file():
                raise RuntimeError(f"{quant} pack missing {name}")
    write(OUT / "run-plan.json", {"run_id": RUN_ID, "quants": QUANTS, "sizes": SIZES + (260000,),
        "repeats": 3, "output_cap": 256, "context": (131072, 262144),
        "port": PORT, "engine": BASE["exe"], "note": "quality failures recorded, not used as a speed validity gate"})
    status("starting", gpu=gpu(), ram_available_gib=round(psutil.virtual_memory().available / 1024**3, 2))
    for quant in QUANTS:
        for context, label in ((131072, "main-128k"), (262144, "long-260k")):
            proc = None
            try:
                cfg = cfg_for(quant, context, label)
                proc, _ = start(quant, label, cfg)
                if context == 131072:
                    measure(quant, "warmup", "short", f"[{RUN_ID}-{quant}] Return the integer 7.", 16)
                    slope, overhead = calibrate(quant)
                    run_speed(quant, SIZES, slope, overhead)
                    language_and_quality(quant, slope, overhead)
                    run_needle(quant, "32k,128k", "needles-128k")
                    concurrency(quant)
                    run_standard(quant)
                    if quant == "IQ3_S":
                        soak(quant)
                else:
                    slope, overhead = calibrate(quant)
                    measure(quant, "bridge", "4096", prompt_for(quant, 4096, 0, slope, overhead))
                    run_speed(quant, (260000,), slope, overhead)
                    run_needle(quant, "256k", "needles-260k")
            except Exception as e:
                add(quant, "failures", {"label": label, "error": repr(e), "traceback": traceback.format_exc()})
            finally:
                stop(proc)
            if context == 131072:
                for variant, opts in (("mtp-off", {"mtp": False}),
                                      ("cache-on", {"prompt_cache": True}),
                                      ("cpu-share-off", {"cpu_share": False})):
                    try:
                        run_variant(quant, variant, **opts)
                    except Exception as e:
                        add(quant, "failures", {"label": variant, "error": repr(e),
                                                "traceback": traceback.format_exc()})
    status("finished", note="Review request counts, failures, correctness, and protocol conformance before reporting results")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        status("failed", error=repr(exc), traceback=traceback.format_exc())
        raise
