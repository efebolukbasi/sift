"""Standalone notebook implementation for annual event-panel comparisons."""

import csv
import hashlib
import json
import math
import statistics

PANEL_COLUMNS = {
    "event_id",
    "event_year",
    "unit",
    "role",
    "neighboring",
    "year",
    "outcome",
}


def read_events(path, phase, columns):
    events = {}
    last_year = None
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(
            stream, delimiter="\t" if str(path).lower().endswith(".tsv") else ","
        )
        if set(columns) != PANEL_COLUMNS or not set(columns.values()) <= set(
            reader.fieldnames or []
        ):
            raise ValueError("The event panel lacks required columns.")
        for original in reader:
            row = {
                key: original[col] for key, col in columns.items() if key != "outcome"
            }
            name, unit = row["event_id"].strip(), row["unit"].strip()
            if not name or not unit:
                raise ValueError("Every event and unit needs an identifier.")
            onset, year = int(row["event_year"]), int(row["year"])
            last_year = year if last_year is None else max(last_year, year)
            event = events.setdefault(name, {"onset": onset, "units": {}})
            if event["onset"] != onset:
                raise ValueError("An event has inconsistent event years.")
            # Validation never reads the outcome for any event-year or later row.
            if year < onset - 4 or (phase == "placebo" and year >= onset):
                continue
            role, neighbor = row["role"].strip(), row["neighboring"].strip()
            if role not in {"treated", "control"} or neighbor not in {"0", "1"}:
                raise ValueError(
                    "Use treated/control roles and binary neighboring flags."
                )
            series = event["units"].setdefault(unit, (role, neighbor == "1", {}))
            if (role, neighbor == "1") != series[:2] or year in series[2]:
                raise ValueError(
                    "An event has conflicting roles or duplicate unit-years."
                )
            try:
                value = float(original[columns["outcome"]])
            except (ValueError, TypeError):
                value = None
            series[2][year] = (
                value if value is not None and math.isfinite(value) else None
            )
    return events, last_year


def predicted_change(method, treated, pool, previous, first, endpoint):
    # All outcomes used to CHOOSE controls predate the evaluation endpoint.
    if method == "pooled":
        donors = list(pool)
    else:
        donors = [unit for unit, (neighbor, _) in pool.items() if neighbor]
    if method == "matched":
        distances = {
            unit: statistics.mean(
                (
                    (treated[y] - treated[y - 1])
                    - (pool[unit][1][y] - pool[unit][1][y - 1])
                )
                ** 2
                for y in range(first + 1, previous + 1)
            )
            for unit in donors
        }
        minimum = min(distances.values())
        donors = [
            unit
            for unit in donors
            if math.isclose(distances[unit], minimum, rel_tol=1e-12, abs_tol=1e-12)
        ]
    changes = [pool[unit][1][endpoint] - pool[unit][1][previous] for unit in donors]
    change = (
        statistics.median(changes)
        if method == "neighbor_median"
        else statistics.mean(changes)
    )
    if method == "trend_adjusted":
        # Estimate the per-year difference in trends from strictly prior years.
        focal_trend = (treated[previous] - treated[first]) / (previous - first)
        peer_trend = statistics.mean(
            (pool[unit][1][previous] - pool[unit][1][first]) / (previous - first)
            for unit in donors
        )
        change += (endpoint - previous) * (focal_trend - peer_trend)
    return change, len(donors), sum(not pool[u][0] for u in donors) / len(donors)


def evaluate_panel(path, method, phase, columns=None):
    if method not in {
        "pooled",
        "adjacent",
        "matched",
        "neighbor_median",
        "trend_adjusted",
    } or phase not in {
        "placebo",
        "event",
    }:
        raise ValueError("Unknown event-panel evaluation.")
    events, last_year = read_events(
        path, phase, columns or {k: k for k in PANEL_COLUMNS}
    )
    cases, contrasts, observed, predicted, donor_counts = [], [], [], [], []
    nonlocal_fractions = []
    excluded_pre = excluded_event = 0
    estimates, long_contrasts = [], []
    for name, event in sorted(events.items()):
        onset, units = event["onset"], event["units"]
        focal = [u for u, series in units.items() if series[0] == "treated"]
        if len(focal) > 1:
            raise ValueError("An event must identify one treated unit.")
        first = onset - 4
        complete = {
            u: series
            for u, series in units.items()
            if all(series[2].get(y) is not None for y in range(first, onset))
        }
        pool = {
            u: (n, series)
            for u, (role, n, series) in complete.items()
            if role == "control"
        }
        if (
            not focal
            or focal[0] not in complete
            or not any(n for n, _ in pool.values())
        ):
            excluded_pre += 1
            continue
        treated = complete[focal[0]][2]
        if phase == "event" and (
            treated.get(onset) is None
            or any(series.get(onset) is None for _, series in pool.values())
        ):
            # Do not alter the control pool in response to event-year availability.
            excluded_event += 1
            continue
        endpoints = [onset - 2, onset - 1] if phase == "placebo" else [onset]
        for end in endpoints:
            expected, donors, nonlocal_fraction = predicted_change(
                method, treated, pool, end - 1, first, end
            )
            actual = treated[end] - treated[end - 1]
            difference = actual - expected
            cases.append((name, end))
            observed.append(actual)
            predicted.append(expected)
            contrasts.append(difference)
            donor_counts.append(donors)
            nonlocal_fractions.append(nonlocal_fraction)
            estimates.append(
                {
                    "event": name,
                    "unit": focal[0],
                    "year": end,
                    "observed_change": actual,
                    "comparison_change": expected,
                    "difference": difference,
                    "controls": donors,
                }
            )

        if (
            phase == "event"
            and treated.get(last_year) is not None
            and all(series.get(last_year) is not None for _, series in pool.values())
        ):
            expected, _, _ = predicted_change(
                method, treated, pool, onset - 1, first, last_year
            )
            long_contrast = treated[last_year] - treated[onset - 1] - expected
            long_contrasts.append(long_contrast)
            estimates[-1]["end_year_contrast"] = long_contrast

    result = {
        "eligible events": len({name for name, _ in cases}),
        "events missing preperiod support": excluded_pre,
        "evaluated periods": len(cases),
        "average controls used": statistics.mean(donor_counts) if cases else None,
        "case_hash": hashlib.sha256(json.dumps(cases).encode()).hexdigest(),
        "event_estimates": estimates,
    }
    if phase == "placebo":
        result["no-change MAE"] = statistics.mean(map(abs, observed)) if cases else None
        result["non-neighbor donor share"] = (
            statistics.mean(nonlocal_fractions) if cases else None
        )
        result["maximum absolute placebo error"] = max(
            map(abs, contrasts), default=None
        )
        result["placebo MAE"] = statistics.mean(map(abs, contrasts)) if cases else None
        result["mean signed placebo error"] = (
            statistics.mean(contrasts) if cases else None
        )
    else:
        result.update(
            {
                "events missing event-year support": excluded_event,
                "last panel year": last_year,
                "end-year events": len(long_contrasts),
                "end-year contrast": statistics.mean(long_contrasts)
                if long_contrasts
                else None,
                "treated change": statistics.mean(observed) if cases else None,
                "control change": statistics.mean(predicted) if cases else None,
                "estimated contrast": statistics.mean(contrasts) if cases else None,
                "smallest event contrast": min(contrasts, default=None),
                "largest event contrast": max(contrasts, default=None),
            }
        )
    return result
