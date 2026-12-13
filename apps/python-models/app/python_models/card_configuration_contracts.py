"""Typed saved-Card runtime and model configuration contracts."""
# Entity: Saved Cards
# Relationship: This file defines the strict saved Card configuration shapes shared by editing, validation, persistence, and execution.
# Entity: Card Profiles
# Relationship: This file defines stable Card runtime mode, profile, provider, model, subagent model, and reasoning selections.
# Entity: Agent Messaging
# Relationship: This file defines the saved orchestrator switch that permits outbound orange Card messaging when topology also authorizes it.
# Entity: Tool Catalog
# Relationship: This file defines the exact saved tool identity list used as the Card's grant ceiling.
# Entity: Retired Runtime Fields
# Relationship: This file rejects removed automatic model and tool selectors instead of silently accepting a second runtime policy.

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints


RequiredRuntimeString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]


class CardRuntime(BaseModel):
    kind: Literal["hermes"]
    mode: Literal["main", "delegate", "magentic_one"]
    profile: RequiredRuntimeString


class ModelOption(BaseModel):
    """Configured model transport supplied by the model catalog owner."""

    model_config = ConfigDict(extra="forbid", strict=True)
    provider: RequiredRuntimeString
    key: RequiredRuntimeString
    label: RequiredRuntimeString
    providerModelId: RequiredRuntimeString
    default: bool = False


class CardSubagentModel(BaseModel):
    """One saved model selection shared by Card editing and execution."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        str_strip_whitespace=True,
    )
    provider: str = Field(min_length=1, max_length=256)
    accessMode: Literal["chatgpt-account", "openai-api", "openrouter-api", "nous-portal"]
    modelKey: str = Field(min_length=1, max_length=256)
    providerModelId: str = Field(min_length=1, max_length=256)


CardSubagentType = Literal["none", "leaf", "recursive"]


class CardConfiguration(BaseModel):
    """Executable field shapes referenced by the Card dictionary."""

    model_config = ConfigDict(extra="forbid")

    runtimeKind: str
    runtimeMode: str
    runtimeProfile: str = ""
    subagentType: CardSubagentType = "none"
    provider: str = ""
    accessMode: Literal["chatgpt-account", "openai-api", "openrouter-api", "nous-portal"]
    modelKey: str = ""
    orchestrator: bool = False
    tools: list[str] = Field(default_factory=list)
    subagentModel: CardSubagentModel | None = None
    reasoningEffort: Literal["low", "medium", "high", "xhigh", "max", "ultra"] | None = None
