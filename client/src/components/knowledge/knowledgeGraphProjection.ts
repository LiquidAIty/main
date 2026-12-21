/**
 * Graph + less = more: less code that does the same work as more code is more useful.
 * Entity names the feature; Relationship explains why this file belongs and what it contributes.
 * Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
 * Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
 * Entity: Project Knowledge Graph
 * Relationship: This file defines provider projection contracts and composes exact same-name ThinkGraph and KnowGraph Entities into one joined presentation without merging graph authority.
 *
 * Entity: ThinkGraph
 * Relationship: This file presents exact Engraphis Entities and relationships with live support in the shared graph.
 * Entity: KnowGraph
 * Relationship: This file preserves exact Graphiti Entity and relationship identities as KnowGraph members of the shared presentation.
 * Entity: CodeGraph
 * Relationship: Keeps Code nodes distinct, connects completed backtests by exact Project subject IDs and preserves file connections.
 */

import { entitySignalTimes } from './knowledgeRange';
import { codeFeatureIncludes } from './codeGraphProjection';
import { GRAPH_THEME } from '../graph/graphVisualTokens';
import {
  isCanonicalEntityDirectory,
  readCanonicalEntityProviderPointers,
  type CanonicalEntityDirectory,
  type CanonicalEntityHeader,
} from './canonicalEntityDirectory';

export type GraphAuthority = 'thinkgraph' | 'knowgraph';

export type GraphVisualLayer = GraphAuthority | 'codegraph';

export type GraphLayerVisibility = Record<GraphVisualLayer, boolean>;

export const DEFAULT_GRAPH_LAYER_VISIBILITY: GraphLayerVisibility = Object.freeze({
  thinkgraph: true,
  knowgraph: true,
  codegraph: false,
});

// Agents retain the unmodified Engraphis spectrum. Code uses its own green identity.
export const AGENT_GRAPH_MATERIAL = {
  material_kind: 'joined-cyber', material_role: 'AGENT_MATERIAL',
  material_surface: GRAPH_THEME.surface.base, color: '#8d61ff',
} as const;
export const CODE_GRAPH_PALETTE = { green: '#60d995', emerald: '#2ba877', mint: '#98f3bd' } as const;
export const CODE_GRAPH_LAYER_COLOR = CODE_GRAPH_PALETTE.green;
export const CODE_GRAPH_MATERIAL = {
  material_kind: 'joined-cyber', material_role: 'CODE_MATERIAL',
  material_surface: GRAPH_THEME.surface.base, color: CODE_GRAPH_LAYER_COLOR,
} as const;

export type GraphSurfaceAuthority = GraphAuthority | 'joined' | 'codegraph';

const GRAPH_NODE_MATERIALS = {
  think: 'THINK_MATERIAL',
  know: 'KNOW_MATERIAL',
  paired: 'PAIRED_CYBER_MATERIAL',
} as const;

export type GraphNodeMaterialRole = typeof GRAPH_NODE_MATERIALS[keyof typeof GRAPH_NODE_MATERIALS]
  | typeof CODE_GRAPH_MATERIAL.material_role | typeof AGENT_GRAPH_MATERIAL.material_role;

export type SolarpunkColors = {
  think: string;
  know: string;
  thinkRelationship: string;
  knowRelationship: string;
};

export const DEFAULT_SOLARPUNK_COLORS: SolarpunkColors = {
  think: '#57C2CD',
  know: '#F1B44D',
  thinkRelationship: '#57C2CD',
  knowRelationship: '#F1B44D',
};

// The server-owned graph projection contract rendered by the provider surfaces.

export type GraphProjectionNode = {
  id: string;
  canonicalId?: string;
  canonicalName?: string;
  entityKind?: string;
  label: string;
  title?: string;
  type?: string;
  labels?: string[];
  authority?: string;
  projectId?: string;
  createdAt?: string;
  validFrom?: string;
  validTo?: string | null;
  ingestedAt?: string;
  updatedAt?: string;
  mentionCount?: number;
  lastMentionedAt?: string;
  properties?: Record<string, unknown>;
  degree?: number;
  semantic_mass?: number;
  gravity_mass?: number;
  visual_radius?: number;
  visual_size_weight?: number;
  visual_jev_weight?: number;
  nodeImportance?: { relationships: number; records: number; value: number };
  etype?: string;
  anchor_role?: 'global' | 'community' | null;
  system_anchor_id?: string;
  community_id?: string;
  scene_rank?: number;
  ghost?: boolean;
  material_kind?: 'solarpunk' | 'joined-cyber';
  material_role?: GraphNodeMaterialRole;
  material_blue?: string;
  material_orange?: string;
  material_surface?: string;
  material_think_active?: boolean;
  material_know_active?: boolean;
  material_code_present?: boolean;
};

export type GraphProjectionEdge = {
  id: string;
  source: string;
  target: string;
  directed?: boolean;
  predicate: string;
  relation?: string;
  label?: string;
  mentionCount?: number;
  lastMentionedAt?: string;
  properties?: Record<string, unknown>;
  provenance?: Record<string, unknown>;
  provenanceCount?: number;
  underlying_edge_ids?: string[];
  validFrom?: string;
  validTo?: string | null;
  relationship_strength?: number;
  label_confidence?: number;
  strength?: number;
  spring_strength?: number;
  rest_length?: number;
  visual_width?: number;
  layer?: string;
  material_kind?: 'solarpunk';
  material_authority?: GraphVisualLayer;
  material_color?: string;
};

export type GraphProjectionV1 = {
  schemaVersion: string;
  authority?: string;
  projectId: string;
  revision?: string;
  analysis?: {
    revision: string;
    communities: Array<{ id: string; memberCount: number; members: string[]; centralNodes: string[]; gateways: string[] }>;
    gaps: Array<{ source: string; target: string; edgeClass: 'derived'; derivedType: string; reason: string }>;
    durationMs: number;
  };
  scene?: { nodes: GraphProjectionNode[]; edges: GraphProjectionEdge[]; [key: string]: unknown };
  embedding?: Record<string, unknown>;
  counts?: { nodes: number; edges: number };
  nodes: GraphProjectionNode[];
  edges: GraphProjectionEdge[];
  canonicalEntityDirectory?: CanonicalEntityDirectory | null;
};

export type JoinedGraphNodeVariant = {
  authority: GraphAuthority;
  node: GraphProjectionNode;
};

/** Keep saved Cards and their edges out of Jev and the 3D knowledge forces. */
export function knowledgePhysicsProjection(projection: GraphProjectionV1): GraphProjectionV1 {
  const scene = projection.scene;
  const actorIds = new Set([...projection.nodes, ...(scene?.nodes ?? [])]
    .filter(node => node.authority === 'agentgraph' || node.properties?.savedCardId || ('layout_anchor' in node && node.layout_anchor))
    .map(node => node.id));
  const operational = (edge: GraphProjectionEdge) => edge.layer === 'agentgraph'
    || edge.properties?.providerSemanticLayer === 'agentgraph' || actorIds.has(edge.source) || actorIds.has(edge.target);
  const sceneLinks = Array.isArray(scene?.links) ? scene.links as GraphProjectionEdge[] : undefined;
  if (!actorIds.size && !projection.edges.some(operational)
    && !scene?.edges?.some(operational) && !sceneLinks?.some(operational)) return projection;

  const edges = projection.edges.filter(edge => !operational(edge));
  const subjects = projection.nodes.filter(node => !actorIds.has(node.id));
  const importance = graphNodeImportance(subjects, edges);
  const withImportance = (node: GraphProjectionNode) => node.nodeImportance && node.authority !== 'codegraph'
    ? { ...node, nodeImportance: importance.get(node.id) } : node;
  const nodes = subjects.map(withImportance);
  return { ...projection, nodes, edges, counts: { nodes: nodes.length, edges: edges.length },
    ...(scene && { scene: { ...scene, nodes: scene.nodes.filter(node => !actorIds.has(node.id)).map(withImportance),
      edges: (scene.edges ?? sceneLinks ?? []).filter(edge => !operational(edge)),
      ...(sceneLinks && { links: sceneLinks.filter(edge => !operational(edge)) }) } }) };
}

function attachedWordCount(node: GraphProjectionNode): number {
  const value = Number(node.properties?.attachedWordCount);
  return Number.isFinite(value) && value > 0 ? value : 0;
}

export function graphNodeImportance(nodes: GraphProjectionNode[], edges: GraphProjectionEdge[]) {
  const incident = new Map(nodes.map(node => [node.id, new Set<string>()]));
  for (const edge of edges) {
    if (!edge.id || edge.layer === 'codegraph' || edge.validTo || edge.properties?.invalidAt
      || edge.properties?.expiredAt || edge.properties?.validTo
      || ['historical', 'invalidated', 'expired', 'superseded', 'closed'].includes(String(edge.properties?.temporalStatus))) continue;
    for (const id of edge.underlying_edge_ids?.length ? edge.underlying_edge_ids : [edge.id]) {
      if (!id) continue;
      const key = `${edge.layer || ''}:${id}`;
      incident.get(edge.source)?.add(key);
      incident.get(edge.target)?.add(key);
    }
  }
  // The inspected Project had 90th-percentile counts of 4 links and 3 records.
  // Fixed caps above that range keep layers and outliers from rescaling other nodes.
  return new Map(nodes.map(node => {
    const ids = node.properties?.supportingRecordIds;
    const records = Array.isArray(ids) ? new Set(ids.filter(id => typeof id === 'string' && id)).size : 0;
    const relationships = incident.get(node.id)?.size || 0;
    const value = 0.5 * Math.min(1, Math.log1p(relationships) / Math.log1p(8))
      + 0.5 * Math.min(1, Math.log1p(records) / Math.log1p(6));
    return [node.id, { relationships, records, value }];
  }));
}

export type JoinedGraphEdgeVariant = {
  authority: GraphAuthority;
  edge: GraphProjectionEdge;
};

export type JoinedGraphPresentation = {
  projection: GraphProjectionV1;
  providerProjections: Record<GraphAuthority, GraphProjectionV1>;
  nodeVariants: Map<string, JoinedGraphNodeVariant[]>;
  edgeVariants: Map<string, JoinedGraphEdgeVariant>;
  visualNodeIdByProviderMember: Map<string, string>;
  codeProviderProjection?: GraphProjectionV1;
  codeNodeVariants?: Map<string, GraphProjectionNode>;
  codeEdgeVariants?: Map<string, GraphProjectionEdge>;
  visualNodeIdByCodeProviderMember?: Map<string, string>;
  layerVisibility?: GraphLayerVisibility;
};

export type GraphViewContext = {
  selectionId?: string;
  map: {
    schemaVersion: 'project-entity-map';
    projectId: string;
    sources: GraphLayerVisibility;
    entities: Array<{ id: string; name: string; providers: Array<{ authority: GraphVisualLayer; id: string }>;
      filePath?: string; files?: string[]; categories?: string[]; weight?: number }>;
    relationships: Array<{ id: string; source: string; target: string; authority: GraphVisualLayer;
      label: string; probability?: number }>;
  };
  openNode: Record<string, unknown> | null;
};

/** Publish visible Entity identities only; relationship discovery remains model-authored. */
export function displayedEntityMap(presentation: JoinedGraphPresentation): GraphViewContext['map'] {
  const entities = presentation.projection.nodes.map(node => {
    const providers: Array<{ authority: GraphVisualLayer; id: string }> =
      (presentation.nodeVariants.get(node.id) || []).map(item => ({ authority: item.authority, id: item.node.id }));
    const code = presentation.codeNodeVariants?.get(node.id);
    if (code) providers.push({ authority: 'codegraph', id: code.id });
    return { id: node.id, name: node.label, providers,
      ...(code?.properties?.recordKind === 'feature'
        ? { categories: [String(code.properties.featureName)],
          files: Array.isArray(code.properties.memberFilePaths) ? code.properties.memberFilePaths as string[] : [] } : {}),
      ...(code && typeof code.properties?.filePath === 'string'
        ? { filePath: code.properties.filePath, categories: Array.isArray(code.properties.features)
          ? code.properties.features.filter((name): name is string => typeof name === 'string') : [] } : {}),
    };
  });
  return { schemaVersion: 'project-entity-map', projectId: presentation.projection.projectId,
    sources: { ...(presentation.layerVisibility || DEFAULT_GRAPH_LAYER_VISIBILITY) }, entities, relationships: [] };
}

export function solarpunkMaterialFields(
  source: 'think' | 'know' | 'paired',
  thinkActive = false,
  knowActive = false,
  colors: SolarpunkColors = DEFAULT_SOLARPUNK_COLORS,
): Pick<GraphProjectionNode,
  | 'material_kind'
  | 'material_role'
  | 'material_blue'
  | 'material_orange'
  | 'material_surface'
  | 'material_think_active'
  | 'material_know_active'> {
  // Solarpunk is the established iridescent treatment. Keep the renderer's
  // existing wire tags; changing those to its split-disc tags changes the paint.
  return {
    material_kind: 'joined-cyber',
    material_role: GRAPH_NODE_MATERIALS[source],
    material_blue: colors.think,
    material_orange: colors.know,
    material_surface: GRAPH_THEME.surface.base,
    material_think_active: thinkActive,
    material_know_active: knowActive,
  };
}

export function providerMemberKey(authority: GraphAuthority, providerId: string): string {
  return `${authority}:${providerId}`;
}

function providerRenderId(authority: GraphAuthority, providerId: string): string {
  return `${authority}:${encodeURIComponent(providerId)}`;
}

export function visualSourceKind(variants: JoinedGraphNodeVariant[]): 'think' | 'know' | 'paired' {
  const authorities = new Set(variants.map(variant => variant.authority));
  return authorities.size > 1 ? 'paired'
    : authorities.has('knowgraph') ? 'know' : 'think';
}

type CanonicalEntityIndex = {
  directory: CanonicalEntityDirectory;
  byProviderId: Record<GraphAuthority, Map<string, CanonicalEntityHeader>>;
};

function canonicalEntityIndex(
  thinkProjection: GraphProjectionV1,
  knowProjection: GraphProjectionV1,
): CanonicalEntityIndex | null {
  const directory = thinkProjection.canonicalEntityDirectory;
  if (!isCanonicalEntityDirectory(directory)
    || !thinkProjection.projectId
    || thinkProjection.projectId !== knowProjection.projectId
    || directory.projectId !== thinkProjection.projectId) return null;

  const byProviderId: CanonicalEntityIndex['byProviderId'] = {
    thinkgraph: new Map(),
    knowgraph: new Map(),
  };
  const counts = { thinkgraph: 0, knowgraph: 0 };
  for (const entity of directory.entities) {
    const pointers = readCanonicalEntityProviderPointers(entity);
    if (!pointers) return null;
    for (const pointer of pointers) {
      if (byProviderId[pointer.authority].has(pointer.entityId)) return null;
      byProviderId[pointer.authority].set(pointer.entityId, entity);
      counts[pointer.authority] += 1;
    }
  }
  if (counts.thinkgraph !== directory.counts.engraphis
    || counts.knowgraph !== directory.counts.graphiti) return null;
  return { directory, byProviderId };
}

function canonicalEntityHeader(
  index: CanonicalEntityIndex | null,
  authority: GraphAuthority,
  node: GraphProjectionNode,
): CanonicalEntityHeader | null {
  const header = index?.byProviderId[authority].get(node.id);
  if (!header
    || node.canonicalName !== header.canonicalName
    || node.label !== header.canonicalName
    || node.projectId !== index!.directory.projectId) return null;
  return header;
}

function presentationNode(
  visualId: string,
  variants: JoinedGraphNodeVariant[],
): GraphProjectionNode {
  const primary = variants.find(variant => variant.authority === 'thinkgraph') || variants[0];
  const sourceKind = visualSourceKind(variants);
  return {
    ...primary.node,
    id: visualId,
    canonicalId: undefined,
    authority: 'joined',
    ...solarpunkMaterialFields(sourceKind, false, false),
    properties: {
      ...(primary.node.properties || {}),
      ...(variants.length > 1 && { memberSignalTimes: variants.flatMap(variant => entitySignalTimes(variant.node)) }),
      attachedWordCount: variants.reduce((total, variant) => total + attachedWordCount(variant.node), 0),
      supportingRecordIds: variants.flatMap(variant => {
        const ids = variant.node.properties?.supportingRecordIds;
        return Array.isArray(ids) ? ids.map(id => providerMemberKey(variant.authority, id)) : [];
      }),
      supportingRecords: variants.flatMap(variant => {
        const records = variant.node.properties?.supportingRecords;
        return Array.isArray(records) ? records : [];
      }),
    },
  } as GraphProjectionNode;
}

/**
 * Builds one non-authoritative renderer view over the two provider projections.
 * A complete current Entity directory supplies each authority's exact
 * stored canonical name, kind, provider identity, Project, and revision. The
 * single mixed presentation
 * co-covers a name only when exactly one projection record from each authority
 * byte-matches its own header. No label normalization, fuzzy/alias inference,
 * shared provider ID, or persisted cross-graph identity is introduced.
 */

export function composeThinkKnowPresentation(
  thinkProjection: GraphProjectionV1,
  knowProjection: GraphProjectionV1,
): JoinedGraphPresentation {
  const providerProjections = {
    thinkgraph: thinkProjection,
    knowgraph: knowProjection,
  };
  const thinkEndpoints = new Set(thinkProjection.edges.flatMap(edge => [edge.source, edge.target]));
  // Engraphis retains the Entity after its final Think retires for historical readback.
  const visibleThinkNodes = thinkProjection.nodes.filter(node => {
    const { evidence, references } = node.properties || {};
    return thinkEndpoints.has(node.id) || node.mentionCount !== 0
      || !Array.isArray(evidence) || evidence.length > 0
      || !Array.isArray(references) || references.length > 0;
  });
  const entityIndex = canonicalEntityIndex(thinkProjection, knowProjection);
  const eligibleByName: Record<GraphAuthority, Map<string, GraphProjectionNode[]>> = {
    thinkgraph: new Map(),
    knowgraph: new Map(),
  };
  const registerEligible = (authority: GraphAuthority, node: GraphProjectionNode) => {
    const header = canonicalEntityHeader(entityIndex, authority, node);
    if (!header) return;
    const records = eligibleByName[authority].get(header.canonicalName) || [];
    if (records.some(record => record.id === node.id)) return;
    records.push(node);
    eligibleByName[authority].set(header.canonicalName, records);
  };
  visibleThinkNodes.forEach(node => registerEligible('thinkgraph', node));
  knowProjection.nodes.forEach(node => registerEligible('knowgraph', node));
  const pairedNames = new Set([...eligibleByName.thinkgraph.entries()]
    .filter(([name, records]) => records.length === 1
      && eligibleByName.knowgraph.get(name)?.length === 1)
    .map(([name]) => name));
  const nodeVariants = new Map<string, JoinedGraphNodeVariant[]>();
  const visualNodeIdByProviderMember = new Map<string, string>();
  const addNode = (authority: GraphAuthority, node: GraphProjectionNode) => {
    const memberKey = providerMemberKey(authority, node.id);
    if (visualNodeIdByProviderMember.has(memberKey)) return;
    const header = canonicalEntityHeader(entityIndex, authority, node);
    const visualId = header && pairedNames.has(header.canonicalName)
      ? `node-name:${encodeURIComponent(header.canonicalName)}`
      : providerRenderId(authority, node.id);
    const variants = nodeVariants.get(visualId) || [];
    variants.push({ authority, node });
    nodeVariants.set(visualId, variants);
    visualNodeIdByProviderMember.set(memberKey, visualId);
  };
  visibleThinkNodes.forEach(node => addNode('thinkgraph', node));
  knowProjection.nodes.forEach(node => addNode('knowgraph', node));

  const nodes = [...nodeVariants.entries()]
    .map(([visualId, variants]) => presentationNode(visualId, variants));
  const visibleNodeIds = new Set(nodes.map(node => node.id));
  for (const [memberKey, visualId] of visualNodeIdByProviderMember) {
    if (!visibleNodeIds.has(visualId)) visualNodeIdByProviderMember.delete(memberKey);
  }
  const edgeVariants = new Map<string, JoinedGraphEdgeVariant>();
  const edges: GraphProjectionEdge[] = [];
  const addEdges = (authority: GraphAuthority, projection: GraphProjectionV1) => {
    for (const edge of projection.edges) {
      const source = visualNodeIdByProviderMember.get(providerMemberKey(authority, edge.source));
      const target = visualNodeIdByProviderMember.get(providerMemberKey(authority, edge.target));
      if (!source || !target || !visibleNodeIds.has(source) || !visibleNodeIds.has(target)) continue;
      const visualId = providerRenderId(authority, edge.id);
      if (edgeVariants.has(visualId)) continue;
      edges.push({
        ...edge,
        id: visualId,
        source,
        target,
        layer: authority,
        properties: {
          ...(edge.properties || {}),
          ...(edge.layer ? { providerSemanticLayer: edge.layer } : {}),
        },
      });
      edgeVariants.set(visualId, { authority, edge });
    }
  };
  addEdges('thinkgraph', thinkProjection);
  addEdges('knowgraph', knowProjection);
  const importance = graphNodeImportance(nodes, edges);
  for (const node of nodes) node.nodeImportance = importance.get(node.id);

  return {
    projection: {
      schemaVersion: 'think-know.presentation.v1',
      authority: 'joined',
      projectId: thinkProjection.projectId || knowProjection.projectId,
      revision: `${thinkProjection.revision || ''}:${knowProjection.revision || ''}`,
      counts: { nodes: nodes.length, edges: edges.length },
      nodes,
      edges,
      ...(entityIndex
        ? { canonicalEntityDirectory: entityIndex.directory }
        : {}),
    },
    providerProjections,
    nodeVariants,
    edgeVariants,
    visualNodeIdByProviderMember,
  };
}

function hiddenProviderProjection(projection: GraphProjectionV1): GraphProjectionV1 {
  return {
    ...projection,
    scene: undefined,
    counts: { nodes: 0, edges: 0 },
    nodes: [],
    edges: [],
  };
}

function codeProviderRenderId(providerId: string): string {
  return `codegraph:${encodeURIComponent(providerId)}`;
}

type EntityNameCandidate = { id: string; label: string };
type EntityNameMatch = {
  status: 'matched' | 'ambiguous' | 'unmatched';
  entity?: EntityNameCandidate;
  candidates: Array<EntityNameCandidate & { score: number }>;
};

function normalizedEntityName(value: string): string {
  return value.normalize('NFKC').toLowerCase().replace(/[_/.,:;+\-]+/g, ' ').replace(/[^\p{L}\p{N}\s]/gu, '').replace(/\s+/g, ' ').trim();
}

function diceBigrams(a: string, b: string): number {
  if (a === b) return 1;
  if (a.length < 2 || b.length < 2) return 0;
  const pairs = new Map<string, number>();
  for (let i = 0; i < a.length - 1; i++) { const p = a.slice(i, i + 2); pairs.set(p, (pairs.get(p) || 0) + 1); }
  let overlap = 0;
  for (let i = 0; i < b.length - 1; i++) { const p = b.slice(i, i + 2); const n = pairs.get(p) || 0; if (n > 0) { overlap++; pairs.set(p, n - 1); } }
  return 2 * overlap / Math.max(1, a.length - 1 + b.length - 1);
}

function entityNameScore(a: string, b: string): number {
  if (a === b) return 1;
  const ta = new Set(a.split(' ').filter(Boolean));
  const tb = new Set(b.split(' ').filter(Boolean));
  const overlap = [...ta].filter(token => tb.has(token)).length;
  if (!overlap) return 0;
  const tokenDice = 2 * overlap / Math.max(1, ta.size + tb.size);
  const subset = overlap === Math.min(ta.size, tb.size) ? 1 : 0;
  return 0.5 * tokenDice + 0.35 * diceBigrams(a, b) + 0.15 * subset;
}

/** Fuzzy Entity identity for CodeGraph Feature labels: unique best normalized match wins; close ties are reported. */
export function fuzzyEntityNameMatch(featureName: string, candidates: EntityNameCandidate[]): EntityNameMatch {
  const key = normalizedEntityName(featureName);
  if (!key) return { status: 'unmatched', candidates: [] };
  const exact = candidates.filter(candidate => normalizedEntityName(candidate.label) === key);
  if (exact.length === 1) return { status: 'matched', entity: exact[0], candidates: [{ ...exact[0], score: 1 }] };
  if (exact.length > 1) return { status: 'ambiguous', candidates: exact.map(candidate => ({ ...candidate, score: 1 })) };
  const scored = candidates.map(candidate => ({ ...candidate, score: entityNameScore(key, normalizedEntityName(candidate.label)) }))
    .filter(candidate => candidate.score >= 0.5).sort((a, b) => b.score - a.score);
  if (!scored.length) return { status: 'unmatched', candidates: [] };
  if (scored.length === 1 || scored[0].score - scored[1].score >= 0.2) {
    return { status: 'matched', entity: scored[0], candidates: scored.slice(0, 3) };
  }
  return { status: 'ambiguous', candidates: scored.slice(0, 3) };
}

export function composeVisibleGraphLayers(
  thinkProjection: GraphProjectionV1,
  knowProjection: GraphProjectionV1,
  codeProjection: GraphProjectionV1,
  layerVisibility: GraphLayerVisibility,
  expandedCodeFeatureId?: string | null,
  expandedFileId?: string | null,
  originEntityId?: string | null,
): JoinedGraphPresentation {
  const full = composeThinkKnowPresentation(thinkProjection, knowProjection);
  const joined = layerVisibility.thinkgraph && layerVisibility.knowgraph ? full : composeThinkKnowPresentation(
    layerVisibility.thinkgraph
      ? thinkProjection
      : hiddenProviderProjection(thinkProjection),
    layerVisibility.knowgraph
      ? knowProjection
      : hiddenProviderProjection(knowProjection),
  );
  if (joined !== full) {
    const importance = new Map(full.projection.nodes.map(node => [node.id, node.nodeImportance]));
    for (const node of joined.projection.nodes) {
      const member = joined.nodeVariants.get(node.id)?.[0];
      if (!member) continue;
      const fullId = full.visualNodeIdByProviderMember.get(providerMemberKey(member.authority, member.node.id));
      if (fullId) node.nodeImportance = importance.get(fullId);
    }
  }
  if (layerVisibility.codegraph
    && codeProjection.projectId !== joined.projection.projectId) {
    throw new Error('codegraph_layer_project_mismatch');
  }
  const codeNodeVariants = new Map<string, GraphProjectionNode>();
  const codeEdgeVariants = new Map<string, GraphProjectionEdge>();
  const visualNodeIdByCodeProviderMember = new Map<string, string>();
  const executionEdges = new Map<string, GraphProjectionEdge>();
  const entityCandidates = joined.projection.nodes.map(node => ({ id: node.id, label: node.label }));
  const fuzzyMatches = new Map<string, EntityNameMatch>();
  const matchFeature = (featureName: string) => {
    let match = fuzzyMatches.get(featureName);
    if (!match) { match = fuzzyEntityNameMatch(featureName, entityCandidates); fuzzyMatches.set(featureName, match); }
    return match;
  };
  const associatedKnowledgeIds = new Set<string>();
  const expandedFeature = codeProjection.nodes.find(node => node.id === expandedCodeFeatureId
    && node.properties?.recordKind === 'feature');
  const originMatch = expandedFeature && expandedFeature.properties?.sourceAuthority !== 'builder-code-set'
    && expandedFeature.properties?.sourceAuthority !== 'quant-backtest-work' && layerVisibility.codegraph && originEntityId
    ? matchFeature(String(expandedFeature.properties?.featureName)) : undefined;
  const origin = originMatch?.status === 'matched' && originMatch.entity?.id === originEntityId
    ? joined.projection.nodes.find(node => node.id === originEntityId) : undefined;
  if (origin && expandedFeature) {
    associatedKnowledgeIds.add(origin.id);
    codeNodeVariants.set(origin.id, expandedFeature);
    visualNodeIdByCodeProviderMember.set(expandedFeature.id, origin.id);
  }
  const expandedIds = new Set(codeProjection.nodes.filter(node => node.properties?.recordKind === 'file'
    && (expandedFileId ? node.id === expandedFileId : codeFeatureIncludes(expandedFeature,node))).map(node => node.id));
  const seeds = new Set(expandedIds);
  if (expandedFeature) for (const edge of codeProjection.edges) {
    if (edge.properties?.structuralAuthority !== 'cbm' || !['CALLS', 'IMPORTS'].includes(edge.predicate)) continue;
    if (seeds.has(edge.source)) expandedIds.add(edge.target);
    if (seeds.has(edge.target)) expandedIds.add(edge.source);
  }
  const codeRecords = expandedFeature
    ? codeProjection.nodes.filter(node => node.properties?.recordKind === 'file' && expandedIds.has(node.id))
    : codeProjection.nodes.filter(node => node.properties?.recordKind === 'feature');
  const codeNodes = layerVisibility.codegraph
    ? codeRecords.flatMap(node => {
      const backtests = node.properties?.sourceAuthority === 'quant-backtest-work' ? node.properties.backtests : null;
      const match = !expandedFeature && !backtests && node.properties?.sourceAuthority !== 'builder-code-set'
        ? matchFeature(String(node.properties?.featureName)) : undefined;
      const joinedEntity = match?.status === 'matched' && match.entity
        ? joined.projection.nodes.find(entity => entity.id === match.entity?.id) : undefined;
      const visualId = codeProviderRenderId(node.id);
      codeNodeVariants.set(visualId, node);
      visualNodeIdByCodeProviderMember.set(node.id, visualId);
      if (joinedEntity) {
        associatedKnowledgeIds.add(joinedEntity.id);
        // Retain the existing Inspector shortcut. Code always has its own selectable node.
        if (!codeNodeVariants.has(joinedEntity.id)) codeNodeVariants.set(joinedEntity.id, node);
      }
      if (Array.isArray(backtests)) for (const work of backtests) {
        if (!work?.work) continue;
        for (const role of ['ticker','bot'] as const) {
          const ref=work[role];
          if (!ref?.entityId || !['thinkgraph','knowgraph'].includes(ref.authority)) continue;
          const source=joined.visualNodeIdByProviderMember.get(providerMemberKey(ref.authority,ref.entityId));
          if (!source) continue;
          const predicate=role==='ticker'?'BACKTESTED_WITH':'BOT_IMPLEMENTATION';
          const id=codeProviderRenderId(JSON.stringify([source,predicate,node.id]));
          if(executionEdges.has(id))continue;
          const link:GraphProjectionEdge={id,source,target:visualId,predicate,layer:'codegraph',
            properties:{evidence:'Completed backtest Work '+work.work+' · '+work.symbol+' · '+work.completed,
              workId:work.work, studyId:work.study, relationship:role==='ticker'?
                'Historical simulation with this bot':'Bot subject of this saved simulation. Source files show current code.'}};
          executionEdges.set(id,link);
          codeEdgeVariants.set(id,link);
        }
      }
      return [{
        ...node, id: visualId, authority: 'codegraph' as const,
        ...(match?.status === 'ambiguous' ? { properties: { ...node.properties,
          entityMatch: { status: 'ambiguous', candidates: match.candidates.map(({ id, label, score }) => ({ id, label, score: Number(score.toFixed(3)) })) } } } : {}),
      }];
    }) : [];
  const visibleCodeNodeIds = new Set([...joined.projection.nodes, ...codeNodes].map(node => node.id));
  const codeEdges = layerVisibility.codegraph && expandedFeature
    ? codeProjection.edges.flatMap((edge): GraphProjectionEdge[] => {
      const source = visualNodeIdByCodeProviderMember.get(edge.source);
      const target = visualNodeIdByCodeProviderMember.get(edge.target);
      if (!source || !target
        || !visibleCodeNodeIds.has(source)
        || !visibleCodeNodeIds.has(target)) return [];
      const visualId = codeProviderRenderId(edge.id);
      codeEdgeVariants.set(visualId, edge);
      return [{
        ...edge,
        id: visualId,
        source,
        target,
        layer: 'codegraph',
        properties: { ...(edge.properties || {}) },
      }];
    })
    : [];
  const knowledgeNodes = expandedFeature ? (origin ? [origin] : []) : joined.projection.nodes;
  const nodes = [...codeNodes, ...knowledgeNodes.map(node => ({
    ...node, material_code_present: associatedKnowledgeIds.has(node.id),
  }))];
  const edges = [...(expandedFeature ? [] : joined.projection.edges), ...executionEdges.values(), ...codeEdges];
  return {
    ...joined,
    projection: {
      ...joined.projection,
      schemaVersion: 'think-know-code.presentation.v1',
      revision: [
        joined.projection.revision || '',
        layerVisibility.codegraph ? codeProjection.revision || '' : '',
        layerVisibility.thinkgraph ? 'think-on' : 'think-off',
        layerVisibility.knowgraph ? 'know-on' : 'know-off',
        layerVisibility.codegraph ? 'code-on' : 'code-off',
      ].join(':'),
      counts: { nodes: nodes.length, edges: edges.length },
      nodes,
      edges,
    },
    codeProviderProjection: codeProjection,
    codeNodeVariants,
    codeEdgeVariants,
    visualNodeIdByCodeProviderMember,
    layerVisibility: { ...layerVisibility },
  };
}
