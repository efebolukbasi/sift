"""Explicit paid wage-panel verification, launched by the fixed Rust keychain test."""

import csv
import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
from collections import Counter
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from uuid import UUID, uuid4

# Python -I omits the script directory. Load the tracked sibling transport helpers.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from openai_live_sample import (  # noqa: E402
    CITATION,
    TERMINAL,
    VerificationError,
    check_private_workspace,
    full_trace,
    require,
    send,
    sidecar,
    verify_notebooks,
)

STUDY = HERE.parents[2] / "docs/studies/minimum-wage"
PROJECT_CAP = Decimal("3.00")
FULL_CAP = Decimal("2.91")
NANOS = Decimal(1_000_000_000)
# Standard USD per million tokens, in uncached input / cached input / output order.
TARIFF = {
    "gpt-5.4": (Decimal("2.50"), Decimal("0.25"), Decimal("15")),
    "gpt-5.4-mini": (Decimal("0.75"), Decimal("0.075"), Decimal("4.50")),
}
ROLES = (
    "pi",
    "discovery",
    "literature",
    "branch",
    "critic",
    "replicator",
    "synthesizer",
)


def write_json(path, value):
    temporary = path.with_suffix(".part")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def dollars(value):
    value = Decimal(str(value))
    require(value.is_finite() and value >= 0, "Invalid recorded spending.")
    return value


def tsv(path, columns, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def reconcile(run, previous, seen):
    nodes = {n["id"]: n for n in run["nodes"]}
    require(len(nodes) == len(run["nodes"]), "Duplicate task IDs.")
    by_node, counts, rows = Counter(), Counter(), []
    for c in run["calls"]:
        status, model, node = c["status"], c["model"], c["node"]
        require(
            status in {"billed", "rejected"} and node in nodes and model in TARIFF,
            "A call was unsettled, unpriced, or outside the recorded task graph.",
        )
        charged = dollars(c["cost"])
        maximum = dollars(c["maximum"])
        require(charged <= maximum, "A settled charge exceeded its reservation.")
        response = c["response"] or ""
        inputs, cached, outputs = (
            c[k] for k in ("input_tokens", "cached_tokens", "output_tokens")
        )
        base, discount, output = TARIFF[model]
        if status == "billed":
            require(
                re.fullmatch(r"resp_[A-Za-z0-9_-]{4,200}", response)
                and response not in seen,
                "Missing or duplicate provider response ID.",
            )
            seen.add(response)
            require(
                all(type(n) is int and n >= 0 for n in (inputs, cached, outputs))
                and cached <= inputs,
                "Invalid provider token counts.",
            )
            computed = (
                (inputs - cached) * base + cached * discount + outputs * output
            ) / 1_000_000
            counts[node] += 1
        else:
            require(
                not response and inputs is None and cached is None and outputs is None,
                "Unexpected usage on a rejected attempt.",
            )
            computed = Decimal(0)
        require(
            computed == charged,
            "The tariff and response usage disagree with the recorded cost.",
        )
        by_node[node] += computed
        rows.append(
            [
                node,
                nodes[node]["role"],
                model,
                status,
                response,
                inputs,
                cached,
                outputs,
                base,
                discount,
                output,
                f"{maximum:.9f}",
                f"{computed:.9f}",
                f"{charged:.9f}",
            ]
        )
    total = sum(by_node.values(), Decimal(0))
    require(
        total == dollars(run["spent"])
        and previous + total == dollars(run["project_spent"])
        and dollars(run["project_cap"]) == PROJECT_CAP
        and total <= dollars(run["run_cap"])
        and previous + total <= PROJECT_CAP
        and run["reserved"] == run["unconfirmed"] == 0,
        "Run and project totals do not reconcile to their call records.",
    )
    task_rows = [
        [n["id"], n["role"], n["state"], counts[n["id"]], f"{by_node[n['id']]:.9f}"]
        for n in run["nodes"]
    ]
    return total, rows, task_rows


def capped_limit(first):
    # Price the first Lead reservation at the mini rate and allow for the previous
    # run's shared memory, which is nested JSON in the Responses input. Later
    # branch calls use full-model pricing. Both runs retain the same project cap.
    lead = first["calls"][0]
    require(
        lead["node"] == "plan" and lead["model"] == "gpt-5.4",
        "Unexpected first reservation.",
    )
    memory = json.dumps(
        json.dumps(first["memory"][:12], ensure_ascii=False), ensure_ascii=False
    ).encode()
    reserve = (
        dollars(lead["maximum"]) * Decimal("0.3")
        + Decimal(len(memory) + 64) * Decimal(750) / NANOS
    )
    limit = reserve.quantize(Decimal("0.001"), rounding=ROUND_CEILING)
    require(
        0 < limit <= Decimal("0.09"),
        "The capped replay would require an unexpectedly large reservation.",
    )
    return limit


def verify_full(project, run):
    folder, report, evidence = verify_notebooks(project, run)
    citations = CITATION.findall(report)
    require(
        citations
        and all(
            i in evidence and (folder / "ledger" / (i + ".md")).is_file()
            for _, i in citations
        ),
        "Missing report citations or notebook receipts.",
    )
    branches = [n for n in run["nodes"] if n["id"].startswith("branch-")]
    require(
        len(branches) >= 3 and all(n["state"] == "complete" for n in branches),
        "Fewer than three approaches finished the panel comparison.",
    )
    require(
        any(
            n["role"] == "replicator" and n.get("verdict") == "reproduced"
            for n in run["nodes"]
        ),
        "A fresh kernel did not reproduce the winning approach.",
    )
    billed_nodes = {c["node"] for c in run["calls"] if c["status"] == "billed"}
    require(
        {n["role"] for n in run["nodes"] if n["id"] in billed_nodes}
        >= {"pi", "branch", "critic", "replicator", "synthesizer"},
        "The required roles did not all receive metered Responses.",
    )


def verify_trace(run, trace):
    received = Counter()
    for event in trace:
        if event["kind"] == "provider_response":
            body = json.loads(event["detail"])
            usage = body["response"]["usage"]
            received[
                (
                    event["node"],
                    usage["input_tokens"],
                    usage["input_tokens_details"]["cached_tokens"],
                    usage["output_tokens"],
                )
            ] += 1
    billed = Counter(
        (c["node"], c["input_tokens"], c["cached_tokens"], c["output_tokens"])
        for c in run["calls"]
        if c["status"] == "billed"
    )
    require(
        received == billed,
        "Terminal Responses usage does not match the per-task call records.",
    )
    require(
        Counter(e["node"] for e in trace if e["kind"] == "request")
        == Counter(c["node"] for c in run["calls"]),
        "The dispatch trace and attempts differ.",
    )
    for node in (n for n in run["nodes"] if n["state"] == "blocked"):
        reasons = [
            e["seq"]
            for e in trace
            if e["node"] == node["id"]
            and e["kind"] == "state"
            and e["detail"] == node["detail"]
        ]
        require(
            reasons
            and not any(
                e["node"] == node["id"]
                and e["kind"] == "request"
                and e["seq"] > reasons[-1]
                for e in trace
            ),
            "The blocked task has no matching refusal or dispatched after refusal.",
        )


def execute(
    binary, root, data, pid, key, label, limit, previous, seen, panel, question
):
    output = root / label
    output.mkdir()
    base = "/projects/" + pid
    roles = {r: "gpt-5.4-mini" for r in ROLES}
    roles.update(
        {"pi": "gpt-5.4", "critic": "gpt-5.4"}
        if label == "full"
        else {"branch": "gpt-5.4", "critic": "gpt-5.4"}
    )
    with sidecar(binary, data) as client:
        if label == "full":
            send(
                client,
                key,
                "/projects",
                {
                    "id": pid,
                    "name": "Minimum wage and teen employment",
                    "question": question,
                },
            )
            attached = client.post(
                base + "/inputs",
                params={"name": "panel.csv"},
                content=panel,
                headers={"Content-Type": "application/octet-stream"},
            )
            require(
                attached.is_success and key not in attached.content,
                "Could not attach the public panel.",
            )
        project = send(client, key, base)
        require(
            project["question"] == question
            and (data / "projects" / pid / "files/panel.csv").read_bytes() == panel,
            "A project does not match the public study inputs.",
        )
        require(
            (label == "full" and project["research"] is None)
            or (
                label == "capped"
                and project["research"]["state"] == "complete"
                and dollars(project["research"]["project_spent"]) == previous
            ),
            "Unexpected existing run.",
        )
        started = send(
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
                    "sample": False,
                    "source_access": "attachments_only",
                    "roles": roles,
                    "run_cap": float(limit),
                    "project_cap": float(PROJECT_CAP),
                },
            },
        )
        rid = str(UUID(started["id"]))
        deadline = time.monotonic() + 40 * 60
        captured = False
        while time.monotonic() < deadline:
            project = send(client, key, base)
            run = project["research"]
            require(
                run["id"] == rid
                and dollars(run["run_cap"]) == limit
                and dollars(run["project_cap"]) == PROJECT_CAP,
                "Run identity or limits changed.",
            )
            committed = sum(
                dollars(run[k]) for k in ("spent", "reserved", "unconfirmed")
            )
            require(
                committed <= limit and dollars(run["project_spent"]) <= PROJECT_CAP,
                "A shared limit was exceeded.",
            )
            if (
                not captured
                and label == "full"
                and any(
                    n["role"] == "branch" and n["state"] == "running"
                    for n in run["nodes"]
                )
            ):
                write_json(output / "live-snapshot.json", project)
                captured = True
            if run["state"] in TERMINAL and not run["reserved"]:
                break
            require(
                not any(n["state"] == "approval" for n in run["nodes"]),
                "An operator approval is required.",
            )
            time.sleep(0.35)
        else:
            raise VerificationError(
                "The run timed out. Inspect the retained project before further spending."
            )
        write_json(output / "snapshot.json", project)
        trace = full_trace(client, key, base + "/research")
        write_json(output / "trace.json", trace)
        verify_trace(run, trace)
        total, calls, tasks = reconcile(run, previous, seen)
        tsv(
            output / "calls.tsv",
            [
                "task",
                "role",
                "model",
                "status",
                "response_id",
                "input_tokens",
                "cached_tokens",
                "output_tokens",
                "input_usd_per_million",
                "cached_usd_per_million",
                "output_usd_per_million",
                "maximum_usd",
                "recomputed_usd",
                "recorded_usd",
            ],
            calls,
        )
        tsv(
            output / "nodes.tsv",
            ["task", "role", "state", "billed_calls", "confirmed_usd"],
            tasks,
        )
        write_json(
            output / "cost.json",
            {
                "run": rid,
                "project": pid,
                "state": run["state"],
                "run_cap_usd": str(limit),
                "shared_project_cap_usd": str(PROJECT_CAP),
                "usage_cost_usd": f"{total:.9f}",
                "prior_project_usage_usd": f"{previous:.9f}",
                "project_usage_usd": f"{previous + total:.9f}",
                "reserved_usd": run["reserved"],
                "unconfirmed_usd": run["unconfirmed"],
                "basis": "Responses token usage at the app's standard tariff. Account invoice, credits and taxes are not verified.",
            },
        )
        if label == "full":
            require(
                run["state"] == "complete" and total > 0,
                "The full paid study did not complete.",
            )
            verify_full(data / "projects" / pid, run)
        else:
            blocked = [n for n in run["nodes"] if n["state"] == "blocked"]
            require(
                run["state"] == "budget_limited"
                and blocked
                and any("Run cap" in n["detail"] for n in blocked),
                "The second run did not stop at its own run cap.",
            )
        return run, total


def main():
    require(
        len(sys.argv) == 3 and not os.environ.get("CI") and not sys.stdin.isatty(),
        "Use the ignored Cargo wage-panel test.",
    )
    binary, parent = (Path(v).resolve() for v in sys.argv[1:])
    require(
        binary.is_file() and os.access(binary, os.X_OK),
        "Build the current macOS app first.",
    )
    source = HERE.parent / "sift_engine"
    require(
        binary.stat().st_mtime >= max(p.stat().st_mtime for p in source.rglob("*.py")),
        "Rebuild the packaged engine after the latest engine edit.",
    )
    panel = (STUDY / "panel.csv").read_bytes()
    question = (STUDY / "question.txt").read_text().strip()
    rows = csv.DictReader(io.StringIO(panel.decode()))
    require(
        {"event_id", "event_year", "unit", "role", "neighboring", "year", "outcome"}
        <= set(rows.fieldnames or [])
        and any(row["role"] == "treated" for row in rows)
        and 0 < len(panel) <= 16 * 1024**2
        and 0 < len(question) <= 2000
        and json.loads((STUDY / "source-manifest.json").read_bytes()),
        "Incomplete public panel, question, or source manifest.",
    )
    key = sys.stdin.buffer.read(8193)
    require(0 < len(key) <= 8192, "Missing keychain input.")
    parent.mkdir(parents=True, exist_ok=True)
    root = parent / "wage-panel"
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        raise VerificationError(
            "This review already exists. Inspect its results before further spending."
        ) from None
    data = root / "lab"
    data.mkdir(mode=0o700)
    pid = str(uuid4())
    print(f"Private verification workspace: {root}", flush=True)
    write_json(
        root / "study.json",
        {
            "project": pid,
            "question": question,
            "panel_sha256": hashlib.sha256(panel).hexdigest(),
        },
    )
    seen = set()
    try:
        first, spent = execute(
            binary,
            root,
            data,
            pid,
            key,
            "full",
            FULL_CAP,
            Decimal(0),
            seen,
            panel,
            question,
        )
        # Both sidecars are stopped during the copy, so this frozen workspace can
        # reopen the full report even after the shared project's capped run.
        shutil.copytree(data, root / "full/lab")
        small = capped_limit(first)
        require(
            spent + small <= PROJECT_CAP,
            "Insufficient unused project budget for the capped run.",
        )
        _, second = execute(
            binary, root, data, pid, key, "capped", small, spent, seen, panel, question
        )
    finally:
        check_private_workspace(root, key)
    print(
        f"Full usage cost ${spent:.9f}; capped usage cost ${second:.9f}; shared total ${spent + second:.9f}.",
        flush=True,
    )


if __name__ == "__main__":
    try:
        main()
    except VerificationError as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit(
            "Verification could not finish. Inspect the retained workspace and packaged engine."
        )
