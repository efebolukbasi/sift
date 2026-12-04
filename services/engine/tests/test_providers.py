import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from sift_engine.api import app
from sift_engine.providers import Connection, complete


@pytest.mark.parametrize(
    ("kind", "suffix", "reply"),
    [
        (
            "compatible",
            "/chat/completions",
            {"choices": [{"message": {"content": "OK"}}]},
        ),
        ("anthropic", "/messages", {"content": [{"type": "text", "text": "OK"}]}),
        (
            "gemini",
            "/models/local:generateContent",
            {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]},
        ),
    ],
)
def test_completion_transports(monkeypatch, kind, suffix, reply):
    def respond(request):
        assert request.url.path.endswith(suffix)
        assert request.method == "POST"
        return httpx.Response(200, json=reply)

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(respond), **kw),
    )
    connection = Connection(kind=kind, model="local", endpoint="https://example.org")
    assert asyncio.run(complete(connection, "Reply briefly.", "Ready?", 24))[0] == "OK"


def test_refuses_untrusted_connections():
    with pytest.raises(ValidationError):
        Connection(kind="compatible", endpoint="http://example.org", model="local")
    with TestClient(app) as client:
        assert client.post("/providers/test", json={}).status_code == 401
