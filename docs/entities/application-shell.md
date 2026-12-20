# Application Shell

Routes users between workspaces and coordinates shared panels, resizing, glass and navigation.

## Source

- [`client/src/App.tsx`](../../client/src/App.tsx)

  Maps browser URLs to the Agent Builder, Trading, login, and signup surfaces and redirects the root route into the workspace.

- [`client/src/components/graph/LiquidFilmSettings.tsx`](../../client/src/components/graph/LiquidFilmSettings.tsx)

  Applies Liquid Film variables to the mounted workspace while keeping graph and chat children independent of preference changes.

- [`client/src/components/graph/RightGlassDrawer.tsx`](../../client/src/components/graph/RightGlassDrawer.tsx)

  Keeps each glass Inspector mounted above its workspace, restores its free position and size, and handles dismissal and accessible resizing.

## Associated tests

- [`client/src/components/graph/LiquidFilmSettings.spec.tsx`](../../client/src/components/graph/LiquidFilmSettings.spec.tsx)
- [`client/src/components/graph/RightGlassDrawer.spec.tsx`](../../client/src/components/graph/RightGlassDrawer.spec.tsx)
- [`client/src/main.spec.tsx`](../../client/src/main.spec.tsx)

## Additional implementation files

- [`client/src/components/graph/WallGrip.tsx`](../../client/src/components/graph/WallGrip.tsx)
- [`client/src/components/graph/liquidFilm.ts`](../../client/src/components/graph/liquidFilm.ts)
- [`client/src/features/agentbuilder/console/MainBuilderSplitPanel.tsx`](../../client/src/features/agentbuilder/console/MainBuilderSplitPanel.tsx)
- [`client/src/main.tsx`](../../client/src/main.tsx)

## Related Entities

- [Projects](projects.md) shares [`LiquidFilmSettings.tsx`](../../client/src/components/graph/LiquidFilmSettings.tsx).
- [Application Startup](application-startup.md) shares [`main.tsx`](../../client/src/main.tsx).
- [Builder Card](builder-card.md) shares [`MainBuilderSplitPanel.tsx`](../../client/src/features/agentbuilder/console/MainBuilderSplitPanel.tsx).
- [Main Chat](main-chat.md) shares [`MainBuilderSplitPanel.tsx`](../../client/src/features/agentbuilder/console/MainBuilderSplitPanel.tsx).
