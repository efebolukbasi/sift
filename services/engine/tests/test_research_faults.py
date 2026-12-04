"""Durable research outcomes after worker loss and an approved source failure."""

import asyncio
import socket
import sys
from types import SimpleNamespace
from uuid import uuid4

import nbformat
import pytest

from sift_engine import orchestrator, public_fetch, research_sources
from sift_engine.lab import Lab
from sift_engine.orchestrator import Runner
from sift_engine.providers import Connection
from sift_engine.research import Command, Request, Settings, control, start
from sift_engine.research_store import ResearchStore

LOCAL = Connection(kind="compatible", endpoint="http://127.0.0.1/v1", model="local")


def study(root, name, question):
    lab = Lab(root)
    project = lab.project(uuid4(), SimpleNamespace(name=name, question=question))
    store = ResearchStore.create(project, Settings(action="start", sample=False))
    store.checkpoint("lead", "provider", {"local": True, "model": LOCAL.model})
    store.add("plan", "pi", "Plan the study")
    store.state("plan", "complete", "Study plan saved.")
    return lab, store


def schedule(store):
    runner = Runner(store, LOCAL)
    store.project.research_runner = runner
    runner.main = asyncio.create_task(runner.schedule())
    return runner


def restored_snapshot(root, project_id, run_id):
    lab = Lab(root)
    try:
        return ResearchStore(lab.project(project_id), run_id).snapshot()
    finally:
        asyncio.run(lab.close())


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS kernel confinement")
def test_kernel_death_during_measurement(tmp_path, monkeypatch):
    lab, store = study(
        tmp_path,
        "Sensor observations",
        "Inspect the temperature observations in the supplied table.",
    )
    inputs = store.project.folder / "files"
    inputs.mkdir()
    (inputs / "observations.csv").write_text(
        "station,temperature_c\nNorth,12\nSouth,18\n"
    )
    store.add(
        "table-profile",
        "discovery",
        "Inspect observed tables",
        ["plan"],
        {"operation": "table_profile"},
    )
    store.add(
        "report",
        "synthesizer",
        "Report measured findings",
        ["table-profile"],
        {"operation": "table_report"},
    )
    # Emit an actual partial result, then keep the cell active for deterministic fault injection.
    monkeypatch.setattr(
        orchestrator,
        "TABLE_PROFILE",
        "import csv, time\nwith open('observations.csv') as f: counted = len(list(csv.DictReader(f)))\n"
        "display({'application/json': {'partial_count': counted}}, raw=True)\ntime.sleep(3)\n"
        + orchestrator.TABLE_PROFILE,
    )
    pid, rid = store.project.id, store.run

    async def check():
        runner = schedule(store)
        try:
            async with asyncio.timeout(40):
                while True:
                    if runner.main.done():
                        pytest.fail(
                            f"Worker did not reach the injected fault: {store.node('table-profile')['detail']}"
                        )
                    book = runner.books.get("table-profile")
                    if (
                        book
                        and book.active_cell
                        and book.cell(book.active_cell).outputs
                    ):
                        break
                    await asyncio.sleep(0.02)
            worker = book.kernel.process
            worker.kill()
            async with asyncio.timeout(8):
                await runner.main
            assert worker.returncode == -9
            assert not runner.active and store.project.research_runner is None
            cell = nbformat.read(book.path, as_version=4).cells[-1]
            assert cell.outputs[0].data["application/json"] == {"partial_count": 2}
            assert cell.metadata.sift.status == "interrupted"
            assert "during cell execution (signal 9)" in cell.metadata.sift.reason
            assert not (book.folder / "captures").exists()
            return cell.id
        finally:
            await lab.close()

    interrupted_id = asyncio.run(check())
    snap = restored_snapshot(tmp_path, pid, rid)
    nodes = {n["id"]: n for n in snap["nodes"]}
    assert snap["state"] == "failed" and nodes["table-profile"]["state"] == "error"
    assert "during cell execution (signal 9)" in nodes["table-profile"]["detail"]
    assert nodes["table-profile"]["progress"] == nodes["table-profile"]["detail"]
    assert (
        nodes["plan"]["state"] == "complete" and nodes["report"]["state"] == "pending"
    )
    assert snap["ledger"] == [] and snap["calls"] == [] and not snap["report"]

    async def retry():
        reopened = Lab(tmp_path)
        monkeypatch.setattr("sift_engine.research.workspace", lambda: reopened)
        try:
            cfg = Settings(action="resume", sample=False)
            assert await start(pid, Request(connection=LOCAL, settings=cfg)) == {
                "id": rid
            }
            runner = reopened.project(pid).research_runner
            async with asyncio.timeout(40):
                await runner.main
            result = runner.s.snapshot()
            assert result["state"] == "complete" and result["calls"] == []
            assert {entry["cell"] for entry in result["ledger"]} == {interrupted_id}
            assert (
                next(n for n in result["nodes"] if n["id"] == "table-profile")["state"]
                == "complete"
            )
        finally:
            await reopened.close()

    asyncio.run(retry())


@pytest.mark.skipif(
    sys.platform != "darwin", reason="requires a real evidence-coverage kernel"
)
@pytest.mark.parametrize(
    "with_good_source", [False, True], ids=["missing-only", "partial"]
)
def test_dead_attached_url_is_excluded_from_evidence(
    tmp_path, monkeypatch, with_good_source
):
    lab, store = study(
        tmp_path, "Field survey sources", "Review the supplied field survey."
    )
    missing = research_sources.register_attachment(
        store.project.folder, "https://example.org/studies/missing.txt", "Field survey"
    )
    sources = [missing]
    if with_good_source:
        sources.append(
            research_sources.register_attachment(
                store.project.folder,
                "https://example.org/studies/notes.txt",
                "Field notes",
            )
        )
    for rec in sources:
        store.source("attachments", rec)
    store.add(
        "attachments",
        "discovery",
        "Read attached links",
        ["plan"],
        {"operation": "attachments", "ids": [rec["id"] for rec in sources]},
    )
    store.add(
        "report",
        "synthesizer",
        "Synthesize cited findings",
        ["attachments"],
        {"operation": "literature_report"},
    )
    pid, rid = store.project.id, store.run
    monkeypatch.setattr("sift_engine.research.workspace", lambda: lab)
    # A connected socket pair supplies real HTTP responses at the transport boundary.
    # No public DNS, remote service or credential is needed.
    replies = [b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n"]
    if with_good_source:
        body = b"Field notes from the supplied survey.\n"
        replies.append(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: "
            + str(len(body)).encode()
            + b"\r\n\r\n"
            + body
        )
    peers = []

    def connect(host, end):
        assert host == "example.org"
        client, peer = socket.socketpair()
        peers.append(peer)
        peer.sendall(replies[len(peers) - 1])
        return client

    monkeypatch.setattr(public_fetch, "_connect_public", connect)

    async def check():
        runner = schedule(store)
        try:
            async with asyncio.timeout(6):
                for index, rec in enumerate(sources):
                    while store.node("attachments")["state"] != "approval":
                        await asyncio.sleep(0.01)
                    prompt = store.restore("attachments", "network_request")
                    assert prompt["requests"][0]["url"] == rec["url"]
                    assert len(peers) == index
                    await control(
                        pid,
                        Command(
                            node="attachments",
                            action="approve",
                            request_id=prompt["id"],
                        ),
                    )
                await runner.main
            assert len(peers) == len(sources)
            for peer, rec in zip(peers, sources):
                assert peer.recv(4096).startswith(
                    f"GET /studies/{rec['url'].rsplit('/', 1)[1]} HTTP/1.1\r\n".encode()
                )
            # A later catalog or Lead replay can encounter the original proposal again.
            store.source("attachments", missing)
        finally:
            for peer in peers:
                peer.close()
            await lab.close()

    asyncio.run(check())
    snap = restored_snapshot(tmp_path, pid, rid)
    node = next(n for n in snap["nodes"] if n["id"] == "attachments")
    receipt = next(r for r in snap["sources"] if r["id"] == missing["id"])
    assert receipt["status"] == "unavailable" and "HTTP 404" in receipt["reason"]
    assert not any(receipt.get(k) for k in ["included", "path", "sha256"])
    assert any(
        x["kind"] == "source_error" and receipt["url"] in x["detail"]
        for x in snap["trace"]
    )
    assert snap["state"] == "complete" and snap["calls"] == []
    # No failed source becomes study evidence. The live verdict cites the kernel's
    # honest zero count of available prior result receipts.
    assert [(m["node"], m["metric"], m["value"]) for m in snap["ledger"]] == [
        ("report", "prior ledger measurements", 0)
    ]
    assert snap["conclusion"]["verdict"] == "Inconclusive"
    assert snap["conclusion"]["evidence"] == [snap["ledger"][0]["id"]]
    assert missing["id"] not in snap["report"] and missing["url"] not in snap["report"]
    if with_good_source:
        assert node["state"] == "complete"
        assert f"sources/{sources[1]['id']}.md" in snap["report"]
    else:
        assert node["state"] == "rejected" and "HTTP 404" in node["detail"]
        assert node["detail"] == node["progress"] and receipt["url"] in node["detail"]
        assert "does not support a defensible answer" in snap["report"]
