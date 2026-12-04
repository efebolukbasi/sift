"""Trusted entry point for an isolated notebook kernel."""

import ctypes
import json
import os
import sys
import threading
import tempfile
from pathlib import Path


def confine(work: Path, runtime: Path) -> None:
    if sys.platform != "darwin":
        raise RuntimeError("Isolated execution currently requires macOS.")
    # Jupyter opens its private IPC channels before confinement. The policy
    # applies before the message loop accepts any cell. No child execution,
    # network clients, credential services or writes to notebook files.
    libs = {Path(sys.base_prefix), Path(sys.prefix), Path(__file__).resolve().parent}
    if getattr(sys, "frozen", False):
        libs = {Path(sys._MEIPASS), Path(sys.executable)}
    read_paths = [
        "/System/Library",
        "/usr/lib",
        "/usr/share",
        "/dev/null",
        "/dev/urandom",
        "/dev/random",
        str(work),
        str(runtime),
        *(str(p.resolve()) for p in libs),
    ]
    reads = " ".join("(subpath " + json.dumps(p) + ")" for p in read_paths)
    socket_path = json.dumps(str(runtime))
    policy = f"""(version 1)
(deny default)
(allow file-read-metadata sysctl-read)
(allow file-read* {reads})
(allow network-inbound (local unix-socket (path-prefix {socket_path})))
(allow file-write-data (literal "/dev/null"))
"""
    lib = ctypes.CDLL("/usr/lib/libsandbox.1.dylib")
    reason = ctypes.c_char_p()
    if lib.sandbox_init(policy.encode(), 0, ctypes.byref(reason)) != 0:
        raise RuntimeError(
            "Kernel isolation unavailable: " + (reason.value or b"unknown").decode()
        )


def main(connection: str) -> None:
    work = Path.cwd().resolve()
    runtime = Path(connection).resolve().parent
    os.chdir(runtime)
    from ipykernel.kernelapp import IPKernelApp

    def parent_watch():
        # The desktop engine exclusively owns the write side of this pipe.
        os.read(0, 1)
        os._exit(0)

    threading.Thread(target=parent_watch, daemon=True).start()
    app = IPKernelApp.instance()
    app.initialize(
        [
            "-f",
            connection,
            "--HistoryManager.enabled=False",
            "--IPKernelApp.capture_fd_output=False",
            "--IPKernelApp.quiet=True",
        ]
    )
    tempfile.tempdir = str(runtime)
    os.chdir(work)
    confine(work, runtime)
    app.start()


if __name__ == "__main__":
    main(sys.argv[1])
