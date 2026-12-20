# Application Transport

Carries browser requests to the backend and forwards typed requests to Python rails.

## Source

- [`apps/backend/src/services/pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts)

  Bounds Python rails requests, records the transport failure code, and retries only interrupted bodyless GET connections once.

- [`client/src/lib/applicationApi.ts`](../../client/src/lib/applicationApi.ts)

  Keeps the standalone Vite path relative while routing Hermes-hosted LiquidAIty pages to the existing loopback application backend with credentialed browser requests.

## Associated tests

- [`apps/backend/src/services/pythonRailsClient.spec.ts`](../../apps/backend/src/services/pythonRailsClient.spec.ts)
- [`client/src/lib/applicationApi.spec.ts`](../../client/src/lib/applicationApi.spec.ts)
- [`apps/backend/src/routes/codeGraphRead.routes.spec.ts`](../../apps/backend/src/routes/codeGraphRead.routes.spec.ts)

## Related Entities

- [Building Modeling](building-modeling.md) shares [`pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts).
- [CodeGraph](codegraph.md) shares [`pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts).
- [KnowGraph](knowgraph.md) shares [`pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts).
- [ThinkGraph](thinkgraph.md) shares [`pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts).
