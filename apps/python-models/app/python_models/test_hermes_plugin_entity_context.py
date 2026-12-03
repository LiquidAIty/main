"""Contract proof for the plugin's retained hooks and removed context injection."""

# Entity: Hermes Plugin
# Relationship: Verifies Main's authenticated human-turn extraction hooks and preservation of the request-only map boundary.

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from typing import Any

_OBSERVATION_HOOKS = {"gateway_platform_event"}
_THINKGRAPH_HOOKS = {"pre_llm_call", "post_llm_call", "on_session_end"}


def _load_plugin() -> Any:
    plugin_root = Path(__file__).resolve().parents[4] / "apps" / "hermes-liquidaity-plugin"
    name = "_liquidaity_plugin_entity_context_test"
    spec = importlib.util.spec_from_file_location(
        name,
        plugin_root / "__init__.py",
        submodule_search_locations=[str(plugin_root)],
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    # The request-only engine is tested in Hermes's runtime; these tests isolate retained hooks/tools.
    module._register_graph_context = lambda _ctx: None
    return module


def test_graph_map_injection_is_absent_for_all_four_profiles():
    import yaml
    plugin = _load_plugin()

    class Context:
        def __init__(self, profile):
            self.profile_name = profile
            self.hooks = {}
            self.tools = []

        def get_config(self, name, default):
            return "project-one" if name == "project_id" else default

        def register_tool(self, **_kwargs):
            assert _kwargs['toolset'] == 'card-tools'  # Must not shadow the liquidaity MCP alias.
            self.tools.append(_kwargs["name"])

        def register_hook(self, name, callback):
            self.hooks[name] = callback

    for profile in ("main", "builder", "thinkgraph", "knowgraph", "worker", "card_magentic"):
        context = Context(profile)
        plugin.register(context)
        expected = _THINKGRAPH_HOOKS if profile == "main" else {"pre_llm_call", "on_session_end"} if profile == "worker" else set()
        assert set(context.hooks) == _OBSERVATION_HOOKS | expected
        assert set(context.tools) == {"card_python", "taskgraph_start"}
    manifest = yaml.safe_load(Path(plugin.__file__).with_name("plugin.yaml").read_text(encoding="utf-8"))
    assert set(manifest["provides_hooks"]) == _OBSERVATION_HOOKS | _THINKGRAPH_HOOKS


def test_worker_turn_reports_membership_of_work_overlay_without_sending_any_conversation(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    plugin = _load_plugin()
    hooks, jobs, calls = {}, [], []
    context = SimpleNamespace(profile_name="worker", get_config=lambda key, default: "project-one" if key == "project_id" else default,
        register_hook=lambda name, fn: hooks.update({name: fn}), register_tool=lambda **_: None,
        spawn_task=lambda coro, **_: jobs.append(coro))
    monkeypatch.setattr(plugin, "_observer_headers", lambda: {})
    monkeypatch.setattr(plugin, "_post_json", lambda origin, path, payload, **_: calls.append((path, payload)) or {})
    plugin.register(context)
    details = {"session_id": "session", "turn_id": "turn", "user_message": "Private conversation"}
    hooks["pre_llm_call"](**details)
    hooks["pre_llm_call"](**details)
    hooks["on_session_end"](**details, completed=True, assistant_response="Private analysis")
    for job in jobs:
        asyncio.run(job)
    assert [payload["outcome"] for path, payload in calls] == ["running", "completed"]
    assert all(path == "/agentgraph/hermes-observation" for path, payload in calls)
    assert all(set(payload) == {"kind", "projectId", "profile", "sessionId", "turnId", "outcome", "observedAt"}
               for path, payload in calls)
    assert "post_llm_call" not in hooks


def test_post_llm_hook_schedules_only_its_supplied_pair_without_database_reads(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    plugin = _load_plugin()
    monkeypatch.setitem(sys.modules, "agent.message_content",
                        SimpleNamespace(flatten_message_text=lambda value: value))
    hooks = {}
    scheduled = []
    calls = []

    class Context:
        profile_name = "main"

        def get_config(self, name, default):
            return "project-one" if name == "project_id" else default

        def register_tool(self, **_kwargs):
            pass

        def register_hook(self, name, callback):
            hooks[name] = callback

        def spawn_task(self, coro, *, name=None):
            scheduled.append((name, coro))

    context = Context()
    plugin.register(context)
    assert set(hooks) == _OBSERVATION_HOOKS | _THINKGRAPH_HOOKS
    assert not hasattr(plugin, "_completed_pair_row_ids")
    monkeypatch.setattr(plugin, "_observer_headers", lambda: {"Authorization": "Bearer fixture"})
    monkeypatch.setattr(plugin, "_post_json",
                        lambda origin, path, payload, **kwargs: calls.append((path, payload)) or {"ok": True})
    user_row = {"role": "user", "display_metadata": {"submission_id": "native-submission"}}
    hooks["pre_llm_call"](session_id="session-one", turn_id="turn-one", conversation_history=[user_row])
    hooks["post_llm_call"](session_id="session-one", turn_id="turn-one",
        user_message="  Forecast versus backtest?\n", assistant_response="Exact final answer.",
        conversation_history=[{"role": "user", "content": "Never select this unrelated question."}])
    assert not scheduled
    hooks["on_session_end"](session_id="session-one", turn_id="turn-one", completed=True)
    assert len(scheduled) == 1
    assert calls == []  # The callback does not wait for extraction or transport.
    assert scheduled[0][0] == "liquidaity-thinkgraph:turn-one"
    asyncio.run(scheduled[0][1])
    path, payload = calls[0]
    assert path == "/thinkgraph/completed-pair/process"
    assert payload["userMessage"] == "  Forecast versus backtest?\n"
    assert payload["assistantResponse"] == "Exact final answer."
    assert payload["turnId"] == "turn-one"
    assert payload["sessionId"] == "session-one"
    assert payload["projectId"] == "project-one"
    assert "userRowIds" not in payload and "assistantRowId" not in payload
    for index, (row, flags) in enumerate((
        ({**user_row, "display_kind": "process_complete"}, {"completed": True}),
        ({**user_row, "display_kind": "internal_notification"}, {"completed": True}),
        ({"role": "user"}, {"completed": True}),
        (user_row, {"completed": True, "failed": True}),
        (user_row, {"completed": True, "interrupted": True}),
        (user_row, {"completed": False}),
    )):
        key = f"excluded-{index}"
        hooks["pre_llm_call"](session_id="session-one", turn_id=key,
                             conversation_history=[user_row, row])
        hooks["post_llm_call"](session_id="session-one", turn_id=key,
                              user_message="Question", assistant_response="Answer")
        hooks["on_session_end"](session_id="session-one", turn_id=key, **flags)
    assert len(scheduled) == 1


def test_agentgraph_observes_only_completion_and_isolates_unavailable_sink(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    plugin = _load_plugin()
    hooks, background, requests = {}, [], []
    ctx = SimpleNamespace(
        profile_name="designer", register_hook=lambda name, handler: hooks.update({name: handler}),
        spawn_task=lambda task, **_: background.append(task),
        get_config=lambda name, default: default,
    )
    monkeypatch.setattr(plugin, "_observer_secret", lambda: "s" * 32)
    monkeypatch.setenv("MCP_LIQUIDAITY_API_KEY", "stack-binding")

    def unavailable(_origin, _path, payload, **_):
        requests.append(payload)
        raise ConnectionError("test sink offline")

    monkeypatch.setattr(plugin, "_post_json", unavailable)
    plugin._register_agentgraph(ctx)
    event = {"deliveryId": "a" * 64, "targetProfile": "designer", "senderProfile": "main",
             "sessionId": "bot-session", "admissionId": "admission-one", "acceptedAt": 100, "finishedAt": 101}
    for state in ("pending", "failed", "cancelled"):
        hooks["gateway_platform_event"](platform="local", event_type="bot_delivery_settled",
            payload={**event, "state": state})
    assert background == requests == []
    hooks["gateway_platform_event"](platform="local", event_type="bot_delivery_settled",
        payload={**event, "state": "completed"})
    assert len(background) == 1 and requests == []
    asyncio.run(background.pop())
    assert requests == [{**event, "state": "completed"}]


def test_kanban_child_observation_sends_one_confirmed_attempt_without_waiting_for_root(monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace

    plugin = _load_plugin()
    hooks, background, requests = {}, [], []
    root_id, child_id = "t_00000001", "t_00000002"
    ledger = {
        root_id: {"task": {"id": root_id, "assignee": "magnetic", "session_id": "bot-session",
                           "created_at": 100, "workflow_template_id": "liquidaity-magnetic-v1"},
                  "creation": {"creator_task_id": None}},
        child_id: {"task": {"id": child_id, "assignee": "analyst", "session_id": "creator-session", "created_at": 101},
                   "creation": {"creator_task_id": root_id},
                   "runs": [{"id": 7, "outcome": "completed", "profile": "analyst", "started_at": 102, "ended_at": 103,
                             "metadata": {"worker_session_id": "worker-session"}}]},
    }
    ctx = SimpleNamespace(
        profile_name="analyst", register_hook=lambda name, handler: hooks.update({name: handler}),
        spawn_task=lambda task, **_: background.append(task), get_config=lambda name, default: default,
        dispatch_tool=lambda _name, args: json.dumps(ledger[args["task_id"]]),
    )
    monkeypatch.setattr(plugin, "_observer_secret", lambda: "s" * 32)
    monkeypatch.setenv("MCP_LIQUIDAITY_API_KEY", "stack-binding")

    def post(origin, path, event, **_):
        requests.append(event)
        return {"runId": "observed"}

    monkeypatch.setattr(plugin, "_post_json", post)
    plugin._register_agentgraph(ctx)
    hooks["gateway_platform_event"](
        platform="local", event_type="kanban_attempt_finished",
        payload={"targetProfile": "analyst", "taskId": child_id, "runId": 7, "board": "default"},
    )
    assert len(background) == 1 and requests == []
    asyncio.run(background.pop())
    assert len(requests) == 1
    assert requests[0]["attemptId"] == 7 and "projectId" not in requests[0]
    assert requests[0]["lineage"][0]["sessionId"] == "bot-session"
    assert requests[0]["lineage"][1]["sessionId"] == "creator-session"
    assert requests[0]["workerSessionId"] == "worker-session"


def test_bot_observation_rejects_queue_acknowledgement_before_postgres_access(monkeypatch):
    import pytest
    from app.python_models import agentgraph_observations as observer
    from app.python_models.saved_card_contract import CardDomainError

    def unexpected_write(**_kwargs):
        pytest.fail("An unconfirmed delivery reached PostgreSQL")

    monkeypatch.setattr(observer, "connect_postgres", unexpected_write)
    with pytest.raises(CardDomainError, match="invalid_hermes_observation_state"):
        observer.observe_bot_delivery({"projectId": "project-one", "deliveryId": "a" * 64,
            "senderProfile": "main", "targetProfile": "designer", "state": "pending"})


def test_bot_observation_rejects_settlement_before_admission():
    import pytest
    from app.python_models.agentgraph_observations import observe_bot_delivery
    from app.python_models.saved_card_contract import CardDomainError

    with pytest.raises(CardDomainError, match="invalid_hermes_delivery_time_order"):
        observe_bot_delivery({"projectId": "project-one", "deliveryId": "a" * 64,
                              "senderProfile": "main", "targetProfile": "team",
                              "state": "completed", "sessionId": "test-chat", "admissionId": "test-admission",
                              "acceptedAt": 1002.75, "finishedAt": 1000.25})


def test_observation_http_route_uses_signed_stack_project_without_profile_settings(monkeypatch):
    import time
    import jwt
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import mcp_auth
    from app.graph_routes import graph_settlement_router
    from app.python_models import agentgraph_observations

    secret = "test-observer-stack-secret-at-least-32-characters"
    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", secret)
    token = jwt.encode({"sub": "project-runtime", "iat": int(time.time()),
        "iss": mcp_auth.INTERNAL_MCP_ISSUER, "aud": mcp_auth.INTERNAL_MCP_AUDIENCE,
        "principal": {"kind": "project-runtime", "ownerUserId": "owner", "projectId": "space",
                      "deckId": "deck_builder"}}, secret, algorithm="HS256")
    monkeypatch.setattr(agentgraph_observations, "observe_bot_delivery", lambda payload: payload)
    app = FastAPI()
    app.include_router(graph_settlement_router)
    client = TestClient(app)
    path = "/agentgraph/hermes-observation"
    headers = {"X-LiquidAIty-Internal-MCP-Secret": secret, "Authorization": f"Bearer {token}"}
    assert client.post(path, json={}, headers=headers).json() == {"projectId": "space"}
    assert client.post(path, json={"projectId": "other"}, headers=headers).status_code == 403
    assert client.post(path, json={}, headers={**headers, "Authorization": "Bearer invalid"}).status_code == 403


def test_think_entities_exclude_saved_card_owners_and_targets(monkeypatch):
    from app.python_models import engraphis_operations, saved_cards
    import pytest

    monkeypatch.setattr(saved_cards, "load_deck", lambda *_args: {"deck": {"nodes": [
        {"id": "card_knowgraph", "title": "KnowGraph", "runtime": {"kind": "hermes", "profile": "knowgraph"}},
    ]}})
    for item in (
        {"entity_name": "KnowGraph"},
        {"entity_name": "Space equities", "relationships": [{"target": "@KnowGraph"}]},
        {"entity_name": "Trading", "entity_id": "card_knowgraph"},
    ):
        with pytest.raises(ValueError, match="thinkgraph_entity_is_saved_card"):
            engraphis_operations._reject_card_entities("project-one", [item])
    engraphis_operations._reject_card_entities("project-one", [{"entity_name": "KnowGraph citations"}])


def test_automatic_thinkgraph_requires_saved_wire(monkeypatch):
    from app.python_models import saved_cards, thinkgraph_automatic

    deck = {"nodes": [
        {"id": "main", "kind": "agent", "runtimeOptions": {"orchestrator": True},
         "runtime": {"kind": "hermes", "mode": "main", "profile": "main"}},
        {"id": "card_thinkgraph", "kind": "agent", "_cardRevisionId": "saved-revision",
         "runtimeOptions": {}, "runtime": {"kind": "hermes", "mode": "delegate", "profile": "thinkgraph"}},
    ], "edges": []}
    monkeypatch.setattr(saved_cards, "load_deck", lambda *_args: {"deck": deck})
    saved = [
        {"role": "user", "target": {"cardId": "main", "profile": "main"}},
        {"role": "assistant", "speaker": {"cardId": "main", "profile": "main"}},
    ]
    import pytest
    with pytest.raises(thinkgraph_automatic.AutomaticThinkGraphError, match="saved_thinkgraph_connection_unavailable"):
        thinkgraph_automatic._saved_authority("project-one", saved)
    deck["edges"] = [{"source": "card_thinkgraph", "target": "main", "edgeType": "flow"}]
    assert thinkgraph_automatic._saved_authority("project-one", saved)["thinkGraphRevisionId"] == "saved-revision"
    deck["edges"][0]["enabled"] = False
    with pytest.raises(thinkgraph_automatic.AutomaticThinkGraphError, match="saved_thinkgraph_connection_unavailable"):
        thinkgraph_automatic._saved_authority("project-one", saved)


def test_completed_turn_calls_saved_thinkgraph_path_without_auxiliary_model(monkeypatch):
    plugin = _load_plugin()
    calls = []

    class Context:
        profile_name = "main"

        @staticmethod
        def get_config(name, default):
            return "project-one" if name == "project_id" else default

        @property
        def llm(self):
            raise AssertionError("The hook must not replace the saved ThinkGraph Card")

    def post(origin, path, payload, *, timeout, headers):
        assert headers == {"Authorization": "Bearer fixture"}
        calls.append((path, payload))
        return {"ok": True, "status": "completed"}

    monkeypatch.setattr(plugin, "_post_json", post)
    monkeypatch.setattr(plugin, "_observer_headers", lambda: {"Authorization": "Bearer fixture"})
    plugin._run_completed_turn(Context(), {
        "projectId": "project-one", "profile": "main", "sessionId": "session-one",
        "turnId": "turn-one", "userMessage": "Question", "assistantResponse": "Answer",
    })
    assert calls == [("/thinkgraph/completed-pair/process", {
        "projectId": "project-one", "profile": "main", "sessionId": "session-one",
        "turnId": "turn-one", "userMessage": "Question", "assistantResponse": "Answer",
    })]
