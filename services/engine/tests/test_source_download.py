import asyncio
import hashlib
from types import SimpleNamespace
from uuid import uuid4

import httpx

from sift_engine import projects
from sift_engine.api import app
from sift_engine.lab import Lab
from sift_engine.research import Settings
from sift_engine.research_store import ResearchStore
from sift_engine.security import SESSION


def test_source_download_is_authenticated_scoped_and_hash_checked(
    tmp_path, monkeypatch
):
    async def check():
        lab = Lab(tmp_path)
        monkeypatch.setattr(projects, "lab", lab)
        pid = uuid4()
        project = lab.project(
            pid,
            SimpleNamespace(
                name="Imported study", question="Inspect the supplied measurements."
            ),
        )
        store = ResearchStore.create(project, Settings(action="start", sample=False))
        content = b"category,value\nA,2\n"
        filename = project.folder / "measurements.csv"
        filename.write_bytes(content)
        store.source(
            "plan",
            {
                "id": "local-table",
                "included": True,
                "title": "Measurements",
                "path": filename.name,
                "sha256": hashlib.sha256(content).hexdigest(),
            },
        )
        at = f"/projects/{pid}/research/source/local-table/file"
        headers = {"Authorization": "Bearer " + SESSION}
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                assert (await client.get(at)).status_code == 401
                response = await client.get(at, headers=headers)
                assert response.content == content and response.status_code == 200
                assert response.headers["content-disposition"].startswith("attachment;")
                assert (
                    await client.get(
                        at.replace("local-table", "unknown"), headers=headers
                    )
                ).status_code == 404
                filename.write_bytes(content + b"B,8\n")
                assert (await client.get(at, headers=headers)).status_code == 409
        finally:
            await lab.close()

    asyncio.run(check())
