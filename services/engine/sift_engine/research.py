"""Authenticated research sessions and explicit user controls."""

import asyncio
import json
import hashlib
import re
from urllib.parse import quote
from typing import Annotated, Literal
from uuid import UUID

import nbformat
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from sift_engine.orchestrator import Runner
from sift_engine.projects import workspace
from sift_engine.providers import Connection
from sift_engine.research_store import (
    BudgetLimit,
    ResearchStore,
    project_model_selection,
    usd,
)
from sift_engine import responses
from sift_engine.responses import DOLLAR, official, redact
from sift_engine.security import authorized

router = APIRouter(dependencies=[Depends(authorized)])
Model = Annotated[str, Field(min_length=1, max_length=200)]


class Roles(BaseModel):
    pi: Model = "gpt-5.4"
    discovery: Model = "gpt-5.4-mini"
    literature: Model = "gpt-5.4-mini"
    branch: Model = "gpt-5.4-mini"
    critic: Model = "gpt-5.4"
    replicator: Model = "gpt-5.4-mini"
    synthesizer: Model = "gpt-5.4-mini"


PricedModel = Literal["gpt-5.4", "gpt-5.4-mini"]


class ProjectModels(BaseModel):
    model: PricedModel
    overrides: dict[Literal["lead", "workers", "critic"], PricedModel] = Field(
        default_factory=dict
    )

    def assignments(self):
        workers = self.overrides.get("workers", self.model)
        names = dict.fromkeys(Roles.model_fields, workers)
        names.update(
            pi=self.overrides.get("lead", self.model),
            critic=self.overrides.get("critic", self.model),
        )
        return Roles(**names)


class Settings(BaseModel):
    action: Literal["start", "resume"]
    sample: bool
    source_access: Literal["ask", "attachments_only"] = "ask"
    run_cap: float = Field(default=5, gt=0, le=1000, allow_inf_nan=False)
    project_cap: float = Field(default=5, gt=0, le=10000, allow_inf_nan=False)
    roles: Roles = Field(default_factory=Roles)
    model_selection: ProjectModels | None = None


class Request(BaseModel):
    connection: Connection
    settings: Settings


class Command(BaseModel):
    node: str = ""
    scope: Literal["task", "branch"] = "task"
    request_id: str = Field(default="", max_length=64)
    action: Literal["pause", "resume", "stop", "redirect", "approve", "decline"]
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
    is_local = responses.local(conn)
    if not is_local and (not official(conn) or not conn.key.get_secret_value()):
        raise HTTPException(
            400, "Select a configured local model or a supported remote provider."
        )
    if p.research_runner:
        if cfg.action == "resume" and p.research_runner.s.info()["state"] == "paused":
            p.research_runner.s.run_state("running")
            p.research_runner.signal()
            return {"id": p.research_runner.s.run}
        raise HTTPException(409, "A project run is already open.")
    p.idle()
    if cfg.action == "start":
        if is_local:
            cfg.model_selection = None
            cfg.roles = Roles(**dict.fromkeys(Roles.model_fields, conn.model))
        else:
            if cfg.model_selection is None and "roles" not in cfg.model_fields_set:
                previous = project_model_selection(p)
                if previous:
                    cfg.model_selection = ProjectModels.model_validate(previous)
                elif conn.model in responses.PRICES:
                    cfg.model_selection = ProjectModels(model=conn.model)
            if cfg.model_selection:
                cfg.roles = cfg.model_selection.assignments()
            if any(
                name not in responses.PRICES for name in cfg.roles.model_dump().values()
            ):
                raise HTTPException(
                    400, "Choose a supported priced model for each remote role."
                )
        try:
            store = ResearchStore.create(p, cfg)
        except BudgetLimit as exc:
            raise HTTPException(409, str(exc)) from None
        store.checkpoint("lead", "source_access", cfg.source_access)
        store.checkpoint(
            "lead",
            "provider",
            {"local": is_local, "model": conn.model if is_local else ""},
        )
        operation = (
            "plan" if cfg.sample or p.info.get("starter") == "sensor" else "lead"
        )
        store.add("plan", "pi", "Lead", params={"operation": operation})
        store.conversation("plan", "user", p.info["question"])
        store.trace(
            "plan",
            "opt_in",
            "Local operator selected on-device inference."
            if is_local
            else f"Local operator authorized standard OpenAI inference up to {usd(int(min(cfg.run_cap, cfg.project_cap) * DOLLAR))}.",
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
        previous = store.restore("lead", "provider", {"local": False})
        if previous["local"] != is_local or (
            is_local and previous.get("model") != conn.model
        ):
            raise HTTPException(
                409,
                "Resume with the original provider and model, or start a new study.",
            )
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
    if c.node == "plan" and c.action == "redirect" and c.scope == "task":
        text = redact(c.message.strip())
        if not text:
            raise HTTPException(400, "Enter a direction.")
        directions = s.restore("lead", "directions", [])
        if len(directions) >= 24:
            raise HTTPException(400, "The Lead has reached this run’s direction limit.")
        s.checkpoint("lead", "directions", [*directions, text])
        if s.attachment_scope():
            for task in s.nodes():
                if (
                    task["params"].get("operation") == "discover"
                    and task["state"] == "approval"
                    and s.restore(task["id"], "network_request")
                ):
                    s.checkpoint(task["id"], "network_request", None)
                    s.state(
                        task["id"],
                        "pending",
                        "Lead restricted discovery to the supplied sources.",
                    )
        s.conversation("plan", "user", text)
        s.trace(
            "plan",
            "operator",
            "Direction supplied to current and future agents: " + text,
        )
        runner.signal()
        return {"state": s.info()["state"]}
    network = s.restore(c.node, "network_request")
    if (
        c.action in {"approve", "decline"}
        and selected["state"] == "approval"
        and network
    ):
        if c.scope != "task":
            raise HTTPException(
                400, "Select the agent requesting this specific network action."
            )
        if c.request_id != network["id"]:
            raise HTTPException(
                409,
                "The requested source approval changed. Review the current destination.",
            )
        decision = "approved" if c.action == "approve" else "declined"
        target = (
            "paused"
            if s.branch_policy(selected["branch"]).get("state") == "paused"
            else "pending"
        )
        # The decision, removal of the prompt, and rescheduling are one durable transition.
        with s.db:
            s.db.executemany(
                "INSERT OR REPLACE INTO research_checkpoints VALUES(?,?,?,?)",
                [
                    (
                        s.run,
                        c.node,
                        "network-" + network["id"],
                        json.dumps({"state": decision}),
                    ),
                    (s.run, c.node, "network_request", "null"),
                ],
            )
            s.db.execute(
                "UPDATE research_nodes SET state=?,detail=? WHERE run=? AND id=?",
                (target, "Source request " + decision + " by operator.", s.run, c.node),
            )
        s.trace(c.node, "source_consent", decision + " " + network["description"])
        runner.signal()
        return {"state": s.info()["state"]}
    if c.action == "decline":
        raise HTTPException(409, "There is no pending source request for this agent.")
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


@router.get("/projects/{pid}/research/source/{source_id}/file")
async def download_source(pid: UUID, source_id: str):
    _, store = current(pid)
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", source_id):
        raise HTTPException(404, "Unknown source.")
    receipt = store.restore("source-registry", source_id, {})
    if (
        not receipt.get("included")
        or not receipt.get("path")
        or not receipt.get("sha256")
    ):
        raise HTTPException(404, "This source has no saved study copy.")
    try:
        file = store.relative(receipt["path"])
        with file.open("rb") as stream:
            content = stream.read(16 * 1024 * 1024 + 1)
    except (OSError, ValueError):
        raise HTTPException(404, "The saved study copy is unavailable.") from None
    if (
        len(content) > 16 * 1024 * 1024
        or hashlib.sha256(content).hexdigest() != receipt["sha256"]
    ):
        raise HTTPException(409, "The file does not match the recorded study copy.")
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(file.name, safe=""),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
