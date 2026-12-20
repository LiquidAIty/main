# Authentication

Verifies users, sessions and service identities, then checks access to projects, Cards and operations.

## Source

- [`apps/backend/src/auth/externalIdentityGrantStore.ts`](../../apps/backend/src/auth/externalIdentityGrantStore.ts)

  Resolves one verified OAuth issuer-and-subject identity to an existing LiquidAIty user without storing the caller's token.

- [`apps/backend/src/auth/sessionStore.ts`](../../apps/backend/src/auth/sessionStore.ts)

  Creates, resolves, expires, and removes owner sessions and applies the bounded secure session cookie lifecycle.

- [`apps/backend/src/auth/userService.ts`](../../apps/backend/src/auth/userService.ts)

  Creates and verifies users with bounded bcrypt work and preserves the single local-development owner identity.

## Associated tests

- [`apps/backend/src/auth/sessionStore.spec.ts`](../../apps/backend/src/auth/sessionStore.spec.ts)
- [`apps/backend/src/auth/userService.spec.ts`](../../apps/backend/src/auth/userService.spec.ts)
- [`apps/backend/src/middleware/auth.spec.ts`](../../apps/backend/src/middleware/auth.spec.ts)

## Additional implementation files

- [`apps/backend/src/middleware/auth.ts`](../../apps/backend/src/middleware/auth.ts)
- [`apps/backend/src/routes/auth.routes.ts`](../../apps/backend/src/routes/auth.routes.ts)
- [`apps/backend/src/routes/codeGraphRead.routes.ts`](../../apps/backend/src/routes/codeGraphRead.routes.ts)
- [`apps/backend/src/routes/decks.routes.ts`](../../apps/backend/src/routes/decks.routes.ts)
- [`apps/backend/src/routes/knowGraphRead.routes.ts`](../../apps/backend/src/routes/knowGraphRead.routes.ts)
- [`apps/backend/src/routes/knowGraphWrite.routes.ts`](../../apps/backend/src/routes/knowGraphWrite.routes.ts)
- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)
- [`apps/backend/src/routes/projectAccess.ts`](../../apps/backend/src/routes/projectAccess.ts)
- [`apps/backend/src/routes/projects.routes.ts`](../../apps/backend/src/routes/projects.routes.ts)
- [`apps/backend/src/routes/thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts)
- [`apps/backend/src/security/requestAccess.ts`](../../apps/backend/src/security/requestAccess.ts)
- [`apps/backend/src/services/database.ts`](../../apps/backend/src/services/database.ts)
- [`apps/backend/src/services/mcp/internalMcpAuth.ts`](../../apps/backend/src/services/mcp/internalMcpAuth.ts)
- [`apps/backend/src/services/projectStore.ts`](../../apps/backend/src/services/projectStore.ts)
- [`apps/python-models/app/card_domain_routes.py`](../../apps/python-models/app/card_domain_routes.py)
- [`apps/python-models/app/graph_routes.py`](../../apps/python-models/app/graph_routes.py)
- [`apps/python-models/app/mcp_auth.py`](../../apps/python-models/app/mcp_auth.py)
- [`apps/python-models/app/mcp_catalog_projection.py`](../../apps/python-models/app/mcp_catalog_projection.py)
- [`apps/python-models/app/mcp_request_dispatch.py`](../../apps/python-models/app/mcp_request_dispatch.py)
- [`apps/python-models/app/mcp_transport.py`](../../apps/python-models/app/mcp_transport.py)
- [`apps/python-models/app/python_models/agentgraph_observations.py`](../../apps/python-models/app/python_models/agentgraph_observations.py)
- [`apps/python-models/app/python_models/graph_read_client.py`](../../apps/python-models/app/python_models/graph_read_client.py)
- [`apps/python-models/app/team_operations.py`](../../apps/python-models/app/team_operations.py)
- [`client/src/features/agentbuilder/project/AgentBuilderProjectDrawer.tsx`](../../client/src/features/agentbuilder/project/AgentBuilderProjectDrawer.tsx)
- [`client/src/lib/workspaceSession.ts`](../../client/src/lib/workspaceSession.ts)
- [`client/src/pages/login.tsx`](../../client/src/pages/login.tsx)
- [`client/src/pages/signup.tsx`](../../client/src/pages/signup.tsx)

## Related Entities

- [Credentials](account-credentials.md) shares [`sessionStore.ts`](../../apps/backend/src/auth/sessionStore.ts).
- [Projects](projects.md) shares [`externalIdentityGrantStore.ts`](../../apps/backend/src/auth/externalIdentityGrantStore.ts).
- [MCP Host](mcp-host.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [Tool Catalog](tool-catalog.md) shares [`card_domain_routes.py`](../../apps/python-models/app/card_domain_routes.py).
