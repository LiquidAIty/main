# Card Terminals

Opens authenticated Card terminals and keeps Builder’s workspace attachments separate.

## Source

- [`client/src/features/agentbuilder/console/AgentTerminalPanel.tsx`](../../client/src/features/agentbuilder/console/AgentTerminalPanel.tsx)

  Attaches xterm to the authenticated Hermes profile and keeps Builder's selected folders on separate terminal attachments.

- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)

  Mounts the selected non-Main Card terminal in its CLI tab and keeps Builder's terminal separate from other Cards.

## Associated tests

- [`client/src/pages/agentbuilder.chat.spec.tsx`](../../client/src/pages/agentbuilder.chat.spec.tsx)

## Related Entities

- [Agent Builder](agent-builder.md) shares [`agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx).
- [Agent Input](agent-input.md) shares [`agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx).
- [Builder Card](builder-card.md) shares [`agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx).
- [Building Modeling](building-modeling.md) shares [`agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx).
