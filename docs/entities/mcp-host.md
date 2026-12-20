# MCP Host

Publishes authorized tools and resources with authenticated transport, discovery and dispatch.

## Source

- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)

  Exposes process-secret-only context and Card-editor projections to the supervised MCP host without creating a public arbitrary-Card API.

- [`apps/backend/src/services/mcp/internalMcpAuth.ts`](../../apps/backend/src/services/mcp/internalMcpAuth.ts)

  Restricts backend-to-MCP transport to the canonical loopback endpoint and signs catalog-reader or shared Project-stack principals.

- [`apps/backend/src/services/mcp/toolCatalogMcpClient.ts`](../../apps/backend/src/services/mcp/toolCatalogMcpClient.ts)

  Owns the backend's lazy authenticated Streamable HTTP client and catalog-readiness probe for the supervised MCP host.

## Associated tests

- [`apps/backend/src/services/mcp/internalMcpAuth.spec.ts`](../../apps/backend/src/services/mcp/internalMcpAuth.spec.ts)
- [`apps/backend/src/services/mcp/toolCatalogMcpClient.spec.ts`](../../apps/backend/src/services/mcp/toolCatalogMcpClient.spec.ts)
- [`apps/backend/src/services/mcp/toolCatalogMcpClient.unit.spec.ts`](../../apps/backend/src/services/mcp/toolCatalogMcpClient.unit.spec.ts)

## Additional implementation files

- [`apps/python-models/app/backend_operation_transport.py`](../../apps/python-models/app/backend_operation_transport.py)
- [`apps/python-models/app/mcp_auth.py`](../../apps/python-models/app/mcp_auth.py)
- [`apps/python-models/app/mcp_catalog_projection.py`](../../apps/python-models/app/mcp_catalog_projection.py)
- [`apps/python-models/app/mcp_catalog_runtime.py`](../../apps/python-models/app/mcp_catalog_runtime.py)
- [`apps/python-models/app/mcp_cbm_provider.py`](../../apps/python-models/app/mcp_cbm_provider.py)
- [`apps/python-models/app/mcp_graphiti_provider.py`](../../apps/python-models/app/mcp_graphiti_provider.py)
- [`apps/python-models/app/mcp_host.py`](../../apps/python-models/app/mcp_host.py)
- [`apps/python-models/app/mcp_observability.py`](../../apps/python-models/app/mcp_observability.py)
- [`apps/python-models/app/mcp_provider_operations.py`](../../apps/python-models/app/mcp_provider_operations.py)
- [`apps/python-models/app/mcp_request_dispatch.py`](../../apps/python-models/app/mcp_request_dispatch.py)
- [`apps/python-models/app/mcp_transport.py`](../../apps/python-models/app/mcp_transport.py)
- [`apps/python-models/app/python_models/graph_read_client.py`](../../apps/python-models/app/python_models/graph_read_client.py)
- [`apps/python-models/app/python_models/tool_registry.py`](../../apps/python-models/app/python_models/tool_registry.py)

## Related Entities

- [Tool Catalog](tool-catalog.md) shares [`toolCatalogMcpClient.ts`](../../apps/backend/src/services/mcp/toolCatalogMcpClient.ts).
- [Authentication](authentication.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [Credentials](account-credentials.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [CodeGraph](codegraph.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
