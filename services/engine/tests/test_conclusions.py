import asyncio
from uuid import uuid4

import pytest

from sift_engine.conclusions import conclusion
from test_research import create


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        (1, 2, "Supported"),
        (-1, -2, "Inconclusive"),
        (-1, 2, "Inconclusive"),
        (1, -2, "Weak"),
        (None, None, "Inconclusive"),
    ],
)
def test_market_criterion_requires_review_and_repeated_measured_fills(
    tmp_path, first, second, expected
):
    lab, s = create(tmp_path)
    try:
        with s.db:
            s.db.execute("UPDATE research_runs SET sample=1 WHERE id=?", (s.run,))
        s.add(
            "candidate",
            "branch",
            "A candidate",
            params={"operation": "branch"},
            branch="x",
        )
        s.add(
            "final-x",
            "branch",
            "Holdout",
            params={"operation": "holdout", "source": "candidate"},
            branch="x",
        )
        s.add(
            "replicate",
            "replicator",
            "Replication",
            params={"operation": "replicate", "source": "candidate"},
            branch="x",
        )
        s.add("report", "synthesizer", "Report", params={"operation": "synthesize"})
        for key in ("candidate", "final-x", "replicate", "report"):
            s.state(key, "complete")
        s.checkpoint("candidate", "accepted", True)
        for key, direction in (("final-x", first), ("replicate", second)):
            if direction is None:
                continue
            for metric, val in (
                ("sharpe", direction),
                ("total_return", direction / 10),
                ("trades", 4),
            ):
                with s.db:
                    s.db.execute(
                        "INSERT INTO research_ledger VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            str(uuid4()),
                            s.run,
                            key,
                            metric,
                            val,
                            "holdout",
                            "cell",
                            "capture.ipynb",
                            "code",
                            "data",
                            17,
                            0,
                        ),
                    )
        result = conclusion(s)
        assert result["verdict"] == expected
        assert set(result["evidence"]) <= {m["id"] for m in s.ledger()}
        if first is not None:
            assert result["evidence"]
        # A legacy completed report may supply evidence-backed structured metadata
        # while preserving its immutable original Markdown.
        with s.db:
            s.db.execute(
                "UPDATE research_runs SET report='Original report',state='complete' WHERE id=?",
                (s.run,),
            )
        assert s.snapshot()["conclusion"]["verdict"] == "Inconclusive"
        assert s.snapshot()["conclusion"]["evidence"] == []
        assert s.snapshot()["report"] == "Original report"
        s.checkpoint("candidate", "accepted", False)
        assert conclusion(s)["verdict"] == "Inconclusive"
    finally:
        asyncio.run(lab.close())


def test_directional_claim_is_verified_before_measurement_and_against_actual_endpoints(
    tmp_path,
):
    from sift_engine.conclusions import stated_change

    lab, s = create(tmp_path)
    try:
        s.add("report", "synthesizer", "Report", params={"operation": "table_report"})
        spec = {
            "value_column": "rainfall",
            "operation": "first_last",
            "time_column": "year",
            "start": "2018",
            "end": "2020",
            "groups": [],
        }
        ask = "Did rainfall increase from 2018 to 2020?"
        claim = stated_change(ask, spec)
        assert claim["direction"] == "increase"
        assert (
            stated_change("Did rainfall increase because of irrigation?", spec) is None
        )
        s.checkpoint("describe", "spec", spec)
        s.checkpoint("describe", "stated_change", claim)
        s.checkpoint("table-review", "accepted", True)
        s.checkpoint("replicate", "matched", True)
        with s.db:
            s.db.execute(
                "UPDATE projects SET question=? WHERE id=?", (ask, s.project.id)
            )
            for node in ["describe", "replicate"]:
                for metric, value in [
                    ("All observations · first (2018)", 8),
                    ("All observations · last (2020)", 3),
                    ("All observations · change", -5),
                ]:
                    s.db.execute(
                        "INSERT INTO research_ledger VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            str(uuid4()),
                            s.run,
                            node,
                            metric,
                            value,
                            "description" if node == "describe" else "replication",
                            "cell",
                            "capture.ipynb",
                            "sha",
                            "data",
                            0,
                            0,
                        ),
                    )
        r = conclusion(s)
        assert r["verdict"] == "Contradicted"
        assert set(r["evidence"]) == {
            m["id"] for m in s.ledger() if m["metric"].endswith(" · change")
        }
        s.checkpoint("describe", "stated_change", None)
        assert conclusion(s)["verdict"] == "Weak"
    finally:
        asyncio.run(lab.close())


@pytest.mark.parametrize("mode", ["sensor", "generic"])
def test_no_benchmark_improvement_cannot_select_a_scientific_winner(tmp_path, mode):
    lab, s = create(tmp_path)
    try:
        if mode == "sensor":
            with s.db:
                s.db.execute(
                    "UPDATE projects SET starter='sensor' WHERE id=?", (s.project.id,)
                )
        s.add("plan", "pi", "Plan", params={"operation": "plan"})
        s.add(
            "candidate", "branch", "Method", params={"operation": "branch"}, branch="x"
        )
        s.add(
            "final-x",
            "branch",
            "Freeze",
            params={"operation": "holdout", "source": "candidate"},
            branch="x",
        )
        s.add(
            "replicate",
            "replicator",
            "Replicate",
            params={"operation": "replicate", "source": "candidate"},
            branch="x",
        )
        s.add("report", "synthesizer", "Report", params={"operation": "synthesize"})
        s.checkpoint("candidate", "accepted", True)
        for key in ("candidate", "final-x", "replicate"):
            s.state(key, "complete")
        data = (
            {"mean_absolute_error": 10, "unfiltered_mean_absolute_error": 3}
            if mode == "sensor"
            else {"score": -10, "baseline_score": -3}
        )
        for node in ("final-x", "replicate"):
            for metric, value in data.items():
                with s.db:
                    s.db.execute(
                        "INSERT INTO research_ledger VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            str(uuid4()),
                            s.run,
                            node,
                            metric,
                            value,
                            "holdout",
                            "cell",
                            "capture.ipynb",
                            "sha",
                            "data",
                            0,
                            0,
                        ),
                    )
        result = conclusion(s)
        assert result["verdict"] == "Inconclusive" and len(result["evidence"]) >= 2
    finally:
        asyncio.run(lab.close())
