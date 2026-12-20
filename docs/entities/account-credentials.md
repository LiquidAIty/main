# Credentials

Handles session tokens, internal service credentials and provider keys.

## OpenAI Card credentials

The [backend environment loader](../../apps/backend/src/config/env.ts) reads the application’s explicit `OPENAI_API_KEY` or `OPENAI_API_KEY_FILE` from `apps/backend/.env`. A relative file reference resolves from that directory. Leave both unset or blank for My Account on an authorized local development installation. A shell variable alone cannot opt a Card into API access.

After changing the application credential, restart the backend and [Hermes Webapp](hermes-webapp-integration.md), then confirm the appropriate model in [Card Profiles](card-profiles.md). An invalid configured key must be corrected or removed before switching access. Keep keys out of source and documentation.

## Source

- [`apps/backend/src/auth/sessionStore.ts`](../../apps/backend/src/auth/sessionStore.ts)

  Persists only a digest of each session bearer token and never returns the stored digest as the browser credential.

- [`apps/backend/src/auth/userService.ts`](../../apps/backend/src/auth/userService.ts)

  Hashes passwords, upgrades weak hashes, performs a timing-resistant absent-user check, and excludes password fields from returned user records.

- [`apps/backend/src/config/env.ts`](../../apps/backend/src/config/env.ts)

  Resolves supported file-backed secrets while preserving process-injected values and keeping secret contents out of configuration errors.

## Associated tests

- [`apps/backend/src/auth/sessionStore.spec.ts`](../../apps/backend/src/auth/sessionStore.spec.ts)
- [`apps/backend/src/auth/userService.spec.ts`](../../apps/backend/src/auth/userService.spec.ts)
- [`apps/backend/src/config/env.spec.ts`](../../apps/backend/src/config/env.spec.ts)

## Additional implementation files

- [`apps/backend/src/routes/auth.routes.ts`](../../apps/backend/src/routes/auth.routes.ts)
- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)
- [`apps/backend/src/security/requestAccess.ts`](../../apps/backend/src/security/requestAccess.ts)
- [`apps/backend/src/services/mcp/internalMcpAuth.ts`](../../apps/backend/src/services/mcp/internalMcpAuth.ts)
- [`apps/backend/src/services/mcp/toolCatalogMcpClient.ts`](../../apps/backend/src/services/mcp/toolCatalogMcpClient.ts)
- [`apps/python-models/app/backend_operation_transport.py`](../../apps/python-models/app/backend_operation_transport.py)
- [`apps/python-models/app/mcp_graphiti_provider.py`](../../apps/python-models/app/mcp_graphiti_provider.py)
- [`apps/python-models/app/python_models/alpaca_market_data.py`](../../apps/python-models/app/python_models/alpaca_market_data.py)
- [`apps/python-models/app/python_models/graph_read_client.py`](../../apps/python-models/app/python_models/graph_read_client.py)
- [`apps/python-models/app/python_models/knowgraph_jev.py`](../../apps/python-models/app/python_models/knowgraph_jev.py)
- [`apps/python-models/app/python_models/provider_config.py`](../../apps/python-models/app/python_models/provider_config.py)
- [`apps/python-models/app/python_models/sec_filing_signals.py`](../../apps/python-models/app/python_models/sec_filing_signals.py)
- [`apps/python-models/app/python_models/thinkgraph_relationship_classification.py`](../../apps/python-models/app/python_models/thinkgraph_relationship_classification.py)
- [`client/src/features/hermes/hermesProfileClient.ts`](../../client/src/features/hermes/hermesProfileClient.ts)
- [`client/src/pages/login.tsx`](../../client/src/pages/login.tsx)
- [`client/src/pages/signup.tsx`](../../client/src/pages/signup.tsx)
- [`services/knowgraph/graphiti_runtime.py`](../../services/knowgraph/graphiti_runtime.py)
- [`services/knowgraph/runtime_config.py`](../../services/knowgraph/runtime_config.py)

## Related Entities

- [Authentication](authentication.md) shares [`sessionStore.ts`](../../apps/backend/src/auth/sessionStore.ts).
- [MCP Host](mcp-host.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [KnowGraph](knowgraph.md) shares [`mcp_graphiti_provider.py`](../../apps/python-models/app/mcp_graphiti_provider.py).
- [Market Data](market-data.md) shares [`alpaca_market_data.py`](../../apps/python-models/app/python_models/alpaca_market_data.py).
