"""Engraphis Smart operation contracts, invocation, and application-only actions."""
# Graph + less = more: less code that does the same work as more code is more useful.
# Entity names the feature; Relationship explains why this file belongs and what it contributes.
# Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
# Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
# Entity: ThinkGraph
# Relationship: Binds Think writes, maintenance and research claims/results to authorized Project scope, verifying Graphiti result references before completing research.
# Entity: Tool Catalog
# Relationship: This file projects the installed Smart operation schemas, explicit effects, grant eligibility, and ThinkGraph-only update ceiling into canonical definitions.
# Entity: Data Anchors
# Relationship: Reads bounded evidence by Engraphis identity and resolves only unique exact Entity names in the authorized Project directory.
from __future__ import annotations

import asyncio
from copy import deepcopy
from enum import Enum
import json
import threading
from typing import Any
from urllib.parse import unquote

from engraphis.core.interfaces import SearchFilter

from .engraphis import (
    THINK_INCIDENCE_KIND,
    SERVICE_LOCK,
    bounded_graph_snapshot,
    canonical_entity_id,
    exact_think_entity_ids,
    newest_think_sort_key,
    public_think_metadata,
    validated_think_metadata,
    get_service,
    project_principal,
    project_id,
    read_entity_directory,
)

READ_TOOLS = frozenset({
    "engraphis_conflict_review",
    "engraphis_discover_actions",
    "engraphis_execute_read",
    "engraphis_get_memory",
})
WRITE_TOOLS = frozenset({
    "engraphis_execute_action",
    "engraphis_recall_context",
    "engraphis_remember",
    "engraphis_remember_entities",
    "engraphis_add_thinks",
    "engraphis_session",
    "engraphis_update_memory",
    "engraphis_correct",
    "engraphis_retire",
})
_WORKER_SOURCE_WRITE_LOCK = threading.Lock()


def _registered_tool_catalog():
    """Project Engraphis's compact Smart MCP registrations without an event loop.

    MCPServer.list_tools() is an async wrapper around the synchronous registered
    ToolManager.  Operation metadata is also needed by synchronous authorization
    code that may already be running inside an MCP event loop, so nesting
    asyncio.run() there is invalid. Build the same public MCP Tool models from
    the current Smart registrations instead of publishing the 39-tool Classic
    compatibility surface alongside them.
    """

    from engraphis.mcp_server import smart_mcp, smart_tool_catalog

    return {tool.name: (smart_mcp, tool) for tool in smart_tool_catalog()}


async def _tool_catalog():
    return _registered_tool_catalog()


def engraphis_tools_from_registrations() -> list[dict]:
    result = []
    for _, tool in _registered_tool_catalog().values():
        item = tool.model_dump(by_alias=True, exclude_none=True)
        schema = item["inputSchema"]
        schema.get("properties", {}).pop("workspace", None)
        if "workspace" in schema.get("required", []):
            schema["required"].remove("workspace")
        schema["additionalProperties"] = False
        result.append(item)
    return result


OPERATION_DEFINITIONS: tuple[Any, ...] | None = None
_OPERATION_DEFINITIONS_LOCK = threading.Lock()


def operation_definitions() -> list[Any]:
    """Contribute Engraphis contracts without routing through MCP discovery."""

    global OPERATION_DEFINITIONS
    if OPERATION_DEFINITIONS is not None:
        return list(OPERATION_DEFINITIONS)
    with _OPERATION_DEFINITIONS_LOCK:
        if OPERATION_DEFINITIONS is not None:
            return list(OPERATION_DEFINITIONS)
        try:
            engraphis_contracts = engraphis_tools_from_registrations()
        except BaseException as error:
            raise RuntimeError("engraphis_operation_definitions_unavailable") from error

        from app.python_models.operation_definition import OperationDefinition

        definitions = []
        for item in engraphis_contracts:
            name = str(item.get("name") or "").strip()
            access = "read" if name in READ_TOOLS else "write" if name in WRITE_TOOLS else ""
            if not name or not access:
                raise RuntimeError(f"engraphis_operation_access_missing:{name}")
            description = str(item.get("description") or name).strip()
            if name == "engraphis_get_memory":
                description += (
                    " Use memory_id alone for a Project Think. Project scope is already bound. "
                    "Only supply repo for an actual repository-scoped memory, never a Project ID."
                )
            elif name == "engraphis_recall_context":
                description += (
                    " Each successful recall appends a retrieval/accounting receipt, so it is "
                    "not read-only or safe to retry blindly after an uncertain transport failure."
                )
            elif name == "engraphis_remember_entities":
                description = (
                    "Atomically store one durable memory per exact Entity. Each fact requires "
                    "content and entity_name and may reuse an exact entity_id."
                )

            async def dispatch(
                *, _name: str = name, projectId: str = "", **arguments: Any,
            ) -> Any:
                if not projectId.strip():
                    return {"ok": False, "error": "authenticated_project_required"}
                return await invoke_tool(projectId, _name, arguments)

            definitions.append(OperationDefinition(
                canonical_id=name,
                description=description,
                parameters_schema=deepcopy(item["inputSchema"]),
                handler=dispatch,
                available=True,
                publishers=frozenset({"internal-plugin", "external-mcp"}),
                access=access,
                namespace="engraphis",
                grant_eligible=name not in {
                    "engraphis_conflict_review", "engraphis_session",
                },
                grant_profiles=(
                    frozenset({"thinkgraph", "builder"}) if name == "engraphis_retire"
                    else frozenset({"thinkgraph"})
                    if name in {"engraphis_update_memory", "engraphis_add_thinks", "engraphis_correct"} else frozenset()
                ),
                external_source_id="engraphis",
                output_schema=deepcopy(item.get("outputSchema")),
                title=str(
                    item.get("title")
                    or (item.get("annotations") or {}).get("title")
                    or name
                ),
                annotations=deepcopy(item.get("annotations") or {}),
                dispatcher_context_arguments=frozenset({"projectId"}),
            ))
        definitions.append(OperationDefinition(
            canonical_id="engraphis_read_entity", namespace="engraphis", available=True,
            title="Read a ThinkGraph Entity neighborhood",
            description="Use the supplied Engraphis Entity ID or an exact canonical name from this Project. "
                        "Missing or ambiguous names return no Entity. Reads never create Entities. "
                        "Returns the current directed relationships, retained authored wording, and support IDs. "
                        "relationshipHistory contains bounded historical/superseded edges with validTo or expiredAt, "
                        "canonical endpoint names and their source memory IDs. "
                        "Coverage reports the read limits and exposes next_edge_offset / next_think_offset when "
                        "more records exist; repeat the same read with those offsets to continue. Each page keeps "
                        "24 edges, 8 Think excerpts, 8 historical edges and 400 characters. Reopen original Think text by ID with engraphis_get_memory.",
            parameters_schema={"type": "object", "additionalProperties": False,
                "required": ["entity_id"], "properties": {
                    "entity_id": {"type": "string", "minLength": 1, "maxLength": 200},
                    "edge_offset": {"type": "integer", "minimum": 0, "maximum": 1000, "default": 0},
                    "think_offset": {"type": "integer", "minimum": 0, "maximum": 1000, "default": 0},
                    "history_offset": {"type": "integer", "minimum": 0, "maximum": 1000, "default": 0},
                    "history_limit": {"type": "integer", "minimum": 1, "maximum": 24, "default": 8},
                }},
            handler=read_entity_operation, access="read", grant_eligible=True,
            publishers=frozenset({"internal-plugin"}),
            output_schema={"type": "object"},
            annotations={"readOnlyHint": True, "destructiveHint": False,
                         "idempotentHint": True, "openWorldHint": False},
            dispatcher_context_arguments=frozenset({"projectId"}),
        ))
        definitions.append(OperationDefinition(
            canonical_id="engraphis_remove_entity", namespace="engraphis", available=True,
            title="Remove an empty ThinkGraph Entity",
            description="Remove one explicitly named Project Entity after its Thinks have been retired and its relationships are clear.",
            parameters_schema={"type": "object", "additionalProperties": False, "required": ["entity_id", "confirmed"],
                "properties": {"entity_id": {"type": "string", "minLength": 1, "maxLength": 200},
                               "confirmed": {"type": "boolean", "const": True}}},
            handler=remove_entity_operation, access="write", grant_eligible=True,
            grant_profiles=frozenset({"thinkgraph", "builder"}), publishers=frozenset({"internal-plugin"}),
            output_schema={"type": "object"}, dispatcher_context_arguments=frozenset({"projectId"}),
            annotations={"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
        ))
        definitions.append(OperationDefinition(
            canonical_id="engraphis_retire_relationship", namespace="engraphis", available=True,
            title="Retire one ThinkGraph relationship",
            description="Remove one exact incorrect ThinkGraph edge from the active graph, preserving its history, "
                "both Entities and their Thinks. Use only for an explicit request to remove that relationship.",
            parameters_schema={"type": "object", "additionalProperties": False,
                "required": ["edge_id", "confirmed"], "properties": {
                    "edge_id": {"type": "string", "minLength": 1},
                    "confirmed": {"type": "boolean", "const": True},
                }},
            handler=retire_relationship_operation, access="write", grant_eligible=True,
            grant_profiles=frozenset({"thinkgraph", "builder"}),
            annotations={"readOnlyHint": False, "destructiveHint": True,
                         "idempotentHint": False, "openWorldHint": False},
            publishers=frozenset({"internal-plugin", "external-mcp"}),
            dispatcher_context_arguments=frozenset({"projectId"}),
        ))
        definitions.append(OperationDefinition(
            canonical_id="engraphis_research", namespace="engraphis", available=True,
            title="Claim or finish a Think research request",
            description="Operate on one exact Think research request in the authorized Project. "
                "Claim before research; only claimed=true grants this attempt and returns a claimToken. "
                "Pass its origin Think ID, version and claim token to graphiti.add_know. "
                "Complete discovers and validates already saved Knows for that request, including recovery "
                "after a failed acknowledgement; never resave findings merely to finish. "
                "Blocked/inconclusive require the claim token and a reason. No action launches an agent.",
            parameters_schema={"type": "object", "additionalProperties": False,
                "required": ["action", "think_id", "request_version"], "properties": {
                    "action": {"type": "string", "enum": ["claim", "complete", "blocked", "inconclusive"]},
                    "think_id": {"type": "string", "minLength": 1},
                    "request_version": {"type": "integer", "minimum": 1},
                    "claim_token": {"type": "string"}, "reason": {"type": "string", "maxLength": 4000},
                }},
            handler=research_request_operation, access="write", grant_eligible=True,
            grant_profiles=frozenset({"knowgraph"}),
            annotations={"readOnlyHint": False, "destructiveHint": False,
                         "idempotentHint": True, "openWorldHint": False},
            publishers=frozenset({"internal-plugin", "external-mcp"}),
            dispatcher_context_arguments=frozenset({"projectId"}),
        ))
        OPERATION_DEFINITIONS = tuple(definitions)
        return list(OPERATION_DEFINITIONS)


def _research_service_call(project: str, method: str, *args, **kwargs):
    from engraphis.service_context import bind_service
    service = get_service(project)
    with bind_service(service, principal=project_principal(project)):
        return getattr(service, method)(*args, workspace=project, **kwargs)


async def retire_relationship_operation(*, projectId: str, edge_id: str, confirmed: bool) -> dict:
    if confirmed is not True:
        raise ValueError("explicit_relationship_removal_confirmation_required")
    result = await asyncio.to_thread(private_operation, projectId, "retire_relationship", {"edgeId": edge_id})
    from app.backend_operation_transport import notify_graph_changed
    await asyncio.to_thread(notify_graph_changed, projectId, project_principal(projectId)["id"], "thinkgraph")
    return result


async def remove_entity_operation(*, projectId: str, entity_id: str, confirmed: bool) -> dict:
    result = await asyncio.to_thread(private_operation, projectId, "remove_entity", {"entityId": entity_id, "confirmed": confirmed})
    if result["removed"]:
        from app.backend_operation_transport import notify_graph_changed
        await asyncio.to_thread(notify_graph_changed, projectId, project_principal(projectId)["id"], "thinkgraph")
    return result


async def read_entity_operation(*, projectId: str, entity_id: str,
                                edge_offset: int = 0, think_offset: int = 0,
                                history_offset: int = 0, history_limit: int = 8) -> dict:
    return await asyncio.to_thread(read_entity_neighborhood, projectId, entity_id,
                                   edge_offset=edge_offset, think_offset=think_offset,
                                   history_offset=history_offset, history_limit=history_limit)


def _relationship_history(store, workspace_id: str, center_id: str, offset: int, limit: int):
    cursor = store.conn.execute("""SELECT * FROM edges WHERE workspace_id=? AND (src=? OR dst=?)
        AND (valid_to IS NOT NULL OR expired_at IS NOT NULL)
        ORDER BY COALESCE(expired_at,valid_to) DESC,id LIMIT ? OFFSET ?""",
        (workspace_id, center_id, center_id, limit + 1, offset))
    rows = cursor.fetchall() if hasattr(cursor, "fetchall") else []
    page = rows[:limit]
    edge_ids = [str(row["id"]) for row in page]
    supports = {}
    if edge_ids:
        marks = ",".join("?" for _ in edge_ids)
        support_rows = store.conn.execute(
            f"SELECT edge_id,memory_id FROM edge_supports WHERE edge_id IN ({marks}) ORDER BY edge_id,memory_id",
            edge_ids).fetchall()
        for row in support_rows:
            supports.setdefault(str(row["edge_id"]), []).append(str(row["memory_id"]))
    endpoint_ids = sorted({str(value) for row in page for value in (row["src"], row["dst"])})
    names = {}
    if endpoint_ids:
        marks = ",".join("?" for _ in endpoint_ids)
        for row in store.conn.execute(
            f"SELECT id,name FROM entities WHERE workspace_id=? AND id IN ({marks})",
            (workspace_id, *endpoint_ids)).fetchall():
            names[str(row["id"])] = str(row["name"] or "")
    return {
        "items": [{
            "id": str(row["id"]),
            "source_id": canonical_entity_id(store, row["src"]) or row["src"],
            "source_name": names.get(row["src"], row["src"]),
            "target_id": canonical_entity_id(store, row["dst"]) or row["dst"],
            "target_name": names.get(row["dst"], row["dst"]),
            "relation": row["relation"],
            "validFrom": row["valid_from"],
            "validTo": row["valid_to"],
            "expiredAt": row["expired_at"],
            "supportingMemoryIds": supports.get(str(row["id"]), []),
        } for row in page],
        "offset": offset,
        "limit": limit,
        "nextOffset": offset + limit if len(rows) > limit else None,
    }


def read_entity_neighborhood(project: str, entity_id: str, *,
                             edge_offset: int = 0, think_offset: int = 0,
                             history_offset: int = 0, history_limit: int = 8) -> dict:
    """Read the same bounded Engraphis neighborhood as the canvas, with exact support IDs."""
    if (type(edge_offset) is not int or type(think_offset) is not int
            or type(history_offset) is not int or type(history_limit) is not int
            or not 0 <= edge_offset <= 1000 or not 0 <= think_offset <= 1000
            or not 0 <= history_offset <= 1000 or not 1 <= history_limit <= 24):
        raise ValueError("thinkgraph_entity_page_invalid")
    edge_page = 24
    think_page = 8
    project = project_id(project)
    store = get_service(project).store
    with SERVICE_LOCK:
        row = store.conn.execute("SELECT id FROM workspaces WHERE name=?", (project,)).fetchone()
        if row is None:
            raise ValueError("thinkgraph_entity_not_found")
        workspace_id = str(row["id"])
        snapshot = bounded_graph_snapshot(
            store, workspace_id=workspace_id, entity_ids=[entity_id],
            edge_limit=edge_offset + edge_page, think_limit=think_offset + think_page,
        )
        center = next((node for node in snapshot["nodes"] if node["focus"]), None)
        if center is None:
            directory = read_entity_directory(project)
            matches = [item["engraphisEntityId"] for item in directory["entities"]
                       if item["canonicalName"] == entity_id]
            if not directory["complete"] or len(matches) != 1:
                reason = "directory_incomplete" if not directory["complete"] else (
                    "ambiguous_name" if matches else "not_found")
                return {"entity": None, "reason": reason, "relationships": [], "thinks": [],
                        "incomplete": not directory["complete"],
                        "guidance": "Use an exact Engraphis ID from the Project directory. A new subject has no existing neighborhood."}
            snapshot = bounded_graph_snapshot(
                store, workspace_id=workspace_id, entity_ids=matches,
                edge_limit=edge_offset + edge_page, think_limit=think_offset + think_page,
            )
            center = next((node for node in snapshot["nodes"] if node["focus"]), None)
        if center is None:
            raise ValueError("thinkgraph_entity_not_found")
        relations_all = snapshot["incident_edges"]
        relations = relations_all[edge_offset:edge_offset + edge_page]
        thinks_all = snapshot["thinks"]
        thinks = thinks_all[think_offset:think_offset + think_page]
        support_rows = store.edge_supports_in_scope(
            [edge["id"] for edge in relations], flt=SearchFilter(workspace_id=workspace_id), limit=97,
        )
        history = _relationship_history(store, workspace_id, center["id"], history_offset, history_limit)
    support: dict[str, set[str]] = {}
    for row in support_rows[:96]:
        support.setdefault(str(row["edge_id"]), set()).add(str(row["memory_id"]))
    support_limit_hit = len(support_rows) > 96
    limits = snapshot.get("limits") or {}
    edge_more = bool(limits.get("edge_result_limit_hit", False))
    think_more = bool(limits.get("think_result_limit_hit", False))
    edge_source_limit_hit = bool(limits.get("edge_source_limit_hit", False))
    think_source_limit_hit = bool(limits.get("think_source_limit_hit", False))
    next_edge_offset = edge_offset + edge_page if edge_more else None
    next_think_offset = think_offset + think_page if think_more else None
    return {"entity": center,
            "relationships": [{**{key: edge[key] for key in (
                "id", "source_id", "source_name", "target_id", "target_name", "relation",
            )}, "authoredRelationship": edge.get("authored_relationship"),
                "supportingMemoryIds": sorted(support.get(edge["id"], ()))} for edge in relations],
            "thinks": [{"id": think["memory_id"], "title": think["title"], "excerpt": think["content"][:400]}
                       for think in thinks],
            "next_edge_offset": next_edge_offset,
            "next_think_offset": next_think_offset,
            "relationshipHistory": history,
            "incomplete": bool(edge_more or think_more or edge_source_limit_hit
                               or think_source_limit_hit or support_limit_hit),
            "coverage": {
                "edge_offset": edge_offset, "edge_limit": edge_page,
                "think_offset": think_offset, "think_limit": think_page,
                "edge_result_limit_hit": edge_more, "think_result_limit_hit": think_more,
                "edge_source_limit_hit": edge_source_limit_hit,
                "think_source_limit_hit": think_source_limit_hit,
                "support_limit": 96, "support_limit_hit": support_limit_hit,
                "think_excerpt_characters": 400,
            }}


async def research_request_operation(*, projectId: str, action: str, think_id: str,
                                     request_version: int, claim_token: str = "", reason: str = "") -> dict:
    project = project_id(projectId)
    if action == "claim":
        result = await asyncio.to_thread(_research_service_call, project, "claim_think_research",
                                         think_id, version=request_version)
    elif action in {"complete", "blocked", "inconclusive"}:
        ids: list[str] = []
        if action == "complete":
            from app.mcp_graphiti_provider import ensure_graphiti_service, research_result_knows
            await ensure_graphiti_service()
            request = await asyncio.to_thread(_research_service_call, project, "read_think_research", think_id)
            if request["researchRequestVersion"] != request_version:
                raise ValueError("research request version changed")
            knows = await research_result_knows(project, request["researchOriginThinkId"], request_version)
            if not knows:
                raise ValueError("No sourced Know was saved for this research request; it cannot be marked researched")
            ids = [know.uuid for know in knows]
            # Only the host sees this token. Completion recovers committed evidence,
            # not research work, so another run can acknowledge an already saved result.
            def completion_token():
                service = get_service(project)
                with SERVICE_LOCK:
                    memory = service.store.get_memory(request["thinkId"])
                    return memory.metadata["structured_extraction"]["think"].get("researchClaimToken", "")
            claim_token = await asyncio.to_thread(completion_token)
        result = await asyncio.to_thread(_research_service_call, project, "finish_think_research",
            think_id, version=request_version, claim_token=claim_token,
            state="researched" if action == "complete" else action, know_ids=ids, reason=reason)
    else:
        raise ValueError("invalid research action")
    if result.get("claimed") or result.get("changed") or action == "complete":
        from app.backend_operation_transport import notify_graph_changed
        try:
            await asyncio.to_thread(notify_graph_changed, project, project_principal(project)["id"], "thinkgraph")
        except Exception as error:
            # The claim/state is committed. Never lose the returned claim token
            # or misreport a saved result because presentation delivery failed.
            result["notificationError"] = str(error)
    return result


async def invoke_tool(project: str, name: str, arguments: dict) -> dict:
    # Service creation can load embeddings; keep it off the HTTP event loop.
    return await asyncio.to_thread(_invoke_tool_sync, project, name, arguments)


def _reject_card_entities(project: str, thinks: list[dict]) -> None:
    """Keep exact saved Hermes identities out of Think owners and relationship targets."""
    from .saved_cards import load_deck

    cards = load_deck(project, "deck_builder")["deck"].get("nodes", [])
    identities = {
        str(value).strip().casefold()
        for card in cards if (card.get("runtime") or {}).get("kind") == "hermes"
        for value in (card.get("id"), card.get("title"), card["runtime"].get("profile"))
        if value
    }
    for think in thinks:
        names = [think.get("entity_name"), think.get("entity_id")]
        names.extend(relationship.get("target") for relationship in think.get("relationships") or [])
        if any(str(name or "").strip().removeprefix("@").casefold() in identities for name in names):
            raise ValueError("thinkgraph_entity_is_saved_card")


def _invoke_tool_sync(project: str, name: str, arguments: dict) -> dict:
    # MCP dispatches synchronous handlers on another worker. Holding SERVICE_LOCK
    # here deadlocks a handler that resolves its source pair through get_service.
    # Engraphis owns storage transactions; get_service locks its own creation.
    reference = arguments.get("source_reference")
    if name != "engraphis_add_thinks" or not str(reference or "").startswith(("worker_", "pair_")):
        return asyncio.run(_invoke_tool(project, name, arguments))
    # A repeat from the same Hermes completion returns its already written identities.
    from .thinkgraph_automatic import _worker_source, worker_completion_thinks

    with _WORKER_SOURCE_WRITE_LOCK:
        service = get_service(project)
        with SERVICE_LOCK:
            workspace = service.store.conn.execute("SELECT id FROM workspaces WHERE name=?", (project,)).fetchone()
            if reference.startswith("worker_"):
                source = _worker_source(service.store, workspace["id"], reference) if workspace else None
                if source is None:
                    raise ValueError("think_worker_completion_not_found")
                written = worker_completion_thinks(service.store, workspace["id"], reference)
                settled = source["settled"]
            else:
                rows = service.store.conn.execute(
                    "SELECT id FROM memories WHERE workspace_id=? AND claim_kind='think' "
                    "AND json_extract(metadata,'$.thinkgraph_origin.completed_pair_reference')=? ORDER BY id",
                    (workspace["id"], reference),
                ).fetchall() if workspace else []
                written = [str(row["id"]) for row in rows]
                settled = False
        if written or settled:
            return {"stored": bool(written), "count": len(written),
                    "thinks": [{"id": identifier} for identifier in written], "duplicate": True}
        if reference.startswith("worker_"):
            raise ValueError("worker_automatic_thinks_disabled")
        return asyncio.run(_invoke_tool(project, name, arguments))


def _conversation_reference(project: str, memory_id: str) -> str:
    """Report retained pointers only. The Inspector resolves the exchange on demand."""
    service = get_service(project)
    with SERVICE_LOCK:
        workspace = service.store.conn.execute("SELECT id FROM workspaces WHERE name=?", (project,)).fetchone()
        memory = service.store.get_memory(memory_id)
        if not memory or not workspace or memory.workspace_id != workspace["id"]:
            return "unavailable"
        metadata = memory.metadata or {}
    origin = metadata.get("thinkgraph_origin")
    pair = metadata.get("source_index", origin.get("source_pair") if isinstance(origin, dict) else None)
    if not isinstance(pair, dict):
        return "not_recorded"
    refs = pair.get("sourceReferences")
    if isinstance(refs, list):
        if any(isinstance(ref, dict) and ref.get("conversationId") and ref.get("userMessageIds")
               and ref.get("assistantMessageId") for ref in refs):
            return "recorded"
    elif pair.get("conversationId") and pair.get("user_sha256") and pair.get("main_sha256"):
        return "legacy_hash"
    return "not_recorded"


async def _invoke_tool(project: str, name: str, arguments: dict) -> dict:
    catalog = await _tool_catalog()
    if name not in catalog:
        raise ValueError("thinkgraph_tool_unavailable")
    project = project_id(project)
    if "workspace" in arguments:
        raise ValueError("thinkgraph_scope_is_owned_by_project")
    if name == "engraphis_get_memory" and arguments.get("repo") == project:
        from app.application_tool_error import ApplicationToolError
        raise ApplicationToolError(
            "The Project is already bound. Omit repo for a Project Think and supply only memory_id. "
            "The repo filter is for repository-scoped memories."
        )
    server, tool = catalog[name]
    arguments = dict(arguments)
    if name == "engraphis_add_thinks" and "thinks" in arguments:
        _reject_card_entities(project, arguments["thinks"])
        # Foreign-provider and joined canvas references are not Engraphis IDs.
        # Keep the authored subject name; Engraphis owns exact-name reuse/creation.
        arguments["thinks"] = [
            {key: value for key, value in think.items() if key != "entity_id"}
            if str(think.get("entity_id") or "").startswith("knowgraph:")
            or unquote(str(think.get("entity_id") or "")) in (
                f"codegraph:feature:{think.get('entity_name', '')}",
                f"node-name:{think.get('entity_name', '')}",
            )
            else think
            for think in arguments["thinks"]
        ]
    if "workspace" in tool.input_schema.get("properties", {}):
        arguments["workspace"] = project
    if name in {"engraphis_execute_read", "engraphis_execute_action"}:
        from engraphis.mcp_server import resolve_capability
        capability = resolve_capability(
            arguments.get("capability_id"), arguments.get("schema_digest"),
        )
        if capability is not None and "workspace" in capability.input_schema.get("properties", {}):
            nested = dict(arguments.get("arguments") or {})
            if "workspace" in nested and nested["workspace"] != project:
                # Exact memory reads expose Engraphis's workspace ID. Accept that
                # same Project's ID, never a foreign workspace name or ID.
                with SERVICE_LOCK:
                    workspace = get_service(project).store.conn.execute(
                        "SELECT id FROM workspaces WHERE name=?", (project,),
                    ).fetchone()
                if workspace is None or nested["workspace"] != workspace["id"]:
                    raise ValueError("thinkgraph_scope_is_owned_by_project")
            nested["workspace"] = project
            arguments["arguments"] = nested
    from engraphis.service_context import bind_service
    # Request-local binding; never switch the standalone MCP singleton.
    with bind_service(get_service(project), principal=project_principal(project)):
        response = await server.call_tool(name, arguments)
    content = response.content if hasattr(response, "content") else response[0] if isinstance(response, tuple) else response
    if getattr(response, "is_error", False):
        raise ValueError(" ".join(getattr(block, "text", "") for block in content))
    for block in content:
        if getattr(block, "type", None) == "text":
            if block.text.startswith("Error:"):
                raise ValueError(block.text)
            data = json.loads(block.text)
            if isinstance(data, dict):
                if data.get("ok") is False or data.get("error"):
                    raise ValueError(json.dumps(data))
                if name == "engraphis_get_memory":
                    record = data.get("memory", data)
                    if isinstance(record, dict) and isinstance(record.get("metadata"), dict):
                        record["metadata"] = public_think_metadata(record["metadata"])
                    if (isinstance(record, dict) and record.get("content") and record.get("id")
                            and isinstance(record.get("provenance"), dict)):
                        record["provenance"]["conversationReference"] = _conversation_reference(project, record["id"])
                if name == "engraphis_recall_context" and (
                    not data.get("semantic_support") or data.get("degraded_mode")
                ):
                    raise RuntimeError("thinkgraph_semantic_search_unavailable")
                if name in {"engraphis_correct", "engraphis_retire"} or (
                    name == "engraphis_execute_action" and data.get("canonical_action") in {"correct", "retire"}
                ):
                    from app.backend_operation_transport import notify_graph_changed
                    await asyncio.to_thread(notify_graph_changed, project, project_principal(project)["id"], "thinkgraph")
                return data
    raise RuntimeError("thinkgraph_result_invalid")


def inspect(project: str, id_field: str, identifier: str) -> dict:
    service = get_service(project)
    project = project_id(project)
    if id_field == "engraphisEntityId":
        entity = service.graph_entity(
            identifier,
            workspace=project,
            include_weak_cooccurrence=False,
        )
        evidence_by_id: dict[str, dict[str, Any]] = {}
        member_ids = [str(value) for value in entity.get("member_ids") or []]
        if member_ids:
            workspace_row = service.store.conn.execute(
                "SELECT id FROM workspaces WHERE name=?", (project,)
            ).fetchone()
            workspace_id = str(workspace_row["id"]) if workspace_row is not None else ""
            incidences = service.store.list_memory_entities(
                SearchFilter(workspace_id=workspace_id),
                entity_ids=member_ids,
                limit=512,
            )
            direct = [
                row for row in incidences
                if row.get("source_kind") == THINK_INCIDENCE_KIND
            ]
            memory_ids = list(dict.fromkeys(
                str(row["memory_id"]) for row in direct
            ))
            memories = service.store.get_memories(memory_ids)
            exact_entities = exact_think_entity_ids(
                service.store,
                workspace_id=workspace_id,
                memory_ids=memory_ids,
            )
            canonical_entity_id = str(entity.get("canonical_id") or identifier)
            for row in direct:
                memory_id = str(row["memory_id"])
                memory = memories.get(memory_id)
                if (
                    memory is None
                    or validated_think_metadata(memory) is None
                    or exact_entities.get(memory_id) != canonical_entity_id
                ):
                    continue
                evidence_by_id[memory_id] = {
                    "memory_id": memory.id,
                    "title": memory.title,
                    "excerpt": memory.content[:500],
                    "memory_type": (
                        memory.mtype.value
                        if isinstance(memory.mtype, Enum) else str(memory.mtype)
                    ),
                    "source_kind": str(row.get("source_kind") or ""),
                    "confidence": float(row.get("confidence") or 0.0),
                    "valid_from": memory.valid_from,
                    "valid_to": memory.valid_to,
                    "valid_to_recorded_at": memory.valid_to_recorded_at,
                    "ingested_at": memory.ingested_at,
                    "expired_at": memory.expired_at,
                    "provenance": deepcopy(memory.provenance),
                    "metadata": public_think_metadata(memory.metadata),
                }
        entity["evidence"] = sorted(evidence_by_id.values(), key=newest_think_sort_key)
        return {"entity": entity}
    if id_field != "engraphisMemoryId":
        raise ValueError("engraphis_reference_type_invalid")
    result = inspect_scoped_memory(service, project, identifier)
    identifier = result["memory"]["id"]
    memory = service.store.get_memory(identifier)
    result["ownerEntityId"] = exact_think_entity_ids(service.store,
        workspace_id=memory.workspace_id, memory_ids=[identifier]).get(identifier)
    # Preserve directional composite identities from the Engraphis link store.
    # The public inspector has already authorized the neighboring records.
    neighbors = {link["id"] for link in result["links"]}
    result["relationships"] = [link for link in service.store.get_links(identifier)
        if (link["b"] if link["a"] == identifier else link["a"]) in neighbors]
    return result


def inspect_scoped_memory(service, project: str, identifier: str) -> dict:
    """Read through the already resolved service without reopening Project authority."""
    result = service.inspect(identifier, workspace=project, follow_corrections=True)
    identifier = result["memory"]["id"]
    result["memory"]["metadata"] = public_think_metadata(
        service.store.get_memory(identifier).metadata
    )
    return result


def private_operation(project: str, operation: str, arguments: dict) -> dict | list[dict]:
    """Application operations; selected exact actions also have scoped granted wrappers."""
    project = project_id(project)
    if operation == "conversation":
        from .conversations import conversation_operation
        return conversation_operation(project, str(arguments.get("action") or ""), arguments)
    if operation == "source_exchanges":
        from .conversations import read_source_exchanges
        if "memoryId" not in arguments or set(arguments) - {"memoryId", "includeExchange"} or not isinstance(arguments.get("includeExchange", False), bool):
            raise ValueError("source_memory_reference_required")
        return read_source_exchanges(project, str(arguments["memoryId"]), include_exchange=arguments.get("includeExchange", False))
    if operation == "search_sources":
        from .conversations import search_source_exchanges
        return search_source_exchanges(project, arguments.get("query"), arguments.get("limit", 5))
    if operation == "index_sources":
        from .conversations import index_source_exchanges
        return index_source_exchanges(project, arguments.get("conversationId"))
    if operation == "prepare_conversation_pair":
        from .conversations import read_pair
        from .thinkgraph_completed_pair_preparation import prepare_completed_pair
        source = read_pair(project, arguments.get("conversationId"),
                           arguments.get("userMessageIds"), arguments.get("assistantMessageId"))
        preparation = prepare_completed_pair(source)
        from .conversations import register_source_pair
        register_source_pair(project, preparation["pairReference"], source["sourceReferences"][0])
        return {"source": source, "preparation": preparation}
    if operation == "retire":
        if set(arguments) != {"memoryId"}:
            raise ValueError("engraphis_memory_reference_invalid")
        memory_id = str(arguments.get("memoryId") or "")
        with SERVICE_LOCK:
            return get_service(project).retire(memory_id, workspace=project,
                reason="Removed in ThinkGraph", actor="user")
    if operation == "remove_entity":
        from .project_subjects import removing_subject
        entity_id = arguments.get("entityId")
        if set(arguments) != {"entityId", "confirmed"} or arguments["confirmed"] is not True or not isinstance(entity_id, str) or not 0 < len(entity_id.strip()) <= 200:
            raise ValueError("exact_entity_and_confirmation_required")
        with removing_subject(project, "thinkgraph", entity_id), SERVICE_LOCK:
            store = get_service(project).store
            with store.write_transaction():
                db = store.conn
                entity = db.execute("""SELECT e.workspace_id, e.name FROM entities e JOIN workspaces w
                    ON w.id=e.workspace_id WHERE e.id=? AND w.name=?""", (entity_id, project)).fetchone()
                if not entity:
                    return {"ok": True, "removed": False, "entityId": entity_id}
                workspace = entity["workspace_id"]
                if db.execute("SELECT 1 FROM edges WHERE src=? OR dst=? LIMIT 1", (entity_id, entity_id)).fetchone():
                    raise ValueError("entity_has_relationships")
                if db.execute("SELECT 1 FROM entities WHERE canonical_id=? AND id<>? LIMIT 1", (entity_id, entity_id)).fetchone():
                    raise ValueError("entity_has_canonical_dependents")
                if db.execute("""SELECT 1 FROM memory_entities me LEFT JOIN memories m ON m.id=me.memory_id
                    WHERE me.entity_id=? AND (me.workspace_id IS NOT ? OR m.workspace_id IS NOT ?
                    OR (m.valid_to IS NULL AND m.expired_at IS NULL)) LIMIT 1""", (entity_id, workspace, workspace)).fetchone():
                    raise ValueError("entity_has_live_or_unresolved_evidence")
                db.execute("DELETE FROM memory_entities WHERE workspace_id=? AND entity_id=?", (workspace, entity_id))
                db.execute("DELETE FROM entities WHERE workspace_id=? AND id=?", (workspace, entity_id))
                store.audit("user", "remove_entity", entity_id, str(entity["name"] or ""), commit=False)
                return {"ok": True, "removed": True, "entityId": entity_id, "name": entity["name"]}
    if operation == "retire_relationship":
        if set(arguments) != {"edgeId"}:
            raise ValueError("engraphis_relationship_reference_invalid")
        edge_id = str(arguments.get("edgeId") or "").strip()
        if not edge_id:
            raise ValueError("engraphis_relationship_reference_invalid")
        with SERVICE_LOCK:
            service = get_service(project)
            workspace = service.store.conn.execute(
                "SELECT id FROM workspaces WHERE name=?",
                (project,),
            ).fetchone()
            if workspace is None:
                raise ValueError("engraphis_relationship_not_found")
            edge = service.store.conn.execute(
                "SELECT id FROM edges WHERE id=? AND workspace_id=? "
                "AND valid_to IS NULL AND expired_at IS NULL",
                (edge_id, str(workspace["id"])),
            ).fetchone()
            if edge is None:
                raise ValueError("engraphis_relationship_not_found")
            service.store.invalidate_edge(edge_id)
            return {"ok": True, "edgeId": edge_id, "operation": "retire"}
    if operation == "delete_workspace":
        if arguments != {"confirmed": True}:
            raise ValueError("thinkgraph_workspace_delete_requires_confirmation")
        with SERVICE_LOCK:
            return get_service(project).delete_workspace(project)
    if operation == "inspect":
        if set(arguments) == {"entityId"}:
            return inspect(
                project, "engraphisEntityId", str(arguments.get("entityId") or ""),
            )
        if set(arguments) == {"memoryId"}:
            return inspect(
                project, "engraphisMemoryId", str(arguments.get("memoryId") or ""),
            )
        raise ValueError("engraphis_reference_invalid")
    raise ValueError("thinkgraph_operation_unavailable")
