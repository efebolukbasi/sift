"""Schedule and report matched-control studies of an annual, staggered event panel."""

import math
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, create_model

from sift_engine import panel_methods
from sift_engine.conclusions import improves
from sift_engine.research_store import KernelEvidenceError
from sift_engine.research_tools import (
    Tool,
    Synthesis,
    copy_inputs,
    inventory,
    write_ledger_receipts,
)
from sift_engine.study_sources import markdown_text, source_section, study_inputs

METHODS = {
    "pooled": (
        "Pooled control change",
        "Average the annual change across all eligible controls.",
    ),
    "adjacent": (
        "Adjacent-control DiD",
        "Average the annual change among neighboring controls.",
    ),
    "matched": (
        "Pretrend-matched adjacent DiD",
        "Select neighbors with the smallest mean squared gap in past annual changes, averaging exact ties.",
    ),
    "neighbor_median": (
        "Median neighboring change",
        "Use the median change across neighboring controls to limit the influence of unusually large changes.",
    ),
    "trend_adjusted": (
        "Trend-adjusted adjacent DiD",
        "Add the pre-event difference in annual trends to the change in neighboring controls, extrapolating it across the follow-up duration.",
    ),
}
DESIGN = (
    "Use one treated unit per event and equal weight per event. Require four consecutive observed years before onset "
    "and at least one neighboring control with the same coverage. Compare predicted and observed changes on the "
    "last two pre-event years. Match using only changes known before each prediction endpoint. Rank by the lowest "
    "mean absolute placebo error. Freeze the ranking before examining the event year or the final panel year. "
    "Use the same pre-event donor set for both post-event contrasts."
)


class MethodCommission(Tool):
    method: Literal[
        "pooled", "adjacent", "matched", "neighbor_median", "trend_adjusted"
    ]
    rationale: str = Field(min_length=1, max_length=300)


class PanelCommission(Tool):
    approaches: list[MethodCommission] = Field(min_length=3, max_length=5)


class PanelDiagnostic(Tool):
    diagnostic: Literal[
        "mean signed placebo error",
        "maximum absolute placebo error",
        "average controls used",
        "no-change MAE",
    ]
    rationale: str = Field(min_length=1, max_length=300)


class PanelReplication(Tool):
    diagnostic: Literal["end-year contrast", "estimated contrast", "placebo MAE"]
    rationale: str = Field(min_length=1, max_length=300)


RULINGS = {
    "retain": "Retained as eligible for selection.",
    "downgrade_error": "Downgraded because its mean absolute placebo error exceeds the lowest observed.",
    "downgrade_single_donor": "Downgraded because each counterfactual relies on a single control on average.",
    "reject_persistence": "Rejected for primary interpretation because the pre-event error exceeds the no-change benchmark.",
    "reject_nonlocal": "Rejected for primary interpretation because its donor pool includes non-neighboring units outside the target comparison.",
}


class PanelMapping(Tool):
    table: str
    event_id: str
    event_year: str
    unit: str
    role: str
    neighboring: str
    year: str
    outcome: str


class PanelReview(Tool):
    concern: Literal[
        "parallel trends", "spillovers", "sample coverage", "control selection"
    ]
    rationale: str


CONCERNS = {
    "parallel trends": "Accuracy in the pre-event years cannot establish that the treated and control trends would have stayed parallel.",
    "spillovers": "If the event affects neighboring controls, their changes can include part of the response.",
    "sample coverage": "Events without complete pre-event observations or eligible neighbors fall outside this comparison.",
    "control selection": "Similarity on the observed pre-event path can coexist with differences in unmeasured factors.",
}


def panel_tables(inputs):
    return {f["path"]: f["columns"] for f in inputs["files"] if "columns" in f}


def panel_requested(mode, inputs, question):
    if mode == "event_panel":
        return True
    # A comparative brief and a declared event-panel schema describe a supported design
    # even when a Lead calls its work a generic quantitative study.
    return (
        mode in {"empirical", "descriptive", "computational", "benchmark", "mixed"}
        and any(
            panel_methods.PANEL_COLUMNS <= set(cols)
            for cols in panel_tables(inputs).values()
        )
        and bool(
            re.search(
                r"\b(?:counterfactuals?|placebos?|pre[- ]?trends?|difference[s]?[- ]in[- ]difference[s]?)\b",
                question,
                re.I,
            )
        )
    )


def measures(store, node):
    return {m["metric"]: m for m in store.ledger(node)}


def cite(rows, key):
    m = rows.get(key)
    if not m or m["value"] is None:
        return "unavailable"
    return f"[{m['value']:.5g}](ledger/{m['id']}.md)"


def commissioned(store):
    return store.restore("protocol", "panel_methods", list(METHODS)[:3])


def panel_ranking(store):
    rows = {m: measures(store, "branch-" + m) for m in commissioned(store)}
    fingerprints = {store.restore("branch-" + m, "case_hash") for m in rows}
    if (
        any(
            store.node("branch-" + m)["state"] != "complete"
            or store.branch_policy(m).get("state") == "killed"
            for m in rows
        )
        or None in fingerprints
        or len(fingerprints) != 1
        or any(r.get("placebo MAE", {}).get("value") is None for r in rows.values())
    ):
        return [], rows
    best = min(r["placebo MAE"]["value"] for r in rows.values())
    return [
        m
        for m, r in rows.items()
        if math.isclose(r["placebo MAE"]["value"], best, rel_tol=1e-12, abs_tol=1e-12)
    ], rows


class PanelStudy:
    async def plan_panel(self, n):
        s, nid = self.s, n["id"]
        files = panel_tables(inventory(study_inputs(s)))
        canonical = [
            path
            for path, cols in files.items()
            if panel_methods.PANEL_COLUMNS <= set(cols)
        ]
        if len(canonical) == 1:
            mapping = {
                "table": canonical[0],
                **{k: k for k in panel_methods.PANEL_COLUMNS},
            }
        elif files:

            def valid(answer):
                cols = files.get(answer.table, [])
                names = [v for k, v in answer.model_dump().items() if k != "table"]
                if answer.table and (
                    not set(names) <= set(cols) or len(set(names)) != len(names)
                ):
                    raise ValueError(
                        "Map distinct existing columns in one supplied table, or leave table empty."
                    )

            answer = await self.ask(
                nid,
                PanelMapping,
                "define_event_panel",
                "Choose a real annual event panel, mapping the event ID, integer onset year, unit ID, treated/control role, 0/1 neighboring flag, year and numeric outcome. Leave table empty if unsupported.",
                {"tables": files},
                valid,
                {"table": ["", *files]},
            )
            mapping = answer.model_dump()
        else:
            mapping = {}
        if not mapping.get("table"):
            s.add(
                "report",
                "synthesizer",
                "Report missing event panel",
                [nid],
                {"operation": "panel_report"},
            )
            return

        def unique(plan):
            if len({a.method for a in plan.approaches}) != len(plan.approaches):
                raise ValueError(
                    "Commission at least three different method keys, with no duplicates."
                )

        plan = await self.ask(
            nid,
            PanelCommission,
            "commission_panel_methods",
            "As Lead, independently commission three to five different estimators suited to the question. Include the comparison pools explicitly requested by the operator. Explain each choice and the competing assumption it tests before inspecting outcomes. Use each method key once.",
            {
                "table": mapping["table"],
                "design": DESIGN,
                "available_estimators": METHODS,
            },
            unique,
        )
        methods = [a.method for a in plan.approaches]
        s.checkpoint(nid, "panel_methods", methods)
        s.conversation(
            "plan",
            "lead",
            "Commissioned " + ", ".join(METHODS[m][0] for m in methods) + ".",
        )
        # Preserve the exact shared estimator implementation across a resumed run.
        implementation = (
            s.restore(nid, "panel_code")
            or Path(panel_methods.__file__).with_suffix(".py").read_text()
        )
        s.checkpoint(nid, "panel_code", implementation)
        s.checkpoint(nid, "panel_mapping", mapping)
        s.checkpoint(
            nid, "panel_hash", copy_inputs(study_inputs(s), self.notebook(nid).work)
        )
        self.notebook(nid).note(DESIGN)
        s.finding(nid, DESIGN)
        deps = []
        for approach in plan.approaches:
            method = approach.method
            title = METHODS[method][0]
            key = "branch-" + method
            s.add(
                key,
                "branch",
                title,
                [nid],
                {
                    "operation": "panel_branch",
                    "method": method,
                    "rationale": approach.rationale,
                    "parent": nid,
                    "hypothesis": {"hypothesis": approach.rationale},
                },
                method,
            )
            deps.append(key)
        s.add(
            "panel-review",
            "critic",
            "Compare placebo errors and freeze selection",
            deps,
            {"operation": "panel_review", "parent": nid},
        )

    async def panel_measure(self, n, phase, receipt_phase):
        from sift_engine.orchestrator import LOCATE_INPUTS

        s, nid = self.s, n["id"]
        mapping = dict(s.restore("protocol", "panel_mapping"))
        path, method = mapping.pop("table"), n["params"]["method"]
        b = self.notebook(nid)
        fingerprint = copy_inputs(study_inputs(s), b.work)
        if fingerprint != s.restore("protocol", "panel_hash"):
            raise ValueError("The event panel differs from the preregistered inputs.")
        source = (
            LOCATE_INPUTS
            + s.restore("protocol", "panel_code")
            + f"\nresult = evaluate_panel({path!r}, {method!r}, {phase!r}, {mapping!r})\n"
            "display({'application/json': result}, raw=True)"
        )
        try:
            cell = await b.measure(source, receipt_phase, fingerprint, 0)
        except KernelEvidenceError as exc:
            s.finding(nid, str(exc))
            return None
        result = next(
            o["data"]["application/json"]
            for o in cell.outputs
            if "application/json" in o.get("data", {})
        )
        s.checkpoint(nid, "case_hash", result["case_hash"])
        return result

    async def stage_panel_branch(self, n):
        method = n["params"]["method"]
        self.notebook(n["id"]).note(METHODS[method][1])
        result = await self.panel_measure(n, "placebo", "pre-event validation")
        if result is not None:
            msg = (
                "Insufficient pre-event coverage."
                if result["placebo MAE"] is None
                else (
                    f"Placebo MAE {result['placebo MAE']:.5g} across {result['evaluated periods']} common event-periods."
                )
            )
            self.s.finding(n["id"], msg)
            if result["placebo MAE"] is not None:
                diagnostic = await self.ask(
                    n["id"],
                    PanelDiagnostic,
                    "audit_placebo",
                    "Assess your commissioned method against its main assumption. Select the recorded diagnostic that best qualifies its error and explain its relevance. Event-year outcomes remain sealed.",
                    {
                        "commission": n["params"]["rationale"],
                        "method": METHODS[method][1],
                        "placebo_measurements": {
                            k: v for k, v in result.items() if type(v) in (int, float)
                        },
                    },
                )
                self.s.checkpoint(n["id"], "diagnostic", diagnostic.diagnostic)
                self.s.finding(
                    n["id"],
                    f"{diagnostic.diagnostic.capitalize()} {result[diagnostic.diagnostic]:.5g}.",
                )

    async def stage_panel_review(self, n):
        s, nid = self.s, n["id"]
        leaders, rows = panel_ranking(s)
        if not leaders:
            s.finding(
                nid,
                "The commissioned methods lack comparable measurements on the same pre-event periods. No estimate advanced.",
            )
            s.add(
                "report",
                "synthesizer",
                "Report insufficient validation",
                [nid],
                {"operation": "panel_report"},
            )
            return
        comparison, fields = {}, {}
        best = rows[leaders[0]]["placebo MAE"]["value"]
        target_neighbors = bool(
            re.search(
                r"neighbor|neighbour|adjacen|border", s.project.info["question"], re.I
            )
        )
        for m, r in rows.items():
            allowed = ["retain"]
            mae = r["placebo MAE"]["value"]
            if m not in leaders:
                allowed.append("downgrade_error")
            if r["average controls used"]["value"] <= 1:
                allowed.append("downgrade_single_donor")
            if mae > r["no-change MAE"]["value"] + 1e-12:
                allowed.append("reject_persistence")
            if target_neighbors and r["non-neighbor donor share"]["value"] > 0:
                allowed.append("reject_nonlocal")
            fields[m] = (Literal[tuple(allowed)], ...)
            comparison[m] = {
                "measurements": {k: v["value"] for k, v in r.items()},
                "MAE_evidence": r["placebo MAE"]["id"],
                "method": METHODS[m][1],
                "branch_diagnostic": s.restore("branch-" + m, "diagnostic"),
                "eligible_rulings": {v: RULINGS[v] for v in allowed},
            }
        verdict = create_model("PanelVerdicts", __base__=PanelReview, **fields)
        review = await self.ask(
            nid,
            verdict,
            "critique_panel",
            "Independently retain, downgrade or reject each method for the primary estimate based on its captured pre-event evidence, target population and assumptions. Use only a supported ruling for each. If an approach compares outside the requested population or predicts worse than no change, weigh whether its result is defensible. Identify the most important remaining identification concern and give the reason. No quotas for any verdict. The scheduler ranks retained estimates by placebo MAE.",
            {"protocol": DESIGN, "measurements": comparison},
        )
        rulings = review.model_dump()
        for m, r in rows.items():
            ruling = rulings[m]
            status = (
                "retained"
                if ruling == "retain"
                else "rejected"
                if ruling.startswith("reject")
                else "downgraded"
            )
            reason = f"{METHODS[m][0]} · {RULINGS[ruling]} Placebo MAE {r['placebo MAE']['value']:.5g}. Best observed MAE {best:.5g}."
            s.finding(nid, reason)
            s.trace(nid, status, reason)
            s.checkpoint(
                "branch-" + m,
                "verdict",
                {
                    "decision": status,
                    "ruling": ruling,
                    "evidence": r["placebo MAE"]["id"],
                },
            )
        validation_leaders = leaders
        s.checkpoint(nid, "validation_leaders", validation_leaders)
        retained = [
            m
            for m, r in rows.items()
            if rulings[m] == "retain"
            and improves(r["placebo MAE"]["value"], r["no-change MAE"]["value"])
        ]
        if retained:
            best = min(rows[m]["placebo MAE"]["value"] for m in retained)
        leaders = [
            m
            for m in retained
            if math.isclose(
                rows[m]["placebo MAE"]["value"], best, rel_tol=1e-12, abs_tol=1e-12
            )
        ]
        if not leaders:
            s.finding(
                nid,
                "No estimator cleared both review and the no-change benchmark. Any replication is diagnostic.",
            )
        for m in rows:
            if rulings[m] == "retain" and m not in retained:
                s.finding(
                    "branch-" + m,
                    "The Critic retained this method, but its placebo error did not improve on no change. Its result is diagnostic.",
                )
        s.checkpoint(nid, "concern", review.concern)
        s.checkpoint(nid, "leaders", leaders)
        self.notebook(nid).note(
            "Selection frozen on pre-event evidence. " + CONCERNS[review.concern]
        )
        deps = []
        for m in rows:
            title = METHODS[m][0]
            key = "final-" + m
            s.add(
                key,
                "branch",
                "Observed contrast · " + title,
                [nid],
                {"operation": "panel_event", "method": m, "parent": "branch-" + m},
                m,
            )
            deps.append(key)
        replications = {}
        for i, m in enumerate(dict.fromkeys([*validation_leaders, *leaders])):
            key = "replicate" if i == 0 else "replicate-" + m
            replications[m] = key
            s.add(
                key,
                "replicator",
                ("Replicate " if m in leaders else "Replicate diagnostic · ")
                + METHODS[m][0],
                ["final-" + m],
                {"operation": "panel_replica", "method": m, "source": "final-" + m},
                m,
            )
            deps.append(key)
        s.checkpoint(nid, "replications", replications)
        s.add(
            "report",
            "synthesizer",
            "Report the comparative study",
            self.report_deps(deps),
            {"operation": "panel_report"},
        )

    async def stage_panel_event(self, n):
        result = await self.panel_measure(n, "event", "event-period contrast")
        if result and result["estimated contrast"] is not None:
            self.s.finding(
                n["id"],
                f"Mean observed contrast {result['estimated contrast']:.5g} across {result['eligible events']} events.",
            )

    async def stage_panel_replica(self, n):
        import nbformat

        s, nid = self.s, n["id"]
        method = n["params"]["method"]
        checked = await self.ask(
            nid,
            PanelReplication,
            "audit_replication",
            "Select the priority measurement to audit when independently rerunning the frozen validation leader or reviewer-retained estimator. Its eligibility for inference is a separate reviewed decision. State what discrepancy would undermine the interpretation. The fresh kernels also verify every individual event and both horizons.",
            {
                "method": METHODS[method],
                "captured": {
                    k: v["value"] for k, v in measures(s, "final-" + method).items()
                },
            },
        )
        s.checkpoint(nid, "audit_metric", checked.diagnostic)
        matched = True
        for phase, original in (
            ("placebo", "branch-" + method),
            ("event", "final-" + method),
        ):
            result = await self.panel_measure(n, phase, "replication · " + phase)
            previous = s.ledger(original)
            if result is None or not previous:
                matched = False
                continue
            receipt = previous[0]
            notebook = nbformat.read(s.relative(receipt["notebook"]), as_version=4)
            cell = next(c for c in notebook.cells if c.id == receipt["cell"])
            original_output = next(
                o["data"]["application/json"]
                for o in cell.outputs
                if "application/json" in o.get("data", {})
            )
            matched &= result == original_output
        s.checkpoint(nid, "matched", matched)
        s.finding(
            nid,
            "A fresh kernel reproduced every placebo and event-level estimate."
            if matched
            else "Replication did not reproduce every comparison.",
        )

    async def stage_panel_report(self, n):
        s = self.s
        write_ledger_receipts(s)
        leaders = s.restore("panel-review", "leaders", [])
        review = s.restore("panel-review", "concern")
        units = (
            "percentage points"
            if re.search(r"percentage[- ]points?", s.project.info["question"], re.I)
            else "outcome units"
        )
        methods = commissioned(s)
        placebos = {m: measures(s, "branch-" + m) for m in methods}
        effects = {m: measures(s, "final-" + m) for m in methods}
        lines = ["# " + markdown_text(s.project.info["name"]), "", "## Findings", ""]
        validation_leaders = s.restore("panel-review", "validation_leaders", [])
        replicas = s.restore(
            "panel-review",
            "replications",
            {
                m: ("replicate" if i == 0 else "replicate-" + m)
                for i, m in enumerate(leaders)
            },
        )
        leaders = [
            m
            for m in leaders
            if m in replicas
            and s.restore(replicas[m], "matched", False)
            and effects[m].get("estimated contrast", {}).get("value") is not None
        ]
        s.checkpoint(n["id"], "primary_methods", leaders)
        if validation_leaders:
            raw = validation_leaders[0]
            r = placebos[raw]
            title = ", ".join(METHODS[m][0] for m in validation_leaders)
            verb = (
                "had the lowest pre-event error among the tested methods"
                if len(validation_leaders) == 1
                else "tied for the lowest pre-event prediction error"
            )
            relation = (
                "higher than"
                if r["placebo MAE"]["value"] > r["no-change MAE"]["value"]
                else "lower than"
                if r["placebo MAE"]["value"] < r["no-change MAE"]["value"]
                else "equal to"
            )
            lines += [
                f"{title} {verb}. Its mean absolute placebo error of {cite(r, 'placebo MAE')} {units} was {relation} the no-change benchmark of {cite(r, 'no-change MAE')} on the same {cite(r, 'evaluated periods')} pre-event observations.",
                "",
            ]
            if not math.isclose(r["non-neighbor donor share"]["value"], 0) and any(
                placebos[m]["non-neighbor donor share"]["value"] == 0 for m in methods
            ):
                local = [
                    m
                    for m in methods
                    if placebos[m]["non-neighbor donor share"]["value"] == 0
                ]
                local_best = min(placebos[m]["placebo MAE"]["value"] for m in local)
                local_names = ", ".join(
                    METHODS[m][0]
                    for m in local
                    if math.isclose(
                        placebos[m]["placebo MAE"]["value"],
                        local_best,
                        rel_tol=1e-12,
                        abs_tol=1e-12,
                    )
                )
                local_row = min(
                    (placebos[m] for m in local),
                    key=lambda item: item["placebo MAE"]["value"],
                )
                lines += [
                    f"Among comparisons restricted to neighbors, {local_names} achieved the lowest placebo MAE, {cite(local_row, 'placebo MAE')} {units}.",
                    "",
                ]
        if not any(placebos.values()):
            lines += [
                "The study is inconclusive. The supplied inputs did not produce comparable placebo measurements.",
                "",
            ]
        elif not leaders:
            lines += [
                "The primary effect is inconclusive. No method cleared both validation and the Critic’s review for primary interpretation.",
                "",
            ]
        elif len(leaders) == 1:
            winner = leaders[0]
            eligible = [
                m
                for m in methods
                if m != winner
                and improves(
                    placebos[m]["placebo MAE"]["value"],
                    placebos[m]["no-change MAE"]["value"],
                )
                and s.restore("branch-" + m, "verdict", {}).get("decision")
                == "retained"
            ]
            reason = f"The Critic retained {METHODS[winner][0]} for the primary estimate. Its mean absolute pre-event placebo error was {cite(placebos[winner], 'placebo MAE')} {units}."
            if eligible:
                runner_up = min(
                    eligible, key=lambda m: placebos[m]["placebo MAE"]["value"]
                )
                reason += f" The closest other retained method, {METHODS[runner_up][0]}, had an error of {cite(placebos[runner_up], 'placebo MAE')}."
            elif len(methods) > 1:
                reason += (
                    " No other retained method improved on the no-change benchmark."
                )
            lines += [reason, ""]
        else:
            lines += [
                "The lowest pre-event mean absolute error among retained methods was tied. "
                + ", ".join(METHODS[m][0] for m in leaders)
                + " shared the best eligible validation result.",
                "",
            ]
        for m, replica in replicas.items():
            r = effects[m]
            if (
                not s.restore(replica, "matched", False)
                or r.get("estimated contrast", {}).get("value") is None
            ):
                lines += [
                    f"The event-period result for {METHODS[m][0]} is inconclusive because a reproducible estimate was unavailable.",
                    "",
                ]
                continue
            measurement = (
                "For the retained estimate"
                if m in leaders
                else "As a diagnostic estimate only"
            )
            lines += [
                f"{measurement} using {METHODS[m][0]}, the mean treated change was {cite(r, 'treated change')} and the estimated comparison change was {cite(r, 'control change')}. The event-year difference in changes was {cite(r, 'estimated contrast')} {units} across {cite(r, 'eligible events')} events.",
                "",
            ]
            if r.get("end-year contrast", {}).get("value") is not None:
                lines += [
                    f"From the year before each event through {cite(r, 'last panel year')}, the mean difference in changes was {cite(r, 'end-year contrast')} {units} across {cite(r, 'end-year events')} events. Events starting in different years have different follow-up durations.",
                    "",
                ]
            reproduced = measures(s, replica)
            diagnostic = s.restore(replica, "audit_metric", "estimated contrast")
            lines += [
                f"A fresh kernel reproduced every event-level observation in both phases. The Replicator’s priority check was the {diagnostic} of {cite(reproduced, diagnostic)}.",
                "",
            ]
        if len(effects) > 1:
            for metric, period in (
                ("estimated contrast", "event-year"),
                ("end-year contrast", "end-year"),
            ):
                valid_methods = [
                    m
                    for m in methods
                    if effects[m].get(metric, {}).get("value") is not None
                ]
                if len(valid_methods) < 2:
                    continue
                ordered = sorted(
                    valid_methods, key=lambda m: effects[m][metric]["value"]
                )
                low, high = ordered[0], ordered[-1]
                minimum, maximum = (
                    effects[low][metric]["value"],
                    effects[high][metric]["value"],
                )
                pattern = (
                    "all were negative"
                    if maximum < 0
                    else "all were positive"
                    if minimum > 0
                    else "their signs differed"
                    if minimum < 0 < maximum
                    else "at least one estimate was zero"
                )
                lines += [
                    f"Across the measured methods, {period} differences ranged from {cite(effects[low], metric)} ({METHODS[low][0]}) to {cite(effects[high], metric)} ({METHODS[high][0]}) {units}. Within this comparison, {pattern}.",
                    "",
                ]
        if any(placebos.values()):
            lines += ["## Method comparison", ""]
        for m in methods:
            r, e = placebos[m], effects[m]
            if not r:
                continue
            label, description = METHODS[m]
            ruling = s.restore("branch-" + m, "verdict", {}).get("ruling")
            status = (
                "Critic ruling pending."
                if not ruling
                else "Critic decision · " + RULINGS[ruling]
            )
            lines += [
                f"### {label}",
                "",
                description + " " + status,
                f"Placebo MAE {cite(r, 'placebo MAE')} {units} on {cite(r, 'evaluated periods')} event-periods. Event-year contrast {cite(e, 'estimated contrast')} {units}. End-year contrast {cite(e, 'end-year contrast')} {units}.",
            ]
            if ruling == "reject_nonlocal":
                lines.append(
                    "The mean share of non-neighboring donors was "
                    + cite(r, "non-neighbor donor share")
                    + "."
                )
            elif ruling == "reject_persistence":
                lines.append(
                    "The error of assuming no change was "
                    + cite(r, "no-change MAE")
                    + " "
                    + units
                    + "."
                )
            elif ruling == "downgrade_single_donor":
                lines.append(
                    "The mean number of controls per estimate was "
                    + cite(r, "average controls used")
                    + "."
                )
            metric = s.restore("branch-" + m, "diagnostic")
            if metric:
                lines.append(f"The branch audited {metric}, {cite(r, metric)}.")
            lines.append("")
        if any(effects.values()):
            references = [
                v
                for m in methods
                for data in (placebos[m], effects[m])
                for k, v in data.items()
                if k in {"placebo MAE", "estimated contrast", "end-year contrast"}
                and v["value"] is not None
            ]
            if references:
                ids = {v["id"] for v in references}

                def valid(selection):
                    if not selection.evidence or any(
                        i not in ids for i in selection.evidence
                    ):
                        raise ValueError(
                            "Cite at least one measurement from the supplied list."
                        )

                selected = await self.ask(
                    n["id"],
                    Synthesis,
                    "cite_findings",
                    "Choose up to three captured measurements most informative about this comparison and its limits. Include evidence from a competing method when it changes the interpretation. All numbers in the report are rendered from receipts.",
                    {
                        "evidence": [
                            {k: v[k] for k in ("id", "node", "metric", "value")}
                            for v in references
                        ],
                        "retained_at_lowest_error": leaders,
                    },
                    valid,
                    {"evidence": list(ids)},
                )
                lines += ["## Evidence selected by the Synthesizer", ""]
                lookup = {v["id"]: v for v in references}
                for entry in dict.fromkeys(selected.evidence[:3]):
                    v = lookup[entry]
                    m = s.node(v["node"])["params"]["method"]
                    lines.append(
                        f"- {METHODS[m][0]} · {v['metric']} {cite({v['metric']: v}, v['metric'])}"
                    )
                lines.append("")
        available = next((m for m in methods if placebos[m]), None)
        if available:
            r = effects[available]
            lines += [
                "## Scope and limitations",
                "",
                f"Events omitted for insufficient pre-event coverage or eligible neighbors numbered {cite(placebos[available], 'events missing preperiod support')}. Additional events missing event-year measurements numbered {cite(r, 'events missing event-year support')}.",
                "",
                CONCERNS.get(review, CONCERNS["parallel trends"]),
                "",
                "Each placebo uses the controls’ observed contemporaneous change, with matching restricted to earlier years. Other policy or economic shocks, reused controls and outcome measurement error limit causal interpretation. The brief placebo window gives limited precision for ranking methods. The estimates describe associations without confidence intervals.",
                "",
                "[Preregistered design and eligibility rules](tasks/protocol/notebook.ipynb) · [Critic review](tasks/panel-review/notebook.ipynb)",
                "",
            ]
        lines.extend(source_section(s, s.restore("source-review", "accepted", [])))
        await self.save_report(n["id"], "\n".join(lines) + "\n")
