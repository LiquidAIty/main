"""Contract proof for the plugin's retained hooks and removed context injection."""

# Entity: Hermes Plugin
# Relationship: Verifies Main's authenticated human-turn extraction hooks and preservation of the request-only map boundary.

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from typing import Any

_OBSERVATION_HOOKS = {"gateway_platform_event", "post_tool_call"}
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

    for profile in ("main", "builder", "thinkgraph", "knowgraph"):
        context = Context(profile)
        plugin.register(context)
        assert set(context.hooks) == (_OBSERVATION_HOOKS | (_THINKGRAPH_HOOKS if profile == "main" else set()))
        assert set(context.tools) == {"card_python", "taskgraph_start"}
    manifest = yaml.safe_load(Path(plugin.__file__).with_name("plugin.yaml").read_text(encoding="utf-8"))
    assert set(manifest["provides_hooks"]) == _OBSERVATION_HOOKS | _THINKGRAPH_HOOKS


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


def test_agentgraph_dispatch_observer_ignores_refusals_and_isolates_unavailable_sink(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    plugin = _load_plugin()
    hooks, background, requests = {}, [], []
    ctx = SimpleNamespace(
        profile_name="main", register_hook=lambda name, handler: hooks.update({name: handler}),
        spawn_task=lambda task, **_: background.append(task),
        get_config=lambda name, default: "project-one" if name == "project_id" else default,
    )
    monkeypatch.setattr(plugin, "_observer_secret", lambda: "s" * 32)

    def unavailable(_origin, _path, payload, **_):
        requests.append(payload)
        raise ConnectionError("test sink offline")

    monkeypatch.setattr(plugin, "_post_json", unavailable)
    plugin._register_agentgraph(ctx)
    source = {"session_id": "main-session", "tool_call_id": "call-one", "tool_name": "message_agent"}
    hooks["post_tool_call"](**source, result={"status": "ambiguous", "delivery_id": "a" * 64})
    assert background == requests == []
    hooks["post_tool_call"](**source, result={"status": "claimed", "delivery_id": "a" * 64,
                                               "target_profile": "team"})
    assert len(background) == 1 and requests == []
    asyncio.run(background.pop())
    assert requests == [{"projectId": "project-one", "state": "pending", "deliveryId": "a" * 64,
                         "sourceSessionId": "main-session", "toolCallId": "call-one",
                         "senderProfile": "main", "targetProfile": "team"}]


def test_kanban_child_observation_uses_the_root_delivery_and_retries_same_attempt(monkeypatch):
    import asyncio
    import json
    from io import BytesIO
    from types import SimpleNamespace
    from urllib.error import HTTPError, URLError

    plugin = _load_plugin()
    hooks, background, requests, sleeps = {}, [], [], []
    root_id, child_id = "t_00000001", "t_00000002"
    ledger = {
        root_id: {"task": {"id": root_id, "assignee": "magnetic", "session_id": "bot-session",
                           "created_at": 100, "workflow_template_id": "liquidaity-magnetic-v1"},
                  "creation": {"creator_task_id": None}},
        child_id: {"task": {"id": child_id, "assignee": "analyst", "created_at": 101},
                   "creation": {"creator_task_id": root_id},
                   "runs": [{"id": 7, "outcome": "completed", "profile": "analyst", "started_at": 102, "ended_at": 103}]},
    }
    ctx = SimpleNamespace(
        profile_name="analyst", register_hook=lambda name, handler: hooks.update({name: handler}),
        spawn_task=lambda task, **_: background.append(task), get_config=lambda name, default: default,
        dispatch_tool=lambda _name, args: json.dumps(ledger[args["task_id"]]),
    )
    monkeypatch.setattr(plugin, "_observer_secret", lambda: "s" * 32)
    monkeypatch.setattr(plugin.time, "sleep", sleeps.append)

    def post(origin, path, event, **_):
        requests.append(event)
        if len(requests) == 1:
            raise URLError("rails restarting")
        if len(requests) == 2:
            body = BytesIO(b'{"detail":"hermes_task_root_delivery_pending"}')
            raise HTTPError(origin + path, 409, "pending", {}, body)
        return {"runId": "observed"}

    monkeypatch.setattr(plugin, "_post_json", post)
    plugin._register_agentgraph(ctx)
    hooks["gateway_platform_event"](
        platform="local", event_type="kanban_attempt_finished",
        payload={"targetProfile": "analyst", "taskId": child_id, "runId": 7, "board": "default"},
    )
    asyncio.run(background.pop())
    assert sleeps == [1, 3]
    assert len(requests) == 3 and requests[0] == requests[1] == requests[2]
    assert requests[0]["attemptId"] == 7 and "projectId" not in requests[0]
    assert requests[0]["lineage"][0]["sessionId"] == "bot-session"


def test_kanban_delivery_project_matches_exact_root_session_and_rejects_ambiguity(monkeypatch):
    import pytest
    from app.python_models import agentgraph_observations as observer
    from app.python_models.saved_card_contract import CardDomainError

    def query(_cursor, query_text, scope, _result):
        assert "delivery.hermesTargetSessionId = $rootSessionId" in query_text
        assert "delivery.state = 'completed'" in query_text
        assert scope == {"rootTaskId": "t_00000001", "rootSessionId": "bot-session", "deckId": "deck_builder"}
        return rows

    monkeypatch.setattr(observer.agentgraph_query, "execute_fixed_agentgraph_query", query)
    rows = [{"project": "space"}]
    assert observer._kanban_delivery_project(None, "t_00000001", "bot-session") == "space"
    rows.append({"project": "other"})
    with pytest.raises(CardDomainError, match="hermes_task_root_project_ambiguous"):
        observer._kanban_delivery_project(None, "t_00000001", "bot-session")
    rows.clear()
    with pytest.raises(CardDomainError, match="hermes_task_root_delivery_pending"):
        observer._kanban_delivery_project(None, "t_00000001", "bot-session")


def test_bot_observation_rejects_settlement_before_admission():
    import pytest
    from app.python_models.agentgraph_observations import observe_bot_delivery
    from app.python_models.saved_card_contract import CardDomainError

    with pytest.raises(CardDomainError, match="invalid_hermes_delivery_time_order"):
        observe_bot_delivery({"projectId": "project-one", "deliveryId": "a" * 64,
                              "senderProfile": "main", "targetProfile": "team",
                              "state": "completed", "sessionId": "test-chat", "admissionId": "test-admission",
                              "acceptedAt": 1002.75, "finishedAt": 1000.25})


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

    def post(origin, path, payload, *, timeout):
        calls.append((path, payload))
        return {"ok": True, "status": "completed"}

    monkeypatch.setattr(plugin, "_post_json", post)
    plugin._run_completed_turn(Context(), {
        "projectId": "project-one", "profile": "main", "sessionId": "session-one",
        "turnId": "turn-one", "userMessage": "Question", "assistantResponse": "Answer",
    })
    assert calls == [("/thinkgraph/completed-pair/process", {
        "projectId": "project-one", "profile": "main", "sessionId": "session-one",
        "turnId": "turn-one", "userMessage": "Question", "assistantResponse": "Answer",
    })]
