"""Card, IDD, tool, Script, deck routes."""
# Entity: Saved Cards
# Relationship: This file exposes the Python-owned Project deck read and revision-checked save operations through internal HTTP routes.
# Entity: Authentication
# Relationship: Supplies verified installation scope to the deck read without accepting runtime authority from the browser or a deck document.
#
# Entity: IDD
# Relationship: This file exposes literal IDD Card-editor and runtime-option materialization without making HTTP transport the dictionary authority.
#
# Entity: Tool Catalog
# Relationship: This file exposes canonical live tool-definition materialization from the supplied provider catalog.
#
# Entity: Card Scripts
# Relationship: This file exposes unsaved Script validation and generated read-only authoring headers without executing or persisting the draft.

from fastapi import APIRouter, HTTPException
from typing import Any
from app.python_models.saved_card_contract import CardDomainError
from app.python_models.saved_cards import load_deck, save_deck
from app.python_models.card_script import (
    CardScriptValidationError,
    generate_card_script_header,
    runtime_card_script_definition,
    saved_script,
    script_presentation,
)
from app.python_models.idd import IddValidationError, materialize_card_editor, materialize_runtime_options
from app.python_models.tool_catalog import ToolCatalogError, materialize_live_tool_catalog

router = APIRouter()

@router.post("/idd/card-editor/materialize")
def idd_card_editor_materialize(payload: dict[str, Any]):
    """Materialize current model choices through the one literal IDD."""
    try:
        return materialize_card_editor(
            payload.get("models"), catalog_options=payload.get("catalogOptions"),
            selected_ids=payload.get("selectedIds"),
            card_profile=payload.get("cardProfile"),
        )
    except IddValidationError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post("/card-editor/options")
def card_editor_options(payload: dict[str, Any]):
    """Project executable field contracts and the current configured model catalog."""
    try:
        return materialize_runtime_options(payload.get("models"))
    except IddValidationError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post("/tools/catalog/definitions")
def tools_catalog_definitions(payload: dict[str, Any]):
    """Project code-owned definitions plus current live provider contracts."""
    try:
        return {
            "references": materialize_live_tool_catalog(
                payload.get("providerTools")
            )
        }
    except ToolCatalogError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post("/card-script/validate")
def card_script_validate(payload: dict[str, Any]):
    """Compile one unsaved Card Script draft without executing it."""

    selected_tools = payload.get("selectedTools")
    default_agent_tools = payload.get("defaultAgentTools")
    if (
        not isinstance(selected_tools, list)
        or any(not isinstance(item, str) or not item.strip() for item in selected_tools)
    ):
        raise HTTPException(status_code=400, detail="card_script_selected_tools_invalid")
    if (
        not isinstance(default_agent_tools, list)
        or any(not isinstance(item, str) or not item.strip() for item in default_agent_tools)
    ):
        raise HTTPException(status_code=400, detail="card_script_default_agent_tools_invalid")
    try:
        return saved_script(
            payload.get("script") or {},
            selected_tools=list(dict.fromkeys(item.strip() for item in selected_tools)),
            default_agent_tools=list(dict.fromkeys(item.strip() for item in default_agent_tools)),
            palette_fingerprint=str(payload.get("paletteFingerprint") or ""),
        )
    except CardScriptValidationError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post("/card-script/header")
def card_script_header(payload: dict[str, Any]):
    """Generate the non-authoritative read-only Python IDE header."""

    catalog_tools = payload.get("catalogTools")
    selected_tools = payload.get("selectedTools")
    default_agent_tools = payload.get("defaultAgentTools")
    if (
        not isinstance(catalog_tools, list)
        or not isinstance(selected_tools, list)
        or not isinstance(default_agent_tools, list)
    ):
        raise HTTPException(status_code=400, detail="card_script_header_input_invalid")
    try:
        return generate_card_script_header(
            catalog_tools=catalog_tools,
            selected_tools=[str(item) for item in selected_tools],
            default_agent_tools=[str(item) for item in default_agent_tools],
            card_id=str(payload.get("cardId") or ""),
        )
    except (IddValidationError, ValueError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post("/card-script/runtime")
def card_script_runtime(payload: dict[str, Any]):
    """Project one persisted Card Script into the Hermes plugin turn contract."""

    project_id = str(payload.get("projectId") or "").strip()
    deck_id = str(payload.get("deckId") or "").strip()
    card_id = str(payload.get("cardId") or "").strip()
    if not project_id or not deck_id or not card_id:
        raise HTTPException(status_code=400, detail="card_script_scope_required")
    try:
        loaded = load_deck(project_id, deck_id)
        card = next(
            (item for item in loaded["deck"]["nodes"] if item.get("id") == card_id),
            None,
        )
        if card is None:
            raise CardDomainError("card_not_found")
        if card.get("enabled") is False:
            return {"ok": True, "script": None}
        runtime = card.get("runtime") or {}
        if runtime.get("kind") != "hermes":
            raise CardDomainError("card_script_requires_hermes_runtime")
        options = card.get("runtimeOptions") or {}
        selected_tools = [
            str(name).strip() for name in options.get("tools") or []
            if str(name).strip()
        ]
        presentation = script_presentation(
            options.get("script"),
            selected_tools=selected_tools,
        )
        definition = runtime_card_script_definition(
            presentation["script"],
            presentation_mode=presentation["mode"],
            enabled_tools=selected_tools,
            presented_tools=presentation["presentedTools"],
        )
        return {"ok": True, "script": definition}
    except (CardDomainError, CardScriptValidationError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


# ---------------------------------------------------------------------------
# Stable Card/deck authority and transient communication preparation.
# These internal rails endpoints never persist prompts, provider bodies,
# selected context, or ordinary model output.
# ---------------------------------------------------------------------------


@router.get("/domain/decks/{project_id}/{deck_id}")
def domain_deck_read(project_id: str, deck_id: str):
    from app.team_operations import installed_project_scope
    try:
        return {"ok": True, **load_deck(project_id, deck_id, runtime_scope=installed_project_scope())}
    except CardDomainError as err:
        status = 404 if str(err) in {"project_not_found", "deck_not_found"} else 409
        raise HTTPException(status_code=status, detail=str(err)) from err


@router.put("/domain/decks/{project_id}/{deck_id}")
def domain_deck_write(project_id: str, deck_id: str, payload: dict[str, Any]):
    try:
        document = payload.get("document")
        if not isinstance(document, dict):
            raise CardDomainError("deck_document_invalid")
        return {"ok": True, **save_deck(
            project_id,
            deck_id,
            document,
            str(payload.get("expectedRevision") or "").strip() or None,
            remove_card_id=payload.get("removeCardId"),
        )}
    except CardDomainError as err:
        status = 409 if str(err) == "deck_conflict" else 400
        raise HTTPException(status_code=status, detail=str(err)) from err




 
