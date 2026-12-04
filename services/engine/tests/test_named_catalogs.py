import asyncio
import json

import pytest

from sift_engine import research_sources as sources
from sift_engine.public_fetch import Payload, SourceError


def get(project, item):
    return asyncio.run(sources.acquire(project, item, approved=True))


def test_specific_catalog_choices_survive_a_leads_shortened_search():
    assert [
        r["backend"] for r in sources.search_requests("dataset", "trees on data.gov")
    ] == ["data.gov"]
    assert sources.search_request("dataset", "Kaggle penguins")["fetch_url"].endswith(
        "search=penguins&page=1"
    )
    named = sources.search_requests(
        "dataset", "penguins", question="Check Kaggle and Data.gov for penguins"
    )
    assert [r["backend"] for r in named] == ["kaggle", "data.gov"]
    assert all(r["fetch_url"].startswith("https://") for r in named)
    assert [
        r["backend"] for r in sources.search_requests("dataset", "life expectancy")
    ] == ["world-bank", "civic-catalog", "hugging-face"]


def test_kaggle_fetches_public_catalog_facts_and_no_observations(tmp_path, monkeypatch):
    req = sources.search_request("dataset", "penguins on Kaggle")
    rec = {
        "ref": "owner/penguins",
        "title": "Penguins",
        "isPrivate": False,
        "ownerName": "Publisher",
        "licenseName": "CC0",
        "currentVersionNumber": 2,
    }
    candidates = [rec, {**rec, "isPrivate": True, "ref": "private/project"}]
    calls = []

    def transport(url):
        calls.append(url)
        body = candidates if url == req["fetch_url"] else rec
        return Payload(json.dumps(body).encode(), "application/json")

    monkeypatch.setattr(sources, "get_public", transport)
    found = asyncio.run(sources.search(tmp_path, req, approved=True))
    assert len(found) == 1 and found[0]["metadata_only"] is True
    result = get(tmp_path, found[0])
    assert result["license"] == "CC0" and result["quality"]["metadata_only"]
    assert result["filename"].endswith(
        ".txt"
    ) and "No observed dataset rows" in sources.source_excerpt(tmp_path, result)
    assert calls == [
        req["fetch_url"],
        "https://api.kaggle.com/v1/datasets/view/owner/penguins",
    ]
    with pytest.raises(SourceError, match="identity"):
        sources._artifact(
            found[0],
            Payload(
                json.dumps({**rec, "ref": "other/name"}).encode(), "application/json"
            ),
        )


def test_public_data_gov_lookup_registers_csv_as_separate_approved_read(
    tmp_path, monkeypatch
):
    req = sources.search_request("dataset", "Data.gov trees")
    search_html = b"""<li class="organization-datasets__item"><h2><a href="/dataset/tree-canopy">Tree canopy</a></h2>
    <ul><li><a href="/organization/municipality">City</a></li></ul><p class="usa-collection__description">Tree cover.</p></li>"""
    endpoint = "https://data.example.org/trees.csv"
    meta = {
        "@type": "Dataset",
        "name": "Tree canopy",
        "description": "A municipal inventory.",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "distribution": [
            {"contentUrl": endpoint, "encodingFormat": "text/csv"},
            {
                "contentUrl": "https://localhost/private.csv",
                "encodingFormat": "text/csv",
            },
            {
                "contentUrl": "https://data.example.org/trees.zip",
                "encodingFormat": "application/zip",
            },
        ],
    }
    record_url = "https://catalog.data.gov/dataset/tree-canopy"
    detail = (
        '<meta property="og:url" content="'
        + record_url
        + '"><script type="application/ld+json">'
        + json.dumps(meta)
        + "</script>"
    ).encode()
    urls = {
        req["url"]: Payload(search_html, "text/html"),
        record_url: Payload(detail, "text/html"),
        endpoint: Payload(b"name,count\noak,4\n", "text/csv"),
    }
    calls = []

    def transport(url):
        calls.append(url)
        return urls[url]

    monkeypatch.setattr(sources, "get_public", transport)
    candidate = asyncio.run(sources.search(tmp_path, req, approved=True))[0]
    metadata = get(tmp_path, candidate)
    assert (
        metadata["license"] == meta["license"] and metadata["quality"]["metadata_only"]
    )
    assert calls == [req["url"], record_url]
    data = metadata["distributions"]
    assert (
        len(data) == 1
        and data[0]["fetch_url"] == endpoint
        and data[0]["status"] == "proposed"
    )
    with pytest.raises(SourceError, match="Approve"):
        asyncio.run(sources.acquire(tmp_path, data[0], approved=False))
    acquired = get(tmp_path, data[0])
    assert calls[-1] == endpoint and acquired["quality"]["rows"] == 1
    assert (
        acquired["parent_source"] == metadata["id"]
        and acquired["license"] == meta["license"]
    )
    with pytest.raises(SourceError, match="identity"):
        sources._artifact(
            candidate,
            Payload(
                detail.replace(b"/dataset/tree-canopy", b"/dataset/another"),
                "text/html",
            ),
        )
