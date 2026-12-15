# LiquidAIty • Graphs and workspace audit

**15 December 2026 · 69 rated recommendations · Design evaluation and interaction verification**

## What I would keep

Keep Magnetic as the recognizable center. Let blue stars answer “who is on this team?” and reserve movement for “who is working now?” The surrounding knowledge should explain what a selected worker actually contributed. Make the same relationship traceable in 2D, 3D and the Inspector. That gives the scene a purpose before any ornament.

The highest-value improvement is a clear distinction between membership, a particular assignment, and execution. In the observed Preview, Magnetic exposed seven workers. Analyst and Quant each had an assignment in the selected mission. Five other workers were simply members. Only runtime events can establish current work. A static wire does not establish it.

## First five checks to fund

1. Verify that a person can distinguish idle, assigned and executing workers on the first attempt, with motion enabled and reduced.
2. Make the same neighborhood identifiable across projection, zoom and selection. Count missed labels in a dense neighborhood before expanding the layout work.
3. Keep the context around an inspected object visible while preserving the user’s camera. Use the drawer the product already has.
4. Make scope and time coverage recoverable from every trading result. Following a claim from Main to the correct saved result should require no guessing.
5. Compare current river routing against local separation at branch points. Only try spiral grouping after the branch experiment can be scored independently.

## Evidence and rating

I inspected the current component tree with Codebase Memory and read the active sources, inspected the supplied screenshots, and exercised the actual app in Preview. I followed the active client entry `index-D-R9ocXE.js` and graph chunk `KnowledgeAuthorityGraphSurface-BpV4MEBA.js`. I checked the shared Smoke behavior, graph selection, drawer, camera and accessible controls. I examined the other workspaces in source. This is a design and implementation audit, not a formal accessibility certification or a user study.

I tested the 2D First Solar selection and its details, carried the selected neighborhood into 3D, and checked single and double clicks on Investment thesis and Quant. A pointer drag of 25 × 16 CSS pixels shifted Magnetic and each sampled worker by 25 × 16. Arrow keys changed the projection. I checked the right-edge drawer at 300 × 496 CSS pixels with a 5-pixel right inset. The selected neighborhood in a dense view still had some shortened or missing labels. The check covered keyboard rotation and pointer panning. Shift-drag and right-drag rotation are declared by the 3D input binding.

The research about alternatives below uses published studies and the implementation. Automatic approval review blocked the requested read-only Trading graph analysis for design research under the project separation rule. I did not extract that graph to benchmark layouts. The financial figures below come from a separate, authorized saved-backtest reconciliation. No user profile or data was copied to a design fixture.

**Scores** are judgments about user value and the cost of getting a decision wrong. 9–10 means high priority, 7–8 means worth improving, 5–6 means experiment first and 1–4 means defer. Effort S is a bounded change, M touches interactions or multiple components, L requires a wider study. Risk addresses regression or misleading behavior. Observed means the starting condition is visible in Preview, supplied images or verified trading records. Code means a source-based finding. Trial means a hypothesis awaiting evaluation. Each check is prospective unless the verification above explicitly covers it. Some items are guardrails for the refinements already made.

## Why 2D and 3D should coexist

Use 2D to trace precise neighbors, read source names and compare adjacent evidence. Use 3D for context, relative depth, worker activity and inspecting a cluster from another angle. A study of [viewpoint quality in 3D graph drawing](https://onlinelibrary.wiley.com/doi/10.1111/cgf.15077) compares projected views with planar layouts. A [viewpoint preference study](https://arxiv.org/abs/2506.09212) connects preferences to crossings and overlap in VR. That second study is a reason to test desktop camera choices, with no guarantee the same preference carries over. [Crossing-angle research](https://www.sciencedirect.com/science/article/pii/S1045926X14000317) motivates testing path tracing separately from looking for a node. [Node-link and matrix comparisons](https://arxiv.org/abs/1709.00293) support evaluating these presentations by task. Use the existing sheet for exhaustive comparisons.

## Data rivers and spiral constellations

**Rivers score 8/10 as an overview technique, 4/10 as the only way to inspect a path.** The present implementation in `knowledgeRiverRoutes.ts` already groups directed relationships with a shared endpoint, compatible color and approximately aligned planar headings. A dot-product threshold of 0.94 corresponds to about 20°. It keeps a distinct ID for each actual record, takes the strongest encountered width for any repeated record and combines widths with a Euclidean norm. A 3-unit stroke and a distinct 4-unit stroke produce a 5-unit trunk. That width cannot be read as five tasks. The opening around Magnetic and the branch taper are already part of the implementation.

Keep the real shared segments and separate branches locally in focus. [Divided edge bundling](https://vis.stanford.edu/papers/divided-edge-bundling.html) motivates grouping by real topology and distinguishing direction. [Research on ambiguity in grouped paths](https://aviz.fr/~bbach/confluentgraphs/Bach2016confluentgraphs.pdf#page=8) motivates tracing explicit pairs that look as if they connect but do not. [Hierarchical edge bundles](https://www.cs.jhu.edu/~misha/ReadingSeminar/Papers/Holten06.pdf) are a better fit when an actual hierarchy exists. Do not invent one for this purpose.

**Local spiral constellations score 7/10 as a trial. A forced global spiral scores 3/10.** The knowledge layout already derives weighted hubs and neighborhood targets in `knowledgeGraphSpatialLayout.ts` and runs charge, spring and collision forces. The worker arrangement and activity are independent. The prior Git sequence introduced graph grouping and later route refinements. The current system already has most of the ingredients. The [IEEE spiral visualization study](https://ieeexplore.ieee.org/abstract/document/10360896) suggests a useful way to recognize communities, with more difficulty comparing community density by color. Favor one stable local arrangement per connected community. Preserve dates, real edges, mixed provider identity and worker selection. No visible spiral tracks.

**Evaluation design.** Use an independent development project with documented, nonprivate graph fixtures. Include a sparse mesh, a hub with many leaves, two communities with a bridge, two nearby disconnected paths and a dense mixed-source graph. Counterbalance the order of baseline, local branch separation and local spiral grouping. Keep the graph, window, labels and camera identical for each comparison. Repeat in both a narrow split and full workspace. Measure correct neighbor identification, false paths, path time, labels visible in full, overlap with the drawer, camera movement required, time to reacquire a known node and frame times. Measure after both cold load and a live update. A small pilot can surface mistakes. It cannot establish population-wide preference.

**Proposed keep criteria.** No invented adjacencies or new false activity. For a local routing change, target at least 15% lower median trace time without an increase in mistakes. For a constellation change, target at least 15% faster group identification without sacrificing path accuracy. No more than 10% regression in 95th-percentile frame time on the same integrated GPU. Report raw counts and medians alongside percentages. These are proposed thresholds, not measured gains.

## Workspace research

- [W3C keyboard guidance](https://www.w3.org/WAI/WCAG22/Understanding/keyboard.html), [drag alternatives](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html) and the [splitter pattern](https://www.w3.org/WAI/ARIA/apg/patterns/windowsplitter/) inform the recommendations on divider, drawer and camera controls. A keyboard action and a simple pointer action address different needs.
- [Target sizing](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) uses a 24 CSS pixel baseline with exceptions including spacing. An 18 px grip is an inspection candidate. The number alone cannot determine compliance.
- [Text contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) sets 4.5 to 1 for ordinary text and 3 to 1 for large text, with exceptions. Test the composited background in the brightest actual area. [Backdrop filter behavior](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/backdrop-filter) explains why transparent material over flat paint gives little impression of glass.
- [Status messages](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html), [focus visibility under overlays](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html) and [interaction animation](https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html) guide the difference between a visible result, a queued request and background motion.
- The [ARIA grid](https://www.w3.org/WAI/ARIA/apg/patterns/grid/) and [tabs patterns](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/) inform keyboard tests. Avoid assigning a grid role unless navigation also works. [Chrome’s long animation frame guide](https://developer.chrome.com/docs/web-platform/long-animation-frames) helps separate event delay from rendering cost. [Nielsen’s heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/) inform the ratings for consistent actions, error recovery and feedback.

## Evidence map

All paths below are relative to the repository root. These are source locations, not separate data stores.

| Surface | Implementation examined |
|---|---|
| Worker identity, activity and inspection | `client/src/components/knowledge/MagneticGraphActivity.tsx`, `KnowledgeAuthorityGraphSurface.tsx`, `client/src/features/agentbuilder/tasks/MagneticTasksTab.tsx` |
| Knowledge views | `client/src/components/knowledge/knowledgeGraphWebGL.ts`, `KnowledgeGraphDepthView.tsx`, `knowledgeRiverRoutes.ts`, `knowledgeGraphSpatialLayout.ts`, `client/src/vendor/engraphis/engraphis-graph.js` |
| Glass and layout | `client/src/components/graph/RightGlassDrawer.tsx`, `WallGrip.tsx`, `liquidFilm.ts`, `liquidFilm.css`, `LiquidFilmSettings.tsx`, `client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx` |
| Chat, rail and Projects | `client/src/components/main/MainProjectChat.tsx`, `client/src/features/agentbuilder/core/AgentBuilderRail.tsx`, `client/src/features/agentbuilder/project/AgentBuilderProjectDrawer.tsx` |
| Quant | `client/src/features/trading/QuantResultsSheet.tsx`, `QuantOptimization.tsx`, `apps/python-models/app/python_models/quant_optimization.py`, `quant_count_studies.py` |

## Rated recommendations

### Agent graph in 3D

**01 · Separate the roster from mission assignments · 10/10**

Observed · Effort S · low risk

A line from Magnetic can currently indicate membership or an assignment in a finished mission. Keep one solid color for membership. On mission inspection, brighten only the workers actually assigned and show mission time and state in the drawer.

*Check* — Identify an unassigned worker, a finished worker and a currently executing worker without opening logs.

**02 · Give live execution its own unmistakable cue · 10/10**

Code · Effort M · medium risk

Preserve the existing slow light pulse only for executing sessions. For reduced motion use a steady bright center and accessible running status. Separate a waiting coordinator from a worker doing work.

*Check* — With one queued, one executing and one completed worker, only the executing star indicates work. A stale signal never animates forever.

**03 · Keep the relationship endpoints readable · 10/10**

Observed · Effort S · low risk

A label budget intended for the overview also hid the ends of selected links. Give selected endpoints full contrast and first choice of free space. Keep full names available when the viewport is crowded.

*Check* — Count visible endpoints and labels before and after selection in Top and Side. Match names to actual IDs.

**04 · Make the relationship gesture consistent · 9/10**

Observed · Effort S · low risk

Use one click to select, double-click to inspect and the existing edge tab to inspect a selection without timing a double-click. Keep graph links separately inspectable.

*Check* — Try the same sequence on a worker, Magnetic, a Think and a Know in both applicable views. The camera must stay put.

**05 · Keep the selected actor visible beside the drawer · 9/10**

Code · Effort M · medium risk

At a narrow width an overlaid drawer can cover the selected star. Keep the drawer on the right. Offer an explicit way to frame the current selection in the visible remainder without changing the default camera.

*Check* — At 320, 480 and 900 CSS pixels of available graph width, inspect and return without losing the actor.

**06 · Teach pan and rotate at the point of use · 9/10**

Observed · Effort S · low risk

The canvas already supports both gestures, yet their description is primarily accessible metadata. Reuse the compass title and keyboard help. Keep permanent instructions off the canvas.

*Check* — Five first-time testers can pan, rotate and reset without guessing which mouse button to use.

**07 · Resolve stars and knowledge under the same pointer · 9/10**

Code · Effort M · medium risk

A small star has a deliberately generous hit area. In a flat side view its button can intercept nearby knowledge picks. Keep the hit area while making the intended target apparent before a click.

*Check* — Near a star boundary the target highlighted on hover is the target selected. Confirm on touch using an alternative pick path.

**08 · Preserve meaningful Z depth in Side view · 8/10**

Observed · Effort M · medium risk

The supplied side view compresses many nodes near one depth. Inspect identical or missing timestamps separately and let Fit frame the recorded depth range. Never jitter timestamps to make more space.

*Check* — Equal timestamps remain equal and a known old/new pair retains its order through rotation.

**09 · Make worker size intelligible · 8/10**

Code · Effort M · low risk

Worker brightness and size can look like a live rank. Existing size uses retained work counts relative to the busiest worker. Explain that basis only inside worker details and use a stable size during one session.

*Check* — Publishing an unrelated work cannot make a running worker look less active.

**10 · Make orbit transitions continuous · 8/10**

Code · Effort M · medium risk

An executing worker follows an orbit. When execution ends, restore its resting spot without depicting additional work. Stop the active cue immediately. Respect reduced motion.

*Check* — Start and stop an observed worker at different points of an orbit. The light tracks actual execution and the settled position is reproducible.

**11 · Choose an initial camera by readability · 8/10**

Trial · Effort M · medium risk

Score a small set of candidate views for covered labels, overlapping nodes and path crossings. Use this only on first open or explicit Fit. Never override a manually rotated camera.

*Check* — Compare endpoint accuracy and time to find a worker with the existing top view. Reject if the added computation delays first interaction.

**12 · Reduce idle work on integrated graphics · 7/10**

Code · Effort S · low risk

The worker overlay schedules checks at roughly 65 ms when visible. Measure stationary CPU and GPU cost before changing it. Prefer updating positions on a camera, layout or execution change.

*Check* — Compare 30 seconds idle and 30 seconds orbiting on the same hardware. No stale positions after zoom, resize or returning to a tab.

**13 · Make edge-on inspection less fragile · 6/10**

Trial · Effort M · medium risk

Keep the exact Side reference and test a slight user-controlled tilt for crowded work. Make the difference between exact Side and a free camera visible in the existing compass.

*Check* — Compare repeated selections of the same stacked group with and without the small tilt.

**14 · Avoid ambient orbital decoration · 2/10**

Trial · Effort S · high risk

Do not add idle spin, orbit tracks, pulse rings, worker-specific planets or a decorative spiral. They would spend motion and color on objects that are idle.

*Check* — With all workers idle the scene can settle completely. No graphic implies an unrecorded event.

### 2D and continuity between views

**15 · Hold selection after the pointer leaves · 10/10**

Code · Effort S · low risk

The planar hover handler and application selection shared a highlight variable. Retain the click selection until another pick, an explicit clear or a filter excludes it.

*Check* — Move the pointer from a selected node to the Inspector, then across three other nodes. The original selection remains.

**16 · Show names on both sides of dense nodes · 9/10**

Observed · Effort S · low risk

The unselected planar renderer normally places labels on the right. During focus, use both sides and nearby rows. Put the selected name ahead of unrelated background labels.

*Check* — Inspect nodes close to both edges and a cluster of three adjacent endpoints. No name is assigned to a different node.

**17 · Carry the same selection through 2D and 3D · 9/10**

Code · Effort M · medium risk

Each renderer has its own camera and budget. Carry the canonical selected identity and active time filter across the switch. When absent in a view, disclose the reason via the existing drawer.

*Check* — Select a mixed-source entity, switch twice and confirm the same evidence and original camera in each view.

**18 · Give canvas users a keyboard path to neighbors · 9/10**

Code · Effort M · medium risk

Use the existing Inspector relationship buttons and navigation history as a complete text equivalent for finding and inspecting neighboring nodes. Keep a visible focus indicator.

*Check* — Without a mouse, reach a named node, open an incoming relationship, return and inspect the source.

**19 · Keep Think and Know identifiable without color · 9/10**

Observed · Effort S · low risk

Preserve cyan and amber. In focus and details, retain the actual provider names for mixed nodes, especially where a node has two evidence types.

*Check* — A grayscale capture and keyboard navigation still identify source and direction.

**20 · Distinguish hidden, filtered and missing knowledge · 8/10**

Code · Effort S · low risk

A working-set limit, a date range and an unavailable provider can all reduce the visible scene. Explain the actual reason in the existing layer controls.

*Check* — Compare a disabled source, an empty range and an unavailable source. Each has its own recovery action.

**21 · Stabilize neighbors during a live update · 8/10**

Code · Effort M · medium risk

Use the existing retained positions and paint-only update path for changes that do not affect topology. Reheat only when an actual structural change requires it.

*Check* — After editing a label, the selected node stays under the pointer and unrelated nodes do not move.

**22 · Make the overview density slider predictable · 8/10**

Code · Effort S · low risk

Clarify that overview density limits labels. A focused neighborhood should still reveal endpoints. A deliberately hidden layer remains hidden.

*Check* — Set density low, focus a hub, then clear it. The prior overview comes back without changing the setting.

**23 · Pick the actual relationship at dense junctions · 8/10**

Trial · Effort M · medium risk

When more than one real relationship occupies the hit region, reuse the existing list of river members in the drawer. Show directed endpoint pairs.

*Check* — Click a shared trunk and identify all and only its constituent records.

**24 · Protect short paths when adjusting spacing · 7/10**

Trial · Effort M · medium risk

Evaluate local crossing angles and edge-through-node intersections at real high-degree nodes. Move only unpinned neighbors in a trial layout.

*Check* — On a two-hop tracing task, errors fall without a loss of label coverage or a large displacement of landmarks.

**25 · Keep CodeGraph scoped to a selected code context · 7/10**

Code · Effort S · low risk

Preserve the existing linked file drill-down. Keep code styling confined to the code context and restore the prior camera and source tabs on Back.

*Check* — A delayed source response after Back cannot replace the active entity or the visible graph.

**26 · Compare a hub in the existing relationship list · 6/10**

Trial · Effort M · low risk

Use the existing sorted relationship list for exhaustive comparison of a very high-degree hub. Keep canvas inspection for finding routes.

*Check* — Measure time to identify missing relationships and time to trace a route separately. Retain whichever interaction helps each task.

### Data rivers and spiral constellations

**27 · Make every highlighted path provable · 10/10**

Code · Effort M · medium risk

The current routing groups real edges. On selection expand the selected branches to their exact endpoints while leaving the rest quiet. Keep the existing member list.

*Check* — Every highlighted hop resolves to an original record. Zero false paths on a graph containing deliberate near misses.

**28 · Keep the meaning of river width stable · 9/10**

Code · Effort S · low risk

The current trunk width combines the strongest weight for each distinct record by root sum of squares. Avoid presenting width as volume, confidence or a count. Show constituent records on inspection.

*Check* — Duplicate a record in a development fixture. The rendered width and unique count remain stable.

**29 · Test directional separation at shared trunks · 9/10**

Trial · Effort M · medium risk

Start with current radial approaches. Keep inbound and outbound travel visually distinct at congested junctions without arrows or dashed lines. Test a small gap only where opposing directions are actually present.

*Check* — Users identify the source and destination faster without inventing connections. Remove if ambiguity rises.

**30 · Use one local spiral per real community · 8/10**

Trial · Effort M · medium risk

Preserve existing hubs, depth and free space for Magnetic. Order a hub’s immediate neighborhood by stable identity and measured proximity. Try a loose winding only where connected nodes actually form a group.

*Check* — Compare hub location, name finding and two-hop tracing at equal zoom. Reject if proximity is mistaken for an edge.

**31 · Reserve a quiet opening without wasting the center · 8/10**

Trial · Effort M · medium risk

The center must accommodate Magnetic, workers and labels. Compare the current opening to the projected size of the active group plus one text line. Keep the opening stable during orbit.

*Check* — Across Top, Side and a narrow split, reduce crossings through worker labels without pushing knowledge offscreen.

**32 · Reduce unnecessary bundling near a selection · 8/10**

Trial · Effort M · medium risk

A bundle helps overview but can make detailed tracing ambiguous. Measure a short separated segment at a selected junction. Preserve visible branch identity before and after the split.

*Check* — A user can trace direction and count distinct branches without opening the history for every trial.

**33 · Avoid rerouting stable trunks during unrelated updates · 7/10**

Code · Effort M · low risk

Retain the component signature cache. Track invalidation on changes of endpoints, widths and recorded IDs. Keep paint-only changes out of the geometry rebuild.

*Check* — A new receipt changes its component. Independent trunks and the camera remain stable.

**34 · Use a local ordering for dense peripheral leaves · 6/10**

Trial · Effort M · medium risk

Compare the current force layout with stable radial ordering of leaves under one real hub, keeping distances and links interpretable.

*Check* — Improve recognition after refresh. Reject a longer average trace time or an implied ordering that the data cannot support.

**35 · Defer global bundling and a forced spiral · 3/10**

Trial · Effort L · high risk

A single spiral would compete with real depth, displace stable neighbors and suggest flow between independent groups. A global bundler can make unrelated edges look shared.

*Check* — Revisit only if local methods cannot meet the path accuracy and stability targets.

### Main, glass and Inspectors

**36 · Give glass a real backdrop · 10/10**

Observed · Effort S · low risk

The Main wall used to cover flat paint in the normal split. Preserve the single, camera-aligned graph paper under it. Retain resize first, then overlap at the workspace minimum.

*Check* — With blur set to zero the paper is visible through Main. At the chosen blur the same lines soften without a duplicate strip.

**37 · Use one optical definition for Main and Inspector · 10/10**

Observed · Effort S · low risk

Match Smoke color, transmission and blur at the shared workspace level. Use a subtle edge reflection, with independent dark reading surfaces for text. Keep controls usable at zero reflection.

*Check* — Compare computed fills and blur before a drag, during a drag, after reopening and after reload. Check the reduced-transparency alternative separately.

**38 · Use a tall right-edge starting geometry for graph details · 9/10**

Observed · Effort S · low risk

Use one shared graph Inspector. Its first opening fits the right edge, while deliberate moves and resizes remain personal choices. Keep it independent from graph and table dimensions.

*Check* — In the observed 959 × 541 viewport the panel was 300 × 496 CSS pixels with 5 px at the right. Check narrower windows and large text.

**39 · Render tabular agent comparisons as real tables · 9/10**

Observed · Effort M · low risk

Main displayed pipe-separated Markdown in a financial comparison. Use the existing message renderer to present contained tables with header cells and selectable text. Preserve the original message.

*Check* — A ticker, strategy, amount and drawdown stay aligned at two pane widths. Long content scrolls inside the table.

**40 · Keep a reading position when replies arrive · 9/10**

Code · Effort S · low risk

Preserve the existing jump-to-latest action. While reviewing older content, show a quiet unread cue and avoid auto-follow until the reader returns.

*Check* — Append a long answer while scrolled up. The same text stays under the pointer and one action returns to the latest response.

**41 · Identify what a chat status actually proves · 9/10**

Observed · Effort S · low risk

Make submitted, received, running, answered, failed and unknown outcomes distinguishable with concise wording in the existing result area. Never infer completion from a queued task.

*Check* — An uncertain delivery cannot appear as a successful operation or silently prompt a duplicate submission.

**42 · Return focus to the initiating element · 8/10**

Code · Effort S · low risk

Escape can return to the edge grip. When a person opens via a star or keyboard action, prefer the initiating item if it still exists.

*Check* — Open a worker, change a setting and dismiss. Tab resumes from the original worker or a predictable accessible control.

**43 · Keep controls reachable without a drag · 8/10**

Code · Effort M · low risk

The Main splitter and floating panel have different keyboard behaviors. Use directional keys for resizing, Enter for the existing collapse and restore action, and a simple pointer alternative to dragging.

*Check* — Reach three sizes using only the keyboard, then only clicks, while preserving the unsent draft and active selection.

**44 · Give narrow targets a larger invisible hit area · 8/10**

Code · Effort S · low risk

The collapsed wall tab is 18 px wide without a caption. Preserve its shape and audit target spacing and overlaps before increasing the interactive area inward.

*Check* — At large text and touch sizes a nearby range handle or node is never activated instead of the grip.

**45 · Improve long-name reading inside narrow drawers · 8/10**

Observed · Effort M · low risk

Stack a field label over its input when available space would force a three-line label. Allow titles to wrap. Keep a single primary scrolling surface.

*Check* — At 260 px, search, tabs, evidence and action buttons remain accessible without horizontal overflow.

**46 · Make the role of Reduce transparency clear · 8/10**

Code · Effort S · low risk

Keep the explicit accessibility mode and system preference authoritative. Show why transparency sliders have no visible effect when the OS overrides them.

*Check* — Reduced transparency is legible at maximum transmission. Switching the OS preference back restores the previous user values.

**47 · Evaluate a small range of Smoke settings · 7/10**

Trial · Effort S · low risk

Try the selected 78% transmission, density 9, 3 px blur and 58% reflection against the existing default and extreme values. Judge actual text contrast and context visibility.

*Check* — Text remains legible over the brightest mark, the darkest area, and the same surface while moving. Keep project preferences separate.

### Trading, Optimizer and spreadsheets

**48 · Keep campaign scope and annual comparison distinct · 10/10**

Observed · Effort S · low risk

A 1,400-result campaign can be complete inside a 1,872-pair annual comparison. Show the exact market set, roster, window and study identity on demand.

*Check* — Read one campaign and the annual comparison. Both have a defensible numerator and denominator and agree with Quant.

**49 · Show actual session coverage before comparing profits · 10/10**

Observed · Effort S · low risk

Seven of the eighteen five-minute histories have fewer than 250 sessions across their strategies. Use the existing row detail to disclose missing sessions. Never treat them as flat returns.

*Check* — A 199-session result and a 250-session result can be distinguished without inspecting the database.

**50 · Separate no fills from no closed trades · 10/10**

Observed · Effort S · low risk

In the audited Swing results, 250 pairs had no closed trades and 132 had no fills. Provide an unambiguous open-position state and keep marked and realized figures distinct.

*Check* — A buy-and-hold run with a position and no sales is distinguishable from a bot that never entered.

**51 · Prove that agent, table and chart address one result · 10/10**

Code · Effort M · low risk

Retain the same study and solution identifiers in tool results and existing drill-down actions. Carry engine identity, fee model and cutoff with the selection.

*Check* — One ID opens the same ticker, bot, chart and dollar amounts after a refresh. A wrong project cannot open it.

**52 · Make partial and failed studies visible at their scope · 9/10**

Code · Effort M · low risk

Show only the current run’s progress during execution. Present paused, failed, excluded, incomplete and unavailable separately in study details.

*Check* — A retry cannot erase or relabel an earlier failure. The idle graph contains no oversized counters.

**53 · Find hidden filters without another toolbar · 9/10**

Code · Effort S · low risk

Use a quiet indicator in the affected column header. Keep the graph contribution count separate from matching rows and provide the filter value on focus.

*Check* — Sorting and filtering preserve the checked population. Clearing the last checkbox leaves an empty selection.

**54 · Make matrix navigation practical at full size · 9/10**

Code · Effort M · medium risk

The matrix builds one button per receipt. Use roving keyboard focus with arrow navigation, Home and End, keeping native row and column headers.

*Check* — A user can enter and leave a 104 × 18 matrix in a predictable number of Tab presses and select by keyboard.

**55 · Read matrix values aloud with their units · 9/10**

Code · Effort S · low risk

Cell accessible names contain a raw receipt ID. Lead with ticker, bot, measurement, formatted value and selection. Leave the exact identifier available in details.

*Check* — A screen reader distinguishes a measured zero, a missing cell, a disabled cell and a checked loss.

**56 · Keep visible dates separate from the profit filter · 8/10**

Code · Effort S · low risk

Preserve independent date and color ranges. Give each thumb a formatted accessible value, including units, and keep chronological keyboard order when ranges narrow.

*Check* — Adjusting only the profit range leaves dates, capital and the underlying checked set untouched.

**57 · Clarify repeated purchases and peak funding · 8/10**

Code · Effort S · low risk

Use the existing column descriptions to distinguish repeated deployment from peak occupied principal and from projected portfolio capital.

*Check* — The IRDM example shows $282,488.20 of purchases and $81,989.62 peak committed without suggesting two conflicting balances.

**58 · Validate virtualized rows under text scaling · 8/10**

Code · Effort M · medium risk

The sheet calculates visible rows in 34-pixel steps. Verify this against actual heights after zoom, wrapping, expansion and column resizing.

*Check* — The last row remains reachable and the correct checkbox toggles at 200% text zoom and on a narrow split.

**59 · Complete the keyboard behavior of the existing tabs · 8/10**

Code · Effort S · low risk

Keep Tickers, Bots, Backtests and Matrix bound to the same selection. Support arrow-key movement among tabs with one tab stop in the strip.

*Check* — Move from a ticker to a bot and back without losing exceptions, sorting or focus.

### Shared shell and operating states

**60 · Make the active destination consistent on the rail · 9/10**

Code · Effort S · low risk

Some items expose pressed state while others rely mainly on color. Use the same selected semantics and a quiet non-color cue across workspaces.

*Check* — Identify the current location without color, then change it by keyboard and verify the exposed state.

**61 · Make errors specific to the action that failed · 9/10**

Code · Effort S · low risk

Distinguish access denied, missing data, timeout and unavailable tools. Show the affected operation and a safe next step in the existing status area.

*Check* — A failed read never says the study does not exist. An uncertain write does not offer blind retry.

**62 · Keep Project actions visually separate from destructive controls · 9/10**

Code · Effort M · medium risk

Project selection and deletion are near one another in the list. Increase separation and state the exact project name at confirmation. Reuse existing deletion protections.

*Check* — A hurried tap can change projects without initiating a deletion. Cancel returns focus to the same row.

**63 · Apply one focus treatment across surfaces · 8/10**

Code · Effort M · low risk

Keep visible keyboard focus in the rail, composer, graph tools, splitters and drawers. Ensure a floating drawer cannot hide the next focused control.

*Check* — Trace a full keyboard route from Main through graph settings, an entity, the sheet and back.

**64 · Keep one instruction per gesture · 8/10**

Code · Effort S · low risk

Match the terminology used by tooltips, screen-reader descriptions and actual controls. Use the same verbs for opening, showing relationships and viewing details.

*Check* — Ask a first-time user to find a relationship without a tour. They should see the same word in the command and the result.

**65 · Test narrow, wide and high-zoom workspaces · 8/10**

Trial · Effort M · low risk

Combine a long query, a large sheet and a narrow drawer. Distinguish the intentional canvas scroll region from a second page-level scrollbar.

*Check* — At several widths the composer, side tab and both divider grips remain reachable.

**66 · Validate performance while two panels are moving · 8/10**

Code · Effort M · medium risk

Measure drag, pan and range playback under real compositor load. Capture long frames, input delay and idle CPU separately. Do not infer responsiveness from build times.

*Check* — At equal data volume, retain the change only if interaction latency and dropped-frame counts improve.

**67 · Make temporary versus saved appearance settings visible · 7/10**

Code · Effort S · low risk

The existing film controls report storage failure. Verify the indication survives leaving Projects and switching between projects. Keep user-level preferences scoped.

*Check* — Simulate unavailable storage in an isolated environment. A temporary choice is never described as saved.

**68 · Prioritize action-specific empty states · 7/10**

Trial · Effort S · low risk

A blank graph, empty table and not-yet-loaded account communicate different conditions. Keep their messages short and show a next action only when available.

*Check* — With a disconnected provider, disabled source or empty selection, users identify the cause without reading a log.

**69 · Check that each workspace restores the right level of state · 6/10**

Trial · Effort M · medium risk

Preserve the existing per-project selections and drawer dimensions. Test Back and refresh separately. Do not multiply persistent stores to save incidental hover or gesture states.

*Check* — Return to each workspace after navigating away. Unsaved work, explicit saved preferences and transient focus are distinguishable.
