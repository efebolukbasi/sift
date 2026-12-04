"""Reconcile a recorded Responses call across two real, offline research runs."""

import asyncio
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from sift_engine.lab import Lab
from sift_engine.orchestrator import Runner
from sift_engine.providers import Connection
from sift_engine.research import Settings
from sift_engine.research_store import ResearchStore
from sift_engine.research_tools import STRATEGIES

CASSETTE = Path(__file__).parent / "fixtures" / "openai-backtest.json"


def replay_study(project, run_cap):
    settings = Settings(action="start", sample=True, run_cap=run_cap, project_cap=1)
    store = ResearchStore.create(project, settings)
    store.add(
        "plan", "pi", "Prepare the validation sample", params={"operation": "prepare"}
    )
    previous = "plan"
    # Serial validation branches let the first receipt settle before the second reservation.
    for key in ("favorite", "reversion"):
        nid = "branch-" + key
        title = STRATEGIES[key]
        store.add(
            nid,
            "branch",
            title,
            [previous],
            {
                "operation": "branch",
                "hypothesis": {
                    "strategy": key,
                    "hypothesis": "Measure " + title + " on the validation archive.",
                    "success_metric": "net validation Sharpe",
                    "weight": 1,
                },
            },
            key,
        )
        previous = nid
    store.add(
        "report",
        "synthesizer",
        "Report validation evidence",
        [previous],
        {"operation": "synthesize"},
    )
    return store


@pytest.mark.skipif(
    sys.platform != "darwin", reason="requires isolated Jupyter kernels"
)
def test_second_run_stops_before_an_unaffordable_recorded_call(tmp_path):
    cassette = json.loads(CASSETTE.read_bytes())
    wire = ("data: " + json.dumps(cassette["event"]) + "\n\n").encode()
    model = cassette["model"]
    # An inert test value satisfies the profile contract. Every request uses MockTransport.
    connection = Connection(
        kind="openai",
        endpoint="https://api.openai.com/v1",
        model=model,
        key="offline-replay",
    )
    lab = Lab(tmp_path)
    project = lab.project(
        uuid4(),
        SimpleNamespace(
            name="Recorded response verification",
            question="Verify the cost of two validation backtests using the recorded OpenAI response.",
        ),
    )
    dispatches = []

    def respond(req):
        body = json.loads(req.content)
        assert (
            req.url.path == "/v1/responses"
            and body["tool_choice"]["name"] == "run_backtest"
        )
        assert body["model"] == model
        dispatches.append(json.loads(body["input"])["task"])
        return httpx.Response(
            200, content=wire, headers={"Content-Type": "text/event-stream"}
        )

    async def run(store):
        runner = Runner(store, connection, httpx.MockTransport(respond))
        project.research_runner = runner
        await asyncio.wait_for(runner.schedule(), 60)
        return store.snapshot()

    async def check():
        try:
            first = await run(replay_study(project, 0.05))
            assert first["state"] == "complete" and first["report"]
            assert dispatches == [STRATEGIES["favorite"], STRATEGIES["reversion"]]
            assert len(first["calls"]) == 2
            # The new run's first prompt also serializes the previous run's memory.
            # Leave enough room for its reservation, then require the next call to stand alone.
            memory_size = len(
                json.dumps(
                    json.dumps(first["memory"], ensure_ascii=False), ensure_ascii=False
                ).encode()
            )
            first_bound = Decimal(str(first["calls"][0]["maximum"]))
            cap = first_bound + Decimal(memory_size + 80) * Decimal("0.00000075")
            second = await run(replay_study(project, float(cap)))
            assert second["state"] == "budget_limited"
            assert dispatches == [
                STRATEGIES["favorite"],
                STRATEGIES["reversion"],
                STRATEGIES["favorite"],
            ]
            assert len(second["calls"]) == 1
            blocked = next(n for n in second["nodes"] if n["state"] == "blocked")
            assert (
                blocked["id"] == "branch-reversion" and "Run cap" in blocked["detail"]
            )
            assert all(
                x["node"] != blocked["id"]
                for x in second["trace"]
                if x["kind"] == "request"
            )
            assert any(
                m["node"] == "branch-favorite" and m["metric"] == "sharpe"
                for m in second["ledger"]
            )
            assert all(m["node"] != blocked["id"] for m in second["ledger"])
            assert sum(n["state"] == "running" for n in second["nodes"]) == 0
            assert first["reserved"] == second["reserved"] == second["unconfirmed"] == 0
            # Independent tariff arithmetic for the checked-in mini-model receipt.
            usage = cassette["event"]["response"]["usage"]
            cached = usage["input_tokens_details"]["cached_tokens"]
            price = (
                Decimal(usage["input_tokens"] - cached) * Decimal("0.75")
                + Decimal(cached) * Decimal("0.075")
                + Decimal(usage["output_tokens"]) * Decimal("4.50")
            ) / 1_000_000
            for call in [*first["calls"], *second["calls"]]:
                assert (
                    call["status"] == "billed" and Decimal(str(call["cost"])) == price
                )
            assert Decimal(str(first["spent"])) == 2 * price
            assert Decimal(str(second["spent"])) == price
            assert Decimal(str(second["project_spent"])) == 3 * price
            assert second["reserved"] + second["spent"] <= second["run_cap"]
            assert second["project_cap"] == first["project_cap"] == 1
            assert "offline-replay" not in json.dumps(second)
            return first["id"], second["id"]
        finally:
            await lab.close()

    first_id, second_id = asyncio.run(check())
    reopened = Lab(tmp_path)
    try:
        p = reopened.project(project.id)
        assert ResearchStore(p, first_id).snapshot()["state"] == "complete"
        assert ResearchStore(p, second_id).snapshot()["state"] == "budget_limited"
    finally:
        asyncio.run(reopened.close())
