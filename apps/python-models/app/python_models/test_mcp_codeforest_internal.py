"""Internal Card publication and dispatch for the installed CodeForest MCP."""

# Entity: MCP Host
# Relationship: This file verifies the installed CodeForest catalog is filtered and dispatched under exact Main and Builder Card grants.
# Entity: Authentication
# Relationship: This file verifies internal CodeForest calls keep their saved Card profile and tool-name authority.

import asyncio
from os.path import abspath

from mcp.types import CallToolResult, Tool

from app import mcp_auth, mcp_codeforest, mcp_request_dispatch


def test_card_profile_grants_match_all_installed_codeforest_tools():
    main_read_only = {
        "get_selection", "list_entities", "list_categories", "get_entity",
        "get_category_working_set", "get_file_context", "get_document_context",
        "list_documents", "get_document", "search_knowledge", "validate_knowledge",
        "audit_repository", "git_status", "git_diff", "git_log", "review_change",
        "list_source_files", "get_feature_mini_spec", "review_assignment",
    }
    builder_all = main_read_only | {
        "focus_files", "read_source", "search_cbm", "run_tests",
        "publish_review_findings", "refresh_project",
    }

    assert mcp_codeforest.CARD_MAIN_READ_TOOLS == frozenset(main_read_only)
    assert mcp_codeforest.CARD_BUILDER_TOOLS == frozenset(builder_all)
    assert "propose" not in builder_all


def _tool(name: str, *, read_only: bool) -> Tool:
    source_name = name.removeprefix("codeforest_")
    properties = {"repo": {"type": "string", "description": "Absolute selected folder."}}
    required = []
    if source_name == "run_tests":
        properties["paths"] = {"type": "array", "items": {"type": "string"}}
        required = ["paths"]
    if source_name == "refresh_project":
        properties["mode"] = {"type": "string", "enum": ["full", "moderate", "fast"]}
    return Tool(
        name=name,
        title=source_name.replace("_", " ").title(),
        description=f"Installed CodeForest {source_name} operation.",
        inputSchema={"type": "object", "properties": properties, "required": required,
                     "additionalProperties": False},
        annotations={"readOnlyHint": read_only, "destructiveHint": not read_only},
    )


def _context(profile: str, tools: list[str]) -> dict:
    return {
        "callerCardId": "card_main_chat" if profile == "main" else profile,
        mcp_auth.PROJECT_CONTEXT_TOOLS_FIELD: tools,
    }


def _install_catalog(monkeypatch) -> None:
    tools = (
        _tool("codeforest_list_entities", read_only=True),
        _tool("codeforest_read_source", read_only=False),
        _tool("codeforest_run_tests", read_only=False),
        _tool("codeforest_refresh_project", read_only=False),
    )
    details = {
        tool.name: {
            "sourceName": tool.name.removeprefix("codeforest_"),
            "annotations": {
                "readOnlyHint": tool.annotations.read_only_hint,
                "destructiveHint": tool.annotations.destructive_hint,
            },
        }
        for tool in tools
    }
    monkeypatch.setattr(mcp_codeforest, "_INTERNAL_TOOL_CATALOG", tools)
    monkeypatch.setattr(mcp_codeforest, "_INTERNAL_TOOL_DETAILS", details)


def test_main_gets_only_granted_read_only_installed_codeforest_tools(monkeypatch):
    _install_catalog(monkeypatch)
    granted = ["codeforest_list_entities", "codeforest_read_source", "codeforest_run_tests"]
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: {
        "kind": "card-runtime", "profile": "main",
    })
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: _context("main", granted))

    tools = asyncio.run(mcp_codeforest.card_tools())

    assert [tool.name for tool in tools] == ["codeforest_list_entities"]
    assert tools[0].description == "Installed CodeForest list_entities operation."
    assert tools[0].input_schema["required"] == ["repo"]
    assert mcp_codeforest.schema("codeforest_list_entities") == tools[0].input_schema
    assert mcp_codeforest.card_tool_is_allowed("codeforest_list_entities")
    assert not mcp_codeforest.card_tool_is_allowed("codeforest_run_tests")


def test_builder_gets_only_granted_codeforest_development_tools(monkeypatch):
    _install_catalog(monkeypatch)
    granted = ["codeforest_list_entities", "codeforest_run_tests"]
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: {
        "kind": "card-runtime", "profile": "builder",
    })
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: _context("builder", granted))

    tools = asyncio.run(mcp_codeforest.card_tools())

    assert [tool.name for tool in tools] == granted
    assert mcp_codeforest.card_tool_is_allowed("codeforest_run_tests")
    assert not mcp_codeforest.card_tool_is_allowed("codeforest_read_source")


def test_internal_dispatch_preserves_profile_grants_and_calls_installed_mcp(monkeypatch):
    _install_catalog(monkeypatch)
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: {
        "kind": "card-runtime", "profile": "builder",
    })
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: _context(
        "builder", ["codeforest_run_tests"],
    ))
    calls = []

    def local_call(method, params=None, *, timeout=8):
        calls.append((method, params, timeout))
        return {"content": [{"type": "text", "text": "focused tests passed"}], "isError": False}

    monkeypatch.setattr(mcp_codeforest, "_local_mcp_request", local_call)
    args = {"repo": "C:/Projects/LiquidAIty/main",
            "paths": ["client/src/features/agentbuilder/core/AgentBuilderRail.spec.tsx"]}

    result = asyncio.run(mcp_request_dispatch.dispatch_tool("codeforest_run_tests", args))

    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert calls == [("tools/call", {
        "name": "run_tests", "arguments": args,
    }, 180)]


def test_internal_card_cannot_call_ungranted_or_unscoped_codeforest_tools(monkeypatch):
    _install_catalog(monkeypatch)
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: {
        "kind": "card-runtime", "profile": "main",
    })
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: _context(
        "main", ["codeforest_list_entities"],
    ))

    assert not mcp_request_dispatch.request_tool_is_allowed("codeforest_run_tests")
    assert not mcp_request_dispatch.request_tool_is_allowed("codeforest_read_source")

    result = asyncio.run(mcp_codeforest.dispatch_card_tool(
        "codeforest_list_entities", {"repo": "relative-folder"},
    ))

    assert result.is_error is True
    assert result.structured_content == {"error": "absolute_selected_folder_required"}


def test_refresh_project_requires_a_builder_grant_and_forwards_the_selected_repo(monkeypatch):
    _install_catalog(monkeypatch)
    name = "codeforest_refresh_project"
    principal = {"kind": "card-runtime", "profile": "builder"}
    context = _context("builder", [])
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: principal)
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: context)
    assert not mcp_codeforest.card_tool_is_allowed(name)
    context.update(_context("builder", [name]))
    assert mcp_codeforest.card_tool_is_allowed(name)
    assert not mcp_codeforest.card_tool_available_for_profile("main", name)
    calls = []

    def local_call(method, params=None, *, timeout=8):
        calls.append((method, params, timeout))
        return {"content": [{"type": "text", "text": "completed"}], "isError": False}

    monkeypatch.setattr(mcp_codeforest, "_local_mcp_request", local_call)
    args = {"repo": abspath("C:/Projects/LiquidAIty/main"), "mode": "fast"}
    result = asyncio.run(mcp_request_dispatch.dispatch_tool(name, args))
    assert not result.is_error
    assert calls == [("tools/call", {"name": "refresh_project", "arguments": args}, 240)]


def test_installed_codeforest_tool_catalog_preserves_private_runtime_profiles():
    from app.python_models.tool_catalog import materialize_live_tool_catalog

    schema = {
        "type": "object",
        "properties": {"repo": {"type": "string"}},
        "required": ["repo"],
        "additionalProperties": True,
    }
    raw = {
        "sourceId": "codeforest",
        "name": "codeforest_list_entities",
        "providerToolName": "list_entities",
        "namespace": "codeforest",
        "connectionKind": "private-runtime",
        "publication": "private-runtime",
        "title": "List Entities",
        "description": "List the installed CodeForest Entities.",
        "available": True,
        "grantEligible": True,
        "grantProfiles": ["main", "builder"],
        "access": "read",
        "inputSchema": schema,
        "canonicalInputSchema": schema,
        "serverInjectedArguments": [],
        "dispatcherContextArguments": [],
        "dispatcherOwner": "mcp_codeforest",
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    }
    catalog = materialize_live_tool_catalog([raw])
    descriptor = next(item for item in catalog if item["canonicalId"] == "codeforest_list_entities")

    assert descriptor["canonicalId"] == "codeforest_list_entities"
    assert descriptor["publications"] == ["card-profile"]
    assert descriptor["grantProfiles"] == ["main", "builder"]


def test_saved_card_tool_eligibility_is_profile_scoped(monkeypatch):
    from app.python_models.tool_registry import card_tool_selection_is_eligible

    eligible = {
        ("main", "codeforest_list_entities"),
        ("builder", "codeforest_list_entities"),
        ("builder", "codeforest_run_tests"),
    }
    monkeypatch.setattr(
        mcp_codeforest,
        "card_tool_available_for_profile",
        lambda profile, name: (profile, name) in eligible,
    )

    assert card_tool_selection_is_eligible("codeforest_list_entities", profile="main")
    assert card_tool_selection_is_eligible("codeforest_run_tests", profile="builder")
    assert not card_tool_selection_is_eligible("codeforest_run_tests", profile="main")
    assert not card_tool_selection_is_eligible("codeforest_run_tests")
