---
name: liquidaity-deepseek-sol-loop
description: Run a DeepSeek-led discovery, repair, and deployment loop with Sol receiving only consolidated, confirmed, narrowly scoped difficult defects.
---

# LiquidAIty DeepSeek–Sol development loop

Use this procedure when a LiquidAIty task mixes broad investigation, routine fixes, deployment work, and one or more genuinely difficult implementation defects. DeepSeek owns the loop. Sol is a bounded implementer for a confirmed difficult defect, not a second planner or a general escalation route.

## 1. DeepSeek owns discovery and evidence

1. Read the current request and the repository contracts (`AGENTS.md`, `DONT.md`, and the relevant boundary contract). Establish the current branch, HEAD, dirty paths, service health, and the original user-visible symptom.
2. Use the current CodeForest/DeepGraph surface and the existing CBM CLI for a bounded structural map, then read current source and tests. A checkbox, selection, or old report is context, not permission or proof.
3. Reproduce or falsify the reported deficiency with a focused source check, test, or read-only runtime observation. Classify it: already implemented; implemented but not exposed; configuration; small defect; substantial requirement; or external dependency.
4. Preserve unrelated worktree changes and live state. Do not restart Hermes, gateways, trading services, or active agents merely to make a diagnosis pass. Keep evidence and reports in the DSH workspace, not in product graph data.

## 2. DeepSeek completes the routine path first

- Apply confirmed configuration and small source repairs directly through the existing owner and contract.
- Use focused tests, typecheck, and isolated checks. When deployment is part of the request, use the standard repository command, verify the installed artifact/receipt and the exact bundle served by the running application, and do not stop at a successful build log.
- Do not mistake a brittle verification regex for proof of an implementation defect. Verify the built artifact, installation receipt, content hash, and actual browser behavior.

## 3. Package only confirmed difficult defects for Sol

Before handing work over, DeepSeek must provide a consolidated brief containing:

- The exact observed failure/contract violation and evidence that routine fixes did not solve it.
- The bounded files, functions, or owning boundary; relevant tests; and the current branch/worktree constraints.
- The behavioral contract, must-preserve invariants, and prohibited alternatives (for example: no parallel queue, conversation store, runtime, or trading engine).
- A concrete acceptance check (focused tests plus the expected observable behavior or artifact).

Send one consolidated brief, not a sequence of speculative questions. Do not send routine work, unresolved discovery, or a broad redesign to Sol. If the issue is still uncertain, DeepSeek finishes the evidence first.

## 4. DeepSeek verifies and completes the follow-through

1. Review Sol's actual diff against the brief and current source; do not accept an outcome from the report alone.
2. Run focused tests and typecheck, then finish routine deployment, verification, and any remaining small gaps. Preserve Sol's completed design and do not redo its audit.
3. Use actual user-visible checks for layout/UI claims. Keep source proof, tests, build, loaded-service state, and browser/agent evidence separate in the report.
4. Record unresolved external dependencies and substantial work plainly. Escalate to Sol again only with a new confirmed, compact defect and contract.

## 5. Stop conditions

- Routine work is complete or explicitly blocked on an external dependency.
- No redundant infrastructure, background watcher/polling loop, or parallel runtime was introduced.
- The current user and Main's active work were not interrupted; unrelated changes remain intact.
- The final report says what is deployed, what is only source-tested, and what still needs approval or provider access.
