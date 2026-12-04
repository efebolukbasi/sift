import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


def test_desktop_readiness_and_parent_exit():
    root = Path(__file__).resolve().parents[1]
    with (
        subprocess.Popen(
            [sys.executable, "-m", "sift_engine"],
            cwd=root,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as child,
        ThreadPoolExecutor(max_workers=1) as reader,
    ):
        try:
            ready = json.loads(reader.submit(child.stdout.readline).result(timeout=15))
            local = build_opener(ProxyHandler({}))
            with local.open(
                f"http://127.0.0.1:{ready['port']}/health", timeout=3
            ) as response:
                assert json.load(response) == {
                    "service": "sift-engine",
                    "status": "ready",
                }
            child.stdin.close()
            assert child.wait(timeout=5) == 0
        finally:
            if child.poll() is None:
                child.kill()
