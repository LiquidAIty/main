"""Contract proof for the plugin's retained hooks and removed context injection."""

# Entity: Hermes Plugin
# Relationship: Verifies Main capture, retry identity, worker read and assignment receipts and the request-only map boundary.
# Entity: Authentication
# Relationship: Checks observation authorization against the installed stack and the current Project owner.

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
from typing import Any

_THINKGRAPH_HOOKS = {"pre_llm_call", "post_llm_call", "on_session_end"}
_WORKER_OBSERVATION_HOOKS = {"pre_llm_call", "post_tool_call", "on_session_end"}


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


def test_graph_map_registration_keeps_role_specific_hooks_and_tools():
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
        expected = _THINKGRAPH_HOOKS if profile == "main" else _WORKER_OBSERVATION_HOOKS
        assert set(context.hooks) == expected
        assert set(context.tools) == {"card_python", "taskgraph_start"}
    manifest = yaml.safe_load(Path(plugin.__file__).with_name("plugin.yaml").read_text(encoding="utf-8"))
    assert set(manifest["provides_hooks"]) == _THINKGRAPH_HOOKS | _WORKER_OBSERVATION_HOOKS


def test_post_llm_hook_schedules_only_its_supplied_pair_without_database_reads(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    plugin = _load_plugin()
    monkeypatch.setitem(sys.modules, "session_rules.turns",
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
    assert set(hooks) == _THINKGRAPH_HOOKS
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


def test_worker_reads_require_an_exact_successful_return_and_never_send_content(monkeypatch):
    plugin = _load_plugin()
    calls, hooks = [], {}

    class Context:
        profile_name = "reviewer"

        def get_config(self, key, default):
            return default

        def register_hook(self, name, callback):
            hooks[name] = callback

    context = Context()
    monkeypatch.setattr(plugin, "_observer_headers", lambda: {})
    monkeypatch.setattr(plugin, "_post_json", lambda origin, path, payload, **kw: calls.append(payload) or {"ok": True})
    plugin._register_agentgraph(context)
    observe = hooks["post_tool_call"]
    event = dict(session_id="s", turn_id="t", tool_call_id="call#1", status="ok",
                 tool_name="mcp__liquidaity__engraphis_get_memory", args={"memory_id": "mem_one"})
    result = json.dumps({"result": json.dumps({"memory": {"id": "mem_one", "content": "private"}})})
    observe(**event, result=result)
    observe(**{**event, "tool_name":"mcp__liquidaity__graphiti_get_know", "args":{"uuid":"know-one"}},
            result={"result":{"know":{"uuid":"know-one", "observation":"private"}}})
    observe(**{**event, "status":"error"}, result=result)
    observe(**{**event, "args":{"memory_id":"other"}}, result=result)
    observe(**{**event, "tool_name":"mcp__unrelated__engraphis_get_memory"}, result=result)
    observe(**event, result={"result":{"error":"denied", "id":"mem_one", "content":"private"}})
    observe(**event, result={"result":"truncated"})
    context.profile_name = "card_magentic"
    observe(**event, result=result)
    assert [(c["role"], c["authority"], c["ids"]) for c in calls] == [
        ("read", "thinkgraph", ["mem_one"]), ("read", "knowgraph", ["know-one"])]
    assert "private" not in json.dumps(calls)


def test_sync_worker_observes_only_an_accepted_mission_with_the_bound_identity(monkeypatch):
    plugin = _load_plugin()
    calls = []
    hooks = {}

    class Context:
        profile_name = 'card_magentic'

        def get_config(self, key, default):
            return 'magnetic' if key == 'task_mode' else default

        def register_hook(self, name, callback):
            hooks[name] = callback

    monkeypatch.setattr(plugin, '_observer_headers', lambda: {})
    monkeypatch.setattr(plugin, '_post_json', lambda origin, path, payload, **kw: calls.append(payload) or {'ok': True})
    plugin._register_agentgraph(Context())
    receipt = dict(ok=True, status='accepted', mode='magnetic', rootTaskId='t_abcdef12')
    args = dict(tool_name='taskgraph_start', session_id='s', turn_id='t', tool_call_id='c', status='ok')
    hooks['post_tool_call'](**args, result={**receipt, 'ok': False})
    hooks['post_tool_call'](**args, result={**receipt, 'mode': 'team'})
    assert not calls
    hooks['post_tool_call'](**args, result=receipt)
    assert len(calls) == 1
    assert {key: value for key, value in calls[0].items() if key != 'at'} == {
        'kind':'turn', 'phase':'admitted', 'profile':'card_magentic', 'rootTaskId':'t_abcdef12',
        'sessionId':'s', 'turnId':'t', 'callId':'c'}


def test_observation_http_route_uses_signed_stack_project_without_profile_settings(monkeypatch, tmp_path):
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
    from app import backend_operation_transport
    from app.python_models import engraphis

    monkeypatch.setenv("HERMES_MANAGED_DIR", str(tmp_path))
    (tmp_path / ".env").write_text("MCP_LIQUIDAITY_API_KEY=" + token, encoding="utf-8")

    def receiver(payload, *, owner_id):
        assert owner_id == "owner"
        return payload
    monkeypatch.setattr(agentgraph_observations, "observe_turn", receiver)
    monkeypatch.setattr(engraphis, "project_principal", lambda _project: {"id": "owner"})
    monkeypatch.setattr(backend_operation_transport, "notify_graph_changed", lambda *_: None)
    app = FastAPI()
    app.include_router(graph_settlement_router)
    client = TestClient(app)
    path = "/agentgraph/hermes-observation"
    headers = {"X-LiquidAIty-Internal-MCP-Secret": secret, "Authorization": f"Bearer {token}"}
    assert client.post(path, json={"kind": "turn"}, headers=headers).json() == {
        "kind": "turn", "projectId": "space"
    }
    assert client.post(path, json={"kind": "turn", "projectId": "other"}, headers=headers).status_code == 403
    assert client.post(path, json={"kind": "turn"}, headers={**headers, "Authorization": "Bearer invalid"}).status_code == 403
    for removed_kind in ("kanban", "bot_delivery_settled"):
        response = client.post(path, json={"kind": removed_kind}, headers=headers)
        assert response.status_code == 400


def test_observation_requires_the_installed_project_and_current_owner(monkeypatch, tmp_path):
    import time
    import jwt
    import psycopg
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import mcp_auth
    from app.graph_routes import graph_settlement_router
    from app.python_models import agentgraph_observations, engraphis, thinkgraph_automatic
    from app import backend_operation_transport
    monkeypatch.setattr(backend_operation_transport, "notify_graph_changed", lambda *_: None)

    secret = "test-observer-stack-secret-at-least-32-characters"
    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", secret)
    monkeypatch.setenv("HERMES_MANAGED_DIR", str(tmp_path))
    def signed(project="a", owner="u", deck="deck_builder"):
        return jwt.encode({"sub":"project-runtime", "iat":int(time.time()),
            "iss":mcp_auth.INTERNAL_MCP_ISSUER, "aud":mcp_auth.INTERNAL_MCP_AUDIENCE,
            "principal":{"kind":"project-runtime", "ownerUserId":owner, "projectId":project, "deckId":deck}},
            secret, algorithm="HS256")

    binding = tmp_path / ".env"
    original = signed()
    headers = {"X-LiquidAIty-Internal-MCP-Secret":secret, "Authorization":"Bearer " + original}
    app = FastAPI()
    app.include_router(graph_settlement_router)
    client = TestClient(app)
    event = "/agentgraph/hermes-observation"
    pair = "/thinkgraph/completed-pair/process"
    payload = {"kind":"turn", "profile":"main", "sessionId":"s", "turnId":"t",
               "userMessage":"  research?\n", "assistantResponse":"Result", "completedAt":"2026-12-13T12:00:00Z"}
    calls = []
    monkeypatch.setattr(engraphis, "project_principal", lambda project: {"id":"u"})
    monkeypatch.setattr(thinkgraph_automatic, "process_completed_turn",
                        lambda *args: calls.append(args) or {"ok":True})
    monkeypatch.setattr(agentgraph_observations, "observe_turn",
                        lambda record, *, owner_id: calls.append((record, owner_id)) or {"ok":True})

    def refused(expected=403, *, credentials=headers, body=payload):
        for route in (event, pair):
            assert client.post(route, json=body, headers=credentials).status_code == expected
        assert not calls

    refused()  # No installed credential.
    binding.write_text("MCP_LIQUIDAITY_API_KEY="+original, encoding="utf-8")
    for other in (signed("b"), signed(owner="v"), signed(deck="other")):
        refused(credentials={**headers, "Authorization":"Bearer "+other})
    refused(credentials={"Authorization":"Bearer " + original})
    refused(body={**payload,"projectId":"b"})
    monkeypatch.setattr(engraphis, "project_principal", lambda project: {"id":"transferred"})
    refused()
    def missing(_project):
        raise ValueError("thinkgraph_project_owner_unavailable")
    monkeypatch.setattr(engraphis, "project_principal", missing)
    refused()
    def outage(_project):
        raise psycopg.OperationalError("temporary database issue")
    monkeypatch.setattr(engraphis, "project_principal", outage)
    refused(503)
    monkeypatch.setattr(engraphis, "project_principal", lambda project: {"id":"u"})
    assert client.post(pair, json=payload, headers=headers).status_code == 200
    assert calls == [("a","main","s","t","  research?\n","Result","2026-12-13T12:00:00Z")]


def test_fresh_main_keeps_one_signed_scope_across_delivery_retries(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from urllib.error import URLError

    plugin = _load_plugin()
    monkeypatch.setitem(sys.modules, "session_rules.turns", SimpleNamespace(flatten_message_text=lambda value: value))
    headers, calls, scheduled, hooks = [], [], [], {}
    def credential():
        headers.append("first" if not headers else "another")
        return {"Authorization": headers[-1]}
    def transport(origin, path, body, **kwargs):
        calls.append((kwargs["headers"]["Authorization"], dict(body)))
        if len(calls) == 1:
            raise URLError("temporary")
        return {"ok":True}
    monkeypatch.setattr(plugin, "_observer_headers", credential)
    monkeypatch.setattr(plugin, "_post_json", transport)
    monkeypatch.setattr(plugin, "sleep", lambda _seconds: None)
    context = SimpleNamespace(profile_name="main", get_config=lambda key, default: default,
        register_hook=lambda name, callback: hooks.update({name:callback}),
        spawn_task=lambda coro, **_: scheduled.append(coro))
    plugin._register_main_capture(context)
    identity = {"session_id":"session", "turn_id":"turn"}
    hooks["pre_llm_call"](**identity, conversation_history=[{"role":"user","display_metadata":{"submission_id":"native"}}])
    hooks["post_llm_call"](**identity, user_message="  research?\n", assistant_response="Result")
    hooks["on_session_end"](**identity, completed=True)
    assert len(scheduled) == 1 and not calls
    asyncio.run(scheduled[0])
    assert headers == ["first"] and len(calls) == 2 and calls[0] == calls[1]
    assert "projectId" not in calls[0][1]  # The receiving service supplies the verified Project.
    assert calls[0][1]["userMessage"] == "  research?\n" and calls[0][1]["turnId"] == "turn"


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


def test_capture_recovery_preserves_the_original_turn_and_does_not_retry_refusals(monkeypatch, caplog):
    from types import SimpleNamespace
    from urllib.error import HTTPError, URLError
    plugin = _load_plugin()
    context = SimpleNamespace(get_config=lambda key, default: default)
    original = {"projectId": "p", "sessionId": "s", "turnId": "t", "profile": "main",
                "userMessage": "Question", "assistantResponse": "Answer", "completedAt": "2026-12-12T10:00:00Z"}
    attempts, waits = [], []
    outcomes = [URLError(ConnectionRefusedError()), HTTPError("local", 503, "starting", {}, None), {"ok": True}]

    def transport(origin, path, payload, **kwargs):
        attempts.append(payload.copy())
        result = outcomes.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(plugin, "_post_json", transport)
    monkeypatch.setattr(plugin, "_observer_headers", lambda: {})
    monkeypatch.setattr(plugin, "sleep", waits.append)
    plugin._run_completed_turn(context, original)
    assert attempts == [original] * 3 and waits == [1, 3]
    outcomes.extend([HTTPError("local", 401, "unauthorized", {}, None), {"ok": True}])
    plugin._run_completed_turn(context, original)
    assert len(attempts) == 4 and waits == [1, 3]
    assert "Automatic ThinkGraph failed for user turn t" in caplog.text
