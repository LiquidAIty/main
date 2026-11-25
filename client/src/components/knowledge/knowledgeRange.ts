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

const MAX_GALAXY_DEPTH = 192;
const SURFACE_BUOYANCY = 0.38;
type Buoyancy = ReadonlyMap<string, { z: number; priority: number; protected: boolean }>;

export function galaxyBuoyancy(nodes: readonly GraphProjectionNode[], contributionSubjects: ReadonlySet<string>, asOf: number,
  firstAcquisition?: ReadonlyMap<string, number>, chronology: readonly number[] = []): Buoyancy {
  const day = 86_400_000;
  const today = Math.floor(asOf / day) * day;
  const latest = new Map(nodes.map(node => [node.id, latestGraphActivity(node)]));
  const acquired = firstAcquisition ?? latest;
  const moments = [...new Set([...acquired.values(), ...chronology].filter(Number.isFinite))].sort((a, b) => a - b);
  const oldestFirst = new Map(moments.map((time, index) => [time,
    moments.length > 1 ? 1 - index / (moments.length - 1) : 0]));
  return new Map(nodes.map(node => {
    const prominence = retainedProminence(node);
    const jev = Math.min(1, Math.max(0, node.visual_jev_weight ?? 0));
    const days = Math.max(0, (today - (latest.get(node.id) ?? -Infinity)) / day);
    const priority = prominence + (1 - prominence) * 0.24 * (14 / (14 + days));
    const protectedSurface = Boolean(node.properties?.savedCardId) || node.authority === 'agentgraph'
      || node.authority === 'codegraph' || jev >= 0.65 || prominence >= 0.86;
    const age = oldestFirst.get(acquired.get(node.id) ?? -Infinity) ?? 0;
    const chronologicalDepth = Math.max(0, (age - 0.16) / 0.84) * (1 - 0.45 * prominence) * (1 - 0.65 * jev);
    const dormantDepth = Math.max(0, 1 - priority / SURFACE_BUOYANCY) ** 1.2;
    const depth = Math.max(chronologicalDepth, dormantDepth);
    const z = protectedSurface || !depth ? 0 : -MAX_GALAXY_DEPTH * depth;
    return [node.id, { z, priority, protected: protectedSurface || contributionSubjects.has(node.id) }];
  }));
}

export function galaxyDepthOpacity(z: number): number {
  return 1 - 0.84 * Math.min(1, Math.max(0, -z / MAX_GALAXY_DEPTH));
}

export function galaxyDepthPresentation(range: KnowledgePresentation, edges: GraphProjectionV1['edges'],
  buoyancy: Buoyancy, revealed: ReadonlySet<string> | null, budget = 180): KnowledgePresentation {
  const rangeOpacity = (id: string) => range.nodeOpacity.get(id) ?? 1;
  const depth = new Map([...buoyancy].map(([id, target]) => [id, revealed?.has(id) ? 0 : target.z]));
  const eligible = [...buoyancy].filter(([id]) => rangeOpacity(id) > 0);
  const essential = eligible.filter(([id, target]) => target.protected || revealed?.has(id));
  const ordinary = eligible.filter(([id, target]) => !target.protected && !revealed?.has(id))
    .sort(([a, left], [b, right]) => right.priority - left.priority || a.localeCompare(b));
  const visible = new Set([...essential, ...ordinary.slice(0, Math.max(0, budget - essential.length))].map(([id]) => id));
  const nodeOpacity = new Map(range.nodeOpacity);
  for (const id of buoyancy.keys()) nodeOpacity.set(id, visible.has(id) ? rangeOpacity(id) : 0);
  const linkOpacity = new Map(range.linkOpacity);
  for (const { id, source, target } of edges) {
    const endpoints = Math.min(nodeOpacity.get(source) ?? 1, nodeOpacity.get(target) ?? 1);
    const emphasis = revealed?.has(source) && revealed.has(target) ? 1 : 0.58;
    linkOpacity.set(id, (range.linkOpacity.get(id) ?? 1) * endpoints * emphasis);
  }
  return { depth, nodeOpacity, linkOpacity };
}

export function buildKnowledgeRange(projection: GraphProjectionV1 | null, messages?: GraphMessageTimeline | null) {
  const nodes = (projection?.nodes || []).map(node => ({
    id: node.id, supports: supportRecords(node.properties, node.authority),
    created: graphInstant(node.createdAt ?? node.properties?.createdAt ?? node.properties?.created_at),
    agent: node.authority === 'agentgraph' || Boolean(node.properties?.savedCardId),
  }));
  const records = new Map<string, Support>();
  const supportTimesByNode = new Map<string, number[]>();
  for (const node of nodes) {
    for (const support of node.supports) records.set(`${support.authority}:${support.id}`, support);
    supportTimesByNode.set(node.id, node.supports.flatMap(support => support.acquiredAt === null ? [] : [support.acquiredAt]));
  }
  const incidentTimes = new Map<string, Set<number>>();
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
    const events = first === null ? times : [first, ...times];
    if (first !== null) for (const id of [edge.source, edge.target]) {
      const incident = incidentTimes.get(id) ?? new Set<number>();
      for (const time of events) incident.add(time);
      incidentTimes.set(id, incident);
    }
    return { id: edge.id, source: edge.source, target: edge.target, first, events };
  });
  const entities = nodes.map(node => {
    const acquired = supportTimesByNode.get(node.id) || [];
    const events = [...new Set([node.created, ...(incidentTimes.get(node.id) ?? []), ...acquired]
      .filter((value): value is number => value != null))].sort((a, b) => a - b);
    return { ...node, first: events[0] ?? null, events };
  });
  const ticks = new Map<string, KnowledgeTick>();
  const messageByEvidence = new Map<string, string | null>();
  const byMessage = new Map((messages?.messages || []).map(message => [message.id, message]));
  const turnByMessage = new Map<string, string>();
  const turns = messages?.turns || [];
  for (const turn of turns) {
    const reply = byMessage.get(turn.replyId);
    if (!reply) continue;
    ticks.set(reply.id, { id: reply.id, time: reply.time, thinks: 0, knows: 0 });
    for (const messageId of turn.messageIds) turnByMessage.set(messageId, reply.id);
  }
  for (const message of messages?.messages || []) {
    if (!turns.length && !ticks.has(message.id)) ticks.set(message.id, { id: message.id, time: message.time, thinks: 0, knows: 0 });
    const tickId = turns.length ? turnByMessage.get(message.id) : message.id;
    if (tickId) for (const id of message.evidenceIds) {
      messageByEvidence.set(id, !messageByEvidence.has(id) || messageByEvidence.get(id) === tickId ? tickId : null);
    }
  }
  const tickByTime = new Map([...ticks.values()].map(tick => [tick.time, tick.id]));
  for (const row of [...entities, ...edges]) for (const time of row.events) {
    if (tickByTime.has(time)) continue;
    const id = `acquired:${time}`;
    tickByTime.set(time, id);
    ticks.set(id, { id, time, thinks: 0, knows: 0 });
  }
  const replyByPair = new Map<string, string | null>();
  for (const pair of messages?.pairs || []) {
    const key = `${pair.userHash}:${pair.replyHash}`;
    replyByPair.set(key, replyByPair.has(key) ? null : pair.messageId);
  }
  const unlinked = { thinks: 0, knows: 0 };
  const knownTurnBySupport = new Map<string, number>();
  for (const support of records.values()) {
    const source = support.source;
    const id = messageByEvidence.get(support.id) ?? (source?.sessionId === messages?.sessionId
      ? replyByPair.get(`${source?.userHash}:${source?.replyHash}`) : null);
    const bucket = support.authority === 'thinkgraph' ? 'thinks' : 'knows';
    const linked = id ? ticks.get(id) : undefined;
    if (linked) knownTurnBySupport.set(`${support.authority}:${support.id}`, linked.time);
    const tick = linked
      ?? (support.acquiredAt === null ? undefined : ticks.get(tickByTime.get(support.acquiredAt) ?? ''));
    if (tick) tick[bucket] += 1;
    else unlinked[bucket] += 1;
  }
  const chronologyByEntity = new Map<string, number>();
  for (const node of entities) {
    const known = node.first ?? Math.min(...node.supports.map(support =>
      knownTurnBySupport.get(`${support.authority}:${support.id}`) ?? Infinity));
    if (Number.isFinite(known)) chronologyByEntity.set(node.id, known);
  }
  return { entities, edges, ticks: [...ticks.values()].sort((left, right) => left.time - right.time),
    unlinked, turnByMessage, chronologyByEntity };
}

export function knowledgePresentation(model: ReturnType<typeof buildKnowledgeRange>, range: KnowledgeWindow): KnowledgePresentation {
  const { start, end } = range;
  const all = start === -Infinity && end === Infinity;
  const opacity = (events: number[]) => all || events.some(time => time >= start && time <= end) ? 1 : 0;
  const nodeOpacity = new Map(model.entities.map(node => [node.id, node.agent ? 1 : opacity(node.events)]));
  const linkOpacity = new Map(model.edges.map(edge => [edge.id,
    !nodeOpacity.get(edge.source) || !nodeOpacity.get(edge.target) ? 0 : opacity(edge.events),
  ]));
  return { nodeOpacity, linkOpacity };
}
