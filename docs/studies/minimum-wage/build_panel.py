"""Build the public input panel. Run with Python 3.11+, CACHE_DIRECTORY OUTPUT_DIRECTORY."""

import csv
import hashlib
import io
import json
import re
import sys
import urllib.request
import zipfile
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

ACS = "https://www2.census.gov/programs-surveys/acs/summary_file"
DOL = "https://www.dol.gov/agencies/whd/state/minimum-wage/history"
GEO = "https://www2.census.gov/geo/docs/reference/state.txt"
BORDERS = "https://raw.githubusercontent.com/vega/vega-datasets/664c6e41292e9f0338f2f56f19c251e5766d0c3f/data/us-10m.json"
WAGE_ARCHIVE = "https://github.com/benzipperer/historicalminwage/releases/download/v1.4.0/mw_state_excel.zip"
YEARS = [y for y in range(2011, 2024) if y != 2020]


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr":
            self.tables[-1].append([])
        elif tag in ("td", "th"):
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.tables[-1][-1].append(" ".join("".join(self.cell).split()))
            self.cell = None


def effective_rates(html, names, archive):
    parser = Tables()
    parser.feed(html)
    wages = defaultdict(dict)
    for header, *rows in parser.tables:
        years = [
            (i, int(x))
            for i, x in enumerate(header)
            if x.isdigit() and 2023 <= int(x) <= 2024
        ]
        for i, year in years:
            federal = float(next(row[i] for row in rows if row[0] == "Federal (FLSA)"))
            for row in rows:
                if row[0] not in names:
                    continue
                value = re.sub(r"\[[a-z]\]|\([a-z]\)", "", row[i].lower()).strip()
                if value in {"...", "…"}:
                    wage = federal
                else:
                    amounts = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", value)]
                    if not amounts:
                        raise ValueError(
                            f"Unrecognized rate for {row[0]} in {year}: {value}"
                        )
                    # Multiple applicable rates cannot define one statewide exposure
                    # unless every tier falls at or below the federal floor.
                    wage = (
                        max(federal, max(amounts))
                        if len(set(amounts)) == 1 or max(amounts) <= federal
                        else None
                    )
                wages[names[row[0]]][year] = wage
    # Earlier cells on the DOL history page sometimes use a different event
    # year from a state's effective date. Use the dated historical panel.
    with (
        zipfile.ZipFile(io.BytesIO(archive)) as outer,
        zipfile.ZipFile(io.BytesIO(outer.read("mw_state_annual.xlsx"))) as book,
    ):
        shared = [
            item.findtext("{*}t")
            for item in ElementTree.fromstring(book.read("xl/sharedStrings.xml"))
        ]
        rows = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml")).find(
            "{*}sheetData"
        )

        def values(row):
            return [
                shared[int(c.findtext("{*}v"))]
                if c.get("t") == "s"
                else c.findtext("{*}v")
                for c in row
            ]

        labels = values(rows[0])
        minima = {}
        for row in rows[1:]:
            values_by_name = dict(zip(labels, values(row), strict=True))
            code, year = (
                int(values_by_name["State FIPS Code"]),
                int(values_by_name["Year"]),
            )
            if code in wages and 2011 <= year <= 2022:
                minima[code, year] = round(
                    max(
                        float(values_by_name[k])
                        for k in ("Annual Federal Minimum", "Annual State Minimum")
                    ),
                    2,
                )
                wages[code][year] = round(
                    max(
                        float(values_by_name[k])
                        for k in ("Annual Federal Maximum", "Annual State Maximum")
                    ),
                    2,
                )
    return wages, minima


def neighbors(topology):
    def arcs(nested):
        for item in nested:
            if isinstance(item, int):
                yield item if item >= 0 else ~item
            else:
                yield from arcs(item)

    owners = defaultdict(set)
    for state in topology["objects"]["states"]["geometries"]:
        for arc in arcs(state["arcs"]):
            owners[arc].add(int(state["id"]))
    return {tuple(sorted(ids)) for ids in owners.values() if len(ids) == 2}


def cohorts(wages, minima, edges):
    fixed = sorted(
        k
        for k, v in wages.items()
        if len(v) == 14
        and None not in v.values()
        and len(set(v.values())) == 1
        and minima[k, 2011] == v[2011]
    )
    events = {}
    for k, v in wages.items():
        if len(v) != 14 or None in v.values():
            continue
        event = next((y for y in range(2015, 2024) if v[y] > v[y - 1]), None)
        if event is None or not all(y in YEARS for y in range(event - 4, event + 1)):
            continue
        if len({v[y] for y in range(event - 4, event)} | {minima[k, event - 4]}) != 1:
            continue
        adjacent = {donor for donor in fixed if tuple(sorted((k, donor))) in edges}
        if adjacent:
            events[k] = (event, adjacent)
    return fixed, events


def index_url(year):
    name = (
        "1_year/user_tools/Sequence_Number_and_Table_Number_Lookup.txt"
        if year <= 2012
        else "user_tools/ACS_1yr_Seq_Table_Number_Lookup.txt"
    )
    return f"{ACS}/{year}/documentation/{name}"


def table_url(year):
    folder = "prototype/1YRData" if year <= 2019 else "table-based-SF/data/1YRData"
    return f"{ACS}/{year}/{folder}/acsdt1y{year}-b23001.dat"


def state_files(year, state, sequence):
    suffix = state["STUSAB"].lower()
    root = (
        f"{ACS}/{year}/data/1_year_seq_by_state/{state['STATE_NAME'].replace(' ', '')}"
    )
    names = [f"g{year}1{suffix}.csv", f"{year}1{suffix}{sequence:04d}000.zip"]
    return [(name, f"{root}/{name}") for name in names]


def rate(values):
    men, male_military, male_employed, women, female_military, female_employed = map(
        int, values
    )
    civilian = men + women - male_military - female_military
    employed = male_employed + female_employed
    if not 0 <= employed <= civilian or not civilian:
        raise ValueError("Invalid population counts")
    return 100 * employed / civilian


def build(cache, output):
    cache.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    sources = {}

    def fetch(name, url):
        dest = cache / name
        if not dest.exists():
            with urllib.request.urlopen(url, timeout=60) as response:
                data = response.read()
            dest.write_bytes(data)
        data = dest.read_bytes()
        sources[name] = {"url": url, "sha256": hashlib.sha256(data).hexdigest()}
        return data

    states = {
        int(s["STATE"]): s
        for s in csv.DictReader(
            fetch("states.txt", GEO).decode().splitlines(), delimiter="|"
        )
        if int(s["STATE"]) <= 56 and s["STUSAB"] not in {"DC", "AK", "HI"}
    }
    wages, minima = effective_rates(
        fetch("dol.html", DOL).decode(),
        {s["STATE_NAME"]: k for k, s in states.items()},
        fetch("mw_state_excel.zip", WAGE_ARCHIVE),
    )
    fixed, events = cohorts(
        wages, minima, neighbors(json.loads(fetch("states.json", BORDERS)))
    )
    required = sorted(set(fixed) | set(events))
    rates = {}
    columns = (3, 5, 7, 89, 91, 93)
    for year in YEARS:
        if year >= 2018:
            raw = fetch(f"table-{year}.dat", table_url(year)).decode("utf-8-sig")
            for row in csv.DictReader(raw.lstrip("#").splitlines(), delimiter="|"):
                match = re.fullmatch(r"040(?:0000)?US(\d\d)", row["GEO_ID"])
                if match and int(match[1]) in required:
                    rates[int(match[1]), year] = rate(
                        row[f"B23001_{i:03d}E" if year == 2018 else f"B23001_E{i:03d}"]
                        for i in columns
                    )
            continue
        lookup = fetch(f"lookup-{year}.txt", index_url(year)).decode("latin1")
        heading = next(
            r
            for r in csv.reader(lookup.splitlines())
            if len(r) > 5 and r[1] == "B23001" and "CELLS" in r[5]
        )
        sequence, offset = int(heading[2]), int(heading[4]) - 1
        for k in required:
            (geo, geo_url), (archive, url) = state_files(year, states[k], sequence)
            raw_geo = fetch(geo, geo_url).decode("latin1")
            geo_rows = [
                r
                for r in csv.reader(raw_geo.splitlines())
                if r[2:4] == ["040", "00"] and f"04000US{k:02d}" in r
            ]
            if len(geo_rows) != 1:
                raise ValueError(f"Missing or ambiguous state summary: {k}, {year}")
            logrec = geo_rows[0][4]
            with zipfile.ZipFile(io.BytesIO(fetch(archive, url))) as bundle:
                name = next(
                    n for n in bundle.namelist() if Path(n).name.lower().startswith("e")
                )
                rows = csv.reader(io.StringIO(bundle.read(name).decode("latin1")))
                row = next(r for r in rows if r[5] == logrec)
            rates[k, year] = rate(row[offset + i - 1] for i in columns)
    if len(rates) != len(required) * len(YEARS) or not events:
        raise ValueError("Incomplete panel")
    with (output / "panel.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            [
                "event_id",
                "event_year",
                "unit",
                "role",
                "neighboring",
                "year",
                "outcome",
                "effective_min_wage",
            ]
        )
        for k, (event, adjacent) in sorted(events.items()):
            for unit in [k, *fixed]:
                for year in YEARS:
                    w.writerow(
                        [
                            states[k]["STUSAB"],
                            event,
                            states[unit]["STUSAB"],
                            "treated" if unit == k else "control",
                            int(unit in adjacent),
                            year,
                            f"{rates[unit, year]:.6f}",
                            f"{wages[unit][year]:.2f}",
                        ]
                    )
    (output / "source-manifest.json").write_text(
        json.dumps(sources, sort_keys=True, indent=2) + "\n"
    )
    print(
        f"{len(events)} treated states and {len(fixed)} unchanged donors. {len(sources)} source files verified."
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
