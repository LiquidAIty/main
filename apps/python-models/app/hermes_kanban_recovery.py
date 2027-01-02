"""Execute one scoped Kanban recovery request with Hermes' native Python runtime."""

# Entity: TaskGraphs
# Relationship: Calls HermesLatest's existing Kanban plugin handlers and database helpers for a validated Magnetic recovery request.
# Entity: Tool Catalog
# Relationship: Gives the Main-only recovery MCP operation one bounded Hermes-runtime execution path without another service or scheduler.
# Entity: Hermes
# Relationship: Executes one validated recovery request through Hermes's native Kanban handlers and returns compact operator receipts without introducing another scheduler or store.

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
HERMES = ROOT / "HermesLatest"
BOARD = "default"

sys.path.insert(0, str(HERMES))
import hermes_bootstrap  # noqa: F401,E402


def _plugin_api():
    path = HERMES / "plugins" / "kanban" / "dashboard" / "plugin_api.py"
    name = "liquidaity_kanban_recovery_api"
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise RuntimeError("kanban_plugin_unavailable")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


def _clip(value, limit=600):
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    return value


def _run(run):
    if isinstance(run, dict):
        value = run
    else:
        try:
            from dataclasses import asdict
            value = asdict(run)
        except TypeError:
            value = dict(run)
    return {
        "runId": value.get("id"),
        "profile": value.get("profile"),
        "status": value.get("status"),
        "outcome": value.get("outcome"),
        "error": _clip(value.get("error"), 400),
        "summary": _clip(value.get("summary"), 400),
        "startedAt": value.get("started_at"),
        "endedAt": value.get("ended_at"),
        "workerPid": value.get("worker_pid"),
    }


def _task_receipt(task_id):
    papi = _plugin_api()
    data = papi.get_task(task_id, BOARD, None, None)
    task = data.get("task") or {}
    runs = data.get("runs") or []
    diagnostics = task.get("diagnostics") or []
    return {
        "ok": True,
        "taskId": task_id,
        "status": task.get("status"),
        "assignee": task.get("assignee"),
        "currentRunId": task.get("current_run_id"),
        "latestRun": _run(runs[-1]) if runs else None,
        "diagnosticCount": len(diagnostics),
    }


def _task_detail(task_id):
    papi = _plugin_api()
    data = papi.get_task(task_id, BOARD, None, None)
    task = data.get("task") or {}
    runs = data.get("runs") or []
    diagnostics = task.get("diagnostics") or []
    links = data.get("links") or {}
    return {
        "ok": True,
        "taskId": task_id,
        "title": task.get("title"),
        "status": task.get("status"),
        "assignee": task.get("assignee"),
        "currentRunId": task.get("current_run_id"),
        "blockKind": task.get("block_kind"),
        "blockRecurrences": task.get("block_recurrences"),
        "lastFailureError": _clip(task.get("last_failure_error"), 400),
        "allowedAssignees": task.get("allowed_assignees"),
        "parents": links.get("parents") or [],
        "children": links.get("children") or [],
        "diagnostics": [
            {
                "kind": item.get("kind"),
                "severity": item.get("severity"),
                "title": _clip(item.get("title"), 300),
                "detail": _clip(item.get("detail"), 500),
            }
            for item in diagnostics[:8] if isinstance(item, dict)
        ],
        "runHistory": [_run(run) for run in runs[-20:]],
        "runHistoryTruncated": len(runs) > 20,
    }


def _active_workers(task_ids):
    papi = _plugin_api()
    allowed = set(task_ids or [])
    data = papi.list_active_workers(BOARD)
    workers = []
    for item in data.get("workers") or []:
        if item.get("task_id") not in allowed:
            continue
        workers.append({
            "runId": item.get("run_id"),
            "taskId": item.get("task_id"),
            "title": _clip(item.get("task_title"), 240),
            "assignee": item.get("task_assignee"),
            "profile": item.get("profile"),
            "workerPid": item.get("worker_pid"),
            "startedAt": item.get("started_at"),
            "lastHeartbeatAt": item.get("last_heartbeat_at"),
        })
    return {"ok": True, "workers": workers, "count": len(workers), "checkedAt": data.get("checked_at")}


def _inspect_run(run_id):
    papi = _plugin_api()
    recorded = (papi.get_run_endpoint(run_id, BOARD) or {}).get("run") or {}
    process = papi.inspect_run_endpoint(run_id, BOARD) or {}
    return {
        "ok": True,
        "run": _run(recorded),
        "process": {
            key: process.get(key) for key in
            ("alive", "pid", "reason", "error", "cpu_percent", "memory_rss_bytes",
             "num_threads", "status", "create_time", "num_fds")
        },
    }


def _integrity():
    from hermes_cli import kanban_db_connect as kbc
    path = kbc._kb.kanban_db_path(board=BOARD)
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    if kbc._missing_or_empty(resolved):
        return {"ok": True, "status": "missing", "messages": []}
    try:
        messages, reason = kbc._probe_for_corruption(resolved)
    except sqlite3.OperationalError as exc:
        return {"ok": False, "status": "busy", "messages": [str(exc)]}
    if reason is None:
        return {"ok": True, "status": "ok", "messages": (messages or [])[:5]}
    return {"ok": False, "status": "corrupt", "messages": [(messages or [reason])[0]]}


def execute(request):
    action = request.get("action")
    papi = _plugin_api()
    task_id = request.get("taskId")
    run_id = request.get("runId")
    reason = request.get("reason") or "LiquidAIty Main recovery"

    if action == "task":
        return _task_detail(task_id)
    if action == "workers":
        return _active_workers(request.get("taskIds"))
    if action == "run":
        return _inspect_run(run_id)
    if action == "integrity":
        return _integrity()
    if action == "reclaim":
        papi.reclaim_task_endpoint(task_id, papi.ReclaimBody(reason=reason), BOARD)
        return _task_receipt(task_id)
    if action == "unblock":
        papi.update_task(task_id, papi.UpdateTaskBody(status="ready"), BOARD)
        return _task_receipt(task_id)
    if action == "promote":
        actor = SimpleNamespace(state=SimpleNamespace(session=SimpleNamespace(
            provider="liquidaiity-mcp", display_name="LiquidAIty Main",
        )))
        papi.promote_task_endpoint(task_id, papi.PromoteBody(reason=reason), actor, BOARD)
        return _task_receipt(task_id)
    if action == "reassign":
        papi.reassign_task_endpoint(task_id, papi.ReassignBody(
            profile=request.get("assignee"),
            reclaim_first=bool(request.get("reclaimFirst")),
            reason=reason,
        ), BOARD)
        return _task_receipt(task_id)
    if action == "terminate":
        result = papi.terminate_run_endpoint(run_id, papi.TerminateRunBody(reason=reason), BOARD)
        return {**_task_receipt(result.get("task_id") or task_id), "runId": run_id}
    if action == "nudge":
        result = papi.dispatch(dry_run=False, max_n=8, board=BOARD) or {}
        spawned = result.get("spawned") or []
        return {
            "ok": True,
            "action": "nudge",
            "reclaimed": result.get("reclaimed", 0),
            "promoted": result.get("promoted", 0),
            "spawned": [item[0] for item in spawned if isinstance(item, (list, tuple)) and item],
            "rateLimited": result.get("rate_limited") or [],
            "skippedLocked": bool(result.get("skipped_locked")),
            "memoryPressure": result.get("memory_pressure"),
            "skippedUnassigned": result.get("skipped_unassigned") or [],
            "autoBlocked": result.get("auto_blocked") or [],
        }
    if action == "repair":
        return papi.repair_board_endpoint(BOARD)
    raise ValueError("unsupported_recovery_action")


def main():
    try:
        request = json.load(sys.stdin)
        result = execute(request)
    except Exception as exc:  # HTTPException.detail or a concise failure code
        detail = getattr(exc, "detail", None) or str(exc) or "kanban_recovery_failed"
        result = {"error": str(detail), "ok": False}
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
