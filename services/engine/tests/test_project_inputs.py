import csv
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from sift_engine import projects, sensor_sample
from sift_engine.api import app
from sift_engine.security import SESSION


def test_project_data_import_and_idempotent_reattachment(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path))
    pid = str(uuid4())
    base = f"/projects/{pid}/inputs"
    headers = {"Authorization": "Bearer " + SESSION}
    form = {
        "id": pid,
        "name": "Commuting",
        "question": "How variable are travel times?",
    }
    payload = b"route,minutes\nlocal,12\nexpress,9\n"
    with TestClient(app) as api:
        api.post("/projects", headers=headers, json=form).raise_for_status()
        assert api.get(base).status_code == 401
        assert api.get(base, headers=headers).json() == {"files": []}
        headers["Content-Type"] = "application/octet-stream"

        def add(name, data):
            return api.post(base, headers=headers, params={"name": name}, content=data)

        first = add("travel.csv", payload)
        assert first.json() == {
            "files": [{"name": "travel.csv", "bytes": len(payload)}]
        }
        assert add("travel.csv", payload).json() == first.json()
        assert add("travel.csv", b"conflicting").status_code == 409
        assert add("../outside.csv", payload).status_code == 400
        assert add("binary.txt", bytes([255])).status_code == 400
        assert add("hidden.json", ("Bearer " + uuid4().hex).encode()).status_code == 400
        monkeypatch.setattr(projects, "INPUT_LIMIT", 4)
        assert add("large.txt", b"12345").status_code == 413
        assert api.get(base, headers=headers).json() == first.json()
        assert (
            tmp_path / "projects" / pid / "files/travel.csv"
        ).read_bytes() == payload


def test_sensor_evaluation_uses_disjoint_timestamps_and_captured_error(
    tmp_path, monkeypatch
):
    sensor_sample.initialize(SimpleNamespace(folder=tmp_path))

    def read(path):
        with path.open() as stream:
            return list(csv.DictReader(stream))

    train = read(tmp_path / "files/development/sensor.csv")
    test = read(tmp_path / "files/evaluation/sensor.csv")
    assert int(train[-1]["time"]) < int(test[0]["time"])
    monkeypatch.chdir(tmp_path / "files/evaluation")
    captures = []

    def display(data, raw):
        assert raw
        captures.append(data["application/json"])

    exec(
        sensor_sample.evaluation("def estimate(values):\n    return values"),
        {"display": display},
    )
    assert captures[0]["mean_absolute_error"] > 0
    assert captures[0]["score"] == -captures[0]["unfiltered_mean_absolute_error"]
    assert captures[0]["samples"] == len(test)


def test_explicit_starter_survives_a_custom_question_and_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path))
    headers = {"Authorization": "Bearer " + SESSION}
    pid = str(uuid4())
    with TestClient(app) as api:
        draft = {
            "id": pid,
            "name": "Sensor robustness",
            "starter": "sensor",
            "question": "How does a median filter handle noise?",
        }
        assert (
            api.post("/projects", headers=headers, json=draft).json()["starter"]
            == "sensor"
        )
    with TestClient(app) as api:
        assert (
            api.get("/projects/" + pid, headers=headers).json()["starter"] == "sensor"
        )
        listing = api.get("/projects/" + pid + "/inputs", headers=headers).json()[
            "files"
        ]
        assert {f["name"] for f in listing} == {
            "sensor_tools.py",
            "development/sensor.csv",
            "evaluation/sensor.csv",
        }
