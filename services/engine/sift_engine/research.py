"""Authenticated research sessions and explicit user controls."""

import asyncio
from typing import Literal
from uuid import UUID

import nbformat
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from sift_engine.orchestrator import Runner
from sift_engine.projects import workspace
from sift_engine.providers import Connection
from sift_engine.research_store import ResearchStore
from sift_engine.responses import DOLLAR, official, redact
from sift_engine.security import authorized

router = APIRouter(dependencies=[Depends(authorized)])
Model = Literal["gpt-5.4", "gpt-5.4-mini"]


class Roles(BaseModel):
    pi: Model = "gpt-5.4"
    branch: Model = "gpt-5.4-mini"
    critic: Model = "gpt-5.4"
    replicator: Model = "gpt-5.4-mini"
    synthesizer: Model = "gpt-5.4-mini"


class Settings(BaseModel):
    action: Literal["start", "resume"]
    sample: bool
    run_cap: float = Field(default=5, gt=0, le=1000, allow_inf_nan=False)
    project_cap: float = Field(default=5, gt=0, le=10000, allow_inf_nan=False)
    roles: Roles = Field(default_factory=Roles)


class Request(BaseModel):
    connection: Connection
    settings: Settings


class Command(BaseModel):
    node: str = ""
    scope: Literal["task", "branch"] = "task"
    action: Literal["pause", "resume", "stop", "redirect", "approve"]
    message: str = Field(default="", max_length=1200)


def latest(p):
    row = p.db.execute(
        "SELECT id FROM research_runs WHERE project=? ORDER BY rowid DESC LIMIT 1",
        (p.id,),
    ).fetchone()
    return ResearchStore(p, row[0]) if row else None


def current(pid):
    p = workspace().project(pid)
    store = latest(p)
    if not store:
        raise HTTPException(404, "This project has no research run.")
    return p, store


@router.post("/projects/{pid}/research", status_code=202)
async def start(pid: UUID, request: Request):
    p = workspace().project(pid)
    cfg = request.settings
    conn = request.connection
    if not official(conn) or not conn.key.get_secret_value():
        raise HTTPException(
            400, "Select an OpenAI profile saved in the system keychain."
        )
    if p.research_runner:
        if cfg.action == "resume" and p.research_runner.s.info()["state"] == "paused":
            p.research_runner.s.run_state("running")
            p.research_runner.signal()
            return {"id": p.research_runner.s.run}
        raise HTTPException(409, "A project run is already open.")
    p.idle()
    if cfg.action == "start":
        store = ResearchStore.create(p, cfg)
        store.add("plan", "pi", "Design research plan", params={"operation": "plan"})
        store.trace(
            "plan",
            "opt_in",
            f"Local operator authorized standard OpenAI inference up to ${min(cfg.run_cap, cfg.project_cap):.2f}.",
        )
    else:
        store = latest(p)
        if not store or store.info()["state"] not in {
            "paused",
            "interrupted",
            "failed",
            "budget_limited",
        }:
            raise HTTPException(409, "No resumable research checkpoint.")
        with store.db:
            store.db.execute("BEGIN IMMEDIATE")
            run_cap, project_cap = (
                int(cfg.run_cap * DOLLAR),
                int(cfg.project_cap * DOLLAR),
            )
            committed = store.db.execute(
                "SELECT COALESCE(sum(CASE WHEN status='reserved' THEN maximum ELSE cost END),0) FROM research_calls WHERE run=?",
                (store.run,),
            ).fetchone()[0]
            if run_cap < committed or project_cap < store.project_cost()[0]:
                raise HTTPException(
                    409,
                    "A cap cannot be lower than spending already charged or reserved.",
                )
            old_cap = store.info()["cap"]
            if run_cap > old_cap:
                for n in store.nodes():
                    store.db.execute(
                        "UPDATE research_nodes SET budget=? WHERE run=? AND id=?",
                        (
                            min(run_cap, n["budget"] * run_cap // max(1, old_cap)),
                            store.run,
                            n["id"],
                        ),
                    )
            for n in store.nodes():
                if n["state"] in {"error", "blocked", "running"}:
                    restored = store.branch_policy(n["branch"]).get("state", "pending")
                    store.db.execute(
                        "UPDATE research_nodes SET state=? WHERE run=? AND id=?",
                        (restored, store.run, n["id"]),
                    )
            store.db.execute(
                "UPDATE research_runs SET cap=? WHERE id=?", (run_cap, store.run)
            )
            store.db.execute(
                "UPDATE research_settings SET cap=? WHERE project=?",
                (project_cap, p.id),
            )
        store.run_state("running")
        store.trace(
            "plan",
            "resume",
            "Restored completed tasks, call reservations and frozen candidates.",
        )
    r = Runner(store, conn)
    p.research_runner = r
    r.main = asyncio.create_task(r.schedule())
    return {"id": store.run}


@router.post("/projects/{pid}/research/control")
async def control(pid: UUID, c: Command):
    p, s = current(pid)
    runner = p.research_runner
    if not runner:
        raise HTTPException(409, "Resume the run with a saved provider first.")
    if not c.node:
        if c.action == "stop":
            s.run_state("stopped")
            for n in s.nodes():
                if n["state"] not in {"complete", "rejected", "pruned", "killed"}:
                    s.state(n["id"], "killed", "Stopped by operator.")
        elif c.action in {"pause", "resume"}:
            s.run_state("paused" if c.action == "pause" else "running")
        else:
            raise HTTPException(400, "Select an agent for this action.")
        s.trace("", "operator", c.action)
        runner.signal()
        return {"state": s.info()["state"]}
    try:
        selected = s.node(c.node)
    except ValueError:
        raise HTTPException(404, "Unknown research task.") from None
    if c.scope == "branch" and not selected["branch"]:
        raise HTTPException(400, "Select a task belonging to a branch.")
    if c.scope == "branch" and c.action == "approve":
        raise HTTPException(400, "Approve a specific pending call.")

    targets = (
        [n for n in s.nodes() if n["branch"] and n["branch"] == selected["branch"]]
        if c.scope == "branch" and selected["branch"]
        else [selected]
    )
    if c.action == "redirect":
        if not c.message.strip():
            raise HTTPException(400, "Enter a direction.")
        if any(
            len(s.restore(n["id"], "directions", [])) >= 12
            for n in targets
            if n["state"] not in {"complete", "killed", "pruned", "rejected"}
        ):
            raise HTTPException(400, "Direction limit reached.")
    policy = s.branch_policy(selected["branch"])
    if c.scope == "branch":
        if policy.get("state") == "killed" and c.action != "stop":
            raise HTTPException(409, "This branch has been stopped.")
        if c.action in {"pause", "stop", "resume"}:
            if c.action == "resume":
                policy.pop("state", None)
            else:
                policy["state"] = "paused" if c.action == "pause" else "killed"
        elif c.action == "redirect":
            directions = policy.get("directions", [])
            if len(directions) >= 12:
                raise HTTPException(400, "Direction limit reached.")
            policy["directions"] = [*directions, redact(c.message.strip())]
        s.checkpoint("branch-policy", selected["branch"], policy)
        s.trace(
            c.node,
            "branch_control",
            c.action + " applied to present and future tasks in " + selected["branch"],
        )
    elif c.action == "resume" and policy.get("state") in {"paused", "killed"}:
        raise HTTPException(
            409, "Resume the branch before resuming an individual task."
        )
    for n in targets:
        nid = n["id"]
        state = n["state"]
        if state in {"complete", "killed", "pruned", "rejected"}:
            continue
        if c.action == "stop":
            s.state(nid, "killed", "Stopped by operator.")
            if nid in runner.active:
                runner.active[nid].cancel()
        elif c.action == "pause" and state in {"running", "pending"}:
            s.state(nid, "paused", "Paused before the next action.")
        elif c.action == "resume" and state == "paused":
            s.state(
                nid,
                "running" if nid in runner.active else "pending",
                "Resumed by operator.",
            )
        elif c.action == "approve" and state == "approval":
            maximum = s.restore(nid, "approval", 0)
            if not maximum:
                raise HTTPException(409, "No reserved amount to approve.")
            with s.db:
                s.db.execute(
                    "UPDATE research_nodes SET approved=? WHERE run=? AND id=?",
                    (maximum, s.run, nid),
                )
            s.state(
                nid,
                "paused" if policy.get("state") == "paused" else "pending",
                f"Approved up to ${maximum / DOLLAR:.4f}.",
            )
        elif c.action == "redirect":
            prior = s.restore(nid, "directions", [])
            s.checkpoint(nid, "directions", prior + [redact(c.message.strip())])
            s.memory(nid, "direction", c.message.strip())
        s.trace(nid, "operator", c.action + " " + redact(c.message))
    runner.signal()
    return {"state": s.info()["state"]}


@router.get("/projects/{pid}/research/trace")
async def trace(pid: UUID, before: int | None = None, node: str | None = None):
    _, s = current(pid)
    return {"trace": s.trace_page(before, node)}


@router.get("/projects/{pid}/research/notebook/{node}")
async def notebook(pid: UUID, node: str):
    _, s = current(pid)
    n = s.node(node)
    if not n["notebook"]:
        raise HTTPException(404, "This task has no notebook yet.")
    path = s.relative(n["notebook"])
    if not path.is_file():
        raise HTTPException(404, "The notebook is not yet saved.")
    return nbformat.read(path, as_version=4)


@router.get("/projects/{pid}/research/evidence/{entry}")
async def evidence(pid: UUID, entry: UUID):
    _, s = current(pid)
    r = s.db.execute(
        "SELECT l.* FROM research_ledger l JOIN research_runs r ON r.id=l.run WHERE l.id=? AND r.project=?",
        (str(entry), str(pid)),
    ).fetchone()
    if not r:
        raise HTTPException(404, "Unknown ledger entry.")
    book = nbformat.read(s.relative(r["notebook"]), as_version=4)
    return {"entry": dict(r), "cell": next(c for c in book.cells if c.id == r["cell"])}
