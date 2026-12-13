# Skill: Deep-Glass Inspector Material

@skill id=deep-glass-inspector-material
@type Skill
@status active
@related_to liquidaity-liquidmorphism

## When To Use It

Only when the active PromptSpec authorizes styling a **floating, focused surface** in LiquidAIty: an object lens, a nav
pill, a small menu, or a selected-object inspector shell. This is the
"an object is being inspected" material. Existing accepted material stays closed unless explicitly reopened.

Do NOT use it for:

* Dense raw text / debug blocks that need maximum legibility (keep those darker and
  more opaque than the shell).
* Operator-first drawers meant to fully occlude the workspace
  ([[BuilderDrawer]] explicitly wants full occlusion — deep glass weakens that
  contract).
* Every panel/row. If everything becomes deep glass it turns into aquarium soup.
  Canvas nodes stay lighter and simpler; reserve deep glass for the inspected object.

## Core Rule: Material Layer, Not A New UI System

Deep glass is a **shared material on the existing graph/panel tokens**, never a new
component system or route. It lives in `client/src/components/graph/graphVisualTokens.ts`
as `graphInspectorPanelStyle()`. `graphGlassCardStyle()` is left INTACT because agent
cards, WorldSignal, Energy, and Media already consume it — deep glass is a separate,
heavier material for inspector shells only.

## Current material

The [Liquidmorphism skill](../.agents/skills/liquidaity-liquidmorphism/SKILL.md) owns material density, light, motion and Preview checks. Follow its clear glass treatment for Inspector. Reserve stable reading contrast for the content that needs it. The original heavy fill and large blur obscured the underlying galaxy.

Keep the floating instrument distinct from Main. Main uses its square full-height wall and a thin draggable divider. Both show a restore tab only while fully docked. Inspect the actual painted background behind each surface and preserve semantic colors.

## Where It Is Applied

`client/src/components/graph/RightGlassDrawer.tsx` is the shared shell. Its direct callers are the
Agent Builder page and `KnowledgeAuthorityGraphSurface.tsx`; verify that exact caller set in current
source before changing the shared material.
Keep the material in `graphVisualTokens.ts` and the shell in `RightGlassDrawer.tsx`; do not
create feature-specific drawer copies.

Change shared material only within the authorized consumer scope; ask before affecting a closed
consumer. Do not change feature data, labels, loading/error states,
selection behavior, graph authority, or write controls while applying this skill.

## Known Traps

* Lower alpha alone = muddy text. Use the layered shell.
* `backdrop-filter` belongs on small/fixed floating panels, not large scrolling
  content areas (GPU repaint cost). The inspectors are small fixed panels — fine.
* Keep interior sections clear. Give code, numerical tables and other dense content local backing.

## Proof

@proof id=deep-glass-inspector-material.types npx tsc -p client/tsconfig.app.json --noEmit
@proof id=deep-glass-inspector-material.tests npx vitest run client/src/pages/agentbuilder.setup.spec.ts client/src/pages/agentbuilder.topology.spec.ts
@proof id=deep-glass-inspector-material.browser inspect the shared drawer on Agent Builder plus one graph workspace; contrast and honest loading/empty/error states remain readable.
