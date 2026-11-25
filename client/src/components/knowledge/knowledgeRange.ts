/**
 * Entity: Project Knowledge Graph
 * Relationship: Derives message ticks, acquisition-window visibility, and presentation-only relevance depth from the shared graph.
 */

import type { GraphMessageTimeline } from '../../features/hermes/graphMessageMetadata';
import type { GraphProjectionNode, GraphProjectionV1 } from './knowledgeGraphProjection';
import { graphEntryTime } from './knowledgeGraphDates';

type SupportSource = { sessionId: string; userHash: string; replyHash: string };
type Support = { id: string; authority: 'thinkgraph' | 'knowgraph'; acquiredAt: number | null; source?: SupportSource };
export type KnowledgeTick = { id: string; time: number; thinks: number; knows: number };
export type KnowledgePresentation = {
  nodeOpacity: Map<string, number>;
  linkOpacity: Map<string, number>;
  depth?: ReadonlyMap<string, number>;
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

function latestGraphActivity(node: GraphProjectionNode): number {
  const latestEvidence = supportRecords(node.properties, node.authority).reduce((latest, record) =>
    Math.max(latest, record.acquiredAt ?? -Infinity), -Infinity);
  return Math.max(latestEvidence, graphInstant(node.lastMentionedAt) ?? -Infinity,
    graphInstant(node.createdAt ?? node.properties?.createdAt ?? node.properties?.created_at) ?? -Infinity);
}

function retainedProminence(node: GraphProjectionNode): number {
  return Math.min(1, Math.max(0, node.nodeImportance?.value ?? 0, node.visual_jev_weight ?? 0));
}

const MAX_GALAXY_DEPTH = 96;
const SURFACE_BUOYANCY = 0.38;
type Buoyancy = ReadonlyMap<string, { z: number; priority: number; protected: boolean }>;

export function galaxyBuoyancy(nodes: readonly GraphProjectionNode[], contributionSubjects: ReadonlySet<string>, asOf: number): Buoyancy {
  const day = 86_400_000;
  const today = Math.floor(asOf / day) * day;
  return new Map(nodes.map(node => {
    const prominence = retainedProminence(node);
    const days = Math.max(0, (today - latestGraphActivity(node)) / day);
    const priority = prominence + (1 - prominence) * 0.24 * (14 / (14 + days));
    const protectedSurface = Boolean(node.properties?.savedCardId) || node.authority === 'agentgraph'
      || node.authority === 'codegraph' || contributionSubjects.has(node.id) || prominence >= 0.56;
    const z = protectedSurface || priority >= SURFACE_BUOYANCY ? 0
      : -MAX_GALAXY_DEPTH * (1 - priority / SURFACE_BUOYANCY) ** 1.2;
    return [node.id, { z, priority, protected: protectedSurface }];
  }));
}

export function galaxyDepthOpacity(z: number): number {
  return 1 - 0.84 * Math.min(1, Math.max(0, -z / MAX_GALAXY_DEPTH));
}

export function galaxyDepthPresentation(range: KnowledgePresentation, surface: KnowledgePresentation,
  edges: GraphProjectionV1['edges'], buoyancy: Buoyancy, revealed: ReadonlySet<string> | null): KnowledgePresentation {
  const rangeOpacity = (id: string) => range.nodeOpacity.get(id) ?? 1;
  const depth = new Map([...buoyancy].map(([id, target]) => [id, revealed?.has(id) ? 0 : target.z]));
  const nodeOpacity = new Map(surface.nodeOpacity);
  const submerged = [...depth].filter(([id, z]) => z < 0 && rangeOpacity(id) > 0)
    .sort(([a, za], [b, zb]) => zb - za || a.localeCompare(b));
  // Sample the depth span, keeping the additional 3D population bounded.
  const count = Math.min(24, submerged.length);
  for (let index = 0; index < count; index++) {
    const [id] = submerged[Math.round(index * (submerged.length - 1) / Math.max(1, count - 1))];
    nodeOpacity.set(id, rangeOpacity(id));
  }
  const linkOpacity = new Map(surface.linkOpacity);
  for (const { id, source, target } of edges) {
    if ((surface.linkOpacity.get(id) ?? 1) > 0) continue;
    const endpoints = (nodeOpacity.get(source) ?? 1) > 0 && (nodeOpacity.get(target) ?? 1) > 0;
    linkOpacity.set(id, endpoints ? 0.58 * (range.linkOpacity.get(id) ?? 1) : 0);
  }
  return { depth, nodeOpacity, linkOpacity };
}

export function galaxyDisclosure(buoyancy: Buoyancy, budget = 64): Map<string, number> {
  const entries = [...buoyancy];
  const ranked = entries.filter(([, node]) => !node.protected && node.z === 0)
    .sort(([a, left], [b, right]) => right.priority - left.priority || a.localeCompare(b));
  const primary = Math.max(0, budget - entries.filter(([, node]) => node.protected).length);
  return new Map([...entries.filter(([, node]) => node.z < 0).map(([id]) => [id, 0] as const),
    ...ranked.slice(primary).map(([id]) => [id, 0] as const)]);
}

export function discloseGalaxy(range: KnowledgePresentation, edges: GraphProjectionV1['edges'],
  disclosure: ReadonlyMap<string, number>, revealed: ReadonlySet<string> | null, ambientLinks = 1): KnowledgePresentation {
  if (!disclosure.size && ambientLinks === 1) return range;
  const attention = (id: string) => revealed?.has(id) ? 1 : disclosure.get(id) ?? 1;
  const nodeOpacity = new Map(range.nodeOpacity);
  const linkOpacity = new Map(range.linkOpacity);
  for (const id of disclosure.keys()) nodeOpacity.set(id, (range.nodeOpacity.get(id) ?? 1) * attention(id));
  for (const edge of edges) linkOpacity.set(edge.id,
    (range.linkOpacity.get(edge.id) ?? 1) * Math.min(attention(edge.source), attention(edge.target))
    * (revealed?.has(edge.source) && revealed.has(edge.target) ? 1 : ambientLinks));
  return { nodeOpacity, linkOpacity };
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
