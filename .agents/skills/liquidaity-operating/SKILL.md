---
name: liquidaity-operating
description: Operate LiquidAIty optimally as a user and coding agent. Use whenever opening or testing the LiquidAIty UI, navigating Projects and Cards, using Main or Builder, inspecting graphs, acting through websites/terminals, or using computer use against the app. Treats every surface as a two-way human-AI interaction channel.
---

# Operating LiquidAIty

Use this skill to *drive the product*. Use `liquidaity-product` to explain or design
it, `liquidaity-authority` to identify the data/runtime owner, and
`liquidaity-computer-use` plus DSH `computer-use` before touching the desktop.

## What you are operating

LiquidAIty is a Project-centered workspace, not a single chat screen. The normal
entry is **Main**, but every surface can participate in the work:

- **Saved Cards** are persistent agents with their own prompt, profile, model,
  tools and connections. A card is an actor, not a static tile.
- **Main Chat** is where the human directs the Project. It can address saved agents
  and turn their evidence into an answer or action.
- **Agent Canvas** shows saved identities and the connections that determine who may
  work with whom. Selecting, positioning or connecting Cards is meaningful input.
- **Inspector / graph surfaces** show structural and knowledge evidence. Selecting a
  node or file can become context for the next agent step.
- **Builder** turns Project context into prompts, Cards, interfaces, apps and pages.
  It is a construction surface, not an offer to replace the whole Project.
- **Creative Canvas / Home** holds reports, drawings, timing, Wiki pages and other
  authored artifacts. It is editable output, not a screenshot gallery.
- **The Joomla workspace or public site** can itself be the two-way surface: a
  visitor acts in the page; an authorized agent uses the app's tools and answers in
  that same place.
- **Terminal and activity views** show real work. They are not decoration and not
  an invitation to bypass user authority.

Every surface has read and write sides. A selection changes what the next prompt
sees. A palette choice changes future behavior. A page action can execute. Treat UI
actions as state, not as harmless observation.

## Start correctly

1. Load the relevant DSH skills first: `coding-with-jeremiah`,
   `liquidaity-authority`, `liquidaity-computer-use`, `liquidaity-dev` and
   `liquidaity-verify` for development; platform `computer-use` before any CUA call.
2. Confirm the actual Project, origin and current user. Do not assume the last
   Project, default port, saved card or account is the intended one.
3. Read structured status first (health, Project list, saved state) when available.
   Use accessibility next, then screenshots for layout or visual evidence.
4. Never type a draft into a composer the user is using. If there is an active draft,
   stop that interaction and report it.

## Optimal operating loop

1. **Name the goal in one sentence** and the surface most likely to satisfy it.
2. **Observe the real state** before acting: current Project, selected Card/node,
   page, composer, pending request or open draft.
3. **Choose the smallest useful surface.** Simple question → Main. Agent identity
   or routing → Canvas. Evidence → graph/Inspector. Construction → Builder.
   Public-facing interaction → the actual website/app.
4. **Act once through the owner.** Click, type or ask; do not recreate the operation
   through a parallel API when the product path is the subject of verification.
5. **Read back the result in the same surface**, then with structured state if
   available. Check source/evidence links and whether selection or context changed.
6. **Report what happened** in concrete terms and stop when the goal is satisfied.

Prefer accessibility/state over screenshots. Use CUA when the interaction itself
or its visible result is the evidence. Do not click around looking for affordances
after the answer is already known.

## Project and agent choices

- Anchor every task in its explicit Project. Switching Projects can change Cards,
  memory, graphs, credentials and available tools.
- Use a saved specialist when its role matches. Do not invent new personas where
  an existing Card already owns that work.
- Main can direct the work, but do not assume Main is the only legitimate entry:
  a website visitor, Inspector action, Builder task or Card interaction may be the
  intended user path.
- Agent connections determine collaboration authority. A visual wire is not just
  a graphic; do not create or delete topology to “try” something.
- A user-entered selection can be passed as context to the next model step. Do not
  disturb a meaningful graph selection while doing a read-only check.

## Surface-specific habits

### Main / chat

Ask one clear request with the necessary Project context. Read actual answers and
source links. Check linked evidence before treating a confident reply as verified.
Do not mistake a typed assistant claim for a completed action.

### Canvas / saved agents

Confirm the Card name/profile and enabled state before asking it to act. Read the
status of a run; follow real receipts rather than optimistic labels. Builder cannot
silently edit protected Cards or change identities.

### Graph / Inspector / CodeForest

Orient with CBM and CodeForest before grepping. Let the graph identify candidate
owners and relationships; verify material claims in current source. Selection is
shared context; do not create fake reads, fake edges or fake live activity.

### Builder / construction

State the desired artifact, existing owner and acceptance test. Use Builder to
create or modify a named artifact within grants. Do not let it rebuild the whole
platform for one narrow change. Verify the created artifact in the surface where a
user will actually use it.

### Websites and app surfaces

Use the real page as the interaction endpoint. Test both directions: visitor input
reaches the configured agent/tool; the answer or updated state returns on the same
surface. Keep the site's own routes, templates, CMS and accessibility intact.
Do not substitute a mock chat page for the authored website.

### Terminal / tools

Real terminals and tools are active capabilities. Use them only for the requested
task and within the Project's grants. Never treat a terminal as a read-only
illustration.

## Computer-use discipline

- Load the platform `computer-use` skill first.
- Prefer background accessibility reads/actions. Use screenshots for visual evidence.
- Check the target window before input; do not act from a stale screenshot.
- Never overwrite an active composer draft, drag a Project selection by accident,
  or close a user window as cleanup.
- Do not run trades, send messages or perform account/security changes as a UI test.
- If an operation fails, re-observe. Do not replay the same uncertain click.
- If a screenshot reveals a new state that contradicts your assumption, report it.

## Stop conditions

Stop when the requested outcome is visibly present and read back. Do not keep
enhancing the UI, making new tasks for agents, or opening more surfaces just
because they are available. Record what was tested, what remains unverified and
what the user can do next.
