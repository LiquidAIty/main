# Jev Decisions

Classifies graph relationships, checks decision probabilities and preserves their provenance.

## Selecting the graph language provider

Set `JEV_LANGUAGE_PROVIDER=chatgpt-account` in the workstation's `apps/backend/.env` for My Account. Set it to `openrouter` or remove it to restore the production TypeSafe Jev route. Restart Python rails and the application MCP host after a change. Check `graphInference` on the Python rails health response for the selected provider, model and startup state. A ready account client still needs a completed decision to prove inference.

The [graph inference client](../../apps/python-models/app/python_models/jev_inference.py) uses the installed Hermes account resolver and GPT-6 Luna. Relationship choices use Low effort. Visual attention uses Medium. The client sends only the operation's evidence, instructions and allowed choices. It checks the complete distribution, the winner and confidence before the graph's own validation. Only an invalid result allows one correction within the original deadline. An unavailable account or an invalid setting returns a failure without trying a paid language provider.

The setting leaves Card selections, embeddings, stock discovery and forecasts independent. See the [routing and validation tests](../../apps/python-models/app/python_models/test_jev_inference.py) and [settlement tests](../../services/knowgraph/test_graphiti_ingest.py).

## Source

- [`apps/python-models/app/graph_routes.py`](../../apps/python-models/app/graph_routes.py)

  Exposes relationship-vocabulary and transient visual attention reads with explicit unavailable results.

- [`apps/python-models/app/python_models/jev_edge_ontology.py`](../../apps/python-models/app/python_models/jev_edge_ontology.py)

  Defines the canonical directed relationship vocabulary, selection criteria, and schema fingerprint used by graph classification decisions.

- [`apps/python-models/app/python_models/jev_validation.py`](../../apps/python-models/app/python_models/jev_validation.py)

  Validates rounded provider probability distributions and confirms that a selected winner can remain maximal within the transport's numeric precision.

## Associated tests

- [`apps/python-models/app/python_models/test_jev_edge_ontology.py`](../../apps/python-models/app/python_models/test_jev_edge_ontology.py)
- [`apps/python-models/app/python_models/test_knowgraph_jev.py`](../../apps/python-models/app/python_models/test_knowgraph_jev.py)
- [`apps/python-models/app/python_models/test_knowgraph_reads.py`](../../apps/python-models/app/python_models/test_knowgraph_reads.py)

## Additional implementation files

- [`apps/python-models/app/python_models/knowgraph_graphiti_read_support.py`](../../apps/python-models/app/python_models/knowgraph_graphiti_read_support.py)
- [`apps/python-models/app/python_models/knowgraph_jev.py`](../../apps/python-models/app/python_models/knowgraph_jev.py)
- [`apps/python-models/app/python_models/knowgraph_projection_reads.py`](../../apps/python-models/app/python_models/knowgraph_projection_reads.py)
- [`apps/python-models/app/python_models/thinkgraph_completed_pair_settlement.py`](../../apps/python-models/app/python_models/thinkgraph_completed_pair_settlement.py)
- [`apps/python-models/app/python_models/thinkgraph_projection.py`](../../apps/python-models/app/python_models/thinkgraph_projection.py)
- [`apps/python-models/app/python_models/thinkgraph_relationship_classification.py`](../../apps/python-models/app/python_models/thinkgraph_relationship_classification.py)
- [`apps/python-models/app/python_models/thinkgraph_relationship_settlement.py`](../../apps/python-models/app/python_models/thinkgraph_relationship_settlement.py)
- [`apps/python-models/app/python_models/thinkgraph_relationship_vocabulary.py`](../../apps/python-models/app/python_models/thinkgraph_relationship_vocabulary.py)
- [`client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx)
- [`client/src/components/knowledge/jevGraphPhysics.ts`](../../client/src/components/knowledge/jevGraphPhysics.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts)
- [`services/knowgraph/app.py`](../../services/knowgraph/app.py)
- [`services/knowgraph/jev_fact_settlement.py`](../../services/knowgraph/jev_fact_settlement.py)

## Related Entities

- [KnowGraph](knowgraph.md) shares [`graph_routes.py`](../../apps/python-models/app/graph_routes.py).
- [ThinkGraph](thinkgraph.md) shares [`graph_routes.py`](../../apps/python-models/app/graph_routes.py).
- [Project Knowledge Graph](project-knowledge-graph.md) shares [`graph_routes.py`](../../apps/python-models/app/graph_routes.py).
- [CodeGraph](codegraph.md) shares [`graph_routes.py`](../../apps/python-models/app/graph_routes.py).
