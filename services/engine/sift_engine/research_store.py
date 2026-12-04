"""Durable graph state, atomic spend reservations and immutable output references."""

import hashlib
import json
import math
import re
from uuid import uuid4

from sift_engine.lab import stamp
from sift_engine.responses import DOLLAR, clean, redact

SCHEMA = """
CREATE TABLE IF NOT EXISTS research_settings(project TEXT PRIMARY KEY, cap INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS research_runs(id TEXT PRIMARY KEY, project TEXT NOT NULL, created TEXT NOT NULL, state TEXT NOT NULL, cap INTEGER NOT NULL, models TEXT NOT NULL, sample INTEGER NOT NULL, report TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS research_by_project ON research_runs(project,created);
CREATE TABLE IF NOT EXISTS research_nodes(run TEXT NOT NULL,id TEXT NOT NULL,role TEXT NOT NULL,label TEXT NOT NULL,state TEXT NOT NULL,deps TEXT NOT NULL,params TEXT NOT NULL,branch TEXT NOT NULL,detail TEXT NOT NULL DEFAULT '',notebook TEXT,budget INTEGER NOT NULL,approved INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(run,id));
CREATE TABLE IF NOT EXISTS research_trace(seq INTEGER PRIMARY KEY, run TEXT NOT NULL, node TEXT NOT NULL, at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS research_trace_run ON research_trace(run,seq);
CREATE TABLE IF NOT EXISTS research_calls(id TEXT PRIMARY KEY,run TEXT NOT NULL,node TEXT NOT NULL,model TEXT NOT NULL,maximum INTEGER NOT NULL,cost INTEGER NOT NULL DEFAULT 0,status TEXT NOT NULL,input_tokens INTEGER,cached_tokens INTEGER,output_tokens INTEGER,response TEXT,at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS research_calls_run ON research_calls(run,node);
CREATE TABLE IF NOT EXISTS research_ledger(id TEXT PRIMARY KEY, run TEXT NOT NULL,node TEXT NOT NULL,metric TEXT NOT NULL,value REAL,phase TEXT NOT NULL,cell TEXT NOT NULL,notebook TEXT NOT NULL,code_hash TEXT NOT NULL,data_hash TEXT NOT NULL,seed INTEGER NOT NULL,at TEXT NOT NULL, UNIQUE(run,node,cell,metric));
CREATE TABLE IF NOT EXISTS research_memory(seq INTEGER PRIMARY KEY,project TEXT NOT NULL,run TEXT NOT NULL,node TEXT NOT NULL,kind TEXT NOT NULL,text TEXT NOT NULL,UNIQUE(run,node,kind,text));
CREATE TABLE IF NOT EXISTS research_thread(seq INTEGER PRIMARY KEY,run TEXT NOT NULL,node TEXT NOT NULL,role TEXT NOT NULL,text TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS research_checkpoints(run TEXT NOT NULL,node TEXT NOT NULL,name TEXT NOT NULL,value TEXT NOT NULL,PRIMARY KEY(run,node,name));
"""


def setup(db):
    db.executescript(SCHEMA)
    columns = {r[1] for r in db.execute("PRAGMA table_info(research_calls)")}
    if "streamed_chars" not in columns:
        db.execute(
            "ALTER TABLE research_calls ADD COLUMN streamed_chars INTEGER NOT NULL DEFAULT 0"
        )
    with db:
        db.execute(
            "UPDATE research_calls SET status='unconfirmed',cost=maximum WHERE status='reserved'"
        )
        db.execute("UPDATE research_nodes SET state='pending' WHERE state='running'")
        db.execute("UPDATE research_runs SET state='interrupted' WHERE state='running'")


class KernelEvidenceError(ValueError):
    """A completed kernel action did not produce a usable measurement."""


class TaskInactive(Exception):
    """A control changed between the gate and a provider retry."""


class BudgetLimit(ValueError):
    pass


def usd(nanodollars):
    whole, fraction = divmod(nanodollars, DOLLAR)
    decimals = f"{fraction:09d}".rstrip("0").ljust(2, "0")
    return f"${whole}.{decimals}"


def require_budget(scope, limit, committed, reservation):
    if committed + reservation <= limit:
        return
    raise BudgetLimit(
        f"{scope} cap of {usd(limit)} would be exceeded. "
        f"{usd(committed)} committed, {usd(reservation)} needed for this call."
    )


class ApprovalNeeded(ValueError):
    def __init__(self, maximum):
        self.maximum = maximum
        super().__init__(f"Approve a call reserving up to {usd(maximum)}.")


def unpack(row):
    node = dict(row)
    for field in ("deps", "params"):
        node[field] = json.loads(node[field])
    return node


def project_model_selection(project):
    row = project.db.execute(
        """SELECT c.value FROM research_runs r JOIN research_checkpoints c ON c.run=r.id
           WHERE r.project=? AND c.node='lead' AND c.name='model_selection'
           ORDER BY r.rowid DESC LIMIT 1""",
        (project.id,),
    ).fetchone()
    return json.loads(row[0]) if row else None


class ResearchStore:
    def __init__(self, p, rid):
        self.project, self.db, self.run = p, p.db, rid

    @classmethod
    def create(cls, p, settings):
        rid = str(uuid4())
        store = cls(p, rid)
        project_cap = int(settings.project_cap * DOLLAR)
        with p.db:
            p.db.execute("BEGIN IMMEDIATE")
            committed, _ = store.project_cost()
            if project_cap < committed:
                raise BudgetLimit(
                    f"Project cap must cover {usd(committed)} already committed."
                )
            p.db.execute(
                "INSERT INTO research_settings VALUES(?,?) ON CONFLICT(project) DO UPDATE SET cap=excluded.cap",
                (p.id, project_cap),
            )
            p.db.execute(
                "INSERT INTO research_runs(id,project,created,state,cap,models,sample) VALUES(?,?,?,'running',?,?,?)",
                (
                    rid,
                    p.id,
                    stamp(),
                    int(settings.run_cap * DOLLAR),
                    json.dumps(settings.roles.model_dump()),
                    settings.sample,
                ),
            )
            if settings.model_selection:
                p.db.execute(
                    "INSERT INTO research_checkpoints(run,node,name,value) VALUES(?,'lead','model_selection',?)",
                    (rid, settings.model_selection.model_dump_json()),
                )
        return store

    def info(self):
        return dict(
            self.db.execute(
                "SELECT * FROM research_runs WHERE id=? AND project=?",
                (self.run, self.project.id),
            ).fetchone()
        )

    def trace(self, node, kind, detail):
        if node in {"selection", "freeze", "protocol"} and kind in {
            "decision",
            "allocation",
            "prune",
        }:
            self.conversation(node, "lead", str(detail))
        with self.db:
            self.db.execute(
                "INSERT INTO research_trace(run,node,at,kind,detail) VALUES(?,?,?,?,?)",
                (self.run, node, stamp(), kind, redact(str(detail))[:110000]),
            )
        self.project.pulse()

    def memory(self, node, kind, text):
        if kind in {
            "plan",
            "finding",
            "review",
            "dataset",
            "assumptions",
            "direction",
            "pruned",
        }:
            self.finding(node, text)
        if kind == "plan":
            self.conversation(node, "lead", text)
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO research_memory(project,run,node,kind,text) VALUES(?,?,?,?,?)",
                (self.project.id, self.run, node, kind, redact(text)[:1600]),
            )

    def recall(self):
        return [
            dict(r)
            for r in self.db.execute(
                "SELECT node,kind,text FROM research_memory WHERE project=? ORDER BY seq DESC LIMIT 32",
                (self.project.id,),
            )
        ]

    def checkpoint(self, node, name, value):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO research_checkpoints VALUES(?,?,?,?)",
                (self.run, node, name, json.dumps(clean(value), allow_nan=False)),
            )

    def restore(self, node, name, default=None):
        row = self.db.execute(
            "SELECT value FROM research_checkpoints WHERE run=? AND node=? AND name=?",
            (self.run, node, name),
        ).fetchone()
        return json.loads(row[0]) if row else default

    def conversation(self, node, role, text):
        text = redact(text.strip())[:2400]
        if not text:
            return
        with self.db:
            # Lead decisions can be replayed after the last durable checkpoint.
            if (
                role == "lead"
                and self.db.execute(
                    "SELECT 1 FROM research_thread WHERE run=? AND node=? AND role=? AND text=?",
                    (self.run, node, role, text),
                ).fetchone()
            ):
                return
            self.db.execute(
                "INSERT INTO research_thread(run,node,role,text,at) VALUES(?,?,?,?,?)",
                (self.run, node, role, text, stamp()),
            )
        self.project.pulse()

    def progress(self, node, text):
        self.checkpoint(node, "progress", text)
        self.project.pulse()

    def finding(self, node, text):
        values = self.restore(node, "findings", [])
        if text and text not in values:
            self.checkpoint(node, "findings", [*values, text[:1100]][-20:])
            self.project.pulse()

    def directions(self, node):
        return [
            *self.restore("lead", "directions", []),
            *self.restore(node, "directions", []),
        ]

    def attachment_scope(self):
        if self.restore("lead", "source_access") == "attachments_only":
            return True
        words = [self.project.info["question"], *self.restore("lead", "directions", [])]
        pattern = (
            r"\b(?:only|solely|exclusively)\b.{0,36}\b(?:supplied|provided|attached|uploaded|local files?)\b"
            r"|\b(?:supplied|provided|attached|uploaded)\b.{0,38}\b(?:only|exclusively)\b"
            r"|\b(?:do not|don't|never|no|without)\b.{0,18}\b(?:external|web searches?|internet|network|online sources?)\b"
        )
        return any(re.search(pattern, text, re.I) for text in words)

    def run_sources(self):
        return [
            json.loads(row[0])
            for row in self.db.execute(
                "SELECT value FROM research_checkpoints WHERE run=? AND node='source-registry' ORDER BY rowid",
                (self.run,),
            )
        ]

    def source(self, node, record):
        prior = self.restore("source-registry", record["id"], {})
        if prior.get("included") and not record.get("included"):
            record = {**record, **prior}
        elif (
            prior.get("status") == "unavailable" and record.get("status") == "proposed"
        ):
            # Replaying a catalog selection does not establish that a failed read recovered.
            record = {**record, "status": "unavailable", "reason": prior["reason"]}
        self.checkpoint("source-registry", record["id"], record)
        ids = self.restore(node, "sources", [])
        if record["id"] not in ids:
            self.checkpoint(node, "sources", [*ids, record["id"]])
        self.project.pulse()

    def branch_policy(self, branch):
        return self.restore("branch-policy", branch, {}) if branch else {}

    def add(self, node, role, label, deps=(), params=None, branch="", budget=None):
        policy = self.branch_policy(branch)
        state = policy.get("state", "pending")
        with self.db:
            inserted = self.db.execute(
                "INSERT OR IGNORE INTO research_nodes(run,id,role,label,state,deps,params,branch,budget) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    self.run,
                    node,
                    role,
                    redact(label),
                    state,
                    json.dumps(deps),
                    json.dumps(clean(params or {})),
                    branch,
                    self.info()["cap"] if budget is None else budget,
                ),
            )
            if inserted.rowcount and policy.get("directions"):
                self.db.execute(
                    "INSERT OR IGNORE INTO research_checkpoints VALUES(?,?,?,?)",
                    (self.run, node, "directions", json.dumps(policy["directions"])),
                )

    def nodes(self):
        return [
            unpack(r)
            for r in self.db.execute(
                "SELECT * FROM research_nodes WHERE run=? ORDER BY rowid", (self.run,)
            )
        ]

    def node(self, node):
        r = self.db.execute(
            "SELECT * FROM research_nodes WHERE run=? AND id=?", (self.run, node)
        ).fetchone()
        if not r:
            raise ValueError("Unknown research task.")
        return unpack(r)

    def state(self, node, state, detail=""):
        with self.db:
            self.db.execute(
                "UPDATE research_nodes SET state=?,detail=? WHERE run=? AND id=?",
                (state, redact(detail), self.run, node),
            )
        self.trace(node, "state", detail or state)

    def run_state(self, state):
        with self.db:
            self.db.execute(
                "UPDATE research_runs SET state=? WHERE id=?", (state, self.run)
            )
        self.project.pulse()

    def trace_page(self, before=None, node=None):
        return [
            dict(r)
            for r in self.db.execute(
                "SELECT seq,node,at,kind,detail FROM research_trace WHERE run=? AND seq<? AND (? IS NULL OR node=?) ORDER BY seq DESC LIMIT 100",
                (self.run, before if before is not None else 2**62, node, node),
            )
        ]

    def ledger(self, node=None):
        return [
            dict(r)
            for r in self.db.execute(
                "SELECT * FROM research_ledger WHERE run=? AND (? IS NULL OR node=?) ORDER BY rowid",
                (self.run, node, node),
            )
        ]

    def ingest(self, node, phase, path, cell, data_hash, seed):
        # Only called after Jupyter returned a successful execute_reply. Only
        # numeric observations from application/json output enter the ledger.
        source_hash = hashlib.sha256(cell.source.encode()).hexdigest()
        if cell.metadata.sift.get(
            "status"
        ) != "complete" or source_hash != cell.metadata.sift.get("code_hash"):
            raise ValueError("Cell execution could not be verified.")
        observations = {}
        for out in cell.get("outputs", []):
            data = out.get("data", {}).get("application/json")
            if isinstance(data, dict):
                for k, v in data.items():
                    if (
                        isinstance(k, str)
                        and 0 < len(k) <= 80
                        and (v is None or type(v) in (float, int) and math.isfinite(v))
                    ):
                        if k in observations:
                            raise KernelEvidenceError(
                                "A cell emitted duplicate metric names."
                            )
                        observations[k] = v
        if not observations:
            raise KernelEvidenceError("The kernel emitted no structured metrics.")
        with self.db:
            for key, value in observations.items():
                self.db.execute(
                    "INSERT OR IGNORE INTO research_ledger VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        str(uuid4()),
                        self.run,
                        node,
                        redact(key),
                        value,
                        phase,
                        cell.id,
                        str(path),
                        source_hash,
                        data_hash,
                        seed,
                        stamp(),
                    ),
                )
        self.project.pulse()

    def relative(self, path):
        path = (self.project.folder / path).resolve()
        if not path.is_relative_to(self.project.folder.resolve()):
            raise ValueError("Invalid project path.")
        return path

    def snapshot(self):
        info = self.info()
        calls = [
            dict(r)
            for r in self.db.execute(
                "SELECT node,model,input_tokens,cached_tokens,output_tokens,cost,maximum,status,response,streamed_chars FROM research_calls WHERE run=? ORDER BY rowid",
                (self.run,),
            )
        ]
        cost = sum(c["cost"] for c in calls)
        reserve = sum(c["maximum"] for c in calls if c["status"] == "reserved")
        uncertain = sum(c["cost"] for c in calls if c["status"] == "unconfirmed")
        for c in calls:
            c["cost"] /= DOLLAR
            c["maximum"] /= DOLLAR
        ptotal, pcap = self.project_cost()
        nodes = self.nodes()
        live = {}
        for row in self.db.execute(
            "SELECT node,name,value FROM research_checkpoints WHERE run=? AND name IN ('progress','findings','sources','network_request','verdict','accepted','matched')",
            (self.run,),
        ):
            live.setdefault(row["node"], {})[row["name"]] = json.loads(row["value"])
        for n in nodes:
            checkpoints = live.get(n["id"], {})
            n["progress"] = checkpoints.get("progress", "")
            n["findings"] = checkpoints.get("findings", [])
            n["sources"] = checkpoints.get("sources", [])
            n["approval"] = (
                checkpoints.get("network_request") if n["state"] == "approval" else None
            )
            n["verdict"] = (checkpoints.get("verdict") or {}).get("decision")
            if n["id"] == "table-review" and "accepted" in checkpoints:
                n["verdict"] = "accepted" if checkpoints["accepted"] else "inconclusive"
            elif n["id"] == "source-review" and "accepted" in checkpoints:
                n["verdict"] = (
                    "supported" if checkpoints["accepted"] else "inconclusive"
                )
            elif n["role"] == "replicator" and "matched" in checkpoints:
                n["verdict"] = "reproduced" if checkpoints["matched"] else "disagreed"
            n["hypothesis"] = n["params"].get("hypothesis", {}).get("hypothesis", "")
            n["reviewed_node"] = n["params"].get("source")
            n["parent"] = (
                n["params"].get("parent")
                or (
                    n["deps"][0]
                    if n["params"].get("operation") in {"repair", "review"}
                    and n["deps"]
                    else None
                )
                or n["reviewed_node"]
                or ("plan" if n["id"] != "plan" else None)
            )
            n.pop("params")
            n["budget"] /= DOLLAR
        recent = self.trace_page()
        for entry in recent:
            entry["detail"] = entry["detail"][:1200]
        rating = None
        if info["report"] and info["state"] == "complete":
            rating = self.restore("report", "conclusion")
            if rating is None:
                # Existing reports retain their immutable Markdown and capture files.
                from sift_engine.conclusions import historical_conclusion

                rating = historical_conclusion(self)
        if rating is not None:
            panel = self.restore("protocol", "panel_methods")
            if panel or rating["verdict"] == "Inconclusive":
                primaries = set(
                    self.restore(
                        "report",
                        "primary_methods",
                        self.restore("panel-review", "leaders", []),
                    )
                )
                if rating["verdict"] == "Inconclusive":
                    primaries.clear()
                for n in nodes:
                    if n.get("branch"):
                        n["interpretation"] = (
                            "primary" if n["branch"] in primaries else "diagnostic"
                        )
        return {
            "id": self.run,
            "conclusion": rating,
            "state": info["state"],
            "run_cap": info["cap"] / DOLLAR,
            "project_cap": pcap / DOLLAR,
            "spent": (cost - uncertain) / DOLLAR,
            "reserved": reserve / DOLLAR,
            "unconfirmed": uncertain / DOLLAR,
            "project_spent": ptotal / DOLLAR,
            "nodes": nodes,
            "thread": [
                dict(row)
                for row in self.db.execute(
                    "SELECT node,role,text,at FROM research_thread WHERE run=? ORDER BY seq",
                    (self.run,),
                )
            ],
            "sources": self.run_sources(),
            "ledger": self.ledger(),
            "trace": list(reversed(recent)),
            "calls": calls,
            "memory": self.recall(),
            "roles": json.loads(info["models"]),
            "model_selection": self.restore("lead", "model_selection"),
            "report": info["report"],
        }

    def project_cost(self):
        return self.db.execute(
            """SELECT COALESCE(sum(CASE WHEN c.status='reserved' THEN c.maximum ELSE c.cost END),0),
            (SELECT cap FROM research_settings WHERE project=?) FROM research_calls c JOIN research_runs r ON r.id=c.run WHERE r.project=?""",
            (self.project.id, self.project.id),
        ).fetchone()


class CallBook:
    def __init__(self, store, node):
        self.s, self.node = store, node
        self.last_progress = 0

    def reserve(self, model, amount, body):
        s = self.s
        ticket = str(uuid4())
        # Serialize cap checks and claims under the SQLite writer lock, including
        # claims from other branches and a second desktop connection.
        with s.db:
            s.db.execute("BEGIN IMMEDIATE")
            info = s.info()
            n = s.node(self.node)
            if info["state"] != "running" or n["state"] != "running":
                raise TaskInactive("The task is no longer running.")
            used, task_used = s.db.execute(
                """SELECT COALESCE(sum(v),0),COALESCE(sum(CASE WHEN node=? THEN v ELSE 0 END),0)
              FROM (SELECT node,CASE WHEN status='reserved' THEN maximum ELSE cost END AS v FROM research_calls WHERE run=?)""",
                (self.node, s.run),
            ).fetchone()
            project_total, cap = s.project_cost()
            require_budget("Run", info["cap"], used, amount)
            require_budget("Project", cap, project_total, amount)
            require_budget("Task", n["budget"], task_used, amount)
            if n["branch"] and n["role"] == "branch" and not info["sample"]:
                cohort = [
                    t
                    for t in s.nodes()
                    if t["branch"] == n["branch"] and t["role"] == "branch"
                ]
                allocations = sum(
                    t["budget"]
                    for t in cohort
                    if t["params"].get("operation") == "branch"
                )
                branch_used = s.db.execute(
                    """SELECT COALESCE(sum(CASE WHEN c.status='reserved' THEN c.maximum ELSE c.cost END),0)
                    FROM research_calls c JOIN research_nodes n ON n.run=c.run AND n.id=c.node
                    WHERE c.run=? AND n.branch=? AND n.role='branch'""",
                    (s.run, n["branch"]),
                ).fetchone()[0]
                if allocations:
                    require_budget("Branch", allocations, branch_used, amount)
            if amount >= DOLLAR // 4 and n["approved"] < amount:
                raise ApprovalNeeded(amount)
            s.db.execute(
                "UPDATE research_nodes SET approved=0 WHERE run=? AND id=?",
                (s.run, self.node),
            )
            s.db.execute(
                "INSERT INTO research_calls(id,run,node,model,maximum,status,at) VALUES(?,?,?,?,?,'reserved',?)",
                (ticket, s.run, self.node, model, amount, stamp()),
            )
        s.trace(
            self.node,
            "request",
            json.dumps(
                {
                    "call": ticket,
                    "model": model,
                    "instructions": body["instructions"],
                    "input": json.loads(body["input"]),
                    "tool": body["tools"][0]["name"],
                    "maximum_usd": amount / DOLLAR,
                },
                ensure_ascii=False,
            ),
        )
        return ticket

    def record_response(self, ticket, event):
        self.s.trace(
            self.node, "provider_response", json.dumps(event, ensure_ascii=False)
        )

    def streaming(self, ticket, count):
        self.last_progress += count
        if self.last_progress >= 128:
            with self.s.db:
                self.s.db.execute(
                    "UPDATE research_calls SET streamed_chars=streamed_chars+? WHERE id=?",
                    (self.last_progress, ticket),
                )
            self.last_progress = 0
            self.s.project.pulse()

    def close(self, ticket, status, usage, response):
        s = self.s
        with s.db:
            s.db.execute("BEGIN IMMEDIATE")
            row = s.db.execute(
                "SELECT maximum,model FROM research_calls WHERE id=? AND status='reserved'",
                (ticket,),
            ).fetchone()
            if not row:
                return
            cost = (
                0
                if status == "local"
                else usage.cost(row[1])
                if usage
                else row[0]
                if status == "unconfirmed"
                else 0
            )
            counts = (
                (usage.inputs, usage.cached, usage.outputs)
                if usage
                else (None, None, None)
            )
            s.db.execute(
                "UPDATE research_calls SET status=?,cost=?,input_tokens=?,cached_tokens=?,output_tokens=?,response=?,streamed_chars=streamed_chars+? WHERE id=?",
                (status, cost, *counts, response, self.last_progress, ticket),
            )
        self.last_progress = 0
        s.trace(self.node, "usage", f"{status} · {row[1]} · {usd(cost)}")
