"""Rebuild Sift's research extracts from immutable, checksummed public archives."""

import argparse
import gzip
import hashlib
import io
import json
import re
import shutil
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

import duckdb

ROOT = "https://huggingface.co/datasets/DineshKumar8399/polymarket-orderbook-dataset/resolve"
HERE = Path(__file__).resolve().parent
DEST = HERE.parents[1] / "services/engine/sift_engine/market_sample"
WEATHER = re.compile(
    r"(tc-temp-(?:lax|sfo|mdw|mia|nyc)high-(\d{4}-\d{2}-\d{2}))-"
    r"(?:gte(-?\d+))?(?:lt(-?\d+))?f"
)
BASEBALL = re.compile(
    r"(asc-mlb-[a-z]{2,4}-[a-z]{2,4}-(\d{4}-\d{2}-\d{2}))-(pos|neg)-(\d+)pt5"
)


def utc(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())


def contract(slug):
    if m := WEATHER.fullmatch(slug):
        group, day, lower, upper = m.groups()
        if lower or upper:
            return [
                slug,
                group,
                utc(day),
                int(lower) if lower else None,
                int(upper) if upper else None,
            ]
    if m := BASEBALL.fullmatch(slug):
        group, day, sign, runs = m.groups()
        # Sample by matchup identifier before consulting outcomes or book history.
        if hashlib.sha256(group.encode()).digest()[0] % 3 == 0:
            bound = (int(runs) + 0.5) * (-1 if sign == "pos" else 1)
            return [slug, group, utc(day), bound, None]
    return None


def checked_input(cache, entry, download):
    target = cache / entry["file"]
    if not target.exists() and download:
        url = f"{ROOT}/{entry['revision']}/{entry['path']}"
        with urllib.request.urlopen(url, timeout=90) as response:
            with NamedTemporaryFile(dir=cache, delete=False) as temp:
                shutil.copyfileobj(response, temp)
        temp_path = Path(temp.name)
        try:
            if hashlib.sha256(temp_path.read_bytes()).hexdigest() != entry["sha256"]:
                raise ValueError(
                    f"Downloaded archive failed verification: {target.name}"
                )
            temp_path.replace(target)
        finally:
            temp_path.unlink(missing_ok=True)
    if (
        not target.exists()
        or hashlib.sha256(target.read_bytes()).hexdigest() != entry["sha256"]
    ):
        raise ValueError(f"Missing or invalid cached archive: {target.name}")
    return str(target)


def pack(payload):
    data = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
    stream = io.BytesIO()
    with gzip.GzipFile(
        fileobj=stream, mode="wb", filename="", compresslevel=9, mtime=0
    ) as out:
        out.write(data)
    return stream.getvalue()


def build(cache, download, dest):
    cache.mkdir(parents=True, exist_ok=True)
    dest.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((HERE / "sources.json").read_text())
    books, labels = [], []
    for item in manifest:
        path = checked_input(cache, item, download)
        if "published" in item:
            labels.append((utc(item["published"]), path))
        else:
            books.append(path)

    db = duckdb.connect()
    # Membership only depends on the identifier. Contracts become visible to the
    # simulator on their first observed quote, even if they never get a label.
    rows = db.execute(
        """
        SELECT DISTINCT slug FROM read_parquet(?)
        WHERE starts_with(slug,'asc-mlb-') OR starts_with(slug,'tc-temp-')
        ORDER BY slug
    """,
        [books],
    ).fetchall()
    contracts = [item for (slug,) in rows if (item := contract(slug))]
    db.execute("CREATE TEMP TABLE universe(slug VARCHAR PRIMARY KEY, id INT)")
    db.executemany(
        "INSERT INTO universe VALUES (?, ?)",
        [(c[0], i) for i, c in enumerate(contracts)],
    )
    quotes = db.execute(
        """
        SELECT epoch(ts)::BIGINT, id,
            CASE WHEN bid > 0 AND bid <= ask AND ask < 1 THEN round(bid*10000)::INT ELSE -1 END,
            CASE WHEN bid > 0 AND bid <= ask AND ask < 1 THEN round(ask*10000)::INT ELSE -1 END
        FROM read_parquet(?) JOIN universe USING(slug)
        QUALIFY row_number() OVER (
            PARTITION BY id, floor(epoch(ts)/1800)
            ORDER BY ts, bid NULLS FIRST, ask NULLS FIRST
        ) = 1
        ORDER BY ts, id
    """,
        [books],
    ).fetchall()
    releases, known = [], {}
    for published, path in sorted(labels):
        for market, outcome in db.execute(
            """
            SELECT id, y FROM read_parquet(?) JOIN universe USING(slug)
            WHERE source='api' ORDER BY id
        """,
            [path],
        ).fetchall():
            if outcome not in (0, 1) or market in known and known[market] != outcome:
                raise ValueError("Inconsistent authoritative outcome")
            if market not in known:
                known[market] = outcome
                releases.append([published, market, outcome])
    hashes = {}
    for phase, start, stop, asof in (
        ("validation", "2026-08-06", "2026-08-19", "2026-08-23"),
        ("holdout", "2026-08-24", "2026-08-28", "2026-09-14"),
    ):
        start, stop, asof = map(utc, (start, stop, asof))
        # Remove future contract names and rows, including labels published after asof.
        kept = {
            i for t, i, *_ in quotes if t < min(stop, asof) and contracts[i][2] < stop
        }
        index = {i: j for j, i in enumerate(sorted(kept))}
        q = [[t, index[i], b, a] for t, i, b, a in quotes if i in kept and t < asof]
        r = [[t, index[i], y] for t, i, y in releases if i in kept and t < asof]
        data = dict(
            phase=phase,
            start=start,
            stop=stop,
            asof=asof,
            contracts=[contracts[i] for i in sorted(kept)],
            quotes=q,
            releases=r,
        )
        compressed = pack(data)
        (dest / f"{phase}.json.gz").write_bytes(compressed)
        hashes[phase] = hashlib.sha256(compressed).hexdigest()
        print(
            phase,
            len(kept),
            "contracts,",
            len(q),
            "book observations,",
            len(r),
            "published outcomes",
        )
    (dest / "data_hashes.json").write_text(json.dumps(hashes, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument(
        "--download", action="store_true", help="Fetch missing public archive files"
    )
    parser.add_argument("--output", type=Path, default=DEST)
    args = parser.parse_args()
    build(args.cache, args.download, args.output)
