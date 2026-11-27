"""Exact public schemas for saved Card create and configuration operations."""
# Entity: Saved Cards
# Relationship: This file defines the exact public schemas for creating a saved Card or updating one expected revision without accepting undeclared configuration fields.
# Entity: Card Profiles
# Relationship: This file exposes the bounded saved provider, model, profile, subagent, reasoning, skill, toolset, and MCP-selection fields accepted by Card operations.
# Entity: Tool Catalog
# Relationship: This file constrains public Card capability selections to explicit string-list fields that the canonical catalog validation later checks.
# Entity: Card Scripts
# Relationship: This file permits the saved Script object only within an exact-revision Card configuration update.

from __future__ import annotations

from typing import Any

from app.application_tool_error import ApplicationToolError
from app.saved_card_operation_validation import (
    _CAPABILITY_LIST_FIELDS,
    _REASONING_EFFORTS,
    _SUBAGENT_MODEL_FIELDS,
    _SUBAGENT_TYPES,
)
from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def personality_templates():
    return json.loads((Path(__file__).with_name("personality_templates.json")).read_text(encoding="utf-8"))


_CARD_CREATE_RUNTIME_KEYS = {"kind", "mode", "profile"}
_UPDATABLE_TOP_FIELDS = {"prompt", "title", "professionalJob", "professionalIcon", "professionalIconEnabled", "stellarColorOverride"}
PERSONA_FIELD_NAMES = frozenset({"personaEnabled", "personaMode", "personaTemplate", "personaText"})


def saved_card_operation_schema(name: str) -> dict[str, Any]:
    """Return the exact public schema for one saved-Card operation."""

    text = {"type": "string", "minLength": 1}
    names = {"type": "array", "items": text}
    identity = {key: text for key in ("projectId", "deckId")}
    persona = {
        "personaEnabled": {"type": "boolean"},
        "personaMode": {"type": "string", "enum": ["default", "custom"]},
        "personaTemplate": {"type": "string", "enum": list(personality_templates())},
        "personaText": {"type": "string", "maxLength": 8000},
    }
    model = {
        "type": "object",
        "additionalProperties": False,
        "properties": {key: text for key in sorted(_SUBAGENT_MODEL_FIELDS)},
        "required": sorted(_SUBAGENT_MODEL_FIELDS),
    }
    subagent = {
        **model,
        "properties": {key: text for key in sorted(_SUBAGENT_MODEL_FIELDS)},
    }
    if name == "card.create":
        properties = {
            **identity,
            **persona,
            "professionalJob": {"type": "string", "maxLength": 120},
            "professionalIconEnabled": {"type": "boolean"},
            "professionalIcon": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
            "stellarColorOverride": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
            **{
                key: text
                for key in (
                    "expectedRevision", "templateId", "title", "role", "prompt",
                )
            },
            "runtime": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    key: text for key in sorted(_CARD_CREATE_RUNTIME_KEYS)
                },
                "required": ["kind", "mode", "profile"],
            },
            "model": model,
            "subagentType": {"type": "string", "enum": sorted(_SUBAGENT_TYPES)},
            "subagentModel": subagent,
            "reasoningEffort": {
                "type": "string", "enum": sorted(_REASONING_EFFORTS),
            },
            **{key: names for key in sorted(_CAPABILITY_LIST_FIELDS)},
            "position": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    key: {"type": "number"} for key in ("x", "y")
                },
            },
        }
        required = [
            "projectId", "deckId", "expectedRevision", "templateId", "title",
            "role", "prompt", "runtime", "model",
        ]
    elif name == "card.update_configuration":
        fields = {
            **{key: {"type": "string"} for key in sorted(_UPDATABLE_TOP_FIELDS)},
            **persona,
            "professionalJob": {"type": "string", "maxLength": 120},
            "professionalIconEnabled": {"type": "boolean"},
            "professionalIcon": {"type": "string", "pattern": "^([a-z][a-z0-9-]{0,31})?$"},
            "stellarColorOverride": {"type": "string", "pattern": "^(#[0-9a-fA-F]{6})?$"},
            **{key: names for key in sorted(_CAPABILITY_LIST_FIELDS)},
            **{
                key: text
                for key in ("accessMode", "modelKey", "provider", "providerModelId")
            },
            "subagentModel": subagent,
            "subagentType": {"type": "string", "enum": sorted(_SUBAGENT_TYPES)},
            "reasoningEffort": {
                "type": "string", "enum": sorted(_REASONING_EFFORTS),
            },
            "configuration": {"type": "object"},
            "script": {"type": "object"},
        }
        properties = {
            **identity,
            "cardId": text,
            "expectedRevision": text,
            "expectedCardRevisionId": text,
            "updates": {
                "type": "object",
                "properties": fields,
                "minProperties": 1,
                "additionalProperties": False,
            },
        }
        required = [
            "projectId", "deckId", "cardId", "expectedRevision",
            "expectedCardRevisionId", "updates",
        ]
    else:
        raise ApplicationToolError("saved_card_operation_unknown")
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }
