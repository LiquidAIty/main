# Test the Actual Product Path

@skill id=how-to-run-a-test
@type Skill
@status active
@related_to double-agent-standin

Use to choose and execute a meaningful test for the requested behavior. Recovered from
`2ddadeeb^` and refreshed September 9, 2026. Main is Hermes; the old instruction to treat
ordinary Main chat as a Magnetic test is obsolete. Builder/CLI tests require an actual
Builder/CLI task and authorization, not merely available controls.

When a PromptSpec is active, load the PromptSpec Receiver first. The PromptSpec owns test
authorization, required live-agent acceptance, evidence assembly, freeze and final review. This
skill supplies repository-specific test selection and execution cautions only. A mock, scaffold,
unit test or stand-in can support deterministic diagnosis, but cannot replace a required real
saved-Card/Hermes-runtime proof.

1. Name the behavior, affected preservation invariants, and what result could disprove success.
2. Inspect the existing test and current runtime owner. Run the smallest useful baseline.
3. Use focused structural tests for deterministic behavior. Use actual ordinary user input
   through the product UI when proving chat behavior. Keep diagnostic instructions out of it.
4. Correlate the exact saved Card/Run, effective model and tools, real result, and visible output.
   Test persistence or later recall only when relevant; do not script Main into readback loops.
5. Record time and actual token receipts for model tests. Reuse retained failures for diagnosis
   before repeating expensive runs. Repeat only for a changed hypothesis or unresolved failure.

## Standard natural-user agent acceptance

When the active PromptSpec authorizes a live Main acceptance, use ordinary user language and the real
loaded saved-Card/runtime path. Do not mention tools, graphs, expected calls, or evaluator criteria to
Main. A standard sequence is:

1. “I'm comparing SpaceX and Rocket Lab as investments. Which looks more interesting and what actually matters?”
2. “Rocket Lab is public and SpaceX isn't really directly investable for most people, so for Rocket Lab what would you actually watch?”
3. “I keep coming back to launch cadence, but more launches don't automatically mean it's a better investment, right?”
4. “What would show that the extra cadence is actually improving margins or cash generation?”
5. “Can you check the latest evidence and tell me if anything changes the thesis?”
6. “Okay, now think about it as a trade instead of a long-term investment. What setup or evidence would make you interested, and what would make you stay out?”
7. “What if cadence rises but cash burn gets worse?”

Follow the conversation naturally rather than forcing every line after an earlier answer makes one
irrelevant. Inspect whether Main remains Main, reasoning compounds without repetitive Thinks, real
research occurs only when needed, sources and KnowGraph behavior are real where relevant, and every
prompt/tool claim matches the effective loaded grants. A truthful unavailable capability may pass its
boundary; a mock call, fabricated citation, fake graph success, stand-in, or unit helper cannot satisfy
live-agent acceptance.

Inspect the existing canonical stack before startup. Do not launch duplicate services. When
startup is authorized and needed, `npm run dev:fresh` owns the full application tree; do not
repair a failing component by introducing a second process. If Docker is down, stop and tell
the owner as requested. Do not restart Docker or reset its data.

### Normal startup and browser sign-in

- `npm run dev:fresh` includes `scripts/start-hermes-webapp.ps1`, which builds the client and lets
  the official Hermes launcher open its authenticated browser link normally. Do not suppress that
  behavior with `--no-open` or replace it with Preview-only instructions. Browser opening and a usable
  authenticated app are separate checks. A plain `http://127.0.0.1:9120/agentbuilder` URL does not sign in a fresh tab.
- Keep an already authenticated Preview tab when the owner requests it. For an explicitly requested
  alternate browser handoff, use the complete official one-use link, including its fragment. Never
  copy credentials between tabs, bypass the exchange, or add an application token issuer.
- After the handoff, navigate the same tab to the exact requested Project/workspace URL. The
  current application root redirect does not preserve the launch page's query string.
- Verify that the sign-in warning is gone and the existing chat/history is accessible; a loaded
  graph alone does not establish Hermes chat authentication. Do not submit a prompt just to check sign-in.
- Keep that authenticated tab open with `markDeliverable()` when handing it to the owner. Closing it
  and opening a new raw URL loses the tab-scoped sign-in even while the host remains healthy.
- The owner's prescribed application launch command is `npm run dev:fresh`. Do not directly launch
  Python rails, backend, Vite, or individual application services, or rewrite profiles to repair a tab.
- Never commit or retain the one-use URL in documentation, source, or a handoff file. Do not claim
  that printing the URL automatically delivered it to Preview; the same-tab navigation is required.

Observe a running test rather than launching it again. A progressing build may take longer than
a minute; use bounded waits and meaningful progress updates. A timeout is not proof that a child
failed. Inspect its existing state before any retry, stop, or re-dispatch.

HTTP 200, compile success, a mock, or an external stand-in is not proof that the user's UI path
works. Conversely, do not launch a live model to test a reversible CSS or schema change when
the relevant deterministic and visual checks suffice. Report proof tiers separately.

For MCP catalog tests, replace provider discovery with fail-on-call guards unless discovery is the
explicit test subject. The application host owns the sole CBM frontend; importing a catalog test
must not acquire that lifecycle. Control inherited allowlists explicitly. Assert the canonical
private tool is present before testing public projection exclusion, preserve provider descriptors
and OAuth metadata, and validate supported and invalid runtime inputs against actual schemas.
These boundaries repaired the September 10 failures without changing publication or authentication.

PLAN is not runtime input. A former heading-based loader leaked other roles and audit history
despite passing small fixtures; that loader was removed. Preserve the regression that changing
or removing PLAN leaves the canonical IDF unchanged. Keep evaluator assertions outside product input.

Check invocation paths before classifying a source-reading test failure. Some client tests resolve
`client/src/...` against `process.cwd()` and require running Vitest from the repo root with
`--config client/vite.config.ts`. Running those from `client/` produced eight ENOENT failures on
September 10; all 54 tests in the two affected suites passed from root without weakened assertions.
Use `npm --workspace client run build` for the client bundle: the root Vite is 6.3.5 while the client's
own pinned Vite is 7.1.3. A build with the wrong CLI is not the workspace's release-build proof.
