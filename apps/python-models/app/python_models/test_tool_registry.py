"""Focused coverage for the deterministic tool registry primitives."""
# Entity: Tool Catalog
# Relationship: This file verifies every operation has one canonical identity, explicit publication and grant metadata, valid schemas, and duplicate-free provider discovery.
import json
from copy import deepcopy

from app.python_models.operation_definition import OperationDefinition
from app.python_models.general_tool_operations import (
    tool_calculator,
    tool_current_datetime,
)
from app.python_models.tool_catalog import (
    ToolCatalogError,
    code_owned_tool_projection,
    materialize_live_tool_catalog,
    operation_catalog_descriptor,
    provider_tool_catalog_descriptor,
    validate_live_tool_catalog,
)
from app.python_models.tool_registry import (
    card_tool_selection_is_eligible,
    graphiti_operation_policy,
    operation_definition,
    operation_definitions,
    python_operation_definitions,
    replace_discovered_external_operations,
)
import pytest


def test_calculator_evaluates_arithmetic():
    assert tool_calculator("2 + 3 * 4") == "14.0"


@pytest.mark.parametrize(
    "expression",
    (
        "True",
        "False + 1",
        "1 / 0",
        "1 +",
        "2 ** 1001",
        "1e308 * 1e308",
        "-(" * 18 + "1" + ")" * 18,
        "+".join("1" for _ in range(70)),
        "1" * 513,
    ),
)
def test_calculator_rejects_non_arithmetic_or_unbounded_work(expression):
    with pytest.raises(ValueError, match="calculator_"):
        tool_calculator(expression)


def test_calculator_schema_publishes_the_expression_byte_bound():
    definition = operation_definition("calculator")
    assert definition is not None
    assert definition.parameters_schema["properties"]["expression"] == {
        "type": "string",
        "minLength": 1,
        "maxLength": 512,
    }


def test_current_datetime_returns_iso_like_string():
    value = tool_current_datetime()
    assert isinstance(value, str) and len(value) >= 10


def test_card_selection_uses_the_live_definition_availability_and_grant_flag():
    assert card_tool_selection_is_eligible("calculator") is True
    assert card_tool_selection_is_eligible("main.context") is False
    context = operation_definition("main.context")
    assert context is not None and context.external_entry is True
    assert card_tool_selection_is_eligible("not_a_real_tool") is False


def test_removed_worldsignals_operations_are_not_published():
    assert not any(item.canonical_id.startswith("worldsignals.")
                   for item in python_operation_definitions())
    assert operation_definition("worldsignals.package") is None


def test_catalog_is_definition_backed_with_no_duplicate_entries():
    catalog = code_owned_tool_projection()
    ids = [item["canonicalId"] for item in catalog]
    assert ids == sorted(set(ids))
    assert "retrieve_knowgraph_context" not in ids
    assert "current_datetime" in ids
    assert "web_search" not in ids


def test_catalog_publishes_one_factual_flat_definition():
    catalog = {
        entry["canonicalId"]: entry for entry in code_owned_tool_projection()
    }
    calculator = catalog["calculator"]
    assert calculator["provider"] == "python_runtime"
    assert calculator["namespace"] == "python"
    assert calculator["providerToolName"] == "calculator"
    assert calculator["publications"] == ["card-profile"]
    assert calculator["available"] is True
    assert calculator["inputSchema"]["type"] == "object"
    assert calculator["outputSchema"]
    assert "contracts" not in calculator
    assert "sourceIds" not in calculator


def test_every_code_owned_publisher_contract_has_complete_effect_metadata():
    required_hints = {
        "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint",
    }
    for item in code_owned_tool_projection():
        assert item["displayName"]
        assert item["description"]
        assert item["inputSchema"]["type"] == "object"
        assert required_hints.issubset(item["annotations"]), item["canonicalId"]
        assert item["annotations"]["readOnlyHint"] is (item["access"] == "read")


def test_retired_run_mag_one_tool_is_absent():
    assert operation_definition("run_mag_one") is None


def test_authenticated_projection_may_remove_only_declared_server_owned_fields():
    definition = operation_definition("canvas.inspect")
    assert definition is not None
    reference = operation_catalog_descriptor(definition)
    assert "projectId" in reference["canonicalInputSchema"]["properties"]
    assert "projectId" not in reference["inputSchema"]["properties"]
    assert reference["serverInjectedArguments"] == ["deckId", "projectId"]

    malformed = deepcopy(reference)
    malformed["inputSchema"]["properties"]["includeCatalog"]["type"] = "string"
    with pytest.raises(ToolCatalogError, match="tool_catalog_schema_projection_mismatch:canvas.inspect"):
        validate_live_tool_catalog([malformed])


def test_manifest_exposes_no_secrets_endpoints_or_db_config():
    catalog = code_owned_tool_projection()
    blob = json.dumps(catalog).lower()
    for forbidden in ["bolt://", "neo4j_uri", "12434", "services/knowgraph", "bearer "]:
        assert forbidden not in blob

    sensitive_keys: list[str] = []

    def collect_sensitive_keys(value, path: str = ""):
        if isinstance(value, dict):
            for key, child in value.items():
                next_path = f"{path}.{key}" if path else key
                if any(term in key.lower() for term in ("password", "secret", "api_key", "apikey", "bearer")):
                    sensitive_keys.append(next_path)
                collect_sensitive_keys(child, next_path)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                collect_sensitive_keys(child, f"{path}[{index}]")

    collect_sensitive_keys(catalog)
    assert sensitive_keys == []


def test_canonical_operation_ids_and_publisher_views_are_unique_and_permitted():
    definitions = operation_definitions()
    ids = [definition.canonical_id for definition in definitions]
    assert len(ids) == len(set(ids))
    by_id = {definition.canonical_id: definition for definition in definitions}
    catalog = code_owned_tool_projection()
    assert len(catalog) == len({item["canonicalId"] for item in catalog})
    for item in catalog:
        definition = by_id[item["canonicalId"]]
        expected_publications = []
        if definition.publishers & {"internal-plugin", "internal-runtime"}:
            expected_publications.append("card-profile")
        if "external-mcp" in definition.publishers:
            expected_publications.append("external-mcp")
        assert item["publications"] == expected_publications
        assert item["provider"] == definition.external_source_id
        assert item["providerToolName"] == definition.canonical_id
        assert item["dispatcherOwner"] == definition.dispatcher_owner
        assert item["canonicalInputSchema"] == {
            **definition.parameters_schema,
            "additionalProperties": definition.parameters_schema.get(
                "additionalProperties", False
            ),
        }


def test_calculator_keeps_one_internal_card_profile_definition():
    definition = operation_definition("calculator")
    assert definition is not None
    assert definition.publishers == frozenset({"internal-plugin"})
    calculator = [
        item for item in code_owned_tool_projection()
        if item["canonicalId"] == "calculator"
    ]
    assert len(calculator) == 1
    assert calculator[0]["provider"] == "python_runtime"
    assert calculator[0]["publications"] == ["card-profile"]


def test_forecast_market_bars_has_one_literal_trading_definition():
    definition = operation_definition("forecast_market_bars")
    assert definition is not None
    assert definition.title == "Forecast market bars"
    assert definition.external_source_id == "python_runtime"
    assert definition.namespace == "trading"
    assert definition.dispatcher_owner == (
        "app.python_models.trading_forecast.forecast_market_bars"
    )
    assert definition.publishers == frozenset({"internal-plugin"})
    assert definition.access == "write"
    assert definition.dispatcher_context_arguments == frozenset({"projectId", "deckId", "_callerCardId"})
    assert definition.grant_eligible is True
    assert definition.server_injected_arguments == frozenset()
    assert definition.parameters_schema == {
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "minLength": 1},
            "timeframe": {
                "type": "string",
                "enum": ["1Min", "5Min", "15Min", "1Hour", "2Hour", "4Hour", "1Day", "1Week"],
            },
            "start": {"type": ["string", "null"]},
            "end": {"type": ["string", "null"]},
            "history_limit": {
                "type": "integer", "minimum": 16, "maximum": 400,
                "description": "Omitted: paper lookbacks 15m=160, 1H=80, 2H=60, 4H=90, 1D=40. Other supported frequencies retain custom 48.",
            },
            "horizon": {
                "type": "integer", "minimum": 1, "maximum": 64,
                "description": "Omitted: paper horizons 15m=32, 1H=12, 2H=12, 4H=18, 1D=12. Weekly remains custom (5), not a paper default.",
            },
            "horizon_mode": {"type": "string", "enum": ["manual", "adaptive"], "default": "manual",
                "description": "Manual uses horizon. Adaptive: 15m and 1H next complete session; 1D one trading week; 1W one calendar month. Native calendar labels; any intervening model steps are retained separately."},
            "garch_returns": {"type": "integer", "minimum": 100, "maximum": 999, "default": 200,
                "description": "Independent count of completed same-timeframe observed returns for GARCH; requires one additional close. Weekly fits weekly returns, not daily variances relabeled weekly."},
            "model_variant": {"type": "string", "enum": ["mini", "small", "base"], "default": "mini"},
            "sample_count": {"type": "integer", "minimum": 1, "maximum": 64,
                             "description": "Omitted: 10 for the five paper price timeframes, otherwise custom 16. Capacity: 64 for mini, 16 for small/base."},
            "seed": {"type": "integer", "minimum": 0, "maximum": 2147483647, "default": 443},
            "temperature": {"type": "number", "exclusiveMinimum": 0, "default": 0.6},
            "top_p": {"type": "number", "exclusiveMinimum": 0, "maximum": 1,
                      "description": "Omitted: 0.90 for the five paper price timeframes; other supported custom frequencies retain 0.75."},
            "top_k": {"type": "integer", "minimum": 0, "default": 0,
                      "description": "0 uses top-p; positive top-k replaces top-p. 1 is greedy and collapses repeated paths."},
            "include_volatility": {"type": "boolean", "default": False,
                "description": "Also fit GARCH(1,1) using garch_returns at the same origin, independently of Kronos history, with a held-out variance comparison and per-step volatility haze centered on the valid-path ensemble mean for display. No cumulative band, calibrated coverage or trading signal."},
            "include_replay": {"type": "boolean", "default": False,
                "description": "Also forecast the latest horizon completed bars from an earlier cutoff using the same model settings, retaining predictions and actuals in this result. Excludes those target observations from both model fits; not a forecast issued in the past."},
        },
        "required": ["symbol", "timeframe"],
        "additionalProperties": False,
    }
    assert definition.annotations == {
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
    }


def test_engraphis_is_internal_while_cbm_comes_only_from_live_discovery():
    code_owned_names = [
        item["canonicalId"] for item in code_owned_tool_projection()
    ]
    assert code_owned_names.count("engraphis_recall_context") == 1
    assert code_owned_names.count("engraphis_get_memory") == 1
    assert operation_definition("cbm.unfamiliar_current_tool") is None
    assert operation_definition("graphiti.search_nodes") is None
    assert graphiti_operation_policy("graphiti.search_nodes")["access"] == "read"
    assert "cbm.search_graph" not in code_owned_names
    assert "graphiti.search_nodes" not in code_owned_names
    update_memory = next(
        item for item in code_owned_tool_projection()
        if item["canonicalId"] == "engraphis_update_memory"
    )
    assert update_memory["grantEligible"] is True
    assert update_memory["grantProfiles"] == ["thinkgraph"]

    definition = OperationDefinition(
        canonical_id="cbm.unfamiliar_current_tool",
        description="A tool discovered from the current official CBM server.",
        parameters_schema={"type": "object", "properties": {}},
        handler=lambda **_arguments: None,
        available=True,
        publishers=frozenset({"external-mcp"}),
        access="write",
        namespace="cbm",
        grant_eligible=True,
        external_source_id="cbm",
    )
    try:
        replace_discovered_external_operations("cbm", [definition])
        discovered = operation_definition("cbm.unfamiliar_current_tool")
        assert discovered is definition
        assert discovered.publishers == frozenset({"external-mcp"})
        assert discovered.external_source_id == "cbm"
    finally:
        replace_discovered_external_operations("cbm", [])


def test_discovered_publisher_contracts_never_mutate_canonical_definitions(monkeypatch):
    definitions = operation_definitions()
    before = tuple(
        (item.canonical_id, item.publishers, id(item.handler)) for item in definitions
    )
    provider = {
        "name": "cbm.search_graph",
        "providerToolName": "search_graph",
        "sourceId": "cbm",
        "namespace": "cbm",
        "connectionKind": "external-mcp",
        "publication": "external-mcp",
        "description": "CBM search.",
        "title": "Search repository structure",
        "access": "read",
        "available": True,
        "grantEligible": True,
        "grantProfiles": [],
        "inputSchema": {"type": "object", "properties": {}},
        "canonicalInputSchema": {"type": "object", "properties": {}},
        "serverInjectedArguments": [],
        "dispatcherContextArguments": [],
        "dispatcherOwner": "app.mcp_provider_operations.call_cbm_operation",
        "authenticatedProjection": True,
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    }
    catalog = materialize_live_tool_catalog([provider])
    projected = next(
        item for item in catalog if item["canonicalId"] == "cbm.search_graph"
    )
    assert projected["provider"] == "cbm"
    assert projected["providerToolName"] == "search_graph"
    assert projected["dispatcherOwner"] == (
        "app.mcp_provider_operations.call_cbm_operation"
    )
    after = tuple(
        (item.canonical_id, item.publishers, id(item.handler))
        for item in operation_definitions()
    )
    assert after == before

    from app.python_models import idd

    monkeypatch.setattr(
        idd,
        "load_input_data_dictionary",
        lambda: (_ for _ in ()).throw(AssertionError("runtime_loaded_idd")),
    )
    assert materialize_live_tool_catalog([])


def test_combined_publisher_contracts_have_no_duplicate_discovery_tuple():
    provider = {
        "name": "cbm.search_graph",
        "providerToolName": "search_graph",
        "sourceId": "cbm",
        "namespace": "cbm",
        "connectionKind": "external-mcp",
        "publication": "external-mcp",
        "description": "CBM search.",
        "title": "Search repository structure",
        "access": "read",
        "available": True,
        "grantEligible": True,
        "grantProfiles": [],
        "inputSchema": {"type": "object", "properties": {}},
        "canonicalInputSchema": {"type": "object", "properties": {}},
        "serverInjectedArguments": [],
        "dispatcherContextArguments": [],
        "dispatcherOwner": "app.mcp_provider_operations.call_cbm_operation",
        "authenticatedProjection": True,
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    }
    references = materialize_live_tool_catalog([provider])
    tuples = [
        (item["canonicalId"], item["provider"], item["providerToolName"])
        for item in references
    ]
    assert len(tuples) == len(set(tuples))

    with pytest.raises(ToolCatalogError, match="tool_catalog_duplicate_id"):
        validate_live_tool_catalog([
            provider_tool_catalog_descriptor(provider),
            provider_tool_catalog_descriptor(provider),
        ])
