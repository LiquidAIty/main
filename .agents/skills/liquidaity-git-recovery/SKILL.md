---
name: liquidaity-git-recovery
description: Review LiquidAIty working-tree changes and prepare safe checkpoints or recovery options. Use for git status/diff review, change attribution, rollback planning, and protecting unrelated work; never performs destructive recovery or commits without an explicit request.
---

# LiquidAIty Git and Recovery

## Read-only review first

Inspect the complete working tree before touching anything: `git status --short --branch`,
`git diff --stat`, and the relevant `git diff` hunks. Read the current branch and recent log for
context, not as proof of correctness. Identify changes that predate this task; leave them untouched.

Review each changed file against the current request:

- what behavior changed;
- which existing behavior must remain;
- focused proof for the change;
- unrelated or unexpected hunks to report, not silently fix.

Run `git diff --check` before calling a checkpoint clean. Never describe an index or commit as made
if only a diff review was performed.

## Checkpoint request

Only when the owner explicitly asks for a commit, branch, stage, push, or other Git mutation, perform
exactly that operation. A code-edit request does not imply permission to commit, push, branch, fetch,
merge, or stash. Do not commit unrelated dirty files. State the exact intended files and commit
message before a requested commit.

For a no-mutation checkpoint review, summarize the reviewed files, diff checks, tests, and any
unverified tiers so the owner can decide what to save.

## Recovery without collateral damage

- Never run `git reset --hard`, `git checkout --`, `git restore`, `git clean`, `git stash`, or broad
  deletion as cleanup. Never discard the owner's unrelated work to simplify a diagnosis.
- Start with read-only evidence: exact file, expected vs observed behavior, recent diff, and whether
  a recoverable backup/source exists. Preserve logs and saved data before any explicitly authorized repair.
- Recommend the smallest targeted restoration or correction. Name exact targets and consequences.
  Backup, install, database, permission, and service-restart operations need separate owner authorization.
- If the only recovery is destructive or the target is uncertain, stop and present the choice;
  do not improvise a rollback. Record the recommendation in this conversation, not a new recovery file.
