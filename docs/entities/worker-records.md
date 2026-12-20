# Worker Records

Stores versioned worker results and exposes source records and provenance to authorized users.

## Source

- [`apps/python-models/app/python_models/saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py)

  The saved deck transaction provisions or parks worker data ownership alongside the validated blue membership.

- [`apps/python-models/app/python_models/worker_artifacts.py`](../../apps/python-models/app/python_models/worker_artifacts.py)

  Resolves subject membership and lists original worker record references without storing their payloads.

- [`apps/python-models/app/python_models/worker_records.py`](../../apps/python-models/app/python_models/worker_records.py)

  Registers eligible worker storage, verifies its schema, appends exact result versions and enforces the saved roster for original and subject-index reads.

## Associated tests

- [`apps/python-models/app/python_models/test_worker_artifacts.py`](../../apps/python-models/app/python_models/test_worker_artifacts.py)
- [`client/src/components/knowledge/WorkerRecordInspector.spec.tsx`](../../client/src/components/knowledge/WorkerRecordInspector.spec.tsx)
- [`apps/python-models/app/python_models/test_conversations.py`](../../apps/python-models/app/python_models/test_conversations.py)

## Additional implementation files

- [`apps/python-models/app/python_models/worker_tool_operations.py`](../../apps/python-models/app/python_models/worker_tool_operations.py)
- [`client/src/components/knowledge/WorkerRecordInspector.tsx`](../../client/src/components/knowledge/WorkerRecordInspector.tsx)
- [`deploy/oci/check_projects.py`](../../deploy/oci/check_projects.py)

## Related Entities

- [AgentGraph](agentgraph.md) shares [`saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py).
- [Projects](projects.md) shares [`saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py).
- [Card Profiles](card-profiles.md) shares [`saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py).
- [Card Scripts](card-scripts.md) shares [`saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py).
