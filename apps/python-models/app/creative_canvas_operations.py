"""Builder-scoped operations for the independent Home Creative Canvas."""

# Entity: Creative Canvas
# Relationship: Publishes Builder-only read, spatial-edit and MediaWiki content operations for Home's Project canvas without exposing or mutating Card topology.

from __future__ import annotations

from typing import Any

from app.application_tool_error import ApplicationToolError
from app.backend_operation_transport import request_backend_json
from app.python_models.operation_definition import OperationDefinition


def _request(operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
    project_id = str(arguments.pop("projectId", "") or "").strip()
    deck_id = str(arguments.pop("deckId", "") or "").strip()
    caller_id = str(arguments.pop("_callerCardId", "") or "").strip()
    if not project_id or not deck_id or caller_id != "builder":
        raise ApplicationToolError("creative_canvas_builder_context_required")
    result = request_backend_json(
        "POST", "/api/mcp/creative-canvas",
        {"projectId": project_id, "deckId": deck_id, "cardId": caller_id,
         "operation": operation, "arguments": arguments},
        require_internal_secret=True,
    )
    if result.get("ok") is not True:
        raise ApplicationToolError(str(result.get("error") or "creative_canvas_operation_failed"))
    return result


async def creative_canvas_read(**arguments: Any) -> dict[str, Any]:
    return _request("creative_canvas.read", arguments)


async def creative_canvas_edit(**arguments: Any) -> dict[str, Any]:
    return _request("creative_canvas.edit", arguments)


async def creative_canvas_write_content(**arguments: Any) -> dict[str, Any]:
    return _request("creative_canvas.write_content", arguments)


def creative_canvas_operation_definitions(external: frozenset[str]) -> list[OperationDefinition]:
    context = frozenset({"projectId", "deckId", "_callerCardId"})
    return [
        OperationDefinition(
            canonical_id="creative_canvas.read", title="Read Home Creative Canvas",
            description=("Read the spatial objects, nesting, wires and revision of the authenticated Project Home canvas. "
                         "Supply pageKey to read that referenced object's authored MediaWiki content. Does not read or change Agent Canvas Cards."),
            parameters_schema={"type":"object","properties":{"projectId":{"type":"string"},"deckId":{"type":"string"},"pageKey":{"type":"string","pattern":r"^[A-Za-z0-9-]{1,80}$"}},"additionalProperties":False},
            handler=creative_canvas_read, available=True, publishers=external, access="read", namespace="main",
            grant_eligible=True, grant_profiles=frozenset({"builder"}),
            annotations={"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":False},
            server_injected_arguments=frozenset({"projectId","deckId"}), dispatcher_context_arguments=context,
        ),
        OperationDefinition(
            canonical_id="creative_canvas.edit", title="Arrange Home Creative Canvas",
            description=("Create a nested bracket or text, reuse Project media, transform a bracket or object, or add a blue reading wire or orange relationship. "
                         "For reuse_media pass id of an existing image or PDF and object with id, frameId, x, y, width and rotation. Height follows the original ratio. "
                         "place_book displays a read-only Candidate Book chart. Supply object with id, frameId, x, y, width, height, rotation, "
                         "symbol and bookId (saved forecast UUID, or null to follow the latest saved Book). "
                         "import_media uses the same placement fields with mediaName instead of symbol and bookId. "
                         "Use only an exact image or PDF name returned by this Project's authorized media upload. No URLs or paths. "
                         "x and y are local to the parent frame's top-left corner. Only top-level items use paper coordinates. "
                         "Pass the current canvas revision; conflicts are returned instead of overwriting edits. Canvas wires never write knowledge graphs or Card topology."),
            parameters_schema={"type":"object","properties":{"projectId":{"type":"string"},"deckId":{"type":"string"},"action":{"type":"string","enum":["create_frame","create_text","reuse_media","import_media","place_book","transform","connect"]},"expectedRevision":{"type":"integer","minimum":0},"frame":{"type":"object"},"object":{"type":"object"},"type":{"type":"string","enum":["frame","object"]},"id":{"type":"string"},"patch":{"type":"object"},"wire":{"type":"object"}},"required":["action","expectedRevision"],"additionalProperties":False},
            handler=creative_canvas_edit, available=True, publishers=external, access="write", namespace="main",
            grant_eligible=True, grant_profiles=frozenset({"builder"}),
            annotations={"readOnlyHint":False,"destructiveHint":False,"idempotentHint":False,"openWorldHint":False},
            server_injected_arguments=frozenset({"projectId","deckId"}), dispatcher_context_arguments=context,
        ),
        OperationDefinition(
            canonical_id="creative_canvas.write_content", title="Write Home Canvas Content",
            description=("Create a new MediaWiki revision for one exact, already referenced Home canvas object or relationship page. "
                         "Supply baseRevision from a prior read; use null only to create a missing page. Never duplicates a Wiki Work."),
            parameters_schema={"type":"object","properties":{"projectId":{"type":"string"},"deckId":{"type":"string"},"pageKey":{"type":"string","pattern":r"^[A-Za-z0-9-]{1,80}$"},"text":{"type":"string","maxLength":100000},"baseRevision":{"type":["integer","null"],"minimum":1}},"required":["pageKey","text","baseRevision"],"additionalProperties":False},
            handler=creative_canvas_write_content, available=True, publishers=external, access="write", namespace="main",
            grant_eligible=True, grant_profiles=frozenset({"builder"}),
            annotations={"readOnlyHint":False,"destructiveHint":False,"idempotentHint":False,"openWorldHint":True},
            server_injected_arguments=frozenset({"projectId","deckId"}), dispatcher_context_arguments=context,
        ),
    ]
