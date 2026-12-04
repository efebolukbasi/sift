"""Structured, role-scoped research tools and durable notebook evidence."""

import csv
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Literal
from uuid import uuid4

import nbformat
from pydantic import BaseModel, ConfigDict, Field

from sift_engine.research_store import KernelEvidenceError
from sift_engine.kernel import Kernel
from sift_engine.lab import Notebook
from sift_engine.responses import redact

STRATEGIES = {
    "favorite": "Favorite–longshot bias",
    "reversion": "Mean reversion",
    "momentum": "Near-resolution momentum",
    "calibration": "Calibration against base rates",
    "arbitrage": "Cross-market arbitrage",
}
METRICS = (
    "total_return",
    "sharpe",
    "sortino",
    "max_drawdown",
    "hit_rate",
    "trades",
    "turnover",
)


class Tool(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Hypothesis(Tool):
    strategy: str
    hypothesis: str
    success_metric: str
    weight: int = Field(ge=1, le=100)


class Plan(Tool):
    hypotheses: list[Hypothesis] = Field(min_length=2, max_length=5)
    rationale: str


class StudyPlan(Plan):
    hypotheses: list[Hypothesis] = Field(max_length=5)
    input_mode: Literal["provided", "analytical", "simulation", "insufficient"]
    common_score: str = Field(min_length=1, max_length=900)
    scope: str = Field(min_length=1, max_length=900)


class DatasetRecipe(Tool):
    source: str = Field(min_length=1, max_length=6000)
    assumptions: str = Field(min_length=1, max_length=900)


class StudyReview(Tool):
    decision: Literal["accept", "revise", "reject"]
    grounding: str
    comparability: str
    limitations: str
    instruction: str


class Backtest(Tool):
    variant: int = Field(ge=0, le=2)
    rationale: str


class CodeStudy(Tool):
    source: str = Field(max_length=10000)
    rationale: str


class Review(Tool):
    decision: Literal["accept", "revise", "reject"]
    leakage: str
    survivorship: str
    multiple_testing: str
    fills: str
    instruction: str


class Allocation(Tool):
    rationale: str
    follow_up: str


class Replication(Tool):
    check: str
    concern: str


class Synthesis(Tool):
    # The renderer resolves all quantities and directions from ledger values.
    evidence: list[str]
    caveats: list[
        Literal[
            "coverage", "execution", "multiple_testing", "dependence", "replication"
        ]
    ]


class TaskNotebook(Notebook):
    def __init__(self, store, node):
        self.store, self.node = store, node
        self.run_id = store.run
        self.folder = store.project.folder / "research" / store.run / "tasks" / node
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "notebook.ipynb"
        self.work = self.folder / "files"
        self.work.mkdir(exist_ok=True)
        self.kernel = Kernel(self.work)
        self.active_cell = None
        self.nb = (
            nbformat.read(self.path, as_version=4)
            if self.path.exists()
            else nbformat.v4.new_notebook(
                metadata={
                    "kernelspec": {
                        "name": "python3",
                        "display_name": "Python 3",
                        "language": "python",
                    }
                }
            )
        )
        with store.db:
            store.db.execute(
                "UPDATE research_nodes SET notebook=? WHERE run=? AND id=?",
                (str(self.path.relative_to(store.project.folder)), store.run, node),
            )

    def log(self, kind, title, detail="", cell=None):
        self.store.trace(
            self.node, kind, " · ".join(filter(None, (title, cell, detail)))
        )

    def pulse(self):
        self.store.project.pulse()

    def note(self, source):
        self.nb.cells.append(nbformat.v4.new_markdown_cell(redact(source)))
        self.save()

    async def measure(self, source, phase, data_hash, seed):
        mark = hashlib.sha256(
            json.dumps([source, phase, data_hash, seed]).encode()
        ).hexdigest()
        prior = self.store.restore(self.node, "captured-" + mark)
        cid = prior or mark[:32]
        receipt = self.folder / "captures" / (cid + ".ipynb")
        if receipt.exists():
            saved = nbformat.read(receipt, as_version=4)
            cell = next((c for c in saved.cells if c.id == cid), None)
            if (
                cell is None
                or cell.source != source
                or cell.metadata.sift.get("data_hash") != data_hash
                or cell.metadata.sift.get("phase") != phase
                or cell.metadata.sift.get("seed") != seed
            ):
                raise ValueError(
                    "The captured research notebook differs from its checkpoint."
                )
            if prior:
                return cell
        else:
            cell = next((c for c in self.nb.cells if c.id == cid), None)
            if cell is None:
                cell = nbformat.v4.new_code_cell(source=source, id=cid)
                self.nb.cells.append(cell)
            elif cell.source != source:
                raise ValueError(
                    "The checkpointed cell has changed. Start a new research run."
                )
            self.save()
            self.log("tool", "run_cell", cell=cell.id)
            try:
                await self.execute(cell.id)
            finally:
                await self.kernel.stop()
            if cell.metadata.sift.get("status") != "complete":
                errors = [
                    o.get("ename", "") + ": " + o.get("evalue", "")
                    for o in cell.outputs
                    if o.output_type == "error"
                ]
                raise KernelEvidenceError(
                    "Kernel rejected the research cell. "
                    + redact(" ".join(errors))[:600]
                )
            cell.metadata.sift.update(
                {"data_hash": data_hash, "seed": seed, "phase": phase}
            )
            self.save()
            write_text(receipt, nbformat.writes(self.nb))
        self.store.ingest(
            self.node,
            phase,
            receipt.relative_to(self.store.project.folder),
            cell,
            data_hash,
            seed,
        )
        self.store.checkpoint(self.node, "captured-" + mark, cell.id)
        return cell


def copy_inputs(origin, work):
    """Copy only regular project inputs; hash relative paths and exact content."""
    h = hashlib.sha256()
    size = count = 0
    if origin.is_symlink():
        raise ValueError("Project inputs must be a local directory.")
    for f in sorted(origin.rglob("*")):
        if (
            f.is_symlink()
            or not f.is_file()
            or not f.resolve().is_relative_to(origin.resolve())
        ):
            continue
        rel = f.relative_to(origin)
        count += 1
        expected_size = f.stat().st_size
        size += expected_size
        if size > 64_000_000 or count > 256:
            raise ValueError(
                "Project inputs exceed the research limit of 256 files or 64 MB."
            )
        target = work / rel
        if not target.resolve().is_relative_to(work.resolve()) or target.is_symlink():
            raise ValueError("Invalid research input destination.")
        target.parent.mkdir(parents=True, exist_ok=True)
        with f.open("rb") as src:
            contents = src.read(expected_size + 1)
        if len(contents) != expected_size:
            raise ValueError("An input changed while it was being copied.")
        target.write_bytes(contents)
        h.update(json.dumps(str(rel)).encode() + hashlib.sha256(contents).digest())
    return h.hexdigest()


def frozen_inputs(store):
    """Publish a run's original files atomically. Every retry uses the same bytes."""
    folder = store.project.folder / "research" / store.run
    folder.mkdir(parents=True, exist_ok=True)
    frozen = folder / "inputs"
    if not frozen.is_dir():
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staging = Path(tmp) / "inputs"
            staging.mkdir()
            copy_inputs(store.project.folder / "files", staging)
            staging.rename(frozen)
    return frozen


def inventory(folder):
    """Expose compact structural information without sending file records to the model."""
    files = sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink())
    entries = []
    remaining = 8000
    for f in files[:48]:
        item = {"path": f.relative_to(folder).as_posix(), "bytes": f.stat().st_size}
        try:
            suffix = f.suffix.lower()
            if suffix in {".tsv", ".csv"}:
                with f.open(encoding="utf-8-sig", newline="") as src:
                    reader = csv.reader(
                        [src.readline(32000)],
                        delimiter="\t" if suffix == ".tsv" else ",",
                    )
                    columns = next(reader, [])
                    item["columns"] = [name[:60] for name in columns[:16]]
                    item["column_count"] = len(columns)
            elif (
                suffix in {".json", ".jsonl", ".ndjson"} and f.stat().st_size <= 512_000
            ):
                with f.open(encoding="utf-8-sig") as src:
                    data = (
                        json.load(src)
                        if suffix == ".json"
                        else json.loads(src.readline())
                    )
                item["structure"] = type(data).__name__
                record = data[0] if isinstance(data, list) and data else data
                if isinstance(record, dict):
                    item["fields"] = [str(k)[:60] for k in list(record)[:16]]
        except (UnicodeError, ValueError, csv.Error, RecursionError):
            item["inspection"] = (
                "Schema could not be inferred; inspect this file in Python."
            )
        cost = len(json.dumps(item, ensure_ascii=False).encode())
        if cost > remaining:
            break
        remaining -= cost
        entries.append(item)
    return {
        "file_count": len(files),
        "files": entries,
        "omitted": len(files) - len(entries),
    }


INPUT_PROFILE = """from pathlib import Path
import csv
files = [p for p in sorted(Path('.').rglob('*')) if p.is_file()]
profile = {'input_files': len(files), 'input_bytes': sum(p.stat().st_size for p in files)}
for i, path in enumerate(files):
    if path.suffix.lower() in {'.csv', '.tsv'}:
        try:
            with path.open(encoding='utf-8-sig', newline='') as stream:
                rows = csv.reader(stream, delimiter=chr(9) if path.suffix.lower() == '.tsv' else ',')
                columns = next(rows, [])
                row_count = empty = irregular = 0
                for row in rows:
                    row_count += 1
                    empty += sum(not field.strip() for field in row)
                    irregular += len(row) != len(columns)
            profile.update({f'file_{i}_rows': row_count, f'file_{i}_columns': len(columns),
                            f'file_{i}_empty_fields': empty, f'file_{i}_irregular_rows': irregular})
        except (UnicodeError, csv.Error):
            profile[f'file_{i}_unreadable'] = 1
display({'application/json': profile}, raw=True)"""


def write_text(path, text):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_name(path.name + "." + str(uuid4()) + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def write_ledger_receipts(store):
    from sift_engine.study_sources import markdown_text

    evidence = store.ledger()
    folder = store.project.folder / "research" / store.run
    for m in evidence:
        source = Path(
            os.path.relpath(
                store.relative(m["notebook"]), (folder / "ledger").resolve()
            )
        )
        write_text(
            folder / "ledger" / (m["id"] + ".md"),
            f"# {markdown_text(m['metric'])}\n\nCaptured value: {m['value']}\n\n[Notebook]({source.as_posix()}) · cell `{m['cell']}` · run `{store.run}`\n\nCode SHA-256: `{m['code_hash']}`\n\nData SHA-256: `{m['data_hash']}`\n\nSeed: `{m['seed']}`\n\nPhase: {m['phase']}\n",
        )

    return evidence


def report(store, chosen, variants, replica, selection):
    from sift_engine.study_sources import markdown_text

    evidence = write_ledger_receipts(store)
    by_id = {m["id"]: m for m in evidence}
    rows = {n: {m["metric"]: m for m in evidence if m["node"] == n} for n in chosen}
    folder = store.project.folder / "research" / store.run

    def cite(m):
        value = m["value"]
        label = "undefined" if value is None else f"{value:.6g}"
        return f"[{label}](ledger/{m['id']}.md)"

    sample = bool(store.info()["sample"])
    sensor = not sample and store.project.info.get("starter") == "sensor"
    protocol = store.restore("plan", "protocol", {})
    mode = protocol.get("input_mode", "provided")
    lines = [
        "# " + ("Prediction market strategies" if sample else "Research findings"),
        "",
        "## Final holdout"
        if sample or sensor
        else "## Evaluation on the frozen inputs",
        "",
    ]
    if not sample:
        if sensor:
            lines.extend(
                [
                    "The evaluation uses the later timestamps of the bundled synthetic signal. Higher scores indicate lower mean absolute error.",
                    "",
                ]
            )
        elif mode == "simulation":
            lines.extend(
                [
                    "The study uses generated observations under the assumptions in the preparation notebook. Conclusions apply to that simulation.",
                    "",
                ]
            )
        elif mode == "analytical":
            lines.extend(
                [
                    "The study compares mathematical computations under the stated assumptions. These computations provide no independent empirical sample.",
                    "",
                ]
            )
        elif mode == "insufficient":
            lines.extend(
                [
                    "The available project inputs cannot answer this empirical question. Supply relevant observations and start a new study.",
                    "",
                ]
            )
        else:
            lines.extend(
                [
                    "The final run reuses the frozen project files. Its score measures performance on those files; independent generalization remains untested.",
                    "",
                ]
            )
        if protocol:
            lines.extend(
                [
                    "[Preregistered metric and study scope](tasks/plan/notebook.ipynb)",
                    "",
                ]
            )
        ordered = sorted(
            (
                m
                for m in evidence
                if m["node"] in chosen
                and m["metric"] == "score"
                and m["value"] is not None
            ),
            key=lambda m: -m["value"],
        )
        if ordered:
            top = [m for m in ordered if m["value"] == ordered[0]["value"]]
            lines.append(
                (
                    "Highest recorded score: "
                    if len(top) == 1
                    else "Tied highest recorded scores: "
                )
                + ", ".join(
                    markdown_text(chosen[m["node"]]) + " " + cite(m) for m in top
                )
                + "."
            )
            lines.append("")
    if not chosen:
        lines.extend(
            [
                "No candidate advanced to a completed final evaluation. The study is inconclusive.",
                "",
            ]
        )
        for n in store.nodes():
            if n["params"].get("operation") != "branch":
                continue
            origin = store.restore(n["id"], "reviewed_source", n["id"])
            observations = [
                m for m in store.ledger(origin) if m["metric"] in {"score", "sharpe"}
            ]
            if observations:
                lines.append(
                    "- "
                    + markdown_text(n["label"])
                    + " · development measurement only: "
                    + cite(observations[-1])
                )
        lines.append("")
    for nid, label in chosen.items():
        data = rows[nid]
        measure = data.get("total_return" if sample else "score")
        if not measure:
            continue
        if sample:
            value = measure["value"]
            shp = data.get("sharpe", {}).get("value")
            trades = data.get("trades", {}).get("value")
            outcome = (
                "No simulated fills"
                if not trades
                else "Positive holdout return and Sharpe"
                if value is not None and value > 0 and shp is not None and shp > 0
                else "Failed the positive risk-adjusted return criterion"
            )
            origin = store.node(nid)["params"]["source"]
            if not store.restore(origin, "accepted", False):
                outcome = (
                    "Critic rejected this candidate. Diagnostic control only. "
                    + outcome
                )
        else:
            outcome = "Measured score"
        lines.extend([f"### {markdown_text(label)}", "", outcome + ".", ""])
        lines.extend(
            f"- {markdown_text(k.replace('_', ' ').capitalize())} {cite(v)}"
            for k, v in data.items()
        )
        lines.append("")
    if store.ledger(replica):
        lines.extend(["## Replication", ""])
    for m in store.ledger(replica):
        if m["metric"] in ("total_return", "sharpe", "trades", "score"):
            lines.append(
                f"- {markdown_text(m['metric'].replace('_', ' ').capitalize())} {cite(m)}"
            )
    lines.extend(["", "## Search and limitations", ""])
    for m in store.ledger(variants):
        if m["metric"] == "variants_tried":
            lines.append("Variants tried across development branches: " + cite(m) + ".")
    caveats = {
        "coverage": "Resolved contracts with surviving observations can differ from the markets that were available to a trader.",
        "execution": "Displayed quotes can disappear before a fill. Historical depth, costs and fill assumptions limit simulated performance.",
        "multiple_testing": "Comparing several variants can inflate development scores. Holdout results were opened after the selection was frozen.",
        "dependence": "Related contracts can settle on the same event, so trades and returns are correlated.",
        "replication": "A clean-kernel rerun tests reproducibility under changed assumptions; it does not establish performance on future observations.",
    }
    if not sample:
        caveats = {
            "coverage": "Input coverage and selection limit which situations the result can describe.",
            "execution": "The result depends on the implementation, measurement assumptions and handling of missing values.",
            "multiple_testing": "Selecting among several approaches can inflate a development score.",
            "dependence": "Correlated observations can overstate the effective sample size.",
            "replication": "Repeating a calculation with a changed seed tests its computational stability. It supplies no new independent real observations.",
        }
    if sample:
        lines.append(
            "- The short holdout can magnify annualized ratios. Open inventory with stale bids is marked at zero until settlement. Compare the terminal bounds and settled profit alongside the marked return."
        )
    for caveat in dict.fromkeys(
        (
            ["coverage", "execution", "multiple_testing", "dependence"]
            if sample
            else ["coverage"]
            if not chosen
            else ["multiple_testing", "replication"]
        )
        + selection.caveats
    ):
        lines.append("- " + caveats[caveat])
    selected = [by_id[i] for i in dict.fromkeys(selection.evidence) if i in by_id]
    if selected:
        lines.extend(["", "## Selected evidence", ""])
        lines.extend(
            f"- {STRATEGIES.get(store.node(m['node'])['branch'], 'Research')} · {markdown_text(m['metric'])}: {cite(m)}"
            for m in selected[:8]
        )
    if sample:
        lines.extend(
            [
                "",
                "Backtested results do not guarantee future returns. Prediction-market access depends on your jurisdiction.",
            ]
        )
    text = "\n".join(lines) + "\n"
    write_text(folder / "report.md", text)
    with store.db:
        store.db.execute(
            "UPDATE research_runs SET report=? WHERE id=?", (text, store.run)
        )
    return text


class LeadPlan(Tool):
    mode: Literal[
        "empirical",
        "descriptive",
        "computational",
        "benchmark",
        "event_panel",
        "analytical",
        "simulation",
        "literature",
        "mixed",
    ]
    plan: str = Field(min_length=1, max_length=1200)
    dataset_query: str = Field(max_length=240)
    paper_query: str = Field(max_length=240)
    web_query: str = Field(max_length=240)


class SourceChoice(Tool):
    source_id: str
    reason: str = Field(min_length=1, max_length=320)


class SourceSelection(Tool):
    selected: list[SourceChoice] = Field(max_length=2)
    rejected: list[SourceChoice] = Field(max_length=12)


class Reading(Tool):
    passage_id: str
    interpretation: str = Field(min_length=1, max_length=460)


class Readings(Tool):
    findings: list[Reading] = Field(max_length=5)
    limitation: str = Field(min_length=1, max_length=550)


class ReadingCheck(Tool):
    accepted: list[str] = Field(max_length=5)
    limitation: str = Field(min_length=1, max_length=550)


class Quotation(Tool):
    passage_id: str
    reason: str = Field(min_length=1, max_length=400)
