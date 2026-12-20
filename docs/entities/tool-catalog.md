# Tool Catalog

Defines available agent operations and validates tool selections against permissions and schemas.

## Source

- [`apps/backend/src/cards/toolCatalogProjection.ts`](../../apps/backend/src/cards/toolCatalogProjection.ts)

  Indexes immutable live tool definitions and resolves searches, saved selections, profile grants, and executable Card Script tools without inferring metadata.

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Selects the source-default tool, skill, and toolset grants stored on each seeded Card.

- [`apps/backend/src/routes/builderIdd.routes.ts`](../../apps/backend/src/routes/builderIdd.routes.ts)

  Loads, indexes, searches, and filters the live tool catalog against the exact saved Card profile and selections.

## Associated tests

- [`apps/backend/src/cards/toolCatalogProjection.spec.ts`](../../apps/backend/src/cards/toolCatalogProjection.spec.ts)
- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/backend/src/services/mcp/toolCatalogMcpClient.spec.ts`](../../apps/backend/src/services/mcp/toolCatalogMcpClient.spec.ts)

## Additional implementation files

- [`apps/backend/src/services/mcp/toolCatalogMcpClient.ts`](../../apps/backend/src/services/mcp/toolCatalogMcpClient.ts)
- [`apps/python-models/app/agent_canvas_card_operations.py`](../../apps/python-models/app/agent_canvas_card_operations.py)
- [`apps/python-models/app/application_operation_catalog.py`](../../apps/python-models/app/application_operation_catalog.py)
- [`apps/python-models/app/application_operation_handlers.py`](../../apps/python-models/app/application_operation_handlers.py)
- [`apps/python-models/app/application_tool_error.py`](../../apps/python-models/app/application_tool_error.py)
- [`apps/python-models/app/card_domain_routes.py`](../../apps/python-models/app/card_domain_routes.py)
- [`apps/python-models/app/mcp_auth.py`](../../apps/python-models/app/mcp_auth.py)
- [`apps/python-models/app/mcp_catalog_projection.py`](../../apps/python-models/app/mcp_catalog_projection.py)
- [`apps/python-models/app/mcp_catalog_runtime.py`](../../apps/python-models/app/mcp_catalog_runtime.py)
- [`apps/python-models/app/mcp_graphiti_provider.py`](../../apps/python-models/app/mcp_graphiti_provider.py)
- [`apps/python-models/app/mcp_host.py`](../../apps/python-models/app/mcp_host.py)
- [`apps/python-models/app/mcp_observability.py`](../../apps/python-models/app/mcp_observability.py)
- [`apps/python-models/app/mcp_provider_operations.py`](../../apps/python-models/app/mcp_provider_operations.py)
- [`apps/python-models/app/mcp_request_dispatch.py`](../../apps/python-models/app/mcp_request_dispatch.py)
- [`apps/python-models/app/mcp_transport.py`](../../apps/python-models/app/mcp_transport.py)
- [`apps/python-models/app/python_models/agentgraph_record_operations.py`](../../apps/python-models/app/python_models/agentgraph_record_operations.py)
- [`apps/python-models/app/python_models/agentgraph_topology.py`](../../apps/python-models/app/python_models/agentgraph_topology.py)
- [`apps/python-models/app/python_models/card_configuration_contracts.py`](../../apps/python-models/app/python_models/card_configuration_contracts.py)
- [`apps/python-models/app/python_models/codegraph_reference_reads.py`](../../apps/python-models/app/python_models/codegraph_reference_reads.py)
- [`apps/python-models/app/python_models/document_tool_operations.py`](../../apps/python-models/app/python_models/document_tool_operations.py)
- [`apps/python-models/app/python_models/engraphis_operations.py`](../../apps/python-models/app/python_models/engraphis_operations.py)
- [`apps/python-models/app/python_models/general_tool_operations.py`](../../apps/python-models/app/python_models/general_tool_operations.py)
- [`apps/python-models/app/python_models/graph_read_client.py`](../../apps/python-models/app/python_models/graph_read_client.py)
- [`apps/python-models/app/python_models/idd.py`](../../apps/python-models/app/python_models/idd.py)
- [`apps/python-models/app/python_models/market_sec_tool_operations.py`](../../apps/python-models/app/python_models/market_sec_tool_operations.py)
- [`apps/python-models/app/python_models/operation_definition.py`](../../apps/python-models/app/python_models/operation_definition.py)
- [`apps/python-models/app/python_models/saved_card_contract.py`](../../apps/python-models/app/python_models/saved_card_contract.py)
- [`apps/python-models/app/python_models/saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py)
- [`apps/python-models/app/python_models/tool_catalog.py`](../../apps/python-models/app/python_models/tool_catalog.py)
- [`apps/python-models/app/python_models/tool_registry.py`](../../apps/python-models/app/python_models/tool_registry.py)
- [`apps/python-models/app/saved_card_create.py`](../../apps/python-models/app/saved_card_create.py)
- [`apps/python-models/app/saved_card_operation_schema.py`](../../apps/python-models/app/saved_card_operation_schema.py)
- [`apps/python-models/app/saved_card_operation_validation.py`](../../apps/python-models/app/saved_card_operation_validation.py)
- [`apps/python-models/app/saved_card_update.py`](../../apps/python-models/app/saved_card_update.py)
- [`client/src/components/CardEditor.tsx`](../../client/src/components/CardEditor.tsx)

## Related Entities

- [MCP Host](mcp-host.md) shares [`toolCatalogMcpClient.ts`](../../apps/backend/src/services/mcp/toolCatalogMcpClient.ts).
- [Saved Cards](saved-cards.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Card Profiles](card-profiles.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Card Scripts](card-scripts.md) shares [`builderIdd.routes.ts`](../../apps/backend/src/routes/builderIdd.routes.ts).
