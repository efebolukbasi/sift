"""Approved external evidence with durable provenance and immutable notebook inputs."""

import asyncio
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import xml.etree.ElementTree as ET
from contextlib import closing
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from sift_engine.named_catalogs import read_catalog_record, requested_catalogs
from sift_engine.public_fetch import MAX_BYTES, SourceError, get_public, public_url
from sift_engine.responses import SECRET
from sift_engine.source_catalogs import (
    BACKENDS,
    choose_backend,
    candidate,
    atom_entries,
)

LIMIT = 128 * 1024 * 1024
COUNT_LIMIT = 1024


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _sha(blob):
    return hashlib.sha256(blob).hexdigest()


def _id(kind, url):
    return "src-" + _sha((kind + "\n" + url).encode())[:20]


def _root(project):
    project = Path(project)
    if project.is_symlink() or not project.is_dir():
        raise SourceError("Invalid project directory.")
    root = project / "sources"
    if root.is_symlink():
        raise SourceError("Invalid source directory.")
    root.mkdir(mode=0o700, exist_ok=True)
    return root


def _index(root):
    db = root / "catalog.sqlite"
    if any(
        (root / ("catalog.sqlite" + ext)).is_symlink()
        for ext in ("", "-journal", "-wal", "-shm")
    ):
        raise SourceError("Invalid source index.")
    con = sqlite3.connect(db, timeout=10)
    con.execute(
        "CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, record TEXT NOT NULL)"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS searches(key TEXT PRIMARY KEY, time TEXT, body TEXT NOT NULL)"
    )
    return con


def list_sources(project):
    if not (Path(project) / "sources/catalog.sqlite").exists():
        return []
    with closing(_index(_root(project))) as db:
        return [
            json.loads(row[0])
            for row in db.execute("SELECT record FROM sources ORDER BY rowid")
        ]


def _save(db, source):
    old = db.execute(
        "SELECT record FROM sources WHERE id=?", (source["id"],)
    ).fetchone()
    if old:
        record = json.loads(old[0])
        if record["status"] == "cached" or source["status"] == "proposed":
            return record
    elif db.execute("SELECT count(*) FROM sources").fetchone()[0] >= COUNT_LIMIT:
        raise SourceError("The project source catalog is full.")
    db.execute(
        "INSERT OR REPLACE INTO sources VALUES(?,?)",
        (source["id"], json.dumps(source, ensure_ascii=False)),
    )
    return source


def _proposal(source, origin):
    source = dict(source)
    source["url"] = public_url(source["url"])
    source["fetch_url"] = public_url(source["fetch_url"])
    if SECRET.search(json.dumps(source, ensure_ascii=False)):
        raise SourceError("Source metadata may contain a credential.")
    return dict(
        source,
        id=_id(source["kind"], source["fetch_url"]),
        origin=origin,
        status="proposed",
    )


def attachment_request(url, title=""):
    url = public_url(url.strip())
    return _proposal(
        candidate(
            "attachment",
            title or urlsplit(url).hostname,
            url,
            url,
            urlsplit(url).hostname,
            "Reuse rights unverified; inspect the original source.",
            "URL attached to this project.",
            format="attachment",
        ),
        "attachment",
    )


def register_attachment(project, url, title=""):
    proposed = attachment_request(url, title)
    with closing(_index(_root(project))) as db, db:
        return _save(db, proposed)


def search_request(kind, query, backend=None):
    if (
        not isinstance(query, str)
        or not 1 <= len(query.strip()) <= 320
        or not query.isprintable()
        or SECRET.search(query)
    ):
        raise SourceError("Supply a short search phrase without credentials.")
    query = query.strip()
    adapter = choose_backend(kind, query, backend)
    url = public_url(adapter.request(query))
    return dict(kind=kind, query=query, backend=adapter.name, url=url, fetch_url=url)


def search_requests(kind, query, *, question=""):
    names = requested_catalogs(question or query) if kind == "dataset" else []
    if names:
        return [search_request(kind, query, name) for name in names]
    first = search_request(kind, query)
    return [
        first,
        *[
            search_request(kind, query, name)
            for name, a in BACKENDS.items()
            if a.kind == kind
            and name != first["backend"]
            and not getattr(a, "targeted", False)
        ],
    ]


async def search(project, request, *, approved):
    if approved is not True:
        raise SourceError("Approve this public search before retrieval.")
    expected = search_request(
        request.get("kind"), request.get("query"), request.get("backend")
    )
    if request != expected:
        raise SourceError("The search destination changed; request approval again.")
    return await asyncio.to_thread(_search, Path(project), expected)


def _search(project, request):
    root = _root(project)
    key = _sha(json.dumps(request, sort_keys=True).encode())
    with closing(_index(root)) as db:
        row = db.execute("SELECT body FROM searches WHERE key=?", (key,)).fetchone()
        if row:
            ids = json.loads(row[0])
            return [
                json.loads(
                    db.execute(
                        "SELECT record FROM sources WHERE id=?", (i,)
                    ).fetchone()[0]
                )
                for i in ids
            ]
    reply = get_public(request["fetch_url"])
    adapter = choose_backend(request["kind"], request["query"], request["backend"])
    try:
        result = (
            adapter.parse_bytes(reply.body, request["query"])
            if hasattr(adapter, "parse_bytes")
            else adapter.parse(json.loads(reply.body), request["query"])
        )
    except (
        TypeError,
        ValueError,
        IndexError,
        KeyError,
        AttributeError,
        RecursionError,
        ET.ParseError,
    ):
        raise SourceError("Unexpected public search response.") from None
    now = _now()
    with closing(_index(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        persisted = db.execute(
            "SELECT body FROM searches WHERE key=?", (key,)
        ).fetchone()
        if persisted:
            return [
                json.loads(
                    db.execute(
                        "SELECT record FROM sources WHERE id=?", (i,)
                    ).fetchone()[0]
                )
                for i in json.loads(persisted[0])
            ]
        if db.execute("SELECT count(*) FROM searches").fetchone()[0] >= COUNT_LIMIT:
            raise SourceError("The project search history is full.")
        candidates = []
        for r in result[:12]:
            try:
                proposal = _proposal(
                    dict(
                        r,
                        catalog=adapter.name,
                        search_url=request["url"],
                        discovered_at=now,
                    ),
                    "search",
                )
            except SourceError:
                continue
            candidates.append(_save(db, proposal))
        db.execute(
            "INSERT OR IGNORE INTO searches VALUES(?,?,?)",
            (key, now, json.dumps([r["id"] for r in candidates])),
        )
    return candidates


class ReadableHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg", "head", "template"}:
            self.hidden += 1
        if tag in {"p", "li", "h1", "h2", "h3", "br"} and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg", "head", "template"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _text(blob):
    try:
        value = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SourceError("The source is not UTF-8 text.") from None
    if "\0" in value or SECRET.search(value):
        raise SourceError("Public content failed the text safety check.")
    return value


def _artifact(source, payload):
    kind = source["format"]
    raw = payload.body
    note = {}
    if kind in {"data-gov-record", "kaggle-record"}:
        return read_catalog_record(source, _text(raw))
    if kind == "indicator":
        result = json.loads(_text(raw))
        page, data = result
        if not isinstance(data, list) or not data or int(page["pages"]) != 1:
            raise SourceError("Indicator data is incomplete.")
        output = io.StringIO(newline="")
        w = csv.writer(output, lineterminator="\n")
        w.writerow(["country_iso3", "economy", "year", "indicator", "value"])
        missing = 0
        for row in data:
            if row["indicator"]["id"] != source["identifier"]:
                raise SourceError("Indicator identifier changed.")
            w.writerow(
                [
                    row["countryiso3code"],
                    row["country"]["value"],
                    row["date"],
                    row["indicator"]["id"],
                    row["value"],
                ]
            )
            missing += int(row["value"] is None)
        note = dict(
            rows=len(data),
            missing_values=missing,
            coverage="2010–2024; includes aggregates and missing observations",
            as_of=page.get("lastupdated"),
        )
        return output.getvalue().encode(), "csv", "text/csv", note
    if kind == "table-preview":
        body = json.loads(_text(raw))
        if any(
            body.get(k) != source[v]
            for k, v in [
                ("dataset", "identifier"),
                ("config", "config"),
                ("split", "split"),
            ]
        ):
            raise SourceError("Table preview identifier changed.")
        columns = [f["name"] for f in body["features"]]
        if (
            not columns
            or len(columns) > 500
            or len(set(columns)) != len(columns)
            or not body["rows"]
        ):
            raise SourceError("Invalid table preview schema.")
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        for r in body["rows"]:
            if r.get("truncated_cells"):
                raise SourceError("Preview contains truncated cells.")
            row = r["row"]
            if set(row) != set(columns):
                raise SourceError("Table preview row width changed.")
            writer.writerow(
                [
                    json.dumps(row[k], ensure_ascii=False)
                    if isinstance(row[k], (dict, list))
                    else row[k]
                    for k in columns
                ]
            )
        return (
            stream.getvalue().encode(),
            "csv",
            "text/csv",
            {
                "rows": len(body["rows"]),
                "columns": columns,
                "coverage": "First available rows for the named split; a non-random preview, up to one hundred rows.",
                "split": body["split"],
                "config": body["config"],
            },
        )
    if kind == "jats":
        text = _text(raw)
        if "<!ENTITY" in text.upper() or re.search(r"<!DOCTYPE[^>]*\[", text, re.I):
            raise SourceError("Unsafe XML declaration.")
        article = ET.fromstring(raw)
        if article.tag != "article":
            raise SourceError("Missing article text.")

        def textof(e):
            return " ".join("".join(e.itertext()).split()) if e is not None else ""

        meta = article.find("./front/article-meta")
        if meta is None or not any(
            (e.text or "").removeprefix("PMC") == source["identifier"][3:]
            for e in meta.findall("article-id")
            if e.get("pub-id-type") in {"pmcid", "pmc"}
        ):
            raise SourceError("Paper identifier changed.")
        license_block = meta.find("permissions/license")
        if license_block is None:
            raise SourceError("The paper has no machine-verifiable reuse license.")
        license_link = re.search(
            r"https?://creativecommons\.org/(?:licenses/(?:by|by-sa)/[0-9.]+|publicdomain/zero/[0-9.]+)/?",
            ET.tostring(license_block, encoding="unicode"),
        )
        if not license_link:
            raise SourceError("Full-text reuse license could not be confirmed.")
        title = textof(meta.find("title-group/article-title"))
        body = article.find("body")
        if body is None or body.find(".//p") is None:
            raise SourceError("The full-text record contains no article body.")

        def blocks(element):
            # Preserve publisher section boundaries. Inline emphasis and citations
            # stay within their original sentence.
            if element.tag in {"title", "p"}:
                yield textof(element)
            elif element.tag not in {"fig", "table-wrap", "ref-list"}:
                for child in element:
                    yield from blocks(child)

        sections = [title]
        for abstract in meta.findall("abstract"):
            sections.extend(blocks(abstract))
        sections.extend(blocks(body))
        text = "\n\n".join(section for section in sections if section)
        return (
            text.encode(),
            "txt",
            "text/plain",
            dict(
                paragraphs=len(body.findall(".//p")),
                license_url=license_link[0],
                evidence="Published section headings and paragraphs. Figures, tables and reference lists are omitted.",
            ),
        )
    if kind == "atom-abstract":
        entries = atom_entries(raw)
        if len(entries) != 1:
            raise SourceError("Missing preprint entry.")
        entry = entries[0]
        ns = "{http://www.w3.org/2005/Atom}"
        if (entry.findtext(ns + "id") or "").rsplit("/abs/", 1)[-1] != source[
            "identifier"
        ]:
            raise SourceError("Preprint version changed.")
        summary = entry.findtext(ns + "summary")
        if not summary:
            raise SourceError("Missing preprint abstract.")
        text = _text(
            (
                entry.findtext(ns + "title", "") + "\n\n" + " ".join(summary.split())
            ).encode()
        )
        return (
            text.encode(),
            "txt",
            "text/plain",
            {
                "as_of": entry.findtext(ns + "updated"),
                "evidence": "Author abstract only. Peer review and full-text claims require separate verification.",
            },
        )
    if kind == "bibliography":
        body = json.loads(_text(raw))["message"]
        if body["DOI"].lower() != source["identifier"].lower():
            raise SourceError("Bibliographic identifier changed.")
        record = {
            k: body[k]
            for k in (
                "title",
                "DOI",
                "publisher",
                "published",
                "container-title",
                "type",
                "reference-count",
            )
            if k in body
        }
        return (
            json.dumps(record, indent=2, ensure_ascii=False).encode(),
            "json",
            "application/json",
            {
                "evidence": "Bibliographic metadata only; cannot support claims about results."
            },
        )
    if kind == "wiki":
        page = json.loads(_text(raw))["query"]["pages"][source["identifier"]]
        text = page.get("extract", "").strip()
        if not text:
            raise SourceError("The page has no readable text.")
        rev = page.get("revisions", [{}])[0]
        return (
            text.encode(),
            "txt",
            "text/plain",
            dict(
                revision=rev.get("revid"),
                as_of=rev.get("timestamp"),
                evidence="Encyclopedia article; inspect its cited primary sources.",
            ),
        )
    path = urlsplit(source["fetch_url"]).path.lower()
    if (
        kind == "attachment"
        and payload.mime == "application/pdf"
        and raw.startswith(b"%PDF-")
    ):
        if SECRET.search(raw.decode("latin1")):
            raise SourceError("The document may contain a credential.")
        return (
            raw,
            "pdf",
            payload.mime,
            dict(
                evidence="PDF attachment. Only its inventory is available for text citations."
            ),
        )
    text = _text(raw)
    if (
        kind == "csv"
        or path.endswith((".csv", ".tsv"))
        or payload.mime in {"text/csv", "text/tab-separated-values"}
    ):
        sep = (
            "\t"
            if path.endswith(".tsv") or payload.mime == "text/tab-separated-values"
            else ","
        )
        rows = csv.reader(io.StringIO(text, newline=""), delimiter=sep)
        header = next(rows, [])
        if not header or len(header) > 500 or (kind == "csv" and len(header) < 2):
            raise SourceError("Expected a delimited table.")
        rows_read = 0
        for row in rows:
            if not row:
                continue
            if len(row) != len(header):
                raise SourceError("Table row width differs from the header.")
            rows_read += 1
        if not rows_read:
            raise SourceError("The table has no data rows.")
        return (
            raw,
            "tsv" if sep == "\t" else "csv",
            "text/tab-separated-values" if sep == "\t" else "text/csv",
            dict(
                rows=rows_read,
                columns=header[:60],
                coverage=source.get("methodology", "Entire approved attachment"),
            ),
        )
    if payload.mime == "text/html" or path.endswith((".html", ".htm")):
        parser = ReadableHTML()
        parser.feed(text)
        parser.close()
        text = "\n".join(
            " ".join(line.split())
            for line in "".join(parser.parts).splitlines()
            if line.strip()
        )
    elif path.endswith(".json") or payload.mime == "application/json":
        json.loads(text)
        return (
            raw,
            "json",
            "application/json",
            {"evidence": "Structured public attachment."},
        )
    elif payload.mime not in {
        "text/plain",
        "text/markdown",
        "text/xml",
        "application/xml",
    } and not path.endswith((".txt", ".md")):
        raise SourceError("Unsupported public document type.")
    if not text.strip():
        raise SourceError("The document has no readable text.")
    return (
        text.encode(),
        "txt",
        "text/plain",
        {
            "evidence": "Public document text; authorship and reuse rights require review."
        },
    )


def _safe_path(project, relative):
    root = _root(project)
    path = Path(project) / relative
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise SourceError("Invalid cached source path.")
    for part in path.relative_to(root).parents:
        if (root / part).is_symlink():
            raise SourceError("Invalid cached source directory.")
    return path


def _read_cached(project, record):
    path = _safe_path(project, record["path"])
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise SourceError("Cached source is missing or exceeds the limit.")
    blob = path.read_bytes()
    if _sha(blob) != record["sha256"]:
        raise SourceError("Cached source failed its checksum.")
    return blob


def source_excerpt(project, source, limit=6000):
    if source.get("status") != "cached":
        return ""
    blob = _read_cached(Path(project), source)
    if source["mime"] == "application/pdf":
        return source["quality"].get("evidence", "")
    return blob.decode("utf-8-sig")[: max(0, min(int(limit), 16000))]


def _put_data(path, blob):
    if path.is_symlink():
        raise SourceError("Invalid artifact.")
    if path.exists():
        if (
            not path.is_file()
            or path.stat().st_size != len(blob)
            or _sha(path.read_bytes()) != _sha(blob)
        ):
            raise SourceError("An immutable source artifact changed.")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
        try:
            tmp.write(blob)
            tmp.flush()
            try:
                os.link(temporary, path)
            except FileExistsError:
                if path.is_symlink() or path.read_bytes() != blob:
                    raise SourceError("Conflicting immutable source.") from None
        finally:
            temporary.unlink(missing_ok=True)


async def acquire(project, source, *, approved):
    if approved is not True:
        raise SourceError("Approve this exact public URL before retrieval.")
    return await asyncio.to_thread(_acquire, Path(project), source)


def _acquire(project, source):
    root = _root(project)
    with closing(_index(root)) as db:
        row = db.execute(
            "SELECT record FROM sources WHERE id=?", (source.get("id"),)
        ).fetchone()
    expected = json.loads(row[0]) if row else None
    if (
        not expected
        or source.get("fetch_url") != expected["fetch_url"]
        or source.get("url") != expected["url"]
    ):
        raise SourceError("The source destination changed or has not been registered.")
    source = expected
    if source.get("status") == "cached":
        _read_cached(project, source)
        original = _safe_path(project, source["raw_path"])
        if (
            not original.is_file()
            or original.stat().st_size > MAX_BYTES
            or _sha(original.read_bytes()) != source["raw_sha256"]
        ):
            raise SourceError("Original source failed its checksum.")
        return source
    payload = get_public(source["fetch_url"])
    try:
        blob, ext, mime, quality = _artifact(source, payload)
    except SourceError:
        raise
    except (
        TypeError,
        ValueError,
        KeyError,
        IndexError,
        AttributeError,
        csv.Error,
        ET.ParseError,
        RecursionError,
    ):
        raise SourceError("Invalid research document or tabular data.") from None
    if not blob or len(blob) > MAX_BYTES:
        raise SourceError("Processed source exceeds the limit.")
    digest, raw_digest = _sha(blob), _sha(payload.body)
    if not re.fullmatch(r"src-[0-9a-f]{20}", source["id"]):
        raise SourceError("Invalid source identifier.")
    # A user can give a source URL a display title without giving that title
    # any control over a path on disk.
    stem = (
        re.sub("[^a-z0-9]+", "-", source["title"].lower()).strip("-")[:54] or "source"
    )
    filename = f"{stem}-{source['id']}.{ext}"
    rel = Path("sources") / source["id"] / digest
    path = _safe_path(project, rel / filename)
    raw_path = (
        path
        if raw_digest == digest
        else _safe_path(project, rel / ("original-" + raw_digest))
    )
    retrieved = _now()
    record = dict(
        source,
        status="cached",
        sha256=digest,
        raw_sha256=raw_digest,
        path=str(path.relative_to(project)),
        raw_path=str(raw_path.relative_to(project)),
        filename=filename,
        mime=mime,
        raw_mime=payload.mime,
        bytes=len(blob),
        raw_bytes=len(payload.body),
        retrieved_at=retrieved,
        quality=quality,
        citation=f"{source['title']}. {source['publisher']}. Retrieved {retrieved[:10]}. {source['url']}",
    )
    if quality.get("metadata_only"):
        record["license"] = quality["license"]
    # Serialize the capacity check with the index update across acquisition workers.
    with closing(_index(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = json.loads(
            db.execute(
                "SELECT record FROM sources WHERE id=?", (source["id"],)
            ).fetchone()[0]
        )
        if current["status"] == "cached":
            _read_cached(project, current)
            return current
        usage = 0
        for (r,) in db.execute("SELECT record FROM sources"):
            item = json.loads(r)
            usage += item.get("bytes", 0)
            if item.get("raw_path") != item.get("path"):
                usage += item.get("raw_bytes", 0)
        if usage + len(blob) + (0 if raw_path == path else len(payload.body)) > LIMIT:
            raise SourceError("Project public-source cache is full.")
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        _put_data(path, blob)
        if raw_path != path:
            _put_data(raw_path, payload.body)
        if quality.get("distribution_urls"):
            record["distributions"] = []
            for href in quality["distribution_urls"]:
                proposal = _proposal(
                    dict(
                        candidate(
                            "dataset",
                            source["title"] + " · CSV",
                            source["url"],
                            href,
                            source["publisher"],
                            record["license"],
                            "Publisher-listed CSV distribution.",
                            format="csv",
                            identifier=source["identifier"],
                            license_url=source["url"],
                        ),
                        catalog=source["catalog"],
                        parent_source=source["id"],
                    ),
                    "distribution",
                )
                saved = _save(db, proposal)
                if saved.get("format") == "csv":
                    record["distributions"].append(saved)
        return _save(db, record)
