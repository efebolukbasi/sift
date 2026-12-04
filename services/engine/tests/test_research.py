import asyncio
import json
import sys
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from sift_engine.lab import Lab
from sift_engine.orchestrator import Runner
from sift_engine.providers import Connection, ProviderError
from sift_engine.research import Command, Settings, control
from sift_engine.research_store import (
    ApprovalNeeded,
    BudgetLimit,
    CallBook,
    ResearchStore,
    TaskInactive,
)
from sift_engine.research_tools import copy_inputs, frozen_inputs, inventory
from sift_engine.responses import DOLLAR, Usage, call


def create(root, cap=5):
    lab = Lab(root)
    project = lab.project(
        uuid4(),
        SimpleNamespace(name="Research", question="Compare two reproducible counts."),
    )
    settings = Settings(action="start", sample=False, run_cap=cap, project_cap=cap)
    s = ResearchStore.create(project, settings)
    return lab, s


def test_cap_claims_survive_recovery_and_retries(tmp_path):
    lab, s = create(tmp_path, 1)
    for n in ["a", "b"]:
        s.add(n, "pi", n)
        s.state(n, "running")
    args = {"instructions": "Count", "input": "{}", "tools": [{"name": "count"}]}
    a, b = CallBook(s, "a"), CallBook(s, "b")
    with pytest.raises(ApprovalNeeded):
        a.reserve("gpt-5.4", 300_000_000, args)
    with s.db:
        s.db.execute(
            "UPDATE research_nodes SET approved=? WHERE run=?", (DOLLAR, s.run)
        )
    claim = a.reserve("gpt-5.4", 700_000_000, args)
    with pytest.raises(BudgetLimit):
        b.reserve("gpt-5.4", 310_000_000, args)
    b.close(b.reserve("gpt-5.4", 100_000_000, args), "billed", Usage(200, 100, 5), "")
    before = s.snapshot()
    assert (
        before["reserved"] == 0.7
        and before["spent"] == Usage(200, 100, 5).cost("gpt-5.4") / DOLLAR
    )
    pid, rid = s.project.id, s.run
    asyncio.run(lab.close())
    lab = Lab(tmp_path)
    s = ResearchStore(lab.project(pid), rid)
    assert s.snapshot()["unconfirmed"] == 0.7
    assert s.info()["state"] == "interrupted"
    assert (
        s.db.execute(
            "SELECT status FROM research_calls WHERE id=?", (claim,)
        ).fetchone()[0]
        == "unconfirmed"
    )
    asyncio.run(lab.close())


def terminal(name, args):
    result = {
        "type": "response.completed",
        "response": {
            "id": "recording",
            "usage": {
                "input_tokens": 150,
                "input_tokens_details": {"cached_tokens": 32},
                "output_tokens": 35,
            },
            "output": [
                {"type": "function_call", "name": name, "arguments": json.dumps(args)}
            ],
        },
    }
    return httpx.Response(
        200,
        text="data: " + json.dumps(result) + "\n\n",
        headers={"content-type": "text/event-stream"},
    )


def connection():
    # Runtime-generated opaque test material; CI has no provider credential.
    return Connection(
        kind="openai",
        endpoint="https://api.openai.com/v1",
        model="gpt-5.4-mini",
        key=uuid4().hex,
    )


def test_explicit_rate_limit_retry_and_ambiguous_stream(tmp_path):
    lab, s = create(tmp_path)
    s.add("unit", "pi", "Unit")
    s.state("unit", "running")
    c = connection()
    attempts = []
    tool = {
        "name": "count",
        "description": "Select one count.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    }

    def handler(req):
        body = json.loads(req.content)
        assert (
            req.url.path == "/v1/responses"
            and body["store"] is False
            and body["stream"]
        )
        attempts.append(body)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return terminal("count", {})

    async def test():
        assert (
            await call(
                c,
                c.model,
                "Count",
                "Count",
                tool,
                CallBook(s, "unit"),
                transport=httpx.MockTransport(handler),
            )
            == {}
        )
        with pytest.raises(ProviderError):
            await call(
                c,
                c.model,
                "Count",
                "Count",
                tool,
                CallBook(s, "unit"),
                transport=httpx.MockTransport(
                    lambda _: httpx.Response(200, text="data: [DONE]\n\n")
                ),
            )

    asyncio.run(test())
    snap = s.snapshot()
    assert len(attempts) == 2 and [r["status"] for r in snap["calls"]] == [
        "rejected",
        "billed",
        "unconfirmed",
    ]
    assert c.key.get_secret_value() not in json.dumps(snap) and snap["unconfirmed"] > 0
    asyncio.run(lab.close())


@pytest.mark.skipif(
    sys.platform != "darwin", reason="requires isolated Jupyter kernels"
)
def test_research_dag_records_and_replicates_kernel_results(tmp_path):
    lab, s = create(tmp_path)
    s.add("plan", "pi", "Plan", params={"operation": "plan"})
    source = s.project.folder / "files" / "observations.csv"
    source.parent.mkdir(exist_ok=True)
    source.write_text("count\n" + "\n".join(map(str, range(1, 11))) + "\n")
    read = "import csv\nwith open('observations.csv') as f:\n    values = [int(row['count']) for row in csv.DictReader(f)]\n"
    code = read + "display({'application/json': {'score':max(values)}},raw=True)"
    revised = read + "display({'application/json': {'score':sum(values)}},raw=True)"
    revised_reviews = []

    def handler(req):
        b = json.loads(req.content)
        name = b["tool_choice"]["name"]
        data = json.loads(b["input"])["context"]
        if name == "plan_research":
            assert data["inputs"]["files"][0]["columns"] == ["count"]
            # Editing the project after planning must not alter this run.
            source.write_text("count\n9000\n")
        if name == "write_cell":
            assert data["inputs"]["files"][0]["columns"] == ["count"]
            assert data["preparation"]["file_0_rows"] == 10
        measurement = (
            "raise ValueError('Invalid aggregation input')"
            if data.get("hypothesis", {}).get("strategy") == "series"
            else code
        )
        if name == "review_evidence" and data.get("revision_evidence"):
            revised_reviews.append(data)
        arguments = {
            "plan_research": {
                "input_mode": "provided",
                "common_score": "Sum of the count column.",
                "scope": "Compare counts in the supplied table.",
                "hypotheses": [
                    {
                        "strategy": k,
                        "hypothesis": "Count using " + k,
                        "success_metric": "score",
                        "weight": 1,
                    }
                    for k in ["series", "enumeration"]
                ],
                "rationale": "Test two equivalent approaches.",
            },
            "write_cell": {"source": measurement, "rationale": "Direct sum."},
            "revise_cell": {
                "source": revised,
                "rationale": "Independent implementation.",
            },
            "review_evidence": {
                "decision": "accept" if data.get("revision_evidence") else "revise",
                "grounding": "Read the observations.",
                "comparability": "Shared sum.",
                "limitations": "Single input.",
                "instruction": "Verify the computation.",
            },
            "allocate_followups": {
                "rationale": "Retain the best development score.",
                "follow_up": "Repeat.",
            },
            "replicate_candidate": {
                "check": "Rerun from a fresh kernel.",
                "concern": "Dependence.",
            },
            "cite_findings": {
                "evidence": [m["id"] for m in data.get("evidence", [])[:2]],
                "caveats": ["replication"],
            },
        }[name]
        return terminal(name, arguments)

    async def test():
        runner = Runner(s, connection(), httpx.MockTransport(handler))
        runner.s.project.research_runner = runner
        await asyncio.wait_for(runner.schedule(), 100)
        assert s.info()["state"] == "complete", [
            (n["id"], n["detail"]) for n in s.nodes() if n["state"] == "error"
        ]
        assert s.ledger("replicate")[0]["value"] == 55
        assert any(
            "Invalid aggregation input" in (s.restore(n["id"], "kernel_error") or "")
            for n in s.nodes()
        )
        assert revised_reviews and all(
            "sum(values)" in r["code"] and "score=55" in r["captured"]
            for r in revised_reviews
        )
        assert all(n.startswith("fix-") for n in s.restore("freeze", "frozen").values())
        assert len({m["data_hash"] for m in s.ledger()}) == 1
        assert {m["phase"] for m in s.ledger("replicate")} == {"replication"}
        assert any(
            e["kind"] == "send_back"
            for e in s.db.execute(
                "SELECT kind FROM research_trace WHERE run=?", (s.run,)
            )
        )
        assert s.snapshot()["spent"] > 0 and s.snapshot()["reserved"] == 0
        report = s.info()["report"]
        assert "ledger/" in report and "frozen project files" in report
        assert "holdout" not in report.lower() and "trades" not in report.lower()
        for row in s.ledger():
            assert s.relative(row["notebook"]).exists()
            assert (
                s.project.folder / "research" / s.run / "ledger" / (row["id"] + ".md")
            ).is_file()
        await lab.close()

    asyncio.run(test())


def test_shared_inputs_snapshot_and_schema_survive_project_edits(tmp_path):
    lab, s = create(tmp_path)
    try:
        files = s.project.folder / "files"
        files.mkdir(exist_ok=True)
        (files / "source.csv").write_text("amount,group\n8,A\n")
        (files / "outside").symlink_to(tmp_path.parent)
        frozen = frozen_inputs(s)
        assert inventory(frozen)["files"][0]["columns"] == ["amount", "group"]
        (files / "source.csv").write_text("amount,group\n9,A\n")
        (files / "later.json").write_text("[]")
        copy = tmp_path / "branch"
        assert len(copy_inputs(frozen_inputs(s), copy)) == 64
        assert (copy / "source.csv").read_text().endswith("8,A\n")
        assert not (copy / "outside").exists() and not (copy / "later.json").exists()
    finally:
        asyncio.run(lab.close())


def test_branch_controls_apply_to_future_tasks(tmp_path, monkeypatch):
    lab, s = create(tmp_path)
    r = Runner(s, connection())
    s.project.research_runner = r
    monkeypatch.setattr("sift_engine.research.current", lambda _pid: (s.project, s))
    s.add("a", "branch", "A", branch="a")

    async def check():
        await control(
            s.project.id,
            Command(
                node="a", scope="branch", action="redirect", message="Use medians."
            ),
        )
        await control(s.project.id, Command(node="a", scope="branch", action="pause"))
        s.add("later", "critic", "Review", branch="a")
        assert s.node("later")["state"] == "paused"
        assert s.restore("later", "directions") == ["Use medians."]
        await control(s.project.id, Command(node="a", scope="branch", action="resume"))
        assert s.node("later")["state"] == "pending"
        await control(s.project.id, Command(node="a", scope="branch", action="stop"))
        s.add("last", "replicator", "Replicate", branch="a")
        assert s.node("last")["state"] == "killed"
        await lab.close()

    asyncio.run(check())


def test_empty_selection_finishes_with_a_negative_report(tmp_path, monkeypatch):
    lab, s = create(tmp_path)
    s.add("selection", "pi", "Select", params={"operation": "select"})

    class Book:
        async def measure(self, *_args):
            pass

        def note(self, *_args):
            pass

    r = Runner(s, connection())
    monkeypatch.setattr(r, "notebook", lambda _nid: Book())
    asyncio.run(asyncio.wait_for(r.schedule(), 3))
    assert s.info()["state"] == "complete"
    assert "inconclusive" in s.info()["report"]
    assert "holdout" not in s.info()["report"].lower()
    assert not s.snapshot()["calls"]
    asyncio.run(lab.close())


@pytest.mark.skipif(
    sys.platform != "darwin", reason="requires isolated Jupyter kernels"
)
def test_simulation_input_is_captured_and_reused(tmp_path):
    lab, s = create(tmp_path)
    s.checkpoint(
        "plan",
        "protocol",
        {
            "input_mode": "simulation",
            "common_score": "Sum of squared integer values",
            "scope": "Study an explicitly simulated sequence.",
        },
    )
    for nid in ("prepare", "branch-a"):
        s.add(nid, "pi" if nid == "prepare" else "branch", nid)
        s.state(nid, "running")
    source = (
        "import json\nwith open('sift_simulation.json') as stream: values = json.load(stream)\n"
        "display({'application/json':{'score':sum(values)}}, raw=True)"
    )
    s.checkpoint(
        "branch-a", "config", {"source": source, "rationale": "Sum the sequence."}
    )
    requests = []

    def handler(req):
        name = json.loads(req.content)["tool_choice"]["name"]
        requests.append(name)
        return terminal(
            name,
            {
                "source": "study_inputs = [i * i for i in range(4)]",
                "assumptions": "Simulated integer sequence.",
            },
        )

    async def check():
        try:
            r = Runner(s, connection(), httpx.MockTransport(handler))
            await r.stage_prepare(s.node("prepare"))
            await r.stage_prepare(s.node("prepare"))
            a = s.node("branch-a")
            await r.measure(a, a, "validation", 17)
            await r.measure(a, a, "validation", 17)
            assert requests == ["prepare_simulation"]
            assert [
                m["value"]
                for m in s.ledger("prepare")
                if m["metric"] == "generated_items"
            ] == [4]
            assert [
                m["value"] for m in s.ledger("branch-a") if m["metric"] == "score"
            ] == [14]
            assert s.ledger("branch-a")[0]["data_hash"] == s.restore(
                "prepare", "data_hash"
            )
            assert (
                s.restore("prepare", "inventory")["files"][0]["path"]
                == "sift_simulation.json"
            )
        finally:
            await lab.close()

    asyncio.run(check())


@pytest.mark.skipif(
    sys.platform != "darwin", reason="requires isolated Jupyter kernels"
)
def test_missing_observations_end_with_inconclusive_report(tmp_path):
    lab, s = create(tmp_path)
    s.add("plan", "pi", "Plan", params={"operation": "plan"})
    requests = []

    def handler(req):
        name = json.loads(req.content)["tool_choice"]["name"]
        requests.append(name)
        return terminal(
            name,
            {
                "input_mode": "insufficient",
                "common_score": "Needs real measurements",
                "scope": "No measured data are available.",
                "rationale": "Collect observations first.",
                "hypotheses": [],
            },
        )

    async def check():
        try:
            r = Runner(s, connection(), httpx.MockTransport(handler))
            await asyncio.wait_for(r.schedule(), 30)
            assert requests == ["plan_research"]
            assert s.info()["state"] == "complete"
            assert "cannot answer this empirical question" in s.info()["report"]
            assert not any(n["role"] == "branch" for n in s.nodes())
        finally:
            await lab.close()

    asyncio.run(check())


def test_repair_cannot_borrow_another_branch_allocation(tmp_path):
    lab, s = create(tmp_path)
    args = {"instructions": "Count", "input": "{}", "tools": [{"name": "count"}]}
    s.add(
        "a",
        "branch",
        "Original",
        params={"operation": "branch"},
        branch="a",
        budget=1000,
    )
    s.add("fix-a", "branch", "Revision", params={"operation": "fix"}, branch="a")
    for nid in ("a", "fix-a"):
        s.state(nid, "running")
    CallBook(s, "a").reserve("gpt-5.4-mini", 900, args)
    with pytest.raises(BudgetLimit):
        CallBook(s, "fix-a").reserve("gpt-5.4-mini", 101, args)
    s.state("fix-a", "paused")

    with pytest.raises(TaskInactive):
        CallBook(s, "fix-a").reserve("gpt-5.4-mini", 1, args)
    asyncio.run(lab.close())
