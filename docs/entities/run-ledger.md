# Run Ledger

Traces runs, assignments, task lineage, completion and artifact references.

## Source

- [`apps/python-models/app/python_models/agentgraph_inspection.py`](../../apps/python-models/app/python_models/agentgraph_inspection.py)

  Exposes bounded retained Run identity, lifecycle, lineage, assignments, and artifacts while excluding raw model input and transcript content.

- [`client/src/features/agentbuilder/tasks/MagneticTasksTab.tsx`](../../client/src/features/agentbuilder/tasks/MagneticTasksTab.tsx)

  Resolves the selected profile's saved Bot Chat and reads Hermes's Kanban APIs for its exact task creator lineage without mutating work.

## Associated tests

- [`apps/python-models/app/python_models/test_agentgraph_inspection.py`](../../apps/python-models/app/python_models/test_agentgraph_inspection.py)
- [`client/src/features/agentbuilder/tasks/MagneticTasksTab.spec.tsx`](../../client/src/features/agentbuilder/tasks/MagneticTasksTab.spec.tsx)
- [`apps/python-models/app/python_models/test_agentgraph_records_postgres.py`](../../apps/python-models/app/python_models/test_agentgraph_records_postgres.py)

## Related Entities

- [AgentGraph](agentgraph.md) shares [`agentgraph_inspection.py`](../../apps/python-models/app/python_models/agentgraph_inspection.py).
- [Card Topology](card-topology.md) shares [`agentgraph_inspection.py`](../../apps/python-models/app/python_models/agentgraph_inspection.py).
- [Magnetic Tasks](magnetic-tasks.md) shares [`MagneticTasksTab.tsx`](../../client/src/features/agentbuilder/tasks/MagneticTasksTab.tsx).
