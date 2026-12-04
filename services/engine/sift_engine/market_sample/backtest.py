"""Point-in-time simulator for Sift's prediction market strategies notebook."""

import hashlib
import itertools
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from heapq import merge

DAY = 86400
STARTING_CASH = 1000.0
STRATEGIES = ("favorite", "reversion", "momentum", "calibration", "arbitrage")


@dataclass
class Order:
    legs: tuple  # (market index, 1 for YES or 0 for NO)
    created: int
    fair: float


@dataclass
class Position:
    legs: tuple
    size: int
    cost: float


def related_pair(first, second):
    """Identify two claims whose combined terminal payoff is at least one."""
    if first[1] != second[1]:
        return None
    _, _, _, low_a, high_a = first
    _, _, _, low_b, high_b = second
    if first[1].startswith("tc-temp-"):
        if (high_a is not None and low_b is not None and high_a <= low_b) or (
            high_b is not None and low_a is not None and high_b <= low_a
        ):
            return (0, 0)
    elif first[1].startswith("asc-mlb-") and low_a != low_b:
        return (1, 0) if low_a < low_b else (0, 1)
    return None


def signal(strategy, variant, mid, previous, hours, base):
    move = mid - previous if previous is not None else 0
    if strategy == "favorite" and abs(mid - 0.5) >= (0.15, 0.20, 0.25)[variant]:
        return mid + math.copysign(0.08, mid - 0.5)
    if strategy == "reversion" and abs(move) >= (0.05, 0.08, 0.12)[variant]:
        return mid - 0.75 * move
    if (
        strategy == "momentum"
        and hours <= 24
        and abs(move) >= (0.025, 0.05, 0.08)[variant]
    ):
        return mid + 0.75 * move
    if strategy == "calibration" and hours <= 24 and base[1] >= (4, 8, 16)[variant]:
        # Shrink the expanding-window observed rate toward the current market.
        return (base[0] + 6 * mid) / (base[1] + 6)
    return None


def price(book, side, buy=True):
    bid, ask = book
    if side:
        return ask if buy else bid
    return 1 - bid if buy else 1 - ask


def fill_cost(time, slug, side, ask, seed, stress):
    draw = hashlib.blake2s(
        f"{seed}/{time}/{slug}/{side}".encode(), digest_size=4
    ).digest()
    slip = (0.0025 + 0.005 * int.from_bytes(draw) / (2**32 - 1)) * (2 if stress else 1)
    executed = min(1, ask + slip)
    fee_rate = 0.01 if slug.startswith("tc-temp-") else 0.05
    fee = fee_rate * executed * (1 - executed)
    return executed, fee


def performance(curve, traded, completed, hits, volume):
    changes = [curr / prev - 1 for prev, curr in itertools.pairwise(curve)]
    mean = statistics.mean(changes) if changes else 0
    sigma = statistics.stdev(changes) if len(changes) >= 2 else 0
    downside = (
        math.sqrt(sum(min(d, 0) ** 2 for d in changes) / len(changes)) if changes else 0
    )
    peak = curve[0]
    drawdown = 0.0
    for nav in curve:
        peak = max(peak, nav)
        drawdown = max(drawdown, 1 - nav / peak)
    return {
        "total_return": curve[-1] / curve[0] - 1,
        "sharpe": mean * math.sqrt(365) / sigma if sigma else None,
        "sortino": mean * math.sqrt(365) / downside if downside else None,
        "max_drawdown": drawdown,
        "hit_rate": hits / completed if completed else None,
        "trades": traded,
        "turnover": volume / STARTING_CASH,
    }


def simulate(data, strategy, seed, variant, *, stress=False, audit=None):
    """Stream each book and published settlement into an isolated strategy state."""
    if strategy not in STRATEGIES or variant not in (0, 1, 2):
        raise ValueError("Unknown strategy or variant")
    markets = data["contracts"]
    start, stop, asof = (data[k] for k in ("start", "stop", "asof"))
    books, reference_bins, outcomes, pending = {}, {}, {}, {}
    used, eligible = set(), set()
    prior = defaultdict(lambda: [0, 0])
    positions = []
    cash, traded, volume, completed, hits = STARTING_CASH, 0, 0.0, 0, 0
    fees_paid = 0.0
    curve = [cash]
    last_nav = cash

    def exposure(position, now):
        value = 0.0
        for i, side in position.legs:
            if i in outcomes:
                value += int(outcomes[i] == side)
            elif i in books:
                t, bid, ask = books[i]
                if now - t <= DAY:
                    value += price((bid, ask), side, buy=False)
        return value * position.size

    def portfolio(now):
        return cash + sum(exposure(p, now) for p in positions)

    def execute(order, fresh, now):
        nonlocal cash, traded, volume, fees_paid
        if now <= order.created or now - order.created > 3600:
            return
        if any(
            i not in fresh or i in outcomes or i in used or now >= markets[i][2]
            for i, _ in order.legs
        ):
            return
        costs = [
            fill_cost(now, markets[i][0], side, price(fresh[i], side), seed, stress)
            for i, side in order.legs
        ]
        gross = sum(p for p, _ in costs)
        cost = sum(p + fee for p, fee in costs)
        if cost >= order.fair or cost >= 1:
            return
        # Binary Kelly for one leg. For a guaranteed-payoff basket use the same
        # cash cap and conservative payoff floor, without borrowing or shorting.
        fraction = min(0.02, 0.25 * (order.fair - cost) / (1 - cost))
        size = min(
            2 if stress else 5, math.floor(min(last_nav * fraction, cash) / cost)
        )
        if size < 1:
            return
        fees = sum(math.ceil(fee * size * 100) / 100 for _, fee in costs)
        spent = gross * size + fees
        if spent >= size * order.fair or spent > cash:
            return
        cash -= spent
        volume += gross * size
        fees_paid += fees
        positions.append(Position(order.legs, size, spent))
        used.update(i for i, _ in order.legs)
        traded += 1
        if audit is not None:
            audit.append((order.created, now, order.legs, size, spent))

    # A release is visible on its publication clock. At an equal timestamp it
    # settles and disables new orders before processing that poll's book.
    quote_events = ((t, 1, i, b, a) for t, i, b, a in data["quotes"])
    release_events = ((t, 0, i, y, 0) for t, i, y in data["releases"])
    closes = ((t - 1, 2, 0, 0, 0) for t in range(start + DAY, asof + 1, DAY))
    for now, group in itertools.groupby(
        merge(quote_events, release_events, closes), key=lambda e: e[0]
    ):
        fresh, previous = {}, {}
        close = False
        released = False
        for _, kind, i, x, y in group:
            if kind == 0:
                outcomes[i] = x
                if i in reference_bins:
                    count = prior[reference_bins[i]]
                    count[0] += x
                    count[1] += 1
                released = True
            elif kind == 1:
                if x < 0 or y < 0:
                    books.pop(i, None)
                    continue
                bid, ask = x / 10000, y / 10000
                prev = books.get(i)
                if prev and now - prev[0] <= 3600:
                    previous[i] = (prev[1] + prev[2]) / 2
                books[i] = (now, bid, ask)
                if i in outcomes or now >= markets[i][2]:
                    continue
                fresh[i] = (bid, ask)
                mid = (bid + ask) / 2
                bucket = (markets[i][1].split("-")[0], min(9, int(10 * mid)))
                if 0 < markets[i][2] - now <= DAY:
                    reference_bins.setdefault(i, bucket)
            else:
                close = True

        if released:
            still_held = []
            for pos in positions:
                if all(i in outcomes for i, _ in pos.legs):
                    received = exposure(pos, now)
                    cash += received
                    hits += int(received > pos.cost)
                    completed += 1
                else:
                    still_held.append(pos)
            positions = still_held

        if start <= now < stop:
            fresh = {i: b for i, b in fresh.items() if start <= markets[i][2] < stop}
            eligible.update(fresh)
            for key, order in list(pending.items()):
                if now - order.created > 3600:
                    del pending[key]
                elif all(i in fresh for i, _ in order.legs):
                    execute(order, fresh, now)
                    del pending[key]
            if strategy == "arbitrage":
                contemporaries = defaultdict(list)
                for i in fresh:
                    if i not in used:
                        contemporaries[markets[i][1]].append(i)
                for group_ids in contemporaries.values():
                    for a, b in itertools.combinations(group_ids, 2):
                        sides = related_pair(markets[a], markets[b])
                        if sides is None:
                            continue
                        legs = ((a, sides[0]), (b, sides[1]))
                        cost = sum(price(fresh[i], s) for i, s in legs)
                        if cost < 1 - (0.01, 0.02, 0.04)[variant]:
                            pending.setdefault(legs, Order(legs, now, 1.0))
            else:
                for i, (bid, ask) in fresh.items():
                    if i in used:
                        continue
                    mid = (bid + ask) / 2
                    bucket = (markets[i][1].split("-")[0], min(9, int(10 * mid)))
                    estimate = signal(
                        strategy,
                        variant,
                        mid,
                        previous.get(i),
                        (markets[i][2] - now) / 3600,
                        prior[bucket],
                    )
                    if estimate is None:
                        continue
                    estimate = max(0, min(1, estimate))
                    side = int(estimate >= mid)
                    fair = estimate if side else 1 - estimate
                    legs = ((i, side),)
                    if fair > price((bid, ask), side):
                        pending.setdefault(legs, Order(legs, now, fair))
        if close:
            last_nav = portfolio(now)
            curve.append(last_nav)
    result = performance(curve, traded, completed, hits, volume)
    unsettled_cost = sum(p.cost for p in positions)
    minimum_payout = maximum_payout = 0.0
    for pos in positions:
        known = sum(int(outcomes[i] == side) for i, side in pos.legs if i in outcomes)
        unknown = sum(i not in outcomes for i, _ in pos.legs)
        # Bounds allow for missing or diverging settlement rules on paired legs.
        minimum_payout += pos.size * known
        maximum_payout += pos.size * (known + unknown)
    result.update(
        {
            "settled_profit_on_initial_cash": (cash + unsettled_cost) / STARTING_CASH
            - 1,
            "unsettled_cost_share": unsettled_cost / STARTING_CASH,
            "terminal_lower_bound_return": (cash + minimum_payout) / STARTING_CASH - 1,
            "terminal_upper_bound_return": (cash + maximum_payout) / STARTING_CASH - 1,
            "eligible_contracts": len(eligible),
            "eligible_without_published_outcome": len(eligible - outcomes.keys()),
            "settled_trades": completed,
            "unsettled_trades": len(positions),
            "fees_paid": fees_paid,
            "scored_days": len(curve) - 1,
        }
    )
    return result
