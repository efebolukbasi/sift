import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from sift_engine import research
from sift_engine.lab import Lab


def test_project_models_persist_across_runs_and_restart(tmp_path, monkeypatch):
    mini, full = "gpt-5.4-mini", "gpt-5.4"
    first, second = uuid4(), uuid4()
    remote = dict(
        kind="openai", endpoint="https://api.openai.com/v1", key="offline", model=mini
    )
    local = dict(kind="compatible", endpoint="http://localhost:8080/v1", model="local")
    lab = Lab(tmp_path)
    monkeypatch.setattr(research, "workspace", lambda: lab)

    async def finish(runner):
        runner.s.run_state("complete")
        runner.s.project.research_runner = None

    monkeypatch.setattr(research.Runner, "schedule", finish)

    async def run(project, conn, *, action="start", **settings):
        request = research.Request(
            connection=conn, settings=dict(action=action, sample=False, **settings)
        )
        await research.start(project, request)
        await lab.project(project).research_runner.main
        return lab.project(project).snapshot()

    async def check():
        nonlocal lab
        for pid in (first, second):
            lab.project(
                pid, SimpleNamespace(name="Research", question="Compare the methods.")
            )
        selection = {"model": mini, "overrides": {"critic": full}}
        s = await run(first, remote, model_selection=selection)
        expected = {
            role: (full if role == "critic" else mini)
            for role in research.Roles.model_fields
        }
        assert s["model_selection"] == s["research"]["model_selection"] == selection
        assert s["research"]["roles"] == expected
        s = await run(first, local)
        assert s["model_selection"] == selection
        assert s["research"]["model_selection"] is None
        assert set(s["research"]["roles"].values()) == {"local"}
        await lab.close()
        lab = Lab(tmp_path)
        assert lab.project(first).snapshot()["model_selection"] == selection
        assert lab.project(second).snapshot()["model_selection"] is None
        s = await run(first, remote)
        assert s["research"]["roles"] == expected
        original_id = s["research"]["id"]
        research.latest(lab.project(first)).run_state("interrupted")
        s = await run(first, remote, action="resume", model_selection={"model": full})
        assert s["research"]["id"] == original_id and s["research"]["roles"] == expected
        s = await run(second, remote, roles={"pi": full, "critic": mini})
        assert (
            s["research"]["roles"]["pi"] == full
            and s["research"]["roles"]["critic"] == mini
        )
        assert s["model_selection"] is None
        s = await run(first, remote, model_selection={"model": full})
        assert set(s["research"]["roles"].values()) == {full}
        assert s["model_selection"] == {"model": full, "overrides": {}}

    try:
        asyncio.run(check())
    finally:
        asyncio.run(lab.close())


def test_project_model_override_groups():
    mini, full = "gpt-5.4-mini", "gpt-5.4"
    grouped = research.ProjectModels(
        model=mini, overrides={"workers": full, "lead": full}
    )
    roles = grouped.assignments().model_dump()
    assert {role for role, m in roles.items() if m == mini} == {"critic"}
    with pytest.raises(ValidationError):
        research.ProjectModels(model=mini, overrides={"worker": full})
