# Agent Canvas

Connects saved Cards with wires and supports selection, positioning and camera movement.

## Source

- [`client/src/components/builder/BuilderCanvas.tsx`](../../client/src/components/builder/BuilderCanvas.tsx)

  Translates Card and wire gestures on the canvas into saved deck changes and handles selection and camera focus.

- [`client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx)

  Positions the Card canvas beside Main and keeps its working width stable as the visible pane narrows.

## Associated tests

- [`client/src/components/builder/BuilderCanvas.spec.ts`](../../client/src/components/builder/BuilderCanvas.spec.ts)
- [`client/src/features/agentbuilder/core/AgentBuilderWorkspace.spec.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.spec.tsx)

## Related Entities

- [Card Topology](card-topology.md) shares [`BuilderCanvas.tsx`](../../client/src/components/builder/BuilderCanvas.tsx).
- [Agent Builder](agent-builder.md) shares [`AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx).
- [Creative Canvas](creative-canvas.md) shares [`AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx).
- [Main Chat](main-chat.md) shares [`AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx).
