# CodeGraph

Combines authored feature descriptions with CBM dependencies, source locations and coverage signals.

## Trading subjects

The [strategy projection](../../apps/python-models/app/python_models/codegraph_reference_reads.py) uses the authored [Automated Trading Bots](automated-trading-bots.md) category. [Backtest Works](../../apps/python-models/app/python_models/quant_works.py) retain recorded parameters and identify shared implementation paths. The [Inspector](../../client/src/components/knowledge/QuantSubjectWorks.tsx) asks the existing Project source reader for current file content. Matching an architectural label does not reassign a financial result.

## Source

- [`apps/backend/src/routes/codeGraphRead.routes.ts`](../../apps/backend/src/routes/codeGraphRead.routes.ts)

  Transports annotation projections, directed File connections, and repository File text while rejecting browser symbol selection and provider overrides.

- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)

  Carries authenticated Builder category selections and owner-checked source refresh signals to the active Project view.

- [`apps/backend/src/routes/thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts)

  Delivers a scoped checkout change signal over the authenticated Project stream without exposing file names.

## Associated tests

- [`apps/backend/src/routes/codeGraphRead.routes.spec.ts`](../../apps/backend/src/routes/codeGraphRead.routes.spec.ts)
- [`apps/backend/src/routes/thinkGraph.routes.spec.ts`](../../apps/backend/src/routes/thinkGraph.routes.spec.ts)
- [`apps/backend/src/services/pythonRailsClient.spec.ts`](../../apps/backend/src/services/pythonRailsClient.spec.ts)

## Additional implementation files

- [`apps/backend/src/services/pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts)
- [`apps/python-models/app/agent_canvas_card_operations.py`](../../apps/python-models/app/agent_canvas_card_operations.py)
- [`apps/python-models/app/application_operation_handlers.py`](../../apps/python-models/app/application_operation_handlers.py)
- [`apps/python-models/app/graph_routes.py`](../../apps/python-models/app/graph_routes.py)
- [`apps/python-models/app/main.py`](../../apps/python-models/app/main.py)
- [`apps/python-models/app/mcp_cbm_provider.py`](../../apps/python-models/app/mcp_cbm_provider.py)
- [`apps/python-models/app/mcp_provider_operations.py`](../../apps/python-models/app/mcp_provider_operations.py)
- [`apps/python-models/app/python_models/agentgraph_observations.py`](../../apps/python-models/app/python_models/agentgraph_observations.py)
- [`apps/python-models/app/python_models/codegraph_changes.py`](../../apps/python-models/app/python_models/codegraph_changes.py)
- [`apps/python-models/app/python_models/codegraph_reference_reads.py`](../../apps/python-models/app/python_models/codegraph_reference_reads.py)
- [`apps/python-models/app/python_models/codegraph_repository.py`](../../apps/python-models/app/python_models/codegraph_repository.py)
- [`apps/python-models/app/python_models/project_entity_map.py`](../../apps/python-models/app/python_models/project_entity_map.py)
- [`client/src/components/knowledge/CodeGraphChangeReview.tsx`](../../client/src/components/knowledge/CodeGraphChangeReview.tsx)
- [`client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx)
- [`client/src/components/knowledge/KnowledgeGraphFramework.tsx`](../../client/src/components/knowledge/KnowledgeGraphFramework.tsx)
- [`client/src/components/knowledge/KnowledgeGraphInspector.tsx`](../../client/src/components/knowledge/KnowledgeGraphInspector.tsx)
- [`client/src/components/knowledge/codeGraphProjection.ts`](../../client/src/components/knowledge/codeGraphProjection.ts)
- [`client/src/components/knowledge/knowledgeGraphProjection.ts`](../../client/src/components/knowledge/knowledgeGraphProjection.ts)
- [`client/src/components/knowledge/knowledgeGraphWebGL.ts`](../../client/src/components/knowledge/knowledgeGraphWebGL.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)

## Related Entities

- [Project Knowledge Graph](project-knowledge-graph.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [ThinkGraph](thinkgraph.md) shares [`thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts).
- [KnowGraph](knowgraph.md) shares [`pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts).
- [WorldView](worldview.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
