"""A small local sensor study with chronological, reproducible evaluation data."""

import csv
import hashlib
import io
import math
import random

QUESTION = "Which smoothing method best recovers the clean sensor signal on held-out timestamps?"
NOTES = (
    "The signal is synthetic and has a known clean reference. Each row of sensor.csv "
    "has time, observed and reference. Fit and compare methods on the earlier time interval. "
    "Apply the same filter on the later interval. Use observed values alone for estimates, "
    "and reference only for evaluation. The common score is negative mean absolute error."
)


def readings(phase, seed):
    rng = random.Random(seed)
    rows = []
    for t in range(256):
        signal = 0.62 * math.sin(t / 12) + 0.30 * math.sin(t / 5.3)
        observed = signal + rng.gauss(0, 0.32)
        if (t < 160) == (phase == "validation"):
            rows.append((t, observed, signal))
    return rows


def materialize(work, phase, seed):
    if phase not in {"validation", "holdout"}:
        raise ValueError("Unknown sensor phase.")
    work.mkdir(parents=True, exist_ok=True)
    data = io.StringIO(newline="")
    writer = csv.writer(data, lineterminator="\n")
    writer.writerow(("time", "observed", "reference"))
    writer.writerows(readings(phase, seed))
    payload = data.getvalue().encode()
    path = work / "sensor.csv"
    if path.exists() and path.read_bytes() != payload:
        raise ValueError(
            "The saved sensor input differs from this research checkpoint."
        )
    if not path.exists():
        path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


# Copied alongside the CSVs for the user-directed notebook. Scheduled branch
# agents implement their own estimate function and use the independent scorer.
FILTER_HELPER = """from csv import DictReader
from statistics import mean, median


def errors(split, window):
    # Compare causal filters on one split.
    if split not in ("development", "evaluation") or not isinstance(window, int) or window < 1:
        raise ValueError("Choose a data split and positive window.")
    with open(split + "/sensor.csv", newline="") as source:
        rows = list(DictReader(source))
    observed = [float(row["observed"]) for row in rows]
    reference = [float(row["reference"]) for row in rows]
    windows = [observed[max(0, i-window+1):i+1] for i in range(len(rows))]
    return {name: mean(abs(reducer(w)-target) for w, target in zip(windows, reference))
            for name, reducer in (("moving_average", mean), ("rolling_median", median))}
"""


def initialize(project):
    folder = project.folder / "files"
    # In a user-directed notebook both splits are inspectable. Scheduled research
    # tasks get only their own phase from materialize() in a fresh workspace.
    for directory, phase in (("development", "validation"), ("evaluation", "holdout")):
        if not (folder / directory / "sensor.csv").exists():
            materialize(folder / directory, phase, 17)
    helper = folder / "sensor_tools.py"
    if not helper.exists():
        helper.write_text(FILTER_HELPER)


def evaluation(source):
    return (
        source
        + """
import csv
import math
from statistics import mean
with open("sensor.csv", newline="") as sensor_file:
    samples = list(csv.DictReader(sensor_file))
observations = [float(row["observed"]) for row in samples]
estimates = list(estimate(observations))
reference = [float(row["reference"]) for row in samples]
if len(estimates) != len(reference) or not all(math.isfinite(v) for v in estimates):
    raise ValueError("Return one finite estimate per observation.")
mae = mean(abs(x-y) for x,y in zip(estimates, reference))
baseline = mean(abs(x-y) for x,y in zip(observations, reference))
display({"application/json": {"score": -mae, "mean_absolute_error": mae,
    "unfiltered_mean_absolute_error": baseline, "samples": len(samples)}}, raw=True)
"""
    )
