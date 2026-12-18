---
name: liquidaity-mcp-use
description: Use LiquidAIty's application MCP tools from DeepSeek Harness safely. Covers the DSH OAuth connector, on-demand tool loading, public research reads, asking Main/connected agents, receipts, Project scope, and when to use CBM CLI instead.
---

# LiquidAIty MCP Use

Use this for the app-facing `liquidaity` MCP connection inside DSH. Repository source mapping still
uses `codebase-memory-mcp cli` through `liquidaity-codebase-map`; do not substitute product CBM MCP
for the repository development CLI.

## Connection and handshake

1. Check `liquidaity_dev_status`. It reports MCP readiness/source freshness and the `liquidaity`
   connection state, without tokens.
2. If disconnected or missing a grant, use `liquidaity_dev_connect` or the Plugins page account's
   **Connect LiquidAIty**. DSH's native OAuth starts; the owner signs in and consents in the browser
   on this machine. Never enter credentials, read tokens, import another Card's credential, or set
   a Hermes profile header yourself.
   Check `mcpBinding.oauthCallbackUrl`; DSH Desktop starts its web listener on an OS-assigned port,
   so a previously registered loopback callback is not durable across launches. Do not give the
   owner a stale port as a permanent configuration.
3. When connected, use `mcp__liquidaity__load_tools` to load only the operations needed for the
   current question. Call the public names returned by the loader; they are derived from the app's
   raw tool names and may be normalized for function-name rules. Keep the loaded set small; do not
   ask for the entire catalog or dump every schema into the conversation.
4. If a tool is absent, unsupported, unauthorized, or the server is unavailable, report that binding
   fact. Do not widen the public ceiling or try another profile's grants.

The public OAuth connection is the GPT-style research/operator surface. It is not Builder and does
not receive Builder's Card/Canvas/graph write grants. Its advertised tools are the authoritative set.

## Public research protocol

Use only what the server shows for this connection. The expected research path is:

- `main.context` and `main.team` — confirm the authorized Project and exact enabled roster addresses;
- `project.retrieve`, `canvas.inspect`, `agentgraph.*` reads, `graphiti.search_knows`/`get_know`,
  `engraphis_*` reads, and document search/get-passage tools — read bounded evidence and reopen exact
  sources when granted;
- `main.message` then `main.receipt` — ask one exact roster address a bounded question and follow the
  recorded answer.

For `main.message`: use the exact `@` address returned by `main.team`, generate a stable `requestId`,
and reuse it only for a retry of the same submission. Keep the returned `conversation`, `admission`,
and `proof` together; do not log the proof in ordinary prose. `main.receipt` takes the same target,
requestId, conversation, admission and proof. A queued/started result is not a completed answer.
Follow up in the same conversation with a fresh requestId. Never invent or paraphrase a result as an
agent reply; show the recorded answer and its source only when terminal.

Only call `main.message` when the user asks a Project/agent question. Do not send platform-engineering,
coding-assistant, or test prompts into the Trading Project's agents or graphs. Never place orders,
access banking, or touch unrelated accounts through an MCP tool.

## Authority and data discipline

- The server derives Project, owner, caller and execution scope. Never supply `projectId`, `ownerUserId`,
  `callerCardId`, `conversationId`, or other server-owned identity fields; a tool that rejects them is
  protecting that boundary.
- Prefer exact IDs, source references and bounded reads over copied graph dumps or whole histories.
- A read returning data does not authorize a write. Never call graph maintenance, deletion, card,
  Canvas, configuration, publish, or permission tools unless the user explicitly asked for that
  action and the connection lists the operation.
- Read-only local administration belongs to `liquidaity_dev_status`, `liquidaity_dev_project`, and
  `liquidaity_dev_api_read`. Those use DSH's own local owner bootstrapping; they do not replace OAuth
  for the MCP connection and do not make DSH a Hermes Card.
