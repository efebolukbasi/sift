"""Per-project simulated fills against a public YES order-book snapshot."""

import json
import math
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from typing import Literal
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from sift_engine.projects import workspace
from sift_engine.security import authorized

router = APIRouter(dependencies=[Depends(authorized)])
GAMMA = "https://gamma-api.polymarket.com/markets"
BOOK = "https://clob.polymarket.com/book"
SLUG = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
MICROS = 1_000_000
OPENING_CASH = 1_000 * MICROS
TTL = timedelta(seconds=30)
MAX_POSITION = 1000


class PaperAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["enable", "disable", "quote", "buy", "sell"]
    market: str | None = Field(default=None, min_length=1, max_length=255, pattern=SLUG)
    quantity: int | None = Field(default=None, strict=True, ge=1, le=MAX_POSITION)
    quote_id: UUID | None = None


def now():
    return datetime.now(timezone.utc)


def _account(db, project):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS paper_accounts (
            project TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
            version INTEGER NOT NULL DEFAULT 0, quote TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS paper_fills (
            id TEXT PRIMARY KEY, project TEXT NOT NULL, market TEXT NOT NULL, side TEXT NOT NULL,
            quantity INTEGER NOT NULL, notional INTEGER NOT NULL, fee INTEGER NOT NULL, at TEXT NOT NULL,
            book_hash TEXT NOT NULL, observed_at TEXT NOT NULL, UNIQUE(project,market,book_hash))""")
        db.execute(
            "INSERT OR IGNORE INTO paper_accounts(project) VALUES(?)", (project,)
        )
    return db.execute(
        "SELECT * FROM paper_accounts WHERE project=?", (project,)
    ).fetchone()


def _cash(db, project):
    spent = db.execute(
        """SELECT COALESCE(SUM(CASE side WHEN 'buy' THEN -notional ELSE notional END - fee),0)
                           FROM paper_fills WHERE project=?""",
        (project,),
    ).fetchone()[0]
    return OPENING_CASH + spent


def _snapshot(db, project):
    record = db.execute(
        "SELECT enabled,quote FROM paper_accounts WHERE project=?", (project,)
    ).fetchone()
    quote = json.loads(record["quote"]) if record["quote"] else None
    if quote:
        quote = {
            k: v for k, v in quote.items() if k not in {"bids", "asks", "rate", "hash"}
        }
    fills = db.execute(
        "SELECT * FROM paper_fills WHERE project=? ORDER BY rowid DESC LIMIT 100",
        (project,),
    )
    positions = db.execute(
        """SELECT market, held AS quantity FROM (
               SELECT market, SUM(CASE side WHEN 'buy' THEN quantity ELSE -quantity END) AS held
               FROM paper_fills WHERE project=? GROUP BY market
           ) WHERE held>0 ORDER BY market""",
        (project,),
    )
    return {
        "enabled": bool(record["enabled"]),
        "cash": _cash(db, project) / MICROS,
        "positions": [dict(p) for p in positions],
        "quote": quote,
        "fills": [
            {
                "id": f["id"],
                "market": f["market"],
                "side": f["side"],
                "quantity": f["quantity"],
                "price": f["notional"] / (MICROS * f["quantity"]),
                "fee": f["fee"] / MICROS,
                "at": f["at"],
            }
            for f in fills
        ],
    }


async def _read(client, url, params=None):
    # The book and metadata endpoints are fixed in this module. No secret or
    # desktop session header belongs on these GETs, including on redirects.
    async with client.stream(
        "GET",
        url,
        params=params,
        headers={"Accept": "application/json", "Cache-Control": "no-cache"},
    ) as response:
        if response.status_code != 200:
            raise HTTPException(
                502, f"The public quote source returned HTTP {response.status_code}."
            )
        body = bytearray()
        async for block in response.aiter_bytes():
            body.extend(block)
            if len(body) > 2_000_000:
                raise HTTPException(
                    502, "Public quote response exceeded the size limit."
                )
    return json.loads(body)


def _market(item):
    if not (
        item.get("active") is True
        and item.get("closed") is False
        and item.get("acceptingOrders") is True
        and item.get("enableOrderBook") is True
    ):
        return None
    outcomes = (
        json.loads(item["outcomes"])
        if isinstance(item["outcomes"], str)
        else item["outcomes"]
    )
    if (
        not isinstance(outcomes, list)
        or len(outcomes) != 2
        or set(outcomes) != {"Yes", "No"}
    ):
        return None
    tokens = (
        json.loads(item["clobTokenIds"])
        if isinstance(item["clobTokenIds"], str)
        else item["clobTokenIds"]
    )
    token = tokens[outcomes.index("Yes")]
    if (
        len(tokens) != 2
        or not re.fullmatch(r"[0-9]{1,80}", token)
        or not re.fullmatch(SLUG, item["slug"])
    ):
        raise ValueError("invalid source metadata")
    if item.get("feesEnabled") is False:
        rate = Decimal(0)
    else:
        schedule = item.get("feeSchedule") or {}
        if schedule.get("exponent") != 1:
            return None
        rate = Decimal(str(schedule["rate"]))
    if not rate.is_finite() or not 0 <= rate <= 1:
        raise ValueError("invalid fee")
    return token, rate


def _levels(raw, descending):
    levels = {}
    for entry in raw:
        price, size = Decimal(str(entry["price"])), Decimal(str(entry["size"]))
        if (
            not price.is_finite()
            or not size.is_finite()
            or not 0 < price < 1
            or not 0 <= size <= 10**12
        ):
            raise ValueError("invalid order book")
        if size:
            levels[price] = levels.get(price, Decimal(0)) + size
    return [[str(p), str(q)] for p, q in sorted(levels.items(), reverse=descending)[:5]]


def _depth(levels):
    return int(
        sum((Decimal(q) for _, q in levels), Decimal(0)).to_integral_value(
            rounding=ROUND_FLOOR
        )
    )


async def fetch_quote(slug=None, transport=None):
    try:
        async with httpx.AsyncClient(
            timeout=12, trust_env=False, follow_redirects=False, transport=transport
        ) as client:
            if slug:
                items = [await _read(client, GAMMA + "/slug/" + slug)]
            else:
                items = await _read(
                    client,
                    GAMMA,
                    {
                        "active": "true",
                        "closed": "false",
                        "limit": 16,
                        "order": "volume24hr",
                        "ascending": "false",
                    },
                )
            for item in items:
                pair = _market(item)
                if pair and (not slug or slug == item["slug"]):
                    token, rate = pair
                    break
            else:
                raise HTTPException(
                    404,
                    "No open binary YES/NO market with a supported fee schedule was found.",
                )
            book = await _read(client, BOOK, {"token_id": token})
        if book["asset_id"] != token or not re.fullmatch(
            r"[0-9a-fA-F]{16,128}", book["hash"]
        ):
            raise ValueError("unverified book")
        bids, asks = _levels(book["bids"], True), _levels(book["asks"], False)
        if not (bids or asks):
            raise HTTPException(409, "The market has no displayed liquidity.")
        bid = float(bids[0][0]) if bids else None
        ask = float(asks[0][0]) if asks else None
        if bid is not None and ask is not None and bid >= ask:
            raise HTTPException(
                409, "The public book is crossed. Request a fresh quote."
            )
        observed = datetime.fromtimestamp(
            int(book["timestamp"]) / 1000, tz=timezone.utc
        )
        received = now()
        expires = min(received, observed) + TTL
        if expires <= received or observed > received + timedelta(seconds=5):
            raise HTTPException(
                409, "The source quotation is stale or has an invalid timestamp."
            )
        minimum = Decimal(str(book["min_order_size"]))
        if not minimum.is_finite() or not 0 < minimum <= MAX_POSITION:
            raise HTTPException(
                409, "The source minimum exceeds the paper position limit."
            )
        return {
            "id": str(uuid4()),
            "market": item["slug"],
            "title": str(item["question"])[:360],
            "bid": bid,
            "ask": ask,
            "bid_size": _depth(bids),
            "ask_size": _depth(asks),
            "observed_at": observed.isoformat(),
            "expires_at": expires.isoformat(),
            "min_quantity": math.ceil(minimum),
            "used": False,
            "bids": bids,
            "asks": asks,
            "rate": str(rate),
            "hash": book["hash"],
        }
    except (
        httpx.HTTPError,
        ValueError,
        OverflowError,
        OSError,
        TypeError,
        KeyError,
        IndexError,
        InvalidOperation,
    ):
        raise HTTPException(
            502, "The public price source could not supply a valid order book."
        ) from None


def _execute(db, project, action):
    if action.quantity is None or not action.quote_id:
        raise HTTPException(
            422, "Select a displayed quote and enter a whole number of shares."
        )
    record = db.execute(
        "SELECT quote FROM paper_accounts WHERE project=? AND enabled=1", (project,)
    ).fetchone()
    quote = json.loads(record[0]) if record and record[0] else None
    if (
        not quote
        or quote["id"] != str(action.quote_id)
        or (action.market and quote["market"] != action.market)
    ):
        raise HTTPException(409, "The selected quote changed. Request a new one.")
    if quote["used"] or now() >= datetime.fromisoformat(quote["expires_at"]):
        raise HTTPException(
            409, "This quote has expired or was used. Request a new one."
        )
    if action.quantity < quote["min_quantity"]:
        raise HTTPException(409, "The requested quantity is below the source minimum.")
    market = quote["market"]
    held = db.execute(
        """SELECT COALESCE(SUM(CASE side WHEN 'buy' THEN quantity ELSE -quantity END),0)
                       FROM paper_fills WHERE project=? AND market=?""",
        (project, market),
    ).fetchone()[0]
    buying = action.action == "buy"
    if buying and action.quantity + held > MAX_POSITION:
        raise HTTPException(
            409, "The simulated position limit is one thousand shares per market."
        )
    if not buying and action.quantity > held:
        raise HTTPException(409, "The sale exceeds the simulated position.")
    remaining = Decimal(action.quantity)
    value, fee = Decimal(0), Decimal(0)
    for price, size in quote["asks" if buying else "bids"]:
        p = Decimal(price)
        take = min(remaining, Decimal(size))
        value += p * take
        fee += take * Decimal(quote["rate"]) * p * (1 - p)
        remaining -= take
        if not remaining:
            break
    if remaining:
        raise HTTPException(409, "Displayed depth is too small for this fill.")
    notional = int((value * MICROS).to_integral_value(rounding=ROUND_HALF_UP))
    charge = int((fee * MICROS).to_integral_value(rounding=ROUND_CEILING))
    if buying and notional + charge > _cash(db, project):
        raise HTTPException(409, "The purchase exceeds the simulated cash balance.")
    db.execute(
        """INSERT INTO paper_fills VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            str(uuid4()),
            project,
            market,
            action.action,
            action.quantity,
            notional,
            charge,
            now().isoformat(),
            quote["hash"],
            quote["observed_at"],
        ),
    )
    quote["used"] = True
    db.execute(
        "UPDATE paper_accounts SET quote=? WHERE project=?",
        (json.dumps(quote), project),
    )


@router.get("/projects/{pid}/paper")
async def paper_state(pid: UUID):
    lab = workspace()
    p = lab.project(pid)
    _account(lab.db, p.id)
    return _snapshot(lab.db, p.id)


@router.post("/projects/{pid}/paper")
async def paper_action(pid: UUID, body: PaperAction):
    lab = workspace()
    p = lab.project(pid)
    db, project = lab.db, p.id
    account = _account(db, project)
    if body.action in {"enable", "disable"}:
        with db:
            db.execute(
                "UPDATE paper_accounts SET enabled=?,version=version+1,quote=NULL WHERE project=? AND enabled!=?",
                (body.action == "enable", project, body.action == "enable"),
            )
    elif not account["enabled"]:
        raise HTTPException(409, "Enable paper trading for this project first.")
    elif body.action == "quote":
        with db:
            db.execute(
                "UPDATE paper_accounts SET version=version+1,quote=NULL WHERE project=?",
                (project,),
            )
        version = account["version"] + 1
        quote = await fetch_quote(body.market)
        if db.execute(
            "SELECT 1 FROM paper_fills WHERE project=? AND market=? AND book_hash=?",
            (project, quote["market"], quote["hash"]),
        ).fetchone():
            quote["used"] = True
        with db:
            changed = db.execute(
                "UPDATE paper_accounts SET quote=? WHERE project=? AND version=? AND enabled=1",
                (json.dumps(quote), project, version),
            ).rowcount
            if not changed:
                raise HTTPException(409, "A newer request superseded this quote.")
    else:
        try:
            with db:
                # Lock the project snapshot before reading balances and depth.
                db.execute("BEGIN IMMEDIATE")
                _execute(db, project, body)
        except sqlite3.IntegrityError:
            raise HTTPException(
                409, "This book snapshot has already supplied a paper fill."
            ) from None
    return _snapshot(db, project)
