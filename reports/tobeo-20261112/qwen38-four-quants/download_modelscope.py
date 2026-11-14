"""Direct ModelScope download of the three missing original Flash-Next quants."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import shutil
import threading
import time
from urllib.parse import urlparse

import requests


HERE = Path(__file__).resolve().parent
ROOT = Path(r"D:\Models\Qwen")
REPO = "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF"
API = f"https://modelscope.cn/api/v1/models/{REPO}/repo/files?Recursive=true"
PART = 16 << 20
SHARED = ROOT / "Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S" / "Qwen3.8-Flash-Next-GSQ-RCO-IQ3_S-00002-of-00002.gguf"
EXPECTED = {
    "Q2_0": (37623740192, "69820c02ec7d0b45ef2ebb19d6620299db749fe2aded7f39f93c6b88b199b720"),
    "IQ2_XS": (39225954592, "92cee27ae5bbadcd732416a0f7a7f0acc092399dbbe8f5a5efa707c2ec0a49d7"),
    "IQ3_XXS": (47039860096, "219ea929900dfa9ef091f3aa473fdba6874b65fcb36526d7d851ac9e95856d15"),
}
SHARED_SIZE = 28800138432
SHARED_SHA = "316b46f3a2dbd68c900f43136ab9449f9dcc3725dfd8c794847c204bc161e113"
ZONE = timezone(timedelta(hours=8))
LOCK = threading.RLock()
STATUS = {"phase": "starting", "source": "ModelScope direct; requests trust_env=False; no proxy", "files": {}}


def now():
    return datetime.now(ZONE).isoformat()


def save():
    with LOCK:
        STATUS["updated_at"] = now()
        HERE.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(STATUS, ensure_ascii=False, indent=2) + "\n"
        temp = HERE / f"status.{os.getpid()}.tmp"
        for attempt in range(10):
            try:
                temp.write_text(payload, encoding="utf-8")
                temp.replace(HERE / "status.json")
                return
            except PermissionError:
                time.sleep(min(0.5, 0.05 * (attempt + 1)))
        # A reader may temporarily hold status.json without delete sharing on Windows.
        # Progress reporting must never stop a verified or resumable model transfer.
        try:
            (HERE / "status-live.json").write_text(payload, encoding="utf-8")
        except OSError as exc:
            print(f"status write unavailable: {exc}", flush=True)


def set_file(name, **fields):
    with LOCK:
        STATUS["files"].setdefault(name, {}).update(fields)
        save()


def direct_session():
    session = requests.Session()
    session.trust_env = False
    return session


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest():
    with direct_session() as session:
        response = session.get(API, timeout=(20, 60))
        response.raise_for_status()
        catalog = {item["Path"]: item for item in response.json()["Data"]["Files"]}
    files = []
    for quant, (size, sha) in EXPECTED.items():
        for index, wanted_size, wanted_sha in ((1, size, sha), (2, SHARED_SIZE, SHARED_SHA)):
            name = f"Qwen3.8-Flash-Next-GSQ-RCO-{quant}-{index:05d}-of-00002.gguf"
            path = f"{quant}/{name}"
            entry = catalog[path]
            if int(entry["Size"]) != wanted_size or entry["Sha256"].lower() != wanted_sha:
                raise RuntimeError(f"ModelScope metadata differs from pinned file: {path}")
            revision = entry["Revision"]
            files.append({"quant": quant, "index": index, "path": path, "name": name,
                          "size": wanted_size, "sha256": wanted_sha, "revision": revision,
                          "url": f"https://modelscope.cn/models/{REPO}/resolve/{revision}/{path}",
                          "destination": str(ROOT / f"Qwen3.8-Flash-Next-GSQ-RCO-{quant}" / name)})
    document = {"checked_at": now(), "api": API, "files": files,
                "shared_local_source": str(SHARED)}
    (HERE / "manifest.json").write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return files


def download(entry):
    name = entry["name"]
    target = Path(entry["destination"])
    target.parent.mkdir(parents=True, exist_ok=True)
    part = Path(str(target) + ".part")
    expected_size = entry["size"]
    if target.exists():
        if target.stat().st_size != expected_size or digest(target) != entry["sha256"]:
            raise RuntimeError(f"existing target differs from pinned file: {target}")
        set_file(name, phase="verified-existing", bytes=expected_size)
        return
    if part.exists() and part.stat().st_size > expected_size:
        raise RuntimeError(f"partial file exceeds expected size: {part}")
    with direct_session() as session:
        failures = 0
        while True:
            offset = part.stat().st_size if part.exists() else 0
            if offset == expected_size:
                break
            end = min(offset + PART, expected_size) - 1
            try:
                with session.get(entry["url"], headers={"Range": f"bytes={offset}-{end}"},
                                 stream=True, timeout=(25, 90)) as response:
                    if not urlparse(response.url).hostname.endswith("modelscope.cn"):
                        raise RuntimeError(f"unexpected download host: {response.url}")
                    wanted = f"bytes {offset}-{end}/{expected_size}"
                    if response.status_code != 206 or response.headers.get("Content-Range") != wanted:
                        raise RuntimeError(f"invalid range response: {response.status_code} {response.headers.get('Content-Range')}")
                    received = 0
                    with part.open("ab") as output:
                        for chunk in response.iter_content(chunk_size=1 << 20):
                            if chunk:
                                output.write(chunk)
                                received += len(chunk)
                        output.flush()
                    if received != end - offset + 1:
                        raise RuntimeError(f"short range {received} vs {end - offset + 1}")
                failures = 0
                set_file(name, phase="downloading", bytes=end + 1, total=expected_size)
            except (requests.RequestException, OSError, RuntimeError) as exc:
                failures += 1
                set_file(name, phase="retrying", bytes=part.stat().st_size if part.exists() else 0,
                         retries=failures, last_error=str(exc)[:400])
                if failures >= 30:
                    raise
                time.sleep(min(60, failures * 5))
    set_file(name, phase="verifying", bytes=expected_size)
    if digest(part) != entry["sha256"]:
        raise RuntimeError(f"SHA-256 mismatch after download: {part}")
    part.replace(target)
    set_file(name, phase="verified", bytes=expected_size, sha256=entry["sha256"])


def shared_files(entries):
    if not SHARED.is_file() or SHARED.stat().st_size != SHARED_SIZE or digest(SHARED) != SHARED_SHA:
        raise RuntimeError("existing IQ3_S shared shard failed size/SHA-256 validation")
    for entry in entries:
        target = Path(entry["destination"])
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.stat().st_size != SHARED_SIZE or digest(target) != SHARED_SHA:
                raise RuntimeError(f"existing shared target differs: {target}")
        else:
            try:
                os.link(SHARED, target)
            except OSError:
                shutil.copyfile(SHARED, target)
                if digest(target) != SHARED_SHA:
                    raise RuntimeError(f"copied shared target failed SHA-256: {target}")
        set_file(entry["name"], phase="verified-local-reuse", bytes=SHARED_SIZE,
                 sha256=SHARED_SHA, source=str(SHARED))


def main():
    for key in list(os.environ):
        if "proxy" in key.lower():
            os.environ.pop(key, None)
    STATUS["started_at"] = now()
    save()
    entries = manifest()
    STATUS["phase"] = "downloading"
    for entry in entries:
        if entry["index"] == 1:
            target = Path(entry["destination"])
            part = Path(str(target) + ".part")
            STATUS["files"][entry["name"]] = {
                "phase": "resuming", "bytes": target.stat().st_size if target.exists()
                else part.stat().st_size if part.exists() else 0, "total": entry["size"]}
    save()
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {pool.submit(download, entry): entry for entry in entries if entry["index"] == 1}
        for job in as_completed(jobs):
            job.result()
    STATUS["phase"] = "verifying-shared"
    save()
    shared_files([entry for entry in entries if entry["index"] == 2])
    STATUS["phase"] = "complete"
    STATUS["completed_at"] = now()
    save()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        STATUS["phase"] = "failed"
        STATUS["error"] = repr(exc)
        save()
        raise
