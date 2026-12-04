"""One Python process and one set of private Jupyter IPC channels per branch."""

import asyncio
import contextlib
import os
import secrets
import sys
import tempfile
from pathlib import Path
from queue import Empty

from jupyter_client import AsyncKernelClient
from jupyter_client.connect import write_connection_file


class KernelError(Exception):
    pass


class Kernel:
    def __init__(self, work: Path):
        self.work = work
        self.process = None
        self.client = None
        self.temp = None

    @property
    def alive(self):
        return self.process is not None and self.process.returncode is None

    async def start(self):
        if self.alive:
            return
        await self.stop()
        if sys.platform != "darwin":
            raise KernelError("Isolated kernels currently require macOS.")
        self.work.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="sift-k-", dir="/tmp")
        runtime = Path(self.temp.name).resolve()
        f, _ = write_connection_file(
            str(runtime / "connection.json"),
            transport="ipc",
            ip=str(runtime / "j"),
            shell_port=1,
            iopub_port=2,
            stdin_port=3,
            control_port=4,
            hb_port=5,
            key=secrets.token_bytes(32).hex().encode(),
        )
        env = {
            "HOME": str(runtime),
            "TMPDIR": str(runtime),
            "IPYTHONDIR": str(runtime / "ipython"),
            "JUPYTER_RUNTIME_DIR": str(runtime),
            "MPLCONFIGDIR": str(runtime / "plots"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "LANG": "en_US.UTF-8",
            "PATH": "/usr/bin:/bin",
            "PYDEVD_DISABLE_FILE_VALIDATION": "1",
        }
        if getattr(sys, "frozen", False):
            # Reuse the trusted sidecar's extracted libraries for this child.
            env.update({k: v for k, v in os.environ.items() if k.startswith("_PYI_")})
            command = [sys.executable, "--kernel", f]
        else:
            command = [
                sys.executable,
                "-I",
                str(Path(__file__).with_name("worker.py")),
                f,
            ]
        try:
            self.process = await asyncio.create_subprocess_exec(
                *command,
                cwd=self.work,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            self.client = AsyncKernelClient(connection_file=f)
            self.client.load_connection_file()
            self.client.start_channels()
            ready = asyncio.create_task(self.client.wait_for_ready(timeout=25))
            exited = asyncio.create_task(self.process.wait())
            try:
                done, _ = await asyncio.wait(
                    (ready, exited), return_when=asyncio.FIRST_COMPLETED
                )
                if exited in done:
                    raise KernelError("The isolated kernel could not start.")
                await ready
            finally:
                for t in (ready, exited):
                    if not t.done():
                        t.cancel()
                await asyncio.gather(ready, exited, return_exceptions=True)
        except BaseException:
            await self.stop()
            raise

    async def stop(self):
        if self.process:
            if self.alive:
                with contextlib.suppress(ProcessLookupError):
                    self.process.kill()
            await self.process.wait()
            self.process = None
        if self.client:
            self.client.stop_channels()
            self.client = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None

    async def execute(self, code, on_message):
        await self.start()
        assert self.client
        msg_id = self.client.execute(code, allow_stdin=False, store_history=True)
        size = 0
        try:
            async with asyncio.timeout(45):
                while True:
                    try:
                        msg = await self.client.get_iopub_msg(timeout=1)
                    except Empty:
                        if not self.alive:
                            raise KernelError("Kernel exited during execution.")
                        continue
                    if msg["parent_header"].get("msg_id") != msg_id:
                        continue
                    kind, content = msg["msg_type"], msg["content"]
                    if kind == "status" and content["execution_state"] == "idle":
                        return
                    if kind in {
                        "execute_input",
                        "stream",
                        "error",
                        "execute_result",
                        "display_data",
                        "clear_output",
                    }:
                        size += len(str(content).encode())
                        if size > 512_000:
                            raise KernelError("Cell output exceeded the capture limit.")
                        on_message(kind, content)
        except BaseException as error:
            await self.stop()
            if isinstance(error, TimeoutError):
                raise KernelError("Cell exceeded the execution time limit.") from None
            raise
