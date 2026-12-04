"""Exercise the packaged sidecar through the same API as the desktop."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

BINARY = (
    Path(__file__).resolve().parents[3]
    / "apps/desktop/src-tauri/target/release/bundle/macos/Sift.app/Contents/MacOS/sift-engine"
)


@pytest.mark.skipif(
    sys.platform != "darwin" or not BINARY.is_file(),
    reason="requires a local release build",
)
def test_packaged_kernel(tmp_path):
    with (
        subprocess.Popen(
            [BINARY],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "SIFT_DATA_DIR": str(tmp_path)},
            text=True,
        ) as process,
        ThreadPoolExecutor(max_workers=1) as reader,
    ):
        try:
            ready = json.loads(
                reader.submit(process.stdout.readline).result(timeout=35)
            )
            with httpx.Client(
                base_url=f"http://127.0.0.1:{ready['port']}",
                headers={"Authorization": "Bearer " + ready["token"]},
                timeout=60,
                trust_env=False,
            ) as api:
                pid = str(uuid4())
                api.post(
                    "/projects",
                    json={
                        "id": pid,
                        "name": "Release check",
                        "question": "Sum the integers from zero through five.",
                    },
                ).raise_for_status()
                base = f"/projects/{pid}/cells"
                cell = (
                    api.post(base, json={"source": "print(sum(range(6)))"})
                    .raise_for_status()
                    .json()
                )
                result = api.post(f"{base}/{cell['id']}/run").raise_for_status().json()
                assert result["cells"][0]["outputs"][0]["text"] == "15\n"
            process.stdin.close()
            assert process.wait(timeout=8) == 0
        finally:
            if process.poll() is None:
                process.kill()


@pytest.mark.skipif(not BINARY.is_file(), reason="requires a local release build")
def test_release_contains_versioned_market_inputs():
    from hashlib import sha256

    readers = pytest.importorskip("PyInstaller.archive.readers")
    archive = readers.CArchiveReader(str(BINARY))
    package = "sift_engine/market_sample/"
    files = json.loads(archive.extract(package + "data_hashes.json"))
    for phase in ("validation", "holdout"):
        assert (
            sha256(archive.extract(package + phase + ".json.gz")).hexdigest()
            == files[phase]
        )
    source = Path(__file__).resolve().parents[1] / package
    for name in ("backtest.py", "NOTICE.txt"):
        assert archive.extract(package + name) == (source / name).read_bytes()
