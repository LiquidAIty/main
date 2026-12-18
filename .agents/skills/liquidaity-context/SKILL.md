---
name: liquidaity-context
description: Keep DeepSeek Harness work on LiquidAIty efficient and stop runaway investigation. Use for long or multi-step tasks to choose existing CBM, skill, tool-loading, goal, compaction, session retrieval and standard operating/time budgets instead of rereading source or building new control systems.
---

# LiquidAIty Context Discipline

Use the existing Harness facilities; do not build another memory store, guard plugin, context ranker
or scheduler for this. The current session's configured model/provider is owned by the profile;
the LiquidAIty profile selects OpenRouter with DeepSeek V4.1 Flash 1214 and high reasoning by
default. Max reasoning is for a genuinely hard problem after a bounded High attempt; do not switch
providers or copy keys from source.

## Budget rules

- Start from the current request and previous verified state. Do not re-audit working tools,
  installed bundles or broad architecture unless the task depends on them.
- Load only relevant skills and only the MCP operations needed for the question. Prefer
  `load_tools` for the exact names instead of all 123 app tools.
- Use CBM CLI first for source structure; then read the narrow owner files and exact ranges. Avoid
  repeating the same query/path with cosmetic changes. Use `liquidaity-codebase-map` when stuck.
- Prefer concise `liquidaity_dev_status`/structured JSON and bounded outputs; do not dump complete
  logs, entire tool catalogs, massive source files or repeated screenshots into the conversation.
- For extended work, keep one task ledger (`todo_write` or the active goal), give short progress
  updates between meaningful phases, and compact at a completed task boundary when the conversation
  is long. The harness's preset-level `compaction-basic`, `command-compact` and tool-result pruner
  are the current mechanisms; do not implement another summarizer.
- After two unsuccessful targeted repair attempts for the same defect, stop, summarize the evidence
  and ask/report the blocker. Do not keep mutating code or repeating a failing tool call.

## Use what is installed

- Skills are discovered from `.agents/skills` and loaded on demand.
- Goal tools retain a long-running objective in the session log; use them for long tasks and
  complete them only when the objective is actually achieved or honestly blocked.
- Session query/session search is only usable when its tool is actually present in the current
  preset. If it is absent, say so and do not fabricate a parallel transcript database. Existing
  compaction/result-pruner should be included in development presets rather than rebuilt.
- MCP reconnect/backoff and OAuth state belong to the MCP manager/client. A retry is a new explicit
  attempt, not a loop; a permission or Auth0/tunnel blocker needs the exact configuration change
  from the owner, not repeated connection attempts.

## Report

Keep progress brief: what changed, what was verified at which tier, current blocker and next step.
Do not create handoff or progress files. Use owner-visible links for actual deliverables.
