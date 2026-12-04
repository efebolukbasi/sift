import asyncio
import os
import secrets
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from sift_engine.kernel import KernelError
from sift_engine.lab import Lab
from sift_engine.security import ORIGINS, SESSION, authorized

router = APIRouter(dependencies=[Depends(authorized)])
lab = None


def workspace():
    global lab
    if lab is None:
        root = os.environ.get("SIFT_DATA_DIR")
        if not root:
            raise HTTPException(503, "Project storage has not been initialized.")
        lab = Lab(Path(root))
    return lab


async def shutdown():
    global lab
    if lab is not None:
        await lab.close()
        lab = None


class Draft(BaseModel):
    id: UUID
    name: str = Field(min_length=1, max_length=80)
    question: str = Field(min_length=1, max_length=2000)


class Source(BaseModel):
    source: str = Field(min_length=1, max_length=12000)


@router.post("/projects")
async def create(draft: Draft):
    return workspace().project(draft.id, draft).snapshot()


@router.get("/projects/{pid}")
async def snapshot(pid: UUID):
    return workspace().project(pid).snapshot()


@router.post("/projects/{pid}/kernel/{action}")
async def kernel(pid: UUID, action: Literal["start", "stop", "restart"]):
    p = workspace().project(pid)
    p.idle()
    async with p.lock:
        try:
            if action in {"restart", "stop"}:
                await p.kernel.stop()
            if action != "stop":
                await p.kernel.start()
        except (KernelError, RuntimeError) as e:
            raise HTTPException(503, str(e)) from None
        p.log(
            "kernel",
            {
                "start": "Kernel started",
                "stop": "Kernel stopped",
                "restart": "Kernel restarted",
            }[action],
        )
    return p.snapshot()


@router.post("/projects/{pid}/cells")
async def add(pid: UUID, body: Source):
    p = workspace().project(pid)
    p.idle()
    return {"id": p.add(body.source)}


@router.post("/projects/{pid}/cells/{cid}/edit")
async def edit(pid: UUID, cid: str, body: Source):
    p = workspace().project(pid)
    p.idle()
    p.edit(cid, body.source)
    return {"id": cid}


@router.post("/projects/{pid}/cells/{cid}/run")
async def execute(pid: UUID, cid: str):
    p = workspace().project(pid)
    p.idle()
    async with p.lock:
        await p.execute(cid)
    return p.snapshot()


async def live(socket: WebSocket, pid: UUID):
    if socket.headers.get("origin") not in [None, *ORIGINS]:
        return await socket.close(code=1008)
    await socket.accept()
    try:
        auth = await asyncio.wait_for(socket.receive_json(), 4)
        if not isinstance(auth, dict) or not secrets.compare_digest(
            str(auth.get("token", "")).encode(), SESSION.encode()
        ):
            return await socket.close(code=1008)
        p = workspace().project(pid)
        wake = asyncio.Event()
        p.subscribers.add(wake)
        try:
            while True:
                wake.clear()
                await socket.send_json(p.snapshot())
                # A heartbeat also detects closed windows between experiments.
                try:
                    await asyncio.wait_for(wake.wait(), 10)
                    await asyncio.sleep(0.035)
                except TimeoutError:
                    pass
        finally:
            p.subscribers.discard(wake)
    except (WebSocketDisconnect, TimeoutError, ValueError, HTTPException):
        return
