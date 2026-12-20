# MCP Host

Publishes authorized tools and resources with authenticated transport, discovery and dispatch.

## Shared ChatGPT connection

The existing authenticated `/mcp` endpoint is the only public tool interface. Keep the configured Auth0 issuer, client and audience. Never forward its bearer token to a coding agent. `connection_status` identifies the active Project and separately granted repositories. The ordinary account can ask Main for Project research and reopen a receipt. Direct specialist messaging, Card editor configuration, arbitrary task output and raw document retrieval are outside that public interface. Internal saved grants still belong to each Card.

CodeForest adds a separate permission check through [mcp_codeforest.py](../../apps/python-models/app/mcp_codeforest.py). The private [version 1 contract](../../apps/python-models/app/codeforest_v1.json) uses stateless JSON-RPC on loopback port 5292 with a per-worktree token, bounded calls and a fixed host. The gateway projects verified read operations and one text request named `coder_message`. The local Inspector owns the execution decision. GPT cannot run a test, accept a native permission, cancel a process or send a command directly. Verify the current repository ID, branch, revision and coding thread before sending work. The status of an interrupted or uncertain turn stays separate from a verified answer. `codeforest_recent_requests` is restricted to the explicitly paired thread.

Pairing is optional. In the local operator terminal use [pair-codeforest.py](../../scripts/pair-codeforest.py) with `list` to review the account identifiers and registered repositories. Use `allow --account ID --repository UUID` for a selected repository. Add `--source` for source and patches, and `--messages` only when that account can submit development requests to its own connected thread. No coding dispatch is permitted for a Builder-managed checkout. These settings apply to a fresh sign-in. Use `revoke --account ID --repository UUID` to remove access on subsequent calls, including from a cached catalog. Disabling a binding does not terminate already admitted local work.

Use the current plugin's Refresh after the MCP host loads an updated catalog. Reconnect the same entry for a new grant. Test with a new chat before assuming the client sees the tools. Do not publish port 5292, the editor, the local provider settings, or a token file. An absent CodeForest service leaves Project operations independent.

- [mcp_public.py](../../apps/python-models/app/mcp_public.py) restricts fields and selectors at the public boundary.
- [test_shared_plugin.py](../../apps/python-models/app/python_models/test_shared_plugin.py) checks revocation and separation from internal tools.

## Starting the shared connection

The Joomla workspace and dependent-service startup call [shared_connection.py](../../scripts/shared_connection.py). The CodeForest launcher uses the same per-user registration when remote access has been configured. Its local workspace also runs without this registration. Closing either application leaves supervision independent. The existing Auth0 resource determines the public hostname. Set MCP_NGROK_ENABLED to false to opt out of automatic tunnel startup. Without a configured OAuth resource the launcher keeps the connection local.

The [host check](../../scripts/shared_host.py) verifies the interpreter, worktree, process, loaded catalog revision and authenticated resource before recovery. An unknown listener is left alone. Source changes must stabilize and the host must be idle. The provider, workspace and existing tunnel remain independent. The monitor verifies the domain and loopback destination using the local ngrok agent. Never forward the workspace or provider.

CodeForest Settings shows endpoint readiness and the last observed authentication. A successful HTTPS challenge alone cannot prove account grants. Check connection_status or main.context for the authenticated request. An older token can require account reconnection before a tools refresh. The optional local diagnostic command is npm run plugin:status.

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
