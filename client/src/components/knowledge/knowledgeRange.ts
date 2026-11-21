/**
 * Entity: Project Knowledge Graph
 * Relationship: This file derives message ticks and graph visibility for acquisition windows from the canonical graph projection.
 */

import type { GraphMessageTimeline } from '../../features/hermes/graphMessageMetadata';
import type { GraphProjectionV1 } from './knowledgeGraphProjection';
import { graphEntryTime } from './knowledgeGraphDates';

type SupportSource = { sessionId: string; userHash: string; replyHash: string };
type Support = { id: string; authority: 'thinkgraph' | 'knowgraph'; acquiredAt: number | null; source?: SupportSource };
export type KnowledgeTick = { id: string; time: number; thinks: number; knows: number };
export type KnowledgePresentation = {
  nodeOpacity: Map<string, number>;
  linkOpacity: Map<string, number>;
};
export type KnowledgeWindow = { start: number; end: number };

function object(value: unknown): Record<string, any> {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, any> : {};
}

export function graphInstant(value: unknown): number | null {
  const date = graphEntryTime(value);
  return date ? Date.parse(date.dateTime) : null;
}

export function graphEvidenceWasAvailable(value: unknown, through: number | null): boolean {
  if (through === null) return true;
  const item = object(value);
  const acquired = graphInstant(item.acquiredAt ?? item.ingestedAt ?? item.ingested_at ?? item.observedAt ?? item.created_at);
  return acquired !== null && acquired <= through;
}

function supportRecords(properties: Record<string, unknown> = {}, authority?: string): Support[] {
  const metadata = properties.supportingRecords;
  const evidence = Array.isArray(metadata) && metadata.length ? metadata : properties.evidence;
  const supports = new Map<string, Support>();
  if (Array.isArray(evidence)) for (const value of evidence) {
    const item = object(value);
    if (typeof item.id !== 'string') continue;
    const provider = item.authority === 'knowgraph' || item.kind === 'Know' || item.graphitiEpisodeId || authority === 'knowgraph'
      ? 'knowgraph' : 'thinkgraph';
    const pair = object(item.metadata?.thinkgraph_origin?.source_pair);
    const source = item.source || (pair.hermesSessionId ? {
      sessionId: pair.hermesSessionId, userHash: pair.user_sha256, replyHash: pair.main_sha256,
    } : undefined);
    supports.set(`${provider}:${item.id}`, { id: item.id, authority: provider,
      acquiredAt: graphInstant(item.acquiredAt ?? item.ingestedAt), source });
  }
  // Old projections still supply the full present-day count. Unstamped IDs stay out of historical counts.
  if (Array.isArray(properties.supportingRecordIds)) for (const value of properties.supportingRecordIds) {
    if (typeof value !== 'string') continue;
    const provider = value.startsWith('knowgraph:') || authority === 'knowgraph' ? 'knowgraph' : 'thinkgraph';
    const id = value.replace(/^(thinkgraph|knowgraph):/, '');
    const key = `${provider}:${id}`;
    if (!supports.has(key)) supports.set(key, { id, authority: provider, acquiredAt: null });
  }
  return [...supports.values()];
}

export function buildKnowledgeRange(projection: GraphProjectionV1 | null, messages?: GraphMessageTimeline | null) {
  const nodes = (projection?.nodes || []).map(node => ({
    id: node.id, supports: supportRecords(node.properties, node.authority),
    created: graphInstant(node.createdAt ?? node.properties?.createdAt ?? node.properties?.created_at),
  }));
  const records = new Map<string, Support>();
  const supportTimesByNode = new Map<string, number[]>();
  for (const node of nodes) {
    for (const support of node.supports) records.set(`${support.authority}:${support.id}`, support);
    supportTimesByNode.set(node.id, node.supports.flatMap(support => support.acquiredAt === null ? [] : [support.acquiredAt]));
  }
  const firstIncident = new Map<string, number>();
  const edges = (projection?.edges || []).map(edge => {
    const properties = edge.properties || {};
    const created = graphInstant(properties.acquiredAt ?? properties.createdAt ?? properties.created_at);
    const supports = supportRecords(properties, edge.layer);
    const episodeIds = properties.supportingEpisodeUuids;
    if (Array.isArray(episodeIds)) for (const id of episodeIds) {
      const record = records.get(`knowgraph:${id}`);
      if (record) supports.push(record);
    }
    const times = supports.flatMap(support => support.acquiredAt === null ? [] : [support.acquiredAt]);
    const first = created ?? (times.length ? Math.min(...times) : null);
    if (first !== null) for (const id of [edge.source, edge.target]) {
      firstIncident.set(id, Math.min(firstIncident.get(id) ?? first, first));
    }
    return { id: edge.id, source: edge.source, target: edge.target, first,
      events: first === null ? times : [first, ...times] };
  });
  const entities = nodes.map(node => {
    const acquired = supportTimesByNode.get(node.id) || [];
    const provenance = [node.created, firstIncident.get(node.id), ...acquired].filter((value): value is number => value != null);
    const first = provenance.length ? Math.min(...provenance) : null;
    return { ...node, first, events: first === null ? acquired : [first, ...acquired] };
  });
  const ticks = new Map<string, KnowledgeTick>();
  const messageByEvidence = new Map<string, string | null>();
  for (const message of messages?.messages || []) {
    if (!ticks.has(message.id)) ticks.set(message.id, { id: message.id, time: message.time, thinks: 0, knows: 0 });
    for (const id of message.evidenceIds) messageByEvidence.set(id, messageByEvidence.has(id) ? null : message.id);
  }
  const replyByPair = new Map<string, string | null>();
  for (const pair of messages?.pairs || []) {
    const key = `${pair.userHash}:${pair.replyHash}`;
    replyByPair.set(key, replyByPair.has(key) ? null : pair.messageId);
  }
  const unlinked = { thinks: 0, knows: 0 };
  for (const support of records.values()) {
    const source = support.source;
    const id = messageByEvidence.get(support.id) ?? (source?.sessionId === messages?.sessionId
      ? replyByPair.get(`${source?.userHash}:${source?.replyHash}`) : null);
    const bucket = support.authority === 'thinkgraph' ? 'thinks' : 'knows';
    const tick = id ? ticks.get(id) : undefined;
    if (tick) tick[bucket] += 1;
    else unlinked[bucket] += 1;
  }
  return { entities, edges, ticks: [...ticks.values()].sort((left, right) => left.time - right.time), unlinked };
}

export function knowledgePresentation(model: ReturnType<typeof buildKnowledgeRange>, range: KnowledgeWindow): KnowledgePresentation {
  const { start, end } = range;
  const all = start === -Infinity && end === Infinity;
  const opacity = (first: number | null, events: number[]) => {
    if (all) return 1;
    if (first !== null && first > end) return 0;
    return events.some(time => time >= start && time <= end) ? 1 : 0.24;
  };
  const nodeOpacity = new Map(model.entities.map(node => [node.id, opacity(node.first, node.events)]));
  const linkOpacity = new Map(model.edges.map(edge => [edge.id,
    !nodeOpacity.get(edge.source) || !nodeOpacity.get(edge.target) ? 0 : opacity(edge.first, edge.events),
  ]));
  return { nodeOpacity, linkOpacity };
}
