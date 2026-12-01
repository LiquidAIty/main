/**
 * Entity: Project Knowledge Graph
 * Relationship: Derives acquisition-window visibility, the 2D working population, and latest-signal chronological depth for the 3D knowledge funnel.
 */

import type { GraphMessageTimeline } from '../../features/hermes/graphMessageMetadata';
import type { GraphProjectionNode, GraphProjectionV1 } from './knowledgeGraphProjection';
import { graphEntryTime } from './knowledgeGraphDates';

type SupportSource = { sessionId: string; userHash: string; replyHash: string };
type Support = { id: string; authority: 'thinkgraph' | 'knowgraph'; acquiredAt: number | null; source?: SupportSource };
export type KnowledgeTick = { id: string; time: number; thinks: number; knows: number; entities?: number };
export type KnowledgePresentation = {
  nodeOpacity: Map<string, number>;
  linkOpacity: Map<string, number>;
  depth?: ReadonlyMap<string, number>;
  topSurface?: ReadonlySet<string>;
  attention?: { nodes: ReadonlyMap<string, number>; links: ReadonlyMap<string, number> };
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

export function entitySignalTimes(node: GraphProjectionNode): number[] {
  const properties = node.properties ?? {};
  return [node.lastMentionedAt, properties.lastMentionedAt, properties.last_mentioned_at,
    node.updatedAt, properties.updatedAt, properties.updated_at,
    node.ingestedAt, properties.ingestedAt, properties.ingested_at,
    node.createdAt, properties.createdAt, properties.created_at]
    .map(graphInstant).filter((time): time is number => time !== null);
}

function allEntitySignals(node: GraphProjectionNode): number[] {
  const joined = node.authority === 'joined' && Array.isArray(node.properties?.memberSignalTimes)
    ? node.properties.memberSignalTimes.filter((t): t is number => typeof t === 'number' && Number.isFinite(t)) : [];
  return [...entitySignalTimes(node), ...joined, ...supportRecords(node.properties, node.authority)
    .flatMap(record => record.acquiredAt === null ? [] : [record.acquiredAt])];
}

function retainedProminence(node: GraphProjectionNode): number {
  return Math.min(1, Math.max(0, node.nodeImportance?.value ?? 0, node.visual_jev_weight ?? 0));
}

export const MAX_GALAXY_DEPTH = 192;
export const KNOWLEDGE_SURFACE_Z = -48;
const DAY = 86_400_000;
type Buoyancy = ReadonlyMap<string, { z: number; priority: number; protected: boolean }>;

export function galaxyBuoyancy(nodes: readonly GraphProjectionNode[], _contributionSubjects: ReadonlySet<string>, asOf: number): Buoyancy {
  const latest = new Map(nodes.map(node => [node.id, Math.max(-Infinity, ...allEntitySignals(node).filter(t => t <= asOf))]));
  const moments = [...new Set(nodes.filter(node => !node.properties?.savedCardId && node.authority !== 'agentgraph')
    .map(node => latest.get(node.id)!).filter(Number.isFinite))].sort((a, b) => a - b);
  const first = moments[0], last = moments[moments.length - 1];
  const span = Math.max(DAY, last - first || 0);
  // The elapsed-time component preserves calendar distance. The empirical component
  // separates distinct observations during dense bursts. Equal timestamps share Z.
  const depthByTime = new Map(moments.map((time, index) => {
    const calendar = Math.min(1, (asOf - time) / Math.max(span, asOf - first, DAY));
    const order = moments.length > 1 ? 1 - index / (moments.length - 1) : 0;
    return [time, 0.72 * order + 0.28 * calendar];
  }));
  return new Map(nodes.map(node => {
    const anchored = Boolean(node.properties?.savedCardId) || node.authority === 'agentgraph';
    const depth = depthByTime.get(latest.get(node.id)!);
    // Unstamped nodes have no chronological rank. Keep them accessible at full range.
    return [node.id, { z: anchored ? 0 : KNOWLEDGE_SURFACE_Z - MAX_GALAXY_DEPTH * (depth ?? 1),
      priority: depth === undefined ? -1 : 1 - depth, protected: anchored }];
  }));
}

export function galaxyDepthOpacity(z: number): number {
  return 1 - 0.50 * Math.min(1, Math.max(0, (KNOWLEDGE_SURFACE_Z - z) / MAX_GALAXY_DEPTH));
}

export function galaxyDepthPresentation(range: KnowledgePresentation, buoyancy: Buoyancy): KnowledgePresentation {
  const depth = new Map([...buoyancy].map(([id, target]) => [id, target.z]));
  const candidates = [...buoyancy].filter(([id, target]) => target.priority >= 0 && !target.protected
    && (range.nodeOpacity.get(id) ?? 1) > 0).sort(([a, x], [b, y]) => y.priority - x.priority || a.localeCompare(b));
  const topSurface = new Set(candidates.slice(0, 64).map(([id]) => id));
  for (const [id, target] of buoyancy) if (target.protected) topSurface.add(id);
  return { ...range, depth, topSurface };
}

export function buildGalaxyKnowledgeRange(projection: GraphProjectionV1 | null, now = Date.now()) {
  const nodes = (projection?.nodes || []).map(node => ({
    node, supports: supportRecords(node.properties, node.authority),
    persistent: node.authority === 'agentgraph' || node.authority === 'codegraph' || Boolean(node.properties?.savedCardId),
  }));
  const chronologyByEntity = new Map<string, number>();
  const ticks = new Map<number, KnowledgeTick>();
  const entities = nodes.map(({ node, supports, persistent }) => {
    const latest = Math.max(-Infinity, ...allEntitySignals(node).filter(time => time <= now));
    // Relationships carry their own provenance. They never advance Entity chronology.
    if (!persistent && Number.isFinite(latest)) {
      chronologyByEntity.set(node.id, latest);
      const tick = ticks.get(latest) ?? { id: `acquired:${latest}`, time: latest, thinks: 0, knows: 0, entities: 0 };
      tick.entities = (tick.entities ?? 0) + 1;
      if (supports.some(item => item.authority === 'thinkgraph')) tick.thinks += 1;
      if (supports.some(item => item.authority === 'knowgraph')) tick.knows += 1;
      ticks.set(latest, tick);
    }
    return { id: node.id, persistent };
  });
  return { entities, edges: projection?.edges || [], ticks: [...ticks.values()].sort((a, b) => a.time - b.time),
    chronologyByEntity };
}

export function galaxyRangePresentation(model: ReturnType<typeof buildGalaxyKnowledgeRange>, range: KnowledgeWindow): KnowledgePresentation {
  const { start, end } = range;
  const all = start === -Infinity && end === Infinity;
  const nodeOpacity = new Map(model.entities.map(({ id, persistent }) => {
    const date = model.chronologyByEntity.get(id);
    return [id, all || persistent || (date !== undefined && date >= start && date <= end) ? 1 : 0];
  }));
  const linkOpacity = new Map(model.edges.map(edge => [edge.id,
    nodeOpacity.get(edge.source) && nodeOpacity.get(edge.target) ? 1 : 0,
  ]));
  return { nodeOpacity, linkOpacity };
}

export function buildKnowledgeRange(projection: GraphProjectionV1 | null, messages?: GraphMessageTimeline | null) {
  const nodes = (projection?.nodes || []).map(node => ({
    id: node.id, supports: supportRecords(node.properties, node.authority),
    agent: node.authority === 'agentgraph' || Boolean(node.properties?.savedCardId),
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
  const opacity = (first: number | null, events: number[], agent = false) => {
    if (all) return 1;
    if (Number.isFinite(end) && !agent && (first === null || first > end)) return 0;
    return events.some(time => time >= start && time <= end) ? 1 : 0.24;
  };
  const nodeOpacity = new Map(model.entities.map(node => [node.id, opacity(node.first, node.events, node.agent)]));
  const linkOpacity = new Map(model.edges.map(edge => [edge.id,
    !nodeOpacity.get(edge.source) || !nodeOpacity.get(edge.target) ? 0 : opacity(edge.first, edge.events),
  ]));
  return { nodeOpacity, linkOpacity };
}

export function workingKnowledgePresentation(projection: GraphProjectionV1, range: KnowledgePresentation,
  limit: number, through: number, revealed: ReadonlySet<string> | null,
  attention: ReadonlyMap<string, number>, contributions: ReadonlySet<string>) {
  const eligible = projection.nodes.filter(node => (range.nodeOpacity.get(node.id) ?? 1) > 0);
  const eligibleIds = new Set(eligible.map(node => node.id));
  const visible = new Set<string>();
  const connected = new Set<string>();
  const links = projection.edges.filter(({ id, source, target }) => eligibleIds.has(source)
    && eligibleIds.has(target) && (range.linkOpacity.get(id) ?? 1) > 0);
  for (const { source, target } of links) {
    if (attention.has(source)) connected.add(target);
    if (attention.has(target)) connected.add(source);
  }
  if (eligible.length <= limit) {
    for (const node of eligible) visible.add(node.id);
  } else {
    const ranked = eligible.map(node => ({ id: node.id, importance: retainedProminence(node),
      latest: supportRecords(node.properties, node.authority).reduce((value, item) =>
        item.acquiredAt !== null && item.acquiredAt <= through ? Math.max(value, item.acquiredAt) : value, -Infinity),
    })).sort((a, b) => (attention.get(b.id) ?? 0) - (attention.get(a.id) ?? 0)
      || Number(connected.has(b.id)) - Number(connected.has(a.id))
      || (range.nodeOpacity.get(b.id) ?? 1) - (range.nodeOpacity.get(a.id) ?? 1)
      || (b.importance + 0.08 * Number(contributions.has(b.id))) - (a.importance + 0.08 * Number(contributions.has(a.id)))
      || b.latest - a.latest || a.id.localeCompare(b.id));
    for (const node of ranked.slice(0, limit)) visible.add(node.id);
    for (const id of revealed || []) if (eligibleIds.has(id)) visible.add(id);
  }
  const nodeOpacity = new Map(range.nodeOpacity);
  for (const node of eligible) if (!visible.has(node.id)) nodeOpacity.set(node.id, 0);
  const linkOpacity = new Map(range.linkOpacity);
  const linkHeat = new Map<string, number>();
  for (const { id, source, target } of links) {
    if (!visible.has(source) || !visible.has(target)) linkOpacity.set(id, 0);
    else {
      const heat = Math.max(attention.get(source) ?? 0, attention.get(target) ?? 0);
      if (heat > 0) linkHeat.set(id, heat);
    }
  }
  const nodeHeat = new Map([...attention].filter(([id]) => visible.has(id)));
  return { presentation: { nodeOpacity, linkOpacity, attention: { nodes: nodeHeat, links: linkHeat } },
    eligible: eligible.length, visible: visible.size };
}
