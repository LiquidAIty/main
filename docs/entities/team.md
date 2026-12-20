# Team

Defines the Team Card, its connections and its identity during Magnetic assignments.

## Source

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Seeds Team for Builder's real assignments that teach a missing specialty.

- [`apps/python-models/app/python_models/agentgraph_topology.py`](../../apps/python-models/app/python_models/agentgraph_topology.py)

  Preserves the saved Team Card's explicit Team-task marker when it is projected as a blue Magnetic worker.

## Associated tests

- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/python-models/app/python_models/test_agentgraph_card_topology.py`](../../apps/python-models/app/python_models/test_agentgraph_card_topology.py)
- [`apps/python-models/app/python_models/test_saved_card_contract.py`](../../apps/python-models/app/python_models/test_saved_card_contract.py)

## Related Entities

- [Agent Messaging](agent-messaging.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Card Topology](card-topology.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Tool Catalog](tool-catalog.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [AgentGraph](agentgraph.md) shares [`agentgraph_topology.py`](../../apps/python-models/app/python_models/agentgraph_topology.py).
