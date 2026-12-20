# Magnetic Tasks

Presents mission inputs, worker assignments, task history and attributed reports from execution records.

## Source

- [`apps/python-models/app/python_models/thinkgraph_automatic.py`](../../apps/python-models/app/python_models/thinkgraph_automatic.py)

  Reads original completed Hermes task reports for the existing Work Inspector.

- [`client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx)

  Links selected mission assignments, Works and attributed reports to the participating agents and exact recorded Entity subjects.

- [`client/src/components/knowledge/MagneticGraphActivity.tsx`](../../client/src/components/knowledge/MagneticGraphActivity.tsx)

  Eases each worker into a clockwise minute orbit at its assigned height and coasts to rest without resetting its position.

## Associated tests

- [`client/src/components/knowledge/KnowledgeAuthorityGraphSurface.spec.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.spec.tsx)
- [`client/src/features/agentbuilder/tasks/MagneticTasksTab.spec.tsx`](../../client/src/features/agentbuilder/tasks/MagneticTasksTab.spec.tsx)
- [`apps/python-models/app/python_models/test_conversations.py`](../../apps/python-models/app/python_models/test_conversations.py)

## Additional implementation files

- [`client/src/features/agentbuilder/tasks/MagneticTasksTab.tsx`](../../client/src/features/agentbuilder/tasks/MagneticTasksTab.tsx)

## Related Entities

- [Project Knowledge Graph](project-knowledge-graph.md) shares [`KnowledgeAuthorityGraphSurface.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx).
- [ThinkGraph](thinkgraph.md) shares [`thinkgraph_automatic.py`](../../apps/python-models/app/python_models/thinkgraph_automatic.py).
- [CodeGraph](codegraph.md) shares [`KnowledgeAuthorityGraphSurface.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx).
- [Jev Decisions](jev-decisions.md) shares [`KnowledgeAuthorityGraphSurface.tsx`](../../client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx).
