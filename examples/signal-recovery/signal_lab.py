"""Deterministic signal reconstruction helpers shared by the example notebooks."""

from math import exp, sin
from random import Random
from statistics import mean, median


def make_signal(seed=42, count=128):
    rng = Random(seed)
    clean = [
        0.62 * sin(i / 12) + 0.30 * sin(i / 5.3) + 0.55 * exp(-(((i - 69) / 11) ** 2))
        for i in range(count)
    ]
    return clean, [value + rng.gauss(0, 0.32) for value in clean]


def moving_average(values, window=7):
    return _window(values, window, mean)


def rolling_median(values, window=7):
    return _window(values, window, median)


def _window(values, window, reducer):
    half = window // 2
    return [
        reducer(values[max(0, i - half) : i + half + 1]) for i in range(len(values))
    ]


def exponential_smoothing(values, alpha=0.32):
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1 - alpha) * result[-1])
    return result


def summary(clean, observed, estimate):
    errors = [abs(a - b) for a, b in zip(clean, estimate, strict=True)]
    return {
        "observed": observed,
        "estimate": estimate,
        "clean": clean,
        "mae": mean(errors),
        "rmse": mean(e**2 for e in errors) ** 0.5,
        "samples": len(errors),
    }
