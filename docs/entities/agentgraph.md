# AgentGraph

Connects Card topology with observed runs, mission lineage, published work and evidence of each contribution.

## Historical research Works

[Quant Work reconciliation](../../apps/python-models/app/python_models/quant_works.py) reads a completed study under the saved Quant grants. Each unambiguous single-instrument result has a stable identity scoped to Project, deck, author, study and solution. The Work retains the recorded Card revision and source execution. Its two subject references point to the ticker and bot. The original trading receipt remains the performance authority. Duplicate runs have separate identities. A retry checks existing identities and restores missing subject links.

The [Work reader](../../apps/python-models/app/python_models/quant_work_view.py) resolves the same Work in both directions. An owner can mark the ticker–bot pair as a research preference. This relation is independent of result retention, execution permission and brokerage activity. The [Inspector](../../client/src/components/knowledge/QuantSubjectWorks.tsx) displays the saved state only after a scoped read. See the [association tests](../../apps/python-models/app/python_models/test_quant_works.py).

## Source

- [`apps/backend/src/routes/thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts)

  Authorizes the Project owner's Inspector reads of exact Card work and observed Hermes mission roots.

- [`apps/hermes-liquidaity-plugin/__init__.py`](../../apps/hermes-liquidaity-plugin/__init__.py)

  Sends admission, committed task, turn, evidence and artifact references to the authenticated Project observer.

- [`apps/python-models/app/agent_canvas_card_operations.py`](../../apps/python-models/app/agent_canvas_card_operations.py)

  Composes bounded Project-scoped AgentGraph inspection and optional shared-record operations without exposing prompts or controlling execution.

## Associated tests

- [`apps/python-models/app/python_models/test_agentgraph_card_topology.py`](../../apps/python-models/app/python_models/test_agentgraph_card_topology.py)
- [`apps/python-models/app/python_models/test_agentgraph_inspection.py`](../../apps/python-models/app/python_models/test_agentgraph_inspection.py)
- [`apps/python-models/app/python_models/test_agentgraph_record_operations.py`](../../apps/python-models/app/python_models/test_agentgraph_record_operations.py)

## Additional implementation files

- [`apps/python-models/app/application_operation_handlers.py`](../../apps/python-models/app/application_operation_handlers.py)
- [`apps/python-models/app/graph_routes.py`](../../apps/python-models/app/graph_routes.py)
- [`apps/python-models/app/python_models/agentgraph_inspection.py`](../../apps/python-models/app/python_models/agentgraph_inspection.py)
- [`apps/python-models/app/python_models/agentgraph_observations.py`](../../apps/python-models/app/python_models/agentgraph_observations.py)
- [`apps/python-models/app/python_models/agentgraph_query.py`](../../apps/python-models/app/python_models/agentgraph_query.py)
- [`apps/python-models/app/python_models/agentgraph_record_operations.py`](../../apps/python-models/app/python_models/agentgraph_record_operations.py)
- [`apps/python-models/app/python_models/agentgraph_records.py`](../../apps/python-models/app/python_models/agentgraph_records.py)
- [`apps/python-models/app/python_models/agentgraph_topology.py`](../../apps/python-models/app/python_models/agentgraph_topology.py)
- [`apps/python-models/app/python_models/magnetic_deliverable.py`](../../apps/python-models/app/python_models/magnetic_deliverable.py)
- [`apps/python-models/app/python_models/native_task_result.py`](../../apps/python-models/app/python_models/native_task_result.py)
- [`apps/python-models/app/python_models/project_subjects.py`](../../apps/python-models/app/python_models/project_subjects.py)
- [`apps/python-models/app/python_models/saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py)
- [`apps/python-models/app/python_models/worker_artifacts.py`](../../apps/python-models/app/python_models/worker_artifacts.py)
- [`client/src/components/builder/ProjectReferences.tsx`](../../client/src/components/builder/ProjectReferences.tsx)
- [`client/src/components/knowledge/AgentGraphWorkInspector.tsx`](../../client/src/components/knowledge/AgentGraphWorkInspector.tsx)

## Related Entities

- [Card Topology](card-topology.md) shares [`agent_canvas_card_operations.py`](../../apps/python-models/app/agent_canvas_card_operations.py).
- [CodeGraph](codegraph.md) shares [`thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts).
- [Tool Catalog](tool-catalog.md) shares [`agent_canvas_card_operations.py`](../../apps/python-models/app/agent_canvas_card_operations.py).
- [Project Knowledge Graph](project-knowledge-graph.md) shares [`thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts).
