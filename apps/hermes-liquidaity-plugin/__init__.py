# Entity: Hermes Plugin
# Relationship: Registers capture hooks and Card tools, including Learner's profile-scoped read of the native Learning Graph.
# Entity: TaskGraphs
# Relationship: Registers the one categorized Team/Magnetic admission tool while Hermes retains the task ledger, dispatch, workers, and completion.
# Entity: ThinkGraph
# Relationship: Submits the exact completed User/Main pair with one installation identity across retries and an optional configured Project assertion.
# Entity: AgentGraph
# Relationship: Sends admission, committed task, turn, evidence and artifact references to the authenticated Project observer.
# Entity: Project Knowledge Graph
# Relationship: Registers request-only selection of the displayed graph without altering prompt submission or conversation history.
"""Official Hermes binding for Card Python, taskgraphs, and ThinkGraph."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from functools import cached_property
from http.client import RemoteDisconnected
from pathlib import Path
from time import sleep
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
    """Optional consistency check. Only the receiver verifies installation ownership."""
    return str(ctx.get_config("project_id", "") or "").strip()


def _run_completed_turn(ctx: Any, payload: dict[str, Any]) -> None:
    """Run after the hook has returned; no Main transcript/database lookup."""
    try:
        origin = _loopback_origin(
            ctx.get_config("python_rails_url", _DEFAULT_PYTHON_RAILS_URL)
        )
        # Do not resubmit the same turn under a newly assigned installation.
        headers = _observer_headers()
        for delay in (0, 1, 3, 8, 20, 40):
            if delay:
                sleep(delay)
            try:
                settled = _post_json(
                    origin, "/thinkgraph/completed-pair/process", payload, timeout=1_830,
                    headers=headers,
                )
                break
            except HTTPError as error:
                if error.code not in (503, 504):
                    raise
            except (URLError, ConnectionError, RemoteDisconnected):
                pass
            _LOGGER.warning("ThinkGraph intake temporarily unavailable for turn %s", payload["turnId"])
        else:
            raise RuntimeError("thinkgraph_intake_retries_exhausted")
        if settled.get("ok") is not True:
            raise RuntimeError("liquidaity_thinkgraph_settle_failed")
        _LOGGER.info("ThinkGraph completed user turn %s: %s",
                     payload["turnId"], settled.get("thinkMemoryIds", []))
    except Exception:
        _LOGGER.exception("Automatic ThinkGraph failed for user turn %s", payload["turnId"])


def _register_graph_context(ctx: Any) -> None:
    project = _project_id(ctx)
    if not project:
        return
    profile = ctx.profile_name
    from agent.context_engine import ContextEngine

    def read(project: str, profile: str) -> dict[str, Any]:
        origin = _loopback_origin(ctx.get_config("python_rails_url", _DEFAULT_PYTHON_RAILS_URL))
        return _post_json(origin, "/project/entity-map/read",
                          {"projectId": project, "profile": profile}, timeout=1)

    class GraphContextRegistration(ContextEngine):
        # Hermes stages all plugin registrations until register() returns.
        # Only the lightweight interface belongs inside that deadline.
        name = "graph-context"

        def clone_for_agent(self):
            if __package__:
                from .graph_context import GraphContextEngine, ThinkGraphContextEngine
            else:
                from graph_context import GraphContextEngine, ThinkGraphContextEngine
            engine = ThinkGraphContextEngine if profile == "thinkgraph" else GraphContextEngine
            return engine(project, profile, read)

        @cached_property
        def _direct(self):
            return self.clone_for_agent()

        def update_from_response(self, usage):
            return self._direct.update_from_response(usage)

        def should_compress(self, prompt_tokens=None):
            return self._direct.should_compress(prompt_tokens)

        def compress(self, *args, **kwargs):
            return self._direct.compress(*args, **kwargs)

    ctx.register_context_engine(GraphContextRegistration())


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
    from agent.secret_scope import get_secret_str
    secret = _observer_secret()
    stack_token = get_secret_str("MCP_LIQUIDAITY_API_KEY").strip()
    if len(secret) < 32 or not stack_token:
        raise RuntimeError("hermes_observer_credential_unavailable")
    return {"X-LiquidAIty-Internal-MCP-Secret": secret, "Authorization": f"Bearer {stack_token}"}


def _register_agentgraph(ctx: Any) -> None:
    def publish(payload: dict[str, Any]) -> None:
        identity = payload["turnId"]
        try:
            origin = _loopback_origin(ctx.get_config("python_rails_url", _DEFAULT_PYTHON_RAILS_URL))
            headers = _observer_headers()
            result = _post_json(origin, "/agentgraph/hermes-observation", payload, timeout=3, headers=headers)
            _LOGGER.info("AgentGraph observed Hermes execution %s", result.get("runId") or result.get("turnId"))
        except Exception:
            _LOGGER.exception("AgentGraph could not observe Hermes execution %s", identity)

    def schedule(payload: dict[str, Any]) -> None:
        identity = payload["turnId"]
        if project := _project_id(ctx):
            payload["projectId"] = project
        # Bot and task workers invoke hooks from synchronous threads. Keep the
        # same bounded observation there; spawn_task only works inside a loop.
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            publish(payload)
            return
        work = asyncio.to_thread(publish, payload)
        try:
            ctx.spawn_task(work, name=f"agentgraph:{identity}")
        except RuntimeError:
            work.close()
            _LOGGER.exception("AgentGraph could not schedule Hermes execution %s", identity)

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
        reads = {
            "mcp__liquidaity__engraphis_get_memory": ("thinkgraph", "memory_id", "memory", "id", "content"),
            "mcp__liquidaity__graphiti_get_know": ("knowgraph", "uuid", "know", "uuid", "observation"),
        }

        def tool_observed(*, tool_name="", args=None, result=None, status="", session_id="", turn_id="", tool_call_id="", **_):
            if status != "ok" or not all((session_id, turn_id, tool_call_id)):
                return
            if tool_name not in reads and tool_name not in {TASKGRAPH_TOOL_NAME, "kanban_complete", "kanban_block",
                    "write_file", "patch", "mcp__liquidaity__engraphis_add_thinks", "mcp__liquidaity__graphiti_add_know"}:
                return
            try:
                receipt = json.loads(result) if isinstance(result, str) else result
            except ValueError:
                return
            if not isinstance(receipt, dict) or receipt.get("error") or receipt.get("isError") or receipt.get("ok") is False:
                return
            base = {"profile":ctx.profile_name, "sessionId":session_id, "turnId":turn_id,
                    "callId":tool_call_id, "at":datetime.now(timezone.utc).isoformat()}
            if tool_name == TASKGRAPH_TOOL_NAME:
                if (receipt.get("ok") is True and receipt.get("status") == "accepted"
                        and taskgraph_available(ctx) and receipt.get("mode") == ctx.get_config("task_mode", "")
                        and receipt.get("rootTaskId")):
                    prior = receipt.get("previousRootTaskId")
                    schedule({**base, "kind":"turn", "phase":"admitted", "rootTaskId":receipt["rootTaskId"],
                              **({"previousRootTaskId": prior} if prior else {})})
                return
            if tool_name in ("kanban_complete", "kanban_block"):
                task = receipt.get("task_id") or (args or {}).get("task_id")
                if task and receipt.get("ok") is True:
                    schedule({**base, "kind":"turn", "phase":"task_output", "taskId":task})
                return
            if tool_name in {"write_file","patch"}:
                paths = receipt.get("files_modified")
                if isinstance(paths, list) and paths:
                    schedule({**base,"kind":"files","paths":paths})
                return
            data = receipt.get("result", receipt)
            # Hermes wraps the MCP text block in result even for JSON responses.
            if isinstance(data, str):
                try:
                    data = json.loads(data)
                except ValueError:
                    return
            if not isinstance(data, dict) or data.get("error") or data.get("isError") or data.get("ok") is False:
                return
            if tool_name in reads:
                if ctx.profile_name == "card_magentic" or not isinstance(args, dict):
                    return
                authority, key, field, identifier, body = reads[tool_name]
                record = data.get(field, data if field == "memory" else None)
                requested = args.get(key)
                if (isinstance(requested, str) and requested and isinstance(record, dict)
                        and record.get(identifier) == requested and isinstance(record.get(body), str)
                        and record[body].strip() and not record.get("error") and record.get("ok") is not False):
                    schedule({**base, "kind":"knowledge", "role":"read", "authority":authority, "ids":[requested]})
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
        ctx.register_hook("post_tool_call", tool_observed)


def _register_learner_graph(ctx: Any) -> None:
    def read_graph(_arguments: dict[str, Any], **_kwargs: Any) -> str:
        from agent.learning_graph import build_learning_graph
        from hermes_cli.profiles import get_profile_dir
        from hermes_constants import get_hermes_home, hermes_home_key

        if (ctx.profile_name != "agent-xvhztm"
                or hermes_home_key(get_hermes_home()) != hermes_home_key(get_profile_dir(ctx.profile_name))):
            return json.dumps({"error": "learner_profile_scope_required"})
        return json.dumps(build_learning_graph(), ensure_ascii=False)

    description = "Read Learner's native Hermes Learning Graph with skill and memory nodes and related edges."
    ctx.register_tool(
        name="learner_learning_graph",
        toolset="learner-learning",
        schema={
            "name": "learner_learning_graph",
            "description": description,
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        handler=read_graph,
        check_fn=lambda: ctx.profile_name == "agent-xvhztm",
        description=description,
    )


def register(ctx: Any) -> None:
    if ctx.profile_name == "main":
        _register_main_capture(ctx)
    else:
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
    _register_graph_context(ctx)
    _register_learner_graph(ctx)
    _LOGGER.info("Registered %s capture hooks for %s", "ThinkGraph" if ctx.profile_name == "main" else "AgentGraph",
                 ctx.profile_name)


def _register_main_capture(ctx: Any) -> None:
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
        from session_rules.turns import flatten_message_text
        user_text = flatten_message_text(user_message)
        if (not session_id or not turn_id or not user_text.strip()
                or not isinstance(assistant_response, str) or not assistant_response.strip()):
            return
        project = _project_id(ctx)
        pending[key] = {
            **({"projectId": project} if project else {}),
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
            _LOGGER.exception("ThinkGraph could not schedule user turn %s. Check Main's profile-local plugin and host isolation.", turn_id)

    ctx.register_hook("pre_llm_call", on_user_request)
    ctx.register_hook("post_llm_call", on_user_response)
    ctx.register_hook("on_session_end", on_turn_end)
