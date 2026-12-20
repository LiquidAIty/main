# Projects

Manages owned workspaces, project selection, starter decks, access boundaries and workspace settings.

## Source

- [`apps/backend/src/auth/externalIdentityGrantStore.ts`](../../apps/backend/src/auth/externalIdentityGrantStore.ts)

  Limits an externally authenticated identity to the exact Project already granted to and owned by that user.

- [`apps/backend/src/decks/deckDomainClient.ts`](../../apps/backend/src/decks/deckDomainClient.ts)

  Accepts exact Project and deck identities and passes only the server's boolean runtime binding alongside revision metadata.

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Defines the starter Project deck and compares canonical readback against the exact server-selected seed.

## Associated tests

- [`apps/backend/src/decks/deckDomainClient.spec.ts`](../../apps/backend/src/decks/deckDomainClient.spec.ts)
- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/backend/src/decks/tradingTeam.spec.ts`](../../apps/backend/src/decks/tradingTeam.spec.ts)

## Additional implementation files

- [`apps/backend/src/decks/tradingTeam.ts`](../../apps/backend/src/decks/tradingTeam.ts)
- [`apps/backend/src/routes/decks.routes.ts`](../../apps/backend/src/routes/decks.routes.ts)
- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)
- [`apps/backend/src/routes/projectAccess.ts`](../../apps/backend/src/routes/projectAccess.ts)
- [`apps/backend/src/routes/projects.routes.ts`](../../apps/backend/src/routes/projects.routes.ts)
- [`apps/backend/src/services/projectStore.ts`](../../apps/backend/src/services/projectStore.ts)
- [`apps/backend/src/types/project.ts`](../../apps/backend/src/types/project.ts)
- [`apps/python-models/app/mcp_auth.py`](../../apps/python-models/app/mcp_auth.py)
- [`apps/python-models/app/python_models/saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py)
- [`apps/python-models/app/python_models/trading_jobs.py`](../../apps/python-models/app/python_models/trading_jobs.py)
- [`client/src/components/builder/BuilderDrawer.tsx`](../../client/src/components/builder/BuilderDrawer.tsx)
- [`client/src/components/builder/requestGuards.ts`](../../client/src/components/builder/requestGuards.ts)
- [`client/src/components/builder/useBuilderProjects.ts`](../../client/src/components/builder/useBuilderProjects.ts)
- [`client/src/components/graph/LiquidFilmSettings.tsx`](../../client/src/components/graph/LiquidFilmSettings.tsx)
- [`client/src/components/graph/liquidFilm.ts`](../../client/src/components/graph/liquidFilm.ts)
- [`client/src/features/agentbuilder/project/AgentBuilderProjectDrawer.tsx`](../../client/src/features/agentbuilder/project/AgentBuilderProjectDrawer.tsx)
- [`client/src/features/agentbuilder/state/useAgentBuilderAutosave.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderAutosave.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderDeck.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderDeck.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderDeckLoad.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderDeckLoad.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderProject.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderProject.ts)
- [`client/src/features/hermes/hermesHost.ts`](../../client/src/features/hermes/hermesHost.ts)
- [`client/src/lib/workspaceSession.ts`](../../client/src/lib/workspaceSession.ts)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)
- [`deploy/joomla/smoke.py`](../../deploy/joomla/smoke.py)
- [`deploy/oci/check_projects.py`](../../deploy/oci/check_projects.py)
- [`packages/nx-joomla/inspect-template.cjs`](../../packages/nx-joomla/inspect-template.cjs)
- [`packages/nx-joomla/modules/build.cjs`](../../packages/nx-joomla/modules/build.cjs)
- [`packages/nx-joomla/modules/canvas.jsx`](../../packages/nx-joomla/modules/canvas.jsx)
- [`packages/nx-joomla/modules/chart.js`](../../packages/nx-joomla/modules/chart.js)
- [`packages/nx-joomla/modules/desk.jsx`](../../packages/nx-joomla/modules/desk.jsx)
- [`packages/nx-joomla/modules/folio.js`](../../packages/nx-joomla/modules/folio.js)
- [`packages/nx-joomla/modules/pages.jsx`](../../packages/nx-joomla/modules/pages.jsx)
- [`packages/nx-joomla/modules/scene.js`](../../packages/nx-joomla/modules/scene.js)
- [`packages/nx-joomla/package.cjs`](../../packages/nx-joomla/package.cjs)
- [`packages/nx-joomla/workspace/build.cjs`](../../packages/nx-joomla/workspace/build.cjs)

## Related Entities

- [Saved Cards](saved-cards.md) shares [`deckDomainClient.ts`](../../apps/backend/src/decks/deckDomainClient.ts).
- [Authentication](authentication.md) shares [`externalIdentityGrantStore.ts`](../../apps/backend/src/auth/externalIdentityGrantStore.ts).
- [Card Topology](card-topology.md) shares [`deckDomainClient.ts`](../../apps/backend/src/decks/deckDomainClient.ts).
- [Agent Builder](agent-builder.md) shares [`useBuilderProjects.ts`](../../client/src/components/builder/useBuilderProjects.ts).
