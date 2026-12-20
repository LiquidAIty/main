# Public Project Operator

Provides authenticated access to connected agent addresses, scoped research requests and receipts.

## Source

- [`apps/python-models/app/mcp_auth.py`](../../apps/python-models/app/mcp_auth.py)

  Fixes the delegated public operator to Main's safe read ceiling and prevents caller-selected Card profiles, CodeGraph, trading, or mutations from crossing the OAuth boundary.

- [`apps/python-models/app/team_operations.py`](../../apps/python-models/app/team_operations.py)

  Exposes the owner's connected roster, text submissions and authenticated native result lookup through the existing MCP catalog.

- [`scripts/package-public-plugin.py`](../../scripts/package-public-plugin.py)

  Packages the research skill, Project mark, public listing, scoped review cases and registered OAuth connection into a verified, repeatable ZIP.

## Associated tests

- [`apps/python-models/app/python_models/test_main_entry_operation.py`](../../apps/python-models/app/python_models/test_main_entry_operation.py)
- [`apps/python-models/app/python_models/test_mcp_streamable_http_contract.py`](../../apps/python-models/app/python_models/test_mcp_streamable_http_contract.py)
- [`scripts/test_public_plugin.py`](../../scripts/test_public_plugin.py)

## Related Entities

- [Authentication](authentication.md) shares [`mcp_auth.py`](../../apps/python-models/app/mcp_auth.py).
- [Agent Messaging](agent-messaging.md) shares [`team_operations.py`](../../apps/python-models/app/team_operations.py).
- [Card Profiles](card-profiles.md) shares [`mcp_auth.py`](../../apps/python-models/app/mcp_auth.py).
- [MCP Host](mcp-host.md) shares [`mcp_auth.py`](../../apps/python-models/app/mcp_auth.py).
