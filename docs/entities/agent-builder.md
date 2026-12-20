# Agent Builder

Organizes the project workspace for editing Cards and navigating the deck.

## Source

- [`client/src/components/CardEditor.tsx`](../../client/src/components/CardEditor.tsx)

  Owns the human-facing Prompt, Runtime, Skills and Tools surfaces, including the embedded Script editor, and registers the pending-draft save guard before Card selection or drawer departure.

- [`client/src/components/builder/useBuilderProjects.ts`](../../client/src/components/builder/useBuilderProjects.ts)

  Supplies Agent Builder with its active Project identity and the Project-selection state used by the workspace.

- [`client/src/features/agentbuilder/core/AgentBuilderRail.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderRail.tsx)

  Renders the persistent rail, shares its glyphs with the Card canvas and routes destinations to existing workspace owners.

## Associated tests

- [`client/src/features/agentbuilder/core/AgentBuilderRail.spec.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderRail.spec.tsx)
- [`client/src/features/agentbuilder/core/AgentBuilderWorkspace.spec.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.spec.tsx)
- [`client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.spec.tsx`](../../client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.spec.tsx)

## Additional implementation files

- [`client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx)
- [`client/src/features/agentbuilder/core/BuilderRailMoonOrb.tsx`](../../client/src/features/agentbuilder/core/BuilderRailMoonOrb.tsx)
- [`client/src/features/agentbuilder/core/BuilderRailWorldView.tsx`](../../client/src/features/agentbuilder/core/BuilderRailWorldView.tsx)
- [`client/src/features/agentbuilder/core/CompanionSurfaceHost.tsx`](../../client/src/features/agentbuilder/core/CompanionSurfaceHost.tsx)
- [`client/src/features/agentbuilder/core/WorldcyclerTiming.ts`](../../client/src/features/agentbuilder/core/WorldcyclerTiming.ts)
- [`client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.ts`](../../client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.ts)
- [`client/src/features/agentbuilder/deck/deckDocument.ts`](../../client/src/features/agentbuilder/deck/deckDocument.ts)
- [`client/src/features/agentbuilder/deck/newProjectDeck.ts`](../../client/src/features/agentbuilder/deck/newProjectDeck.ts)
- [`client/src/features/agentbuilder/rail/railVisibility.ts`](../../client/src/features/agentbuilder/rail/railVisibility.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderAutosave.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderAutosave.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderCardEditor.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderCardEditor.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderDeck.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderDeck.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderProject.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderProject.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderSelection.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderSelection.ts)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)

## Related Entities

- [Saved Cards](saved-cards.md) shares [`CardEditor.tsx`](../../client/src/components/CardEditor.tsx).
- [Card Topology](card-topology.md) shares [`AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx).
- [Projects](projects.md) shares [`useBuilderProjects.ts`](../../client/src/components/builder/useBuilderProjects.ts).
- [Main Chat](main-chat.md) shares [`AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx).
