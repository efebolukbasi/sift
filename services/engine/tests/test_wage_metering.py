"""Offline acceptance checks for the opted-in wage-panel driver's accounting."""

import json
from decimal import Decimal

import pytest
from openai_live_wage_panel import (
    VerificationError,
    capped_limit,
    reconcile,
    verify_trace,
)


def test_cached_pricing_with_prior_project_cost_and_a_denied_dispatch():
    run = {
        "run_cap": 0.02,
        "project_cap": 3,
        "spent": 0.000004575,
        "project_spent": 0.010004575,
        "reserved": 0,
        "unconfirmed": 0,
        "nodes": [
            {"id": "plan", "role": "pi", "state": "complete"},
            {
                "id": "branch",
                "role": "branch",
                "state": "blocked",
                "detail": "Run cap reached.",
            },
        ],
        "calls": [
            {
                "node": "plan",
                "status": "billed",
                "model": "gpt-5.4-mini",
                "response": "resp_offline_example",
                "input_tokens": 1,
                "cached_tokens": 1,
                "output_tokens": 1,
                "cost": 0.000004575,
                "maximum": 0.01,
            }
        ],
    }
    trace = [
        {"seq": 1, "node": "plan", "kind": "request", "detail": "{}"},
        {
            "seq": 2,
            "node": "plan",
            "kind": "provider_response",
            "detail": json.dumps(
                {
                    "response": {
                        "usage": {
                            "input_tokens": 1,
                            "input_tokens_details": {"cached_tokens": 1},
                            "output_tokens": 1,
                        }
                    }
                }
            ),
        },
        {"seq": 3, "node": "branch", "kind": "state", "detail": "Run cap reached."},
    ]
    verify_trace(run, trace)
    seen = set()
    total, calls, nodes = reconcile(run, Decimal("0.01"), seen)
    assert total == Decimal("0.000004575") and calls[0][-2:] == ["0.000004575"] * 2
    assert nodes[-1][-2:] == [0, "0.000000000"]
    with pytest.raises(VerificationError, match="duplicate provider"):
        reconcile(run, Decimal("0.01"), seen)
    run["calls"][0]["cached_tokens"] = 0
    with pytest.raises(VerificationError, match="Terminal Responses usage"):
        verify_trace(run, trace)
    with pytest.raises(VerificationError, match="tariff"):
        reconcile(run, Decimal("0.01"), set())


def test_small_limit_allows_first_mini_reservation_and_preserves_the_shared_cap():
    first = {
        "calls": [{"node": "plan", "model": "gpt-5.4", "maximum": 0.041}],
        "memory": [{"text": "Earlier research"}],
    }
    limit = capped_limit(first)
    assert Decimal("0.0123") < limit < Decimal("0.02")
    assert Decimal("2.91") + limit <= Decimal("3")
