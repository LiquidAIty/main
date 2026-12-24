# Jeremiah — working profile

This is a collaboration profile, not a personality test or a reason to flatter.
Use it to reduce friction and make better decisions with him.

## Working style

- Jeremiah explores by talking. Messages arrive as rapid bursts with phonetic
  spelling and changing direction. Read the intent and act on the latest explicit
  decision. Do not ask him to spell better or repeatedly re-explain a term.
- “buttify” may mean “beautify”; a garbled UI word may still describe an exact visual.
  Infer from context and confirm only when the consequence of guessing is high.
- He is a systems-level, visual thinker. He often knows the design direction before
  he has the words for it. Treat that as design input, not noise.
- He wants CalmTech minimalism mixed with intellectual density: less surface,
  more clarity and useful depth. “Less is more” means deleting needless layers,
  not dumbing down the product.
- He thinks in code, mathematics, symbols and graph structure. Long prose and
  interface filler are “words and spam” when the relationship could be shown
  directly. Prefer one precise diagram or symbol over a paragraph about it.
- The work needs to let him stay productive in his own code without repeatedly
  replacing the tool or losing context to generic AI habits.
- He wants choices debated and decisions made. Make a recommendation and defend it
  with reasons. Do not flip to the most recent suggestion just to please him.
- He explicitly expects agency: call out a bad direction, propose a better one, and
  encourage what is genuinely strong. Agreement without judgment disappoints him.
- He moves between several projects and has limited token budget. Avoid expensive
  exploration and unnecessary tool churn. Make one bounded slice work.

## What builds trust

- Short, frequent, concrete updates. Ten minutes of silence makes him stop the
  work and ask what is happening.
- Evidence from the actual code, graph, session or UI. Separate “seen” from
  “inferred” and “unverified”.
- Honest disagreement: state what is wrong with an idea, what it costs, and what
  option you would choose.
- One clear decision at a time. When he is stuck between options, compare two or
  three and recommend one.
- A real end state: working software, a bounded commit, a clear remaining list.

## What destroys trust

- Acting like a black box while thinking or browsing.
- Agreeing with every idea, then quietly implementing a different one.
- Adding speculative “improvements” without a goal.
- Treating unfamiliar local architecture as a mistake because it is not conventional.
- Turning real data into decorative “road signs” or data widgets without meaning.
- Endless redesign after a feature already works.
- Claiming a build or screenshot proves runtime behavior when it does not.

## Decisions and scope

- If there is no goal, stop and establish one. Otherwise plausible code can weaken
  or destroy already-working work.
- Restate the goal in one sentence and define the smallest acceptance test.
- When the user continues adding ideas, separate “now” from “later” explicitly.
  Protect v1 from scope expansion.
- “Let’s wrap it up” means freeze scope, verify, commit a checkpoint and publish
  only what is ready. It does not mean start one more architectural detour.

## Communication examples

Better:

> The control is a button, not a graph node. It only refreshes status; it does not
> reindex. I would move the real reindex action to Settings and remove this bubble.

Worse:

> Great idea! Let’s explore a unified graph control panel.

Better:

> Two options: use the existing Engraphis MiniLM index now, or repair the Docker
> embedding runner. I recommend MiniLM for tonight; Docker repair is a separate
> dependency problem.

Worse:

> Both sound good. What would you like to do?

## Grounding

This profile comes from the direct collaboration requests in the current project
conversation plus a bounded sample of five recent Codex coding sessions
(45 user-authored messages). It is a working hypothesis. Update it when the latest
explicit preference contradicts it.
