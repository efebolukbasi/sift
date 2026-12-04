"""Local paid verification driver. The ignored Rust test owns its private input pipe."""

import contextlib
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import httpx

QUESTION = (
    "Which systematic strategies would have produced positive risk-adjusted returns on "
    "resolved prediction markets, after realistic fees, spreads, and slippage?"
)
CAP = 5
CITATION = re.compile(r"\[([^\]\n]+)\]\(ledger/([a-f0-9-]{36})\.md\)")
TERMINAL = {"complete", "stopped", "failed", "budget_limited", "interrupted", "paused"}


class VerificationError(Exception):
    """Only fixed messages or validated numeric counters may be printed."""


def require(condition, message):
    if not condition:
        raise VerificationError(message)


@contextlib.contextmanager
def sidecar(binary, folder):
    with (
        subprocess.Popen(
            [binary],
            env={
                "SIFT_DATA_DIR": str(folder),
                "HOME": str(folder.parent),
                "PATH": "/usr/bin:/bin",
                "LANG": "en_US.UTF-8",
            },
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process,
        ThreadPoolExecutor(max_workers=1) as reader,
    ):
        try:
            raw = reader.submit(process.stdout.readline, 2049).result(timeout=60)
            require(0 < len(raw) <= 2048, "Invalid sidecar handshake.")
            ready = json.loads(raw)
            port, token = ready["port"], ready["token"]
            require(
                type(port) is int and 0 < port < 65536 and token,
                "Invalid readiness data.",
            )
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                headers={"Authorization": "Bearer " + token},
                trust_env=False,
                follow_redirects=False,
                timeout=60,
            ) as client:
                yield client
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def send(client, key, path, payload=None):
    response = client.get(path) if payload is None else client.post(path, json=payload)
    require(
        response.is_success, f"The local engine returned HTTP {response.status_code}."
    )
    require(key not in response.content, "The local API echoed a credential.")
    return response.json()


def write_summary(path, run):
    fields = (
        "spent",
        "reserved",
        "unconfirmed",
        "project_spent",
        "run_cap",
        "project_cap",
    )
    money = {field: float(run[field]) for field in fields}
    require(
        all(math.isfinite(value) and value >= 0 for value in money.values()),
        "Invalid cost.",
    )
    summary = {
        "run": str(UUID(run["id"])),
        "state": run["state"] if run["state"] in TERMINAL | {"running"} else "unknown",
        "billed_calls": sum(c["status"] == "billed" for c in run["calls"]),
        "ledger_entries": len(run["ledger"]),
        **money,
    }
    path.write_text(json.dumps(summary, indent=2) + "\n")
    require(money["run_cap"] == money["project_cap"] == CAP, "The limits changed.")
    require(
        money["spent"] + money["reserved"] + money["unconfirmed"] <= CAP + 1e-9
        and money["project_spent"] <= CAP + 1e-9,
        "The run exceeded a spending cap.",
    )


def full_trace(client, key, base):
    before, entries = None, []
    while True:
        page = send(
            client, key, base + "/trace" + (f"?before={before}" if before else "")
        )["trace"]
        if not page:
            return sorted(entries, key=lambda e: e["seq"])
        oldest = min(int(e["seq"]) for e in page)
        require(before is None or oldest < before, "Trace pagination did not advance.")
        before = oldest
        entries.extend(page)


def verify_execution(run, trace):
    nodes = {n["id"]: n for n in run["nodes"]}
    branches = {i for i, n in nodes.items() if n["role"] == "branch"}
    active = set()
    peak = 0
    for event in trace:
        node = event["node"]
        if node in branches and event["kind"] == "state":
            if event["detail"] == "Task dispatched":
                active.add(node)
            else:
                active.discard(node)
            peak = max(peak, len(active))
    require(peak >= 2, "Two branches never ran concurrently.")
    require(
        any(
            e["kind"] == "send_back" and nodes[e["node"]]["role"] == "critic"
            for e in trace
        ),
        "The Critic did not send a branch back.",
    )
    require(
        any(
            e["kind"] == "replication" and nodes[e["node"]]["role"] == "replicator"
            for e in trace
        ),
        "The Replicator did not complete its check.",
    )
    holdout = [
        m
        for m in run["ledger"]
        if m["phase"] == "holdout" and m["metric"] == "total_return"
    ]
    require(
        any(
            nodes[r["node"]]["role"] == "replicator"
            and nodes[b["node"]]["role"] == "branch"
            and nodes[r["node"]]["branch"] == nodes[b["node"]]["branch"]
            and r["data_hash"] == b["data_hash"]
            and r["seed"] != b["seed"]
            and r["notebook"] != b["notebook"]
            for r in holdout
            for b in holdout
        ),
        "Missing independent holdout captures with a changed seed for the replicated branch.",
    )
    billed = [c for c in run["calls"] if c["status"] == "billed"]
    require(
        not run["reserved"] and not run["unconfirmed"],
        "Unsettled provider calls remain.",
    )
    require(
        {nodes[c["node"]]["role"] for c in billed}
        >= {"pi", "branch", "critic", "replicator", "synthesizer"},
        "Missing metered OpenAI calls for an agent role.",
    )
    require(
        all(
            c["input_tokens"] > 0 and c["output_tokens"] > 0 and c["cost"] > 0
            for c in billed
        )
        and 0 < run["spent"] <= CAP
        and math.isclose(sum(c["cost"] for c in billed), run["spent"], abs_tol=1e-9)
        and math.isclose(run["spent"], run["project_spent"], abs_tol=1e-9),
        "The spend did not reconcile to OpenAI token usage.",
    )


def verify_notebooks(project, run):
    folder = (project / "research" / str(UUID(run["id"]))).resolve()
    report = (folder / "report.md").read_text()
    require(
        report == run["report"] and report.strip(),
        "The saved report differs from the live report.",
    )
    evidence = {m["id"]: m for m in run["ledger"]}
    books = {}
    for m in evidence.values():
        path = (project / m["notebook"]).resolve()
        require(
            path.is_relative_to(folder) and path.suffix == ".ipynb",
            "Unexpected notebook location.",
        )
        if path not in books:
            books[path] = {c["id"]: c for c in json.loads(path.read_bytes())["cells"]}
        cell = books[path][m["cell"]]
        source = "".join(cell["source"])
        meta = cell["metadata"]["sift"]
        require(
            m["run"] == run["id"]
            and meta["status"] == "complete"
            and m["code_hash"] == hashlib.sha256(source.encode()).hexdigest()
            and re.fullmatch("[a-f0-9]{64}", m["data_hash"])
            and (meta["data_hash"], meta["seed"], meta["phase"])
            == (m["data_hash"], m["seed"], m["phase"])
            and len(
                [
                    out
                    for out in cell["outputs"]
                    if m["metric"] in out.get("data", {}).get("application/json", {})
                    and out["data"]["application/json"][m["metric"]] == m["value"]
                ]
            )
            == 1,
            "A ledger entry could not be traced to its executed notebook and output.",
        )
    return folder, report, evidence


def verify_evidence(project, run):
    folder, report, evidence = verify_notebooks(project, run)
    citations = CITATION.findall(report)
    require(
        citations and not re.search(r"\d", CITATION.sub("", report)),
        "An uncited number occurs in the report.",
    )
    for shown, identifier in citations:
        require(
            identifier in evidence
            and (folder / "ledger" / (identifier + ".md")).is_file(),
            "Broken evidence link.",
        )
        value = evidence[identifier]["value"]
        # The report renders six significant digits.
        require(
            shown == "undefined"
            if value is None
            else math.isclose(float(shown), value, rel_tol=5.1e-6),
            "A report value differs from its cited ledger entry.",
        )


def check_private_workspace(root, key):
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as source:
            overlap = b""
            while block := source.read(65536):
                require(
                    key not in overlap + block,
                    "A workspace artifact contains the provider credential.",
                )
                overlap = (overlap + block)[-(len(key) - 1) :] if len(key) > 1 else b""


def main():
    require(
        not os.environ.get("CI") and not sys.stdin.isatty() and len(sys.argv) == 3,
        "Use the ignored local Cargo test.",
    )
    binary, parent = map(Path, sys.argv[1:])
    key = sys.stdin.buffer.read(8193)
    require(0 < len(key) <= 8192, "Missing keychain input.")
    parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="sift-openai-", dir=parent)).resolve()
    data = root / "lab"
    data.mkdir(mode=0o700)
    print(f"Verification workspace: {root}", flush=True)
    pid = str(uuid4())
    base = f"/projects/{pid}"
    try:
        with sidecar(binary, data) as client:
            project = send(
                client,
                key,
                "/projects",
                {
                    "id": pid,
                    "name": "Prediction market strategies",
                    "question": QUESTION,
                },
            )
            require(
                "research" in project,
                "Rebuild the app bundle with the research scheduler.",
            )
            send(
                client,
                key,
                base + "/research",
                {
                    "connection": {
                        "kind": "openai",
                        "endpoint": "https://api.openai.com/v1",
                        "model": "gpt-5.4-mini",
                        "key": key.decode(),
                    },
                    "settings": {
                        "action": "start",
                        "sample": True,
                        "run_cap": CAP,
                        "project_cap": CAP,
                    },
                },
            )
            deadline = time.monotonic() + 30 * 60
            while time.monotonic() < deadline:
                run = send(client, key, base)["research"]
                write_summary(root / "verification.json", run)
                if run["state"] == "complete":
                    break
                require(
                    run["state"] == "running",
                    "The run stopped. Inspect its retained local trace and spend.",
                )
                require(
                    not any(n["state"] == "approval" for n in run["nodes"]),
                    "A call requires explicit approval.",
                )
                time.sleep(1)
            else:
                raise VerificationError(
                    "Run timed out. Inspect the retained workspace before retrying."
                )
            verify_execution(run, full_trace(client, key, base + "/research"))
            verify_evidence(data / "projects" / pid, run)
    finally:
        check_private_workspace(root, key)
    print(
        f"Verified {len(run['ledger'])} ledger entries. OpenAI spend: ${float(run['spent']):.9f}",
        flush=True,
    )


if __name__ == "__main__":
    try:
        main()
    except VerificationError as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit(
            "Verification could not finish. Inspect the local workspace and bundle."
        )
