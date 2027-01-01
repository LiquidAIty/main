"""Builder-scoped operations for the independent Home Creative Canvas."""

# Entity: Creative Canvas
# Relationship: Publishes Builder drawing, timed presentation, image and revisioned content actions plus Main's read-only Home presentation inspection.
# Entity: Builder Card
# Relationship: Returns reviewed starter source and optional CodeGraph reference sets after the Project canvas read is authorized.

from __future__ import annotations

import base64
from pathlib import Path, PurePosixPath
from typing import Any

from app.application_tool_error import ApplicationToolError
from app.backend_operation_transport import request_backend_json
from app.python_models import codegraph_repository
from app.python_models.graph_read_contract import GraphReadError
from app.python_models.operation_definition import OperationDefinition


_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
_STARTERS = ("market_story.py", "research.py", "AgentView.tsx")
_STARTER_ROOT = Path(__file__).resolve().parents[3] / "builder-starters"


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
    reading = operation == "creative_canvas.read"
    main_caller = caller_id in {"main", "card_main_chat"}
    if not project_id or not deck_id or (caller_id != "builder" and not (reading and main_caller)):
        raise ApplicationToolError("creative_canvas_builder_context_required")
    starter = arguments.pop("starter", None) if reading else None
    include_sets = arguments.pop("includeCodeSets", False) if reading else False
    if main_caller and (starter is not None or include_sets is True):
        raise ApplicationToolError("creative_canvas_main_read_options_unavailable")
    if starter is not None and starter not in _STARTERS:
        raise ApplicationToolError("creative_canvas_starter_invalid")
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
    if reading:
        result["starters"] = list(_STARTERS)
    if starter:
        try:
            with codegraph_repository.open_source(_STARTER_ROOT, starter) as source:
                result["starter"] = {"file": starter, "source": source.read().decode("utf-8")}
        except (OSError, ValueError) as error:
            raise ApplicationToolError("creative_canvas_starter_unavailable") from error
    if include_sets is True:
        from app.python_models.codegraph_reference_reads import read_codegraph_view

        view = read_codegraph_view({"projectId": project_id, "deckId": deck_id, "cardId": caller_id, "mode": "projection"})
        metadata = (view.get("projection") or {}).get("metadata", {})
        result["codeSets"] = {"status": view["status"], "access": "reference",
                              "groups": metadata.get("builderCodeSets", {}), "errors": view.get("errors", [])}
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
                         "Use includeCodeSets for the Project's CodeGraph source groups (references only, no edit rights). "
                         "Request starter market_story.py for stock reports, SVG, diagrams and video slides, research.py for "
                         "offline forecasts and backtests or AgentView.tsx for an agent interface. Adapt source to Project data. "
                         "Supply pageKey to read that referenced object's authored MediaWiki content. Set preview=true with "
                         "pageKey to also render that text through the existing MediaWiki parser and inspect previewHtml. "
                         "The response lists referenced media and authored page keys so existing assets can be reused. "
                         "Does not read or change Agent Canvas Cards."),
            parameters_schema={"type":"object","properties":{"projectId":{"type":"string"},"deckId":{"type":"string"},"pageKey":{"type":"string","pattern":r"^[A-Za-z0-9-]{1,80}$"},
                "preview":{"type":"boolean"}, "includeCodeSets":{"type":"boolean"}, "starter":{"type":"string","enum":list(_STARTERS)}},"additionalProperties":False},
            handler=creative_canvas_read, available=True, publishers=external, access="read", namespace="main",
            grant_eligible=True, grant_profiles=frozenset({"builder", "main"}),
            annotations={"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":False},
            server_injected_arguments=frozenset({"projectId","deckId"}), dispatcher_context_arguments=context,
        ),
        OperationDefinition(
            canonical_id="creative_canvas.edit", title="Arrange Home Creative Canvas",
            description=("Create a nested bracket or text, reuse Project media, transform a bracket or object, or add a blue reading wire or orange relationship. "
                         "For create_frame supply frame with id, parentId (null for a cover), name, x, y, width, height and rotation. "
                         "A report is a cover and its nested frames in saved order. For video set each frame's seconds (2–30), "
                         "caption (up to 180 characters) and transition (turn, fade or cut). Use observed cutoffs and pin Book IDs. "
                         "create_svg and create_diagram take object with id, frameId, x, y, width, height and rotation. "
                         "Write to pageKey=id with write_content. Use simple SVG paths, shapes and text without scripts, links, "
                         "styles or embedded assets. For diagrams write JSON with nodes (list of labels) and edges (index pairs). "
                         "For create_text supply object with id, type=text, pageKey equal to id, frameId, x, y, width, height, rotation, font, fontSize, color, bold, italic and align. "
                         "For example use rotation 0, font Inter, fontSize 18, color #f1eee7, bold false, italic false and align left. "
                         "After creating the object, save its text with creative_canvas.write_content using that exact pageKey. "
                         "For transform pass type=object with id and patch containing geometry or editable text style fields font, fontSize, color, bold, italic and align. "
                         "Use action=reorder_frame with id and a zero-based index to move a saved frame. "
                         "Use action=delete with type=frame, object or wire and id. Deleting a frame also removes its nested frames, their objects and any wires touching removed items; authored page content is not deleted. "
                         "For reuse_media pass id of an existing image or PDF and object with id, frameId, x, y, width and rotation. Height follows the original ratio. "
                         "place_book displays a read-only Candidate Book chart. Supply object with id, frameId, x, y, width, height, rotation, "
                         "symbol and bookId (saved forecast UUID, or null to follow the latest saved Book). "
                         "import_media uses the same placement fields with mediaName instead of symbol and bookId. "
                         "Use the exact mediaName returned by a Project upload. To register a new image first, use upload_image "
                         "with workspaceImage relative to the authorized Project checkout. Use the returned mediaName with import_media. "
                         "x and y are local to the parent frame's top-left corner. Only top-level items use paper coordinates. "
                         "Pass the current canvas revision; conflicts are returned instead of overwriting edits. Canvas wires never write knowledge graphs or Card topology."),
            parameters_schema={"type":"object","properties":{"projectId":{"type":"string"},"deckId":{"type":"string"},"action":{"type":"string","enum":["create_frame","create_text","create_svg","create_diagram","reuse_media","upload_image","import_media","place_book","transform","reorder_frame","delete","connect"]},"expectedRevision":{"type":"integer","minimum":0},"workspaceImage":{"type":"string","maxLength":1024},"frame":{"type":"object"},"object":{"type":"object"},"type":{"type":"string","enum":["frame","object","wire"]},"id":{"type":"string"},"index":{"type":"integer","minimum":0},"patch":{"type":"object"},"wire":{"type":"object"}},"required":["action","expectedRevision"],"additionalProperties":False},
            handler=creative_canvas_edit, available=True, publishers=external, access="write", namespace="main",
            grant_eligible=True, grant_profiles=frozenset({"builder"}),
            annotations={"readOnlyHint":False,"destructiveHint":True,"idempotentHint":False,"openWorldHint":False},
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
