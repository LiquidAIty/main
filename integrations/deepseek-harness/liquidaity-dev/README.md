# LiquidAIty dev harness

A local DeepSeek Harness bundle that connects a DSH session to the LiquidAIty
development stack already running on this computer.

## What it adds

- `liquidaity_dev_status` — read backend, Python rails, and MCP readiness, source
  freshness, the local owner session, and this profile's MCP connection state.
- `liquidaity_dev_connect` — start or reuse DSH's native OAuth authorization for
  the LiquidAIty MCP server and return the authorization page URL. It never
  approves or bypasses the user's consent.
- `liquidaity_dev_project` — read the saved Card roster, wires, and revision for
  the selected Project from DSH's own local owner session.
- `liquidaity_dev_api_read` — read a bounded GET response from the same owner API
  when no more specific tool exists. Paths must start with `/api/`.
- An MCP connection named `liquidaity` with OAuth and on-demand tool loading. It
  uses the public MCP client ID already used by the LiquidAIty GPT plugin, but
  DSH acquires and stores its own grant through its native OAuth callback.

The bundle never reads Hermes-managed credentials, sets a Hermes profile header,
or uses another Card's grants. It does not start, stop, reload, or reconfigure
application services and does not create or widen any LiquidAIty identity grant.

## Use

1. Start LiquidAIty locally with `npm run dev:fresh`.
2. Enable **LiquidAIty dev harness** in DSH Plugins.
3. Open this bundle's Plugins detail page and use **Connect LiquidAIty**, or ask
   DSH to call `liquidaity_dev_connect` and open the returned authorization URL.
4. Complete sign-in in the browser on the machine running DSH.
5. Check `liquidaity_dev_status`; once the MCP status is connected, load only the
   needed LiquidAIty tools with `mcp__liquidaity__load_tools`.

The defaults expect the app at `http://127.0.0.1:4173/`, backend at
`http://127.0.0.1:4000`, Python rails at `http://127.0.0.1:8003`, and MCP at
`http://127.0.0.1:8765/mcp`. The backend and Python rails URLs must be loopback
for the local owner tools. Disable the bundle or set `attachMcp: false` to keep
the host tools without mounting the MCP server.

## Limits

This is a local development bridge, not the hosted or shipped runner contract.
It depends on the repository layout, the local dev bootstrap session, and
services on the same computer. The public MCP connection still needs the
LiquidAIty Auth0 client to allow DSH's loopback OAuth callback and the signed-in
account to have an existing LiquidAIty Project grant. If either is missing, DSH
reports the authorization failure without creating or widening access.

`liquidaity_dev_status` reports `mcpBinding.oauthCallbackUrl` for the current DSH
profile. That exact URL must be allowed by the Auth0 application for the public
MCP client. The OAuth resource metadata advertised by the MCP 401 response must
also be reachable by DSH as JSON; a free ngrok browser-interstitial HTML page is
not valid OAuth metadata. Neither requirement is bypassed by this bundle.

The Desktop Host starts its Web server with `--port 0`, so the callback port is
OS-assigned and can change on the next DSH launch. Do not treat a single
registered loopback port as durable. Use an OAuth client/redirect arrangement
that supports the dynamic loopback callback (or an upstream-supported stable
origin), then verify the reported callback URL again after a restart.

## Project skills

The bundle relies on the project-scoped skills in `.agents/skills/`:
`liquidaity-dev`, `liquidaity-codebase-map`, `liquidaity-mcp-use`,
`liquidaity-verify`, `liquidaity-git-recovery`, `liquidaity-authority`,
`liquidaity-computer-use`, `liquidaity-trading-integrity`,
`liquidaity-release`, and `liquidaity-context`. They are loaded on demand by
DSH and take precedence for LiquidAIty source/MCP/verification work.

## Development presets

The same bundle registers four selectable session presets:

- **LiquidAIty Admin** — routine health, logs and diagnostics; filesystem writes are omitted.
- **LiquidAIty Developer** — source work, Codebase Memory, tests and Git review.
- **LiquidAIty QA** — native computer use, UI verification and regression evidence.
- **LiquidAIty Architect** — read-only architecture, authority, history and recovery investigations.

They are selectable configurations, not running agents. The profile's OpenRouter model selection
and high-reasoning default are inherited; choose Max in the model menu for Architect when needed.
`liquidaity_dev_status` includes the active preset roster and any `broken` diagnostic.
