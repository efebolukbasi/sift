"""Exercise the authenticated API, a real kernel and notebook persistence together."""

import hashlib
import sys
from uuid import uuid4

import nbformat
import pytest
from fastapi.testclient import TestClient

from sift_engine import agent
from sift_engine.api import app
from sift_engine.security import SESSION


@pytest.mark.skipif(
    sys.platform != "darwin", reason="requires the macOS kernel sandbox"
)
def test_live_experiment(monkeypatch, tmp_path):
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path))
    prompts = []

    async def scripted(config, system, prompt, limit):
        prompts.append(prompt)
        if len(prompts) == 1:
            return (
                "import time\nprint('first', flush=True)\ntime.sleep(.45)\nprint(sum(range(7)))",
                24,
            )
        assert "first" in prompt and "21" in prompt
        return '{"tool":"finish"}', 12

    monkeypatch.setattr(agent, "complete", scripted)
    pid = str(uuid4())
    base = f"/projects/{pid}"
    hdr = {"Authorization": "Bearer " + SESSION}
    with TestClient(app) as client:
        assert (
            client.post(
                "/projects",
                headers=hdr,
                json={
                    "id": pid,
                    "name": "Counts",
                    "question": "Sum the integers from zero through six.",
                },
            ).status_code
            == 200
        )
        with client.websocket_connect(base + "/live") as ws:
            ws.send_json({"token": SESSION})
            assert ws.receive_json()["state"] == "idle"
            data = {
                "kind": "compatible",
                "endpoint": "http://localhost:8080/v1",
                "model": "fixture",
            }
            assert client.post(base + "/run", headers=hdr, json=data).status_code == 202
            assert client.post(base + "/run", headers=hdr, json=data).status_code == 409
            streamed = False
            while True:
                snap = ws.receive_json()
                if snap["cells"] and snap["active_cell"]:
                    out = snap["cells"][0]["outputs"]
                    streamed |= bool(out and out[0].get("text") == "first\n")
                if snap["state"] in {"failed", "complete"}:
                    break
            assert snap["state"] == "complete", snap["events"]
            assert streamed
            cell = snap["cells"][0]
            assert [e["kind"] for e in snap["events"] if e["cell"] == cell["id"]] == [
                "write",
                "run",
                "output",
                "read",
                "finish",
            ]
            assert (
                cell["metadata"]["sift"]["code_hash"]
                == hashlib.sha256(cell["source"].encode()).hexdigest()
            )
        path = tmp_path / "projects" / pid / "experiment.ipynb"
        saved = nbformat.read(path, as_version=4)
        nbformat.validate(saved)
        assert saved.cells[0].outputs[0].text == "first\n21\n"
    with TestClient(app) as client:
        restored = client.get(base, headers=hdr).json()
        assert (
            restored["state"] == "complete" and restored["cells"][0]["id"] == cell["id"]
        )


@pytest.mark.skipif(sys.platform != "darwin", reason="requires isolated kernels")
def test_local_agent_repairs_an_actual_error_before_finish(monkeypatch, tmp_path):
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path))
    pid = str(uuid4())
    prompts = []

    async def respond(config, system, prompt, limit):
        prompts.append(prompt)
        if len(prompts) == 1:
            return "print(missing_sensor_value)", 6
        if len(prompts) == 2:
            assert "NameError" in prompt
            return "samples = [12, 18, 30]\nprint(sum(samples)/len(samples))", 18
        assert "20.0" in prompt
        return '{"tool":"finish"}', 5

    monkeypatch.setattr(agent, "complete", respond)
    headers = {"Authorization": "Bearer " + SESSION}
    base = "/projects/" + pid
    with TestClient(app) as api:
        api.post(
            "/projects",
            json={"id": pid, "name": "Repair", "question": "Find the mean."},
            headers=headers,
        ).raise_for_status()
        with api.websocket_connect(base + "/live") as ws:
            ws.send_json({"token": SESSION})
            api.post(
                base + "/run",
                headers=headers,
                json={
                    "kind": "compatible",
                    "endpoint": "http://localhost:8080/v1",
                    "model": "fixture",
                },
            ).raise_for_status()
            while True:
                state = ws.receive_json()
                if state["state"] in {"failed", "complete"}:
                    break
        assert state["state"] == "complete"
        failed, repaired = state["cells"]
        assert failed["metadata"]["sift"]["status"] == "error"
        assert repaired["outputs"][0]["text"] == "20.0\n"
