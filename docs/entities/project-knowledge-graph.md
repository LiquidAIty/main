# Project Knowledge Graph

Brings project graph views, navigation, selection and evidence inspection together across providers.

## Visual attention

[Visual attention](../../apps/python-models/app/python_models/project_context_operations.py) takes candidates from scoped Engraphis recall and Graphiti full-text search. It shows up to three existing Entities, stopping at 80% cumulative probability, or none. The [language choice](jev-decisions.md) affects the display only. The Inspector's attached records and the agent's deliberately selected context remain separate.

## Source

- [`apps/backend/src/routes/knowGraphRead.routes.ts`](../../apps/backend/src/routes/knowGraphRead.routes.ts)

  Provides the KnowGraph projection and expansion routes consumed by the shared graph surface.

- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)

  Accepts the supervised Python rails startup signal and reuses each open stream's existing Project identity.

- [`apps/backend/src/routes/thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts)

  Supplies scoped projections, visual Jev attention, active Code selection and readiness for each authenticated Project stream.

## Associated tests

- [`apps/backend/src/routes/knowGraphRead.routes.spec.ts`](../../apps/backend/src/routes/knowGraphRead.routes.spec.ts)
- [`apps/backend/src/routes/thinkGraph.routes.spec.ts`](../../apps/backend/src/routes/thinkGraph.routes.spec.ts)
- [`apps/hermes-liquidaity-plugin/tests/test_graph_context.py`](../../apps/hermes-liquidaity-plugin/tests/test_graph_context.py)

## Additional implementation files

- [`apps/hermes-liquidaity-plugin/__init__.py`](../../apps/hermes-liquidaity-plugin/__init__.py)
- [`apps/hermes-liquidaity-plugin/graph_context.py`](../../apps/hermes-liquidaity-plugin/graph_context.py)
- [`apps/python-models/app/graph_routes.py`](../../apps/python-models/app/graph_routes.py)
- [`apps/python-models/app/main.py`](../../apps/python-models/app/main.py)
- [`apps/python-models/app/python_models/canonical_entity_directory.py`](../../apps/python-models/app/python_models/canonical_entity_directory.py)
- [`apps/python-models/app/python_models/codegraph_reference_reads.py`](../../apps/python-models/app/python_models/codegraph_reference_reads.py)
- [`apps/python-models/app/python_models/graph_read_client.py`](../../apps/python-models/app/python_models/graph_read_client.py)
- [`apps/python-models/app/python_models/graph_read_contract.py`](../../apps/python-models/app/python_models/graph_read_contract.py)
- [`apps/python-models/app/python_models/graph_reference_contracts.py`](../../apps/python-models/app/python_models/graph_reference_contracts.py)
- [`apps/python-models/app/python_models/knowgraph_exact_reads.py`](../../apps/python-models/app/python_models/knowgraph_exact_reads.py)
- [`apps/python-models/app/python_models/knowgraph_projection_reads.py`](../../apps/python-models/app/python_models/knowgraph_projection_reads.py)
- [`apps/python-models/app/python_models/project_context_operations.py`](../../apps/python-models/app/python_models/project_context_operations.py)
- [`apps/python-models/app/python_models/project_entity_map.py`](../../apps/python-models/app/python_models/project_entity_map.py)
- [`apps/python-models/app/python_models/project_subjects.py`](../../apps/python-models/app/python_models/project_subjects.py)
- [`apps/python-models/app/python_models/thinkgraph_projection.py`](../../apps/python-models/app/python_models/thinkgraph_projection.py)
- [`apps/python-models/app/python_models/thinkgraph_reference_reads.py`](../../apps/python-models/app/python_models/thinkgraph_reference_reads.py)
- [`apps/python-models/app/python_models/thinkgraph_relationship_vocabulary.py`](../../apps/python-models/app/python_models/thinkgraph_relationship_vocabulary.py)
- [`client/src/components/builder/canonicalEntityLinks.ts`](../../client/src/components/builder/canonicalEntityLinks.ts)
- [`client/src/components/graph/GlassInspectorSection.tsx`](../../client/src/components/graph/GlassInspectorSection.tsx)
- [`client/src/components/graph/GraphCanvasChrome.tsx`](../../client/src/components/graph/GraphCanvasChrome.tsx)
- [`client/src/components/graph/graphVisualTokens.ts`](../../client/src/components/graph/graphVisualTokens.ts)
- [`client/src/components/graph/graphWorkspaceContract.ts`](../../client/src/components/graph/graphWorkspaceContract.ts)
- [`client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx)
- [`client/src/components/knowledge/KnowledgeGraphDepthView.tsx`](../../client/src/components/knowledge/KnowledgeGraphDepthView.tsx)
- [`client/src/components/knowledge/KnowledgeGraphFramework.tsx`](../../client/src/components/knowledge/KnowledgeGraphFramework.tsx)
- [`client/src/components/knowledge/KnowledgeGraphInspector.tsx`](../../client/src/components/knowledge/KnowledgeGraphInspector.tsx)
- [`client/src/components/knowledge/KnowledgeRangeSlider.tsx`](../../client/src/components/knowledge/KnowledgeRangeSlider.tsx)
- [`client/src/components/knowledge/MagneticGraphActivity.tsx`](../../client/src/components/knowledge/MagneticGraphActivity.tsx)
- [`client/src/components/knowledge/canonicalEntityDirectory.ts`](../../client/src/components/knowledge/canonicalEntityDirectory.ts)
- [`client/src/components/knowledge/codeGraphProjection.ts`](../../client/src/components/knowledge/codeGraphProjection.ts)
- [`client/src/components/knowledge/jevGraphPhysics.ts`](../../client/src/components/knowledge/jevGraphPhysics.ts)
- [`client/src/components/knowledge/knowledgeGraphDates.ts`](../../client/src/components/knowledge/knowledgeGraphDates.ts)
- [`client/src/components/knowledge/knowledgeGraphPresentationPreferences.ts`](../../client/src/components/knowledge/knowledgeGraphPresentationPreferences.ts)
- [`client/src/components/knowledge/knowledgeGraphProjection.ts`](../../client/src/components/knowledge/knowledgeGraphProjection.ts)
- [`client/src/components/knowledge/knowledgeGraphSpatialLayout.ts`](../../client/src/components/knowledge/knowledgeGraphSpatialLayout.ts)
- [`client/src/components/knowledge/knowledgeGraphWebGL.ts`](../../client/src/components/knowledge/knowledgeGraphWebGL.ts)
- [`client/src/components/knowledge/knowledgeRange.ts`](../../client/src/components/knowledge/knowledgeRange.ts)
- [`client/src/components/knowledge/knowledgeRiverRoutes.ts`](../../client/src/components/knowledge/knowledgeRiverRoutes.ts)
- [`client/src/components/main/MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx)
- [`client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx)
- [`client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.ts`](../../client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts)
- [`client/src/features/hermes/graphMessageMetadata.ts`](../../client/src/features/hermes/graphMessageMetadata.ts)
- [`client/src/features/hermes/useHermesMainChat.ts`](../../client/src/features/hermes/useHermesMainChat.ts)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)

## Related Entities

- [ThinkGraph](thinkgraph.md) shares [`thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts).
- [CodeGraph](codegraph.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [KnowGraph](knowgraph.md) shares [`knowGraphRead.routes.ts`](../../apps/backend/src/routes/knowGraphRead.routes.ts).
- [Jev Decisions](jev-decisions.md) shares [`graph_routes.py`](../../apps/python-models/app/graph_routes.py).
