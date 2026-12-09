"""Saved Card creation through the canonical optimistic deck authority."""
# Entity: Saved Cards
# Relationship: This file validates one explicit Card definition and persists a new immutable saved identity through the optimistic deck authority.
# Entity: IDD
# Relationship: This file requires the selected Card template and runtime mode to match the canonical Input Data Dictionary before creation.
# Entity: Card Profiles
# Relationship: This file validates and stores the new Card's stable profile, provider, parent model, subagent model, subagent type, and reasoning selection.
# Entity: Tool Catalog
# Relationship: This file validates and stores the new Card's exact tools, skills, toolsets, and MCP connection selections without widening grants.
# Entity: Card Topology
# Relationship: This file stores the new Card's initial Project-canvas position and atomically gives a Builder-created worker its one blue Magnetic membership.
# Entity: Builder Card
# Relationship: This file lets authenticated Builder create only new ordinary worker candidates and rejects new system-agent identities.

from __future__ import annotations

import asyncio
import math
from typing import Any
from uuid import uuid4

from app.application_tool_error import ApplicationToolError
from app.saved_card_operation_schema import PERSONA_FIELD_NAMES
from app.saved_card_operation_validation import (
    _CAPABILITY_LIST_FIELDS,
    _SUBAGENT_TYPES,
    _normalized_capability_selections,
    _find_saved_card,
    _load_saved_deck,
    _require,
    _reasoning_effort_selection,
    _save_saved_deck,
    _subagent_model_selection,
    _validate_card_runtime_authority,
    _validate_tool_selections,
)


_SUPPORTED_CARD_RUNTIME_MODES = {"hermes": {"main", "delegate", "magentic_one"}}
_CARD_CREATE_KEYS = {
    "templateId", "projectId", "deckId", "expectedRevision", "title", "role",
    "prompt", "runtime", "model", "subagentType",
    "subagentModel", "tools", "skills", "toolsets", "mcpConnectionIds",
    "reasoningEffort", "position", "professionalJob", "professionalIcon", "professionalIconEnabled", "stellarColorOverride",
} | PERSONA_FIELD_NAMES
_CARD_CREATE_RUNTIME_KEYS = {"kind", "mode", "profile"}
_CARD_CREATE_MODEL_KEYS = {
    "provider", "modelKey", "accessMode", "providerModelId",
}
_DEFAULT_SUBAGENT_MODEL = {
    "provider": "openrouter",
    "accessMode": "openrouter-api",
    "modelKey": "deepseek/deepseek-v4.1-flash-1017",
    "providerModelId": "deepseek/deepseek-v4.1-flash-1017",
}
async def card_create(
    args: dict[str, Any],
    *,
    caller_card_id: str = "",
) -> dict[str, Any]:
    """Create one saved Card through the canonical optimistic deck authority."""

    _require(
        args, "projectId", "deckId", "expectedRevision", "title", "role", "prompt",
    )
    unknown = sorted(set(args) - _CARD_CREATE_KEYS)
    if unknown:
        raise ApplicationToolError(f"card_create_fields_rejected:{','.join(unknown)}")
    template_id = args.get("templateId", "template_assist")
    if not isinstance(template_id, str) or not template_id.strip():
        raise ApplicationToolError("card_create_template_invalid")

    title = str(args["title"]).strip()
    role = str(args["role"]).strip()
    prompt = str(args["prompt"]).strip()
    runtime = args.get("runtime")
    if not isinstance(runtime, dict):
        raise ApplicationToolError("card_create_runtime_required")
    unknown_runtime = sorted(set(runtime) - _CARD_CREATE_RUNTIME_KEYS)
    if unknown_runtime:
        raise ApplicationToolError(
            f"card_create_runtime_fields_rejected:{','.join(unknown_runtime)}"
        )
    runtime_kind = str(runtime.get("kind") or "").strip()
    runtime_mode = str(runtime.get("mode") or "").strip()
    if runtime_mode not in _SUPPORTED_CARD_RUNTIME_MODES.get(runtime_kind, set()):
        raise ApplicationToolError("card_create_runtime_invalid")
    runtime_profile = str(runtime.get("profile") or "").strip()
    if runtime_kind != "hermes" and runtime_profile:
        raise ApplicationToolError("card_create_runtime_profile_unsupported")
    if runtime_kind == "hermes" and not runtime_profile:
        raise ApplicationToolError("card_create_profile_required")
    valid_profile = bool(runtime_profile) and len(runtime_profile) <= 64 and all(
        character.isdigit() or "a" <= character <= "z"
        or (index > 0 and character in {"_", "-"})
        for index, character in enumerate(runtime_profile)
    )
    if runtime_kind == "hermes" and (
        not valid_profile
        or runtime_profile in {"hermes", "test", "tmp", "root", "sudo"}
    ):
        raise ApplicationToolError("card_create_profile_invalid")
    from app.builder_worker_policy import require_builder_worker_creation

    require_builder_worker_creation(
        caller_card_id,
        runtime_kind=runtime_kind,
        runtime_mode=runtime_mode,
        runtime_profile=runtime_profile,
    )
    reasoning_effort = (
        _reasoning_effort_selection(
            args["reasoningEffort"], operation="card_create",
        )
        if "reasoningEffort" in args
        else ""
    )

    model = args.get("model")
    if not isinstance(model, dict):
        raise ApplicationToolError("card_create_model_required")
    unknown_model = sorted(set(model) - _CARD_CREATE_MODEL_KEYS)
    if unknown_model:
        raise ApplicationToolError(
            f"card_create_model_fields_rejected:{','.join(unknown_model)}"
        )
    provider = str(model.get("provider") or "").strip()
    model_key = str(model.get("modelKey") or "").strip()
    access_mode = str(model.get("accessMode") or "").strip()
    if not provider or not model_key or not access_mode:
        raise ApplicationToolError("card_create_model_configuration_required")
    authority = _validate_card_runtime_authority(
        provider=provider,
        access_mode=access_mode,
        supported=runtime_kind == "hermes",
    )
    provider = authority["provider"]
    access_mode = authority["accessMode"]
    raw_subagent_model = args.get("subagentModel")
    if runtime_kind != "hermes" and raw_subagent_model is not None:
        raise ApplicationToolError("card_create_subagent_model_requires_card_runtime")
    subagent_model = (
        _subagent_model_selection(raw_subagent_model)
        if raw_subagent_model is not None
        else dict(_DEFAULT_SUBAGENT_MODEL) if runtime_kind == "hermes"
        else None
    )
    raw_subagent_type = args.get(
        "subagentType", "none" if runtime_kind == "hermes" else None
    )
    if raw_subagent_type is not None and runtime_kind != "hermes":
        raise ApplicationToolError("card_create_subagent_type_requires_card_runtime")
    if raw_subagent_type is not None and raw_subagent_type not in _SUBAGENT_TYPES:
        raise ApplicationToolError("card_create_subagent_type_invalid")
    normalized_selections = _normalized_capability_selections(
        args, _CAPABILITY_LIST_FIELDS,
        operation="card_create", missing_as_empty=True,
    )
    _validate_tool_selections(
        normalized_selections["tools"], operation="card_create"
    )
    if len(normalized_selections["skills"]) != 1:
        raise ApplicationToolError("card_create_skill_exactly_one_required")

    position = args.get("position") or {"x": 0, "y": 0}
    if not isinstance(position, dict) or set(position) - {"x", "y"}:
        raise ApplicationToolError("card_create_position_invalid")
    if not all(
        isinstance(position.get(axis, 0), (int, float))
        and not isinstance(position.get(axis, 0), bool)
        and math.isfinite(float(position.get(axis, 0)))
        for axis in ("x", "y")
    ):
        raise ApplicationToolError("card_create_position_invalid")

    project_id = str(args["projectId"]).strip()
    deck_id = str(args["deckId"]).strip()
    expected_revision = str(args["expectedRevision"]).strip()

    def apply() -> dict[str, Any]:
        deck, current_revision = _load_saved_deck(project_id, deck_id)
        from app.python_models.idd import (
            load_input_data_dictionary,
            template_runtime,
        )

        dictionary = load_input_data_dictionary()
        if template_id not in dictionary["templates"]:
            raise ApplicationToolError("card_create_template_unavailable")
        expected_runtime = template_runtime(dictionary, template_id)
        if any(
            runtime.get(key) != expected_runtime.get(key)
            for key in ("kind", "mode")
        ):
            raise ApplicationToolError("card_create_template_runtime_mismatch")
        if current_revision != expected_revision:
            raise ApplicationToolError("deck_conflict")
        if any(
            str(node.get("title") or "").strip().casefold() == title.casefold()
            for node in deck.get("nodes") or []
        ):
            raise ApplicationToolError("card_title_conflict")

        card_id = f"card_{uuid4().hex[:16]}"
        saved_runtime = {"kind": runtime_kind, "mode": runtime_mode}
        if runtime_kind == "hermes":
            saved_runtime["profile"] = runtime_profile
        runtime_options: dict[str, Any] = {
            "provider": provider,
            "modelKey": model_key,
            "accessMode": access_mode,
            **normalized_selections,
        }
        if reasoning_effort:
            runtime_options["reasoningEffort"] = reasoning_effort
        if subagent_model is not None:
            runtime_options["subagentModel"] = subagent_model
        if raw_subagent_type is not None:
            runtime_options["subagentType"] = raw_subagent_type
        if model.get("providerModelId") is not None:
            runtime_options["providerModelId"] = model["providerModelId"]
        card = {
            "id": card_id,
            "kind": "agent",
            "title": title,
            "role": role,
            **{field: args[field] for field in PERSONA_FIELD_NAMES if field in args},
            **{field: args[field] for field in ("professionalJob", "professionalIcon", "professionalIconEnabled", "stellarColorOverride") if field in args},
            "prompt": prompt,
            "position": {
                "x": float(position.get("x", 0)),
                "y": float(position.get("y", 0)),
            },
            "subtitle": role,
            "templateId": template_id,
            "runtime": saved_runtime,
            "parentGraphId": None,
            "runtimeOptions": runtime_options,
        }
        deck["nodes"] = [*(deck.get("nodes") or []), card]
        if str(caller_card_id or "").strip() == "builder":
            if not any(
                str(node.get("id") or "") == "card_magentic"
                for node in deck.get("nodes") or []
                if isinstance(node, dict)
            ):
                raise ApplicationToolError("builder_magnetic_card_missing")
            deck["edges"] = [*(deck.get("edges") or []), {
                "id": f"edge_{card_id}_magentic",
                "source": "card_magentic",
                "target": card_id,
                "edgeType": "magentic_option",
            }]
        saved = _save_saved_deck(
            project_id, deck_id, deck, expected_revision
        )
        saved_deck = saved.get("deck") if isinstance(saved.get("deck"), dict) else {}
        saved_card = _find_saved_card(saved_deck, card_id)
        saved_revision = str((saved.get("meta") or {}).get("deckRevision") or "")
        if not saved_revision:
            raise ApplicationToolError("card_create_revision_missing")
        return {
            "ok": True,
            "projectId": project_id,
            "deckId": deck_id,
            "cardId": card_id,
            "deckRevision": saved_revision,
            "card": saved_card,
            "wire": next((
                edge for edge in saved_deck.get("edges") or []
                if isinstance(edge, dict)
                and edge.get("id") == f"edge_{card_id}_magentic"
            ), None),
            "created": True,
            "started": False,
        }

    return await asyncio.to_thread(apply)
