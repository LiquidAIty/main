"""Project-scoped Magnetic recovery operations over the native Hermes Kanban handlers."""

# Entity: TaskGraphs
# Relationship: Validates Main's Magnetic task or run state and delegates explicit recovery to HermesLatest rather than reproducing task transitions.
# Entity: Tool Catalog
# Relationship: Supplies the single grantable Main recovery operation without changing another agent's saved grants.
# Entity: Hermes
# Relationship: Validates Main's Magnetic recovery request against Project mission scope, allowed workers and current native task/run state before delegating to Hermes.

from __future__ import annotations

import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3

from app.application_tool_error import ApplicationToolError
from app.python_models import native_task_result as native


HERMES = Path(__file__).resolve().parents[4] / "HermesLatest"
HELPER = Path(__file__).resolve().parents[1] / "hermes_kanban_recovery.py"
TASK_PATTERN = re.compile(r"t_[a-f0-9]{8}")
MUTATING = frozenset({"reclaim", "unblock", "promote", "reassign", "nudge", "terminate", "repair"})
ACTIONS = frozenset({
    "task", "workers", "run", "integrity",
    "reclaim", "unblock", "promote", "reassign", "nudge", "terminate", "repair",
})


def _task_id(value):
    if not isinstance(value, str) or not TASK_PATTERN.fullmatch(value):
        raise ApplicationToolError("Invalid Hermes task ID.")
    return value


def _scoped_task(project: str, deck: str, task_id: str, root_task_id: str | None = None):
    status = native.read_task_status(project, deck, task_id=_task_id(task_id))
    if root_task_id is not None and status["rootTaskId"] != _task_id(root_task_id):
        raise ApplicationToolError("Hermes task does not belong to that Magnetic mission.")
    return status


def _sqlite_read(query, params):
    try:
        with closing(sqlite3.connect(native._DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=4)) as db:
            return db.execute(query, params).fetchall()
    except (sqlite3.Error, ValueError) as error:
        raise ApplicationToolError("Hermes Kanban storage is unavailable.") from error


def _run_task(run_id):
    if type(run_id) is not int or run_id < 1:
        raise ApplicationToolError("Invalid Hermes run ID.")
    rows = _sqlite_read("SELECT task_id FROM task_runs WHERE id=?", (run_id,))
    if not rows:
        raise ApplicationToolError("Hermes run not found in this Project.")
    return str(rows[0][0])


def _mission_tasks(project: str, deck: str, root_task_id: str) -> list[str]:
    from app.python_models.magnetic_deliverable import inspect_missions
    root_status = _scoped_task(project, deck, root_task_id, root_task_id)
    if root_status["rootTaskId"] != root_task_id:
        raise ApplicationToolError("Hermes task does not belong to that Magnetic mission.")
    try:
        result = inspect_missions(project, deck, {"missions": {"rootTaskId": root_task_id, "limit": 1}})
    except Exception as error:
        raise ApplicationToolError("Magnetic mission scope is unavailable.") from error
    missions = result.get("missions") if isinstance(result, dict) else None
    if not missions:
        raise ApplicationToolError("Magnetic mission not found in this Project.")
    return [str(item["taskId"]) for item in missions[0].get("tasks", []) if isinstance(item, dict)]


def _allowed_assignees(root_task_id: str):
    rows = _sqlite_read("SELECT allowed_assignees FROM tasks WHERE id=?", (root_task_id,))
    if not rows:
        return None
    raw = rows[0][0]
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return [name for name in value if isinstance(name, str) and name] if isinstance(value, list) else None


async def _hermes(request: dict):
    python = HERMES / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise ApplicationToolError("hermes_client_unavailable")
    process = await asyncio.create_subprocess_exec(
        str(python), "-X", "utf8", str(HELPER),
        cwd=HERMES,
        env={**os.environ, "HERMES_HOME": os.environ.get("HERMES_HOME") or str(HERMES / ".hermes")},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(json.dumps(request).encode()), 24)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode or not output:
        raise ApplicationToolError("hermes_kanban_recovery_unavailable")
    try:
        response = json.loads(output)
    except ValueError as error:
        raise ApplicationToolError("hermes_kanban_recovery_unavailable") from error
    if not isinstance(response, dict):
        raise ApplicationToolError("hermes_kanban_recovery_unavailable")
    if response.get("error"):
        raise ApplicationToolError(str(response["error"]))
    return response


async def recover_magnetic(*, action, projectId, deckId, taskId=None, rootTaskId=None, runId=None,
                           assignee=None, reason=None, confirm=False, **_unused):
    """Read one scoped task or run and route explicit operator recovery to Hermes."""
    if not isinstance(action, str) or action not in ACTIONS:
        raise ApplicationToolError("Unknown Hermes recovery action.")
    if not isinstance(confirm, bool):
        raise ApplicationToolError("confirm must be a boolean.")
    if action in MUTATING and confirm is not True:
        raise ApplicationToolError("Confirmation is required before this Kanban recovery action.")
    if reason is not None and (not isinstance(reason, str) or len(reason) > 500):
        raise ApplicationToolError("Invalid recovery reason.")
    project, deck = str(projectId or "").strip(), str(deckId or "").strip()
    if not project or not deck:
        raise ApplicationToolError("Project and deck scope are required.")

    request = {"action": action, "reason": reason or "LiquidAIty Main recovery"}

    if action == "task":
        status = _scoped_task(project, deck, taskId, rootTaskId)
        request.update(taskId=_task_id(taskId))
        result = await _hermes(request)
        result["rootTaskId"] = status["rootTaskId"]
        return result

    if action == "workers":
        if rootTaskId is None:
            raise ApplicationToolError("rootTaskId is required to inspect mission workers.")
        request.update(rootTaskId=_task_id(rootTaskId),
                       taskIds=_mission_tasks(project, deck, _task_id(rootTaskId)))
        return await _hermes(request)

    if action == "run":
        resolved_task = _run_task(runId)
        if taskId is not None and _task_id(taskId) != resolved_task:
            raise ApplicationToolError("Hermes run does not belong to that task.")
        status = _scoped_task(project, deck, resolved_task, rootTaskId)
        request.update(runId=runId, taskId=resolved_task)
        result = await _hermes(request)
        result["rootTaskId"] = status["rootTaskId"]
        return result

    if action == "integrity":
        return await _hermes(request)

    if action == "nudge":
        return await _hermes(request)

    if action == "repair":
        return await _hermes(request)

    if action in {"reclaim", "unblock", "promote", "reassign"}:
        status = _scoped_task(project, deck, taskId, rootTaskId)
        request.update(taskId=_task_id(taskId))
        native_status = status["nativeStatus"]
        if action == "reclaim" and native_status != "running":
            raise ApplicationToolError("Only a running task can be reclaimed.")
        if action == "unblock" and native_status not in {"blocked", "scheduled"}:
            raise ApplicationToolError("Only a blocked or scheduled task can be unblocked.")
        if action == "promote" and native_status not in {"todo", "blocked"}:
            raise ApplicationToolError("Only a todo or blocked task can be promoted.")
        if action == "reassign":
            if not isinstance(assignee, str) or not assignee.strip() or len(assignee) > 64:
                raise ApplicationToolError("assignee is required to reassign a task.")
            if native_status in {"done", "archived"}:
                raise ApplicationToolError("Completed or archived tasks cannot be reassigned.")
            allowed = _allowed_assignees(status["rootTaskId"])
            if allowed is not None and assignee != status["assignee"] and assignee not in allowed:
                raise ApplicationToolError("The selected assignee is outside this mission's authorized worker roster.")
            request.update(assignee=assignee, reclaimFirst=native_status == "running")
        result = await _hermes(request)
        result["rootTaskId"] = status["rootTaskId"]
        return result

    if action == "terminate":
        resolved_task = _run_task(runId)
        status = _scoped_task(project, deck, resolved_task, rootTaskId)
        if status["nativeStatus"] != "running":
            raise ApplicationToolError("Only a running worker run can be terminated.")
        request.update(runId=runId, taskId=resolved_task)
        result = await _hermes(request)
        result["rootTaskId"] = status["rootTaskId"]
        return result

    raise ApplicationToolError("Unknown Hermes recovery action.")
