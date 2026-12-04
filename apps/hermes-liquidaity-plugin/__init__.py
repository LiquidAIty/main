# Entity: Hermes Plugin
# Relationship: Registers LiquidAIty's declared tools and lifecycle hooks through the public Hermes plugin context.
# Entity: TaskGraphs
# Relationship: Registers the one categorized Team/Magnetic admission tool while Hermes retains the task ledger, dispatch, workers, and completion.
# Entity: ThinkGraph
# Relationship: Sends the exact completed User/Main exchange to authenticated ThinkGraph intake.
# Entity: AgentGraph
# Relationship: Sends confirmed Hermes delivery and task completions to AgentGraph outside agent execution.
# Entity: Project Knowledge Graph
# Relationship: Registers request-only selection of the displayed graph without altering prompt submission or conversation history.
"""Official Hermes binding for Card Python, taskgraphs, and ThinkGraph."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, urlopen

try:
    from .card_script_runtime import (
        CARD_SCRIPT_TOOL_NAME,
        build_handler as build_card_script_handler,
        card_python_schema,
        hermes_python_runtime_available,
        normalize_card_script,
    )
    from .taskgraph_runtime import (
        TASKGRAPH_TOOL_NAME,
        build_handler as build_taskgraph_handler,
        taskgraph_available,
        taskgraph_schema,
    )
except ImportError:  # Directory-plugin validators may import __init__.py directly.
    from card_script_runtime import (  # type: ignore[no-redef]
        CARD_SCRIPT_TOOL_NAME,
        build_handler as build_card_script_handler,
        card_python_schema,
        hermes_python_runtime_available,
        normalize_card_script,
    )
    from taskgraph_runtime import (  # type: ignore[no-redef]
        TASKGRAPH_TOOL_NAME,
        build_handler as build_taskgraph_handler,
        taskgraph_available,
        taskgraph_schema,
    )

_LOGGER = logging.getLogger(__name__)
_DEFAULT_PYTHON_RAILS_URL = "http://127.0.0.1:8003"


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def _loopback_origin(value: Any) -> str:
    origin = str(value or _DEFAULT_PYTHON_RAILS_URL).strip().rstrip("/")
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise ValueError("liquidaity_python_rails_url_must_be_loopback_http_origin")
    return origin


def _post_json(origin: str, path: str, payload: dict[str, Any], *, timeout: float,
               headers: dict[str, str] | None = None) -> dict[str, Any]:
    request = Request(
        origin + path,
        data=json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    open_request = build_opener(ProxyHandler({}), _NoRedirects()).open if headers else urlopen
    with open_request(request, timeout=timeout) as response:  # noqa: S310 - loopback origin is validated above
        result = json.loads(response.read().decode("utf-8"))
    if not isinstance(result, dict):
        raise RuntimeError("liquidaity_python_rails_response_invalid")
    return result


def _project_id(ctx: Any) -> str:
    project_id = str(ctx.get_config("project_id", "") or "").strip()
    if not project_id:
        raise RuntimeError("project_context_unavailable")
    return project_id


def _run_completed_turn(ctx: Any, payload: dict[str, Any]) -> None:
    """Run after the hook has returned; no Main transcript/database lookup."""
    try:
        origin = _loopback_origin(
            ctx.get_config("python_rails_url", _DEFAULT_PYTHON_RAILS_URL)
        )
        settled = _post_json(
            origin, "/thinkgraph/completed-pair/process", payload, timeout=1_830,
            headers=_observer_headers(),
        )
        if settled.get("ok") is not True:
            raise RuntimeError("liquidaity_thinkgraph_settle_failed")
        _LOGGER.info("ThinkGraph completed user turn %s: %s",
                     payload["turnId"], settled.get("thinkMemoryIds", []))
    except Exception:
        _LOGGER.exception("Automatic ThinkGraph failed for user turn %s", payload["turnId"])


def _register_graph_context(ctx: Any) -> None:
    try:
        from .graph_context import register_graph_context
    except ImportError:
        from graph_context import register_graph_context

    def read(project: str, profile: str) -> dict[str, Any]:
        origin = _loopback_origin(ctx.get_config("python_rails_url", _DEFAULT_PYTHON_RAILS_URL))
        return _post_json(origin, "/project/entity-map/read",
                          {"projectId": project, "profile": profile}, timeout=1)

    register_graph_context(ctx, read)


def _observer_secret() -> str:
    """Read the application's existing internal credential inside this plugin host only."""
    key = "LIQUIDAITY_INTERNAL_MCP_SECRET"
    configured = os.environ.get(key, "").strip()
    if configured:
        return configured
    env_file = os.environ.get("LIQUIDAITY_ENV_FILE", "").strip()
    if env_file:
        path = Path(env_file)
    else:
        checkout = next((parent for parent in Path(__file__).resolve().parents
                         if (parent / "HermesLatest").is_dir()
                         and (parent / "apps/hermes-liquidaity-plugin/plugin.yaml").is_file()), None)
        if checkout is None:
            return ""
        path = checkout / "apps" / "backend" / ".env"
    from dotenv import dotenv_values

    return str(dotenv_values(path, interpolate=False).get(key) or "").strip()


def _observer_headers() -> dict[str, str]:
    secret = _observer_secret()
    stack_token = os.environ.get("MCP_LIQUIDAITY_API_KEY", "").strip()
    if len(secret) < 32 or not stack_token:
        raise RuntimeError("hermes_observer_credential_unavailable")
    return {"X-LiquidAIty-Internal-MCP-Secret": secret, "Authorization": f"Bearer {stack_token}"}


def _register_agentgraph(ctx: Any) -> None:
    def admitted_root(target: Path, admission_id: str) -> str | None:
        from gateway.session_results import admission_result
        from persistence_assembly import open_persistence_reader

        with open_persistence_reader(target) as store:
            retained = admission_result(store, admission_id) or {}
        roots = set()
        for row in (retained.get("result") or {}).get("messages", []):
            if row.get("role") != "tool" or row.get("name") != "taskgraph_start":
                continue
            try:
                receipt = json.loads(row.get("content") or "null")
            except (TypeError, ValueError):
                continue
            if (isinstance(receipt, dict) and receipt.get("ok") is True and receipt.get("status") == "accepted"
                    and re.fullmatch(r"t_[a-f0-9]{8}", str(receipt.get("rootTaskId", "")))):
                roots.add(receipt["rootTaskId"])
        return next(iter(roots)) if len(roots) == 1 else None

    def task_lineage(task_id: str, board: str | None, run_id: int) -> dict[str, Any] | None:
        lineage: list[dict[str, Any]] = []
        seen: set[str] = set()
        while task_id and task_id not in seen and len(lineage) < 8:
            seen.add(task_id)
            reply = ctx.dispatch_tool("kanban_show", {"task_id": task_id, **({"board": board} if board else {})})
            data = json.loads(reply)
            task = data.get("task") or {}
            if task.get("id") != task_id:
                return None
            if not lineage:
                attempt = next((run for run in data.get("runs", []) if run["id"] == run_id), None)
                if (not attempt or attempt.get("outcome") != "completed"
                        or attempt.get("profile") != ctx.profile_name):
                    return None
            lineage.append({"taskId": task_id, "profile": task["assignee"],
                            "sessionId": task.get("session_id"), "createdAt": task.get("created_at"),
                            "workflow": task.get("workflow_template_id")})
            creation = data.get("creation")
            if not isinstance(creation, dict):
                return None
            task_id = creation.get("creator_task_id")
        if task_id or not lineage or lineage[-1]["workflow"] not in {"auto-team-v1", "liquidaity-magnetic-v1"}:
            return None
        metadata = attempt.get("metadata")
        worker_session = metadata.get("worker_session_id") if isinstance(metadata, dict) else None
        return {"kind": "kanban", "board": board or "default", "lineage": list(reversed(lineage)),
                "attemptId": run_id, "startedAt": attempt.get("started_at"), "finishedAt": attempt.get("ended_at"),
                **({"workerSessionId": worker_session} if isinstance(worker_session, str) and worker_session else {})}

    def publish(payload: dict[str, Any]) -> None:
        identity = payload.get("deliveryId") or payload.get("taskId")
        try:
            origin = _loopback_origin(ctx.get_config("python_rails_url", _DEFAULT_PYTHON_RAILS_URL))
            headers = _observer_headers()
            if payload.get("kind") == "kanban":
                observation = task_lineage(payload["taskId"], payload.get("board"), payload["runId"])
                if observation is None:
                    return
            else:
                observation = dict(payload)
                if payload.get("kind") not in {"turn", "files", "knowledge"} and taskgraph_available(ctx):
                    from hermes_constants import get_hermes_home

                    if task_id := admitted_root(get_hermes_home(), payload["admissionId"]):
                        observation["rootTaskId"] = task_id
            result = _post_json(origin, "/agentgraph/hermes-observation", observation, timeout=3, headers=headers)
            _LOGGER.info("AgentGraph observed Hermes execution %s", result.get("runId") or result.get("turnId"))
        except Exception:
            _LOGGER.exception("AgentGraph could not observe Hermes execution %s", identity)

    def schedule(payload: dict[str, Any]) -> None:
        identity = payload.get("deliveryId") or payload.get("taskId")
        work = asyncio.to_thread(publish, payload)
        try:
            ctx.spawn_task(work, name=f"agentgraph:{identity}")
        except RuntimeError:
            work.close()
            _LOGGER.exception("AgentGraph could not schedule Hermes execution %s", identity)

    def settled(*, platform: str, event_type: str, payload: dict[str, Any], **_: Any) -> None:
        if platform != "local" or payload.get("targetProfile") != ctx.profile_name:
            return
        if event_type == "bot_delivery_settled" and payload.get("state") == "completed":
            schedule(payload)
        elif event_type == "kanban_attempt_finished":
            schedule({**payload, "kind": "kanban"})

    ctx.register_hook("gateway_platform_event", settled)

    inflight: set[tuple[str, str]] = set()

    def execution_start(*, session_id="", turn_id="", **_):
        key = (session_id, turn_id)
        if session_id and turn_id and key not in inflight:
            inflight.add(key)
            turn_observation(session_id, turn_id, "started")

    def execution_end(*, session_id="", turn_id="", completed=False, failed=False, interrupted=False, **_):
        if session_id and turn_id:
            inflight.discard((session_id, turn_id))
            turn_observation(session_id, turn_id, "completed" if completed and not failed and not interrupted else "stopped")

    def turn_observation(session_id, turn_id, phase):
        schedule({"kind": "turn", "profile": ctx.profile_name, "sessionId": session_id, "turnId": turn_id,
                  "phase": phase, "at": datetime.now(timezone.utc).isoformat(timespec="microseconds")})

    if ctx.profile_name != "main":
        def original_written(*, tool_name="", result=None, status="", session_id="", turn_id="", tool_call_id="", **_):
            if tool_name not in {"write_file", "patch", "mcp__liquidaity__engraphis_add_thinks", "mcp__liquidaity__graphiti_add_know"} or status != "ok" or not all((session_id, turn_id, tool_call_id)):
                return
            try:
                receipt = json.loads(result) if isinstance(result, str) else result
            except ValueError:
                return
            if not isinstance(receipt, dict) or receipt.get("error"):
                return
            base = {"profile":ctx.profile_name, "sessionId":session_id, "turnId":turn_id,
                    "callId":tool_call_id, "at":datetime.now(timezone.utc).isoformat()}
            if tool_name in {"write_file","patch"}:
                paths = receipt.get("files_modified")
                if isinstance(paths, list) and paths:
                    schedule({**base,"kind":"files","paths":paths})
                return
            data = receipt.get("result", receipt)
            if not isinstance(data, dict):
                return
            if tool_name.endswith("graphiti_add_know") and ctx.profile_name == "knowgraph" and data.get("created") is True and data.get("know_uuid"):
                schedule({**base, "kind":"knowledge","ids":[data["know_uuid"]],
                          "role":"validated" if data.get("contributorReceiptId") else "researched"})
            if tool_name.endswith("engraphis_add_thinks") and ctx.profile_name == "thinkgraph" and data.get("stored") is True and not data.get("duplicate"):
                ids = [row["id"] for row in data.get("thinks", []) if isinstance(row, dict) and row.get("id")]
                if ids:
                    schedule({**base, "kind":"knowledge","ids":ids,"role":"curated"})

        ctx.register_hook("pre_llm_call", execution_start)
        ctx.register_hook("on_session_end", execution_end)
        ctx.register_hook("post_tool_call", original_written)


def register(ctx: Any) -> None:
    _register_graph_context(ctx)
    _register_agentgraph(ctx)
    card_script = normalize_card_script(ctx.get_config("card_script", {}))
    ctx.register_tool(
        name=CARD_SCRIPT_TOOL_NAME,
        toolset="card-tools",
        schema=card_python_schema(card_script),
        handler=build_card_script_handler(ctx),
        check_fn=lambda: normalize_card_script(
            ctx.get_config("card_script", {})
        ) is not None and hermes_python_runtime_available(),
        description="Run this Card's saved Python tool recipe in Hermes.",
        emoji="🐍",
    )
    ctx.register_tool(
        name=TASKGRAPH_TOOL_NAME,
        toolset="card-tools",
        schema=taskgraph_schema(),
        handler=build_taskgraph_handler(ctx),
        check_fn=lambda: taskgraph_available(ctx),
        description=(
            "Category: coordination/taskgraph. Start this saved Team or Magnetic "
            "Card's Hermes-native taskgraph."
        ),
        emoji="🕸️",
    )
    if ctx.profile_name != "main":
        return

    pending: dict[tuple[str, str], dict[str, Any] | None] = {}

    def on_user_request(*, session_id: str = "", turn_id: str = "", conversation_history=(), **_: Any) -> None:
        # The staged row identifies the current submission. The response hook supplies both literal texts.
        latest = conversation_history[-1] if conversation_history else None
        if not isinstance(latest, dict) or latest.get("role") != "user" or not session_id or not turn_id:
            return
        metadata = latest.get("display_metadata") or {}
        if not isinstance(metadata, dict):
            return
        author = metadata.get("turn_author") or latest.get("turn_author") or {}
        if (metadata.get("submission_id") and isinstance(author, dict) and not author.get("is_bot")
                and latest.get("display_kind") not in {"process_complete", "internal_notification", "hidden"}):
            pending.setdefault((session_id, turn_id), None)

    def on_user_response(*, session_id: str = "", turn_id: str = "",
                         user_message: Any = "", assistant_response: str = "", **_: Any) -> None:
        key = (session_id, turn_id)
        if key not in pending:
            return
        # Hermes supplies the clean original prompt and finalized response.
        # Never select a pair from conversation_history or a database.
        from agent.message_content import flatten_message_text
        user_text = flatten_message_text(user_message)
        if (not session_id or not turn_id or not user_text.strip()
                or not isinstance(assistant_response, str) or not assistant_response.strip()):
            return
        pending[key] = {
            "projectId": _project_id(ctx),
            "profile": ctx.profile_name,
            "sessionId": session_id,
            "turnId": turn_id,
            "userMessage": user_text,
            "assistantResponse": assistant_response,
            "completedAt": datetime.now(timezone.utc).isoformat(
                timespec="milliseconds").replace("+00:00", "Z"),
        }

    def on_turn_end(*, session_id: str = "", turn_id: str = "", completed: bool = False,
                    failed: bool = False, interrupted: bool = False, **_: Any) -> None:
        payload = pending.pop((session_id, turn_id), None)
        if not payload or not completed or failed or interrupted:
            return
        work = asyncio.to_thread(_run_completed_turn, ctx, payload)
        try:
            ctx.spawn_task(work, name=f"liquidaity-thinkgraph:{turn_id}")
        except RuntimeError:
            work.close()
            _LOGGER.exception("ThinkGraph could not schedule user turn %s", turn_id)

    ctx.register_hook("pre_llm_call", on_user_request)
    ctx.register_hook("post_llm_call", on_user_response)
    ctx.register_hook("on_session_end", on_turn_end)
