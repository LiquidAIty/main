# Creative Canvas

Organizes project presentations, reports, Wiki pages, media and charts on a spatial canvas.

## Source

- [`apps/backend/src/routes/creativeCanvas.routes.ts`](../../apps/backend/src/routes/creativeCanvas.routes.ts)

  Stores owner-scoped Project canvas geometry with revision checks, independently of Card topology and wiki content.

- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)

  Restricts Builder to granted Project canvas edits, referenced media and Wiki pages, and validated layout revisions.

- [`apps/backend/src/services/mediaWikiClient.ts`](../../apps/backend/src/services/mediaWikiClient.ts)

  Uses MediaWiki's authenticated Action API for canvas page revisions and uploaded media while keeping authored content outside spatial PostgreSQL metadata.

## Associated tests

- [`apps/backend/src/routes/creativeCanvas.routes.spec.ts`](../../apps/backend/src/routes/creativeCanvas.routes.spec.ts)
- [`apps/python-models/app/python_models/test_codegraph_repository.py`](../../apps/python-models/app/python_models/test_codegraph_repository.py)
- [`client/src/features/agentbuilder/home/BookChart.spec.tsx`](../../client/src/features/agentbuilder/home/BookChart.spec.tsx)

## Additional implementation files

- [`apps/python-models/app/creative_canvas_operations.py`](../../apps/python-models/app/creative_canvas_operations.py)
- [`apps/python-models/app/hermes_team_client.py`](../../apps/python-models/app/hermes_team_client.py)
- [`client/src/components/builder/ProjectReferences.tsx`](../../client/src/components/builder/ProjectReferences.tsx)
- [`client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx)
- [`client/src/features/agentbuilder/home/BookChart.tsx`](../../client/src/features/agentbuilder/home/BookChart.tsx)
- [`client/src/features/agentbuilder/home/HomeCanvas.tsx`](../../client/src/features/agentbuilder/home/HomeCanvas.tsx)
- [`client/src/features/trading/AnalystPicks.tsx`](../../client/src/features/trading/AnalystPicks.tsx)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)

## Related Entities

- [Main Chat](main-chat.md) shares [`ProjectReferences.tsx`](../../client/src/components/builder/ProjectReferences.tsx).
- [Project Knowledge Graph](project-knowledge-graph.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [Trading](trading.md) shares [`ProjectReferences.tsx`](../../client/src/components/builder/ProjectReferences.tsx).
- [Agent Builder](agent-builder.md) shares [`AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx).
