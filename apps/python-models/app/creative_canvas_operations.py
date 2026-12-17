"""Builder-scoped operations for the independent Home Creative Canvas."""

# Entity: Creative Canvas
# Relationship: Publishes Builder-only canvas editing and uploads images from the authorized installed Project checkout to Home media.

from __future__ import annotations

import base64
from pathlib import PurePosixPath
from typing import Any

from app.application_tool_error import ApplicationToolError
from app.backend_operation_transport import request_backend_json
from app.python_models import codegraph_repository
from app.python_models.graph_read_contract import GraphReadError
from app.python_models.operation_definition import OperationDefinition


_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def _workspace_image(project_id: str, deck_id: str, value: Any) -> dict[str, str]:
    if not isinstance(value, str) or len(value) > 1024 or any(c in value for c in ("\\", ":", "\x00")):
        raise ApplicationToolError("creative_canvas_workspace_image_invalid")
    path = PurePosixPath(value)
    if path.is_absolute() or any(not part or part.startswith(".") for part in value.split("/")):
        raise ApplicationToolError("creative_canvas_workspace_image_invalid")
    mime = _IMAGE_TYPES.get(path.suffix.lower())
    if not mime:
        raise ApplicationToolError("creative_canvas_workspace_image_invalid")
    if not codegraph_repository.scoped():
        raise ApplicationToolError("creative_canvas_workspace_unavailable")
    try:
        _, checkout = codegraph_repository.installed_checkout(project_id, deck_id)
        with codegraph_repository.open_source(checkout, value) as stream:
            image = stream.read(_MAX_IMAGE_BYTES + 1)
    except (GraphReadError, ValueError, OSError) as error:
        raise ApplicationToolError("creative_canvas_workspace_image_unavailable") from error
    detected = (
        "image/png" if image.startswith(b"\x89PNG\r\n\x1a\n") else
        "image/jpeg" if image.startswith(b"\xff\xd8\xff") else
        "image/webp" if image.startswith(b"RIFF") and image[8:12] == b"WEBP" else None
    )
    if detected != mime or len(image) > _MAX_IMAGE_BYTES:
        raise ApplicationToolError("creative_canvas_workspace_image_invalid")
    return {"mimeType": mime, "base64": base64.b64encode(image).decode("ascii")}


def _request(operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
    project_id = str(arguments.pop("projectId", "") or "").strip()
    deck_id = str(arguments.pop("deckId", "") or "").strip()
    caller_id = str(arguments.pop("_callerCardId", "") or "").strip()
    if not project_id or not deck_id or caller_id != "builder":
        raise ApplicationToolError("creative_canvas_builder_context_required")
    if operation == "creative_canvas.edit" and arguments.get("action") == "upload_image":
        if set(arguments) != {"action", "expectedRevision", "workspaceImage"}:
            raise ApplicationToolError("creative_canvas_workspace_image_invalid")
        arguments["image"] = _workspace_image(project_id, deck_id, arguments.pop("workspaceImage"))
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
                         "For create_frame supply frame with id, parentId (null for a cover), name, x, y, width, height and rotation. "
                         "For create_text supply object with id, type=text, pageKey equal to id, frameId, x, y, width, height, rotation, font, fontSize, color, bold, italic and align. "
                         "For example use rotation 0, font Inter, fontSize 18, color #f1eee7, bold false, italic false and align left. "
                         "After creating the object, save its text with creative_canvas.write_content using that exact pageKey. "
                         "For reuse_media pass id of an existing image or PDF and object with id, frameId, x, y, width and rotation. Height follows the original ratio. "
                         "place_book displays a read-only Candidate Book chart. Supply object with id, frameId, x, y, width, height, rotation, "
                         "symbol and bookId (saved forecast UUID, or null to follow the latest saved Book). "
                         "import_media uses the same placement fields with mediaName instead of symbol and bookId. "
                         "Use the exact mediaName returned by a Project upload. To register a new image first, use upload_image "
                         "with workspaceImage relative to the authorized Project checkout. Use the returned mediaName with import_media. "
                         "x and y are local to the parent frame's top-left corner. Only top-level items use paper coordinates. "
                         "Pass the current canvas revision; conflicts are returned instead of overwriting edits. Canvas wires never write knowledge graphs or Card topology."),
            parameters_schema={"type":"object","properties":{"projectId":{"type":"string"},"deckId":{"type":"string"},"action":{"type":"string","enum":["create_frame","create_text","reuse_media","upload_image","import_media","place_book","transform","connect"]},"expectedRevision":{"type":"integer","minimum":0},"workspaceImage":{"type":"string","maxLength":1024},"frame":{"type":"object"},"object":{"type":"object"},"type":{"type":"string","enum":["frame","object"]},"id":{"type":"string"},"patch":{"type":"object"},"wire":{"type":"object"}},"required":["action","expectedRevision"],"additionalProperties":False},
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
