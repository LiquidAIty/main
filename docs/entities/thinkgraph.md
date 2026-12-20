# ThinkGraph

Extracts reasoning from completed Main conversations and exposes Entities, relationships and excerpts.

## Relationship settlement

When capture is enabled, a [completed Main exchange](../../apps/python-models/app/python_models/thinkgraph_automatic.py) can reach the saved ThinkGraph Card. The Card supplies the meaning and direction of its proposed relationships. [Classification](../../apps/python-models/app/python_models/thinkgraph_relationship_classification.py) uses the [configured graph provider](jev-decisions.md) before Engraphis writes the batch. Stored provenance records the requested and resolved model, the winning probability and separate provider confidence.

## Source

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Binds the saved ThinkGraph Card's reasoning prompt asset to its Engraphis tools, profile, and model.

- [`apps/backend/src/routes/thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts)

  Exposes owner-scoped graph/source reads, exact content correction, retirement and committed-graph notifications while Engraphis owns persistence and semantics.

- [`apps/backend/src/services/pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts)

  Transports exact Project projection and neighborhood reads from the Engraphis-owned ThinkGraph endpoint without reshaping them in TypeScript.

## Associated tests

- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/backend/src/routes/thinkGraph.routes.spec.ts`](../../apps/backend/src/routes/thinkGraph.routes.spec.ts)
- [`apps/backend/src/services/pythonRailsClient.spec.ts`](../../apps/backend/src/services/pythonRailsClient.spec.ts)

## Additional implementation files

- [`apps/hermes-liquidaity-plugin/__init__.py`](../../apps/hermes-liquidaity-plugin/__init__.py)
- [`apps/python-models/app/graph_routes.py`](../../apps/python-models/app/graph_routes.py)
- [`apps/python-models/app/main.py`](../../apps/python-models/app/main.py)
- [`apps/python-models/app/python_models/canonical_entity_directory.py`](../../apps/python-models/app/python_models/canonical_entity_directory.py)
- [`apps/python-models/app/python_models/conversations.py`](../../apps/python-models/app/python_models/conversations.py)
- [`apps/python-models/app/python_models/engraphis.py`](../../apps/python-models/app/python_models/engraphis.py)
- [`apps/python-models/app/python_models/engraphis_operations.py`](../../apps/python-models/app/python_models/engraphis_operations.py)
- [`apps/python-models/app/python_models/jev_edge_ontology.py`](../../apps/python-models/app/python_models/jev_edge_ontology.py)
- [`apps/python-models/app/python_models/thinkgraph_automatic.py`](../../apps/python-models/app/python_models/thinkgraph_automatic.py)
- [`apps/python-models/app/python_models/thinkgraph_completed_pair_extraction.py`](../../apps/python-models/app/python_models/thinkgraph_completed_pair_extraction.py)
- [`apps/python-models/app/python_models/thinkgraph_completed_pair_preparation.py`](../../apps/python-models/app/python_models/thinkgraph_completed_pair_preparation.py)
- [`apps/python-models/app/python_models/thinkgraph_completed_pair_settlement.py`](../../apps/python-models/app/python_models/thinkgraph_completed_pair_settlement.py)
- [`apps/python-models/app/python_models/thinkgraph_projection.py`](../../apps/python-models/app/python_models/thinkgraph_projection.py)
- [`apps/python-models/app/python_models/thinkgraph_reference_reads.py`](../../apps/python-models/app/python_models/thinkgraph_reference_reads.py)
- [`apps/python-models/app/python_models/thinkgraph_relationship_classification.py`](../../apps/python-models/app/python_models/thinkgraph_relationship_classification.py)
- [`apps/python-models/app/python_models/thinkgraph_relationship_settlement.py`](../../apps/python-models/app/python_models/thinkgraph_relationship_settlement.py)
- [`apps/python-models/app/python_models/thinkgraph_relationship_vocabulary.py`](../../apps/python-models/app/python_models/thinkgraph_relationship_vocabulary.py)
- [`client/src/components/builder/canonicalEntityLinks.ts`](../../client/src/components/builder/canonicalEntityLinks.ts)
- [`client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx)
- [`client/src/components/knowledge/KnowledgeGraphFramework.tsx`](../../client/src/components/knowledge/KnowledgeGraphFramework.tsx)
- [`client/src/components/knowledge/KnowledgeGraphInspector.tsx`](../../client/src/components/knowledge/KnowledgeGraphInspector.tsx)
- [`client/src/components/knowledge/canonicalEntityDirectory.ts`](../../client/src/components/knowledge/canonicalEntityDirectory.ts)
- [`client/src/components/knowledge/knowledgeGraphProjection.ts`](../../client/src/components/knowledge/knowledgeGraphProjection.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts)
- [`deploy/oci/main_capture.py`](../../deploy/oci/main_capture.py)

## Related Entities

- [Project Knowledge Graph](project-knowledge-graph.md) shares [`thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts).
- [KnowGraph](knowgraph.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [CodeGraph](codegraph.md) shares [`thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts).
- [Jev Decisions](jev-decisions.md) shares [`graph_routes.py`](../../apps/python-models/app/graph_routes.py).
