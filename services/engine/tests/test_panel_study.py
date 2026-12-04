"""Regression checks for common placebo folds, frozen matching, and comparative reporting."""

import asyncio
import csv
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from sift_engine.lab import Lab
from sift_engine.orchestrator import Runner
from sift_engine.panel_methods import evaluate_panel
from sift_engine.panel_study import METHODS, panel_requested
from sift_engine.research import Settings
from sift_engine.research_store import ResearchStore
from test_research import connection, terminal


def write_panel(path, treated_event=17, missing=None, identical=False, flat_pre=False):
    # Synthetic arithmetic fixture. The measured treated change is 4 at onset,
    # while the nearest pretrend donor changes by 1 and the second neighbor by 3.
    series = {
        "T": [10, 11, 12, 13, treated_event, 21],
        "neighbor A": [0, 1, 2, 3, 4, 5],
        "neighbor B": [0, 3, 6, 9, 12, 15],
        "distant": [0, 8, 16, 24, 32, 40],
    }
    if flat_pre:
        series["T"][:4] = [10, 10, 10, 10]
    with path.open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            ["event_id", "event_year", "unit", "role", "neighboring", "year", "outcome"]
        )
        for unit, values in series.items():
            if identical and unit != "T":
                values = series["neighbor A"]
            for year, value in enumerate(values, 2015):
                if (unit, year) == missing:
                    continue
                writer.writerow(
                    [
                        "event",
                        2019,
                        unit,
                        "treated" if unit == "T" else "control",
                        int(unit.startswith("neighbor")),
                        year,
                        value,
                    ]
                )


def test_event_methods_share_rolling_placebos_and_exclude_post_outcomes_from_selection(
    tmp_path,
):
    path = tmp_path / "panel.csv"
    write_panel(path)
    results = {m: evaluate_panel(path, m, "placebo") for m in METHODS}
    assert [r["placebo MAE"] for r in results.values()] == [3, 1, 0, 1, 0]
    assert len({r["case_hash"] for r in results.values()}) == 1
    assert {r["evaluated periods"] for r in results.values()} == {2}
    effect = evaluate_panel(path, "matched", "event")
    assert effect["estimated contrast"] == 3
    assert effect["end-year contrast"] == 6
    assert effect["average controls used"] == 1
    write_panel(path, treated_event=-1000)
    assert results == {m: evaluate_panel(path, m, "placebo") for m in METHODS}
    assert evaluate_panel(path, "matched", "event")["estimated contrast"] == -1014


def test_event_methods_handle_missing_years_without_filling_or_changing_controls(
    tmp_path,
):
    path = tmp_path / "panel.csv"
    write_panel(path, missing=("T", 2017))
    for m in METHODS:
        assert evaluate_panel(path, m, "placebo")["placebo MAE"] is None
    write_panel(path, missing=("distant", 2019))
    for m in METHODS:
        result = evaluate_panel(path, m, "event")
        assert (
            result["eligible events"] == 0
            and result["events missing event-year support"] == 1
        )
    write_panel(path, missing=("T", 2020))
    result = evaluate_panel(path, "matched", "event")
    assert result["eligible events"] == 1 and result["end-year events"] == 0


@pytest.mark.parametrize(
    ("identical", "reject_all", "retain_failed"),
    [
        (True, False, False),
        (False, False, False),
        (False, True, False),
        (False, False, True),
    ],
)
def test_event_comparison_through_scheduler_with_ties_and_replication(
    tmp_path, identical, reject_all, retain_failed
):
    real = tmp_path / "workspace"
    real.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    lab = Lab(alias)
    project = lab.project(
        uuid4(),
        SimpleNamespace(
            name="Panel comparison",
            question="Compare event changes in percentage points using pretrend placebo errors.",
        ),
    )
    settings = Settings(action="start", sample=False, run_cap=5, project_cap=5)
    s = ResearchStore.create(project, settings)
    files = project.folder / "files"
    files.mkdir(exist_ok=True)
    write_panel(
        files / "panel.csv", identical=identical, flat_pre=(reject_all or retain_failed)
    )
    s.add("plan", "pi", "Lead", params={"operation": "lead"})

    chosen = ["pooled", "adjacent", "matched"]

    def handler(req):
        payload = json.loads(req.content)
        name = payload["tool_choice"]["name"]
        if name == "commission_research":
            result = {
                "mode": "computational",
                "plan": "Use the supplied panel.",
                "dataset_query": "",
                "paper_query": "",
                "web_query": "",
            }
        elif name == "commission_panel_methods":
            result = {
                "approaches": [
                    {"method": m, "rationale": "Compare this donor assumption."}
                    for m in chosen
                ]
            }
        elif name == "audit_placebo":
            result = {
                "diagnostic": "mean signed placebo error",
                "rationale": "Check error direction.",
            }
        elif name == "audit_replication":
            result = {
                "diagnostic": "estimated contrast",
                "rationale": "Verify the event contrast.",
            }
        elif name == "cite_findings":
            entries = json.loads(payload["input"])["context"]["evidence"]
            result = {"evidence": [entries[0]["id"]], "caveats": []}
        else:
            assert name == "critique_panel"
            comparisons = json.loads(payload["input"])["context"]["measurements"]
            assert set(comparisons) == set(chosen)
            if identical:
                assert (
                    "downgrade_error" not in comparisons["pooled"]["eligible_rulings"]
                )
            result = {
                "concern": "parallel trends",
                "rationale": "Other changes could coincide with onset.",
                "pooled": "retain" if identical else "reject_persistence",
                "adjacent": "retain" if identical else "downgrade_error",
                "matched": "retain",
            }
            if reject_all:
                assert all(
                    "reject_persistence" in item["eligible_rulings"]
                    for item in comparisons.values()
                )
                result.update({m: "reject_persistence" for m in chosen})
            if retain_failed:
                result.update({m: "retain" for m in chosen})
        return terminal(name, result)

    async def check():
        try:
            r = Runner(s, connection(), httpx.MockTransport(handler))
            await asyncio.wait_for(r.schedule(), 130)
            assert s.info()["state"] == "complete", [
                (n["id"], n["detail"]) for n in s.nodes()
            ]
            leaders = s.restore("panel-review", "leaders")
            report = s.info()["report"]
            folder = project.folder / "research" / s.run
            for name, expected in (
                ("ledger", "](../tasks/"),
                ("sources", "](../inputs/"),
            ):
                receipts = list((folder / name).glob("*.md"))
                assert receipts and all(
                    expected in receipt.read_text() for receipt in receipts
                )
            if identical:
                assert (
                    leaders == chosen
                    and "was tied" in report
                    and "downgraded" not in report
                )
            elif reject_all or retain_failed:
                assert leaders == []
                assert s.restore("panel-review", "validation_leaders") == ["matched"]
                assert s.restore("branch-matched", "verdict")["decision"] == (
                    "retained" if retain_failed else "rejected"
                )
                assert (
                    "had the lowest pre-event error among the tested methods" in report
                )
                assert (
                    "primary effect is inconclusive" in report
                    and "As a diagnostic estimate only" in report
                )
                assert (
                    "no-change benchmark" in report
                    and "A fresh kernel reproduced" in report
                )
            else:
                assert leaders == ["matched"] and "Downgraded because" in report
                assert s.restore("branch-pooled", "verdict")["decision"] == "rejected"
            assert s.restore("replicate", "matched")
            result = s.snapshot()["conclusion"]
            assert result["verdict"] == (
                "Inconclusive" if reject_all or retain_failed else "Weak"
            )
            assert result == s.restore("report", "conclusion")
            # A legacy read derives the same judgment from surviving receipts.
            with s.db:
                s.db.execute(
                    "DELETE FROM research_checkpoints WHERE run=? AND node='report' AND name='conclusion'",
                    (s.run,),
                )
            assert s.snapshot()["conclusion"] == result
            assert result["evidence"] and set(result["evidence"]) <= {
                row["id"] for row in s.ledger()
            }
            assert report.partition("## Findings")[0].startswith(
                "# Panel comparison\n\n## Evidence verdict\n"
            )
            if reject_all or retain_failed:
                assert "assuming no change" in result["reason"]
                assert "diagnostic" in result["reason"]
            assert (
                "percentage points" in report
                and "From the year before each event" in report
            )
            assert all(
                (
                    project.folder / "research" / s.run / "ledger" / (m["id"] + ".md")
                ).is_file()
                for m in s.ledger()
            )
        finally:
            await lab.close()

    asyncio.run(check())


def test_panel_route_requires_an_event_design():
    files = {
        "files": [
            {
                "path": "x.csv",
                "columns": [
                    "event_id",
                    "event_year",
                    "unit",
                    "role",
                    "neighboring",
                    "year",
                    "outcome",
                ],
            }
        ]
    }
    assert panel_requested("benchmark", files, "Compare counterfactual estimators")
    assert not panel_requested("benchmark", files, "Compare two sorting algorithms")
    assert not panel_requested(
        "computational", {"files": []}, "Compare counterfactual estimators"
    )
