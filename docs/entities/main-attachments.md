# Main Attachments

Validates images in Main and routes PDFs to document ingestion.

## Source

- [`client/src/components/knowledge/UploadAttachment.tsx`](../../client/src/components/knowledge/UploadAttachment.tsx)

  Routes images selected from the same picker to the conversation's existing image validator.

- [`client/src/components/main/MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx)

  Validates image type, filename, size, and count, then sends unchanged user text and image records through the Hermes conversation callback while allowing new drafts during active work.

## Associated tests

- [`client/src/components/main/MainProjectChat.spec.tsx`](../../client/src/components/main/MainProjectChat.spec.tsx)
- [`client/src/components/builder/ProjectReferences.spec.tsx`](../../client/src/components/builder/ProjectReferences.spec.tsx)

## Related Entities

- [Agent Messaging](agent-messaging.md) shares [`MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx).
- [KnowGraph](knowgraph.md) shares [`UploadAttachment.tsx`](../../client/src/components/knowledge/UploadAttachment.tsx).
- [Main Chat](main-chat.md) shares [`MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx).
- [Project Knowledge Graph](project-knowledge-graph.md) shares [`MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx).
