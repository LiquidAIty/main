"""Focused contracts for authenticated Main context and credential trace privacy."""

# Entity: Main Chat
# Relationship: This file verifies the retained read-only Main context operation remains external rather than a saved Card grant.
# Entity: Authentication
# Relationship: Verifies authenticated context exposes only server-owned scope/grants and credential traces contain hashes rather than identities or tokens.
# Entity: Agent Messaging
# Relationship: Verifies actor-specific research sessions, exact retries and receipt ownership across the external Main operations.
# Entity: Public Project Operator
# Relationship: Checks that MCP discovery and dispatch admit the same Main entry tools without exposing saved write permissions.

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest

from app import hermes_team_client, main_worldview_operations, mcp_auth, team_operations


def test_verified_context_and_credential_trace_expose_only_their_declared_fields(monkeypatch):
    context = {"projectId": "project-one", "deckId": "deck", "conversationId": "conversation",
               "callerCardId": "main", "grantedTools": ["main.context"], "mainEntryAuthorized": True}
    token = SimpleNamespace(subject="private-owner", client_id="private-client", token="private-credential",
        claims={"sub": "private-owner", "project": {**context, "secret": "must-not-leak"}})
    monkeypatch.setattr(mcp_auth, "get_access_token", lambda: token)
    assert mcp_auth.authenticated_project_context() == context
    trace = mcp_auth.credential_trace_fields()
    assert set(trace) == {"subject_hash", "client_hash"}
    assert all(value and "private" not in value for value in trace.values())
    monkeypatch.setattr(mcp_auth, "get_access_token", lambda: None)
    assert mcp_auth.authenticated_project_context() is None
    assert mcp_auth.credential_trace_fields() == {}


@pytest.mark.parametrize("grants", [None, "main.context", [" main.context"], ["main.context", "main.context"], [None]])
def test_context_rejects_malformed_tool_authority(monkeypatch, grants):
    token = SimpleNamespace(claims={"project": {"projectId": "project-one", "deckId": "deck",
        "conversationId": "conversation", "callerCardId": "main", "grantedTools": grants}})
    monkeypatch.setattr(mcp_auth, "get_access_token", lambda: token)
    assert mcp_auth.authenticated_project_context() is None


def test_main_context_is_external_only_not_a_card_grant():
    definitions = {
        definition.canonical_id: definition
        for definition in main_worldview_operations.main_worldview_operation_definitions(
            frozenset({"internal-plugin", "external-mcp"}),
            frozenset({"internal-plugin"}),
        )
    }
    assert definitions["main.context"].external_entry is True
    assert definitions["main.context"].grant_eligible is False


def test_research_binding_is_not_a_shared_hermes_title(monkeypatch):
    async def rpc(method, **params):
        if method == "session.create":
            assert params["source"] == "acp" and params["hidden"] and params["toolsets"] == []
            # A titled create reopens an existing title before checking the request ID.
            return {"session_id": params.get("title") or params["request_id"]}
        assert method == "session.resume"
        assert params["omit_messages"] is True
        headers = params["editor"]["mcp_servers"][0]["headers"]
        assert {item["name"]: item["value"] for item in headers}["X-Tool-Restriction"] == "reads"
        return {"session_id": params["session_id"]}

    client = SimpleNamespace(rpc=AsyncMock(side_effect=rpc))
    verify = AsyncMock()
    monkeypatch.setattr(hermes_team_client, "_verify_inventory", verify)
    async def check():
        request = {"profile": "main", "purpose": "reads", "credential": "fixture"}
        return [await hermes_team_client._restricted_session(client, {**request, "bindingId": key})
                for key in ["actor-a", "actor-b", "actor-a"]]
    assert asyncio.run(check()) == ["actor-a", "actor-b", "actor-a"]
    assert [call.args[0] for call in client.rpc.await_args_list] == ["session.create", "session.resume"] * 3
    assert verify.await_count == 3


def test_research_resume_fails_closed_before_tools_or_submission(monkeypatch):
    client = SimpleNamespace(rpc=AsyncMock(side_effect=[{"session_id": "bound"}, {"session_id": "other"}]))
    verify = AsyncMock()
    monkeypatch.setattr(hermes_team_client, "_verify_inventory", verify)
    with pytest.raises(ValueError, match="conversation_changed"):
        asyncio.run(hermes_team_client._restricted_session(client, {
            "bindingId": "actor", "profile": "main", "purpose": "reads", "credential": "fixture",
        }))
    verify.assert_not_awaited()


def test_mismatched_profile_never_reaches_the_research_inventory_or_result():
    client = SimpleNamespace(rpc=AsyncMock(return_value={"profile_name": "builder"}))
    with pytest.raises(ValueError, match="conversation_changed"):
        asyncio.run(hermes_team_client._session_info(client, "bound", "main"))
    client.rpc.assert_awaited_once_with("session.info", session_id="bound", profile="main")


def test_caller_cannot_resume_another_research_session(monkeypatch):
    client = SimpleNamespace(rpc=AsyncMock(return_value={"session_id": "owned"}))
    verify = AsyncMock()
    monkeypatch.setattr(hermes_team_client, "_verify_inventory", verify)
    with pytest.raises(ValueError, match="conversation_changed"):
        asyncio.run(hermes_team_client._restricted_session(client, {
            "bindingId": "actor", "profile": "main", "purpose": "reads",
            "credential": "fixture", "sessionId": "other",
        }))
    assert client.rpc.await_count == 1
    verify.assert_not_awaited()


def test_receipt_bound_to_authenticated_actor_project_and_agent(monkeypatch, tmp_path):
    identity = ["issuer", "owner", "project", "deck", "card", "main"]
    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", "test-secret")
    monkeypatch.setattr(team_operations, "_scope", lambda target: (
        identity, {"id": identity[4], "title": target}, "fixture", tmp_path))
    exchange = AsyncMock(return_value={"sessionId": "conversation", "admissionId": "task", "status": "queued"})
    monkeypatch.setattr(team_operations, "_exchange", exchange)
    async def check():
        prompt = {"target": "@Main", "requestId": "request_one", "text": "Research question"}
        first = await team_operations.send_message(**prompt)
        original = exchange.await_args.args[1]
        assert await team_operations.send_message(**prompt) == first
        assert exchange.await_args.args[1] == original
        assert original["purpose"] == "reads"
        receipt = {key: first[key] for key in ("requestId", "admission", "conversation", "proof")}
        receipt["target"] = prompt["target"]
        await team_operations.read_receipt(**receipt)
        assert "credential" not in exchange.await_args.args[1]
        for field in ["conversation", "admission", "requestId", "proof"]:
            with pytest.raises(team_operations.ApplicationToolError, match="invalid_receipt"):
                await team_operations.read_receipt(**{**receipt, field: "different"})
        for idx, old in enumerate(identity):
            identity[idx] = "other"
            with pytest.raises(team_operations.ApplicationToolError, match="invalid_receipt"):
                await team_operations.read_receipt(**receipt)
            identity[idx] = old
        assert exchange.await_count == 3
    asyncio.run(check())


def test_public_research_discovery_matches_dispatch_and_excludes_other_writes(monkeypatch):
    from app import mcp_catalog_projection, mcp_catalog_runtime, mcp_request_dispatch

    tools = asyncio.run(mcp_catalog_projection.application_tools())
    names = {t.name for t in tools}
    entries = {"main.context", "main.team", "main.message", "main.receipt"}
    writes = {"agentgraph.publish", "worldview.set_capability"}
    assert entries | writes <= names
    context = {"mainEntryAuthorized": True, "grantedTools": list(writes), "projectId": "project",
               "conversationId": "project", "deckId": "deck", "callerCardId": "main"}
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: None)
    monkeypatch.setattr(mcp_auth, "access_token_available", lambda: True)
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: context)
    monkeypatch.setattr(mcp_catalog_runtime, "published_mcp_tool_names", lambda: names)
    monkeypatch.setattr(mcp_catalog_runtime, "catalog_or_error", lambda: tools)
    monkeypatch.setattr(mcp_catalog_runtime, "_CATALOG_STATE", "ready")
    host = {"state": "ready", "toolCount": len(names)}
    monkeypatch.setattr(mcp_catalog_runtime, "catalog_diagnostics", lambda: host)
    result = asyncio.run(mcp_request_dispatch.dispatch_tool("main.context", {}))
    assert result.is_error is False
    diagnostics = json.loads(result.content[0].text)["diagnostics"]
    assert diagnostics["requestCatalog"] == {"listed": sorted(entries), "allowed": sorted(entries)}
    assert "requestCatalog" not in host
    for authorized in [True, False]:
        context["mainEntryAuthorized"] = authorized
        expected = entries if authorized else set()
        listed = {tool.name for tool in mcp_catalog_projection.catalog_for_request(tools)}
        callable_names = {n for n in entries | writes if mcp_request_dispatch.request_tool_is_allowed(n)}
        assert listed & (entries | writes) == expected == callable_names
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: None)
    assert not mcp_catalog_projection.catalog_for_request(tools)
    assert not any(mcp_request_dispatch.request_tool_is_allowed(n) for n in entries)
    assert asyncio.run(mcp_request_dispatch.dispatch_tool("main.context", {})).is_error
