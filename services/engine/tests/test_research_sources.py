import asyncio
import json
import socket
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from sift_engine import public_fetch, research_sources as sources, source_catalogs
from sift_engine.api import app
from sift_engine.public_fetch import Payload, SourceError
from sift_engine.security import SESSION


@pytest.mark.parametrize(
    "value",
    [
        "http://example.com/file.csv",
        "https://localhost/d",
        "https://127.0.0.1/d",
        "https://service.local/path",
        "https://example.com:9000/path",
        "https://a:b@example.com/data.csv",
        "https://example.com/file?access_token=private",
        "https://example.com/%0dfoo",
        "file:///local",
        "https://example.com/file#frag",
    ],
)
def test_url_validation_happens_without_public_io(tmp_path, monkeypatch, value):
    monkeypatch.setattr(
        sources, "get_public", lambda url: pytest.fail("Unexpected network call")
    )
    with pytest.raises(SourceError):
        sources.register_attachment(tmp_path, value)
    assert not sources.list_sources(tmp_path)


def test_network_policy_rejects_mixed_dns_answers_without_connecting(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [
            (2, 1, 6, "", ("93.184.216.34", 443)),
            (2, 1, 6, "", ("10.20.30.40", 443)),
        ],
    )
    monkeypatch.setattr(
        socket, "socket", lambda *a, **k: pytest.fail("Unexpected connection")
    )
    with pytest.raises(SourceError, match="nonpublic"):
        public_fetch.get_public("https://example.com/approved.csv")
    for ip in (
        "127.0.0.2",
        "169.254.169.254",
        "::1",
        "::ffff:127.0.0.2",
        "ff02::1",
        "64:ff9b::7f00:1",
    ):
        assert not public_fetch.public_ip(ip)


def test_pinned_public_dns_and_redirect_rejection(monkeypatch):
    lookups, connections, tls, requests = [], [], [], []

    class Sock:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def connect(self, addr):
            connections.append(addr)

        def settimeout(self, t):
            pass

    class FakeHTTPS:
        def __init__(self, *args):
            pass

        def request(self, method, target, headers):
            requests.append((method, target, headers))

        def getresponse(self):
            return SimpleNamespace(status=302)

        def close(self):
            pass

    def resolve(*args, **kwargs):
        lookups.append(args)
        return [(2, 1, 6, "", ("93.184.216.34", 443))]

    def wrap(raw, server_hostname):
        tls.append(server_hostname)
        return raw

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "socket", lambda *args: Sock())
    monkeypatch.setattr(
        public_fetch.ssl,
        "create_default_context",
        lambda: SimpleNamespace(wrap_socket=wrap),
    )
    monkeypatch.setattr(public_fetch.http.client, "HTTPSConnection", FakeHTTPS)
    with pytest.raises(SourceError, match="redirects"):
        public_fetch.get_public("https://example.com/data?q=sample")
    assert len(lookups) == 1 and connections == [("93.184.216.34", 443)]
    assert tls == ["example.com"] and requests[0][:2] == ("GET", "/data?q=sample")
    assert set(requests[0][2]) == {"Accept", "Accept-Encoding", "User-Agent"}


def test_consent_integrity_and_restart_cache(tmp_path, monkeypatch):
    calls = []
    query = sources.search_request("dataset", "SP.DYN.LE00.IN")
    assert query["backend"] == "world-bank"
    indicators = [
        {},
        [
            {
                "id": "SP.DYN.LE00.IN",
                "name": "Life expectancy at birth, total (years)",
                "sourceNote": "Population statistic",
            }
        ],
    ]
    values = [
        {"pages": 1, "lastupdated": "2024"},
        [
            {
                "countryiso3code": "BRA",
                "country": {"value": "Brazil"},
                "date": "2022",
                "indicator": {"id": "SP.DYN.LE00.IN"},
                "value": None,
            }
        ],
    ]

    def download(url):
        calls.append(url)
        return Payload(
            json.dumps(indicators if url == query["url"] else values).encode(),
            "application/json",
        )

    monkeypatch.setattr(sources, "get_public", download)
    with pytest.raises(SourceError, match="Approve"):
        asyncio.run(sources.search(tmp_path, query, approved=False))
    with pytest.raises(SourceError, match="changed"):
        asyncio.run(
            sources.search(
                tmp_path,
                {**query, "fetch_url": "https://another.example/download"},
                approved=True,
            )
        )
    record = asyncio.run(sources.search(tmp_path, query, approved=True))[0]
    assert record["status"] == "proposed" and record["catalog"] == "world-bank"
    with pytest.raises(SourceError, match="changed"):
        asyncio.run(
            sources.acquire(
                tmp_path,
                {**record, "fetch_url": "https://another.example/download"},
                approved=True,
            )
        )
    with pytest.raises(SourceError, match="Approve"):
        asyncio.run(sources.acquire(tmp_path, record, approved=False))
    acquired = asyncio.run(sources.acquire(tmp_path, record, approved=True))
    assert calls == [query["url"], record["fetch_url"]]
    assert acquired["quality"] == {
        "rows": 1,
        "missing_values": 1,
        "coverage": "2010–2024; includes aggregates and missing observations",
        "as_of": "2024",
    }
    assert "BRA,Brazil,2022" in sources.source_excerpt(tmp_path, acquired)
    assert acquired["raw_sha256"] != acquired["sha256"]
    monkeypatch.setattr(
        sources, "get_public", lambda url: pytest.fail("Expected cache hit")
    )
    assert asyncio.run(sources.search(tmp_path, query, approved=True)) == [acquired]
    assert asyncio.run(sources.acquire(tmp_path, record, approved=True)) == acquired
    assert sources.list_sources(tmp_path) == [acquired]
    (tmp_path / acquired["path"]).write_bytes(b"changed")
    with pytest.raises(SourceError, match="checksum"):
        sources.source_excerpt(tmp_path, acquired)


def test_open_paper_verifies_identity_and_reuse_terms(tmp_path, monkeypatch):
    query = sources.search_request("paper", "thermal comfort")
    result = {
        "resultList": {
            "result": [
                {"title": "A field study", "pmcid": "PMC123", "license": "cc by"},
                {"title": "Unavailable", "pmcid": "PMC456", "license": "cc by-nc-nd"},
            ]
        }
    }
    xml = b"""<article><front><article-meta><article-id pub-id-type="pmc">123</article-id>
        <title-group><article-title>A field study</article-title></title-group>
        <abstract><sec><title>Results</title><p>Authors investigated shade.</p></sec></abstract>
        <permissions><license><ext-link>https://creativecommons.org/licenses/by/4.0/</ext-link></license></permissions>
        </article-meta></front><body><sec><p>Field observations varied by site.</p></sec></body></article>"""
    monkeypatch.setattr(
        sources,
        "get_public",
        lambda u: Payload(json.dumps(result).encode(), "application/json")
        if u == query["url"]
        else Payload(xml, "application/xml"),
    )
    found = asyncio.run(sources.search(tmp_path, query, approved=True))
    assert len(found) == 1
    record = asyncio.run(sources.acquire(tmp_path, found[0], approved=True))
    assert record["quality"]["paragraphs"] == 1
    assert (
        "Results\n\nAuthors investigated shade."
        in (tmp_path / record["path"]).read_text()
    )
    assert "Field observations" in sources.source_excerpt(tmp_path, record)
    with pytest.raises(SourceError, match="reuse license"):
        sources._artifact(
            found[0],
            Payload(
                xml.replace(b"licenses/by/4", b"licenses/by-nc/4"), "application/xml"
            ),
        )


def test_hub_limits_samples_and_news_is_an_independent_search():
    options = sources.search_requests("dataset", "penguins")
    assert len(options) == 3 and options[0]["backend"] == "hugging-face"
    dataset = {
        "id": "source/penguins",
        "author": "source",
        "cardData": {"license": "cc0-1.0"},
        "tags": ["format:csv"],
        "private": False,
        "gated": False,
    }
    ad = source_catalogs.BACKENDS["hugging-face"]
    record = ad.parse(
        [
            dataset,
            {**dataset, "private": True},
            {**dataset, "cardData": {"license": "unknown"}},
        ],
        "penguins",
    )
    assert len(record) == 1
    body = {
        "dataset": dataset["id"],
        "config": "default",
        "split": "train",
        "features": [{"name": "species"}],
        "rows": [{"row": {"species": "Adelie"}, "truncated_cells": []}],
    }
    output, _, _, quality = sources._artifact(
        record[0], Payload(json.dumps(body).encode(), "application/json")
    )
    assert (
        b"Adelie" in output
        and quality["rows"] == 1
        and "non-random" in quality["coverage"]
    )
    assert {r["backend"] for r in sources.search_requests("web", "urban heat")} == {
        "gdelt",
        "wikipedia",
    }


def test_url_and_folder_attachment_entry_points(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        sources, "get_public", lambda _: pytest.fail("Registration should be offline")
    )
    pid = str(uuid4())
    base = "/projects/" + pid
    headers = {"Authorization": "Bearer " + SESSION}
    with TestClient(app) as api:
        api.post(
            "/projects",
            headers=headers,
            json={"id": pid, "name": "Materials", "question": "How does density vary?"},
        ).raise_for_status()
        target = base + "/sources"
        assert (
            api.post(target, json={"url": "https://example.com/data.csv"}).status_code
            == 401
        )
        record = api.post(
            target, json={"url": "https://example.com/data.csv"}, headers=headers
        ).json()
        assert record["status"] == "proposed" and record["origin"] == "attachment"
        assert api.get(base, headers=headers).json()["sources"] == [record]
        assert api.get(target, headers=headers).json() == {"sources": [record]}
        octets = dict(headers, **{"Content-Type": "application/octet-stream"})
        assert (
            api.post(
                base + "/inputs",
                headers=octets,
                params={"name": "sample/x.bin"},
                content=bytes([128, 255]),
            ).status_code
            == 200
        )
        assert (
            api.post(
                base + "/inputs",
                headers=octets,
                params={"name": "data/.env"},
                content=b"x",
            ).status_code
            == 400
        )
        (tmp_path / "projects" / pid / "files" / "linked").symlink_to(
            tmp_path, target_is_directory=True
        )
        assert (
            api.post(
                base + "/inputs",
                headers=octets,
                params={"name": "linked/anything.bin"},
                content=b"x",
            ).status_code
            == 400
        )
