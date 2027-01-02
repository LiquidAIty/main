"""Focused recovery-operation contract tests."""

# Entity: TaskGraphs
# Relationship: Verifies the Main-only recovery MCP operation validates scope, confirmation and roster authority before delegating to native Hermes handlers.
# Entity: Tool Catalog
# Relationship: Verifies the single recovery operation exposes only the supported actions and does not add Force Running.
# Entity: Hermes
# Relationship: Verifies the Main-only Hermes recovery operation validates scope, explicit confirmation, authorized workers and native eligibility without live data.

import asyncio

import pytest

from app.application_tool_error import ApplicationToolError
from app.python_models import magnetic_recovery as recovery


def _status(native="running", root="t_00000000", assignee="worker"):
    return {"rootTaskId": root, "nativeStatus": native, "assignee": assignee}


def test_recovery_operation_is_one_main_grantable_tool():
    from app.python_models.tool_registry import operation_definition

    definition = operation_definition("agentgraph.recover")
    assert definition is not None
    assert definition.access == "write"
    assert definition.grant_eligible is True
    actions = definition.parameters_schema["properties"]["action"]["enum"]
    assert set(actions) == {
        "task", "workers", "run", "integrity",
        "reclaim", "unblock", "promote", "reassign",
        "nudge", "terminate", "repair",
    }
    assert "running" not in actions


def test_recovery_mutations_require_explicit_confirmation():
    for action in sorted(recovery.MUTATING):
        with pytest.raises(ApplicationToolError, match="Confirmation is required"):
            asyncio.run(recovery.recover_magnetic(
                action=action, projectId="project", deckId="deck",
                taskId="t_00000000", rootTaskId="t_00000000", runId=1,
                assignee="analyst", confirm=False,
            ))


def test_task_diagnostics_read_uses_project_scope_and_returns_returned_root(monkeypatch):
    captured = {}

    def status(project, deck, *, task_id):
        captured["scope"] = (project, deck, task_id)
        return _status(native="blocked")

    async def hermes(request):
        captured["request"] = request
        return {"ok": True, "taskId": request["taskId"], "diagnostics": []}

    monkeypatch.setattr(recovery.native, "read_task_status", status)
    monkeypatch.setattr(recovery, "_hermes", hermes)
    result = asyncio.run(recovery.recover_magnetic(
        action="task", projectId="project", deckId="deck", taskId="t_00000000",
    ))
    assert captured["scope"] == ("project", "deck", "t_00000000")
    assert captured["request"]["action"] == "task"
    assert result["rootTaskId"] == "t_00000000"


def test_worker_inspection_passes_only_the_mission_task_ids(monkeypatch):
    captured = {}

    async def hermes(request):
        captured.update(request)
        return {"ok": True, "workers": []}

    monkeypatch.setattr(recovery, "_mission_tasks", lambda project, deck, root: ["t_00000000", "t_00000001"])
    monkeypatch.setattr(recovery, "_hermes", hermes)
    asyncio.run(recovery.recover_magnetic(
        action="workers", projectId="project", deckId="deck", rootTaskId="t_00000000",
    ))
    assert captured["taskIds"] == ["t_00000000", "t_00000001"]


def test_reassign_rejects_a_profile_outside_the_mission_roster(monkeypatch):
    monkeypatch.setattr(recovery, "_scoped_task", lambda project, deck, task_id, root: _status(native="blocked"))
    monkeypatch.setattr(recovery, "_allowed_assignees", lambda root: ["card_magentic", "worker", "analyst"])
    with pytest.raises(ApplicationToolError, match="authorized worker roster"):
        asyncio.run(recovery.recover_magnetic(
            action="reassign", projectId="project", deckId="deck",
            taskId="t_00000001", assignee="outsider", confirm=True,
        ))


def test_reclaim_and_unblock_are_only_available_in_their_native_states(monkeypatch):
    monkeypatch.setattr(recovery, "_scoped_task", lambda project, deck, task_id, root: _status(native="blocked"))
    with pytest.raises(ApplicationToolError, match="Only a running task can be reclaimed"):
        asyncio.run(recovery.recover_magnetic(
            action="reclaim", projectId="project", deckId="deck",
            taskId="t_00000001", confirm=True,
        ))
    monkeypatch.setattr(recovery, "_scoped_task", lambda project, deck, task_id, root: _status(native="todo"))
    with pytest.raises(ApplicationToolError, match="Only a blocked or scheduled task can be unblocked"):
        asyncio.run(recovery.recover_magnetic(
            action="unblock", projectId="project", deckId="deck",
            taskId="t_00000001", confirm=True,
        ))
