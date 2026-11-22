# Entity: Hermes Plugin
# Relationship: Registers LiquidAIty's declared tools and lifecycle hooks through the public Hermes plugin context.
# Entity: TaskGraphs
# Relationship: Registers the one categorized Team/Magnetic admission tool while Hermes retains the task ledger, dispatch, workers, and completion.
# Entity: ThinkGraph
# Relationship: Observes successful human Main admissions and passes their exact message pairs to the saved ThinkGraph extraction path.
# Entity: AgentGraph
# Relationship: Sends committed native Hermes handoff metadata to the existing AgentGraph owner.
# Entity: Project Knowledge Graph
# Relationship: Registers request-only selection of the displayed graph without altering prompt submission or conversation history.
"""Official Hermes binding for Card Python, taskgraphs, and ThinkGraph."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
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


def _post_kanban_observation(origin: str, event: dict[str, Any], headers: dict[str, str]) -> dict:
    # Keep the original committed attempt in the existing observer job while
    # the delivery projection settles or Python rails is briefly unavailable.
    for delay in (1, 3, 8, 20, 40, 60, None):
        try:
            return _post_json(origin, "/agentgraph/hermes-observation", event, timeout=12, headers=headers)
        except HTTPError as error:
            pending = error.code == 409 and b'"hermes_task_root_delivery_pending"' in error.read(4096)
            if delay is None or (not pending and error.code not in (502, 503, 504)):
                raise
        except (URLError, OSError):
            if delay is None:
                raise
        time.sleep(delay)


def _run_completed_turn(ctx: Any, payload: dict[str, Any]) -> None:
    """Run after the hook has returned; no Main transcript/database lookup."""
    try:
        origin = _loopback_origin(
            ctx.get_config("python_rails_url", _DEFAULT_PYTHON_RAILS_URL)
        )
        settled = _post_json(
            origin, "/thinkgraph/completed-pair/process", payload, timeout=1_830,
        )
        if settled.get("ok") is not True:
            raise RuntimeError("liquidaity_thinkgraph_settle_failed")
        _LOGGER.info("ThinkGraph completed Main turn %s: %s",
                     payload["turnId"], settled.get("thinkMemoryIds", []))
    except Exception:
        _LOGGER.exception("Automatic ThinkGraph failed for Main turn %s", payload["turnId"])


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
        return {"kind": "kanban", "board": board or "default", "lineage": list(reversed(lineage)),
                "attemptId": run_id, "startedAt": attempt.get("started_at"), "finishedAt": attempt.get("ended_at")}

    def publish(payload: dict[str, Any]) -> None:
        identity = payload.get("deliveryId") or payload.get("taskId")
        try:
            origin = _loopback_origin(ctx.get_config("python_rails_url", _DEFAULT_PYTHON_RAILS_URL))
            secret = _observer_secret()
            if len(secret) < 32:
                raise RuntimeError("agentgraph_observer_credential_unavailable")
            headers = {"X-LiquidAIty-Internal-MCP-Secret": secret}

            if payload.get("kind") == "kanban":
                observed = task_lineage(payload["taskId"], payload.get("board"), payload["runId"])
                if observed is not None:
                    if len(observed["lineage"]) == 1:
                        observed["projectId"] = _project_id(ctx)
                    result = _post_kanban_observation(origin, observed, headers)
                    _LOGGER.info("AgentGraph observed Hermes task %s as %s", identity, result["runId"])
                return
            project = _project_id(ctx)

            def send(event):
                return _post_json(origin, "/agentgraph/hermes-observation",
                                  {**event, "projectId": project}, timeout=12, headers=headers)

            pending = payload["state"] == "pending"
            result = send(payload) if pending else None
            from hermes_constants import get_hermes_home

            home = get_hermes_home()
            root = home.parent.parent if home.parent.name == "profiles" else home
            target = root / "profiles" / payload["targetProfile"]

            def send_terminal(event):
                if event["state"] == "completed":
                    task_id = admitted_root(target, event["admissionId"])
                    if task_id:
                        event = {**event, "rootTaskId": task_id}
                return send(event)

            if pending:
                from gateway.session_bot_mailbox import delivery_settlement_metadata
                from tools.bot_live_delivery import await_delivery

                # One exact read closes the race in which a fast reply settles
                # before this sender's observation reaches AgentGraph.
                receipt = await_delivery(target, payload["deliveryId"], 0)
                terminal = delivery_settlement_metadata(target, receipt) if receipt else None
                if terminal and terminal["senderProfile"] == payload["senderProfile"]:
                    result = send_terminal(terminal)
            else:
                result = send_terminal(payload)
            _LOGGER.info("AgentGraph observed Hermes delivery %s as %s", payload["deliveryId"], result["runId"])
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
        if event_type == "bot_delivery_settled":
            schedule(payload)
        elif event_type == "kanban_attempt_finished":
            schedule({**payload, "kind": "kanban"})

    def handed_off(*, tool_name: str, result: Any = None, session_id: str = "",
                   tool_call_id: str = "", **_: Any) -> None:
        if tool_name != "message_agent" or not session_id or not tool_call_id:
            return
        try:
            receipt = json.loads(result) if isinstance(result, str) else result
        except ValueError:
            return
        if not isinstance(receipt, dict):
            return
        for ack in receipt.get("fan_out") or [receipt]:
            if not isinstance(ack, dict) or ack.get("status") not in {"queued", "claimed", "settled"}:
                continue
            target = str(ack.get("target_profile") or "")
            delivery = str(ack.get("delivery_id") or "")
            if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", target) and re.fullmatch(r"[a-f0-9]{64}", delivery):
                schedule({"deliveryId": delivery, "senderProfile": ctx.profile_name,
                          "targetProfile": target, "state": "pending",
                          "sourceSessionId": session_id, "toolCallId": tool_call_id})

    ctx.register_hook("gateway_platform_event", settled)
    ctx.register_hook("post_tool_call", handed_off)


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
    pending_pairs: dict[str, dict[str, Any]] = {}

    def capture_main_ingress(*, session_id: str = "", turn_id: str = "",
                             conversation_history: list | None = None, **_: Any) -> None:
        # At pre_llm_call Hermes has just appended this turn's input, before tool-loop messages.
        ingress = conversation_history[-1] if conversation_history else None
        if (not session_id or not turn_id or not isinstance(ingress, dict)
                or ingress.get("role") != "user" or ingress.get("display_kind")):
            return
        metadata = ingress.get("display_metadata") or {}
        if (not metadata.get("submission_id")
                or (metadata.get("turn_author") or {}).get("is_bot") is True):
            return
        pending_pairs[turn_id] = {"sessionId": session_id}

    def capture_main_response(*, session_id: str = "", turn_id: str = "",
                              user_message: Any = "", assistant_response: str = "",
                              **_: Any) -> None:
        payload = pending_pairs.get(turn_id)
        if payload is None or payload["sessionId"] != session_id:
            return
        from agent.message_content import flatten_message_text

        user_text = flatten_message_text(user_message)
        if (not user_text.strip() or not isinstance(assistant_response, str)
                or not assistant_response.strip()):
            return
        payload.update({
            "projectId": _project_id(ctx),
            "profile": ctx.profile_name,
            "sessionId": session_id,
            "turnId": turn_id,
            "userMessage": user_text,
            "assistantResponse": assistant_response,
            "completedAt": datetime.now(timezone.utc).isoformat(
                timespec="milliseconds").replace("+00:00", "Z"),
        })

    def settle_main_response(*, session_id: str = "", turn_id: str = "", completed: bool = False,
                             failed: bool = False, interrupted: bool = False, **_: Any) -> None:
        payload = pending_pairs.pop(turn_id, None)
        if (payload is None or payload["sessionId"] != session_id or "userMessage" not in payload
                or completed is not True or failed or interrupted):
            return
        work = asyncio.to_thread(_run_completed_turn, ctx, payload)
        try:
            ctx.spawn_task(work, name=f"liquidaity-thinkgraph:{turn_id}")
        except RuntimeError:
            work.close()
            _LOGGER.exception("ThinkGraph could not schedule Main turn %s", turn_id)

    ctx.register_hook("pre_llm_call", capture_main_ingress)
    ctx.register_hook("post_llm_call", capture_main_response)
    ctx.register_hook("on_session_end", settle_main_response)
