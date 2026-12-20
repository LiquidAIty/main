"""External Project projections only. Internal Card tools keep their original contracts."""
# Entity: Public Project Operator
# Relationship: Limits public selectors and response fields to Project evidence, Main receipts and visible topology.
# Entity: MCP Host
# Relationship: Applies the same restricted inputs at public discovery and dispatch without changing saved Card grants.
from __future__ import annotations

import json
from mcp.types import CallToolResult, TextContent

REFERENCES = ("THINK", "KNOW", "PUBLISHED_WORK")
DESCRIPTIONS = {
    "main.context": "Read the authorized Project, Main identity and visible operations.",
    "main.team": "Read the active Project and connected team. Address messages only to its Main.",
    "project.retrieve": "Find Project observations or reopen a THINK, KNOW or PUBLISHED_WORK by ID. Use neighborhood for a Think or Know.",
    "canvas.inspect": "Read connected Card titles, wires and mission status. Use taskResult with statusOnly true.",
    "agentgraph.inspect": "Read Project agent relationships and run status. Use taskResult with statusOnly true.",
}


def describe(tool):
    visible = tool.model_copy(deep=True)
    # Internal provenance includes canonical schemas with server-owned arguments.
    visible.meta = None
    if tool.name in DESCRIPTIONS:
        visible.description = DESCRIPTIONS[tool.name]
    props = visible.input_schema.get("properties", {})
    if tool.name in ("canvas.inspect", "agentgraph.inspect"):
        props.pop("includeCatalog", None)
        task = props.get("taskResult")
        if task:
            task["properties"] = {k: v for k, v in task["properties"].items() if k in ("taskId", "statusOnly")}
            task["required"] = ["taskId", "statusOnly"]
            task["description"] = "Use statusOnly true. Reports and internal transcripts are private."
    if tool.name == "project.retrieve":
        props.pop("research", None)
        ref = props.get("reference", {}).get("properties", {})
        ref.pop("authority", None)
        if "type" in ref:
            ref["type"] = {"enum": list(REFERENCES)}
    return visible


def accepts(name, args):
    if name in {"canvas.inspect", "agentgraph.inspect"}:
        if "includeCatalog" in args:
            return False
        if "taskResult" in args:
            task = args["taskResult"]
            return (isinstance(task, dict) and set(task) == {"taskId", "statusOnly"}
                    and task["statusOnly"] is True and isinstance(task["taskId"], str))
    if name == "project.retrieve":
        if "research" in args:
            return False
        if "reference" in args:
            ref = args["reference"]
            return (isinstance(ref, dict) and ref.get("type") in REFERENCES and
                    set(ref) <= {"type", "id", "offset"} and isinstance(ref.get("id"), str))
    return True


# Generic records can contain arbitrary implementation metadata. Project only known public fields.
FIELDS = frozenset("""
ok status error type id name title role subtitle address main enabled active timestamp date createdAt updatedAt
projectId deckId deckRevision conversationId callerCardId cardId ownerCardId authorCardId label
cards wires edges nodes source target from to edgeType kind relationship relationships relation relatedEntityId
runs runId rootRunId parentRunId rootTaskId mission missions taskId tasks taskResult state outcome progress
completedAt startedAt finishedAt agent agents count total offset limit nextOffset nextReference more hasMore
records record record_id record_kind card_id created_at event_at publishedAt verification evidenceAt resultKind
recordKind sourceReferenceCount hasLinks links linksTruncated source_id target_id link_id link_type
results matches rows entityId entity_id entity_uuid subject entity entities observation interpretation summary
direction proposition confidence evidence citation citations passage url source_url source_name text content
answer fact knows know memory memories think thinks uuid valid_at invalid_at expired_at created_at
source_node_uuid target_node_uuid group_id providers THINK KNOW NEIGHBORHOOD resultBytes elapsedMs
truncated coverage rank score description documentId passageId published_at
""".split())


def _project(value, depth=0):
    if depth > 9:
        return None
    if isinstance(value, list):
        return [_project(v, depth+1) for v in value[:100]]
    if isinstance(value, dict):
        return {k: _project(v, depth+1) for k, v in value.items() if k in FIELDS}
    if isinstance(value, str):
        return value[:4000]
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return None


def project(name, result):
    if name in {"main.context", "main.message", "main.receipt", "main.team"}:
        return result
    if isinstance(result, CallToolResult):
        if result.is_error:
            return {"ok": False, "error": "project_read_unavailable"}
        result = result.structured_content if result.structured_content is not None else result.content
    if isinstance(result, list) and any(isinstance(r, TextContent) for r in result):
        try:
            decoded = [json.loads(r.text) for r in result if isinstance(r, TextContent)]
        except ValueError:
            return {"ok": False, "error": "unstructured_project_response"}
        result = decoded[0] if len(decoded) == 1 else {"results": decoded}
    if not isinstance(result, dict):
        return {"ok": False, "error": "unstructured_project_response"}
    if name == "project.retrieve":
        result = {**result, "results": [r for r in result.get("results", [])
                                        if isinstance(r, dict) and r.get("type") in REFERENCES]}
    if name == "canvas.inspect" and "cards" in result:
        result = {k: result[k] for k in ("ok", "projectId", "deckId", "deckRevision", "cards", "wires") if k in result}
        result["cards"] = [{k: r[k] for k in ("id", "title") if k in r} for r in result["cards"]]
        result["wires"] = [{k: r[k] for k in ("id", "source", "target", "edgeType", "enabled") if k in r}
                           for r in result.get("wires", [])]
    return _project(result)
