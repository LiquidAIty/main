---
name: liquidaity-verify
description: Verify a LiquidAIty repair with focused tests, loaded health, actual UI/browser behavior, source-vs-running checks, and only explicitly authorized Joomla builds or installs. Use before reporting a change complete.
---

# LiquidAIty Verify

## Evidence ladder

Report each tier separately and never imply a higher tier from a lower one:

1. current source and focused assertions;
2. focused tests and typecheck;
3. build or package proof;
4. loaded backend/Python/MCP health and source identity;
5. real UI/model/agent execution;
6. persistence readback;
7. owner visual acceptance.

Start with `liquidaity_dev_status` for live endpoints, catalog readiness, `sourceCurrent`, and the MCP
connection. `sourceCurrent: false` means the running service may not match the working tree; say so.
Restarting or reloading a service needs explicit owner authorization. Do not make a passing source
test stand in for the loaded version.

## Focused proof

Use the existing workspace scripts and focused tests first (for example the root Vitest setup, a
named client/backend spec, or the existing Python rails virtual environment for a focused pytest).
Do not invent a new runner or widen a test to hide a bug. Check the actual diff before and after;
preserve unrelated failures and the existing dirty tree.

For a backend defect, prefer CBM/source inspection and structured health/log evidence before repeated
screenshots. For a visual/interaction repair, the changed UI must be exercised in the real loaded app.

## Actual UI verification

1. Load the built-in `computer-use` skill before any desktop call and use its least disruptive level.
2. Use the approved LiquidAIty development origin and the owner's authenticated browser session.
   Let the owner perform sign-in or handle permission prompts; never inspect passwords, tokens, or
   unrelated tabs/accounts.
3. Prefer accessibility state to screenshots. Capture a screenshot when needed for visual evidence.
   Verify the actual changed flow and relevant loading, empty, degraded, and failure states.
4. Never place trades, access banking, or test against another customer's data. Do not use the Trading
   Project for platform-engineering prompts or graph writes.
5. If computer-use access is denied or unavailable, report the UI tier as unverified. Do not bypass
   it with scripted input or claim a screenshot from a mock.

## Joomla build and installation

The existing workspace script is `start-joomla-workspace.ps1`. Read it before using it; it builds the
Joomla package and, without build-only/skip flags, installs into the existing workstation site.
Build/install changes are separate from code tests and need the owner's explicit authorization.
Prefer `-BuildOnly` when only a package build was requested. Do not run the installer to diagnose an
unrelated service problem or reinstall an older package after the owner declines.

Before a requested install, identify the exact site/package, review the diff entering the build, and
keep a recoverable prior package. After it, verify the loaded assets/UI and readback; a successful
installer exit or matching file on disk does not prove the user-visible behavior.

## Honest completion

Finish with what changed, what was verified at which tier, what remains unverified, and any external
blocker (for example OAuth callback, missing account grant, unavailable UI access). A blocked
authorization or unavailable tool is a reportable result, not permission to bypass it.
