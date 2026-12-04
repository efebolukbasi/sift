"""Report-level scientific judgments derived from captured measurements and reviews."""

import math
import re
from collections import defaultdict


def verdict(label, reason, *receipts):
    return {
        "verdict": label,
        "reason": reason,
        "evidence": list(dict.fromkeys(r["id"] for r in receipts if r)),
    }


def improves(error, baseline):
    return error < baseline and not math.isclose(
        error, baseline, rel_tol=1e-12, abs_tol=1e-12
    )


def stated_change(question, spec):
    """Recognize an explicit single-series change proposition before measuring it."""
    if (
        spec.get("operation") != "first_last"
        or spec.get("group_by")
        or spec.get("groups")
    ):
        return None
    name = " ".join(spec["value_column"].replace("_", " ").split())
    dates = (spec.get("start"), spec.get("end"))
    if any(dates) and not all(dates):
        return None
    period = (" from " + str(dates[0]) + " to " + str(dates[1])) if all(dates) else ""
    pattern = (
        r"Did (?:the )?"
        + re.escape(name)
        + r" (increase|decrease)"
        + re.escape(period)
        + r"\?"
    )
    match = re.fullmatch(pattern, question.strip(), re.I)
    return (
        {"direction": match[1].lower(), "column": name, "period": period}
        if match
        else None
    )


def conclusion(store):
    nodes = {n["id"]: n for n in store.nodes()}
    by_node = defaultdict(dict)
    for m in store.ledger():
        if m["value"] is not None:
            by_node[m["node"]][m["metric"]] = m
    report_type = nodes.get("report", {}).get("params", {}).get("operation")
    if report_type == "panel_report":
        methods = store.restore("protocol", "panel_methods", [])
        trials = [(m, by_node["branch-" + m]) for m in methods]
        available = [
            (m, r) for m, r in trials if "placebo MAE" in r and "no-change MAE" in r
        ]
        if not available or len(available) != len(trials):
            refs = [r.get("eligible events") for _, r in trials]
            return verdict(
                "Inconclusive",
                "The commissioned methods lack a complete set of comparable pre-event measurements.",
                *refs,
            )
        _, r = min(available, key=lambda pair: pair[1]["placebo MAE"]["value"])
        refs = [r["no-change MAE"], *(row["placebo MAE"] for _, row in available)]
        retained = [
            k
            for k, row in available
            if store.restore("branch-" + k, "verdict", {}).get("decision") == "retained"
            and improves(row["placebo MAE"]["value"], row["no-change MAE"]["value"])
        ]
        if not retained:
            none_preferred = not any(
                improves(row["placebo MAE"]["value"], row["no-change MAE"]["value"])
                for _, row in available
            )
            cause = (
                "None of the tested methods predicted pre-event changes more accurately than assuming no change."
                if none_preferred
                else "No reviewed method both cleared the Critic’s review and improved on the no-change benchmark."
            )
            if all(
                store.restore("branch-" + k, "verdict", {}).get("decision")
                == "rejected"
                for k, _ in available
            ):
                cause += " The Critic rejected every method for primary interpretation."
            return verdict(
                "Inconclusive",
                cause
                + " No method qualified for a primary effect estimate. Replication of a diagnostic comparison only checks the calculation.",
                *refs,
            )
        leaders = store.restore("panel-review", "leaders", [])
        replicas = store.restore("panel-review", "replications", {})
        usable = [
            k
            for k in leaders
            if k in retained
            and k in replicas
            and store.restore(replicas[k], "matched", False)
            and by_node["final-" + k].get("estimated contrast")
        ]
        if not usable:
            return verdict(
                "Inconclusive",
                "The method comparison lacks a replicated, reviewer-retained primary estimate that improves on the no-change benchmark.",
                *refs,
            )
        k = usable[0]
        return verdict(
            "Weak",
            "A reviewer-retained estimator improved on the pre-event benchmark and its observed contrast reproduced. Unmeasured differences between treated and control units limit any inference about an effect.",
            by_node["branch-" + k]["placebo MAE"],
            by_node["branch-" + k]["no-change MAE"],
            by_node["final-" + k]["estimated contrast"],
            by_node[replicas[k]].get("estimated contrast"),
        )

    if report_type == "table_report":
        measured, replicated = by_node["describe"], by_node["replicate"]
        # Counts of input rows alone do not verify a measurement of another outcome.
        spec = store.restore("describe", "spec", {})
        outcome = next(
            (
                m
                for k, m in measured.items()
                if not k.endswith(" · observations") or spec.get("operation") == "count"
            ),
            None,
        )
        if (
            outcome
            and store.restore("table-review", "accepted", False)
            and store.restore("replicate", "matched", False)
            and {k: v["value"] for k, v in measured.items()}
            == {k: v["value"] for k, v in replicated.items()}
        ):
            stated = store.restore("describe", "stated_change")
            change = measured.get("All observations · change")
            if stated and change:
                required = [spec.get("start"), spec.get("end")]
                endpoints = (not any(required)) or (
                    f"All observations · first ({required[0]})" in measured
                    and f"All observations · last ({required[1]})" in measured
                )
                if not endpoints:
                    return verdict(
                        "Inconclusive",
                        "The observed endpoints do not match both dates named in the change proposition.",
                        change,
                        replicated[change["metric"]],
                    )
                delta = change["value"]
                # A tie cannot establish an opposite direction.
                aligned = delta if stated["direction"] == "increase" else -delta
                reason = (
                    "The reviewed and reproduced endpoint change in "
                    + stated["column"]
                    + stated["period"]
                )
                if aligned < 0:
                    return verdict(
                        "Contradicted",
                        reason
                        + " ran in the opposite direction to the stated "
                        + stated["direction"]
                        + ".",
                        change,
                        replicated[change["metric"]],
                    )
                if aligned > 0:
                    return verdict(
                        "Supported",
                        reason + " agreed with the stated " + stated["direction"] + ".",
                        change,
                        replicated[change["metric"]],
                    )
                return verdict(
                    "Inconclusive",
                    reason + " was zero.",
                    change,
                    replicated[change["metric"]],
                )
            question = store.db.execute(
                "SELECT question FROM projects WHERE id=?", (store.project.id,)
            ).fetchone()[0]
            if re.search(
                r"^\s*(does|did|do|are|is|can|could|has|have|was|were|will|would)\b|\b(caus\w*|effect of|effect on|impact of|predict\w*|hypothes\w*)\b",
                question,
                re.I,
            ):
                return verdict(
                    "Weak",
                    "The descriptive measurement reproduced, but it does not independently establish the proposed relationship or direction.",
                    outcome,
                    replicated[outcome["metric"]],
                )
            return verdict(
                "Supported",
                "The reviewed descriptive measurement reproduced on the frozen observations. This judgment applies to the measured sample.",
                outcome,
                replicated[outcome["metric"]],
            )
        return verdict(
            "Inconclusive",
            "The requested descriptive finding lacks a matching, reviewer-approved calculation and replication.",
            outcome,
            by_node["table-profile"].get("tables_profiled"),
            *list(replicated.values())[:1],
        )

    if report_type == "literature_report":
        review = by_node["report"].get("verified source passages")
        if (
            review
            and review["value"] > 0
            and store.restore("source-review", "accepted", [])
        ):
            return verdict(
                "Weak",
                "The Critic verified the reported finding against quoted source material. The passage supports a bounded interpretation of what those authors reported.",
                review,
            )
        return verdict(
            "Inconclusive",
            "The available receipts do not establish a reviewed finding tied to a verified source passage.",
            by_node["reading"].get("passages_read"),
        )

    # Only a preregistered directional criterion can establish a contradiction.
    # A number with a negative sign or a method's rank is insufficient.
    rep = nodes.get("replicate", {})
    key = rep.get("branch")
    origin = rep.get("params", {}).get("source")
    final = by_node["final-" + key] if key else {}
    repeated = by_node["replicate"]
    family = [
        n
        for n in nodes.values()
        if n.get("branch") == key and n["params"].get("operation") == "branch"
    ]
    accepted = bool(
        origin
        and any(
            store.restore(n["id"], "accepted", False)
            and store.restore(n["id"], "reviewed_source", n["id"]) == origin
            for n in family
        )
    )
    reviewed = [
        n
        for n in nodes.values()
        if n["params"].get("operation") == "branch" and n.get("state") == "complete"
    ]
    if reviewed and all(store.restore(n["id"], "accepted") is False for n in reviewed):
        metric = "sharpe" if store.info()["sample"] else "score"
        refs = [
            by_node[store.restore(n["id"], "reviewed_source", n["id"])].get(metric)
            for n in reviewed
        ]
        return verdict(
            "Inconclusive",
            "The Critic rejected every evaluated method for primary interpretation. Any completed control runs are diagnostic.",
            *refs,
        )
    # The primary holdout is the predeclared comparison; a positive noise-seed
    # rerun cannot rescue a suite in which no held-out candidate beat baseline.
    finals = [
        by_node[n["id"]]
        for n in nodes.values()
        if n["params"].get("operation") == "holdout" and n["state"] == "complete"
    ]
    if not store.info()["sample"] and any("baseline_score" in row for row in finals):
        metrics = [r.get(k) for r in finals for k in ("score", "baseline_score")]
        if any(m is None for m in metrics):
            return verdict(
                "Inconclusive",
                "The final comparison lacks a common naive benchmark receipt for every measured candidate.",
                *metrics,
            )
        if not any(
            improves(r["baseline_score"]["value"], r["score"]["value"]) for r in finals
        ):
            return verdict(
                "Inconclusive",
                "None of the measured candidates exceeded the naive comparator on the preregistered higher-is-better score. Their reruns are diagnostic.",
                *metrics,
            )
    if (
        store.info()["sample"]
        and finals
        and all("total_return" in r and r["total_return"]["value"] <= 0 for r in finals)
    ):
        return verdict(
            "Inconclusive",
            "None of the evaluated strategies beat holding cash on the held-out observations. A rerun of the selected strategy is diagnostic.",
            *[r["total_return"] for r in finals],
        )
    if (
        accepted
        and final
        and repeated
        and nodes.get("final-" + key, {}).get("params", {}).get("source") == origin
        and rep.get("state") == "complete"
        and nodes.get("final-" + key, {}).get("state") == "complete"
    ):
        if store.info()["sample"]:
            fields = ("total_return", "sharpe", "trades")
            if all(
                all(k in row for k in fields) and row["trades"]["value"] > 0
                for row in (final, repeated)
            ):
                passed = [
                    row["total_return"]["value"] > 0 and row["sharpe"]["value"] > 0
                    for row in (final, repeated)
                ]
                refs = [row[k] for row in (final, repeated) for k in fields]
                if all(passed):
                    return verdict(
                        "Supported",
                        "The frozen candidate met the positive return and Sharpe criterion in the holdout simulation and the replication.",
                        *refs,
                    )
                if not any(passed):
                    return verdict(
                        "Inconclusive",
                        "The replicated strategy did not clear the positive return and Sharpe requirements against holding cash. The comparison provides no qualified winner.",
                        *refs,
                    )
                return verdict(
                    "Weak",
                    "The logged holdout and replication outcomes disagree on whether the frozen strategy met its positive return and Sharpe criterion.",
                    *refs,
                )
        elif (
            nodes.get("plan", {}).get("params", {}).get("operation") == "plan"
            and store.db.execute(
                "SELECT starter FROM projects WHERE id=?", (store.project.id,)
            ).fetchone()[0]
            == "sensor"
        ):
            fields = ("mean_absolute_error", "unfiltered_mean_absolute_error")
            if all(all(k in row for k in fields) for row in (final, repeated)):
                values = [
                    (row[fields[0]]["value"], row[fields[1]]["value"])
                    for row in (final, repeated)
                ]
                refs = [row[k] for row in (final, repeated) for k in fields]
                if all(improves(a, b) for a, b in values):
                    return verdict(
                        "Supported",
                        "The tested filter reduced mean absolute error relative to unfiltered observations on held-out timestamps and in the independent simulation rerun.",
                        *refs,
                    )
                return verdict(
                    "Inconclusive",
                    "The tested filter did not consistently improve on unfiltered observations across both evaluations.",
                    *refs,
                )
        elif "score" in final and "score" in repeated:
            return verdict(
                "Weak",
                "The accepted computation returned scores on the same frozen inputs in two kernels. Independent observations are needed to establish generalization.",
                final["score"],
                repeated["score"],
            )
    return verdict(
        "Inconclusive",
        "The surviving evidence does not establish a reviewed, independently tested conclusion for the research question.",
        *list(final.values())[:2],
    )


def historical_conclusion(store):
    result = conclusion(store)
    # Historic runs are read-only. When capture files have been cleaned up,
    # return the remaining evidence without claiming a now-unverifiable finding.
    folder = (store.project.folder / "research" / store.run).resolve()
    by_id = {m["id"]: m for m in store.ledger()}
    surviving = []
    for slug in result["evidence"]:
        m = by_id[slug]
        try:
            notebook = store.relative(m["notebook"])
        except ValueError:
            continue
        receipt = (folder / "ledger" / (slug + ".md")).resolve()
        if (
            notebook.is_relative_to(folder)
            and notebook.is_file()
            and receipt.is_relative_to(folder / "ledger")
            and receipt.is_file()
        ):
            surviving.append(m)
    if len(surviving) != len(result["evidence"]):
        return verdict(
            "Inconclusive",
            "This older report is missing one or more original notebook captures or ledger receipts needed to verify its conclusion.",
            *surviving,
        )
    return result


def verdict_markdown(text, result, evidence):
    from sift_engine.study_sources import markdown_text

    by_id = {m["id"]: m for m in evidence}
    title, _, body = text.partition("\n")
    body = body.lstrip()
    if body and not body.startswith("## "):
        body = "## Findings\n\n" + body
    links = [
        f"[{markdown_text(by_id[i]['metric'])} · {by_id[i]['value']:.6g}](ledger/{i}.md)"
        for i in result["evidence"]
        if i in by_id
    ]
    return "\n\n".join(
        x
        for x in [
            title,
            "## Evidence verdict",
            result["verdict"],
            markdown_text(result["reason"]),
            " · ".join(links),
            body.lstrip(),
        ]
        if x
    )
