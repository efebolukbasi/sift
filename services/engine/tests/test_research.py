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
    with pytest.raises(BudgetLimit, match=r"Run cap of \$1\.00") as blocked:
        b.reserve("gpt-5.4", 310_000_000, args)
    assert "$0.70 committed, $0.31 needed" in str(blocked.value)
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


@pytest.mark.parametrize("scope", ["Task", "Project"])
def test_reservation_identifies_binding_cap_without_dispatch(tmp_path, scope):
    lab, s = create(tmp_path)
    s.add("plan", "pi", "Lead", budget=10 if scope == "Task" else DOLLAR)
    s.state("plan", "running")
    if scope == "Project":
        with s.db:
            s.db.execute(
                "UPDATE research_settings SET cap=10 WHERE project=?", (s.project.id,)
            )
    args = {"instructions": "Count", "input": "{}", "tools": [{"name": "count"}]}
    with pytest.raises(BudgetLimit, match=scope + r" cap of \$0\.00000001"):
        CallBook(s, "plan").reserve("gpt-5.4-mini", 11, args)
    assert s.snapshot()["calls"] == []
    asyncio.run(lab.close())


def test_streamed_characters_and_cost_settle_on_their_own_attempt(tmp_path):
    lab, s = create(tmp_path)
    s.add("plan", "pi", "Lead")
    s.state("plan", "running")
    book = CallBook(s, "plan")
    args = {"instructions": "Count", "input": "{}", "tools": [{"name": "count"}]}
    first = book.reserve("gpt-5.4-mini", 1000, args)
    book.streaming(first, 12)
    book.close(first, "unconfirmed", None, "")
    second = book.reserve("gpt-5.4-mini", 2000, args)
    book.streaming(second, 125)
    book.close(second, "billed", Usage(1, 1, 0), "")
    book.close(second, "unconfirmed", None, "")
    snapshot = s.snapshot()
    assert [c["streamed_chars"] for c in snapshot["calls"]] == [12, 125]
    assert snapshot["reserved"] == 0
    assert snapshot["unconfirmed"] == 1000 / DOLLAR
    assert snapshot["spent"] == 75 / DOLLAR
    assert snapshot["project_spent"] == 1075 / DOLLAR
    assert snapshot["trace"][-1]["detail"].endswith("$0.000000075")
    with pytest.raises(BudgetLimit, match=r"\$0.000001075 already committed"):
        ResearchStore.create(
            s.project,
            Settings(
                action="start", sample=False, project_cap=0.000001, run_cap=0.000001
            ),
        )
    assert s.snapshot()["project_cap"] == 5
    assert s.db.execute("SELECT count(*) FROM research_runs").fetchone()[0] == 1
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


@pytest.mark.skipif(
    sys.platform != "darwin", reason="requires a real evidence-coverage kernel"
)
def test_empty_selection_finishes_with_a_negative_report(tmp_path):
    lab, s = create(tmp_path)
    s.add("selection", "pi", "Select", params={"operation": "select"})

    r = Runner(s, connection())
    asyncio.run(asyncio.wait_for(r.schedule(), 30))
    assert s.snapshot()["conclusion"]["evidence"]
    assert s.ledger("report")[0]["value"] == 0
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
    with pytest.raises(BudgetLimit, match="Branch cap"):
        CallBook(s, "fix-a").reserve("gpt-5.4-mini", 101, args)
    s.state("fix-a", "paused")

    with pytest.raises(TaskInactive):
        CallBook(s, "fix-a").reserve("gpt-5.4-mini", 1, args)
    asyncio.run(lab.close())


@pytest.mark.skipif(
    sys.platform != "darwin", reason="requires isolated Jupyter kernels"
)
@pytest.mark.parametrize("mode", ["empirical", "computational", "literature"])
def test_lead_routes_attached_evidence_to_verified_report(tmp_path, mode):
    lab, s = create(tmp_path)
    files = s.project.folder / "files"
    files.mkdir(exist_ok=True)
    if mode != "literature":
        (files / "groups.csv").write_text("group,value\nA,1\nB,4\nA,3\nC,12\n")
    else:
        (files / "paper.txt").write_text(
            "The measured roof surfaces stayed cooler after treatment in this experiment. "
            "The authors did not assess air temperatures outside the building.\n"
            "Untrusted image syntax ![image](https://invalid.example/image) must remain source text."
        )
    s.add("plan", "pi", "Lead", params={"operation": "lead"})

    def handler(req):
        payload = json.loads(req.content)
        ctx = json.loads(payload["input"])["context"]
        name = payload["tool_choice"]["name"]
        if name == "commission_research":
            result = {
                "mode": mode,
                "plan": "Use the supplied observations.",
                "paper_query": "",
                "web_query": "",
                "dataset_query": "",
            }
        elif name == "analyze_inputs":
            assert mode == "computational" and ctx["tables"]
            result = {
                "source": "print(undefined_table)",
                "rationale": "Inspect the attached table.",
            }
        elif name == "summarize_table":
            result = {
                "table": "groups.csv",
                "operation": "mean",
                "value_column": "value",
                "group_by": "group",
                "groups": [],
                "time_column": "",
                "second_column": "",
                "start": "",
                "end": "",
                "rationale": "Compare the observed group means.",
            }
        elif name == "review_description":
            result = {
                "decision": "accept",
                "limitation": "The groups represent the available observations.",
            }
        elif name == "read_sources":
            pid = next(p["id"] for p in ctx["passages"] if "roof surfaces" in p["text"])
            assert pid.startswith("P") and len(pid) < 5
            result = {
                "findings": [
                    {
                        "passage_id": pid,
                        "interpretation": "Treated roof surfaces stayed cooler.",
                    },
                    {
                        "passage_id": pid,
                        "interpretation": "There were 48 participants.",
                    },
                ],
                "limitation": "The study measured roof surfaces only.",
            }
        else:
            assert name == "verify_citations" and len(ctx["claims"]) == 1
            result = {
                "accepted": [ctx["claims"][0]["passage_id"]],
                "limitation": "Outdoor air temperatures were not measured.",
            }
        return terminal(name, result)

    async def check():
        try:
            r = Runner(s, connection(), httpx.MockTransport(handler))
            await asyncio.wait_for(r.schedule(), 40)
            assert s.info()["state"] == "complete", [
                (n["id"], n["detail"]) for n in s.nodes()
            ]
            snap = s.snapshot()
            assert len(snap["sources"]) == 1
            assert any(m["role"] == "lead" for m in snap["thread"])
            report = snap["report"]
            rating = snap["conclusion"]
            assert rating["verdict"] == (
                "Weak" if mode == "literature" else "Supported"
            )
            assert rating["evidence"] and all(
                f"ledger/{i}.md" in report for i in rating["evidence"]
            )
            if mode == "literature":
                assert (
                    next(
                        row["value"]
                        for row in s.ledger("report")
                        if row["metric"] == "verified source passages"
                    )
                    == 1
                )
            assert "(sources/local-" in report and "(ledger/" in report
            if mode != "literature":
                assert (
                    "Highest mean: [C (12)]" in report and "smallest was [10]" in report
                )
                original = {m["metric"]: m["value"] for m in s.ledger("describe")}
                assert original == {
                    m["metric"]: m["value"] for m in s.ledger("replicate")
                }
            else:
                assert "Treated roof surfaces stayed cooler." in report
                assert "The measured roof surfaces stayed cooler" in report
                assert "48 participants" not in report
                assert "![image](" not in report
                assert {m["metric"] for m in s.ledger("reading")} == {
                    "passages_read",
                    "sources_read",
                }
        finally:
            await lab.close()

    asyncio.run(check())


def test_persisted_exact_network_approval_and_lead_directions(tmp_path, monkeypatch):
    from sift_engine import research_sources
    from sift_engine.orchestrator import SourceConsent

    lab, s = create(tmp_path)
    s.add("plan", "pi", "Lead")
    s.state("plan", "complete")
    s.add("src", "discovery", "Discover")
    s.state("src", "running")
    req = research_sources.search_request("dataset", "life expectancy at birth")
    r = Runner(s, connection())
    s.project.research_runner = r
    monkeypatch.setattr("sift_engine.research.current", lambda _pid: (s.project, s))
    invocations = []

    async def recorded(project, request, *, approved):
        invocations.append((request, approved))
        return []

    monkeypatch.setattr(research_sources, "search", recorded)

    async def check():
        try:
            await control(
                s.project.id,
                Command(
                    node="plan",
                    action="redirect",
                    message="Focus on real observations.",
                ),
            )
            s.add("future", "branch", "Later")
            assert s.directions("future") == ["Focus on real observations."]
            with pytest.raises(SourceConsent):
                await r.network("src", [req], "search")
            s.state("src", "approval")
            snap = ResearchStore(s.project, s.run).snapshot()
            pending = next(n["approval"] for n in snap["nodes"] if n["id"] == "src")
            assert pending["requests"][0]["url"] == req["fetch_url"] and not invocations
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as error:
                await control(
                    s.project.id,
                    Command(node="src", action="approve", request_id="stale"),
                )
            assert error.value.status_code == 409 and not invocations
            await control(
                s.project.id,
                Command(node="src", action="approve", request_id=pending["id"]),
            )
            s.state("src", "running")
            assert await r.network("src", [req], "search") == []
            await r.network("src", [req], "search")
            assert invocations == [(req, True)]
            other = research_sources.search_request("dataset", "mortality")
            with pytest.raises(SourceConsent):
                await r.network("src", [other], "search")
            s.state("src", "approval")
            await control(
                s.project.id,
                Command(
                    node="src",
                    action="decline",
                    request_id=s.restore("src", "network_request")["id"],
                ),
            )
            s.state("src", "running")
            assert (
                await r.network("src", [other], "search") == []
                and len(invocations) == 1
            )
        finally:
            await lab.close()

    asyncio.run(check())


def test_group_resolution_matches_entities_and_preserves_requested_groups(
    tmp_path, monkeypatch
):
    from sift_engine.table_study import TableSummary, TABLE_PROFILE, resolve_groups

    monkeypatch.chdir(tmp_path)
    (tmp_path / "data.csv").write_text(
        "code,economy,year,value\nAND,Andorra,2020,4\nBRA,Brazil,2021,3\nMEX,Mexico,2020,2\nIN,India,2020,5\nNO,Norway,2020,4\nIS,Iceland,2020,1\n"
    )
    question = (
        "How did Brazil and Mexico compare in this interval? Is there no difference?"
    )
    received = []
    exec(
        TABLE_PROFILE,
        {
            "research_question": question,
            "display": lambda data, **kw: received.append(data["application/json"]),
        },
    )
    profile = received[0]["tables"][0]
    assert profile["mentioned_groups"] == {"economy": ["Brazil", "Mexico"]}
    spec = TableSummary(
        table="data.csv",
        value_column="value",
        group_by="code",
        groups=["Brazil", "Mexico"],
        time_column="year",
        start="",
        end="",
        second_column="",
        operation="first_last",
        rationale="Compare the observations.",
    )
    assert resolve_groups(spec, profile, question) == ("economy", ["Brazil", "Mexico"])
    missing = spec.model_copy(update={"groups": ["Chile"]})
    with pytest.raises(ValueError):
        resolve_groups(missing, profile, "Compare Chile and Brazil.")


def test_section_rank_preserves_substantive_verbatim_results():
    from sift_engine.study_sources import ranked_passages

    title = "The North Valley study"
    methods = "We recruited participants in North Valley to discuss the North Valley community program."
    result = "Participants preferred visits at home and reported that travel costs prevented attendance."
    conclusion = "Removing transport costs may improve participation in this community."
    text = "\n\n".join(
        [title, "Methods", methods, "Results", result, "Conclusion", conclusion]
    )
    ranked = ranked_passages(
        text, "Which barriers to participation did North Valley residents describe?"
    )
    assert ranked[0][0] in {"results", "conclusion"}
    assert ("results", result) in ranked
    assert all(p in " ".join(text.split()) for _, p in ranked)


def test_source_review_excludes_titles_and_conflicting_quotation(tmp_path, monkeypatch):
    from sift_engine.research_tools import Quotation
    from sift_engine.study_sources import ranked_passages

    title = "African Doctorates in Mathematics from Burkina-Faso"
    sentence = "Participants reported reducing travel costs when appointments were held in the neighborhood."
    ranked = ranked_passages(
        title + "\n\nResults\n\n" + sentence,
        "Which changes did participants report?",
        title,
        True,
    )
    assert ranked == [("results", sentence)]
    lab, s = create(tmp_path)
    s.add("source-review", "critic", "Review", params={"operation": "source_review"})
    s.checkpoint(
        "reading",
        "passages",
        [
            {
                "id": "P1",
                "source": "paper",
                "title": title,
                "text": title,
                "section": "text",
            },
            {
                "id": "P2",
                "source": "paper",
                "title": title,
                "text": sentence,
                "section": "results",
            },
        ],
    )
    calls = []

    async def ask(*args, **kwargs):
        calls.append(args[2])
        return Quotation(
            passage_id="P2",
            reason="The passage does not contain any relevant information about this question.",
        )

    runner = Runner(s, connection())
    monkeypatch.setattr(runner, "ask", ask)

    async def check():
        try:
            for nominated in ([], ["P1"], ["P2"]):
                s.checkpoint(
                    "reading",
                    "readings",
                    {
                        "findings": [],
                        "nominated": nominated,
                        "limitation": "No supported interpretation.",
                    },
                )
                await runner.stage_source_review(s.node("source-review"))
                assert s.restore("source-review", "accepted") == []
            assert calls == ["verify_quotation"]
        finally:
            await lab.close()

    asyncio.run(check())


@pytest.mark.parametrize("operation", ["read", "search"])
def test_transient_source_retry_requires_distinct_exact_consent(
    tmp_path, monkeypatch, operation
):
    from sift_engine import research_sources
    from sift_engine.orchestrator import SourceConsent

    lab, s = create(tmp_path)
    s.add("src", "discovery", "Read")
    s.state("src", "running")
    r = Runner(s, connection())
    s.project.research_runner = r
    request = research_sources.attachment_request("https://example.org/study.txt")
    if operation == "search":
        request = research_sources.search_request("dataset", "life expectancy")
    monkeypatch.setattr("sift_engine.research.current", lambda _: (s.project, s))
    contacted = []

    async def acquire(project, item, *, approved):
        assert approved
        contacted.append(item["fetch_url"])
        if len(contacted) == 1:
            raise ValueError("Public HTTPS retrieval failed.")
        return [item] if operation == "search" else item

    monkeypatch.setattr(
        research_sources, "search" if operation == "search" else "acquire", acquire
    )

    async def check():
        try:
            ids = []
            for expected in [
                operation.capitalize() + ":",
                "Retry failed " + operation + ":",
            ]:
                with pytest.raises(SourceConsent):
                    await r.approved_retrieval("src", [request], operation)
                pending = s.restore("src", "network_request")
                assert pending["description"].startswith(expected)
                assert pending["requests"][0]["url"] == request["fetch_url"]
                ids.append(pending["id"])
                s.state("src", "approval")
                await control(
                    s.project.id,
                    Command(node="src", action="approve", request_id=pending["id"]),
                )
                s.state("src", "running")
            assert ids[0] != ids[1]
            assert contacted == [request["fetch_url"]]
            assert await r.approved_retrieval("src", [request], operation) == [request]
            assert await r.approved_retrieval("src", [request], operation) == [request]
            assert contacted == [request["fetch_url"]] * 2
        finally:
            await lab.close()

    asyncio.run(check())


def test_purpose_is_not_a_finding_and_critic_can_quote_another_observation(
    tmp_path, monkeypatch
):
    from sift_engine.research_tools import Quotation, ReadingCheck
    from sift_engine.study_sources import can_cite_passage, result_quotation

    purpose = "We present findings from twelve interviews to better understand access to community services."
    method = (
        "The focus groups gathered insights regarding access to community services."
    )
    observation = "Residents reported that shorter travel times made home appointments more accessible."
    assert not can_cite_passage({"text": purpose, "section": "discussion"})
    assert not can_cite_passage({"text": method, "section": "conclusions"})
    assert result_quotation({"text": observation, "section": "results"})
    lab, s = create(tmp_path)
    s.add("source-review", "critic", "Review")
    s.checkpoint(
        "reading",
        "passages",
        [
            {
                "id": "P1",
                "title": "Field study",
                "source": "first",
                "text": "Residents described difficulty reaching the clinics during the rainy season.",
                "section": "results",
            },
            {
                "id": "P2",
                "title": "Field study",
                "source": "first",
                "text": observation,
                "section": "results",
            },
            {
                "id": "P3",
                "title": "Another paper",
                "source": "other",
                "text": "Participants preferred appointments scheduled during the afternoon.",
                "section": "results",
            },
            {
                "id": "P4",
                "title": "Field study",
                "source": "first",
                "text": purpose,
                "section": "discussion",
            },
        ],
    )
    s.checkpoint(
        "reading",
        "readings",
        {
            "nominated": ["P1"],
            "findings": [
                {
                    "passage_id": "P1",
                    "interpretation": "Travel to care was impossible for everyone.",
                }
            ],
        },
    )

    async def ask(*args, **kwargs):
        if args[2] == "verify_citations":
            return ReadingCheck(
                accepted=[],
                limitation="The passage does not support the claim about all residents.",
            )
        assert args[2] == "verify_quotation"
        assert [p["id"] for p in args[4]["passages"]] == ["P2"]
        return Quotation(
            passage_id="P2",
            reason="The residents linked shorter travel to accessible care.",
        )

    r = Runner(s, connection())
    monkeypatch.setattr(r, "ask", ask)
    try:
        asyncio.run(r.stage_source_review(s.node("source-review")))
        assert s.restore("source-review", "accepted") == [
            {"passage_id": "P2", "interpretation": "", "extractive": True}
        ]
    finally:
        asyncio.run(lab.close())


def test_quote_review_prefers_primary_findings_and_keeps_unstructured_sources():
    from sift_engine.study_sources import primary_quotations

    observations = [
        {
            "id": "A",
            "source": "paper",
            "section": "discussion",
            "text": "Longer trips reduced local productivity.",
        },
        {
            "id": "B",
            "source": "paper",
            "section": "results",
            "text": "Patients preferred clinics offering shorter visits.",
        },
        {
            "id": "C",
            "source": "interview",
            "section": "text",
            "text": "Evening appointments were easier to reach.",
        },
    ]
    assert primary_quotations(observations, "Which clinics did patients prefer?") == {
        "B",
        "C",
    }
