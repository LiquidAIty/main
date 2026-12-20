# Document Retrieval

Imports project documents and retrieves passages for inspection and citation.

## Source

- [`apps/python-models/app/mcp_provider_operations.py`](../../apps/python-models/app/mcp_provider_operations.py)

  Checks an explicitly selected same-Project source passage before forwarding a cited Know to the existing Graphiti writer, without automatically promoting retrieved documents.

- [`apps/python-models/app/python_models/document_tool_operations.py`](../../apps/python-models/app/python_models/document_tool_operations.py)

  Publishes explicitly granted Project-scoped source ingestion, semantic passage search and exact source reads without granting canonical Know writes.

- [`services/knowgraph/document_store.py`](../../services/knowgraph/document_store.py)

  Embeds bounded batches, publishes an import atomically, and returns Project-scoped semantic matches with exact source context and no automatic knowledge extraction.

## Associated tests

- [`apps/python-models/app/python_models/test_document_know_promotion.py`](../../apps/python-models/app/python_models/test_document_know_promotion.py)
- [`apps/python-models/app/python_models/test_document_tool_operations.py`](../../apps/python-models/app/python_models/test_document_tool_operations.py)
- [`services/knowgraph/test_document_store.py`](../../services/knowgraph/test_document_store.py)

## Related Entities

- [Tool Catalog](tool-catalog.md) shares [`mcp_provider_operations.py`](../../apps/python-models/app/mcp_provider_operations.py).
- [CodeGraph](codegraph.md) shares [`mcp_provider_operations.py`](../../apps/python-models/app/mcp_provider_operations.py).
- [KnowGraph](knowgraph.md) shares [`document_store.py`](../../services/knowgraph/document_store.py).
- [MCP Host](mcp-host.md) shares [`mcp_provider_operations.py`](../../apps/python-models/app/mcp_provider_operations.py).
