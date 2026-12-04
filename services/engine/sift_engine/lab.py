"""Project notebooks, ordered activity and branch-local execution."""

import asyncio
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import nbformat
from fastapi import HTTPException

from sift_engine.kernel import Kernel, KernelError
from sift_engine.responses import redact
from sift_engine.research_sources import list_sources


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Lab:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.lease = None
        if os.name == "posix":
            import fcntl

            self.lease = (self.root / ".engine.lock").open("a")
            try:
                fcntl.flock(self.lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.lease.close()
                raise HTTPException(
                    409, "This workspace is open in another Sift engine."
                ) from None
        self.db = sqlite3.connect(self.root / "lab.sqlite")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, question TEXT NOT NULL, starter TEXT);
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, project TEXT, started TEXT, state TEXT);
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, project TEXT, run TEXT, at TEXT,
                    kind TEXT, title TEXT, detail TEXT, cell TEXT);
            CREATE INDEX IF NOT EXISTS project_events ON events(project, seq);
            UPDATE runs SET state='interrupted' WHERE state IN ('running','paused');
        """)
        from sift_engine import sensor_sample

        columns = {row[1] for row in self.db.execute("PRAGMA table_info(projects)")}
        if "starter" not in columns:
            with self.db:
                self.db.execute("ALTER TABLE projects ADD COLUMN starter TEXT")
                for row in self.db.execute(
                    "SELECT id FROM projects WHERE question=?",
                    (sensor_sample.QUESTION,),
                ):
                    files = self.root / "projects" / row[0] / "files"
                    if all(
                        (files / phase / "sensor.csv").is_file()
                        for phase in ("development", "evaluation")
                    ):
                        self.db.execute(
                            "UPDATE projects SET starter='sensor' WHERE id=?", (row[0],)
                        )
        from sift_engine.research_store import setup

        setup(self.db)
        self.projects = {}

    def project(self, pid, draft=None):
        pid = str(pid)
        if pid in self.projects:
            return self.projects[pid]
        if draft:
            with self.db:
                self.db.execute(
                    "INSERT OR IGNORE INTO projects(id,name,question,starter) VALUES(?,?,?,?)",
                    (pid, draft.name, draft.question, getattr(draft, "starter", None)),
                )
        info = self.db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        if not info:
            raise HTTPException(404, "Project not found.")
        self.projects[pid] = Project(self, dict(info))
        return self.projects[pid]

    async def close(self):
        for p in self.projects.values():
            await p.shutdown()
        self.db.close()
        if self.lease:
            self.lease.close()


class Notebook:
    def save(self):
        tmp = self.path.with_suffix(".tmp")
        nbformat.write(self.nb, tmp)
        os.replace(tmp, self.path)

    def cell(self, cid):
        for cell in self.nb.cells:
            if cell.id == cid:
                return cell
        raise ValueError("Cell does not exist.")

    async def execute(self, cid):
        cell = self.cell(cid)
        if cell.cell_type != "code":
            raise ValueError("Select a code cell.")
        self.active_cell = cid
        cell.execution_count, cell.outputs = None, []
        cell.metadata.sift = {
            "run": self.run_id,
            "started": stamp(),
            "code_hash": hashlib.sha256(cell.source.encode()).hexdigest(),
        }
        self.save()
        self.log("run", "Running cell", cell=cid)
        pending_clear = False
        execution_failed = False

        def capture(kind, data):
            nonlocal pending_clear, execution_failed
            if kind == "execution_failed":
                execution_failed = True
                return
            if kind == "execute_input":
                cell.execution_count = data["execution_count"]
            elif kind == "clear_output":
                pending_clear = data.get("wait", False)
                if not pending_clear:
                    cell.outputs = []
            else:
                if pending_clear:
                    cell.outputs = []
                    pending_clear = False
                if kind == "stream":
                    if (
                        cell.outputs
                        and cell.outputs[-1].output_type == "stream"
                        and cell.outputs[-1].name == data["name"]
                    ):
                        cell.outputs[-1].text += data["text"]
                    else:
                        cell.outputs.append(
                            nbformat.v4.new_output(
                                "stream", name=data["name"], text=data["text"]
                            )
                        )
                elif kind == "error":
                    cell.outputs.append(
                        nbformat.v4.new_output(
                            kind,
                            ename=data["ename"],
                            evalue=data["evalue"],
                            traceback=data["traceback"],
                        )
                    )
                else:
                    safe = {
                        k: v
                        for k, v in data["data"].items()
                        if k in {"text/plain", "image/png", "application/json"}
                    }
                    extra = (
                        {"execution_count": data["execution_count"]}
                        if kind == "execute_result"
                        else {}
                    )
                    cell.outputs.append(
                        nbformat.v4.new_output(kind, data=safe, **extra)
                    )
            self.pulse()

        try:
            await self.kernel.execute(cell.source, capture)
            failed = execution_failed or any(
                o.output_type == "error" for o in cell.outputs
            )
            cell.metadata.sift["status"] = "error" if failed else "complete"
            self.log(
                "error" if failed else "output",
                "Cell raised an error" if failed else "Cell finished",
                cell=cid,
            )
        except KernelError as exc:
            cell.metadata.sift.update(status="interrupted", reason=str(exc))
            self.log("error", "Cell interrupted", str(exc), cell=cid)
            raise
        except BaseException:
            cell.metadata.sift["status"] = "interrupted"
            self.log("error", "Cell interrupted", cell=cid)
            raise
        finally:
            self.active_cell = None
            cell.metadata.sift["ended"] = stamp()
            self.save()
            self.pulse()


class Project(Notebook):
    def __init__(self, lab, info):
        self.db, self.info = lab.db, info
        self.id = info["id"]
        self.folder = lab.root / "projects" / self.id
        self.folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path = self.folder / "experiment.ipynb"
        self.nb = (
            nbformat.read(self.path, as_version=4)
            if self.path.exists()
            else nbformat.v4.new_notebook(
                metadata={
                    "kernelspec": {
                        "display_name": "Python 3",
                        "language": "python",
                        "name": "python3",
                    }
                }
            )
        )
        self.save()
        self.kernel = Kernel(self.folder / "files")
        self.lock = asyncio.Lock()
        self.task = None
        self.research_runner = None
        self.active_cell = None
        self.subscribers = set()
        self.resume = asyncio.Event()
        self.resume.set()
        self.redirects = []
        last = self.db.execute(
            "SELECT id,state FROM runs WHERE project=? ORDER BY rowid DESC LIMIT 1",
            (self.id,),
        ).fetchone()
        self.run_id, self.state = tuple(last) if last else (None, "idle")

    def pulse(self):
        for event in self.subscribers:
            event.set()

    def log(self, kind, title, detail="", cell=None):
        with self.db:
            self.db.execute(
                "INSERT INTO events(project,run,at,kind,title,detail,cell) VALUES(?,?,?,?,?,?,?)",
                (
                    self.id,
                    self.run_id,
                    stamp(),
                    kind,
                    redact(title),
                    redact(detail[:2000]),
                    cell,
                ),
            )
        self.pulse()

    def set_state(self, state):
        self.state = state
        with self.db:
            self.db.execute("UPDATE runs SET state=? WHERE id=?", (state, self.run_id))
        self.pulse()

    def begin(self):
        self.run_id = str(uuid4())
        self.state = "running"
        self.resume.set()
        self.redirects.clear()
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES(?,?,?,?)",
                (self.run_id, self.id, stamp(), self.state),
            )
        self.pulse()

    def snapshot(self):
        events = self.db.execute(
            "SELECT seq,run,at,kind,title,detail,cell FROM events WHERE project=? ORDER BY seq DESC LIMIT 180",
            (self.id,),
        ).fetchall()
        from sift_engine.research import latest
        from sift_engine.research_store import project_model_selection

        research = latest(self)
        return {
            "research": research.snapshot() if research else None,
            "model_selection": project_model_selection(self),
            **self.info,
            "state": self.state,
            "run": self.run_id,
            "kernel": "ready" if self.kernel.alive else "offline",
            "active_cell": self.active_cell,
            "sources": list_sources(self.folder),
            "cells": self.nb.cells,
            "events": [dict(e) for e in reversed(events)],
        }

    def add(self, source, note=False):
        if len(self.nb.cells) >= 96:
            raise ValueError("The notebook has reached its cell limit.")
        cell = (nbformat.v4.new_markdown_cell if note else nbformat.v4.new_code_cell)(
            source=source
        )
        self.nb.cells.append(cell)
        self.save()
        self.log(
            "note" if note else "write",
            "Note added" if note else "Cell written",
            cell=cell.id,
        )
        return cell.id

    def edit(self, cid, source):
        cell = self.cell(cid)
        if cell.cell_type != "code":
            raise ValueError("Select a code cell.")
        cell.source, cell.outputs, cell.execution_count = source, [], None
        cell.metadata.pop("sift", None)
        self.save()
        self.log("write", "Cell edited", cell=cid)

    def idle(self):
        if (
            self.research_runner is not None
            or self.lock.locked()
            or self.task
            and not self.task.done()
        ):
            raise HTTPException(409, "The branch is busy.")

    async def shutdown(self):
        if self.research_runner is not None:
            await self.research_runner.shutdown()
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await self.kernel.stop()


def output_text(cell):
    parts = []
    for out in cell.get("outputs", []):
        if out.output_type == "stream":
            parts.append(out.text)
        elif out.output_type == "error":
            parts.append(f"{out.ename}: {out.evalue}")
        else:
            parts.append(
                str(
                    out.data.get("text/plain")
                    or json.dumps(out.data.get("application/json", "Image captured"))
                )
            )
    return "\n".join(parts)[:2400]
