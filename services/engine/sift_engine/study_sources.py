"""Freeze source bytes, index bounded passages and render linked local receipts."""

import hashlib
import html
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from sift_engine.research_tools import copy_inputs, frozen_inputs, write_text


def markdown_text(value):
    value = " ".join(str(value).split())
    # Source and model text can never introduce an image, link, HTML tag or heading.
    return re.sub(
        r"([\\\[\]()*_`!#|~])", r"\\\1", html.escape(value, quote=False)
    ).replace(":", "&#58;")


def usable_url(value):
    if not isinstance(value, str):
        return ""
    try:
        u = urlsplit(value)
        if (
            u.scheme == "https"
            and u.hostname
            and not u.username
            and not u.password
            and not any(ch.isspace() or ch in "<>()[]\\" for ch in value)
        ):
            return value
    except ValueError:
        pass
    return ""


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def index_uploads(store):
    folder = frozen_inputs(store)
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        name = path.relative_to(folder).as_posix()
        digest = file_digest(path)
        sid = "local-" + hashlib.sha256((name + digest).encode()).hexdigest()[:20]
        store.source(
            "plan",
            {
                "id": sid,
                "kind": "attachment",
                "origin": "local",
                "included": True,
                "title": name,
                "filename": name,
                "path": str(path.relative_to(store.project.folder)),
                "sha256": digest,
                "url": "",
                "status": "attached",
                "bytes": path.stat().st_size,
                "publisher": "Project attachment",
            },
        )


def study_folder(store):
    return store.project.folder / "research" / store.run


def study_inputs(store):
    supplied = study_folder(store) / "study-inputs"
    return supplied if supplied.is_dir() else frozen_inputs(store)


def freeze_sources(store):
    base = study_folder(store)
    final = base / "study-inputs"
    if final.is_dir():
        return final
    original = frozen_inputs(store)
    with tempfile.TemporaryDirectory(dir=base) as temp:
        staging = Path(temp) / "inputs"
        staging.mkdir()
        copy_inputs(original, staging)
        namespace = "retrieved"
        while (staging / namespace).exists():
            namespace += "-sources"
        files = len([p for p in staging.rglob("*") if p.is_file()])
        size = sum(p.stat().st_size for p in staging.rglob("*") if p.is_file())
        for record in store.run_sources():
            if (
                not record.get("included")
                or record.get("origin") == "local"
                or not record.get("sha256")
                or not record.get("path")
            ):
                continue
            origin = store.relative(record["path"])
            if (
                not origin.is_file()
                or origin.is_symlink()
                or file_digest(origin) != record["sha256"]
            ):
                raise ValueError(
                    "A cached source no longer matches its recorded bytes."
                )
            size += origin.stat().st_size
            files += 1
            if files > 256 or size > 64_000_000:
                raise ValueError(
                    "Combined research sources exceed the project input limit."
                )
            # Both directory and basename are engine-controlled, never source-supplied paths.
            key = hashlib.sha256(record["id"].encode()).hexdigest()[:10]
            target = staging / namespace / key / Path(origin.name).name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(origin.read_bytes())
            store.checkpoint(
                "source-registry",
                record["id"],
                {**record, "input_path": target.relative_to(staging).as_posix()},
            )
        staging.rename(final)
    return final


SECTION = re.compile(
    r"^(?:\d+[.)]?\s*)?(?:#+\s*)?(results?|findings|conclusions?|discussion|"
    r"interpretation|limitations?|methods?|methodology|background|introduction|"
    r"objectives?|abstract)(?:\s+and\s+(?:results?|discussion))?\s*[:.]?$",
    re.I,
)
RESULT_WORDS = re.compile(
    r"\b(found|results?|observed|reported|estimated|concluded|compared|experienced|"
    r"showed|associated|measured|preferred|perceived|described|expressed|identified|"
    r"supported|accepted|participants|respondents|increased|decreased)\b",
    re.I,
)
STOP_WORDS = {
    "does",
    "what",
    "which",
    "with",
    "that",
    "this",
    "from",
    "were",
    "using",
    "about",
    "report",
    "studies",
    "research",
    "study",
    "evidence",
    "their",
    "they",
    "have",
    "when",
}


REJECTS_RELEVANCE = re.compile(
    r"\b(?:irrelevant|unrelated|off[- ]topic)\b"
    r"|\b(?:do(?:es)? not|did not|cannot|can.t|fails? to|unable to)\s+(?:directly\s+)?(?:address|relate to|answer|support|substantiate|contain|provide)\s+(?:any |the |this |relevant |specific |sufficient |direct |substantive |information |evidence |about |on |for ){0,8}(?:question|claim|topic|findings?|evidence|information)\b"
    r"|\bno\s+(?:direct |relevant |substantive |supporting ){1,3}(?:evidence|finding|information|connection|relationship)\b",
    re.I,
)


PURPOSE_OR_METHOD = re.compile(
    r"^(?:the |this |our |we )?(?:study|research|trial|paper|analysis|review|project)?\s*"
    r"(?:aim(?:s|ed)? (?:to|at)|seek(?:s)? to|sought to|was designed to|was conducted (?:to|as|in)|"
    r"was undertaken to|was carried out|investigat(?:e|es|ed) whether|examin(?:e|es|ed) whether|"
    r"(?:used|employed|conducted|recruited|enrolled|interviewed|surveyed|collected)\b)"
    r"|^(?:we|this (?:study|paper|article)) (?:present|report|summari[sz]e|describe)s? "
    r"(?:the |our )?(?:findings|results|data).{0,110}\b(?:to|in order to) (?:better )?(?:understand|examine|assess|explore|evaluate|identify|investigate)"
    r"|\b(?:aim|purpose|objective|goal) (?:of (?:this|the|our) (?:study|work|analysis|research) )?(?:was|is) to\b"
    r"|\b(?:gathered|sought|collected) (?:insights?|information|data) (?:about|on|regarding|from)\b"
    r"|^(?:we|researchers|investigators) (?:assembled|conducted|ran|performed|interviewed|recruited|enrolled)\b"
    r"|\b(?:participants|respondents|patients|subjects) were (?:recruited|enrolled|interviewed|randomi[sz]ed|assigned)\b",
    re.I,
)
FINDING_RELATION = re.compile(
    r"\b(?:depend(?:s|ed|ent)? (?:on|upon)|associated with|because|conditional on|provided that|"
    r"(?:greater|lower|higher|more|less) (?:than|likely)|(?:would|could) be .{0,45} if|"
    r"preferred|reduced|increased|decreased|improved|worsened|predicted|was linked to)\b",
    re.I,
)


def purpose_or_method(sentence):
    # A clause reporting an actual result can follow a methods clause. Keep
    # the result if it explicitly states what was found in the same sentence.
    return bool(PURPOSE_OR_METHOD.search(sentence)) and not re.search(
        r"\b(?:and|but|which) (?:we )?(?:found|showed|revealed|observed|demonstrated)\b",
        sentence,
        re.I,
    )


def can_cite_passage(record):
    text = " ".join(str(record.get("text", "")).split()).strip()
    title = " ".join(str(record.get("title", "")).split()).strip()

    def normalize(value):
        return " ".join(re.findall(r"[^\W_]+", value.casefold()))

    if not text or (title and normalize(text) == normalize(title)):
        return False
    # Headings and metadata are useful for discovery but cannot be stand-alone findings.
    if SECTION.fullmatch(text) or re.match(
        r"^(?:#{1,6}\s|(?:doi|keywords?|affiliations?|authors?|publisher|copyright|issn|article (?:id|history))\s*[:=])",
        text,
        re.I,
    ):
        return False
    if all(
        purpose_or_method(sentence) for sentence in re.split(r"(?<=[.!?])\s+", text)
    ):
        return False
    if len(text.split()) < 6:
        return False
    # Publisher headers commonly lack final sentence punctuation. Exclude
    # them conservatively; direct result quotations must be complete prose.
    return bool(re.search(r"[.!?][\s\"'”)\]]*$", text))


def result_quotation(record):
    if not can_cite_passage(record):
        return False
    # A Results heading is context, not evidence; the sentence itself must say
    # what happened or what people observed, valued, or experienced.
    text = record["text"]
    if (
        record.get("section", "")
        .lower()
        .startswith(("method", "objective", "background", "introduction"))
    ):
        return False
    return bool(
        FINDING_RELATION.search(text)
        or re.search(
            r"\b(?:found|observed|reported|experienced|showed|preferred|valued|stated|"
            r"perceived|described|identified|explained|demonstrated|produced|estimated|"
            r"agreed|disagreed|indicated|expressed|revealed|positively|negatively)\b"
            r"|\b(?:no|little|greater|lower|higher) (?:significant |clear )?(?:difference|association|effect|change|risk)\b",
            text,
            re.I,
        )
    )


def topic_terms(text):
    return {w[:5] for w in set(re.findall(r"[a-z]{4,}", text.lower())) - STOP_WORDS}


def primary_quotations(records, question):
    # Prefer an article's on-topic findings over its discussion of background
    # conditions. Unstructured documents can still supply the best evidence.
    terms = topic_terms(question.partition("?")[0])
    selected = set()
    for source in dict.fromkeys(p["source"] for p in records):
        candidates = [p for p in records if p["source"] == source]
        primary = [
            p
            for p in candidates
            if p.get("section", "").startswith(("result", "finding", "conclusion"))
            and terms & topic_terms(p["text"])
        ]
        selected.update(p["id"] for p in primary or candidates)
    return selected


def ranked_passages(text, question, title="", publisher_title_first=False):
    terms = topic_terms(question)
    seeks_factors = bool(
        re.search(
            r"\b(?:factors|conditions|barriers|predictors|determines|drivers|influences)\b",
            question,
            re.I,
        )
    )
    section = "text"
    candidates = []
    for position, paragraph in enumerate(re.split(r"\n+", text.strip())):
        paragraph = " ".join(paragraph.split())
        if publisher_title_first and position == 0:
            continue
        if title and paragraph.casefold().strip(".: ") == title.casefold().strip(".: "):
            continue
        heading = SECTION.fullmatch(paragraph)
        if heading:
            section = heading.group(1).lower()
            continue
        if not paragraph or len(paragraph) < 36:
            continue
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\u201c])", paragraph)
        for line in sentences:
            if len(line) < 30:
                continue
            passage = line.strip()
            if len(passage) > 550:
                continue
            if not can_cite_passage({"text": passage, "title": title}):
                continue
            tokens = {w[:5] for w in re.findall(r"[a-z]{4,}", passage.lower())}
            overlap = len(terms & tokens)
            substance = bool(RESULT_WORDS.search(passage))
            outcome = section.startswith(
                ("result", "finding", "conclusion", "interpretation")
            )
            discussion = section == "discussion"
            methods = section.startswith(
                ("method", "introduction", "background", "objective")
            )
            score = (
                min(overlap, 5) * 2
                + (7 if seeks_factors and FINDING_RELATION.search(passage) else 0)
                + 9 * outcome
                + 4 * discussion
                + 4 * substance
                - 8 * methods
            )
            candidates.append((score, section, passage, len(candidates)))
    # Prioritize result-bearing passages while preserving coverage across sections.
    selected = []
    counts = {}
    for _ in range(7):
        remaining = [
            x
            for x in candidates
            if all(
                x[2] != r[2] and x[2] not in r[2] and r[2] not in x[2] for r in selected
            )
        ]
        if not remaining:
            break
        row = max(remaining, key=lambda r: (r[0] - 3 * counts.get(r[1], 0), -r[3]))
        counts[row[1]] = counts.get(row[1], 0) + 1
        selected.append(row)
    return [(section, p) for _, section, p, _ in selected]


def passages(store):
    from sift_engine import research_sources

    saved = store.restore("reading", "passages")
    if saved is not None:
        return [p for p in saved if can_cite_passage(p)]
    out = []
    question = store.project.info["question"]
    for src in store.run_sources():
        if (
            not src.get("included")
            or src.get("kind") == "dataset"
            or src.get("format") == "bibliography"
            or src.get("mime") == "application/pdf"
            or not src.get("path")
            or not src.get("sha256")
        ):
            continue
        path = store.relative(src["path"])
        if not path.is_file() or file_digest(path) != src["sha256"]:
            raise ValueError("A cited source no longer matches its frozen content.")
        if src.get("origin") == "local":
            if path.suffix.lower() not in {".txt", ".md", ".rst", ".text"}:
                continue
            with path.open("rb") as stream:
                text = stream.read(32_000).decode("utf-8", errors="replace")
        elif src.get("mime") in {"text/plain", "text/markdown"} and src.get("kind") in {
            "paper",
            "web",
            "attachment",
        }:
            with path.open("rb") as stream:
                text = stream.read(1_000_000).decode("utf-8-sig", errors="replace")
        else:
            text = research_sources.source_excerpt(
                store.project.folder, src, limit=16000
            )
        for section, passage in ranked_passages(
            text,
            question,
            src.get("title", ""),
            src.get("format") in {"atom-abstract", "jats"},
        ):
            out.append(
                {
                    "id": "P" + str(len(out) + 1),
                    "source": src["id"],
                    "title": src["title"][:180],
                    "text": passage,
                    "section": section,
                }
            )
            if len(out) >= 14:
                break
        if len(out) >= 14:
            break
    store.checkpoint("reading", "passages", out)
    return out


def source_receipts(store):
    records = {}
    base = study_folder(store)
    import os

    for rec in store.run_sources():
        if not rec.get("included") or not rec.get("sha256") or not rec.get("path"):
            continue
        key = rec["id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", key):
            continue
        file = store.relative(rec["path"])
        if not file.is_file() or file_digest(file) != rec["sha256"]:
            raise ValueError("Cannot cite a changed or missing source.")
        from urllib.parse import quote

        link = quote(os.path.relpath(file, (base / "sources").resolve()), safe="/")
        text = [
            "# " + markdown_text(rec["title"]),
            "",
            "[Frozen file](" + link + ")",
            "",
            "Content SHA-256: `" + rec["sha256"] + "`",
        ]
        url = usable_url(rec.get("url"))
        if url:
            text.extend(["", "[Publisher record](" + url + ")"])
        for f in ["publisher", "license", "retrieved_at", "quality"]:
            if rec.get(f):
                text.extend(
                    [
                        "",
                        f.replace("_", " ").capitalize() + ": " + markdown_text(rec[f]),
                    ]
                )
        write_text(base / "sources" / (key + ".md"), "\n".join(text) + "\n")
        records[key] = rec
    return records


def source_section(store, readings):
    records = source_receipts(store)
    refs = {row["id"]: row for row in store.restore("reading", "passages", [])}
    lines = []
    for reading in readings:
        ref = refs.get(reading["passage_id"])
        if not ref or not can_cite_passage(ref) or ref["source"] not in records:
            continue
        source = records[ref["source"]]
        cite = (
            "[" + markdown_text(source["title"]) + "](sources/" + source["id"] + ".md)"
        )
        lines.extend(
            [
                markdown_text(reading["interpretation"]),
                "",
                "> " + markdown_text(ref["text"]),
                "",
                cite,
                "",
            ]
        )
    if records:
        lines.extend(["## Sources", ""])
        for sid, rec in records.items():
            lines.append(
                "- [" + markdown_text(rec["title"]) + "](sources/" + sid + ".md)"
            )
    return lines
