"""Free public search adapters. Each describes one read and parses its response."""

import html
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote, urlencode

from sift_engine.public_fetch import SourceError
from sift_engine.named_catalogs import DataGov, Kaggle, requested_catalogs

WB = "https://api.worldbank.org/v2"
PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
WIKI = "https://en.wikipedia.org"
CROSSREF = "https://api.crossref.org"
CIVIC = "https://api.us.socrata.com/api/catalog/v1"
STOP = set(
    "what which who how did does the of as by after through that a an at is are did from for in on to and or during between across compare compared study dataset datasets annual public data evidence papers articles open access studies report research".split()
)


def plain(text, limit=1400):
    return " ".join(
        html.unescape(re.sub(r"<[^>]{1,512}>", " ", str(text or ""))).split()
    )[:limit]


def terms(q):
    return set(re.findall(r"[a-z0-9]+", q.lower())) - STOP


def candidate(kind, title, url, fetch, publisher, license, description, **extra):
    return dict(
        kind=kind,
        title=plain(title, 300),
        url=url,
        fetch_url=fetch,
        publisher=plain(publisher, 240),
        license=license,
        description=plain(description, 1400),
        **extra,
    )


class Indicators:
    name, kind = "world-bank", "dataset"

    def request(self, query):
        return WB + "/indicator?format=json&source=2&per_page=20000"

    def parse(self, body, query):
        query_terms = terms(query)
        matches = []
        for v in body[1]:
            code = v.get("id", "")
            title = v.get("name", "")
            if not re.fullmatch(r"[A-Z0-9.]+", code):
                continue
            hits = len(terms(title) & query_terms)
            if hits or code.lower() in query.lower():
                score = hits * 4 + (20 if code.lower() in query.lower() else 0)
                if "total" in title.lower():
                    score += 1
                matches.append((score, len(title), code, v))
        result = []
        for _, _, code, v in sorted(matches, key=lambda m: (-m[0], m[1], m[2]))[:8]:
            url = (
                WB
                + "/country/all/indicator/"
                + code
                + "?source=2&date=2010%3A2024&format=json&per_page=20000"
            )
            result.append(
                candidate(
                    self.kind,
                    v["name"],
                    "https://data.worldbank.org/indicator/" + code,
                    url,
                    "World Bank · World Development Indicators",
                    "World Bank dataset terms; third-party exceptions may apply",
                    v.get("sourceNote"),
                    license_url="https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets",
                    identifier=code,
                    methodology=plain(v.get("sourceOrganization")),
                    format="indicator",
                )
            )
        return result


class Civic:
    name, kind = "civic-catalog", "dataset"

    def request(self, query):
        return CIVIC + "?" + urlencode({"only": "datasets", "q": query, "limit": 8})

    def parse(self, body, query):
        found = []
        for item in body.get("results", []):
            v = item.get("resource", {})
            host, key = item.get("metadata", {}).get("domain", ""), v.get("id", "")
            if not re.fullmatch(r"[a-z0-9.-]+", host) or not re.fullmatch(
                r"[a-z0-9]{4}-[a-z0-9]{4}", key
            ):
                continue
            found.append(
                candidate(
                    self.kind,
                    v.get("name"),
                    f"https://{host}/d/{key}",
                    f"https://{host}/resource/{key}.csv?%24limit=5000",
                    v.get("attribution") or host,
                    "Portal-specific terms; verify reuse rights on the linked record",
                    v.get("description"),
                    identifier=key,
                    format="csv",
                    methodology="First five thousand published rows. Portal ordering and coverage may vary.",
                )
            )
        return found


class HubTables:
    name, kind = "hugging-face", "dataset"

    def request(self, query):
        return "https://huggingface.co/api/datasets?" + urlencode(
            {"search": query, "limit": 12, "full": "true"}
        )

    def parse(self, body, query):
        found = []
        for r in body:
            identifier = r.get("id", "")
            if (
                not re.fullmatch(r"[a-zA-Z0-9._-]+(?:/[a-zA-Z0-9._-]+)?", identifier)
                or r.get("private")
                or r.get("gated")
                or r.get("disabled")
            ):
                continue
            card = r.get("cardData") or {}
            license = card.get("license")
            if license not in (
                "cc0-1.0",
                "cc-by-4.0",
                "cc-by-sa-4.0",
                "odc-by",
                "pddl",
                "public-domain",
            ):
                continue
            tags = r.get("tags", [])
            if not {"modality:tabular", "format:csv"} & set(tags):
                continue
            configs = card.get("configs", [])
            config = next(
                (
                    v.get("config_name")
                    for v in configs
                    if isinstance(v, dict) and v.get("config_name")
                ),
                "default",
            )
            info = card.get("dataset_info", {})
            if isinstance(info, list):
                info = next((v for v in info if v.get("config_name") == config), {})
            splits = info.get("splits", []) if isinstance(info, dict) else []
            split = next(
                (v["name"] for v in splits if isinstance(v, dict) and v.get("name")),
                "train",
            )
            if not all(isinstance(k, str) and len(k) < 150 for k in (config, split)):
                continue
            fetch = "https://datasets-server.huggingface.co/first-rows?" + urlencode(
                {"dataset": identifier, "config": config, "split": split}
            )
            url = "https://huggingface.co/datasets/" + identifier
            found.append(
                candidate(
                    self.kind,
                    card.get("pretty_name") or identifier,
                    url,
                    fetch,
                    r.get("author") or identifier,
                    license,
                    r.get("description"),
                    identifier=identifier,
                    config=config,
                    split=split,
                    format="table-preview",
                    license_url=url,
                    metadata_revision=r.get("sha"),
                )
            )
        return found


class NewsIndex:
    name, kind = "gdelt", "web"

    def request(self, query):
        return "https://api.gdeltproject.org/api/v2/doc/doc?" + urlencode(
            {"query": query, "mode": "artlist", "format": "json", "maxrecords": 8}
        )

    def parse(self, body, query):
        return [
            candidate(
                self.kind,
                r.get("title"),
                r["url"],
                r["url"],
                r.get("domain") or "Source publisher",
                "Publisher terms; inspect the linked article before reuse.",
                "Recent indexed public news article",
                format="attachment",
                methodology="GDELT news coverage; publication and geographic coverage are selective.",
            )
            for r in body.get("articles", [])
            if isinstance(r.get("url"), str) and r["url"].startswith("https://")
        ]


class Papers:
    name, kind = "europe-pmc", "paper"

    def request(self, query):
        # Keep clinical/literature database syntax out of a user-provided term.
        phrase = re.sub(r"[^\w\s-]", " ", query)
        return (
            PMC
            + "/search?"
            + urlencode(
                {
                    "query": f"({phrase}) AND OPEN_ACCESS:Y",
                    "resultType": "core",
                    "format": "json",
                    "pageSize": 10,
                }
            )
        )

    def parse(self, body, query):
        found = []
        for v in body.get("resultList", {}).get("result", []):
            key = v.get("pmcid", "")
            license = v.get("license", "").lower()
            if not re.fullmatch(r"PMC[0-9]+", key) or license not in {
                "cc by",
                "cc by-sa",
                "cc0",
            }:
                continue
            found.append(
                candidate(
                    self.kind,
                    v.get("title"),
                    "https://europepmc.org/articles/" + key,
                    PMC + "/" + key + "/fullTextXML",
                    v.get("journalTitle") or "Europe PMC",
                    license.upper(),
                    v.get("abstractText"),
                    identifier=key,
                    doi=v.get("doi"),
                    year=v.get("pubYear"),
                    format="jats",
                )
            )
        return found


def atom_entries(blob):
    if b"<!DOCTYPE" in blob.upper() or b"<!ENTITY" in blob.upper():
        raise SourceError("Unsafe XML declaration.")
    root = ET.fromstring(blob)
    return root.findall("{http://www.w3.org/2005/Atom}entry")


class Preprints:
    name, kind = "arxiv", "paper"

    def request(self, query):
        phrase = " ".join(re.findall(r"[\w-]+", query))
        return "https://export.arxiv.org/api/query?" + urlencode(
            {
                "search_query": "all:" + phrase,
                "max_results": 8,
                "sortBy": "relevance",
                "sortOrder": "descending",
            }
        )

    def parse_bytes(self, blob, query):
        found = []
        for entry in atom_entries(blob):
            ns = "{http://www.w3.org/2005/Atom}"
            ident = (entry.findtext(ns + "id") or "").rsplit("/abs/", 1)[-1]
            if not re.fullmatch(
                r"(?:[0-9]{4}\.[0-9]{4,5}|[a-z.-]+/[0-9]{7})(?:v[0-9]+)?", ident
            ):
                continue
            found.append(
                candidate(
                    self.kind,
                    entry.findtext(ns + "title"),
                    "https://arxiv.org/abs/" + ident,
                    "https://export.arxiv.org/api/query?"
                    + urlencode({"id_list": ident}),
                    "arXiv",
                    "arXiv descriptive metadata under API terms",
                    entry.findtext(ns + "summary"),
                    identifier=ident,
                    format="atom-abstract",
                    license_url="https://info.arxiv.org/help/api/tou.html",
                )
            )
        return found


class Bibliography:
    name, kind = "crossref", "paper"

    def request(self, query):
        return (
            CROSSREF
            + "/works?"
            + urlencode(
                {
                    "query.bibliographic": query,
                    "rows": 8,
                    "filter": "type:journal-article",
                    "select": "DOI,title,publisher,published,container-title",
                }
            )
        )

    def parse(self, body, query):
        found = []
        for r in body.get("message", {}).get("items", []):
            doi = r.get("DOI", "")
            if not doi.startswith("10.") or "/" not in doi or not r.get("title"):
                continue
            key = quote(doi, safe="/")
            found.append(
                candidate(
                    self.kind,
                    r["title"][0],
                    "https://doi.org/" + key,
                    CROSSREF + "/works/" + key,
                    r.get("publisher") or "Crossref",
                    "Public bibliographic facts",
                    "Bibliographic record only. Research findings require the article text.",
                    identifier=doi,
                    format="bibliography",
                )
            )
        return found


class Encyclopedia:
    name, kind = "wikipedia", "web"

    def request(self, query):
        return (
            WIKI + "/w/rest.php/v1/search/page?" + urlencode({"q": query, "limit": 8})
        )

    def parse(self, body, query):
        found = []
        for v in body.get("pages", []):
            pid = v.get("id")
            if not isinstance(pid, int) or not isinstance(v.get("key"), str):
                continue
            found.append(
                candidate(
                    self.kind,
                    v["title"],
                    WIKI + "/wiki/" + quote(v["key"], safe=""),
                    WIKI
                    + "/w/api.php?"
                    + urlencode(
                        {
                            "action": "query",
                            "format": "json",
                            "prop": "extracts|revisions",
                            "explaintext": 1,
                            "rvprop": "ids|timestamp",
                            "pageids": pid,
                        }
                    ),
                    "Wikipedia contributors",
                    "CC BY-SA (additional terms may apply)",
                    v.get("description") or v.get("excerpt"),
                    identifier=str(pid),
                    format="wiki",
                    license_url="https://en.wikipedia.org/wiki/Wikipedia:Copyrights",
                )
            )
        return found


BACKENDS = {
    b.name: b
    for b in (
        Indicators(),
        Civic(),
        HubTables(),
        Papers(),
        Preprints(),
        Bibliography(),
        Encyclopedia(),
        NewsIndex(),
        Kaggle(),
        DataGov(),
    )
}


def choose_backend(kind, query, name=None):
    if name:
        if name not in BACKENDS or BACKENDS[name].kind != kind:
            raise SourceError("Unknown public search backend.")
        return BACKENDS[name]
    if kind == "dataset":
        if platforms := requested_catalogs(query):
            return BACKENDS[platforms[0]]
        # Civic catalog covers local records across many disciplines. The global
        # indicator catalog is more relevant for country-level development data.
        indicator = {
            "expectancy",
            "birth",
            "gdp",
            "poverty",
            "literacy",
            "population",
            "capita",
            "renewable",
            "national",
            "inflation",
            "mortality",
            "world",
            "countries",
            "country",
            "wdi",
        }
        if terms(query) & indicator or re.search(
            r"\b[A-Z]{2,}\.(?:[A-Z0-9]+\.)+[A-Z0-9]+\b", query, re.I
        ):
            return BACKENDS["world-bank"]
        if terms(query) & {
            "benchmark",
            "benchmarks",
            "penguins",
            "datasetcard",
            "hugging",
            "iris",
        }:
            return BACKENDS["hugging-face"]
        return BACKENDS["civic-catalog"]
    if kind == "paper":
        technical = {
            "coding",
            "benchmark",
            "benchmarks",
            "language",
            "compiler",
            "quantum",
            "astronomy",
            "algorithm",
            "algorithms",
            "physics",
            "neural",
            "llm",
            "llms",
            "mathematics",
        }
        return BACKENDS["arxiv" if terms(query) & technical else "europe-pmc"]
    if kind == "web":
        return BACKENDS[
            "gdelt"
            if terms(query) & {"news", "journalism", "coverage", "headlines"}
            else "wikipedia"
        ]
    raise SourceError("Expected a dataset, paper or web search.")
