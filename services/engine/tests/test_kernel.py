import asyncio
import sys

import pytest

from sift_engine.kernel import Kernel


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS kernel confinement")
def test_real_kernel_stream_isolation_and_restart(tmp_path):
    async def test():
        k = Kernel(tmp_path / "work")
        seen = []

        def collect(kind, msg):
            if kind == "stream":
                seen.append(msg["text"])
            if kind == "error":
                seen.append(msg["ename"])

        try:
            await k.execute("x = sum(range(6))\nprint(x, flush=True)", collect)
            await k.execute("print(x + 1)", collect)
            assert "15\n" in seen and "16\n" in seen
            outside = tmp_path / "private.txt"
            outside.write_text("private")
            for source in [
                f"open({str(outside)!r}).read()",
                "import socket; socket.create_connection(('127.0.0.1', 80))",
            ]:
                await k.execute(source, collect)
                assert seen[-1] == "PermissionError"
            await k.stop()
            await k.execute("print(x)", collect)
            assert seen[-1] == "NameError"
        finally:
            await k.stop()

    asyncio.run(test())
