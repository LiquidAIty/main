---
name: liquidaity-computer-use
description: Use DeepSeek Harness native computer use to verify LiquidAIty's actual authenticated UI efficiently. Use for UI navigation, visual checks, interaction tests, screenshots, and regression evidence; emphasizes least disruption, structured state first, and manual owner authentication.
---

# LiquidAIty Computer Use

Use DSH's existing native computer-use capability. In the installed DSH Desktop profile, no separate
browser-use provider package is installed; the Chrome window tree may show another agent's browser
extension, which is not DSH's provider and must not be taken over. Do not add a second browser
controller or launch a competing automation server. Report when no authenticated browser window is
available.

## Before touching the desktop

1. Load DSH's `computer-use` skill and follow it; it owns permissions, disruption levels, handover
   rules, failure/retry rules and cleanup.
2. Read `liquidaity-dev` and `liquidaity-verify`. Check `liquidaity_dev_status` for discovered
   endpoints and health. Do not hardcode ports from old reports; use live config/status.
3. Ask the owner to sign in or approve a browser/application permission prompt when needed. Never
   read or type a password, verification code, API key or token. Stop after a denied/timed-out
   approval instead of trying another automation route to avoid the refusal.
4. Restrict routine actions to the configured LiquidAIty development origins (currently loopback
   app and approved local gateway). Never inspect unrelated tabs, accounts, banking, email or the
   owner's private browser profile.

## Choose the cheapest evidence

- Use structured state/API/source for backend status, saved state, graph IDs and MCP readiness.
- Use accessibility state first for navigation and control interaction.
- Use a screenshot when visual hierarchy, layout, color, clipping, motion or a visual regression
  matters, or when accessibility is insufficient. Do not screenshot every step.
- If the current model route does not declare image input, CUA screenshots are rejected. Do not
  claim visual verification or switch the model yourself; use the accessibility state where it
  exposes the page, report the limitation, or ask the owner to choose an image-capable route.
- For an assertions-only defect, a focused test or exact read is sufficient; do not spend time on a
  screenshot. For a visual/interaction repair, loaded UI evidence is required.

## Verification loop

1. Observe the current window and the intended page; confirm origin/Project.
2. Perform the smallest real interaction (navigate, open the control, edit the bounded field).
3. Read back the visible state and, where relevant, the application's own state via its authorized
   read. Check loading, empty, partial, error and recovered states only when relevant to the change.
4. Record what was exercised, the viewport/Project if visual, and whether console/network errors were
   genuinely observed. Do not infer UI success from a passing test or from a screenshot of a mock.
5. Close windows you opened and remove only temporary files you created. Leave the owner's existing
   windows, Tabs, chats and unsaved work as they were.

## Safety

- No trades, broker orders, banking, external posts/messages, account changes or other consequential
  actions as a test. Do not send platform-engineering prompts into the Trading Project.
- If the UI cannot be reached or permission is not granted, report that verification tier as
  unverified and continue with non-UI proof. Do not bypass computer-use refusal with scripted input
  or another tool.
