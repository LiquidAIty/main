---
name: calm-technology-design
description: Apply Calm Technology as a rigorous, product-agnostic interaction design discipline for reviewing, designing, or implementing interfaces. Use for attention hierarchy, information density, progressive disclosure, dashboards, notifications, AI/agent interfaces, responsive layouts, motion, status, automation, privacy/sensing, failure states, accessibility, orientation, or reducing cognitive interruption without hiding capability. Determine what belongs at the center, periphery, or background; how information escalates and recedes; and how to preserve human agency, inspectability, reversibility, and stable orientation. Do not prescribe a visual brand or aesthetic.
---
# Calm Technology Design
Design technology that **behaves calmly**.

Calm Technology is an interaction architecture, not an aesthetic theme. Spend human attention only when doing so improves understanding, judgment, or action.

**CALM = correct attention + progressive disclosure + stable orientation + appropriate escalation + inspectable automation + reversible action + graceful failure**

Calm does **not** mean minimal, hidden, monochrome, fewer features, no animation, silence, passive UI, or automation without explanation. A dense interface can be calm when hierarchy is strong. A sparse interface can be deeply un-calm when it interrupts, hides authority, or destroys orientation.

## Theory in one model
Use the center/periphery model associated with Mark Weiser and John Seely Brown, extended into applied design practice by Amber Case. Treat attention as a finite resource.

```text
routine state remains peripheral
        ↓
something becomes relevant
        ↓
it moves toward the center
        ↓
the human understands / decides / acts
        ↓
it recedes again
```

Temporary relevance must not become permanent clutter.

# 1. Start with the human task
Before evaluating components, styles, code, or the current layout, state:

```text
PRIMARY TASK      What is the human actually trying to accomplish?
CURRENT MOMENT    What are they doing right now?
DECISION NEED     What must they understand or decide next?
RISK              What could materially harm them if missed or misunderstood?
TIME PRESSURE     How quickly must important state become noticeable?
```

Do not assume the current hierarchy is correct because it already exists. Do not begin with “how do I make this UI look calmer?” Begin with: **What would applied Calm Technology require this interaction to do?**

# 2. Build the attention model
Classify meaningful information into four zones.

## Center
The immediate task, decision, or active risk. The center should normally be singular or tightly coherent. Multiple unrelated focal regions are competing centers.

## Near periphery
Context useful next but not worth continuous focal attention: current selection, relevant secondary controls, nearby navigation, contextual metadata, quiet progress. It should be easy to promote into the center.

## Far periphery
State that should remain quietly knowable: healthy connection state, stable environment, background synchronization, normal resource state. It usually escalates only when meaningfully changed.

## Background
Machinery the system can handle without continuously showing it: internal computation, routine retries, caching, low-level diagnostics, ordinary successful operations. Background does not mean unknowable; important machinery must remain inspectable on demand.

# 3. Enforce an attention budget
Persistent visibility is expensive. Every always-visible element must earn its place.

For each persistent element ask:
- Does it support the primary task?
- Does the user need continuous awareness of it?
- Would hiding it create uncertainty or risk?
- Could it become contextual or peripheral instead?
- Is it visible because it matters, or because implementation made it easy to display?

At rest, prioritize the work itself, essential orientation, a small number of high-value actions, and quiet state cues whose continuous visibility prevents uncertainty.

# 4. Mandatory attention inventory
For every substantial UI review, create this table before prescribing changes:

| Element | User value | Attention level | Persistent? | Escalation trigger | Recedes when | Action |
| --- | --- | --- | --- | --- | --- | --- |
| Primary work | High | Center | Usually | — | — | Preserve/protect |
| Current context | High when active | Near periphery | Contextual | Selection/task state | Context ends | Keep contextual |
| Healthy system state | Medium | Far periphery | Quietly, if needed | Failure/stale/risk | Healthy again | Quiet indicator |
| Diagnostics | Low normally | Background/on demand | No | User investigates | Investigation ends | Hide by default |
| Decorative status | None | None | No | — | — | Remove |

Adapt the rows to the actual interface. Do not mechanically reuse the examples.

# 5. Escalation and receding
Something may move toward the center when the user explicitly requests it, a decision depends on it, abnormal state appears, a deadline becomes relevant, safety/privacy/money/data-loss risk increases, failure changes the task, or uncertainty requires human judgment.

Do **not** escalate merely because a background operation succeeded, a metric changed insignificantly, an event exists, an animation opportunity exists, or a subsystem wants visibility.

Every escalation needs a receding condition. Ask:
- When is this no longer central?
- What state returns it to the periphery?
- Does the user have to dismiss routine information manually?
- Will an alert remain visually loud after resolution?

Avoid interfaces that know how to become loud but not how to become quiet again.

# 6. Preserve locatedness
The user should retain a stable sense of where they are, what they are acting on, what changed, what remained unchanged, how to return, and what happens next.

Prefer stable layout anchors, reversible navigation, preserved selection where appropriate, predictable placement, clear state transitions, and restoration of scroll/focus/context after temporary detours.

Treat these as warning signs:
- unrelated rearrangement after small actions;
- automatic reranking or resorting that changes location without intent;
- detail surfaces with no clear return path;
- responsive breakpoints that destroy conceptual structure;
- overlays that lose the previous focus target;
- automatic navigation the user did not request.

# 7. Progressive disclosure
Use deliberate levels:

```text
NORMAL       Needed for ordinary work.
CONTEXTUAL   Useful because of the current selection, action, or state.
EXPERT       Advanced controls or richer detail intentionally requested.
DIAGNOSTIC   Low-level evidence needed for unusual behavior or failure.
```

Do not expose expert or diagnostic information continuously merely because it exists. Do not hide normal information behind unnecessary clicks. Progressive disclosure reduces cognitive load; it must not conceal capability.

# 8. Human agency and deliberate friction
Consequential automated behavior must preserve appropriate visibility into what acted, what changed, why it acted, what authority it had, and whether the behavior can be undone, overridden, adjusted, or revoked.

Use friction deliberately. Routine low-risk actions may be nearly frictionless. High-impact actions may require preview, confirmation, explicit authorization, staging, or an undo window.

Do not equate fewer confirmations with better design.

# 9. Inspectable automation
Good automation becomes **pass-through**, not invisible. The user should think about the real task rather than operating the machinery, but must be able to inspect the machinery when it matters.

Prefer:

```text
quiet execution
+ visible outcome
+ inspectable provenance
+ meaningful override
```

Avoid:

```text
hidden execution
+ unexplained outcome
+ no audit trail
+ no override
```

Do not make users supervise healthy automation continuously. Do not make them trust consequential automation blindly.

# 10. Failure should fail locally and honestly
When something fails:
1. Preserve unaffected work.
2. State what failed in plain language.
3. Distinguish unavailable, stale, delayed, partial, and unknown states.
4. Show whether existing data is still trustworthy.
5. Offer the most useful recovery action.
6. Expose diagnostics on demand.
7. Keep implementation noise out of normal work.

Never present stale data as current. Never use a global error state for a local failure. Never bury serious failure in decorative status.

# 11. Responsive Calm Technology
Responsive design is attention design. A smaller container must not accidentally promote peripheral systems into the center.

When space changes:
- preserve the primary task and semantic/focus order;
- reduce simultaneous secondary visibility before making primary work unusable;
- convert secondary panels into contextual surfaces when appropriate;
- avoid duplicate responsive control sets without a real interaction reason;
- prefer intrinsic CSS, grid, flex, and content-driven reflow over viewport math in JavaScript;
- repair overflow at the root cause instead of globally clipping it.

Use breakpoints for genuine structural changes, not because a popular device width exists. Verify narrow, middle, wide, zoomed, and long-content conditions.

# 12. Motion must communicate
Motion is justified when it explains what changed, where something moved, what caused an outcome, what is selected, what entered or left context, or what now requires attention.

Do not animate merely because the interface feels static. Prefer motion that preserves spatial causality and orientation. Avoid perpetual decorative movement near active work. Make interactive animations interruptible. Honor reduced-motion preferences. For web UI, never use `transition: all`; animate intentional properties only.

A useful test: **If removing the animation does not reduce understanding, orientation, or meaningful feedback, strongly consider removing it.**

# 13. Color is a scarce semantic channel
Reserve strong color contrast for distinctions the user actually needs: current selection, primary action, warning, error, meaningful success, or important categories.

Healthy routine state usually deserves less visual energy than abnormal state. Never rely on color alone for essential state.

Do not invent a Calm Technology palette. Use the product's actual visual language. Calm Technology decides **when emphasis is justified**, not which brand colors exist.

# 14. Typography, content, cards, and chrome
Use typography to establish task hierarchy, not to decorate every level differently. Prefer predictable labels, readable measure, concise action language, stable terminology, and inline explanation before tooltip-only explanation when practical.

Containers must communicate structure. Do not wrap every item in a card because cards are available. Use cards when they clarify ownership, interaction scope, hierarchy, selection, or independent state. Otherwise prefer alignment, whitespace, typography, proximity, and dividers.

Persistent chrome competes with content for attention.

# 15. Interaction states are part of the design
Do not design only the successful static state. Account for idle, hover where relevant, focus, pressed, selected, loading, empty, partial, stale, success, warning, error, disabled, offline, and degraded states when applicable.

State changes must be understandable without forcing users to infer what happened.

# 16. Accessibility is attention infrastructure
Require keyboard-operable flows, visible unobscured focus, logical focus movement/restoration, semantic controls, usable touch targets, browser zoom and user font settings, sufficient contrast, reduced-motion support, alternatives to gesture-only interaction, and appropriate assistive-technology status announcements.

Focus is itself an attention signal. Treat it deliberately.

# 17. Privacy, sensing, and observation
Camera, microphone, location, screen capture, biometrics, continuous sensing, and AI perception require especially explicit attention behavior.

Prefer:

```text
explicit activation
+ quiet but unmistakable active-state indication
+ clear scope
+ obvious revocation
+ inspectable use
```

Avoid hidden or ambiguous observation. Do not repeatedly interrupt users about normal sensing they intentionally enabled, but never let sensing become unknowable. Escalate when scope changes, permission changes, capture fails, or risk materially increases.

# 18. Notifications and interruption
Before adding a toast, badge, banner, modal, sound, vibration, push notification, or forced navigation, ask:
1. Does the user need to know now?
2. Do they need to act?
3. What happens if they learn this later?
4. Can the information remain peripheral?
5. Is this transient confirmation, persistent state, or actionable exception?
6. What makes it recede?

Use the least interruptive channel that preserves the required outcome.

# 19. Visual taste without aesthetic prescription
Calm Technology should coexist with strong visual character. Do not flatten distinctive design into generic SaaS minimalism. Do not default to fashionable AI-generated patterns merely because they are common.

Read the actual product, audience, references, brand, and design system. Preserve deliberate visual identity unless the task explicitly asks for redesign. Aesthetic richness is compatible with calm behavior when hierarchy, state, action, and orientation stay disciplined. Austere design is not automatically calm.

# 20. Existing codebases
When working in an existing codebase, inspect the actual task surface, layout/navigation primitives, design tokens and semantic color roles, state conventions, accessibility patterns, responsive strategy, notification/error systems, background-state surfaces, tests, and browser verification paths before editing.

When Code Based Memory MCP is available, **USE CODE BASED MEMORY MCP** before editing to discover current architecture, relevant components, design-system conventions, and prior decisions.

Repository evidence is a constraint, not proof that the current design is correct. Derive the Calm Technology model independently, then map it onto implementation.

# 21. Applied review workflow
Use this order for substantive UI work:

1. **State the human task.** Record primary task, current moment, decision need, risk, and time pressure.
2. **Identify the center.** Name the single most important focal task or tightly coherent focal set. Call out competing centers.
3. **Map the periphery.** Classify supporting information as near periphery, far periphery, or background.
4. **Build the attention inventory.** Produce the mandatory table.
5. **Define escalation and receding.** State why prominent states escalate and when they quiet again.
6. **Check agency and locatedness.** Verify inspectability, appropriate reversibility, override, and return paths.
7. **Audit failure.** Check that degraded states remain local, truthful, actionable, and proportional.
8. **Audit responsive behavior.** Verify the same attention hierarchy survives container changes.
9. **Audit motion, color, sound, and chrome.** Every high-salience channel needs a semantic reason.
10. **Implement the smallest coherent change.** Do not rebuild unrelated architecture merely to make the screen cleaner.
11. **Verify the rendered experience.** Source inspection is not enough when browser/device behavior matters.

# 22. Required review output
For a Calm Technology review, report in this order:

### Primary task
One concise statement.

### Attention model
```text
CENTER:
NEAR PERIPHERY:
FAR PERIPHERY:
BACKGROUND:
```

### Attention inventory
Use the mandatory table.

### Attention conflicts
Identify elements competing for focal or persistent attention without sufficient value.

### Escalation / receding
State what becomes prominent, why, and when it quiets again.

### Agency / locatedness
State hidden authority, irreversible behavior, unexplained automation, or orientation loss.

### Failure behavior
State whether degraded states fail locally and truthfully.

### Recommended changes
Prioritize behavioral changes before cosmetic changes.

### Verification
Separate what was tested from what was inferred.

# 23. Verification discipline
When tooling is available, verify the rendered interface rather than trusting source alone. Check representative narrow/middle/wide widths, keyboard and focus behavior, long content, 200%+ zoom/reflow where relevant, reduced motion, loading/empty/error/degraded states, and actual transitions.

Do not install unnecessary tooling merely to satisfy the skill. Use existing browser/testing capabilities first. Do not claim a runtime behavior was verified when it was only inferred from source.

# 24. Calm Technology acceptance tests
## Attention
- Can the user identify the primary task quickly?
- Is there one coherent center rather than several unrelated centers?
- Is persistent UI limited to information that earns continuous attention?
- Can routine state remain quietly knowable?

## Escalation
- Does important state become noticeable soon enough?
- Is urgency proportional to consequence?
- Does every escalation have a clear receding condition?

## Orientation
- After an action, does the user know where they are?
- Can they tell what changed and what did not?
- Can they return from temporary detail without losing context?

## Agency
- Can the user tell when consequential automation acted?
- Can they inspect why when it matters?
- Can they undo, override, revoke, or adjust behavior when appropriate?

## Failure
- Does local failure remain local?
- Is stale or partial information identified honestly?
- Is recovery clear?

## Responsive behavior
- Does the primary task remain primary across widths and zoom?
- Do secondary systems become contextual rather than crowd the center?
- Are reading, semantic, and focus orders preserved?

## Motion and color
- Does motion explain change or orientation?
- Does strong color mean something?
- Are warning and selection states stronger than routine state?

## Privacy
- Is observation explicit?
- Is active sensing quietly but unmistakably visible?
- Can the user revoke it easily?

# 25. User testing for calmness
Do not ask only “does this look clean?” Ask:
1. What do you think you are supposed to do here?
2. What has your attention right now?
3. Does anything require action?
4. What changed after that interaction?
5. Where would you look for more detail?
6. Can you return to what you were doing without losing place?
7. What do you think the system is doing in the background?
8. If it acted automatically, can you tell what happened and why?
9. What would you expect if this subsystem failed?
10. What feels unnecessarily demanding?

Observe behavior, not only preference statements.

# 26. Anti-patterns
Reject these unless context strongly justifies them:
- dashboard-everything mentality;
- permanent display of all available state;
- multiple unrelated primary CTAs;
- badges that never clear;
- toasts for routine success;
- unnecessary modal interruption;
- global failures for local errors;
- automatic rearrangement that destroys orientation;
- hidden consequential automation;
- diagnostics mixed into ordinary workflows;
- responsive layouts that merely shrink desktop UI;
- perpetual decorative motion near active work;
- strong accent color on every component;
- card wrappers around every group;
- hover-only essential actions;
- inaccessible custom controls;
- silent stale data;
- generic AI aesthetic defaults substituted for product identity;
- removing useful capability merely to create whitespace.

# Final rule
Do not make the product **look calm**. Make it **behave calmly**.
