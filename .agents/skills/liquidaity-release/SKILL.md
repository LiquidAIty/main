---
name: liquidaity-release
description: Verify, package, and prepare an explicitly authorized release of LiquidAIty or its Joomla frontend. Covers focused proof, diff review, existing workspace build/install scripts, asset/source identity, and honest receipt reporting. Never deploys on its own.
---

# LiquidAIty Release

Use `liquidaity-verify` for the general evidence ladder and `liquidaity-git-recovery` for diff review.
This skill owns the packaging/install handoff.

## Before building or installing

- Confirm the user explicitly authorized the build or install, and identify the exact package and
  target site/Project. A request to implement or build is not automatically a live deployment.
- Read the current `start-joomla-workspace.ps1` and relevant contract; do not rely on old versions.
  Existing script behavior includes building and installing into the workstation site. Use its
  build-only/other existing flags when only a build was authorized; never invent a new installer.
- Inspect the full dirty diff. Separate the files intended for this package from unrelated owner
  work, and do not build/deploy a mixed package without agreement. Preserve a recoverable prior
  package/source evidence before an authorized replacement.

## Proof and package

1. Run focused tests and the relevant typecheck before the broad build. Record failures and whether
   they predate the change.
2. Build with the existing workspace script/build path. Inspect the produced package manifest and
   asset set; confirm it contains only expected files.
3. Verify source and loaded identity where possible (hash/changed paths/served asset). Do not call a
   ZIP a loaded product.

## Authorized installation and readback

- Installation, service restart, database change and production deploy always need explicit owner
  authorization. Do not rerun an installer after the owner declined, or reinstall an older package
  as a substitute for diagnosis.
- After an authorized install, open the actual target UI and verify the changed flow plus critical
  existing navigation. Reopen saved state when persistence is in scope. A successful installer
  exit, matching bytes on disk or HTTP 200 is not visual acceptance.
- Report the installed version/package identity, target, what was exercised, what remains
  unverified, and rollback/recovery options. Do not claim owner acceptance without it.

## Boundaries

No commits, pushes, branches, tag operations or destructive Git cleanup are part of release unless
the owner explicitly asked for that exact mutation. Never deploy local administrative endpoints or
development credentials to the public site.
