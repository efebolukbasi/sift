import asyncio
import json
from unittest.mock import Mock

import httpx
import pytest

from sift_engine.providers import Connection, ProviderError
from sift_engine.responses import Usage, call, local

SCHEMA = {
    "type": "object",
    "properties": {"plan": {"type": "string"}},
    "required": ["plan"],
    "additionalProperties": False,
}


def test_real_transport_contract():
    connection = Connection(
        kind="compatible", endpoint="http://127.0.0.1:8080/v1", model="local-test"
    )
    book = Mock()

    def stream(request):
        body = json.loads(request.content)
        assert request.url == "http://127.0.0.1:8080/v1/chat/completions"
        assert "Authorization" not in request.headers
        assert body["response_format"]["json_schema"]["schema"] == SCHEMA
        assert body["stream"] and body["model"] == connection.model
        events = [
            {"choices": [{"delta": {"content": '{"plan":'}}]},
            {
                "choices": [
                    {"delta": {"content": '"inspect table"}'}, "finish_reason": "stop"}
                ]
            },
            {"choices": [], "usage": {"prompt_tokens": 24, "completion_tokens": 8}},
        ]
        wire = (
            "".join("data: " + json.dumps(e) + "\n\n" for e in events)
            + "data: [DONE]\n\n"
        )
        return httpx.Response(200, text=wire)

    result = asyncio.run(
        call(
            connection,
            connection.model,
            "Plan a study.",
            {"question": "How large is the table?"},
            {"name": "plan", "parameters": SCHEMA},
            book,
            transport=httpx.MockTransport(stream),
        )
    )
    assert result == {"plan": "inspect table"}
    assert book.reserve.call_args.args[1] == 0
    assert book.close.call_args.args[1:3] == ("local", Usage(24, 0, 8))
    assert book.streaming.call_count == 2


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://example.org/v1",
        "https://127.0.0.1.example.org/v1",
        "https://api.openai.com/v1",
    ],
)
def test_remote_hosts_never_receive_local_rate(endpoint):
    assert not local(Connection(kind="compatible", endpoint=endpoint, model="m"))


def test_interrupted_stream_cannot_complete_action():
    connection = Connection(
        kind="compatible", endpoint="http://localhost:8080/v1", model="local-test"
    )
    book = Mock()
    with pytest.raises(ProviderError, match="stopped before"):
        asyncio.run(
            call(
                connection,
                connection.model,
                "test",
                {},
                {"name": "plan", "parameters": SCHEMA},
                book,
                transport=httpx.MockTransport(
                    lambda _: httpx.Response(200, text="data: [DONE]\n\n")
                ),
            )
        )
    assert book.close.call_args.args[1] == "rejected"
    book.record_response.assert_not_called()
