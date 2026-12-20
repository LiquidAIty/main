"""MCP Streamable HTTP and protocol contract tests."""

# Entity: MCP Host
# Relationship: This file exercises the real local Streamable HTTP host with official clients to verify stateless requests, transport security, protocol compatibility, readiness, and provider lifecycle.
# Entity: Authentication
# Relationship: Exercises real signed-credential verification, exact saved Project/profile grants, the fixed public-operator ceiling, request isolation and key rotation.
# Entity: Public Project Operator
# Relationship: Checks OAuth roster discovery, account-bound research receipts, retries and revocation over real MCP clients with disposable identity and agent fixtures.
# Entity: Tool Catalog
# Relationship: This file verifies each authenticated client sees the exact unique subset of the canonical catalog granted to its saved Card context.
# Entity: CodeGraph
# Relationship: Verifies host-owned provider reuse with a bounded CBM test double; this HTTP contract suite never launches another CBM frontend or claims live CodeGraph proof.
# Entity: TaskGraphs
# Relationship: Checks the optional task-status selector is discoverable through authenticated Canvas readers without granting caller-chosen Project scope.

import json
import os
import socket
import sys
import time
import jwt

import pytest

_APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

from app.python_models.provider_config import ensure_env_loaded

ensure_env_loaded()

from app import mcp_transport

from app import (
    mcp_auth,
    mcp_catalog_projection,
    mcp_catalog_runtime,
    mcp_cbm_provider,
    mcp_graphiti_provider,
    mcp_provider_operations,
)
from app.python_models.test_mcp_contract_support import (
    clear_live_provider_operations,
    tool_result_wire_text,
)


TEST_SECRET = "http-contract-only-not-a-product-secret" * 2


def signed(**changes):
    claims = {"iss": mcp_auth.INTERNAL_MCP_ISSUER, "aud": mcp_auth.INTERNAL_MCP_AUDIENCE,
        "sub": "project-runtime", "iat": int(time.time()), "principal": {"kind": "project-runtime",
            "ownerUserId": "owner", "projectId": "project-1", "deckId": "deck_builder"}}
    claims.update(changes)
    return jwt.encode(claims, TEST_SECRET, algorithm="HS256")


def test_missing_signing_secret_or_malformed_bearer_never_becomes_anonymous_access(monkeypatch):
    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", "")
    assert mcp_auth.McpTokenVerifier()._verify_sync(signed()) is None
    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", TEST_SECRET)
    assert all(mcp_auth.McpTokenVerifier()._verify_sync(token) is None for token in ("", "not-a-jwt", "a.b.c"))


def test_private_publication_restricts_existing_builder_grants_only(monkeypatch):
    from types import SimpleNamespace
    from app import mcp_auth
    principal = {"kind": "card-runtime", "profile": "builder"}
    context = {"projectId": "existing", "deckId": "saved", "conversationId": "existing",
               "callerCardId": "builder", "mainEntryAuthorized": False,
               "grantedTools": ["creative_canvas.read", "creative_canvas.edit", "card.create", "worker.write"]}
    claims = {"internal": principal, "project": context}
    monkeypatch.setattr(mcp_auth, "get_access_token", lambda: SimpleNamespace(claims=claims))
    before = mcp_auth.authenticated_project_context()
    token = mcp_auth.TOOL_RESTRICTION.set("publication")
    try:
        scoped = mcp_auth.authenticated_project_context()
        assert scoped["grantedTools"] == ["creative_canvas.edit", "creative_canvas.read"]
        assert scoped["mainEntryAuthorized"] is False
        principal["profile"] = "main"
        assert mcp_auth.authenticated_project_context() is None
        claims.pop("internal")
        assert mcp_auth.authenticated_project_context() is None
    finally:
        mcp_auth.TOOL_RESTRICTION.reset(token)
    assert mcp_auth.authenticated_project_context() == before


def test_profile_context_is_reset_even_when_a_request_fails():
    import asyncio
    async def rejected(_scope, _receive, _send):
        assert mcp_auth.requested_card_profile() == "card-one"
        raise RuntimeError("request failed")
    with pytest.raises(RuntimeError, match="request failed"):
        asyncio.run(mcp_transport._CardProfileContextMiddleware(rejected)(
            {"type": "http", "headers": [(b"x-liquidaity-hermes-profile", b"card-one")]}, None, None))
    assert mcp_auth.requested_card_profile() == ""
    assert mcp_auth.requested_project_id() == ""


def test_public_operator_ignores_profile_headers_and_has_a_read_only_non_code_non_trading_ceiling(monkeypatch):
    captured = []

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return json.dumps({"ok": True, "context": {
                "projectId": "project-1",
                "deckId": "deck_builder",
                "conversationId": "project-1",
                "callerCardId": "card_main_chat",
                "grantedTools": ["project.retrieve", "card.create", "cbm.search_code", "trading.open_paper_order"],
                "mainEntryAuthorized": True,
            }}).encode()

    def open_request(request, **_):
        captured.append(json.loads(request.data.decode()))
        return _Response()

    monkeypatch.setattr(mcp_auth, "open_backend_request", open_request)
    profile_token = mcp_auth.set_requested_card_profile("builder")
    try:
        context = mcp_auth._resolve_external_project_context_sync(
            "https://issuer.example/", "owner-subject",
        )
    finally:
        mcp_auth.reset_requested_card_profile(profile_token)

    assert context is not None
    assert captured == [{
        "issuer": "https://issuer.example/",
        "subject": "owner-subject",
        "projectId": "",
    }]
    assert mcp_auth.public_operator_tool_is_allowed("project.retrieve", "read")
    assert not mcp_auth.public_operator_tool_is_allowed("project.retrieve", "write")
    assert not mcp_auth.public_operator_tool_is_allowed("card.create", "write")
    assert not mcp_auth.public_operator_tool_is_allowed("cbm.search_code", "read")
    assert not mcp_auth.public_operator_tool_is_allowed("trading.open_paper_order", "write")


@pytest.mark.parametrize("value", ("0", "65536", "-1", "not-a-port", ""))
def test_streamable_http_port_rejects_invalid_values(value):
    with pytest.raises(RuntimeError, match="mcp_http_port_invalid"):
        mcp_transport.validated_http_mcp_port(value)


def test_streamable_http_port_accepts_valid_value():
    assert mcp_transport.validated_http_mcp_port("8765") == 8765


def _public_connections(monkeypatch, main_context):
    """Use isolated test keys, two account bindings, and the real public MCP projection."""
    from types import SimpleNamespace
    from cryptography.hazmat.primitives.asymmetric import rsa
    from app import team_operations

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for field, value in {
        "OAUTH_ENFORCED": True, "PUBLIC_MCP_RESOURCE_URL": "https://project.example/mcp",
        "AUTH0_AUDIENCE": "https://project.example/mcp", "AUTH0_ISSUER_URL": "https://identity.example/",
        "AUTH0_CLIENT_ID": "review-client", "AUTH0_REQUIRED_SCOPE": "liquidaity.main",
    }.items():
        monkeypatch.setattr(mcp_auth, field, value)
    config = mcp_auth.oauth_config()
    verifier = mcp_auth.McpTokenVerifier(config, SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key())))
    monkeypatch.setattr(mcp_auth, "McpTokenVerifier", lambda _: verifier)

    # Deliberately include two older editing actions that stale clients may
    # still offer. Neither action can be granted by the public connection.
    grants = ["main.context", "project.retrieve", "canvas.inspect", "agentgraph.publish", "worldview.set_capability"]
    bindings = {actor: {**main_context, "grantedTools": grants} for actor in ("alice", "bob")}
    monkeypatch.setattr(mcp_auth, "_resolve_external_project_context_sync",
                        lambda issuer, subject: bindings.get(subject) if issuer == config.issuer_url else None)
    monkeypatch.setattr(team_operations, "dotenv_values", lambda *a, **kw: {"MCP_LIQUIDAITY_API_KEY": signed()})
    roster = [{"id": identity, "title": title, "runtime": {"kind": "hermes", "profile": profile, "mode": mode}}
              for identity, title, profile, mode in (("card_main_chat", "Main", "main", "main"),
                  ("card-one", "Analyst", "card-one", "delegate"), ("card-two", "Other", "card-two", "delegate"))]
    deck = {"nodes": roster, "edges": [{"source": "card_main_chat", "target": "card-one", "edgeType": "flow"}]}
    monkeypatch.setattr(team_operations, "load_deck", lambda *args: {"deck": deck, "meta": {"projectName": "Review"}})

    # Stop at the Hermes client boundary. Assert delivery counts and actor
    # bindings here. Real agent completion needs separate end-to-end proof.
    delivered = {}
    async def exchange(_home, request):
        if "admissionId" in request:
            return {"sessionId": request["sessionId"], "admissionId": request["admissionId"], "status": "queued"}
        assert request["purpose"] == "reads"
        conversation = request["bindingId"]
        if request.get("sessionId") and request["sessionId"] != conversation:
            raise team_operations.ApplicationToolError("conversation_changed")
        admission = delivered.setdefault(request["submissionId"], str(len(delivered)+1))
        return {"sessionId": conversation, "admissionId": admission, "status": "queued"}
    monkeypatch.setattr(team_operations, "_exchange", exchange)

    def bearer(actor):
        now = int(time.time())
        return jwt.encode({"iss": config.issuer_url, "aud": config.audience, "azp": config.client_id,
                           "sub": actor, "scope": config.required_scope, "iat": now, "exp": now + 240},
                          key, algorithm="RS256")
    return bearer, bindings, delivered


async def _check_public_clients(endpoint, public):
    from contextlib import asynccontextmanager
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    bearer, bindings, delivered = public

    @asynccontextmanager
    async def client(actor, mode="auto"):
        async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + bearer(actor)},
                                     timeout=15, trust_env=False) as connection:
            async with Client(streamable_http_client(endpoint, http_client=connection),
                              mode=mode, read_timeout_seconds=15) as session:
                yield session

    async def result(session, name, args):
        response = await session.call_tool(name, args)
        assert not response.is_error, name
        return json.loads(response.content[0].text)

    prompt = {"target": "@Main", "requestId":"review-01", "text": "Which source documents this result?"}
    expected = {"connection_status", "main.context", "main.team", "main.message", "main.receipt", "project.retrieve", "canvas.inspect"}
    async with client("alice") as first:
        tools = (await first.list_tools(cache_mode="refresh")).tools
        assert len(tools) == len(expected) and {tool.name for tool in tools} == expected
        canvas = next(tool for tool in tools if tool.name == "canvas.inspect")
        properties = canvas.input_schema["properties"]
        assert not {"projectId", "deckId"}.intersection(properties)
        assert properties["taskResult"]["properties"]["statusOnly"] == {"type": "boolean"}
        assert (await first.call_tool("canvas.inspect", {
            "projectId": "another", "taskResult": {"taskId": "t_10000000", "statusOnly": True}
        })).is_error
        context = await result(first, "main.context", {})
        assert context["diagnostics"]["requestCatalog"] == {"allowed": sorted(expected), "listed": sorted(expected)}
        team = await result(first, "main.team", {})
        assert [card["address"] for card in team["agents"]] == ["@Main", "@Analyst"]
        assert (await first.call_tool("main.message", {**prompt, "target": "@Other"})).is_error
        assert (await first.call_tool("main.message", {**prompt, "target": "@Analyst"})).is_error
        assert (await first.call_tool("main.message", {**prompt, "projectId": "other"})).is_error
        assert not delivered
        queued = await result(first, "main.message", prompt)
        assert queued["status"] == "queued" and queued.get("answer") is None
        receipt = {k: queued[k] for k in ("conversation", "admission", "proof", "requestId")}
        receipt["target"] = prompt["target"]
    async with client("alice", "legacy") as reopened, client("bob") as other:
        assert {t.name for t in (await reopened.list_tools(cache_mode="refresh")).tools} == expected
        assert (await result(reopened, "main.message", prompt))["admission"] == queued["admission"]
        assert len(delivered) == 1
        assert (await other.call_tool("main.receipt", receipt)).is_error
        assert (await result(reopened, "main.receipt", receipt))["status"] == "queued"
        followup = {**prompt, "requestId": "review-02", "conversation": queued["conversation"], "text": "How old is it?"}
        assert (await other.call_tool("main.message", followup)).is_error
        assert (await result(reopened, "main.message", followup))["conversation"] == queued["conversation"]
        assert len(delivered) == 2
        bindings.pop("alice")
        assert not (await reopened.list_tools(cache_mode="refresh")).tools
        assert (await reopened.call_tool("canvas.inspect", {
            "taskResult": {"taskId": "t_10000000", "statusOnly": True}
        })).is_error
        assert (await reopened.call_tool("main.receipt", receipt)).is_error
        assert (await reopened.call_tool("main.message", prompt)).is_error
        assert len(delivered) == 2
        assert {t.name for t in (await other.list_tools(cache_mode="refresh")).tools} == expected


@pytest.mark.parametrize("public_oauth", [False, True], ids=["card-runtime", "public-oauth"])
def test_authenticated_streamable_http_is_stateless_across_fresh_official_sdk_clients(
    monkeypatch, clear_live_provider_operations, public_oauth,
):
    import asyncio
    import httpx
    import httpx2
    import mcp_host
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    from mcp.types import Tool, CallToolResult, TextContent

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    main_context = {
        "projectId": "project-1",
        "deckId": "deck_builder",
        "conversationId": "project-1",
        "callerCardId": "card_main_chat",
        "grantedTools": ["calculator", "cbm.search_graph", "main.context"],
        "mainEntryAuthorized": True,
    }
    project_contexts = {
        "main": main_context,
        "card-one": {
            "projectId": "project-1",
            "deckId": "deck_builder",
            "conversationId": "card-session-one",
            "callerCardId": "card-one",
            "grantedTools": ["cbm.search_graph"],
        },
        "card-two": {
            "projectId": "project-1",
            "deckId": "deck_builder",
            "conversationId": "card-session-two",
            "callerCardId": "card-two",
            "grantedTools": ["cbm.search_graph", "get_market_snapshot"],
        },
    }

    provider_calls = {"open": 0, "close": 0}
    class TestProvider:
        async def call_tool(self, name, arguments, **_kwargs):
            assert name == "search_graph" and arguments["limit"] == 1
            return CallToolResult(content=[TextContent(type="text", text=json.dumps({"testProvider": True, "nodes": []}))])
        async def __aexit__(self, *_):
            provider_calls["close"] += 1
    async def open_provider(*_args, **_kwargs):
        provider_calls["open"] += 1
        return TestProvider(), (Tool(name="search_graph", description="Test-owned provider seam",
            inputSchema={"type": "object", "properties": {"project": {"type": "string"},
                "name_pattern": {"type": "string"}, "limit": {"type": "integer"}, "format": {"type": "string"}},
                "additionalProperties": False}),)
    async def no_graphiti():
        return []

    monkeypatch.setattr(mcp_host, "MCP_TRANSPORT", "streamable-http")
    monkeypatch.setattr(mcp_auth, "OAUTH_ENFORCED", False)
    monkeypatch.setattr(mcp_auth, "PUBLIC_MCP_RESOURCE_URL", "")
    monkeypatch.setattr(mcp_transport, "HTTP_MCP_PORT", port)
    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", TEST_SECRET)
    monkeypatch.setattr(mcp_auth, "_resolve_internal_card_context_sync", lambda principal: project_contexts.get(principal['profile']))
    monkeypatch.setattr(mcp_cbm_provider, "_open_cbm_client", open_provider)
    monkeypatch.setattr(mcp_graphiti_provider, "graphiti_tools", no_graphiti)
    monkeypatch.setattr(mcp_catalog_runtime, "_CATALOG_STATE", "initializing")
    monkeypatch.setattr(mcp_catalog_runtime, "_CATALOG_FAILURE", None)
    monkeypatch.setattr(mcp_catalog_runtime, "_CATALOG_TOOLS", None)
    monkeypatch.setattr(mcp_catalog_runtime, "_CATALOG_INITIALIZATION_TASK", None)

    stack_bearer = signed()
    public = _public_connections(monkeypatch, main_context) if public_oauth else None

    async def check():
        server_task = asyncio.create_task(mcp_host.main())
        try:
            failure = None
            for _ in range(50):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        pass
                    break
                except Exception as error:
                    failure = error
                    await asyncio.sleep(0.1)
            else:
                raise failure or RuntimeError("http_mcp_not_ready")

            async with httpx.AsyncClient(timeout=2) as readiness_client:
                for _ in range(450):
                    readiness = await readiness_client.get(
                        f"http://127.0.0.1:{port}/health/ready"
                    )
                    if readiness.status_code == 200:
                        break
                    if readiness.json().get("catalogState") == "failed":
                        raise RuntimeError(readiness.text)
                    await asyncio.sleep(0.1)
                else:
                    raise RuntimeError("http_mcp_catalog_not_ready")

            endpoint = f"http://127.0.0.1:{port}/mcp"
            if public:
                await _check_public_clients(endpoint, public)
                return
            async with httpx.AsyncClient(timeout=2) as security_client:
                assert (await security_client.head(endpoint)).status_code == 403
                with monkeypatch.context() as unavailable:
                    def outage(_principal):
                        raise mcp_auth.CardContextUnavailable()
                    unavailable.setattr(mcp_auth, "_resolve_internal_card_context_sync", outage)
                    response = await security_client.post(endpoint,headers={
                        "Authorization": f"Bearer {stack_bearer}", "X-LiquidAIty-Hermes-Profile":"main"})
                    assert response.status_code == 503
                    assert response.json() == {"error":"card_context_unavailable"}
                    assert (await security_client.head(endpoint)).status_code == 403
                probe = await security_client.head(endpoint, headers={
                    "Authorization": f"Bearer {signed()}", "X-LiquidAIty-Hermes-Profile": "main"})
                assert probe.status_code == 200
                assert probe.headers["content-type"] == "application/json"
                assert not probe.content
                for headers in ({}, {"Authorization": "Bearer invalid"},
                    {"Authorization": f"Bearer {signed()}", "X-LiquidAIty-Hermes-Profile": "wrong"}):
                    denied = await security_client.post(f"http://127.0.0.1:{port}/mcp", headers=headers, json={})
                    assert denied.status_code == 403
                    assert "www-authenticate" not in denied.headers
                for extra in ({"host": "untrusted.example"}, {"origin": "https://untrusted.example"}):
                    accepted = await security_client.post(f"http://127.0.0.1:{port}/mcp",
                        headers={"Authorization": f"Bearer {signed()}", "X-LiquidAIty-Hermes-Profile": "main",
                                 "Accept": "application/json, text/event-stream", **extra},
                        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                            "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "contract-test", "version": "1"}}})
                    assert accepted.status_code == 200

            async def fresh_client(profile, *, mode="auto", inspect_main=False):
                response_session_ids = []

                async def observe(response):
                    response_session_ids.append(response.headers.get("mcp-session-id"))

                async with httpx2.AsyncClient(
                    headers={"Authorization": f"Bearer {stack_bearer}", "X-LiquidAIty-Hermes-Profile": profile},
                    event_hooks={"response": [observe]},
                    timeout=60,
                ) as http_client:
                    transport = streamable_http_client(
                        f"http://127.0.0.1:{port}/mcp",
                        http_client=http_client,
                    )
                    async with Client(
                        transport,
                        mode=mode,
                        read_timeout_seconds=60,
                    ) as session:
                        listed_tools = (
                            await session.list_tools(cache_mode="refresh")
                        ).tools
                        actual = sorted(tool.name for tool in listed_tools)
                        catalog_identity = mcp_catalog_projection.catalog_identity(
                            listed_tools
                        )
                        cbm_project = "-".join(
                            part.rstrip(":")
                            for part in mcp_provider_operations._CBM_HOST_REPO_ROOT
                            .replace("\\", "/")
                            .split("/")
                            if part
                        )
                        cbm_result = await session.call_tool("cbm.search_graph", {
                            "project": cbm_project,
                            "name_pattern": ".*lifecycle.*",
                            "limit": 1,
                            "format": "json",
                        })
                        assert cbm_result.is_error is not True
                        cbm_payload = json.loads(cbm_result.content[0].text)
                        visible_context = None
                        if inspect_main:
                            calculator_result = await session.call_tool(
                                "calculator", {"expression": "2 + 3 * 4"}
                            )
                            assert calculator_result.is_error is not True
                            assert json.loads(calculator_result.content[0].text) == "14.0"
                            result = await session.call_tool("main.context", {})
                            visible_context = json.loads(result.content[0].text)["context"]
                            forged = await session.call_tool("main.context", {"projectId": "other-project"})
                            assert forged.is_error is True
                            invalid = await session.call_tool("not_a_real_tool", {})
                        else:
                            calculator_denied = await session.call_tool(
                                "calculator", {"expression": "2 + 3 * 4"}
                            )
                            assert calculator_denied.is_error is True
                        protocol_version = session.protocol_version
                assert response_session_ids
                assert all(value is None for value in response_session_ids)
                assert isinstance(cbm_payload, dict)
                if inspect_main:
                    assert len(result.content) == 1
                    assert "executionReceipt" not in tool_result_wire_text(result)
                    assert invalid.is_error is True
                    assert len(invalid.content) == 1
                    assert "executionReceipt" not in tool_result_wire_text(invalid)
                assert mcp_cbm_provider._CBM_CLIENT is not None
                return (
                    actual,
                    visible_context,
                    catalog_identity,
                    id(mcp_cbm_provider._CBM_CLIENT),
                    protocol_version,
                )

            # Close and recreate the Main client around two distinct saved-Card
            # Project contexts. All four requests remain stateless at the outer
            # HTTP boundary and use the same host-owned CBM child.
            first = await fresh_client(
                "main", mode="auto", inspect_main=True,
            )
            card_one, card_two = await asyncio.gather(fresh_client("card-one"), fresh_client("card-two"))
            second = await fresh_client(
                "main", mode="legacy", inspect_main=True,
            )
            first_catalog, first_context, first_identity, first_cbm_client, first_protocol = first
            second_catalog, second_context, second_identity, second_cbm_client, second_protocol = second
            assert first_catalog == second_catalog
            assert first_catalog == [
                "calculator", "cbm.search_graph", "main.context",
            ]
            assert card_one[0] == ["cbm.search_graph"]
            assert card_two[0] == ["cbm.search_graph", "get_market_snapshot"]
            assert len(first_catalog) == len(set(first_catalog))
            assert not any(name.startswith("liquidaity.") for name in first_catalog)
            assert not any(name.startswith("liquidaity_liquidaity_") for name in first_catalog)
            assert not any(name.startswith("mcp__") for name in first_catalog)
            assert first_context == second_context == {
                key: value for key, value in main_context.items()
                if key not in {"grantedTools", "mainEntryAuthorized"}
            }
            assert first_identity == second_identity
            assert card_one[2] != card_two[2]
            assert first_cbm_client == card_one[3] == card_two[3] == second_cbm_client
            assert first_protocol == "2026-07-28"
            assert second_protocol in {
                "2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25",
            }
            base_identity = mcp_catalog_projection.catalog_identity(
                list(mcp_catalog_runtime._CATALOG_TOOLS or ())
            )
            assert len(first_catalog) <= base_identity[0]
            assert readiness.json()["toolCount"] == base_identity[0]
            assert readiness.json()["uniqueToolCount"] == base_identity[0]
            assert readiness.json()["catalogHash"] == base_identity[1]
            # Saved grant changes are re-read for each HTTP request, not frozen
            # into a connection or shared with another profile's concurrent call.
            async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {signed()}",
                "X-LiquidAIty-Hermes-Profile": "main"}) as http_client:
                async with Client(streamable_http_client(f"http://127.0.0.1:{port}/mcp", http_client=http_client)) as session:
                    assert len((await session.list_tools(cache_mode="refresh")).tools) == 3
                    main_context["grantedTools"] = ["main.context"]
                    assert [tool.name for tool in (await session.list_tools(cache_mode="refresh")).tools] == ["main.context"]
                    assert (await session.call_tool("calculator", {"expression": "1 + 1"})).is_error is True
            async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {signed(principal={'kind': 'catalog-reader'})}"}) as http_client:
                async with Client(streamable_http_client(f"http://127.0.0.1:{port}/mcp", http_client=http_client)) as session:
                    assert len((await session.list_tools(cache_mode="refresh")).tools) == base_identity[0]
                    denied = await session.call_tool("calculator", {"expression": "1 + 1"})
                    assert denied.is_error is True
                    assert "tool_not_granted" in tool_result_wire_text(denied)
        finally:
            server_task.cancel()
            try:
                await server_task
            except asyncio.CancelledError:
                pass

    asyncio.run(check())
    assert provider_calls == {"open": 1, "close": 1}

def test_card_context_outage_never_grants_access_or_rejects_valid_credentials(monkeypatch):
    from urllib.error import HTTPError, URLError
    import pytest
    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", TEST_SECRET)
    verifier = mcp_auth.McpTokenVerifier()
    profile_token = mcp_auth.set_requested_card_profile("main")
    try:
        for error in (TimeoutError(), URLError("offline"), HTTPError("http://localhost",502,"",{},None)):
            def unavailable(*args, **kwargs):
                raise error
            monkeypatch.setattr(mcp_auth, "open_backend_request", unavailable)
            with pytest.raises(mcp_auth.CardContextUnavailable):
                verifier._verify_sync(signed())
            assert verifier._verify_sync(signed(iss="wrong")) is None
        def denied(*args, **kwargs):
            raise HTTPError("http://localhost",403,"",{},None)
        monkeypatch.setattr(mcp_auth, "open_backend_request", denied)
        assert verifier._verify_sync(signed()) is None
    finally:
        mcp_auth.reset_requested_card_profile(profile_token)


def test_signed_token_verifier_enforces_identity_grants_clock_and_rotation(monkeypatch):
    monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", TEST_SECRET)
    context = {"projectId": "project-1", "deckId": "deck_builder", "conversationId": "project-1",
               "callerCardId": "card_main_chat", "grantedTools": ["main.context"]}
    monkeypatch.setattr(mcp_auth, "_resolve_internal_card_context_sync", lambda _: context)
    verifier = mcp_auth.McpTokenVerifier()
    assert verifier._verify_sync(signed()) is None  # A profile-owned connection must name its profile.
    profile_token = mcp_auth.set_requested_card_profile("main")
    try:
        verified = verifier._verify_sync(signed())
        assert verified is not None and verified.claims['project'] == context
        assert verified.expires_at is None
        assert verifier._verify_sync(signed(exp=1)) is not None  # Explicit current non-expiring contract.
        assert verifier._verify_sync(signed(iss="wrong")) is None
        assert verifier._verify_sync(signed(aud="wrong")) is None
        assert verifier._verify_sync(signed(iat=int(time.time())+300)) is None
        assert verifier._verify_sync(signed(nbf=int(time.time())+300)) is None
        assert verifier._verify_sync(signed(principal={"kind": "card-runtime", "ownerUserId": "owner",
            "projectId": "project-1", "deckId": "deck_builder", "profile": "main"})) is None
        assert verifier._verify_sync(signed(principal={"kind": "unknown"})) is None
        unsupported = jwt.decode(signed(), TEST_SECRET, algorithms=["HS256"], audience=mcp_auth.INTERNAL_MCP_AUDIENCE)
        assert verifier._verify_sync(jwt.encode(unsupported, TEST_SECRET, algorithm="HS384")) is None
        for grants in (["main.context", "main.context"], [" main.context"], [None], "main.context"):
            assert verifier._verify_sync(signed(principal={"kind": "graph-read", "projectId": "project-1",
                "deckId": "deck_builder", "callerCardId": "main", "grantedTools": grants})) is None
        for extra in ({"profile": "main"}, {"grantedTools": ["calculator"]}):
            claims = jwt.decode(signed(), TEST_SECRET, algorithms=["HS256"], audience=mcp_auth.INTERNAL_MCP_AUDIENCE)
            claims['principal'].update(extra)
            assert verifier._verify_sync(jwt.encode(claims, TEST_SECRET, algorithm="HS256")) is None
        for field in ("ownerUserId", "projectId", "deckId"):
            claims = jwt.decode(signed(), TEST_SECRET, algorithms=["HS256"], audience=mcp_auth.INTERNAL_MCP_AUDIENCE)
            claims['principal'].pop(field)
            assert verifier._verify_sync(jwt.encode(claims, TEST_SECRET, algorithm="HS256")) is None
        for setter, resetter, foreign in (
            (mcp_auth.set_requested_project_id, mcp_auth.reset_requested_project_id, "other-project"),
            (mcp_auth.set_requested_deck_id, mcp_auth.reset_requested_deck_id, "other-deck"),
        ):
            scope_token = setter(foreign)
            try:
                assert verifier._verify_sync(signed()) is None
            finally:
                resetter(scope_token)
        monkeypatch.setattr(mcp_auth, "_resolve_internal_card_context_sync", lambda _: None)
        assert verifier._verify_sync(signed()) is None
        monkeypatch.setattr(mcp_auth, "INTERNAL_MCP_SECRET", "rotated-secret" * 4)
        assert verifier._verify_sync(signed()) is None
    finally:
        mcp_auth.reset_requested_card_profile(profile_token)


def test_public_oauth_verifies_pinned_issuer_resource_client_scope_and_signature(monkeypatch):
    from types import SimpleNamespace
    from cryptography.hazmat.primitives.asymmetric import rsa
    from app import team_operations

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    foreign_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    config = mcp_auth.OAuthConfig("https://public.example/mcp", "https://issuer.example/",
        "https://public.example/mcp", "saved-gpt-client", "liquidaity.main")
    verifier = mcp_auth.McpTokenVerifier(config, SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key())))
    monkeypatch.setattr(mcp_auth, "OAUTH_ENFORCED", True)
    context = {"projectId": "project-1", "deckId": "deck_builder", "conversationId": "project-1",
               "callerCardId": "main", "grantedTools": ["main.context"], "mainEntryAuthorized": True}
    monkeypatch.setattr(verifier, "_principal_context", lambda _: context)
    now = int(time.time())
    claims = {"iss": config.issuer_url, "aud": config.audience, "azp": config.client_id,
              "sub": "existing-owner", "scope": "openid liquidaity.main", "iat": now, "exp": now + 300}
    accepted = verifier._verify_sync(jwt.encode(claims, key, algorithm="RS256"))
    assert accepted is not None and accepted.claims['project'] == context
    assert 'internal' not in accepted.claims
    assert accepted.resource == config.resource_url
    # Exercise the same verified OAuth object at the operator boundary with
    # disposable installation and deck fixtures. No real profile is invoked.
    with monkeypatch.context() as scope:
        scope.setattr(mcp_auth, "oauth_config", lambda: config)
        scope.setattr(mcp_auth, "AUTH0_ISSUER_URL", config.issuer_url)
        scope.setattr(mcp_auth, "INTERNAL_MCP_SECRET", TEST_SECRET)
        scope.setattr(mcp_auth, "get_access_token", lambda: accepted)
        scope.setattr(team_operations, "dotenv_values", lambda *a, **kw: {"MCP_LIQUIDAITY_API_KEY": signed()})
        nodes = [{"id": name, "title": name.title(), "runtime": {"kind": "hermes", "profile": name,
                  "mode": "main" if name == "main" else "delegate"}} for name in ("main", "worker", "other")]
        deck = {"nodes": nodes, "edges": [{"source": "main", "target": "worker", "edgeType": "flow"}]}
        scope.setattr(team_operations, "load_deck", lambda *a: {"deck": deck, "meta": {"projectName": "Fixture"}})
        scope.setattr(mcp_auth, "_resolve_internal_card_context_sync", lambda p: {**context, "callerCardId": p["profile"]})
        assert [card["address"] for card in team_operations._scope()["agents"]] == ["@Main", "@Worker"]
        with pytest.raises(team_operations.ApplicationToolError, match="public_messages_require_main"):
            team_operations._scope("@Worker")
        identity, *_ = team_operations._scope("@Main")
        assert identity == [config.issuer_url, "existing-owner", "project-1", "deck_builder", "main", "main"]
        with pytest.raises(team_operations.ApplicationToolError, match="unique_connected_agent_required"):
            team_operations._scope("@Other")
        deck["edges"][0]["enabled"] = False
        with pytest.raises(team_operations.ApplicationToolError, match="unique_connected_agent_required"):
            team_operations._scope("@Worker")
        scope.setattr(team_operations, "dotenv_values", lambda *a, **kw: {"MCP_LIQUIDAITY_API_KEY": signed(
            principal={"kind": "project-runtime", "ownerUserId": "owner", "projectId": "another", "deckId": "deck_builder"})})
        with pytest.raises(team_operations.ApplicationToolError, match="active_project_binding_required"):
            team_operations._scope()
    for changes in ({"iss": "https://foreign.example/"}, {"aud": "other-resource"},
        {"azp": "other-client"}, {"scope": "openid"}, {"sub": ""}, {"exp": now - 60},
        {"iat": now + 60}, {"nbf": now + 60}):
        assert verifier._verify_sync(jwt.encode({**claims, **changes}, key, algorithm="RS256")) is None
    assert verifier._verify_sync(jwt.encode(claims, foreign_key, algorithm="RS256")) is None
    assert verifier._verify_sync(jwt.encode({**claims, "iat": now + 2}, key, algorithm="RS256")) is not None
    for field in ('exp', 'iat', 'sub'):
        incomplete = {k: v for k, v in claims.items() if k != field}
        assert verifier._verify_sync(jwt.encode(incomplete, key, algorithm="RS256")) is None
    monkeypatch.setattr(verifier, "_principal_context", lambda _: None)
    unbound = verifier._verify_sync(jwt.encode(claims, key, algorithm="RS256"))
    assert unbound is not None and 'project' not in unbound.claims
