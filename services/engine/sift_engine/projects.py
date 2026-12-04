import asyncio
import os
import secrets
from tempfile import NamedTemporaryFile
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, Field

from sift_engine import research_sources, sensor_sample
from sift_engine.kernel import KernelError
from sift_engine.lab import Lab
from sift_engine.responses import SECRET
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
    starter: Literal["sensor"] | None = None
    id: UUID
    name: str = Field(min_length=1, max_length=80)
    question: str = Field(min_length=1, max_length=2000)


class Source(BaseModel):
    source: str = Field(min_length=1, max_length=12000)


@router.get("/projects")
async def list_projects():
    rows = workspace().db.execute(
        """SELECT p.id,p.name,p.question,p.starter FROM projects p
        ORDER BY COALESCE((SELECT MAX(seq) FROM events WHERE project=p.id),0) DESC,
        p.rowid DESC"""
    )
    return {"projects": [dict(row) for row in rows]}


@router.post("/projects")
async def create(draft: Draft):
    project = workspace().project(draft.id, draft)
    if project.info.get("starter") == "sensor":
        sensor_sample.initialize(project)
    return project.snapshot()


@router.get("/projects/{pid}")
async def snapshot(pid: UUID):
    return workspace().project(pid).snapshot()


INPUT_TYPES = {".csv", ".tsv", ".json", ".jsonl", ".txt"}
INPUT_LIMIT = 16 * 1024 * 1024


def input_files(project):
    folder = project.folder / "files"
    if folder.is_symlink():
        raise HTTPException(400, "Invalid project input directory.")
    return [
        {"name": f.relative_to(folder).as_posix(), "bytes": f.stat().st_size}
        for f in sorted(folder.rglob("*"))
        if not f.is_symlink()
        and f.is_file()
        and f.resolve().is_relative_to(folder.resolve())
    ]


class AttachedURL(BaseModel):
    url: str = Field(min_length=9, max_length=2048)
    title: str = Field(default="", max_length=300)


@router.get("/projects/{pid}/sources")
async def project_sources(pid: UUID):
    return {"sources": research_sources.list_sources(workspace().project(pid).folder)}


@router.post("/projects/{pid}/sources")
async def attach_url(pid: UUID, body: AttachedURL):
    project = workspace().project(pid)
    project.idle()
    async with project.lock:
        record = research_sources.register_attachment(
            project.folder, body.url, body.title
        )
        project.log("input", "Attached public URL", record["title"])
    return record


@router.get("/projects/{pid}/inputs")
async def list_inputs(pid: UUID):
    return {"files": input_files(workspace().project(pid))}


@router.post("/projects/{pid}/inputs")
async def add_input(pid: UUID, name: str, request: Request):
    p = workspace().project(pid)
    p.idle()
    parts = name.split("/")
    if (
        not name.isprintable()
        or len(name.encode()) > 500
        or len(parts) > 12
        or chr(92) in name
        or ":" in name
        or any(
            not part
            or part != part.strip()
            or part.startswith(".")
            or len(part.encode()) > 150
            or part.lower()
            in {"node_modules", "venv", "target", "id_rsa", "id_ed25519"}
            or part.lower().startswith(("credentials.", "secrets."))
            or Path(part).suffix.lower() in {".pem", ".key", ".p12", ".pfx"}
            for part in parts
        )
    ):
        raise HTTPException(
            400,
            "Choose a relative attachment path without hidden directories or credential files.",
        )
    if (
        request.headers.get("content-type", "").split(";")[0]
        != "application/octet-stream"
    ):
        raise HTTPException(415, "Send a file as application/octet-stream.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > INPUT_LIMIT:
            raise HTTPException(413, "Each input can be up to sixteen MiB.")
        data.extend(chunk)
    if not data:
        raise HTTPException(400, "Choose a nonempty file.")
    if Path(name).suffix.lower() in INPUT_TYPES:
        try:
            content = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(400, "Text datasets must be UTF-8.") from None
        if not content.strip() or chr(0) in content:
            raise HTTPException(400, "Choose a nonempty text dataset.")
    else:
        content = data.decode("latin1")
    if (
        SECRET.search(name)
        or SECRET.search(content)
        or "-----BEGIN PRIVATE KEY-----" in content
    ):
        raise HTTPException(400, "This attachment appears to contain a credential.")
    p.idle()
    async with p.lock:
        files = input_files(p)
        folder = p.folder / "files"
        folder.mkdir(exist_ok=True)
        target = folder / name
        for parent in reversed(target.parents):
            if parent != folder and folder in parent.parents:
                if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
                    raise HTTPException(400, "Invalid attachment directory.")
                parent.mkdir(mode=0o700, exist_ok=True)
        if target.is_symlink() or target.exists():
            if (
                target.is_symlink()
                or not target.is_file()
                or target.stat().st_size != len(data)
                or target.read_bytes() != data
            ):
                raise HTTPException(
                    409, "An input already has that name. Choose a distinct filename."
                )
        else:
            if len(files) >= 1000:
                raise HTTPException(
                    413, "The project attachment count limit was reached."
                )
            if sum(f["bytes"] for f in files) + len(data) > 64_000_000:
                raise HTTPException(413, "The project input limit is sixty-four MB.")
            with NamedTemporaryFile(dir=p.folder, delete=False) as tmp:
                temp = Path(tmp.name)
                try:
                    tmp.write(data)
                    tmp.flush()
                    os.link(temp, target)
                finally:
                    temp.unlink(missing_ok=True)
            p.log("input", "Added project data", name)
    return {"files": input_files(p)}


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
