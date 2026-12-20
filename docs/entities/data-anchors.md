# Data Anchors

Resolves an Entity by exact identity or unique canonical name and retrieves its neighborhood and evidence.

## Source

- [`apps/python-models/app/python_models/engraphis_operations.py`](../../apps/python-models/app/python_models/engraphis_operations.py)

  Reads bounded evidence by Engraphis identity and resolves only unique exact Entity names in the authorized Project directory.

## Associated tests

- [`apps/python-models/app/python_models/test_knowgraph_reads.py`](../../apps/python-models/app/python_models/test_knowgraph_reads.py)
- [`apps/python-models/app/python_models/test_thinkgraph_hybrid.py`](../../apps/python-models/app/python_models/test_thinkgraph_hybrid.py)
- [`apps/python-models/app/python_models/test_conversations.py`](../../apps/python-models/app/python_models/test_conversations.py)

## Related Entities

- [ThinkGraph](thinkgraph.md) shares [`engraphis_operations.py`](../../apps/python-models/app/python_models/engraphis_operations.py).
- [Tool Catalog](tool-catalog.md) shares [`engraphis_operations.py`](../../apps/python-models/app/python_models/engraphis_operations.py).
