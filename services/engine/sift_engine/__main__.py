import asyncio
import json
import socket
import sys
import threading

import uvicorn

from sift_engine.api import app
from sift_engine.security import SESSION


async def serve() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False)
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started and not task.done():
            await asyncio.sleep(0.01)
        if task.done():
            await task
            raise RuntimeError("Engine failed to start")
        print(json.dumps({"port": sock.getsockname()[1], "token": SESSION}), flush=True)

        def watch_parent() -> None:
            sys.stdin.buffer.read()
            server.should_exit = True

        threading.Thread(target=watch_parent, daemon=True).start()
        await task


if __name__ == "__main__":
    if sys.argv[1:2] == ["--kernel"]:
        from sift_engine.worker import main

        main(sys.argv[2])
    else:
        asyncio.run(serve())
