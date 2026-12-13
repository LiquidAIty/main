"""Ordered catalog composition for application-owned operations."""

# Entity: Tool Catalog
# Relationship: This file composes feature-owned operation definitions into the one ordered code-owned catalog consumed by registration and publication.
# Entity: Building Modeling
# Relationship: This file loads the domain-owned NRGsim operation definitions into that canonical catalog without creating another provider or runtime.

from __future__ import annotations

import importlib.util
from pathlib import Path

from app.agent_canvas_card_operations import (
    agentgraph_operation_definitions,
    canvas_card_operation_definitions,
)
from app.main_worldview_operations import main_worldview_operation_definitions
from app.team_operations import team_operations
from app.creative_canvas_operations import creative_canvas_operation_definitions
from app.python_models.operation_definition import OperationDefinition

_modeling_path = Path(__file__).resolve().parents[3] / 'agent-products/nrgsim/services/modeling_tools.py'
_modeling_spec = importlib.util.spec_from_file_location('building_model_tools', _modeling_path)
_modeling_tools = importlib.util.module_from_spec(_modeling_spec)
_modeling_spec.loader.exec_module(_modeling_tools)


def application_operation_definitions() -> list[OperationDefinition]:
    from app.mcp_graphiti_provider import entity_maintenance_definition
    external = frozenset({"internal-plugin", "external-mcp"})
    internal = frozenset({"internal-plugin"})
    return [
        entity_maintenance_definition(),
        *main_worldview_operation_definitions(external, internal),
        *team_operations(),
        *agentgraph_operation_definitions(external),
        *canvas_card_operation_definitions(external),
        *creative_canvas_operation_definitions(external),
        *_modeling_tools.operation_definitions(external),
    ]
