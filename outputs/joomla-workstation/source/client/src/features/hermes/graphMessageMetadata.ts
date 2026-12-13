/**
 * Entity: Project Knowledge Graph
 * Relationship: This file projects persisted Hermes messages into stable IDs, timestamps and exact source matches for the Knowledge Range.
 */

import type { HermesChatMessage } from './useHermesMainChat';

export type GraphMessageMetadata = { id: string; time: number; evidenceIds: readonly string[] };
export type VisualAttentionEntity = { authority: 'thinkgraph' | 'knowgraph'; nativeId: string; probability: number };
export type GraphMessageTimeline = {
  sessionId: string;
  messages: GraphMessageMetadata[];
  pairs: { userHash: string; replyHash: string; messageId: string }[];
  visualAttention?: readonly VisualAttentionEntity[];
};

async function hash(text: string): Promise<string> {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(bytes)].map(value => value.toString(16).padStart(2, '0')).join('');
}

export async function graphMessageMetadata(rows: HermesChatMessage[], sessionId: string, owner: string): Promise<GraphMessageTimeline> {
  const messages: GraphMessageMetadata[] = [];
  const exchanges: { prompt: string; reply: string; messageId: string }[] = [];
  let prompt: string | null = null, completed: { prompt: string; reply: string; messageId: string } | null = null;
  for (const row of rows) {
    if (row.rowId === undefined || row.timestamp === undefined || !Number.isFinite(row.timestamp)
      || (row.role !== 'user' && row.role !== 'assistant') || row.status === 'pending') continue;
    const id = `${sessionId}:${row.rowId}`;
    messages.push({ id, time: row.timestamp < 1e11 ? row.timestamp * 1000 : row.timestamp, evidenceIds: row.linkedEvidenceIds || [] });
    if (row.role === 'user') {
      if (completed) exchanges.push(completed);
      prompt = row.status === 'complete' ? row.text : null;
      completed = null;
    } else if (prompt !== null && row.speaker === owner && row.status === 'complete') {
      completed = { prompt, reply: row.text, messageId: id };
    }
  }
  if (completed) exchanges.push(completed);
  const pairs = globalThis.crypto?.subtle ? await Promise.all(exchanges.map(async exchange => ({
    userHash: await hash(exchange.prompt), replyHash: await hash(exchange.reply), messageId: exchange.messageId,
  }))) : [];
  return { sessionId, messages, pairs };
}
