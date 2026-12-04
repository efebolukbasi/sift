import asyncio
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from sift_engine import paper
from sift_engine.lab import Lab
from sift_engine.security import SESSION


def public_market():
    return {
        "active": True,
        "closed": False,
        "acceptingOrders": True,
        "enableOrderBook": True,
        "question": "Research fixture",
        "slug": "research-fixture",
        "outcomes": '["No","Yes"]',
        "clobTokenIds": '["12","34"]',
        "feesEnabled": True,
        "feeSchedule": {"exponent": 1, "rate": 0.02},
    }


def public_book():
    return {
        "asset_id": "34",
        "timestamp": str(int(paper.now().timestamp() * 1000)),
        "hash": "a" * 40,
        "min_order_size": "5",
        "asks": [{"price": "0.6", "size": "5"}, {"price": "0.5", "size": "2"}],
        "bids": [{"price": "0.45", "size": "15"}],
    }


def transport(book, calls):
    def respond(req):
        assert req.method == "GET"
        assert "Authorization" not in req.headers and "Cookie" not in req.headers
        calls.append((req.url.host, req.url.path))
        if req.url.host == "gamma-api.polymarket.com":
            assert req.url.path in {"/markets", "/markets/slug/research-fixture"}
            return httpx.Response(
                200,
                json=[public_market()]
                if req.url.path == "/markets"
                else public_market(),
            )
        assert req.url.host == "clob.polymarket.com" and req.url.path == "/book"
        assert dict(req.url.params) == {"token_id": "34"}
        return httpx.Response(200, json=book)

    return httpx.MockTransport(respond)


def test_paper_round_trip_atomicity_and_persistence(monkeypatch, tmp_path):
    async def run():
        calls = []
        book = public_book()
        read = paper.fetch_quote

        async def quote(slug):
            return await read(slug, transport(book, calls))

        monkeypatch.setattr(paper, "fetch_quote", quote)
        lab = Lab(tmp_path)
        monkeypatch.setattr(paper, "workspace", lambda: lab)
        pid = uuid4()
        lab.project(pid, SimpleNamespace(name="Paper test", question="Test depth."))
        app = FastAPI()
        app.include_router(paper.router)
        base = f"/projects/{pid}/paper"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            assert (await client.get(base)).status_code == 401
            client.headers.update({"Authorization": "Bearer " + SESSION})

            async def send(action, **kwargs):
                return await client.post(base, json={"action": action, **kwargs})

            assert (await client.get(base)).json() == {
                "enabled": False,
                "cash": 1000,
                "positions": [],
                "quote": None,
                "fills": [],
            }
            assert (await send("quote")).status_code == 409
            assert (await send("enable")).json()["enabled"]
            assert (
                await send("quote", market="https://example.org")
            ).status_code == 422
            assert calls == []
            initial = (await send("quote")).json()["quote"]
            assert (initial["bid"], initial["ask"], initial["ask_size"]) == (
                0.45,
                0.5,
                7,
            )
            assert (
                await send("buy", quote_id=initial["id"], quantity=1)
            ).status_code == 409
            assert (
                await send("buy", quote_id=initial["id"], quantity=8)
            ).status_code == 409
            assert (
                await send("sell", quote_id=initial["id"], quantity=5)
            ).status_code == 409
            snap = (await send("buy", quote_id=initial["id"], quantity=5)).json()
            # Two at 0.5, then three at 0.6. Fee is computed at each fill price.
            assert snap["cash"] == 997.1756
            assert (
                snap["fills"][0]["price"] == 0.56 and snap["fills"][0]["fee"] == 0.0244
            )
            assert snap["positions"] == [{"market": "research-fixture", "quantity": 5}]
            assert (
                await send("buy", quote_id=initial["id"], quantity=5)
            ).status_code == 409
            assert len(calls) == 2
            reused = (await send("quote", market="research-fixture")).json()["quote"]
            assert reused["used"]
            assert (
                await send("buy", quote_id=reused["id"], quantity=5)
            ).status_code == 409
            book["hash"] = "b" * 40
            fresh = (await send("quote", market="research-fixture")).json()["quote"]
            assert (
                await send("sell", quote_id=initial["id"], quantity=5)
            ).status_code == 409
            sold = (await send("sell", quote_id=fresh["id"], quantity=5)).json()
            assert sold["quote"]["used"] and sold["positions"] == []
            assert sold["cash"] == 999.40085 and len(sold["fills"]) == 2
            assert (await send("disable")).json()["quote"] is None
            await lab.close()
            lab = Lab(tmp_path)
            restored = (await client.get(base)).json()
            assert not restored["enabled"] and restored["cash"] == sold["cash"]
            assert restored["fills"] == sold["fills"]
            assert len(calls) == 6
        await lab.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    "change", ["stale", "crossed", "incorrect_asset", "nan", "empty"]
)
def test_rejects_unusable_live_book(change):
    book = public_book()
    if change == "stale":
        book["timestamp"] = str(
            int((paper.now() - timedelta(minutes=1)).timestamp() * 1000)
        )
    elif change == "crossed":
        book["bids"][0]["price"] = "0.9"
    elif change == "incorrect_asset":
        book["asset_id"] = "12"
    elif change == "nan":
        book["asks"][0]["size"] = "NaN"
    else:
        book.update(bids=[], asks=[])
    with pytest.raises(HTTPException) as error:
        asyncio.run(paper.fetch_quote("research-fixture", transport(book, [])))
    assert error.value.status_code in (409, 502)


def test_disable_supersedes_pending_quote(monkeypatch, tmp_path):
    async def run():
        lab = Lab(tmp_path)
        monkeypatch.setattr(paper, "workspace", lambda: lab)
        pid = uuid4()
        lab.project(pid, SimpleNamespace(name="Race", question="Test."))
        slow = asyncio.Event()
        started = asyncio.Event()
        read = paper.fetch_quote

        async def delayed(slug):
            started.set()
            await slow.wait()
            return await read(slug, transport(public_book(), []))

        monkeypatch.setattr(paper, "fetch_quote", delayed)

        async def act(action):
            return await paper.paper_action(pid, paper.PaperAction(action=action))

        await act("enable")
        job = asyncio.create_task(act("quote"))
        await started.wait()
        await act("disable")
        slow.set()
        with pytest.raises(HTTPException) as refused:
            await job
        assert refused.value.status_code == 409
        assert (await paper.paper_state(pid))["quote"] is None
        await lab.close()

    asyncio.run(run())


def test_local_expiry_cash_and_position_limits(monkeypatch, tmp_path):
    async def run():
        lab = Lab(tmp_path)
        monkeypatch.setattr(paper, "workspace", lambda: lab)
        pid = uuid4()
        lab.project(
            pid,
            SimpleNamespace(name="Limits", question="Inspect hypothetical exposure."),
        )
        moment = paper.now()
        monkeypatch.setattr(paper, "now", lambda: moment)
        quote = await paper.fetch_quote(
            "research-fixture", transport(public_book(), [])
        )
        serial = 0

        async def deep_book(slug):
            nonlocal serial
            serial += 1
            return {
                **quote,
                "market": slug,
                "id": str(uuid4()),
                "observed_at": moment.isoformat(),
                "expires_at": (moment + paper.TTL).isoformat(),
                "hash": f"{serial:040x}",
                "asks": [["0.9", "2000"]],
            }

        monkeypatch.setattr(paper, "fetch_quote", deep_book)

        async def act(action, **data):
            return await paper.paper_action(
                pid, paper.PaperAction(action=action, **data)
            )

        await act("enable")
        stale = (await act("quote", market="alpha"))["quote"]
        moment += timedelta(minutes=1)
        with pytest.raises(HTTPException, match="expired"):
            await act("buy", quote_id=stale["id"], quantity=5)
        fresh = (await act("quote", market="alpha"))["quote"]
        await act("buy", quote_id=fresh["id"], quantity=1000)
        next_book = (await act("quote", market="alpha"))["quote"]
        with pytest.raises(HTTPException, match="position limit"):
            await act("buy", quote_id=next_book["id"], quantity=5)
        other_book = (await act("quote", market="beta"))["quote"]
        with pytest.raises(HTTPException, match="cash balance"):
            await act("buy", quote_id=other_book["id"], quantity=500)
        snapshot = await paper.paper_state(pid)
        assert len(snapshot["fills"]) == 1 and snapshot["cash"] >= 0
        other = uuid4()
        lab.project(
            other, SimpleNamespace(name="Other project", question="Inspect isolation.")
        )
        isolated = await paper.paper_state(other)
        assert (
            isolated["enabled"] is False
            and isolated["positions"] == []
            and isolated["cash"] == 1000
        )
        await lab.close()

    asyncio.run(run())
