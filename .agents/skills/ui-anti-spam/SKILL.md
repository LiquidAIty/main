---
name: ui-anti-spam
description: Prevent nonessential UI copy, status essays, redundant chrome and decorative controls in LiquidAIty, CodeForest and Creator interfaces. Use before adding or reviewing any visible label, toolbar, banner, hint, legend, status, badge, tooltip, empty state or new UI block.
---

# UI Anti-Spam

This skill is a hard filter on persistent interface text. It supplements Calm Technology: calm is behavior, not a new panel explaining the behavior.

## Rule

The best interface text is the text that does not need to exist.

If a fact is already conveyed by the selected tab, the item's name, the control itself, or the screen the user is looking at, do not say it again in a sentence.

## Before adding any visible string

Ask these in order:

1. Does the person need this to complete the task in front of them now?
2. Would hiding it cause a wrong action, lost work, or confusion about current state?
3. Is the same fact already visible in the title, tab, path, button, placeholder, selected state or nearby value?
4. Is this actually documentation or design rationale that belongs in code, a tooltip, or a project document instead?

If 1 or 2 is false, or 3 is true, do not render it.

## What to remove first

- Paragraphs that explain ordinary UI behavior, architecture, authority, connection status or what a button does.
- Repeated paths, titles, file names, state labels, counts or labels for the same value.
- Decorative amber/status copy that stays visible when nothing is wrong.
- Legends above controls; controls should name themselves.
- Empty-state essays and onboarding copy added without a specific user need.
- Footnotes that restate an already visible status.
- Restating a disabled action's full reason in a permanent banner.
- New cards, borders, icons or panels introduced just to make the interface feel designed.

Do not wrap every toolbar label in a new panel. Do not solve clutter by adding another summary of the clutter.

## What remains

- The task content: code, source, reasoning, messages, files and real command activity.
- The smallest true state: `Read-only`, `Unsaved`, `Running`, `Failed`, a real duration or a real exit status.
- Real errors and destructive consequences, shown locally and when they occur.
- Short control labels needed to recognize an action.
- Accessible names and tooltips for icon-only controls.
- Details that are useful but secondary may sit behind one existing overflow/disclosure; essential state must not.

## Required hierarchy

The primary task must begin near the top of the surface. On a narrow Inspector, persistent chrome should normally occupy no more than one compact row before the content starts.

Use this order:

1. Show the content.
2. Keep one current selection or context marker.
3. Put secondary actions in one overflow menu.
4. Show an error only when there is an error.
5. Put the long explanation in a tooltip, code comment, commit message or document.

Useful microcopy is a noun or state, not a paragraph:

```text
Read-only
Unsaved
Saved
Failed
```

Not:

```text
AI has the turn on this file. Editing unlocks when the native Goal pauses, stops, completes, or releases this scope.
```

## Concrete failure patterns to reject

- A full path repeated above a source view when the tab/node already identifies the file; use a basename with full path as its title.
- A text back button when a back icon plus accessible name communicates the action.
- An always-visible row of every editor command in a narrow Inspector; use one overflow menu.
- A permanent warning banner for a normal read-only turn; show `Read-only` and keep the explanation on hover/accessibility.
- A footer listing service, encoding, saved state and persistence when none is abnormal.
- Stacking tool activity, reasoning, summaries and another status explanation for the same event.
- Adding a "calm" panel to explain what the screen is already showing.

## Implementation check

Before approving a new UI change:

1. Count every persistent text block between the tab bar and the primary content.
2. For each one, name the user decision it affects. If there is none, remove it.
3. Check the narrow Inspector width (roughly 360–541 px) as well as the wide view.
4. Confirm no action or real state became unreachable; icon-only controls need accessible names and `title`.
5. Confirm real errors, save failures and unsaved/external-change warnings still appear.
6. Take a before/after screenshot at the actual running surface.
7. Do not count a compiled build as visual acceptance.

## Scope

Apply to LiquidAIty, CodeForest and Creator-owned surfaces. This does not authorize stripping required legal notices, data values, diagnostics on demand, or actual error details.

Do not fix an existing piece of interface spam by adding a second explanatory UI layer. Delete the redundant layer first.
