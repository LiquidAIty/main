"""CodeForest MCP catalogs for authenticated internal Cards and the public connector."""
# Entity: MCP Host
# Relationship: Discovers the installed CodeForest MCP and forwards only exact Card-granted or public-connector operations.
# Entity: Authentication
# Relationship: Preserves Card-profile and Auth0 connector boundaries for their separate CodeForest capabilities.
from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import hmac
import http.client
import json
import os
import threading
from pathlib import Path
from typing import Any
from uuid import UUID

from mcp.types import CallToolResult, TextContent, Tool
from app import mcp_auth

CONTRACT = json.loads(Path(__file__).with_name("codeforest_v1.json").read_text(encoding="utf-8"))
DIRECTORY = Path(os.environ.get("CODEFOREST_CONNECTION_DIR") or
                 Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "CodeForest/connections")
STATUS = "connection_status"
LOCAL_MCP_HOST = "127.0.0.1"
LOCAL_MCP_PORT = 5288
LOCAL_MCP_PATH = "/api/codeforest/mcp"
# Local graph, verification and interruption controls stay on the developer's computer.
READS = {name for name, spec in CONTRACT.items() if not spec["write"]}
CARD_MAIN_READ_TOOLS = frozenset({
    "get_selection", "list_entities", "list_categories", "get_entity",
    "get_category_working_set", "get_file_context", "get_document_context",
    "list_documents", "get_document", "search_knowledge", "git_status",
    "validate_knowledge", "audit_repository", "git_diff", "git_log",
    "review_change", "list_source_files", "get_feature_mini_spec",
    "review_assignment",
})
CARD_BUILDER_TOOLS = CARD_MAIN_READ_TOOLS | frozenset({
    "focus_files", "read_source", "search_cbm", "run_tests",
    "publish_review_findings", "refresh_project",
})
_INTERNAL_TOOL_CATALOG: tuple[Tool, ...] | None = None
_INTERNAL_TOOL_DETAILS: dict[str, dict[str, Any]] = {}
_INTERNAL_TOOL_CATALOG_LOCK = threading.RLock()
NAMES = {"codeforest_" + name: name for name in sorted(READS - {"connected_coder", "work_status"})}
NAMES.update(coder_status="connected_coder", coder_message="submit_prompt", coder_work_status="work_status",
             coder_goal="author_goal")
SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}


def actor() -> str | None:
    access = mcp_auth.get_access_token()
    if access is None or mcp_auth.internal_mcp_principal() is not None or mcp_auth.TOOL_RESTRICTION.get():
        return None
    claims = getattr(access, "claims", {}) or {}
    if not getattr(access, "subject", None) or not claims.get("iss") or claims.get("sub") != access.subject:
        return None
    if (not mcp_auth.OAUTH_ENFORCED or access.client_id != mcp_auth.AUTH0_CLIENT_ID
            or access.resource != mcp_auth.PUBLIC_MCP_RESOURCE_URL.rstrip("/")
            or claims["iss"].rstrip("/") != mcp_auth.AUTH0_ISSUER_URL.rstrip("/")
            or mcp_auth.AUTH0_REQUIRED_SCOPE not in access.scopes):
        return None
    return principal_key(claims["iss"], access.subject, access.client_id)


def principal_key(issuer: str, subject: str, client: str) -> str:
    return hashlib.sha256((issuer.rstrip("/") + "\0" + subject + "\0" + client).encode()).hexdigest()


def grants(*, before_refresh: bool = False) -> dict[str, dict]:
    key = actor()
    if not key:
        return {}
    try:
        config = json.loads((DIRECTORY / "access.json").read_text(encoding="utf-8"))
        if config.get("version") != 1 or config.get("enabled") is not True:
            return {}
        rows = config["accounts"].get(key, [])
        issued = (getattr(mcp_auth.get_access_token(), "claims", {}) or {}).get("iat", 0)
        result = {}
        for row in rows:
            rid = row["repositoryId"]
            if row.get("enabled") is not True or str(UUID(rid)) != rid or rid in result:
                continue
            if not before_refresh and row.get("validAfter", 0) > issued:
                continue
            if row.get("management") not in ("independent", "builder"):
                continue
            if row.get("projectId") and row["projectId"] != (mcp_auth.authenticated_project_context() or {}).get("projectId"):
                continue
            if not isinstance(row["permissions"], list) or not all(isinstance(p, str) for p in row["permissions"]):
                continue
            result[rid] = row
        return result
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def permitted(row: dict, name: str) -> bool:
    if row["management"] == "builder" and name in {"submit_prompt", "cancel_work", "run_verification"}:
        return False
    return set(CONTRACT[name]["scope"]) <= set(row["permissions"])


def _caller_headers(rid: str, body: bytes) -> dict[str, str]:
    """Bind only server-verified identity to this exact private provider request."""
    account = actor()
    grant = grants().get(rid)
    if not account or not grant:
        raise ValueError("access_revoked")
    resource = mcp_auth.PUBLIC_MCP_RESOURCE_URL.rstrip("/")
    connector = hashlib.sha256((resource + "\0" + mcp_auth.AUTH0_CLIENT_ID).encode()).hexdigest()
    scope = f"{account}:{connector}:{grant.get('validAfter', 0)}"
    key = (DIRECTORY / "control.key").read_bytes().strip()
    if len(key) < 40:
        raise ValueError("provider_credential_unavailable")
    mac = hmac.digest(key, f"{rid}\n{scope}\n".encode() + body, "sha256")
    return {"X-CodeForest-Scope": scope, "X-CodeForest-Proof": mac.hex()}


def _post(rid: str, method: str, params: dict, timeout: float) -> dict:
    # No host, URL, credential, path or HTTP header is taken from a tool argument.
    token = (DIRECTORY / (rid + ".token")).read_text(encoding="utf-8").strip()
    if len(token) < 40 or not token.isascii() or not all(c.isalnum() or c in "-_" for c in token):
        raise ValueError("provider_credential_unavailable")
    connection = http.client.HTTPConnection("127.0.0.1", 5292, timeout=timeout)
    try:
        envelope = {"jsonrpc": "2.0", "method": method, "params": params}
        if not method.startswith("notifications/"):
            envelope["id"] = 1
        body = json.dumps(envelope).encode()
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if method == "tools/call" and params["name"] in {
                "connected_coder", "submit_prompt", "work_status", "recent_requests"}:
            headers.update(_caller_headers(rid, body))
        connection.request("POST", "/mcp", body, headers)
        reply = connection.getresponse()
        if method.startswith("notifications/") and reply.status == 202:
            return {}
        if reply.status != 200:
            raise ValueError("provider_unavailable")
        body = reply.read(524289)
        if len(body) > 524288:
            raise ValueError("response_too_large")
        payload = json.loads(body)
        if payload.get("jsonrpc") != "2.0" or payload.get("id") != 1 or not isinstance(payload.get("result"), dict):
            raise ValueError("invalid_provider_response")
        return payload["result"]
    finally:
        connection.close()


def _discover(rid: str) -> set[str]:
    meta = _post(rid, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                 "clientInfo": {"name": "shared-plugin", "version": "1.0.0"}}, .7)
    if (meta.get("serverInfo", {}).get("name") != "codeforest"
            or not meta["serverInfo"]["version"].startswith("1.")
            or meta.get("_meta", {}).get("repositoryId") != rid
            or meta.get("protocolVersion") != "2025-03-26"):
        raise ValueError("provider_mismatch")
    _post(rid, "notifications/initialized", {}, .45)
    tools = _post(rid, "tools/list", {}, .7)["tools"]
    return {t["name"] for t in tools if t.get("name") in CONTRACT and
            _matches_schema(t["name"], t.get("inputSchema"))}


def _matches_schema(name: str, schema: dict | None) -> bool:
    expected = CONTRACT[name]["inputSchema"]
    if schema == expected:
        return True
    # An already running v1 provider supports locally reviewed tasks only.
    # It rejects the optional message field until its next idle restart.
    if name != "submit_prompt":
        return False
    legacy = json.loads(json.dumps(expected))
    legacy["properties"].pop("mode")
    legacy["properties"]["approved"].pop("description", None)
    return schema == legacy


async def discover(rid: str) -> set[str]:
    try:
        return await asyncio.wait_for(asyncio.to_thread(_discover, rid), 2)
    except Exception:
        return set()


def descriptor(name: str, spec: dict) -> Tool:
    return Tool(name=name, title=name.replace("_", " ").title(), description=spec["description"],
                inputSchema=spec["inputSchema"], annotations={"readOnlyHint": not spec["write"],
                "destructiveHint": name == "coder_cancel_work", "openWorldHint": spec["write"],
                "idempotentHint": not spec["write"]})


def schema(name: str) -> dict | None:
    if is_card_tool_name(name):
        return card_tool_schema(name)
    if name == STATUS:
        return SCHEMA
    if name in NAMES:
        return CONTRACT[NAMES[name]]["inputSchema"]
    return None


async def tools() -> list[Tool]:
    if not actor() or not (mcp_auth.authenticated_project_context() or grants()):
        return []
    items = [descriptor(STATUS, {"inputSchema": SCHEMA, "write": False, "description":
        "Identify this account's selected LiquidAIty Project, available CodeForest worktrees, granted tools and coding threads. Verify the destination before any request."})]
    enabled = grants()
    available = await asyncio.gather(*(discover(key) for key in enabled))
    allowed = {op for row, names in zip(enabled.values(), available) for op in names if permitted(row, op)}
    return items + [descriptor(name, CONTRACT[op]) for name, op in NAMES.items() if op in allowed]


def _local_mcp_request(
    method: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 8,
) -> dict[str, Any]:
    request_id = 1
    envelope: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if not method.startswith("notifications/"):
        envelope["id"] = request_id
    if params is not None:
        envelope["params"] = params
    connection = http.client.HTTPConnection(LOCAL_MCP_HOST, LOCAL_MCP_PORT, timeout=timeout)
    try:
        body = json.dumps(envelope).encode()
        connection.request("POST", LOCAL_MCP_PATH, body, {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Origin": f"http://{LOCAL_MCP_HOST}:{LOCAL_MCP_PORT}",
        })
        response = connection.getresponse()
        if method.startswith("notifications/") and response.status == 202:
            return {}
        if response.status != 200:
            raise ValueError("codeforest_mcp_unavailable")
        raw = response.read(524289)
        if len(raw) > 524288:
            raise ValueError("codeforest_mcp_response_too_large")
        payload = json.loads(raw)
        if (
            not isinstance(payload, dict)
            or payload.get("jsonrpc") != "2.0"
            or payload.get("id") != request_id
            or not isinstance(payload.get("result"), dict)
        ):
            raise ValueError("codeforest_mcp_response_invalid")
        return payload["result"]
    finally:
        connection.close()


def _installed_tool_catalog() -> tuple[Tool, ...]:
    """Cache exact tool names, schemas, descriptions and effects from installed CodeForest MCP."""
    global _INTERNAL_TOOL_CATALOG, _INTERNAL_TOOL_DETAILS
    with _INTERNAL_TOOL_CATALOG_LOCK:
        if _INTERNAL_TOOL_CATALOG is not None:
            return _INTERNAL_TOOL_CATALOG
        meta = _local_mcp_request("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "liquidaity", "version": "1.0.0"},
        })
        server = meta.get("serverInfo")
        if not isinstance(server, dict) or server.get("name") != "codeforest":
            raise ValueError("codeforest_mcp_provider_mismatch")
        _local_mcp_request("notifications/initialized")
        response = _local_mcp_request("tools/list")
        raw_tools = response.get("tools")
        if not isinstance(raw_tools, list):
            raise ValueError("codeforest_mcp_catalog_invalid")
        tools_by_name: dict[str, Tool] = {}
        details: dict[str, dict[str, Any]] = {}
        for raw in raw_tools:
            if not isinstance(raw, dict):
                raise ValueError("codeforest_mcp_tool_invalid")
            source_name = raw.get("name")
            description = raw.get("description")
            input_schema = raw.get("inputSchema")
            annotations = raw.get("annotations")
            if (
                not isinstance(source_name, str)
                or not source_name
                or not isinstance(description, str)
                or not description
                or not isinstance(input_schema, dict)
                or input_schema.get("type") != "object"
                or not isinstance(annotations, dict)
                or not isinstance(annotations.get("readOnlyHint"), bool)
                or not isinstance(annotations.get("destructiveHint"), bool)
            ):
                raise ValueError("codeforest_mcp_tool_definition_invalid")
            name = "codeforest_" + source_name
            if name in tools_by_name:
                raise ValueError("codeforest_mcp_duplicate_tool:" + name)
            input_schema = deepcopy(input_schema)
            properties = input_schema.get("properties")
            if not isinstance(properties, dict) or not isinstance(properties.get("repo"), dict):
                raise ValueError("codeforest_mcp_repo_scope_missing")
            if properties["repo"].get("type") != "string":
                raise ValueError("codeforest_mcp_repo_scope_invalid")
            required = input_schema.get("required") or []
            if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
                raise ValueError("codeforest_mcp_required_arguments_invalid")
            if "repo" not in required:
                input_schema["required"] = [*required, "repo"]
            annotations = deepcopy(annotations)
            read_only = annotations["readOnlyHint"] is True
            annotations.setdefault("idempotentHint", read_only)
            annotations.setdefault("openWorldHint", not read_only)
            grant_profiles = []
            if read_only and source_name in CARD_MAIN_READ_TOOLS:
                grant_profiles.append("main")
            if source_name in CARD_BUILDER_TOOLS:
                grant_profiles.append("builder")
            source_metadata = {
                "sourceId": "codeforest",
                "namespace": "codeforest",
                "providerToolName": source_name,
                "connectionKind": "private-runtime",
                "publication": "private-runtime",
                "access": "read" if read_only else "write",
                "available": True,
                "grantEligible": bool(grant_profiles),
                "grantProfiles": grant_profiles,
                "canonicalInputSchema": deepcopy(input_schema),
                "serverInjectedArguments": [],
                "dispatcherContextArguments": [],
                "dispatcherOwner": "mcp_codeforest",
                "authenticatedProjection": True,
            }
            tools_by_name[name] = Tool(
                name=name,
                title=raw.get("title") or source_name.replace("_", " ").title(),
                description=description,
                inputSchema=input_schema,
                outputSchema=deepcopy(raw.get("outputSchema"))
                if isinstance(raw.get("outputSchema"), dict) else None,
                annotations=annotations,
                meta={"liquidaitySource": source_metadata},
            )
            details[name] = {
                "sourceName": source_name,
                "annotations": deepcopy(annotations),
                "grantProfiles": grant_profiles,
            }
        _INTERNAL_TOOL_CATALOG = tuple(tools_by_name[name] for name in sorted(tools_by_name))
        _INTERNAL_TOOL_DETAILS = details
        return _INTERNAL_TOOL_CATALOG


def card_profile() -> str | None:
    principal = mcp_auth.internal_mcp_principal()
    if not principal or principal.get("kind") != "card-runtime":
        return None
    profile = str(principal.get("profile") or "")
    if profile not in {"main", "builder"}:
        return None
    context = mcp_auth.authenticated_project_context()
    # The backend resolves the signed profile to one saved Card. Its ID can differ.
    return profile if context and context.get("callerCardId") else None


def catalog_reader() -> bool:
    principal = mcp_auth.internal_mcp_principal()
    return bool(principal and principal.get("kind") == "catalog-reader")


def _card_tool_names(profile: str) -> frozenset[str]:
    source_names = CARD_MAIN_READ_TOOLS if profile == "main" else CARD_BUILDER_TOOLS
    return frozenset("codeforest_" + name for name in source_names)


def _card_tool_schema(tool: Tool) -> dict[str, Any]:
    schema_ = deepcopy(tool.input_schema)
    properties = schema_.get("properties")
    if not isinstance(properties, dict) or not isinstance(properties.get("repo"), dict):
        raise ValueError("codeforest_mcp_repo_scope_missing")
    repo = properties["repo"]
    if repo.get("type") != "string":
        raise ValueError("codeforest_mcp_repo_scope_invalid")
    required = schema_.get("required")
    if required is None:
        required = []
    if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
        raise ValueError("codeforest_mcp_required_arguments_invalid")
    if "repo" not in required:
        schema_["required"] = [*required, "repo"]
    return schema_


def _card_tool_projection(tool: Tool) -> Tool:
    output_schema = getattr(tool, "output_schema", None)
    return Tool(
        name=tool.name,
        title=tool.title,
        description=tool.description,
        inputSchema=_card_tool_schema(tool),
        outputSchema=deepcopy(output_schema) if isinstance(output_schema, dict) else None,
        annotations=deepcopy(tool.annotations),
        meta=deepcopy(tool.meta),
    )


def is_card_tool_name(name: str) -> bool:
    profile = card_profile()
    return bool(profile and name in _card_tool_names(profile))


def card_tool_is_allowed(name: str) -> bool:
    profile = card_profile()
    if not profile:
        return False
    context = mcp_auth.authenticated_project_context() or {}
    granted = set(context.get(mcp_auth.PROJECT_CONTEXT_TOOLS_FIELD) or [])
    if name not in granted:
        return False
    return card_tool_access_for_profile(profile, name) is not None


def card_tool_access_for_profile(profile: str, name: str) -> str | None:
    if profile not in {"main", "builder"} or name not in _card_tool_names(profile):
        return None
    try:
        _installed_tool_catalog()
    except Exception:
        return None
    details = _INTERNAL_TOOL_DETAILS.get(name)
    if not details:
        return None
    read_only = details["annotations"].get("readOnlyHint") is True
    if profile == "main" and not read_only:
        return None
    return "read" if read_only else "write"


def card_tool_available_for_profile(profile: str, name: str) -> bool:
    return card_tool_access_for_profile(profile, name) is not None


async def catalog_tools() -> list[Tool]:
    """Expose the installed provider's factual catalog to the authenticated Card editor."""
    catalog = await asyncio.to_thread(_installed_tool_catalog)
    return [tool.model_copy(deep=True) for tool in catalog]


async def card_tools() -> list[Tool]:
    profile = card_profile()
    if not profile:
        return []
    context = mcp_auth.authenticated_project_context() or {}
    granted = set(context.get(mcp_auth.PROJECT_CONTEXT_TOOLS_FIELD) or [])
    allowed = _card_tool_names(profile) & granted
    if not allowed:
        return []
    try:
        catalog = await asyncio.to_thread(_installed_tool_catalog)
    except Exception:
        return []
    return [
        _card_tool_projection(tool)
        for tool in catalog
        if tool.name in allowed
        and card_tool_available_for_profile(profile, tool.name)
    ]


def card_tool_schema(name: str) -> dict | None:
    if not is_card_tool_name(name):
        return None
    try:
        catalog = _installed_tool_catalog()
    except Exception:
        return None
    tool = next((tool for tool in catalog if tool.name == name), None)
    if tool is None or not card_tool_is_allowed(name):
        return None
    try:
        return _card_tool_schema(tool)
    except ValueError:
        return None


async def dispatch_card_tool(name: str, args: dict) -> CallToolResult:
    if not card_tool_is_allowed(name):
        return _result({"error": "tool_not_granted"}, True)
    try:
        catalog = await asyncio.to_thread(_installed_tool_catalog)
    except Exception:
        return _result({"error": "codeforest_mcp_unavailable"}, True)
    tool = next((tool for tool in catalog if tool.name == name), None)
    details = _INTERNAL_TOOL_DETAILS.get(name)
    if tool is None or details is None:
        return _result({"error": "unknown_tool"}, True)
    if not isinstance(args, dict):
        return _result({"error": "invalid_arguments"}, True)
    try:
        schema_ = _card_tool_schema(tool)
    except ValueError:
        return _result({"error": "provider_schema_invalid"}, True)
    properties = schema_.get("properties") or {}
    if not isinstance(properties, dict):
        return _result({"error": "provider_schema_invalid"}, True)
    required = schema_.get("required") or []
    if (
        any(not isinstance(key, str) for key in required)
        or not set(required) <= args.keys()
        or (schema_.get("additionalProperties") is False and set(args) - properties.keys())
    ):
        return _result({"error": "invalid_arguments"}, True)
    repo = args.get("repo")
    if not isinstance(repo, str) or not os.path.isabs(repo):
        return _result({"error": "absolute_selected_folder_required"}, True)
    source_name = str(details["sourceName"])
    timeout = 240 if source_name == "refresh_project" else 180 if source_name == "run_tests" else 30
    try:
        payload = await asyncio.to_thread(
            _local_mcp_request,
            "tools/call",
            {"name": source_name, "arguments": dict(args)},
            timeout=timeout,
        )
        return CallToolResult.model_validate(payload)
    except Exception:
        error = "codeforest_mcp_outcome_unknown" if source_name in {"run_tests", "refresh_project"} else "codeforest_mcp_unavailable"
        return _result({"error": error}, True)


def _result(payload: dict, failed: bool = False) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
                          structuredContent=payload, isError=failed)


async def _invoke(rid: str, operation: str, args: dict, timeout: float) -> dict:
    reply = await asyncio.wait_for(asyncio.to_thread(_post, rid, "tools/call",
        {"name": operation, "arguments": args}, timeout), timeout + .15)
    data = reply.get("structuredContent")
    if reply.get("isError") or not isinstance(data, dict):
        code = (data or {}).get("error") if isinstance(data, dict) else None
        if code in {"target_mismatch", "stale_revision", "thread_busy", "request_conflict", "path_unavailable",
                    "graph_unavailable", "baseline_unavailable", "unknown_request", "execution_not_authorized",
                    "verification_unavailable", "repository_replaced", "invalid_arguments", "pending_or_conflicting_request",
                    "coder_does_not_support_native_goal", "goal_conflict", "goal_not_found", "goal_revision_required"}:
            return {"error": code}
        raise ValueError("provider_unavailable")
    return data


async def _status(rid: str, row: dict) -> dict | None:
    if not permitted(row, "repository_status"):
        return None
    base = {"repositoryId": rid, "available": False}
    try:
        catalog = await discover(rid)
        if "repository_status" not in catalog:
            return base
        operations = ["repository_status"]
        if "connected_coder" in catalog and permitted(row, "connected_coder"):
            operations.append("connected_coder")
        results = await asyncio.gather(*(_invoke(rid, op, {"repositoryId": rid}, 5) for op in operations),
                                       return_exceptions=True)
        repo = results[0]
        if len(results) > 1 and isinstance(results[1], dict) and results[1].get("repositoryId") == rid:
            base["coder"] = results[1]
            base["label"] = results[1].get("label")
            goal = next((coder.get("goal") for coder in results[1].get("coders", [])
                         if isinstance(coder, dict) and coder.get("goal")), None)
            if goal:
                base["goal"] = goal
        if isinstance(repo, dict) and repo.get("repositoryId") == rid:
            base.update({key: repo.get(key) for key in ("label", "branch", "head")})
            base.update(available=True, management=row["management"],
                        tools=sorted(k for k,v in NAMES.items() if v in catalog and permitted(row, v)))
        else:
            base["reason"] = "repository_status_unavailable"
    except Exception:
        pass
    return base if grants().get(rid) == row else None


def connection_health() -> dict:
    """Report only this caller's grants, plus non-identifying service health."""
    import time
    from app import mcp_catalog_runtime
    host = mcp_catalog_runtime.catalog_diagnostics()
    now = int(time.time())
    current = grants()
    try:
        saved = json.loads((DIRECTORY / "status.json").read_text(encoding="utf-8"))
        tunnel = saved.get("tunnel") if now - saved["checkedAt"] < 90 else "unchecked"
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        tunnel = "unchecked"
    return {"authenticated": True, "sourceCurrent": host.get("sourceCurrent"),
            "revision": str(host.get("sourceRevision") or "")[:12],
            "host": host.get("catalogState"), "tunnel": tunnel,
            "repositories": len(current),
            "reconnectRequired": bool(set(grants(before_refresh=True)) - set(current))}


async def dispatch(name: str, args: dict) -> CallToolResult:
    key = actor()
    if not key:
        return _result({"error": "tool_not_granted"}, True)
    enabled = grants()
    if name == STATUS:
        if not enabled and not mcp_auth.authenticated_project_context():
            return _result({"error": "tool_not_granted"}, True)
        if args:
            return _result({"error": "no_arguments_expected"}, True)
        context = mcp_auth.authenticated_project_context()
        repos = await asyncio.gather(*(_status(rid, row) for rid,row in enabled.items()))
        return _result({"identity": key[:16], "connection": connection_health(), "liquidaity": {"available": bool(context),
            "projectId": (context or {}).get("projectId"), "mainAvailable": bool((context or {}).get("mainEntryAuthorized"))},
            "codeforest": {"enabled": bool(enabled), "repositories": [r for r in repos if r]}})
    op = NAMES.get(name)
    rid = args.get("repositoryId")
    row = enabled.get(rid) if isinstance(rid, str) else None
    if not row or not op or not permitted(row, op):
        return _result({"error": "tool_not_granted"}, True)
    schema_ = CONTRACT[op]["inputSchema"]
    if set(args) - schema_["properties"].keys() or not set(schema_["required"]) <= args.keys():
        return _result({"error": "invalid_arguments"}, True)
    if op == "submit_prompt" and args.get("coderId") not in ("codex", "deepseek"):
        return _result({"error": "coder_required"}, True)
    if "approved" in schema_["required"] and args.get("approved") is not True:
        return _result({"error": "explicit_approval_required"}, True)
    if op == "submit_prompt" and (args.get("mode", "task") not in ("message", "task") or (
            args.get("mode") == "message" and any(args.get(k) for k in ("files", "tests", "preserve")))):
        return _result({"error": "invalid_arguments"}, True)
    available = await discover(rid)
    if grants().get(rid) != row:
        return _result({"error": "revoked"}, True)
    if op not in available:
        return _result({"error": "provider_unavailable", "retryable": not CONTRACT[op]["write"]}, True)
    try:
        budget = 50 if op == "search_cbm" else 22 if op in {"review_changes", "git_diff", "list_entities", "read_wiki",
                             "read_source", "get_entity", "file_context", "author_goal"} else 12
        data = await _invoke(rid, op, args, budget)
        if grants().get(rid) != row:
            return _result({"error": "revoked"}, True)
        return _result(data, "error" in data)
    except Exception:
        return _result({"error": "outcome_unknown" if CONTRACT[op]["write"] else "provider_unavailable",
                        "retryable": False}, True)
