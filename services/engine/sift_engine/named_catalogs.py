"""Anonymous reads of explicitly named public dataset catalogs."""

import json
import re
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit

from sift_engine.public_fetch import SourceError, public_url
from sift_engine.responses import SECRET

GOV = "https://catalog.data.gov"
KAGGLE = "https://api.kaggle.com/v1/datasets"
PLATFORMS = {
    "kaggle": re.compile(r"\bkaggle(?:\.com)?\b", re.I),
    "data.gov": re.compile(r"\b(?:catalog\.)?data\.gov\b", re.I),
}
CATALOG_ONLY = "Catalog metadata only. No observed dataset rows were retrieved."


def requested_catalogs(text):
    hits = [
        (m.start(), name)
        for name, pattern in PLATFORMS.items()
        if (m := pattern.search(text))
    ]
    return [name for _, name in sorted(hits)]


def search_terms(query, name):
    terms = re.sub(
        r"(?:\b(?:on|at|from|via)\s+|\bsite:)?" + PLATFORMS[name].pattern,
        " ",
        query,
        flags=re.I,
    )
    terms = " ".join(terms.split()).strip(" :-,")
    if not terms:
        raise SourceError("Include a topic when searching a named catalog.")
    return terms


class Kaggle:
    name, kind, targeted = "kaggle", "dataset", True

    def request(self, query):
        return (
            KAGGLE
            + "/list?"
            + urlencode({"search": search_terms(query, self.name), "page": 1})
        )

    def parse(self, body, query):
        from sift_engine.source_catalogs import candidate

        found = []
        for item in body:
            ref = item.get("ref", "")
            if item.get("isPrivate") or not re.fullmatch(
                r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+", ref
            ):
                continue
            license = (
                item.get("licenseName")
                or "License unavailable; check the publisher record."
            )
            found.append(
                candidate(
                    self.kind,
                    item.get("title") or ref,
                    "https://www.kaggle.com/datasets/" + ref,
                    KAGGLE + "/view/" + ref,
                    item.get("ownerName") or ref.split("/")[0],
                    license,
                    CATALOG_ONLY + " " + (item.get("subtitle") or ""),
                    identifier=ref,
                    format="kaggle-record",
                    metadata_only=True,
                )
            )
        return found[:8]


class GovResults(HTMLParser):
    """Read only public result cards; scripts and navigation are never interpreted."""

    def __init__(self):
        super().__init__()
        self.cards = []
        self.card = None
        self.depth = 0
        self.field = None
        self.end = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "li":
            if "organization-datasets__item" in a.get("class", "").split():
                self.card = {
                    "title": "",
                    "url": "",
                    "publisher": "",
                    "description": "",
                    "download": "",
                }
                self.depth = 1
            elif self.card is not None:
                self.depth += 1
        if self.card is None:
            return
        href = a.get("href", "")
        if (
            tag == "a"
            and a.get("data-format", "").lower() in {"csv", "text/csv"}
            and href.startswith("https://")
        ):
            try:
                self.card["download"] = public_url(href)
            except SourceError:
                pass
        elif (
            tag == "a"
            and not self.card["url"]
            and re.fullmatch(r"/dataset/[a-z0-9][a-z0-9_-]*", href)
        ):
            self.card["url"] = GOV + href
            self.field, self.end = "title", "a"
        elif tag == "a" and href.startswith("/organization/"):
            self.field, self.end = "publisher", "a"
        elif tag == "p" and "usa-collection__description" in a.get("class", "").split():
            self.field, self.end = "description", "p"

    def handle_endtag(self, tag):
        if self.card is None:
            return
        if self.end == tag:
            self.field, self.end = None, None
        if tag == "li":
            self.depth -= 1
            if self.depth == 0:
                if self.card["url"] and self.card["title"].strip():
                    self.cards.append(self.card)
                self.card = None
                self.field, self.end = None, None

    def handle_data(self, data):
        if self.card is not None and self.field:
            self.card[self.field] += data


class DataGov:
    name, kind, targeted = "data.gov", "dataset", True

    def request(self, query):
        return (
            GOV + "/?" + urlencode({"q": search_terms(query, self.name), "per_page": 8})
        )

    def parse_bytes(self, blob, query):
        from sift_engine.source_catalogs import candidate

        parser = GovResults()
        parser.feed(blob.decode("utf-8"))
        parser.close()
        found = []
        for card in parser.cards:
            direct = card["download"]
            url = card["url"]
            description = (
                "Publisher CSV distribution. " if direct else CATALOG_ONLY + " "
            ) + card["description"]
            found.append(
                candidate(
                    self.kind,
                    card["title"],
                    url,
                    direct or url,
                    card["publisher"] or "Data.gov publisher",
                    "Dataset-specific terms; inspect the linked publisher record.",
                    description,
                    identifier=url.rsplit("/", 1)[-1],
                    format="csv" if direct else "data-gov-record",
                    metadata_only=not bool(direct),
                    license_url=url,
                )
            )
        return found[:8]


class StructuredDataset(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.active = False
        self.data = []
        self.blocks = []
        self.record_url = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("property") == "og:url":
            self.record_url = a.get("content", "")
        if tag == "script" and a.get("type") == "application/ld+json":
            self.active = True
            self.data = []

    def handle_data(self, data):
        if self.active:
            self.data.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.active:
            self.active = False
            self.blocks.append(json.loads("".join(self.data)))


def read_catalog_record(source, text):
    from sift_engine.source_catalogs import plain

    if source["format"] == "kaggle-record":
        view = json.loads(text)
        if (
            view.get("ref") != source["identifier"]
            or view.get("isPrivate")
            or not view.get("title")
        ):
            raise SourceError("Public Kaggle record identity changed.")
        title, desc = view["title"], view.get("description")
        license = view.get("licenseName") or source["license"]
        quality = {
            "catalog_version": view.get("currentVersionNumber"),
            "as_of": view.get("lastUpdated"),
        }
    else:
        parser = StructuredDataset()
        parser.feed(text)
        parser.close()
        url = urlsplit(parser.record_url)
        view = next(
            (
                b
                for b in parser.blocks
                if isinstance(b, dict) and b.get("@type") == "Dataset"
            ),
            None,
        )
        if (
            not view
            or not view.get("name")
            or url.hostname != "catalog.data.gov"
            or url.path != "/dataset/" + source["identifier"]
        ):
            raise SourceError("Data.gov record identity changed.")
        title, desc = view["name"], view.get("description")
        license = view.get("license") if isinstance(view.get("license"), str) else None
        license = license or "Publisher license not specified on this record."
        distributions = view.get("distribution", [])
        quality = {
            "as_of": view.get("dateModified"),
            "listed_distributions": len(distributions)
            if isinstance(distributions, list)
            else 0,
        }
        csv_links = []
        for item in distributions if isinstance(distributions, list) else []:
            if not isinstance(item, dict):
                continue
            href = item.get("contentUrl")
            if not isinstance(href, str):
                continue
            if str(item.get("encodingFormat", "")).lower() not in {
                "text/csv",
                "csv",
            } and not urlsplit(href).path.lower().endswith(".csv"):
                continue
            try:
                href = public_url(href)
            except SourceError:
                continue
            if href != source["fetch_url"] and href not in csv_links:
                csv_links.append(href)
            if len(csv_links) == 4:
                break
        quality["distribution_urls"] = csv_links
    label = plain(license, 500)
    fields = [
        plain(title, 300),
        CATALOG_ONLY,
        plain(desc, 8000),
        "Publisher: " + source["publisher"],
        "License: " + label,
    ]
    material = "\n\n".join(fields)
    if SECRET.search(material):
        raise SourceError("Catalog record failed the text safety check.")
    return (
        material.encode(),
        "txt",
        "text/plain",
        dict(quality, evidence=CATALOG_ONLY, metadata_only=True, license=label),
    )
