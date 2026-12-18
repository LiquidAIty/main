---
name: liquidaity-calm-tech
description: Apply Calm Technology, pass-through design, attention-aware interaction, and human-agency principles to LiquidAIty UI/UX and agent behavior. Use when designing or reviewing graphs, Cards, inspectors, notifications, agent/tool/model automation, WorldView, trading surfaces, status systems, focus flows, or other LiquidAIty interaction behavior.
---

# LiquidAIty Calm Technology

Use Calm Technology as an interaction architecture, not as an aesthetic theme.

The goal is to let LiquidAIty carry large computational complexity while imposing the smallest practical attention cost on the human. Computation may be deep; interaction should remain legible, quiet, reversible, and under human control.

## Required first step

**USE CODE BASED MEMORY MCP.**

Before proposing or editing LiquidAIty behavior:

1. Use Code Based Memory MCP to inspect the current implementation, relevant symbols, prior decisions, and nearby invariants.
2. Reuse existing architecture and terminology instead of creating parallel systems.
3. Distinguish an intended design rule from what is actually implemented.
4. Preserve accepted behavior unless the user explicitly requests a change.
5. Do not introduce a new abstraction merely because Calm Technology provides a useful vocabulary for an existing one.

Read only the code and project context needed for the task. Do not perform a ritual full-repo read.

## Core model

Treat human attention as a limited system resource.

A calm interaction should normally move through this sequence:

`periphery -> relevance detected -> center -> human action/control -> periphery`

Do not equate calm with hidden, silent, minimal, or passive.

A system is calm when it:

- keeps routine state in the periphery;
- moves important state into focus at the right time;
- lets the human intentionally bring peripheral state to the center;
- makes automation inspectable and overridable;
- preserves orientation when moving between levels of detail;
- escalates strongly when urgency genuinely requires it;
- degrades gracefully when automation, models, tools, networks, or data fail.

## Historical/theoretical basis

Use these ideas as the conceptual foundation, not as requirements to imitate old interfaces.

### Ubiquitous computing

Mark Weiser's 1991 ubiquitous-computing vision treated mature computation as something woven into ordinary activity rather than a single machine demanding continuous focus.

The useful lesson for LiquidAIty: the user should primarily attend to the work, decision, market, research question, or project—not to the machinery of agents, models, context assembly, graph traversal, and tool routing.

### Center and periphery

Mark Weiser and John Seely Brown's Calm Technology work in 1995-1996 defined the key interaction as movement between the center and periphery of attention.

Peripheral information is not unimportant. It is available without requiring continuous focal attention. When something becomes important, the person can recenter it and gain control.

For LiquidAIty, treat this as a first-class interaction primitive.

### Locatedness

A calm system helps the user remain oriented: what is happening, what just happened, what changed, and where they are in the system remain understandable without reconstructing state from scratch.

Preserve spatial and semantic continuity where possible.

### Amber Case's principles

Use Case's eight principles as heuristics:

1. Require the smallest possible amount of attention.
2. Inform and create calm.
3. Make use of the periphery.
4. Amplify the best of technology and the best of humanity.
5. Communicate without assuming speech is required.
6. Still work when parts fail.
7. Use the minimum technology needed to solve the problem.
8. Respect social norms and context.

These are not a checklist requiring every feature to satisfy every principle.

### Pass-through technology

Prefer interfaces that let the user focus through the tool onto the actual task.

Do not pursue literal invisibility. Hidden automation can destroy agency because the user cannot tell what acted, why it acted, or how to recover when it fails.

A good LiquidAIty automation may be quiet, but it must remain inspectable.

### Cybernetic feedback

Treat LiquidAIty as a human-machine feedback system rather than an autonomous replacement for human judgment.

Good loops expose useful state, accept correction, incorporate human choices, and improve the next action without forcing the human to manage every internal step.

### Design as governance

Every default, lock, routing rule, hidden state, disabled action, and irreversible transition changes what the user can do.

Prefer architectures that preserve meaningful choice and reversibility. Distinguish:

- rules;
- defaults;
- suggestions;
- automatic actions;
- rules for changing the rules.

Do not silently convert a default into a constraint.

## LiquidAIty interpretation

### Main and Cards

Keep the user's primary task central.

- Main is the primary conversational surface, not a dashboard for every subsystem.
- Stable Card roles should reduce relearning.
- Show Card-specific controls only where they are useful.
- Do not expose internal orchestration merely to prove that orchestration exists.
- Do expose enough state to answer: what is acting, on what, and under whose authority?

The current universal Card architecture is not a reason to add more Cards. Calm Technology favors the minimum structure that preserves meaningful capability.

### ThinkGraph and KnowGraph

Treat graph memory as ambient cognitive infrastructure.

Default behavior should provide useful local context without forcing the user to browse the entire graph.

Prefer:

- bounded neighborhoods;
- progressive disclosure;
- stable local layouts;
- on-demand evidence;
- clear source/provenance cues;
- explicit transitions from overview to detail.

Avoid:

- graph explosions;
- automatic recentering without intent;
- layout churn that destroys orientation;
- re-ranking during actions that the user understands as spatial navigation;
- presenting every possible relationship at once.

### Focus, Expand, and Back

Interpret these as attention-state transitions.

**Focus**

- Move a selected node from periphery to center.
- Fresh JevFocus reranking is allowed because the user explicitly requested a new center of attention.
- Keep the chosen node as the center.
- Bound the neighborhood.

**Expand**

- Release center gravity and reveal the existing mutual neighborhood.
- Do not rerank, recompute, reclassify, reweight, or refetch merely because the user expanded the view.
- Preserve continuity with the previous state.

**Back**

- Restore the previous saved local view.
- Prefer restoration over reconstruction.

These rules support locatedness: users should not feel the floor move because they asked to look around.

### Think / Know / Both

Use provenance as peripheral information.

- Think and Know distinctions should remain visible without dominating the graph.
- Blue = Think, Orange = Know, Both = dual/Solarpunk only where this convention already applies.
- Do not rely on color alone; preserve labels, icons, shapes, tooltips, or other accessible cues where needed.
- Selecting Think or Know may change the evidence lens and local presentation, but should not silently mutate the underlying graph or lock future Focus behavior unless explicitly specified.
- Focus returns to BOTH eligibility unless the user has explicitly chosen a different invariant.

### Jev

Jev is a strong fit for Calm Technology if it reduces maintenance rather than becoming another thing the user must manage.

#### Pre-Main attention

Preload only task-relevant graph context.

Do not flood the prompt merely because more memory exists.

The success metric is not maximum retrieval. It is sufficient context with minimal cognitive and token burden.

#### JevFocus

Use explicit Focus as the permission boundary for fresh local reranking.

Do not let background relevance updates cause visible graph instability.

#### Top-2 Think + Top-2 Know

Treat these as an attention budget, not a quota.

Load up to two useful Thinks and up to two useful Knows when available. Do not force four blocks when fewer are relevant.

#### Auto-select model

Auto-selection should be quiet but inspectable.

When Jev router is enabled:

- choose among authorized model options;
- show the selected model in a low-attention status location;
- allow the user to turn auto-selection off and use the saved model;
- do not require the user to understand the routing machinery to complete ordinary work;
- make the reason available on demand when practical.

Do not make model selection literally invisible if it prevents diagnosis or agency.

#### Auto-tools

When Auto-tools is enabled:

- select only from that Card's authorized tool list;
- use the minimum useful set;
- expose selected/used tools in compact run evidence or an inspectable status surface;
- do not add tools or permissions as a side effect of automation;
- preserve manual override.

Automation should save attention, not create a scavenger hunt when something goes wrong.

#### Result fulfillment score

Treat the fulfillment score as diagnostic peripheral information.

- It may travel with the completed pair/result into later ThinkGraph processing as designed.
- Do not turn it into a gamified centerpiece.
- Surface detail when the user inspects quality, disagreement, or failure.
- Keep the score subordinate to the actual answer and evidence.

### AttentionGraph

LiquidAIty's AttentionGraph is not the same thing as Amber Case's attention graph.

Case's attention graph models how much human attention a product captures over time.

LiquidAIty's AttentionGraph materializes graph nodes/edges based on attention/relevance.

Use the conceptual overlap carefully:

- keep the LiquidAIty data structure and semantics unchanged unless the task explicitly changes them;
- use Calm Technology to evaluate what the materialized graph asks the human to notice;
- do not rename or redesign the existing AttentionGraph merely to mirror Case's terminology.

When useful, reason about a separate **human attention budget** without creating a new persisted graph unless the user requests one.

### Magnetic and Team

Keep execution state ambient until it needs intervention.

Prefer compact states such as:

- idle;
- working;
- waiting on dependency;
- needs decision;
- failed;
- completed.

Do not make agents narrate routine coordination into Main.

Escalate to the center when:

- the user must decide;
- authority is missing;
- a destructive or consequential action needs approval;
- execution is blocked;
- results materially conflict;
- a failure changes the user's next action.

### WorldView / God’s Eye

The shared global world surface strongly matches calm-tech principles when it prevents duplicate map/search surfaces.

Default to the minimum useful layers.

- Agent-used layers first.
- All available layers only on explicit request/toggle.
- Use ambient visual encoding for state.
- Avoid simultaneous animation or highlighting of unrelated feeds.
- Keep provenance and freshness inspectable.
- Let important geopolitical, weather, trading, or OSINT events escalate based on relevance/urgency rather than raw event volume.

One coherent world surface is preferable to multiple competing geospatial attention sinks when capabilities can legitimately be unified.

### Trading workbench

Calm does not mean suppressing risk alerts.

Use an escalation ladder:

`ambient -> contextual -> interruptive -> critical`

Examples:

- Ambient: session state, regime, ordinary P/L drift, forecast bands.
- Contextual: setup nearing trigger, unusual volume, calendar event approaching.
- Interruptive: order rejected, stop condition imminent, data feed degraded during an active strategy.
- Critical: risk limit breached, execution state unknown while capital is exposed, contradictory broker state.

Reserve strong visual/audio interruption for states where immediate attention changes the outcome.

Do not use identical alert treatment for information, opportunity, warning, and danger.

### Notifications and status

Prefer the least intrusive channel that communicates the required state.

Use, in rough order:

1. passive visible state;
2. ambient state change;
3. badge/status indicator;
4. contextual inline notice;
5. toast/banner;
6. sound/haptic;
7. modal/forced decision.

Do not mechanically apply this order. Urgency and context control escalation.

Avoid repeated notifications for the same unresolved state unless repetition itself is necessary.

### Failure behavior

A calm system must remain understandable when parts fail.

For models, tools, MCP servers, databases, graphs, brokers, feeds, and agents:

- identify the failed component;
- preserve unaffected capabilities;
- preserve user work/state where possible;
- expose a recovery path;
- distinguish degraded mode from successful mode;
- never fabricate successful completion;
- avoid cascading UI failure from one unavailable subsystem.

Prefer graceful degradation over global failure.

### Friction

Do not optimize for frictionlessness by default.

Add deliberate friction when it protects:

- money;
- irreversible actions;
- destructive changes;
- external communications;
- security boundaries;
- major authority changes;
- ambiguous identity/target selection.

Remove friction when it merely makes routine, reversible work harder.

## Calm audit

When reviewing a LiquidAIty feature, answer these questions before changing it:

1. What is the user's actual primary task?
2. What information deserves the center of attention right now?
3. What can remain peripheral?
4. What event should move peripheral state into the center?
5. Can the user intentionally recenter it themselves?
6. Does automation save attention, or merely hide complexity?
7. Can the user inspect why an automated action happened?
8. Can the user override or reverse it where appropriate?
9. Does navigation preserve locatedness and spatial continuity?
10. Does the feature fail gracefully?
11. Is the system asking for more technology/UI than the task needs?
12. Is the design changing user authority or merely changing presentation?
13. Is useful friction being removed from a consequential action?
14. Is low-priority state visually competing with high-priority state?

## Implementation workflow

For an implementation or refactor:

1. **USE CODE BASED MEMORY MCP** to find the existing implementation and relevant prior decisions.
2. State the primary task and current attention flow in one short internal model.
3. Identify the smallest behavior change that improves attention, agency, locatedness, or graceful degradation.
4. Preserve existing architectural invariants unless the user explicitly changes them.
5. Prefer reuse of existing status, inspector, graph, Card, and routing primitives over new components.
6. Implement the change at the narrowest correct layer.
7. Verify both the central task and peripheral states.
8. Test failure/degraded behavior when the change touches automation, tools, data, or routing.
9. Report what changed, what remained invariant, and any unresolved tradeoff.

## Anti-patterns

Reject or redesign these unless the task genuinely requires them:

- a dashboard that shows everything because the data exists;
- agent narration that competes with the user's work;
- hidden automation with no inspection path;
- automatic graph movement that destroys orientation;
- duplicate views for capabilities that belong to one shared surface;
- permanent modal attention for noncritical state;
- animation used as decoration rather than information;
- all alerts using the same urgency;
- forced voice/chat interaction when a status indicator is enough;
- adding an agent/Card/tool when an existing primitive can solve the task;
- optimizing for zero clicks when one confirming click protects agency;
- exposing raw orchestration internals as the default UX;
- hiding failure behind optimistic status;
- changing graph semantics to satisfy a visual preference;
- creating a new "Calm" subsystem instead of improving existing behavior.

## Acceptance criteria

A Calm-Tech-oriented LiquidAIty change is successful when, for the affected workflow:

- the user's primary task is clearer or unchanged;
- routine system activity requires no additional attention;
- important state remains discoverable;
- urgent state escalates appropriately;
- automation is inspectable and bounded by existing authority;
- manual override is preserved where meaningful;
- navigation does not unexpectedly destroy orientation;
- failure is legible and recoverable;
- no parallel architecture was added without necessity;
- existing LiquidAIty invariants remain intact unless explicitly changed;
- the result uses less or equal interaction complexity for equal or greater capability.

## Source anchors

Use these only when historical/theoretical verification is needed; do not browse them for every implementation task.

- Mark Weiser, *The Computer for the 21st Century* (1991): https://www.scientificamerican.com/article/the-computer-for-the-21st-century/
- Mark Weiser & John Seely Brown, *Designing Calm Technology* (1995): https://calmtech.com/papers/designing-calm-technology
- Mark Weiser & John Seely Brown, *The Coming Age of Calm Technology* (1996): https://calmtech.com/papers/coming-age-calm-technology
- Amber Case, Calm Technology principles: https://www.calmtech.institute/calm-tech-principles
- Amber Case, *Calm Technology: Principles and Patterns for Non-Intrusive Design* (2015), O'Reilly.
- Amber Case, *What It Means to Design Technology That's Pass-Through* (2023): https://www.calmtech.institute/post/what-it-means-to-design-technology-that-s-pass-through
- Amber Case, *Why We Need to Know Cybernetics* (2023): https://caseorganic.medium.com/why-we-need-to-know-cybernetics-f1dbbc4b5d8d
- Amber Case, *How Design is Governance* (2023): https://caseorganic.medium.com/

## Final constraint

Do not make LiquidAIty "look calm."

Make it **behave calmly**: deep capability in the background, relevant information at the edge, deliberate movement into focus, human agency at consequential boundaries, stable orientation, and graceful failure.
