"""Detached build, guarded service replacement, smoke validation and rollback."""
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import traceback
import urllib.request

import psutil

REPO = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
SOURCE = REPO / "build-native-baseline/src-main-28dee791c"
BUILD = REPO / "build-native-baseline/build-main-28dee791c-cuda132-sm120"
CUDA = REPO / "build-native-baseline/toolchains/cuda-13.2.0"
REV = "28dee791c"
URL = "http://127.0.0.1:8080"
FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
STATE = {"revision": REV, "engine_version": "0.1.60.1", "commands": []}
TESTS = ["conversation_cache_test", "conversation_segment_pool_test", "conversation_buffer_pool_test", "park_pool_policy_test", "conversation_split_failure_test"]


def save(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def stage(phase, **fields):
    STATE.update(phase=phase, updated_at=dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(), **fields)
    save(OUT / "status.json", STATE)
    print(STATE["updated_at"], phase, flush=True)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(label, args, env, timeout=14400):
    row = {"label": label, "args": list(map(str, args)), "log": str(OUT / (label + ".log"))}
    STATE["commands"].append(row)
    stage(label)
    with Path(row["log"]).open("w", encoding="utf-8") as log:
        result = subprocess.run(row["args"], env=env, cwd=SOURCE, stdout=log, stderr=subprocess.STDOUT, creationflags=FLAGS, timeout=timeout)
    row["exit_code"] = result.returncode
    stage(label + "-finished")
    if result.returncode:
        raise RuntimeError(f"{label} failed: {result.returncode}; see {row['log']}")


def api(path, body=None, timeout=5):
    req = urllib.request.Request(URL + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def kill_owned(pid, created):
    try:
        proc = psutil.Process(pid)
        if abs(proc.create_time() - created) > 0.01:
            raise RuntimeError("PID has been reused; refusing to stop it")
        children = proc.children(recursive=True)
        for child in reversed(children):
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        proc.kill()
        psutil.wait_procs(children + [proc], timeout=30)
    except psutil.NoSuchProcess:
        pass


def launch(config_path, env, label, source):
    with (OUT / (label + ".stdout.log")).open("wb") as stdout, (OUT / (label + ".stderr.log")).open("wb") as stderr:
        proc = subprocess.Popen([sys.executable, "-u", "-m", "serve.server", "--engine", "strata", "--config", str(config_path), "--port", "8080"], cwd=source, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, creationflags=FLAGS)
    return proc, psutil.Process(proc.pid).create_time()


def wait_ready(proc, deadline=1200):
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        if proc.poll() is not None:
            raise RuntimeError(f"Server exited {proc.returncode}")
        try:
            health = api("/health")
            if health.get("status") == "ok" and health.get("loaded"):
                if health.get("max_context") != 32768:
                    raise RuntimeError("Unexpected context limit")
                return health
        except (OSError, ValueError):
            pass
        time.sleep(3)
    raise TimeoutError("Model load timeout")


def main():
    old_stopped = False
    new_proc = None
    published = False
    old_cfg = None
    old_env = None
    try:
        stage("preflight", runner_pid=os.getpid())
        actual_rev = subprocess.check_output(["git", "-C", str(SOURCE), "rev-parse", "HEAD"], text=True).strip()
        if not actual_rev.startswith(REV) or subprocess.check_output(["git", "-C", str(SOURCE), "status", "--porcelain", "--untracked-files=no"], text=True).strip():
            raise RuntimeError("Pinned source changed")
        STATE["revision"] = actual_rev
        for name in ("cublas64_13.dll", "cublasLt64_13.dll"):
            if not (CUDA / "bin/x64" / name).is_file():
                raise RuntimeError("Missing CUDA DLL " + name)
        old_state_path = REPO / "reports/tobeo-20261116/local-start/status.json"
        old_state = json.loads(old_state_path.read_text(encoding="utf-8"))
        old_pid = old_state["server_pid"]
        old_proc = psutil.Process(old_pid)
        old_created = old_proc.create_time()
        if "serve.server" not in old_proc.cmdline() or str(REPO / "reports/tobeo-20261116/local-start/config.json") not in old_proc.cmdline():
            raise RuntimeError("Existing server identity changed")
        save(OUT / "old-service.json", {"pid": old_pid, "created": old_created, "command": old_proc.cmdline(), "health": api("/health")})
        old_cfg = json.loads((REPO / "reports/tobeo-20261116/local-start/config.json").read_text(encoding="utf-8"))
        save(OUT / "old-runtime.config.json", old_cfg)
        targets = [REPO / "strata-iq3_s.json", REPO / "run-iq3_s.bat"]
        original_hashes = {str(path): digest(path) for path in targets}
        for path in targets:
            shutil.copy2(path, OUT / (path.name + ".before"))
        helper = REPO / "reports/tobeo-20261022/windows-native-baseline/build_native.py"
        spec = importlib.util.spec_from_file_location("build_helper", helper)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        env, cmake, vs = module.compiler_environment()
        STATE["toolchain"] = {"vs": vs, "cuda": str(CUDA), "arch": "120", "ggml": "vendored third_party/strata-ggml"}
        cl = shutil.which("cl.exe", path=env["PATH"])
        if not cl:
            raise RuntimeError("MSVC compiler not found")
        old_env = env.copy()
        old_env["PATH"] = str(Path(old_cfg["exe"]).parent) + os.pathsep + env["PATH"]
        env["PATH"] = str(BUILD) + os.pathsep + env["PATH"]
        env["PYTHONUTF8"] = "1"
        command("configure", [cmake, "-S", SOURCE, "-B", BUILD, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release", "-DSTRATA_ENABLE_CUDA=ON", "-DSTRATA_NATIVE_EXPERTS=ON", "-DCMAKE_CUDA_ARCHITECTURES=120", "-DCUDAToolkit_ROOT=" + CUDA.as_posix(), "-DCMAKE_CUDA_COMPILER=" + (CUDA / "bin/nvcc.exe").as_posix(), "-DCMAKE_C_COMPILER=" + Path(cl).as_posix(), "-DCMAKE_CXX_COMPILER=" + Path(cl).as_posix(), "-DCMAKE_CUDA_HOST_COMPILER=" + Path(cl).as_posix(), "-DSTRATA_BUILD_TESTS=OFF", "-DSTRATA_BUILD_CONVERSATION_TESTS=ON"], env, 1800)
        command("build", [cmake, "--build", BUILD, "--target", "strata", *TESTS, "--parallel", "4"], env)
        command("tests", [str(Path(cmake).with_name("ctest.exe")), "--test-dir", BUILD, "--output-on-failure", "-R", "^(" + "|".join(TESTS) + ")$"], env, 600)
        command("version", [BUILD / "strata.exe", "--version"], env, 30)
        if "0.1.60.1" not in (OUT / "version.log").read_text(encoding="utf-8"):
            raise RuntimeError("Unexpected built engine version")
        STATE["binary_sha256"] = digest(BUILD / "strata.exe")
        # Do not replace configuration or stop a service the user changed during the build.
        for path in targets:
            if digest(path) != original_hashes[str(path)]:
                raise RuntimeError("Launch file changed during build: " + str(path))
        if not psutil.pid_exists(old_pid) or abs(psutil.Process(old_pid).create_time() - old_created) > 0.01:
            raise RuntimeError("Existing server changed during build")
        stage("switching-service")
        kill_owned(old_pid, old_created)
        old_stopped = True
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 8080))
        cfg = json.loads(json.dumps(old_cfg))
        cfg.update(exe=str(BUILD / "strata.exe"), cwd=str(SOURCE), log=str(OUT / "engine.log"))
        config_path = OUT / "runtime.config.json"
        save(config_path, cfg)
        new_proc, new_created = launch(config_path, env, "server", SOURCE)
        stage("loading", server_pid=new_proc.pid)
        health = wait_ready(new_proc)
        gpu = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"], text=True).strip()
        log = (OUT / "engine.log").read_text(encoding="utf-8", errors="replace")
        slots = re.findall(r"expert cache (\d+) slots", log)
        if not slots or int(gpu.split(",")[1].strip()) < 1100:
            raise RuntimeError(f"Resource gate failed: slots={slots}, used/free={gpu}")
        stage("checking", health=health, actual_expert_slots=int(slots[-1]), gpu_used_free_mib=gpu)
        body = {"model": cfg["model_name"], "messages": [{"role": "user", "content": "Return only the result of 17 times 19."}], "stream": False, "temperature": 0, "max_tokens": 32, "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}
        started = time.monotonic()
        response = api("/v1/chat/completions", body, 180)
        save(OUT / "smoke.json", dict(request=body, response=response, elapsed_seconds=time.monotonic() - started))
        if response["choices"][0]["message"]["content"].strip() != "323" or not response.get("timings") or not response.get("usage"):
            raise RuntimeError("Smoke response/usage/timings failed")
        STATE["smoke_timings"] = response["timings"]
        # Publish the BAT/config only after the new service passes its real request.
        daily = json.loads(json.dumps(cfg))
        daily["log"] = str(REPO / "strata-iq3_s.log")
        save(REPO / "strata-iq3_s.json", daily)
        published = True
        bat_path = REPO / "run-iq3_s.bat"
        bat = bat_path.read_text(encoding="utf-8")
        old_build_name = Path(old_cfg["exe"]).parent.name
        if old_build_name not in bat:
            raise RuntimeError("BAT engine path was not the expected old path")
        temp = OUT / "run-iq3_s.updated.bat"
        temp.write_text(bat.replace(old_build_name, BUILD.name), encoding="utf-8", newline="\r\n")
        shutil.copyfile(temp, bat_path)
        stage("ready", server_pid=new_proc.pid, health=health, url=URL, note="Build, five host tests and one short request passed; no performance or long-context claim")
        save(old_state_path, {"phase": "ready", "server_pid": new_proc.pid, "url": URL, "health": health, "revision": STATE["revision"], "updated_at": STATE["updated_at"], "evidence": str(OUT)})
    except BaseException as exc:
        error = repr(exc)
        trace = traceback.format_exc()
        if new_proc is not None:
            kill_owned(new_proc.pid, new_created)
        if published:
            for path in targets:
                shutil.copyfile(OUT / (path.name + ".before"), path)
        if old_stopped:
            try:
                restored, _ = launch(OUT / "old-runtime.config.json", old_env, "rollback", REPO)
                restored_health = wait_ready(restored)
                save(REPO / "reports/tobeo-20261116/local-start/status.json", {"phase": "ready", "server_pid": restored.pid, "url": URL, "health": restored_health, "note": "Old 0.1.58 service restored after update failure"})
                stage("failed-old-service-restored", error=error, traceback=trace, restored_pid=restored.pid)
            except BaseException as rollback_exc:
                stage("failed-rollback-failed", error=error, traceback=trace, rollback_error=repr(rollback_exc))
        else:
            stage("failed-old-service-preserved", error=error, traceback=trace)
        raise


if __name__ == "__main__":
    main()
