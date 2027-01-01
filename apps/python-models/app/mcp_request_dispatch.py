"""Canonical MCP request authorization, dispatch, timeout, and typed results."""

# Entity: MCP Host
# Relationship: This file dispatches one MCP request under a bounded timeout and returns protocol-declared outcomes without interpreting result prose.
# Entity: Tool Catalog
# Relationship: Dispatches canonical operations under their exact grants and reports only the authenticated caller's visible tool names in Main diagnostics.
# Entity: Authentication
# Relationship: Enforces the public OAuth tool ceiling during dispatch and injects only the authenticated Project, Card and caller scope.

from __future__ import annotations

import asyncio
import inspect
import json
from typing import Any
from uuid import uuid4

from app import mcp_codeforest, mcp_public, mcp_auth, mcp_catalog_runtime, mcp_observability, mcp_provider_operations
from app.application_tool_error import ApplicationToolError
from app.python_models.operation_definition import OperationDefinition, allowed_operation_keys
from app.python_models.tool_registry import operation_definition, tool_access
from mcp.types import CallToolResult, TextContent

MCP_CALL_TIMEOUT_SECONDS = 30.0
ENGRAPHIS_OPERATION_TIMEOUT_SECONDS = 120.0


def _tool_error_result(
    error: str,
    *,
    failure_code: str,
    category: str,
    dependency: str = "mcp",
    retryable: bool = False,
) -> CallToolResult:
    payload = {
        "ok": False,
        "error": error,
        "failureCode": failure_code,
        "errorCategory": category,
        "retryable": retryable,
        "dependency": dependency,
    }
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload))],
        structuredContent=payload,
        isError=True,
    )


def request_tool_is_allowed(
    name: str,
    definition: OperationDefinition | None = None,
) -> bool:
    if mcp_codeforest.is_card_tool_name(name):
        return mcp_codeforest.card_tool_is_allowed(name)
    if name == mcp_codeforest.STATUS or name in mcp_codeforest.NAMES:
        if not mcp_codeforest.actor():
            return False
        if name == mcp_codeforest.STATUS:
            return bool(mcp_auth.authenticated_project_context() or mcp_codeforest.grants())
        return any(mcp_codeforest.permitted(r, mcp_codeforest.NAMES[name]) for r in mcp_codeforest.grants().values())
    resolved_definition = definition or operation_definition(name)
    access = (
        resolved_definition.access
        if resolved_definition is not None
        else tool_access(name)
    )
    principal = mcp_auth.internal_mcp_principal()
    if (
        mcp_provider_operations.is_provider_operation_name(name)
        and name not in mcp_catalog_runtime.published_mcp_tool_names()
    ):
        return False
    # The public host preserves the canonical unknown-tool error from dispatch.
    # Internal catalog/graph-read principals remain read-only infrastructure.
    if access is None:
        return principal is None
    if principal is None:
        if not mcp_auth.access_token_available():
            return True
        context = mcp_auth.authenticated_project_context()
        if resolved_definition is not None and resolved_definition.external_entry:
            if name not in mcp_auth.PUBLIC_ENTRY_NAMES:
                return False
            return (
                context is not None
                and context.get(mcp_auth.PROJECT_CONTEXT_MAIN_ENTRY_FIELD) is True
                and name in mcp_catalog_runtime.published_mcp_tool_names()
            )
        granted = set((context or {}).get(mcp_auth.PROJECT_CONTEXT_TOOLS_FIELD) or [])
        return (
            name in mcp_catalog_runtime.published_mcp_tool_names()
            and name in granted
            and mcp_auth.public_operator_tool_is_allowed(name, access)
        )
    kind = str(principal.get("kind") or "")
    if kind == "catalog-reader":
        return False
    if kind == "card-runtime":
        context = mcp_auth.authenticated_project_context()
        granted = set((context or {}).get(mcp_auth.PROJECT_CONTEXT_TOOLS_FIELD) or [])
        return (
            name in mcp_catalog_runtime.published_mcp_tool_names()
            and name in granted
        )
    if kind == "graph-read":
        grants = mcp_auth.validated_principal_tool_names(
            principal.get("grantedTools")
        )
        return access == "read" and grants is not None and name in grants
    return False
async def list_resources() -> list[Any]:
    mcp_observability.trace(
        "resources_list",
        mcp_method="resources/list",
        response_status=200,
        result_category="empty_catalog",
        completed=True,
        **mcp_auth.credential_trace_fields(),
    )
    return []
SERVER_OWNED_ARGUMENTS = {
    "projectId",
    "deckId",
    "conversationId",
    "correlationId",
    "senderAgentId",
    "parentRunId",
    "originatingRunId",
    "_callerCardId",
    "_sourceCardId",
    "_sourceExecution",
    "_mainContext",
    "_catalogDiagnostics",
    "_authenticatedProjectId",
}
async def dispatch_tool(
    name: str,
    arguments: dict[str, Any],
    *, metadata: dict[str, Any] | None = None,
) -> Any:
    if mcp_codeforest.is_card_tool_name(name):
        return await mcp_codeforest.dispatch_card_tool(name, arguments)
    if name == mcp_codeforest.STATUS or name in mcp_codeforest.NAMES:
        return await mcp_codeforest.dispatch(name, arguments)
    context = mcp_auth.authenticated_project_context()
    principal = mcp_auth.internal_mcp_principal()
    if context is None and principal and principal.get("kind") == "graph-read":
        # Pre-dispatch reads have real project/Card identity but no Run yet.
        # Keep their provider graph scope without fabricating runtime telemetry.
        context = {
            "projectId": principal["projectId"], "deckId": principal["deckId"],
            "callerCardId": principal["callerCardId"],
            "conversationId": principal.get("conversationId", ""),
        }
    if (
        mcp_provider_operations.is_provider_operation_name(name)
        and name not in mcp_catalog_runtime.published_mcp_tool_names()
    ):
        return _tool_error_result(
            f"unknown_tool: {name}",
            failure_code="unknown_tool",
            category="NOT_FOUND",
        )
    definition = operation_definition(name)
    if definition is None:
        return _tool_error_result(
            f"unknown_tool: {name}",
            failure_code="unknown_tool",
            category="NOT_FOUND",
        )
    if not request_tool_is_allowed(name, definition):
        return _tool_error_result(
            f"tool_not_granted: {name}",
            failure_code="tool_not_granted",
            category="AUTHORIZATION",
        )
    public = principal is None and mcp_auth.access_token_available()
    if public and not mcp_public.accepts(name, arguments):
        return _tool_error_result("public_arguments_denied", failure_code="public_arguments_denied", category="AUTHORIZATION")
    allowed = allowed_operation_keys(definition)
    server_injected = definition.server_injected_arguments
    dispatcher_context = definition.dispatcher_context_arguments
    args = dict(arguments or {})
    supplied_identity = sorted(
        (SERVER_OWNED_ARGUMENTS | set(server_injected)) & args.keys()
    )
    if supplied_identity:
        return _tool_error_result(
            "caller_identity_rejected: " + ",".join(supplied_identity),
            failure_code="caller_identity_rejected",
            category="INVALID_ARGUMENT",
        )
    if "_sourceExecution" in dispatcher_context:
        execution = (metadata or {}).get("hermes.execution")
        fields = {"profile", "sessionId", "turnId", "toolCallId"}
        missing_optional = execution is None and not definition.requires_execution_reference
        if not missing_optional and (
            context is None or not principal or principal.get("kind") != "card-runtime"
            or not isinstance(execution, dict) or set(execution) != fields
            or any(not isinstance(execution.get(field), str)
                   or not execution[field].strip() or execution[field] != execution[field].strip()
                   or len(execution[field]) > 256
                   or any(ord(char) < 32 for char in execution[field]) for field in fields)
        ):
            return _tool_error_result(
                "hermes_execution_reference_required", failure_code="hermes_execution_reference_required",
                category="INVALID_ARGUMENT", dependency="tool-runtime",
            )
        if not missing_optional and execution["profile"] != principal.get("profile"):
            return _tool_error_result(
                "hermes_execution_profile_mismatch", failure_code="hermes_execution_profile_mismatch",
                category="AUTHORIZATION", dependency="tool-runtime",
            )
        args["_sourceExecution"] = None if missing_optional else {"runtime": "hermes", **execution}
    if context is not None:
        try:
            for field in ("projectId", "deckId", "conversationId"):
                if field in dispatcher_context:
                    if (name == "agentgraph.inspect" and field == "conversationId"
                            and (args.get("runId") or args.get("projectWide") is True)):
                        continue
                    args[field] = str(context[field])
            if "_sourceCardId" in dispatcher_context:
                args["_sourceCardId"] = str(context["callerCardId"])
            if "_callerCardId" in dispatcher_context:
                args["_callerCardId"] = str(context["callerCardId"])
            if "_authenticatedProjectId" in dispatcher_context:
                args["_authenticatedProjectId"] = str(context["projectId"])
            if "_mainContext" in dispatcher_context:
                args["_mainContext"] = {
                    field: str(context[field]) for field in mcp_auth.PROJECT_CONTEXT_FIELDS
                }
            if "_catalogDiagnostics" in dispatcher_context:
                diagnostics = dict(mcp_catalog_runtime.catalog_diagnostics())
                if principal is None and mcp_auth.access_token_available():
                    # Use the same projection as tools/list on this OAuth request.
                    # Never disclose other profiles' grants or the unfiltered catalog.
                    visible = await mcp_catalog_runtime.list_tools()
                    diagnostics = {"sourceCurrent": diagnostics.get("sourceCurrent"),
                                   "connection": mcp_codeforest.connection_health()}
                    diagnostics["requestCatalog"] = {
                        "listed": sorted(tool.name for tool in visible),
                        "allowed": sorted(tool.name for tool in visible if request_tool_is_allowed(tool.name)),
                    }
                args["_catalogDiagnostics"] = diagnostics
            if "senderAgentId" in allowed:
                args["senderAgentId"] = str(context["callerCardId"])
            if "correlationId" in allowed:
                args["correlationId"] = f"external-mcp:{uuid4()}"
            missing_injected = sorted(
                server_injected - args.keys()
                if definition.external_source_id != "graphiti"
                else frozenset()
            )
            if missing_injected:
                raise ValueError(
                    "server_injected_argument_unavailable:" + ",".join(missing_injected)
                )
        except (KeyError, RuntimeError, ValueError):
            return _tool_error_result(
                "server_context_unavailable",
                failure_code="server_context_unavailable",
                category="INTERNAL",
                dependency="tool-runtime",
            )
    caller_card_id = str(args.get("_callerCardId", "") or "").strip()
    if not caller_card_id and context is not None:
        caller_card_id = str(context.get("callerCardId") or "").strip()
    if "_callerCardId" in dispatcher_context:
        args["_callerCardId"] = caller_card_id
    extra = [k for k in args.keys() if k not in allowed]
    if extra:
        return _tool_error_result(
            f"tool_arguments_rejected: {','.join(sorted(extra))}",
            failure_code="tool_arguments_rejected",
            category="INVALID_ARGUMENT",
        )
    try:
        result = definition.handler(**args)
        if inspect.isawaitable(result):
            result = await result
    except ApplicationToolError as error:
        return _tool_error_result(
            str(error),
            failure_code="application_tool_failure",
            category="APPLICATION",
            dependency="tool-runtime",
        )
    if public:
        result = mcp_public.project(name, result)
    if isinstance(result, CallToolResult):
        return result
    if isinstance(result, list):
        return CallToolResult(content=result, isError=False)
    result_text = json.dumps(result, default=str, ensure_ascii=False)
    return CallToolResult(
        content=[TextContent(type="text", text=result_text)],
        structuredContent=result if isinstance(result, dict) else None,
        isError=(
            isinstance(result, dict)
            and (result.get("ok") is False or bool(result.get("error")))
        ),
    )


def mcp_tool_timeout_seconds(name: str) -> float:
    if name in {"codeforest_run_tests", "codeforest_refresh_project"} and mcp_codeforest.card_tool_is_allowed(name):
        return 270.0
    if name in {"documents.ingest", "documents.import_pdf"}:
        # Bounded sequential embedding batches can exceed ordinary read latency.
        # Finish below the existing 300 s Hermes MCP/server HTTP budget.
        return 270.0
    if name == "trading.pick_stocks":
        # Issuer reads precede the pinned screener's 200 s subprocess deadline.
        # Leave room to record the Book within the 300 s MCP transport budget.
        return 270.0
    if name == "trading.chart_image":
        # Headless Chromium can start lazily; the isolated local render is bounded separately.
        return 90.0
    if name == "trading.get_state":
        # A cold broker observation can serialize behind another Card's read.
        return 60.0
    if name == "graphiti.add_know":
        return mcp_provider_operations.GRAPHITI_KNOW_WRITE_TIMEOUT_SECONDS
    if name in {'building_model.read_case', 'building_model.edit_inputs'}:
        return 960.0  # Existing Python rails worker: 900 s; HTTP forwarding: 930 s.
    definition = operation_definition(name)
    if definition is not None and definition.external_source_id == "openstudio":
        return 600.0
    if name == "engraphis_remember":
        # Semantic extraction and storage can exceed the ordinary read deadline.
        return 190.0
    if name.startswith("engraphis_"):
        # Engraphis semantic reads may cold-load the embedding/reranking stack.
        # Keep one bounded provider-family budget instead of per-tool exceptions.
        return ENGRAPHIS_OPERATION_TIMEOUT_SECONDS
    return MCP_CALL_TIMEOUT_SECONDS


async def execute_tool_request(
    name: str,
    arguments: dict[str, Any],
    *,
    transport: str,
    metadata: dict[str, Any] | None = None,
) -> Any:
    tool_name = str(name or "").strip()
    trace_fields = {
        "tool_transport": transport,
        "tool_name": tool_name[:160],
        **(mcp_auth.credential_trace_fields() if transport == "mcp" else {}),
    }
    mcp_observability.trace("tool_call_started", **trace_fields)
    try:
        result = await asyncio.wait_for(
            dispatch_tool(tool_name, arguments, **({"metadata": metadata} if metadata else {})),
            timeout=mcp_tool_timeout_seconds(tool_name),
        )
        result_category = mcp_observability.tool_result_category(result)
        mcp_observability.trace(
            "tool_call_completed",
            **trace_fields,
            response_status=500 if result_category == "tool_error" else 200,
            result_category=result_category,
            completed=True,
        )
        return result
    except Exception as error:
        failure = mcp_observability.typed_failure(
            error,
            dependency="mcp" if transport == "mcp" else "tool-runtime",
        )
        mcp_observability.trace(
            "tool_call_failed",
            **trace_fields,
            response_status=500,
            result_category="tool_error",
            exception_class=error.__class__.__name__,
            completed=True,
        )
        result = CallToolResult(
            content=[
                TextContent(
                    type="text",
                    text=json.dumps({
                        key: failure[key]
                        for key in (
                            "ok",
                            "error",
                            "failureCode",
                            "errorCategory",
                            "retryable",
                            "dependency",
                        )
                    }),
                )
            ],
            isError=True,
        )
        return result


async def call_tool(name: str, arguments: dict[str, Any], *, metadata: dict[str, Any] | None = None) -> Any:
    return await execute_tool_request(
        name,
        arguments,
        transport="mcp",
        metadata=metadata,
    )
