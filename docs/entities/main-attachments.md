# Main Attachments

Validates images and text or Markdown files in Main and routes PDFs to document ingestion.

## Source

- [`client/src/components/knowledge/UploadAttachment.tsx`](../../client/src/components/knowledge/UploadAttachment.tsx)

  Offers Attach files for images, text, Markdown, and code in the conversation composer, and a separate Import PDF to Project knowledge action for source-passage indexing.

- [`client/src/components/main/MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx)

  Validates image and text-file type, filename, size, and count, previews removable image thumbnails and file chips, then sends unchanged user text with the attachment records through the Hermes conversation callback while allowing new drafts during active work.

- [`client/src/features/hermes/useHermesMainChat.ts`](../../client/src/features/hermes/useHermesMainChat.ts)

  Stages each attached text or Markdown file with Hermes `file.attach` and adds the returned `@file:` reference beside the unchanged message text in the submitted prompt.

## Associated tests

- [`client/src/components/main/MainProjectChat.spec.tsx`](../../client/src/components/main/MainProjectChat.spec.tsx)
- [`client/src/features/hermes/useHermesMainChat.spec.tsx`](../../client/src/features/hermes/useHermesMainChat.spec.tsx)
- [`client/src/components/builder/ProjectReferences.spec.tsx`](../../client/src/components/builder/ProjectReferences.spec.tsx)

## Related Entities

- [Agent Messaging](agent-messaging.md) shares [`MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx).
- [KnowGraph](knowgraph.md) shares [`UploadAttachment.tsx`](../../client/src/components/knowledge/UploadAttachment.tsx).
- [Main Chat](main-chat.md) shares [`MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx).
- [Project Knowledge Graph](project-knowledge-graph.md) shares [`MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx).
