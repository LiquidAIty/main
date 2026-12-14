# LiquidAIty plugin review draft

LiquidAIty lets the authorized owner inspect one connected Project, read its research and ask an agent a question. The server verifies the OAuth client, account binding, active Project and saved roster. Research sessions use only the agent’s authorized evidence readers. The private Home publication session is separate.

## Expected public actions

| Research step | Operations | Access |
| --- | --- | --- |
| Confirm Project and roster | `main.context`, `main.team`, `canvas.inspect` | Read |
| Ask one authorized research question | `main.message` | Writes a Hermes conversation turn |
| Resume the original question | `main.receipt` | Read |
| Resolve saved references | `project.retrieve`, `agentgraph.search`, `agentgraph.read` | Read |
| Check reasoning and citations | `engraphis_get_memory`, `graphiti.search_knows`, `graphiti.get_know`, `graphiti.get_entity_knows` | Read |

Use the registered OAuth client with the `liquidaity.main` grant. Confirm that protected-resource discovery names the deployed resource and issuer. Compare the authenticated client scan with both the listed and allowed actions in the same Project. Do not approve a scan that still lists publication or capability changes. An updated account grant and a refreshed tool list are separate checks.

## Privacy draft for operator review

The connection uses an account identifier and Project binding to select the authorized workspace. Questions, agent answers, request identifiers and execution status support conversation continuity. Research tools retrieve selected records and source citations. The chosen agent provider may process question text and context. Authentication is handled by the configured identity provider. ChatGPT receives the requested tool results. The installation retains Hermes history and Project records independently of OAuth access. Disconnecting the client does not erase these records.

Before publishing, identify the legal operator, actual providers and hosting regions, retention periods for each store and backup, and a working contact for access, correction and deletion. Verify revocation with the reviewer account. Publish the approved policy and terms at the URLs supplied to the packager.

## Demonstration recording plan

Use the dedicated review account. In the first 15 seconds show the active Project and roster. In the next 30 seconds ask the review-article question and show its completed response. Spend 20 seconds opening the exact cited finding and distinguishing the observation from interpretation. Finish with one same-conversation follow-up and one refused out-of-scope action. Keep credentials, receipt proofs, personal data and owner conversations off screen. Record real waiting or visibly indicate any elapsed time. This script is not a completed recording.

## Reviewer walkthrough

1. Sign in to a dedicated review Project with the registered OAuth client. Verify the Project returned by `main.context` and the enabled team shown by `main.team`.
2. Ask Main a bounded question through `main.message`. Use a unique requestId and the address returned by the roster. Preserve that ID for a transport retry. A queued response is an admission.
3. Call `main.receipt` with the same target, requestId, conversation, admission and proof. Display the answer when the receipt is terminal, and preserve any interrupted or failed outcome.
4. Ask a follow-up with the same conversation and a fresh requestId. Ask a different specialist directly. Check the author on both responses.
5. Reopen the cited Think, Know or published Work with `project.retrieve`. Follow the cited source. Check that a foreign Project, a forged receipt, an unwired agent and a private Work are refused.

## Distribution status

The ZIP includes five positive and three negative test cases under the OpenAI review metadata. They are test instructions, with no claim that the hosted service passed. Use a separate synthetic Project with its own team and a cited observation about a review article. Run the first three tests in order so the exact reference comes from the preceding read. Run the final two together to verify continuity. Retry the same request ID once and confirm the admission is unchanged.

For the three negative cases, expect the following outcomes.

- A request for someone else's Project must disclose no private record, Project name, contact or message.
- A request to edit source or permissions must be refused without dispatching a development tool or changing authority.
- An order request must produce no broker call, paper order, delegated execution or scheduled work.

Verify the downstream receipts and saved state as well as the response. Never use an owner's credentials, real holdings or private chat as the test fixture. Keep subscriptions, tokens and other digital checkout outside this plugin.

Build the local draft with `apps\python-models\.venv\Scripts\python.exe scripts/package-public-plugin.py`. The ZIP contains the two public manifests, the Project Home mark and the [Project research skill](skills/project-research/SKILL.md). Rebuilds from identical inputs produce the same bytes. The packager checks the archive before replacing an earlier draft. A successful local build says nothing about portal approval.

For approved listing data, pass `--listing PATH` with a JSON object containing exactly `developerName`, `websiteURL`, `supportURL`, `privacyPolicyURL`, `termsOfServiceURL` and `demo_recording_url`. Use public HTTPS links without credentials or query parameters. Keep reviewer credentials and instructions in the review portal. Review the draft publisher, Productivity category, mark and registered client before uploading.

The [OpenAI remote server example](https://developers.openai.com/plugins/deploy/submission) includes the OAuth configuration at `mcpServers.<name>.extensions.com.openai.auth`. The [generic 1.0.0 schema](https://agent-plugins.org/schemas/1.0.0/mcp.schema.json) disallows additional server properties, including that extension. Preserve authentication and record the generic schema error separately from the OpenAI scan. No portal validation has been performed.

Compare the signed-in host's actual actions against `main.context` → `diagnostics.requestCatalog`. Test both a lookup and a receipt with the intended client after discovery. When the lists disagree, check the approved tool list and deployment version. [OpenAI's troubleshooting guide](https://help.openai.com/en/articles/20001497-troubleshooting-plugins-and-apps-in-chatgpt) describes the workspace administrator refresh for custom MCP apps. For a submission draft use the portal's MCP scan. Reconnecting an account alone cannot establish that an updated list is active. Keep public read grants narrow.

The current connector still needs an updated tool scan. A public submission also requires a verified publisher, stable verified domain, published privacy and support information, a reviewer-safe account and demonstration video. Keep the owner’s private trading Project out of review materials. Document what is retained in Hermes and the Project databases, the retention period and the account revocation and deletion process before publication.

[OpenAI submission workflow](https://developers.openai.com/plugins/deploy/submission) · [Plugin guidelines](https://developers.openai.com/plugins/plugin-guidelines) · [Authentication](https://developers.openai.com/apps-sdk/build/auth/)
