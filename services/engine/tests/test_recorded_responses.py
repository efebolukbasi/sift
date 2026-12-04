"""Offline OpenAI replay. From services/engine, export a new recording with
python -m tests.test_recorded_responses <lab.sqlite> <run_uuid>.
"""

import asyncio
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pytest

from sift_engine.providers import Connection
from sift_engine.research_tools import Backtest
from sift_engine.responses import PRICES, Usage, call

CASSETTE = Path(__file__).parent / "fixtures" / "openai-backtest.json"


def recording(model, variant, inputs, cached, outputs):
    # Only the approved model name and bounded numeric fields cross the export boundary.
    counts = (inputs, cached, outputs)
    if (
        model not in PRICES
        or type(variant) is not int
        or variant not in range(3)
        or any(type(n) is not int or n < 0 for n in counts)
        or not inputs
        or not outputs
        or cached > inputs
    ):
        raise ValueError("The recorded selection or usage is invalid.")
    arguments = json.dumps({"variant": variant, "rationale": "[redacted]"})
    return {
        "model": model,
        "event": {
            "type": "response.completed",
            "response": {
                "output": [
                    {
                        "type": "function_call",
                        "name": "run_backtest",
                        "arguments": arguments,
                    }
                ],
                "usage": {
                    "input_tokens": inputs,
                    "input_tokens_details": {"cached_tokens": cached},
                    "output_tokens": outputs,
                },
            },
        },
    }


def export_recording(database, run):
    # Project only allowlisted scalars inside SQLite. Prompts, trace text, request IDs,
    # provider response identifiers and headers never enter the exported object.
    with closing(
        sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        row = db.execute(
            """
            SELECT json_extract(r.models, '$.branch'),
                   json_extract(json_extract(t.detail, '$.response.output[0].arguments'), '$.variant'),
                   json_extract(t.detail, '$.response.usage.input_tokens'),
                   json_extract(t.detail, '$.response.usage.input_tokens_details.cached_tokens'),
                   json_extract(t.detail, '$.response.usage.output_tokens')
            FROM research_trace t JOIN research_runs r ON r.id=t.run
            WHERE t.kind='provider_response' AND r.sample=1 AND t.run=?
              AND json_extract(t.detail, '$.type')='response.completed'
              AND json_extract(t.detail, '$.response.output[0].type')='function_call'
              AND json_extract(t.detail, '$.response.output[0].name')='run_backtest'
            ORDER BY t.seq LIMIT 1
        """,
            (run,),
        ).fetchone()
    if not row:
        raise ValueError("No completed sample run_backtest response is available.")
    return recording(*row)


def replay(cassette):
    model, event = cassette["model"], cassette["event"]
    response = event["response"]
    raw_usage = response["usage"]
    usage = Usage(
        raw_usage["input_tokens"],
        raw_usage["input_tokens_details"]["cached_tokens"],
        raw_usage["output_tokens"],
    )
    answer = json.loads(response["output"][0]["arguments"])
    expected = recording(
        model, answer["variant"], usage.inputs, usage.cached, usage.outputs
    )
    if cassette != expected:
        pytest.fail(
            "The recording includes fields outside the public fixture schema.",
            pytrace=False,
        )

    async def chunks():
        wire = ("data: " + json.dumps(event) + "\n\n").encode()
        for start in range(0, len(wire), 13):
            yield wire[start : start + 13]

    def respond(request):
        assert request.method == "POST" and request.url.path == "/v1/responses"
        body = json.loads(request.content)
        assert body["stream"] and body["tool_choice"]["name"] == "run_backtest"
        return httpx.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=chunks()
        )

    # The HTTP transport is replaced completely. No credential, environment or keychain access.
    connection = Connection(
        kind="openai",
        endpoint="https://api.openai.com/v1",
        model=model,
        key=uuid4().hex,
    )
    tool = {
        "name": "run_backtest",
        "description": "Choose a variant.",
        "parameters": Backtest.model_json_schema(),
    }
    book = Mock()
    book.reserve.return_value = "local-call"
    result = asyncio.run(
        call(
            connection,
            model,
            "Choose a variant.",
            {},
            tool,
            book,
            transport=httpx.MockTransport(respond),
        )
    )
    assert Backtest.model_validate(result).variant == answer["variant"]
    book.close.assert_called_once_with("local-call", "billed", usage, "")
    book.record_response.assert_called_once_with("local-call", event)


def test_export_only_projects_public_fields(tmp_path):
    # This local sample exercises the projection while the recorded test below
    # replays the actual provider's selected variant and reported usage.
    db_path = tmp_path / "lab.sqlite"
    sample = recording("gpt-5.4-mini", 1, 101, 5, 62)
    event = json.loads(json.dumps(sample["event"]))
    event["response"]["metadata"] = {"unused": "private metadata"}
    event["response"]["output"][0]["arguments"] = json.dumps(
        {"variant": 1, "rationale": "private notes"}
    )
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("CREATE TABLE research_runs(id TEXT, models TEXT, sample INTEGER)")
        db.execute(
            "CREATE TABLE research_trace(seq INTEGER, run TEXT, kind TEXT, detail TEXT)"
        )
        db.execute(
            "INSERT INTO research_runs VALUES ('one', ?, 1)",
            (json.dumps({"branch": sample["model"]}),),
        )
        db.execute(
            "INSERT INTO research_trace VALUES (1, 'one', 'request', 'private prompt')"
        )
        db.execute(
            "INSERT INTO research_trace VALUES (2, 'one', 'provider_response', ?)",
            (json.dumps(event),),
        )
    public = export_recording(db_path, "one")
    assert public == sample
    replay(public)


def test_recorded_openai_response():
    replay(json.loads(CASSETTE.read_bytes()))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Pass the local lab.sqlite path and the research run UUID.")
    try:
        captured = export_recording(Path(sys.argv[1]), str(UUID(sys.argv[2])))
        CASSETTE.parent.mkdir(parents=True, exist_ok=True)
        CASSETTE.write_text(json.dumps(captured, indent=2) + "\n")
    except (KeyError, ValueError, OSError, sqlite3.Error):
        sys.exit("Could not export a valid sample response from the selected database.")
    print("Wrote an allowlisted offline response fixture.")


def test_redaction_preserves_scientific_language_without_preserving_credentials():
    from sift_engine.responses import clean

    token = "sk-" + uuid4().hex
    assert clean({"measure": "risk-adjusted return", "accidental": token}) == {
        "measure": "risk-adjusted return",
        "accidental": "[redacted]",
    }
    assert clean("embedded" + token, token) == "embedded[redacted]"
