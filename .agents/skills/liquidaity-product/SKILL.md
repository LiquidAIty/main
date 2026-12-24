---
name: liquidaity-product
description: Design, explain, prioritize or review the LiquidAIty product as a durable human-AI workspace. Use for onboarding, engagement, public launch, positioning, product UI, saved agents, Projects, Builder and websites/apps shared with AI. Design comes before implementation.
---

# LiquidAIty Product

## The product in one sentence

LiquidAIty is a durable workspace where people and saved AI agents work inside the
same Project through a shared visual surface, with the tools, memory and evidence
they actually used still attached.

Read [README.md](../../../README.md) for the current implementation and
[ARCHITECTURE.md](../../../ARCHITECTURE.md) for authority. This skill explains why
the combination matters and how to present it without diluting it.

## Why this can be distinctive

Most AI software is a chat box in front of a model. History is a transcript; apps
are separate wrappers. LiquidAIty flips the surface:

- A Project is the continuing context, not a disposable conversation.
- Saved Cards give agents persistent identity, tools and roles.
- Multiple Graph types keep meaning, evidence, code and runtime relationships distinct.
- Builder turns the shared context into concrete apps, pages, prompts and artifacts.
- A website or app can be the communication surface: the human acts in the
  interface, while a persistent agent uses app tools and answers in the same place.

Call this an **inverted communication surface**: the product surface, not a separate
chat window, is where human intent and agent work meet. It is promising because it
keeps context, authority and action together. It is not proven merely by describing it.

## Design first

Before changing implementation, write the interaction in words and a small sketch:

1. Who is the person, and what are they trying to accomplish now?
2. What is the center of attention, what is context, what is secondary?
3. What does the agent contribute at that moment—information, action, an artifact, a question?
4. How can the person understand what happened, return to it, and override it?
5. What is the simplest visible result that demonstrates value?

Use Calm Technology: stable orientation, local failure, progressive disclosure,
meaningful human control. Density is allowed when it serves the work; decoration
is not. Use LiquidAIty’s liquid dark surfaces deliberately, not as a reason to add
new panels. For implementation work also load `coding-with-jeremiah` and
`ui-anti-spam`.

## Where user engagement comes from

Engagement should come from repeated usefulness, not pressure:

- **Continuity:** returning returns the Project, agents, context and unfinished work.
- **Agency:** visitors and owners can direct real work, see real actions, and revise it.
- **Discovery:** the graph exposes a useful next question or relationship.
- **Creation:** Builder turns a conversation into something the user can keep and share.
- **Showcase:** a public app or website is both a product and a live communication channel.
- **Identity:** saved agents and memory make the place feel inhabited rather than reset.
- **Recognition:** a result can be inspected, traced and shown to another person.

Measure time-to-first-value, first successful outcome, return to a Project, artifact
reuse and user comprehension. Do not use notification spam, fake urgency or engagement
counts divorced from value.

## What to publish first

Pick one end-to-end story: a person opens a Project, asks Main, sees the saved
specialist, uses Builder, and gets one concrete artifact or website interaction whose
source and execution are inspectable. A narrow, real story beats the whole architecture
diagram.

Before a mainstream release:

- give the product one plain-language promise on the first screen;
- provide a clean sample Project with no personal data or hidden setup;
- make authentication and grants visible and minimal;
- make failure states recoverable;
- remove machine-specific links and stale internal checklists from the public path;
- document a repeatable install and supported environment;
- capture one short real demo and publish the honest limits.

Do not let a broad vision hide whether the first user can succeed.

## Review standard

An implementation review is still performed by the coding agent. It must cite actual
files, graph records, session receipts and observable UI. Self-review is useful
verification, not independent validation. Keep those labels distinct.

## Do not

- Re-create session, memory or graph authority already owned by another subsystem.
- Turn the product into generic chat plus a different theme.
- Treat graphs as decorative backgrounds or generic dashboards.
- Replace the felt product with marketing prose.
- Promise that every ready-sounding feature exists; mark current, planned and unproven.
