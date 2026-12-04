from fastapi.testclient import TestClient

from sift_engine.api import app


def test_health_and_execution_boundary():
    with TestClient(app) as client:
        assert client.get("/health").json() == {
            "service": "sift-engine",
            "status": "ready",
        }
        assert client.post("/execute", json={"code": "pass"}).status_code == 404
        assert client.get("/docs").status_code == 404
