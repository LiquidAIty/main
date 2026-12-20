# Hermes Plugin

Connects Hermes lifecycle hooks, project context, task admission and execution observations.

## Source

- [`apps/hermes-liquidaity-plugin/__init__.py`](../../apps/hermes-liquidaity-plugin/__init__.py)

  Registers capture hooks and tools before deferring graph compressor construction to Hermes's per-agent clone.

- [`apps/hermes-liquidaity-plugin/graph_context.py`](../../apps/hermes-liquidaity-plugin/graph_context.py)

  Preserves ordinary Hermes compaction and gives ThinkGraph only its current turn and tool results, plus request-only graph selection.

## Associated tests

- [`apps/hermes-liquidaity-plugin/tests/test_graph_context.py`](../../apps/hermes-liquidaity-plugin/tests/test_graph_context.py)
- [`apps/python-models/app/python_models/test_hermes_plugin_entity_context.py`](../../apps/python-models/app/python_models/test_hermes_plugin_entity_context.py)

## Related Entities

- [Project Knowledge Graph](project-knowledge-graph.md) shares [`__init__.py`](../../apps/hermes-liquidaity-plugin/__init__.py).
- [AgentGraph](agentgraph.md) shares [`__init__.py`](../../apps/hermes-liquidaity-plugin/__init__.py).
- [TaskGraphs](taskgraphs.md) shares [`__init__.py`](../../apps/hermes-liquidaity-plugin/__init__.py).
- [ThinkGraph](thinkgraph.md) shares [`__init__.py`](../../apps/hermes-liquidaity-plugin/__init__.py).
