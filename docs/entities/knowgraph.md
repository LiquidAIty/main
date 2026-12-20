# KnowGraph

Organizes sourced observations, citations, Entities and relationships in the project research graph.

## Classification and retrieval

[Graphiti fact classification](../../apps/python-models/app/python_models/knowgraph_jev.py) uses the [configured graph provider](jev-decisions.md). [Settlement](../../services/knowgraph/jev_fact_settlement.py) reuses valid Jev and Luna decisions when the fact signature and vocabulary still match. A missing classification leaves the sourced fact available and its settlement incomplete. My Account [Know searches](../../apps/python-models/app/mcp_graphiti_provider.py) keep Graphiti's candidate order and report that external reranking is disabled. New Entity and relationship embeddings still require the configured vector provider.

## Source

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Grants the saved KnowGraph Card its document, SEC and Graphiti tools and binds its sourced-research prompt, profile and model.

- [`apps/backend/src/routes/knowGraphRead.routes.ts`](../../apps/backend/src/routes/knowGraphRead.routes.ts)

  Serves a complete Project Entity scene, bounded projections and scoped neighborhoods.

- [`apps/backend/src/routes/knowGraphWrite.routes.ts`](../../apps/backend/src/routes/knowGraphWrite.routes.ts)

  Transports PDF passage indexing, exact Know maintenance and guarded empty-Entity removal through the authenticated Project's KnowGraph services.

## Associated tests

- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/backend/src/routes/knowGraphRead.routes.spec.ts`](../../apps/backend/src/routes/knowGraphRead.routes.spec.ts)
- [`apps/backend/src/routes/knowGraphWrite.routes.spec.ts`](../../apps/backend/src/routes/knowGraphWrite.routes.spec.ts)

## Additional implementation files

- [`apps/backend/src/services/pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts)
- [`apps/python-models/app/graph_routes.py`](../../apps/python-models/app/graph_routes.py)
- [`apps/python-models/app/mcp_graphiti_provider.py`](../../apps/python-models/app/mcp_graphiti_provider.py)
- [`apps/python-models/app/python_models/canonical_entity_directory.py`](../../apps/python-models/app/python_models/canonical_entity_directory.py)
- [`apps/python-models/app/python_models/jev_edge_ontology.py`](../../apps/python-models/app/python_models/jev_edge_ontology.py)
- [`apps/python-models/app/python_models/knowgraph_exact_reads.py`](../../apps/python-models/app/python_models/knowgraph_exact_reads.py)
- [`apps/python-models/app/python_models/knowgraph_geospatial.py`](../../apps/python-models/app/python_models/knowgraph_geospatial.py)
- [`apps/python-models/app/python_models/knowgraph_graphiti_read_support.py`](../../apps/python-models/app/python_models/knowgraph_graphiti_read_support.py)
- [`apps/python-models/app/python_models/knowgraph_jev.py`](../../apps/python-models/app/python_models/knowgraph_jev.py)
- [`apps/python-models/app/python_models/knowgraph_know_contract.py`](../../apps/python-models/app/python_models/knowgraph_know_contract.py)
- [`apps/python-models/app/python_models/knowgraph_projection_reads.py`](../../apps/python-models/app/python_models/knowgraph_projection_reads.py)
- [`client/src/components/builder/canonicalEntityLinks.ts`](../../client/src/components/builder/canonicalEntityLinks.ts)
- [`client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx)
- [`client/src/components/knowledge/KnowledgeGraphFramework.tsx`](../../client/src/components/knowledge/KnowledgeGraphFramework.tsx)
- [`client/src/components/knowledge/KnowledgeGraphInspector.tsx`](../../client/src/components/knowledge/KnowledgeGraphInspector.tsx)
- [`client/src/components/knowledge/UploadAttachment.tsx`](../../client/src/components/knowledge/UploadAttachment.tsx)
- [`client/src/components/knowledge/canonicalEntityDirectory.ts`](../../client/src/components/knowledge/canonicalEntityDirectory.ts)
- [`client/src/components/knowledge/knowledgeGraphProjection.ts`](../../client/src/components/knowledge/knowledgeGraphProjection.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts)
- [`services/knowgraph/app.py`](../../services/knowgraph/app.py)
- [`services/knowgraph/document_store.py`](../../services/knowgraph/document_store.py)
- [`services/knowgraph/graphiti_identity.py`](../../services/knowgraph/graphiti_identity.py)
- [`services/knowgraph/graphiti_runtime.py`](../../services/knowgraph/graphiti_runtime.py)
- [`services/knowgraph/ingest.py`](../../services/knowgraph/ingest.py)
- [`services/knowgraph/jev_fact_settlement.py`](../../services/knowgraph/jev_fact_settlement.py)
- [`services/knowgraph/pdf_upload_storage.py`](../../services/knowgraph/pdf_upload_storage.py)
- [`services/knowgraph/runtime_config.py`](../../services/knowgraph/runtime_config.py)

## Related Entities

- [Project Knowledge Graph](project-knowledge-graph.md) shares [`knowGraphRead.routes.ts`](../../apps/backend/src/routes/knowGraphRead.routes.ts).
- [ThinkGraph](thinkgraph.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Jev Decisions](jev-decisions.md) shares [`graph_routes.py`](../../apps/python-models/app/graph_routes.py).
- [CodeGraph](codegraph.md) shares [`pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts).
