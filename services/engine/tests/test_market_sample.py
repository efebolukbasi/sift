import gzip
import hashlib
import json
import math
from pathlib import Path

import pytest
from IPython import display as ipython_display
from sift_engine import market_sample
from sift_engine.market_sample.backtest import DAY, STRATEGIES, related_pair, simulate


def book(quotes, releases=()):
    return {
        "phase": "validation",
        "start": 0,
        "stop": DAY * 3,
        "asof": DAY * 4,
        "quotes": quotes,
        "contracts": [
            ["tc-temp-miahigh-local-gte70f", "tc-temp-miahigh-local", DAY, 70, None]
        ],
        "releases": releases,
    }


def test_next_poll_fill_costs_and_stress():
    first, second = [10, 0, 7500, 7600], [1810, 0, 7500, 7600]
    data = book([first, second], [[DAY + 1, 0, 1]])
    assert simulate(book([first]), "favorite", 99, 0)["trades"] == 0
    audit, stress_audit = [], []
    normal = simulate(data, "favorite", 99, 0, audit=audit)
    stress = simulate(data, "favorite", 99, 0, stress=True, audit=stress_audit)
    assert audit[0][:2] == (10, 1810)
    assert audit[0][3] == 5 and stress_audit[0][3] == 2
    assert stress_audit[0][4] / 2 > audit[0][4] / 5 > 0.76
    assert normal["total_return"] == pytest.approx((5 - audit[0][4]) / 1000)
    assert 0 < stress["total_return"] < normal["total_return"]
    assert (
        normal["terminal_upper_bound_return"] == normal["terminal_lower_bound_return"]
    )
    assert normal["settled_profit_on_initial_cash"] == normal["total_return"]
    assert normal["hit_rate"] == 1 and normal["fees_paid"] > 0
    assert simulate(data, "favorite", 99, 0) == normal
    assert simulate(data, "favorite", 91, 0)["total_return"] != normal["total_return"]


@pytest.mark.parametrize(
    ("second", "releases"),
    [
        ([3611, 0, 7500, 7600], []),
        ([1801, 0, -1, -1], []),
        ([1801, 0, 9000, 9100], []),
        ([1801, 0, 7500, 7600], [[1801, 0, 1]]),
        ([DAY, 0, 7500, 7600], []),
    ],
)
def test_unexecutable_orders(second, releases):
    result = simulate(book([[10, 0, 7500, 7600], second], releases), "favorite", 0, 0)
    assert result["trades"] == 0 and result["total_return"] == 0
    assert result["sharpe"] is result["sortino"] is result["hit_rate"] is None


def test_unknown_outcomes_remain_in_universe_and_never_unlock_cash():
    data = book([[10, 0, 7500, 7600], [1810, 0, 7500, 7600]])
    result = simulate(data, "favorite", 1, 0)
    assert (
        result["eligible_contracts"]
        == result["eligible_without_published_outcome"]
        == 1
    )
    assert result["unsettled_trades"] == 1 and result["settled_trades"] == 0
    assert result["hit_rate"] is None
    assert result["total_return"] == result["terminal_lower_bound_return"] < 0
    assert result["terminal_upper_bound_return"] > 0
    assert result["settled_profit_on_initial_cash"] == pytest.approx(0)


def test_calibration_only_sees_released_outcomes():
    # Four identical warmup contracts all resolve YES. A fifth contract should
    # remain untouched until those labels have actually been published.
    data = book([])
    data["start"] = DAY
    data["contracts"] = [
        [f"historic-{i}", "tc-temp-baseline", DAY // 2, 70, None] for i in range(4)
    ] + [["new", "tc-temp-baseline", 2 * DAY, 70, None]]
    data["quotes"] = [[100, i, 4000, 4050] for i in range(4)] + [
        [DAY + 20, 4, 4000, 4050],
        [DAY + 1820, 4, 4000, 4050],
        [DAY + 3620, 4, 4000, 4050],
        [DAY + 5420, 4, 4000, 4050],
    ]
    data["releases"] = [[DAY + 1830, i, 1] for i in range(4)]
    audit = []
    simulate(data, "calibration", 5, 0, audit=audit)
    assert audit[0][:2] == (DAY + 3620, DAY + 5420)
    data["releases"] = [[2 * DAY, i, 1] for i in range(4)]
    assert simulate(data, "calibration", 5, 0)["trades"] == 0


def test_two_leg_orders_require_proven_relation_and_two_contemporaneous_fills():
    data = book([])
    a = ["low", "tc-temp-x", DAY, None, 75]
    b = ["high", "tc-temp-x", DAY, 75, None]
    c = ["overlap", "tc-temp-x", DAY, 73, None]
    assert related_pair(a, b) == (0, 0)
    assert related_pair(a, c) is None
    assert related_pair(a, ["elsewhere", "tc-temp-y", DAY, 75, None]) is None
    assert related_pair(
        ["easy", "asc-mlb-x", DAY, -1.5, None], ["hard", "asc-mlb-x", DAY, 1.5, None]
    ) == (1, 0)
    data["contracts"] = [a, b]
    data["quotes"] = [
        [1, 0, 6000, 6050],
        [1, 1, 6000, 6050],
        [1801, 0, 6000, 6050],
        [1802, 1, 6000, 6050],
    ]
    assert simulate(data, "arbitrage", 1, 0)["trades"] == 0
    data["quotes"][-1][0] = 1801
    data["releases"] = [[DAY + 1, 0, 1], [DAY + 1, 1, 0]]
    result = simulate(data, "arbitrage", 1, 0)
    assert result["trades"] == 1 and result["settled_trades"] == 1
    assert result["total_return"] > 0


def test_portable_notebook_cell_verifies_archive_before_emitting_json(
    tmp_path, monkeypatch
):
    data_hash = market_sample.materialize(tmp_path, "validation")
    path = tmp_path / "sift_validation.json.gz"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == data_hash
    assert not (tmp_path / "sift_holdout.json.gz").exists()
    monkeypatch.chdir(tmp_path)
    captures = []
    monkeypatch.setattr(
        ipython_display,
        "display",
        lambda bundle, *, raw: captures.append((bundle, raw)),
    )
    code = market_sample.cell_source("reversion", "validation", 12, 1)
    exec(code, {})
    bundle, raw = captures.pop()
    assert raw is True and list(bundle) == ["application/json"]
    metrics = bundle["application/json"]
    assert metrics["eligible_contracts"] > 0 and metrics["trades"] > 0
    assert all(value is None or math.isfinite(value) for value in metrics.values())
    Path(path).write_bytes(b"changed after the run")
    with pytest.raises(ValueError, match="checksum mismatch"):
        exec(code, {})


def test_holdout_has_disjoint_contracts_and_event_clocks(tmp_path):
    for phase in ("validation", "holdout"):
        market_sample.materialize(tmp_path / phase, phase)
    validation, holdout = [
        json.loads(gzip.decompress((tmp_path / p / f"sift_{p}.json.gz").read_bytes()))
        for p in ("validation", "holdout")
    ]
    assert validation["asof"] < holdout["start"]
    assert all(row[2] < holdout["start"] for row in validation["contracts"])
    for key in ("quotes", "releases"):
        assert all(row[0] < validation["asof"] for row in validation[key])
        assert validation[key] == sorted(validation[key])
    with pytest.raises(ValueError, match="without holdout"):
        market_sample.materialize(tmp_path / "holdout", "validation")


def test_generated_cells_fix_their_declared_parameters():
    for strategy in STRATEGIES:
        for variant in (0, 1, 2):
            code = market_sample.cell_source(
                strategy, "holdout", 123, variant, stress=True
            )
            compile(code, "<notebook>", "exec")
    with pytest.raises(ValueError):
        market_sample.cell_source("favorite", "holdout", 0, 99)
    with pytest.raises(ValueError):
        market_sample.cell_source("favorite", "../other", 0, 0)
