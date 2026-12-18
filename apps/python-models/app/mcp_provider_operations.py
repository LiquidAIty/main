"""CBM and Graphiti publication, invocation, and result policy."""
# Entity: MCP Host
# Relationship: This file discovers and dispatches bounded CBM and Graphiti provider operations through their current authenticated MCP contracts.
# Entity: CodeGraph
# Relationship: Resolves and briefly caches hosted CBM provider-project identities against the authorized checkout on the existing client, keeping provider identity out of Card arguments.
#
# Entity: Tool Catalog
# Relationship: This file publishes canonical provider-operation metadata, availability, eligibility, schemas, and profile ceilings into the authenticated catalog.
# Entity: Document Retrieval
# Relationship: Checks an explicitly selected same-Project source passage before forwarding a cited Know to the existing Graphiti writer, without automatically promoting retrieved documents.

from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from mcp.types import CallToolResult, TextContent, Tool

from app import mcp_cbm_provider, mcp_graphiti_provider
from app.application_tool_error import ApplicationToolError
from app.python_models import codegraph_repository
from app.python_models.operation_definition import OperationDefinition
from app.python_models.tool_registry import (
    graphiti_operation_policy,
    operation_definition,
    replace_discovered_external_operations,
)


_PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPO_ROOT = os.path.dirname(os.path.dirname(_PACKAGE_ROOT))
_CBM_HOST_REPO_ROOT = os.path.normpath(_REPO_ROOT)
CBM_REQUEST_TIMEOUT_SECONDS = 300.0
# Lightweight metadata-only project resolution is normally fast; this ceiling
# only guards cold or stalled inventory calls. Successful resolution is cached.
CBM_CHECKOUT_INDEX_TIMEOUT_SECONDS = 5.0
CBM_CHECKOUT_INDEX_CACHE_TTL_SECONDS = 60.0
_PROVIDER_TOOL_TIMEOUT_SECONDS = 30.0
GRAPHITI_KNOW_WRITE_TIMEOUT_SECONDS = 600.0
PROVIDER_PREFIXES = {
    "cbm": "cbm.",
    "graphiti": "graphiti.",
}
PROVIDER_FAMILIES = tuple(PROVIDER_PREFIXES)
_CARD_CATALOG_PROVIDER_TOOL_NAMES = {
    "cbm": frozenset({
        "check_index_coverage",
        "detect_changes",
        "get_architecture",
        "get_code_snippet",
        "get_graph_schema",
        "query_graph",
        "search_code",
        "search_graph",
        "trace_path",
    }),
    "graphiti": frozenset({
        "add_know",
        "update_know",
        "remove_know",
        "add_memory",
        "build_communities",
        "clear_graph",
        "delete_entity_edge",
        "delete_episode",
        "get_know",
        "get_entity_knows",
        "get_entity_edge",
        "get_episode_entities",
        "get_episodes",
        "get_status",
        "search_memory_facts",
        "search_knows",
        "search_nodes",
        "summarize_saga",
    }),
}
_PROVIDER_TOOL_TITLES = {
    "cbm": {
        "check_index_coverage": "Check CodeGraph index coverage",
        "detect_changes": "Detect repository code changes",
        "get_architecture": "Read repository architecture",
        "get_code_snippet": "Read a CodeGraph source snippet",
        "get_graph_schema": "Read the CodeGraph schema",
        "query_graph": "Query CodeGraph structure",
        "search_code": "Search repository source",
        "search_graph": "Search CodeGraph structure",
        "trace_path": "Trace a CodeGraph path",
    },
    "graphiti": {
        "add_know": "Add a Know to an Entity",
        "update_know": "Edit an exact Know",
        "remove_know": "Remove an exact Know",
        "add_memory": "Add a KnowGraph memory episode",
        "build_communities": "Build KnowGraph communities",
        "clear_graph": "Clear KnowGraph data",
        "delete_entity_edge": "Delete a KnowGraph relationship",
        "delete_episode": "Delete a KnowGraph episode",
        "get_know": "Read an exact Know",
        "get_entity_knows": "Read an Entity's Knows",
        "get_entity_edge": "Read a KnowGraph relationship",
        "get_episode_entities": "Read episode entities and relationships",
        "get_episodes": "List KnowGraph episodes",
        "get_status": "Read KnowGraph status",
        "search_memory_facts": "Search KnowGraph facts",
        "search_knows": "Search Knows",
        "search_nodes": "Search KnowGraph entities",
        "summarize_saga": "Summarize a KnowGraph saga",
    },
}
_GRAPHITI_SERVER_INJECTED_ARGUMENTS = frozenset({"group_id", "group_ids"})
_GRAPHITI_PROJECT_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def _inline_graphiti_know_schema(payload: dict[str, Any]) -> None:
    """Inline MCP-v2 definitions before projecting through the v1 Tool model."""

    schema = copy.deepcopy(payload.get("inputSchema") or {})
    definitions = schema.pop("$defs", {})
    properties = schema.get("properties")
    if not isinstance(definitions, dict) or not isinstance(properties, dict):
        payload["inputSchema"] = schema
        return

    def inline(value: Any) -> Any:
        if isinstance(value, list):
            return [inline(item) for item in value]
        if not isinstance(value, dict):
            return value
        reference = value.get("$ref", "")
        if isinstance(reference, str) and reference.startswith("#/$defs/"):
            return inline(definitions[reference.removeprefix("#/$defs/")])
        return {key: inline(item) for key, item in value.items()}

    schema["properties"] = properties = inline(properties)
    if "observation" in properties:
        properties["observation"]["description"] = (
            "One source-backed finding. Every factual detail must be supported by citation.evidence. "
            "Do not put a proposed experiment or untested hypothesis here."
        )
    if "interpretation" in properties:
        properties["interpretation"]["description"] = (
            "Bounded implications and limitations of the cited observation, separate from what the source establishes."
        )
    citation_schema = properties.get("citation", {})
    for variant in [citation_schema, *citation_schema.get("anyOf", [])]:
        evidence = variant.get("properties", {}).get("evidence")
        if isinstance(evidence, dict):
            evidence["description"] = (
                "Verbatim supporting passages from this cited document, covering all factual details in observation. "
                "Include the relevant numbers and table rows; headings or fragments alone are not evidence for omitted details. "
                "Use locator to identify the sections or pages."
            )
    properties.pop("update_communities", None)
    properties.pop("reference_time", None)
    required = schema.get("required")
    if isinstance(required, list):
        schema["required"] = [
            item for item in required if item not in {"update_communities", "reference_time"}
        ]
    payload["inputSchema"] = schema


async def _entity_know_provider_arguments(
    arguments: dict[str, Any],
    project_id: str,
) -> dict[str, Any]:
    provider_arguments = dict(arguments)
    raw_citation = provider_arguments.get("citation")
    entity_name = str(provider_arguments.get("entity_name") or "").strip()
    entity_uuid = str(provider_arguments.get("entity_uuid") or "").strip()
    if not project_id or not (entity_name or entity_uuid) or not isinstance(raw_citation, dict):
        raise ValueError("know_project_and_entity_required")
    passage_id = provider_arguments.pop("documentPassageId", None)
    if passage_id is not None:
        if not isinstance(passage_id, str) or not passage_id.strip() or len(passage_id) > 256:
            raise ValueError("know_document_passage_id_invalid")
        from app.python_models.document_tool_operations import read_document_passage
        passage = await read_document_passage(passageId=passage_id, contextChars=0, projectId=project_id)
        document = passage["document"]
        quote = raw_citation.get("evidence")
        if not isinstance(quote, str) or not quote.strip() or quote not in passage["text"]:
            raise ValueError("know_evidence_must_be_an_exact_passage_excerpt")
        source = document.get("source_url") or document["source_reference"]
        if raw_citation.get("url") != source or raw_citation.get("resolvedUrl") not in (None, source):
            raise ValueError("know_document_citation_url_mismatch")
        locator = (str(raw_citation.get("locator") or "").strip() + "; " if raw_citation.get("locator") else "") + (
            f"Document {document['document_id']}; version {document['document_version']}; "
            f"passage {passage['chunk_id']}; page {passage['page_number']}; characters {passage['start']}–{passage['end']}")
        if len(locator) > 1000:
            raise ValueError("know_document_locator_too_long")
        provider_arguments["citation"] = {**raw_citation, "locator": locator,
            "documentTitle": document["source_name"], "contentFingerprint": document["document_checksum"],
            "retrievedAt": document["retrieval_date"],
            **({"publishedAt": document["publication_date"]} if document.get("publication_date") else {})}
        if not document.get("publication_date"):
            provider_arguments["citation"].pop("publishedAt", None)
        if provider_arguments.get("geospatial") is not None:
            provider_arguments["_geo_passage_id"] = passage_id
        if provider_arguments.get("proposedFindingId") is not None:
            provider_arguments["_document_passage_id"] = passage_id
    return provider_arguments


def is_provider_operation_name(name: str) -> bool:
    return name.startswith((*PROVIDER_PREFIXES.values(), "engraphis_"))


def belongs_to_provider(name: str, family: str) -> bool:
    if family in PROVIDER_PREFIXES:
        return name.startswith(PROVIDER_PREFIXES[family])
    definition = operation_definition(name)
    return bool(definition and definition.external_source_id == family)


def graphiti_project_group_id(project_id: str) -> str:
    """Map a Main project to Graphiti's existing isolated group namespace."""
    if not isinstance(project_id, str) or not _GRAPHITI_PROJECT_ID.fullmatch(project_id):
        raise ValueError(
            "projectId must contain only letters, numbers, underscores, and hyphens"
        )
    return f"liquidaity-{project_id}"


def namespace_provider_tools(provider: str, tools: list[Tool]) -> list[Tool]:
    """Project the deliberate model-facing provider subset with its routing prefix."""
    prefix = PROVIDER_PREFIXES[provider]
    exposed_names = _CARD_CATALOG_PROVIDER_TOOL_NAMES[provider]
    result: list[Tool] = []
    for tool in tools:
        if tool.name not in exposed_names:
            continue
        payload = tool.model_dump(by_alias=True, exclude_none=True)
        provider_tool_name = tool.name
        payload["name"] = prefix + provider_tool_name
        payload["title"] = _PROVIDER_TOOL_TITLES[provider][provider_tool_name]
        meta = dict(payload.get("_meta") or {})
        meta["liquidaitySource"] = {
            "sourceId": provider,
            "namespace": provider,
            "providerToolName": tool.name,
            "connectionKind": "external-mcp",
        }
        payload["_meta"] = meta
        if provider == "cbm" and codegraph_repository.scoped():
            schema = payload["inputSchema"]
            if "project" not in schema.get("properties", {}):
                continue  # This operation cannot be bound to an explicit repository.
            schema["properties"].pop("project")
            if "required" in schema:
                schema["required"] = [key for key in schema["required"] if key != "project"]
        if provider == "graphiti" and provider_tool_name in {"add_know", "update_know"}:
            _inline_graphiti_know_schema(payload)
        if provider == "graphiti" and provider_tool_name == "add_know":
            from app.python_models.knowgraph_geospatial import SiteObservation
            payload["inputSchema"]["properties"]["geospatial"] = SiteObservation.model_json_schema()
            payload["inputSchema"]["properties"]["documentPassageId"] = {
                "type": "string", "minLength": 1, "maxLength": 256,
                "description": "Optional exact chunk_id from this Project's documents.search/get_passage. Citation evidence must be an exact excerpt and citation.url must match the retained source_url (or source_reference for an upload). The existing writer verifies that passage and preserves its document version/page/offset provenance. You still decide whether the observation is supported; retrieval alone does not create a Know.",
            }
            payload["inputSchema"]["properties"]["proposedFindingId"] = {
                "type": "string", "format": "uuid",
                "description": "Exact Project record ID of the attributed knowgraph_finding being validated by KnowGraph. Keep its datum, interpretation and citation evidence exact to retain its author's contribution.",
            }
        if provider == "graphiti" and provider_tool_name == "search_knows":
            payload["description"] = (
                "Search Project Knows using Graphiti candidates and the configured cross encoder. "
                "Check retrieval.status: a degraded result preserves candidate ordering and citations "
                "but is explicitly not reranked. Missing or invalid scores never become invented relevance scores."
            )
        if provider == "graphiti" and provider_tool_name == "get_episodes":
            schema = copy.deepcopy(payload.get("inputSchema") or {})
            properties = schema.setdefault("properties", {})
            properties.update({
                "include_body": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Explicitly include episode bodies; ordinary reads return previews."
                    ),
                },
                "body_preview_chars": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 2000,
                    "default": 400,
                },
                "max_response_chars": {
                    "type": "integer",
                    "minimum": 2000,
                    "maximum": 100000,
                    "default": 20000,
                },
            })
            payload["inputSchema"] = schema
        result.append(Tool.model_validate(payload))
    return result


_checkout_index_cache: dict[tuple[str, str, str], tuple[str, float]] = {}
_checkout_index_locks: dict[tuple[int, str, str, str], asyncio.Lock] = {}


def _invalidate_checkout_index(project: str | None = None, deck: str | None = None) -> None:
    """Drop cached provider identity after an inventory failure or explicit invalidation."""
    if project is None and deck is None:
        _checkout_index_cache.clear()
        return
    for key in list(_checkout_index_cache):
        if (project is None or key[0] == project) and (deck is None or key[1] == deck):
            _checkout_index_cache.pop(key, None)


async def _checkout_index(project: str, deck: str) -> str:
    """Resolve one exact root via host metadata and cache the bounded mapping."""
    key: tuple[str, str, str] | None = None
    try:
        if not project or not deck:
            raise ValueError
        _, root = await asyncio.to_thread(codegraph_repository.installed_checkout, project, deck)
        root_key = str(root)
        key = (project, deck, root_key)
        now = time.monotonic()
        cached = _checkout_index_cache.get(key)
        if cached and cached[1] > now:
            return cached[0]
        lock_key = (id(asyncio.get_running_loop()), project, deck, root_key)
        lock = _checkout_index_locks.get(lock_key)
        if lock is None:
            lock = asyncio.Lock()
            _checkout_index_locks[lock_key] = lock
        async with lock:
            now = time.monotonic()
            cached = _checkout_index_cache.get(key)
            if cached and cached[1] > now:
                return cached[0]
            result = await mcp_cbm_provider.call_cbm_tool(
                "list_projects", {"format": "json", "metadata_only": True},
                request_timeout_seconds=CBM_CHECKOUT_INDEX_TIMEOUT_SECONDS,
            )
            if result.is_error or len(result.content) != 1:
                raise ValueError
            data = json.loads(result.content[0].text)
            rows = data["projects"]
            if (data.get("has_more") is not False or data.get("offset") != 0
                    or not isinstance(rows, list) or data.get("total") != len(rows)):
                raise ValueError
            matches = [row["name"] for row in rows if Path(row["root_path"]) == root]
            if (len(matches) != 1 or not isinstance(matches[0], str) or not matches[0].strip()
                    or sum(row["name"] == matches[0] for row in rows) != 1):
                raise ValueError
            name = matches[0]
            _checkout_index_cache[key] = (
                name, time.monotonic() + CBM_CHECKOUT_INDEX_CACHE_TTL_SECONDS,
            )
            return name
    except Exception as error:
        if key is not None:
            _checkout_index_cache.pop(key, None)
        raise ApplicationToolError("codegraph_checkout_index_unavailable") from error


def register_cbm_catalog(tools: list[Tool]) -> None:
    """Project the current official CBM catalog into runtime authorization."""
    definitions: list[OperationDefinition] = []
    for tool in tools:
        payload = tool.model_dump(by_alias=True, exclude_none=True)
        annotations = dict(payload.get("annotations") or {})
        read_only = annotations.get("readOnlyHint")
        if read_only is None:
            read_only = False
            annotations["readOnlyHint"] = False
        annotations.setdefault("destructiveHint", read_only is not True)
        annotations.setdefault("idempotentHint", read_only is True)
        annotations.setdefault("openWorldHint", False)
        provider_tool_name = str(
            (payload.get("_meta") or {}).get("liquidaitySource", {}).get(
                "providerToolName"
            )
            or tool.name.removeprefix(PROVIDER_PREFIXES["cbm"])
        )

        async def dispatch_cbm(
            *, _provider_tool_name: str = provider_tool_name, **arguments: Any,
        ) -> Any:
            project = arguments.pop("_authenticatedProjectId", "")
            deck = arguments.pop("deckId", "")
            if codegraph_repository.scoped():
                if "project" in arguments:
                    raise ApplicationToolError("codegraph_project_override_denied")
                arguments["project"] = await _checkout_index(project, deck)
            elif not await asyncio.to_thread(codegraph_repository.developer_checkout_allowed, project, deck):
                raise ApplicationToolError("codegraph_project_checkout_required")
            return await call_cbm_operation(_provider_tool_name, arguments)

        definitions.append(OperationDefinition(
            canonical_id=tool.name,
            description=str(tool.description or "").strip(),
            parameters_schema=copy.deepcopy(tool.input_schema),
            handler=dispatch_cbm,
            available=True,
            publishers=frozenset({"external-mcp"}),
            access="read" if read_only is True else "write",
            namespace="cbm",
            grant_eligible=True,
            external_source_id="cbm",
            output_schema=(
                copy.deepcopy(tool.output_schema)
                if tool.output_schema is not None
                else None
            ),
            title=str(
                tool.title
                or (payload.get("annotations") or {}).get("title")
                or tool.name
            ),
            annotations=copy.deepcopy(annotations),
            dispatcher_owner="app.mcp_provider_operations.call_cbm_operation",
            dispatcher_context_arguments=frozenset({"_authenticatedProjectId", "deckId"}),
        ))
    replace_discovered_external_operations("cbm", definitions)


def register_graphiti_catalog(tools: list[Tool]) -> None:
    """Bind exact live Graphiti schemas to the explicit provider adapter contract."""
    definitions: list[OperationDefinition] = []
    for tool in tools:
        policy = graphiti_operation_policy(tool.name)
        if policy is None:
            raise RuntimeError(f"graphiti_operation_definition_missing:{tool.name}")
        payload = tool.model_dump(by_alias=True, exclude_none=True)
        annotations = dict(payload.get("annotations") or {})
        for key, value in policy["annotations"].items():
            if key in annotations and annotations[key] is not value:
                raise RuntimeError(f"graphiti_annotation_mismatch:{tool.name}:{key}")
            annotations[key] = copy.deepcopy(value)
        properties = tool.input_schema.get("properties", {})
        if not isinstance(properties, dict):
            raise RuntimeError(f"graphiti_input_schema_invalid:{tool.name}")
        server_injected = frozenset(properties) & _GRAPHITI_SERVER_INJECTED_ARGUMENTS
        provider_tool_name = str(
            (payload.get("_meta") or {}).get("liquidaitySource", {}).get(
                "providerToolName"
            )
            or tool.name.removeprefix(PROVIDER_PREFIXES["graphiti"])
        )

        async def dispatch_graphiti(
            *, _provider_tool_name: str = provider_tool_name,
            _authenticatedProjectId: str = "",
            _server_injected: frozenset[str] = server_injected,
            **arguments: Any,
        ) -> Any:
            provider_arguments = dict(arguments)
            if _provider_tool_name == "add_know":
                if not _authenticatedProjectId:
                    raise RuntimeError("know_project_context_required")
                provider_arguments = await _entity_know_provider_arguments(
                    provider_arguments,
                    _authenticatedProjectId,
                )
            include_body = bool(provider_arguments.pop("include_body", False))
            preview_chars = max(0, min(
                2000, int(provider_arguments.pop("body_preview_chars", 400)),
            ))
            response_budget = max(2000, min(
                100000, int(provider_arguments.pop("max_response_chars", 20000)),
            ))
            if _authenticatedProjectId:
                group_id = graphiti_project_group_id(_authenticatedProjectId)
                if "group_id" in _server_injected:
                    provider_arguments["group_id"] = group_id
                if "group_ids" in _server_injected:
                    provider_arguments["group_ids"] = [group_id]
                missing_scope = sorted(_server_injected - provider_arguments.keys())
                if missing_scope:
                    raise RuntimeError(
                        "server_injected_argument_unavailable:"
                        + ",".join(missing_scope)
                    )
            result = await call_graphiti_operation(_provider_tool_name, provider_arguments)
            if (
                _provider_tool_name == "get_episodes"
                and isinstance(result, CallToolResult)
            ):
                return _bounded_graphiti_episodes(
                    result,
                    include_body=include_body,
                    preview_chars=preview_chars,
                    response_budget=response_budget,
                )
            return result

        definitions.append(OperationDefinition(
            canonical_id=tool.name,
            description=str(tool.description or "").strip(),
            parameters_schema=copy.deepcopy(tool.input_schema),
            handler=dispatch_graphiti,
            available=True,
            publishers=frozenset({"external-mcp"}),
            access=str(policy["access"]),
            namespace="graphiti",
            grant_eligible=True,
            external_source_id="graphiti",
            output_schema=(
                copy.deepcopy(tool.output_schema)
                if tool.output_schema is not None else None
            ),
            title=str(tool.title or tool.name),
            annotations=annotations,
            server_injected_arguments=server_injected,
            dispatcher_context_arguments=server_injected | frozenset({
                "_authenticatedProjectId",
                "include_body",
                "body_preview_chars",
                "max_response_chars",
            }),
            dispatcher_owner="app.mcp_provider_operations.call_graphiti_operation",
        ))
    replace_discovered_external_operations("graphiti", definitions)


def bind_repo_tool_source(
    tool: Tool,
    *,
    source_id: str = "main_mcp",
    provider_tool_name: str | None = None,
) -> Tool:
    """Attach factual connection identity to a repo-owned MCP declaration."""
    payload = tool.model_dump(by_alias=True, exclude_none=True)
    meta = dict(payload.get("_meta") or {})
    meta["liquidaitySource"] = {
        "sourceId": source_id,
        "providerToolName": provider_tool_name or tool.name,
        "connectionKind": "external-mcp",
    }
    payload["_meta"] = meta
    return Tool.model_validate(payload)


def bind_operation_access(tool: Tool) -> Tool:
    """Attach access from the canonical operation or provider definition."""
    definition = operation_definition(tool.name)
    access = definition.access if definition is not None else None
    if access is None:
        raise RuntimeError(f"mcp_tool_missing_operation_access:{tool.name}")
    payload = tool.model_dump(by_alias=True, exclude_none=True)
    if definition.title and not payload.get("title"):
        payload["title"] = definition.title
    annotations = dict(payload.get("annotations") or {})
    for key, value in (definition.annotations or {}).items():
        if key in annotations and annotations[key] != value:
            raise RuntimeError(f"mcp_tool_annotation_mismatch:{tool.name}:{key}")
        annotations[key] = copy.deepcopy(value)
    required_hints = {
        "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint",
    }
    if not required_hints.issubset(annotations):
        missing = ",".join(sorted(required_hints - set(annotations)))
        raise RuntimeError(f"mcp_tool_annotations_missing:{tool.name}:{missing}")
    payload["annotations"] = annotations
    meta = dict(payload.get("_meta") or {})
    meta["liquidaityAccess"] = access
    source = dict(meta.get("liquidaitySource") or {})
    canonical_input_schema = copy.deepcopy(definition.parameters_schema)
    if definition.publishers != frozenset({"external-mcp"}):
        canonical_input_schema.setdefault("additionalProperties", False)
    source.update({
        "namespace": definition.namespace,
        "publication": "external-mcp",
        "access": access,
        "available": definition.available,
        "grantEligible": definition.grant_eligible,
        "grantProfiles": sorted(definition.grant_profiles),
        "canonicalInputSchema": canonical_input_schema,
        "serverInjectedArguments": sorted(definition.server_injected_arguments),
        "dispatcherContextArguments": sorted(definition.dispatcher_context_arguments),
        "dispatcherOwner": definition.dispatcher_owner,
        "authenticatedProjection": False,
    })
    meta["liquidaitySource"] = source
    payload["_meta"] = meta
    return Tool.model_validate(payload)


async def call_graphiti_operation(name: str, arguments: dict[str, Any]) -> Any:
    arguments = dict(arguments)
    try:
        await asyncio.wait_for(
            mcp_graphiti_provider.ensure_graphiti_service(),
            timeout=_PROVIDER_TOOL_TIMEOUT_SECONDS,
        )
    except TimeoutError as error:
        raise RuntimeError("graphiti_initialization_timeout") from error
    try:
        result = await asyncio.wait_for(
            mcp_graphiti_provider.call_graphiti_tool(name, arguments),
            timeout=(
                GRAPHITI_KNOW_WRITE_TIMEOUT_SECONDS
                if name == "add_know"
                else _PROVIDER_TOOL_TIMEOUT_SECONDS
            ),
        )
    except TimeoutError as error:
        raise RuntimeError(f"graphiti_timeout:{name}") from error
    return _normalize_graphiti_result(result)


def _normalize_graphiti_result(result: Any) -> Any:
    normalized = _normalize_provider_tool_result(result)
    if isinstance(normalized, CallToolResult) and not normalized.is_error:
        structured = normalized.structured_content
        payload = structured.get("result", structured) if isinstance(structured, dict) else None
        # Graphiti's typed ErrorResponse is returned as data by its MCP server.
        # Preserve that error and its content; do not advertise it as tool success.
        if isinstance(payload, dict) and set(payload) == {"error"} and isinstance(payload["error"], str):
            return normalized.model_copy(update={"is_error": True})
    return normalized


def _bounded_graphiti_episodes(
    result: CallToolResult,
    *,
    include_body: bool,
    preview_chars: int,
    response_budget: int,
) -> CallToolResult:
    """Project Graphiti episodes into a stable, context-bounded public response."""
    if result.is_error or not isinstance(result.structured_content, dict):
        return result
    graphiti_payload = result.structured_content.get("result")
    if (
        not isinstance(graphiti_payload, dict)
        or not isinstance(graphiti_payload.get("episodes"), list)
    ):
        return result
    projected: list[dict[str, Any]] = []
    for graphiti_episode in graphiti_payload["episodes"]:
        if not isinstance(graphiti_episode, dict):
            continue
        content = str(graphiti_episode.get("content") or "")
        episode = {
            key: graphiti_episode.get(key)
            for key in (
                "uuid", "name", "source", "source_description", "created_at", "valid_at",
                "reference_time", "group_id", "saga_uuid",
            )
            if graphiti_episode.get(key) is not None
        }
        episode["content_chars"] = len(content)
        if include_body:
            episode["content"] = content
        else:
            episode["content_preview"] = content[:preview_chars]
            episode["content_truncated"] = len(content) > preview_chars
        projected.append(episode)
    payload: dict[str, Any] = {
        "message": graphiti_payload.get("message") or "Episodes retrieved successfully",
        "episodes": projected,
        "bodyIncluded": include_body,
        "responseBudgetChars": response_budget,
        "truncated": False,
        "omittedEpisodes": 0,
    }
    serialized = json.dumps(payload, ensure_ascii=False)
    if len(serialized) > response_budget and include_body and projected:
        overhead = len(serialized) - len(str(projected[0].get("content") or ""))
        allowed_body = max(0, response_budget - overhead - 100)
        original = str(projected[0].get("content") or "")
        projected[0]["content"] = original[:allowed_body]
        projected[0]["content_truncated"] = len(original) > allowed_body
        payload["truncated"] = payload["truncated"] or len(original) > allowed_body
        serialized = json.dumps(payload, ensure_ascii=False)
    while len(serialized) > response_budget and projected:
        projected.pop()
        payload["omittedEpisodes"] += 1
        payload["truncated"] = True
        serialized = json.dumps(payload, ensure_ascii=False)
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
        structuredContent={"result": payload},
        isError=False,
    )


def _normalize_provider_tool_result(result: Any) -> Any:
    """Preserve provider-declared MCP success or failure without parsing prose."""

    if isinstance(result, CallToolResult):
        return result
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], list):
        blocks = result[0]
        structured = result[1] if isinstance(result[1], dict) else None
    else:
        blocks = result
        structured = None
    if not isinstance(blocks, list):
        return result
    return CallToolResult(
        content=blocks,
        structuredContent=structured,
        isError=False,
    )


def cbm_config() -> tuple[str, list[str], str]:
    """Open the one current official user-installed CBM frontend owned by this host."""
    command = os.environ.get("MCP_CBM_BINARY", "").strip() or "codebase-memory-mcp"
    binary = shutil.which(command) or command
    if codegraph_repository.managed():
        if not os.path.isabs(binary) or not os.path.isfile(binary):
            raise RuntimeError("cbm_executable_unavailable")
        return (binary, [], str(codegraph_repository.installed_checkout()[1]))
    return (binary, [], _CBM_HOST_REPO_ROOT)


async def call_cbm_operation(name: str, arguments: dict[str, Any]) -> CallToolResult:
    return await mcp_cbm_provider.call_cbm_tool(
        name,
        dict(arguments),
        request_timeout_seconds=CBM_REQUEST_TIMEOUT_SECONDS,
    )
