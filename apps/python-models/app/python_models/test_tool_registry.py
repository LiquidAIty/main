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


def test_calculator_flat_session_windows_and_descriptive_errors():
    from app.application_tool_error import ApplicationToolError
    from app.python_models.general_tool_operations import general_tool_operation_definitions
    calculate = next(item.handler for item in general_tool_operation_definitions() if item.canonical_id=="calculator")
    assert float(calculate("(" + "+".join(f"{n}*100" for n in range(1,21)) + ")/20")) == 1050
    assert float(calculate("400/((" + "+".join(["200"]*19) + ")/19)")) == 2
    assert float(calculate("7-1-2+3-4")) == 3
    with pytest.raises(ApplicationToolError, match="^calculator_unsupported_expression$"):
        calculate("sum(1, 2)")
    with pytest.raises(ApplicationToolError, match="^calculator_expression_invalid$"):
        calculate("1/0")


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


def test_dataframe_calculator_uses_prior_volume_and_previous_close():
    from app.application_tool_error import ApplicationToolError
    from app.python_models.general_tool_operations import _calculator_request
    rows = [dict(timestamp=f"2026-01-{day:02}", high=11, low=9, close=10, volume=100) for day in range(1,22)]
    rows[-1].update(high=15,low=13,close=14,volume=200)
    result = json.loads(_calculator_request(bars=rows))
    assert result["relativeVolume"] == 2
    assert result["meanDollarVolume20"] == 1090
    assert result["atr14"] == pytest.approx((2*13+5)/14)
    assert result["atrPercent"] == pytest.approx(100*result["atr14"]/14)
    for invalid in (rows[:20], rows[::-1], rows+[rows[-1]]):
        with pytest.raises(ApplicationToolError):
            _calculator_request(bars=invalid)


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


def test_trading_tools_publish_separate_forecast_and_research_actions():
    from app.python_models.forecast_components import (
        ACTIVE_DAILY_MODELS, COMPONENTS, INTRADAY_ONLY_MODELS, OPTIONS_MODELS,
        active_forecast_model, current_forecast_grants, forecast_tool_id,
    )

    assert operation_definition('forecast_market_bars') is None
    assert operation_definition('trading.forecast_relative_basket') is None
    ids = (*current_forecast_grants(), 'backtest_market_bars',
           'trading.refresh_forecast', 'trading.review_position', 'trading.technical_setup',
           'trading.discover_stocks', 'trading.pick_stocks')
    definitions = {identity: operation_definition(identity) for identity in ids}
    assert len({item.handler for item in definitions.values()}) == len(ids)
    for identity, item in definitions.items():
        assert item.external_source_id == 'python_runtime' and item.namespace == 'trading'
        assert item.publishers == frozenset({'internal-plugin'})
        assert item.grant_eligible
        if identity not in {'trading.discover_stocks', 'trading.pick_stocks'}:
            assert len(item.grant_profiles) == 1
        assert item.dispatcher_context_arguments == frozenset({'projectId', 'deckId', '_callerCardId'})
        assert item.parameters_schema['additionalProperties'] is False
        assert {'operation', 'component', 'mode'}.isdisjoint(item.parameters_schema['properties'])

    for tool in current_forecast_grants():
        expected = [key for key in COMPONENTS if forecast_tool_id(key, intraday=True) == tool]
        schema = definitions[tool].parameters_schema
        assert expected
        if len(expected) > 1:
            assert schema['properties']['model']['enum'] == expected
        else:
            assert 'model' not in schema['properties']
        assert 'offset' not in schema['properties']
        assert definitions[tool].grant_profiles == frozenset({'quant-analyst'})
        assert 'backtest_market_bars' in definitions[tool].description
    assert set(definitions['backtest_market_bars'].parameters_schema['properties']['model']['enum']) == (
        ACTIVE_DAILY_MODELS | OPTIONS_MODELS | INTRADAY_ONLY_MODELS
    )
    for key in INTRADAY_ONLY_MODELS:
        assert forecast_tool_id(key) is None and not active_forecast_model(key, options=True)
        assert forecast_tool_id(key, intraday=True) in current_forecast_grants()
        assert active_forecast_model(key, intraday=True)
    refresh_schema = definitions['trading.refresh_forecast'].parameters_schema
    assert refresh_schema['required'] == ['configurationId']
    assert {'executionId','qualificationRunId','configurationId'} == set(refresh_schema['properties'])
    assert definitions['trading.refresh_forecast'].grant_profiles == frozenset({'trading'})
    assert definitions['trading.discover_stocks'].access == 'read'
    assert definitions['trading.discover_stocks'].grant_profiles == frozenset({'bear', 'signal-analyst'})
    assert definitions['trading.pick_stocks'].grant_profiles == frozenset({'bear', 'signal-analyst'})
    assert definitions['trading.discover_stocks'].parameters_schema['required'] == ['benchmark']
    assert definitions['trading.pick_stocks'].parameters_schema['required'] == ['benchmark', 'candidates']


@pytest.mark.parametrize(('result', 'scored'), [
    ({'status': 'complete', 'metrics': {'value': 0}}, 1),
    ({'status': 'complete', 'metrics': {'value': None}}, 0),
    ({'status': 'ERROR'}, 0),
])
def test_forecast_backtest_reports_only_the_requested_window(monkeypatch, result, scored):
    import asyncio
    from unittest.mock import AsyncMock
    from app.python_models import trading_tool_operations as trading

    run = AsyncMock(return_value=result)
    monkeypatch.setattr(trading, '_model_result', run)
    output = asyncio.run(trading.trading_backtest_model_tool('ridge.return', offset=3, symbol='RKLB'))
    run.assert_awaited_once_with('backtest_market_bars', component='ridge.return', operation='backtest', offset=3, symbol='RKLB')
    assert output['status'] == result['status']
    assert output['coverage'] == {'model': 'ridge.return', 'offset': 3, 'windowsRequested': 1, 'windowsScored': scored}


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
