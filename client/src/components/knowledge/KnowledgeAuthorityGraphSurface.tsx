/**
 * Graph + less = more: less code that does the same work as more code is more useful.
 * Entity names the feature; Relationship explains why this file belongs and what it contributes.
 * Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
 * Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
 * Entity: Project Knowledge Graph
 * Relationship: Shares the graph materials and navigates exact provider relationships in the same 2D or 3D scene, with separate layer health and Inspector state.
 * Entity: ThinkGraph
 * Relationship: This file renders exact Engraphis nodes, relationships, Think records, native mention references, Jev provenance, and confirmed removal actions.
 * Entity: KnowGraph
 * Relationship: This file renders exact Graphiti Entities, relationships, atomic and historical Knows, sources, and confirmed episode removal actions.
 * Entity: CodeGraph
 * Relationship: Shares Builder sets, declared features, selected files and CBM connections across the 2D and 3D graph views.
 * Entity: Jev Decisions
 * Relationship: This file presents validated relationship probabilities as transient physics without writing graph meaning.
 * Entity: Magnetic Tasks
 * Relationship: Links selected mission assignments, Works and attributed reports to the participating agents and exact recorded Entity subjects.
 */

import { lazy, Suspense, useContext, useEffect, useId, useMemo, useRef, useState, type CSSProperties } from 'react';
import '../../vendor/engraphis/vendor/d3.min.js';
import '../../vendor/engraphis/vendor/force-graph.min.js';
import '../../vendor/engraphis/engraphis-graph.js';

import RightGlassDrawer from '../graph/RightGlassDrawer';
import { GraphNavigationControls, GraphPaperBackground } from '../graph/GraphCanvasChrome';
import { useLiquidFilmAppearance } from '../graph/LiquidFilmSettings';
import { GRAPH_THEME, wallControlStyle } from '../graph/graphVisualTokens';
import { buildGalaxyKnowledgeRange, buildKnowledgeRange, galaxyBuoyancy, galaxyDepthPresentation, galaxyRangePresentation, graphEvidenceWasAvailable,
  knowledgePresentation, workingKnowledgePresentation, type KnowledgePresentation } from './knowledgeRange';
import KnowledgeRangeSlider from './KnowledgeRangeSlider';
import type { GraphDepthScene, SpatialNode } from './knowledgeGraphSpatialLayout';
import type { DepthCamera } from './KnowledgeGraphDepthView';
import type { GraphMessageTimeline } from '../../features/hermes/graphMessageMetadata';
import {
  applyJevGraphPhysics,
  JEV_GRAPH_PHYSICS_PROFILE_LABELS,
  JEV_GRAPH_PHYSICS_PROFILES,
  type JevGraphPhysicsProfile,
} from './jevGraphPhysics';
import {
  createCanonicalEntityMatcher,
  createPersistedEntityMentionMatcher,
  resolveCanonicalEntityFocusVisualId,
  type CanonicalEntityFocusRequest,
  type CanonicalEntityFocusTarget,
} from '../builder/canonicalEntityLinks';
import {
  DEFAULT_SOLARPUNK_COLORS,
  CODE_GRAPH_LAYER_COLOR,
  CODE_GRAPH_MATERIAL,
  CODE_GRAPH_PALETTE,
  DEFAULT_GRAPH_LAYER_VISIBILITY,
  composeVisibleGraphLayers,
  displayedEntityMap,
  graphNodeImportance,
  knowledgePhysicsProjection,
  type GraphViewContext,
  providerMemberKey,
  solarpunkMaterialFields,
  visualSourceKind,
  type GraphAuthority,
  type GraphLayerVisibility,
  type GraphProjectionEdge,
  type GraphProjectionNode,
  type GraphProjectionV1,
  type GraphSurfaceAuthority,
  type JoinedGraphEdgeVariant,
  type JoinedGraphNodeVariant,
  type JoinedGraphPresentation,
  type SolarpunkColors,
} from './knowledgeGraphProjection';
import {
  applyCodeGraphPhysics,
  codeFeatureIncludes,
  codeGraphCategoryProjection,
  codeGraphFeatures,
  type CodeGraphFileSource,
  type CodeIndexHealth,
} from './codeGraphProjection';
import {
  DEFAULT_WORKING_ENTITY_LIMIT,
  WORKING_ENTITY_LIMITS,
  SOLARPUNK_HEX,
  safePresentationPreferences,
  presentationStorageKey,
  solarpunkEdgeFields,
  withoutSolarpunkEdgeMaterial,
  withoutSolarpunkMaterial,
  type PresentationStyle,
  type RendererLayout,
  type RendererStyle,
} from './knowledgeGraphPresentationPreferences';
import {
  INSPECTOR_RECORD_LIMIT,
  CodeGraphNodeDetails,
  KnowGraphKnow,
  KnowSourceList,
  ThinkRecordCard,
  compactProbability,
  graphEntryTime,
  knowEvidenceIdentity,
  probabilityLabel,
  type KnowInspectorRecord,
} from './KnowledgeGraphInspector';
import { readCanonicalEntityProviderPointers, type CanonicalEntityDirectory } from './canonicalEntityDirectory';
import { CodeGraphChangeReview } from './CodeGraphChangeReview';
import { applicationFetch } from '../../lib/applicationApi';
import MagneticGraphActivity, {
  agentContributionDiameter, magneticLayoutAnchors, magneticWireCurvature, type GraphActivityPoint, type GraphActivityPositions, type KnowledgeGraphAgents,
} from './MagneticGraphActivity';
import MagneticTaskHistory, { TaskgraphInspector, useTaskgraphStatus } from '../../features/agentbuilder/tasks/MagneticTasksTab';
import AgentGraphWorkInspector from './AgentGraphWorkInspector';
import { ReferenceContext, inlineReferences, ForecastReference } from '../builder/ProjectReferences';
import type { RecordSubject } from './WorkerRecordInspector';
import './knowledgeAuthorityGraphSurface.css';

const KnowledgeGraphDepthView = lazy(() => import('./KnowledgeGraphDepthView'));

type GraphNotice = { layer?: keyof GraphLayerVisibility; title: string; detail: string; failed?: boolean };

const codeSwatches = {
  '--code-green': CODE_GRAPH_PALETTE.green,
  '--code-emerald': CODE_GRAPH_PALETTE.emerald,
  '--code-mint': CODE_GRAPH_PALETTE.mint,
} as CSSProperties;

function LayerSphere({ layer, colors }: { layer: keyof GraphLayerVisibility; colors: SolarpunkColors }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (!window.EngraphisGraph.paintKnowledgeMaterial) return;
    const ctx = canvas.current?.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, 64, 64);
    const face = layer === 'codegraph' ? CODE_GRAPH_MATERIAL
      : solarpunkMaterialFields(layer === 'thinkgraph' ? 'think' : 'know', false, false, colors);
    window.EngraphisGraph.paintKnowledgeMaterial(ctx, 32, 32, 28, { id: layer, label: layer, ...face });
  }, [layer, colors]);
  return <canvas ref={canvas} className={`graph-layer-swatch ${layer === 'codegraph' ? 'code-sphere' : ''}`}
    data-sphere={layer} width={64} height={64} aria-hidden="true" />;
}

export function JoinedKnowledgeGraphSurface({
  agents,
  projections,
  messageTimeline,
  activityRevision,
  statuses,
  errors,
  codeGraph,
  onRemoveThinkGraphEvidence,
  onRemoveKnowGraphEvidence,
  onRemoveEmptyEntity,
  entityFocusRequest,
  onOpenCodeGraph,
  onReadCodeGraphFiles,
  onReadCodeGraphSource,
  onConfigureCodeCategories,
  onViewContext,
}: {
  agents?: KnowledgeGraphAgents;
  projections: Record<GraphAuthority, GraphProjectionV1>;
  messageTimeline?: GraphMessageTimeline | null;
  activityRevision?: number;
  statuses?: Partial<Record<GraphAuthority, 'idle' | 'loading' | 'ready' | 'error'>>;
  errors?: Partial<Record<GraphAuthority | 'stream', string>>;
  codeGraph?: {
    projection: GraphProjectionV1;
    status: 'idle' | 'loading' | 'ready' | 'error';
    error: string | null;
    warning: string | null;
    freshness: string;
    index?: CodeIndexHealth;
    checkoutRevision?: number;
    refreshing?: boolean;
    selectedCategoryIds?: string[];
    visible?: boolean;
    selectionId?: string;
  };
  onRemoveThinkGraphEvidence?: (memoryId: string) => Promise<void>;
  onRemoveKnowGraphEvidence?: (episodeId: string) => Promise<void>;
  onRemoveEmptyEntity?: (authority: GraphAuthority, entityId: string) => Promise<void>;
  entityFocusRequest?: CanonicalEntityFocusRequest | null;
  onOpenCodeGraph?: () => Promise<GraphProjectionV1 | null>;
  onReadCodeGraphFiles?: (filePaths: string[]) => Promise<GraphProjectionV1 | null>;
  onReadCodeGraphSource?: (filePath: string) => Promise<CodeGraphFileSource | null>;
  onConfigureCodeCategories?: (change: { enable?: string[]; disable?: string[]; visible?: boolean }) => Promise<void>;
  onViewContext?: (context: GraphViewContext) => void;
}) {
  const [layerVisibility, setLayerVisibility] = useState<GraphLayerVisibility>(() => ({
    ...DEFAULT_GRAPH_LAYER_VISIBILITY,
  }));
  // An unchanged empty Code selection must not rebuild/reheat the joined graph
  // when an unrelated parent render (such as typing in Main) occurs.
  const codeFeatureIds = useMemo(() => codeGraph?.selectedCategoryIds || [],
    [codeGraph?.selectedCategoryIds]);
  const codeVisible = codeGraph?.visible ?? DEFAULT_GRAPH_LAYER_VISIBILITY.codegraph;
  useEffect(() => {
    setLayerVisibility(current => current.codegraph === codeVisible ? current : { ...current, codegraph: codeVisible });
  }, [codeVisible]);
  const [codeConnections, setCodeConnections] = useState('');
  const codeLayer = useMemo(() => codeGraph || {
    projection: {
      schemaVersion: 'codegraph.projection.v1',
      authority: 'codegraph',
      projectId: projections.thinkgraph.projectId || projections.knowgraph.projectId,
      counts: { nodes: 0, edges: 0 },
      nodes: [],
      edges: [],
    },
    status: 'idle' as const,
    error: null,
    warning: null,
    freshness: 'unverified',
  }, [codeGraph, projections.thinkgraph.projectId, projections.knowgraph.projectId]);
  const visibleCodeProjection = useMemo(
    () => codeGraphCategoryProjection(codeLayer.projection, codeFeatureIds),
    [codeFeatureIds, codeLayer.projection],
  );
  const codeFeatures = useMemo(() => codeGraphFeatures(codeLayer.projection), [codeLayer.projection]);
  const selectedPathsKey = JSON.stringify([...new Set(codeFeatures
    .filter(feature => codeFeatureIds.includes(feature.id))
    .flatMap(feature => Array.isArray(feature.properties?.memberFilePaths)
      ? feature.properties.memberFilePaths.filter((path): path is string => typeof path === 'string') : []))].sort());
  useEffect(() => {
    let cancelled = false;
    const paths: string[] = JSON.parse(selectedPathsKey);
    if (!layerVisibility.codegraph || !onReadCodeGraphFiles || !paths.length) {
      setCodeConnections('');
      return;
    }
    setCodeConnections(`Reading connections · ${paths.length} selected files`);
    void onReadCodeGraphFiles(paths).then(result => {
      if (cancelled) return;
      const complete = result?.nodes.filter(node => node.properties?.structuralComplete === true).length;
      setCodeConnections(complete === paths.length
        ? `Connections read · ${paths.length} files`
        : 'Connections incomplete. Select a file to inspect or retry.');
    }).catch(error => {
      if (!cancelled) setCodeConnections(error instanceof Error ? error.message : String(error));
    });
    return () => { cancelled = true; };
  }, [layerVisibility.codegraph, selectedPathsKey, onReadCodeGraphFiles, codeLayer.projection.projectId, codeGraph?.checkoutRevision]);
  const presentation = useMemo(
    () => ({ ...composeVisibleGraphLayers(
      projections.thinkgraph,
      projections.knowgraph,
      visibleCodeProjection,
      layerVisibility,
    ), codeProviderProjection: codeLayer.projection }),
    [layerVisibility, projections.knowgraph, projections.thinkgraph, visibleCodeProjection, codeLayer.projection],
  );
  const notices: GraphNotice[] = [];
  const visibleStatuses: Array<'idle' | 'loading' | 'ready' | 'error'> = [];
  if (errors?.stream) notices.push({ title: 'Reconnecting', detail: errors.stream });
  for (const layer of ['thinkgraph', 'knowgraph', 'codegraph'] as const) {
    if (!layerVisibility[layer]) continue;
    const detail = layer === 'codegraph' ? codeLayer.error : errors?.[layer];
    const state = layer === 'codegraph' ? codeLayer.status : statuses?.[layer] || (detail ? 'error' : 'ready');
    const retained = (layer === 'codegraph' ? codeLayer.projection : projections[layer]).nodes.length > 0;
    visibleStatuses.push(retained ? 'ready' : state);
    if (detail || state === 'error') {
      const name = layer === 'thinkgraph' ? 'Think' : layer === 'knowgraph' ? 'Know' : 'Code';
      const message = state === 'loading' ? 'reconnecting' : retained ? 'showing earlier data' : 'unavailable';
      notices.push({ layer, title: `${name} · ${message}`, detail: detail || 'Provider read failed.',
        failed: state === 'error' && !retained });
    }
  }
  if (layerVisibility.codegraph && codeLayer.status === 'ready') {
    const partial = codeLayer.warning || (codeConnections.startsWith('Connections incomplete') ? codeConnections : null);
    const selected = new Set<string>(JSON.parse(selectedPathsKey));
    const index = codeGraph?.index;
    const scoped = index?.paths.filter(row => selected.has(row.path));
    const affected = scoped?.filter(row => row.indexed === false || (row.state !== 'current' && row.state !== 'unverified'));
    if (index && affected) {
      if (partial || affected.length || scoped?.length !== selected.size) {
        const count = selected.size - (scoped?.length ?? 0) + affected.length;
        const missing = affected.filter(entry => entry.indexed === false || entry.freshness === 'not_tracked').length;
        notices.push({ layer: 'codegraph', title: partial || missing || count < selected.size
          ? 'Code · partially indexed' : 'Code · stale',
          detail: [count ? `${count} of ${selected.size} selected files need verification.` : '', partial,
            ...affected.slice(0, 3).map(row => `${row.path.split('/').pop()} · ${row.freshness === 'metadata_changed'
              ? 'changed since indexing' : row.freshness.replaceAll('_', ' ')}`)].filter(Boolean).join(' ') });
      }
    } else if (partial || codeLayer.freshness !== 'current') {
      notices.push({ layer: 'codegraph', title: `Code · ${partial ? 'incomplete' : codeLayer.freshness}`,
        detail: [codeLayer.freshness === 'stale' ? 'The code index is out of date.'
          : codeLayer.freshness !== 'current' ? `Index freshness · ${codeLayer.freshness}.` : '', partial].filter(Boolean).join(' ') });
    }
  }
  const status = !visibleStatuses.length || visibleStatuses.includes('ready') ? 'ready'
    : visibleStatuses.every(value => value === 'error') ? 'error'
    : visibleStatuses.includes('loading') ? 'loading' : 'idle';
  const error = status === 'error' ? notices.filter(n => n.failed).map(n => n.title).join(' · ') : null;
  const openCodeLayer = (source: GraphProjectionV1) => {
    const features = codeGraphFeatures(source);
    const bots = features.filter(node => node.properties?.sourceAuthority === 'quant-backtest-work');
    const sets = features.filter(node => node.properties?.sourceAuthority === 'builder-code-set');
    const enable = (bots.length ? bots : sets).map(node => node.id);
    void onConfigureCodeCategories?.({ visible:true, ...(enable.length && !codeFeatureIds.length ? {enable} : {}) });
  };
  const setLayerVisible = (layer: keyof GraphLayerVisibility, visible: boolean) => {
    if (layer !== 'codegraph') setLayerVisibility(current => ({ ...current, [layer]: visible }));
    else if (codeLayer.status === 'loading') return;
    else if (visible && codeLayer.status !== 'ready' && onOpenCodeGraph) {
      void onOpenCodeGraph().then(loaded => {
        if (loaded) openCodeLayer(loaded);
      });
    } else if (visible) {
      openCodeLayer(codeLayer.projection);
    } else void onConfigureCodeCategories?.({ visible });
  };
  return (
    <KnowledgeGraphProjectionSurface
      key={presentation.projection.projectId}
      agents={agents}
      authority="joined"
      messageTimeline={messageTimeline}
      activityRevision={activityRevision}
      canonicalEntityDirectory={
        projections.thinkgraph.canonicalEntityDirectory
      }
      entityFocusRequest={entityFocusRequest}
      projection={presentation.projection}
      joinedPresentation={presentation}
      onViewContext={onViewContext}
      status={status}
      error={error}
      notices={notices}
      onRemoveEvidence={onRemoveThinkGraphEvidence}
      onRemoveKnowEvidence={onRemoveKnowGraphEvidence}
      onRemoveEmptyEntity={onRemoveEmptyEntity}
      onReadCodeGraphFiles={onReadCodeGraphFiles}
      onReadCodeGraphSource={onReadCodeGraphSource}
      onLoadCodeCategories={onOpenCodeGraph}
      codeFeatures={codeFeatures}
      selectedCodeFeatureIds={codeFeatureIds}
      onToggleCodeGraphFeature={(featureId) => {
        void onConfigureCodeCategories?.(codeFeatureIds.includes(featureId)
          ? { disable: [featureId] } : { enable: [featureId] });
      }}
      onClearCodeGraphFeature={() => { void onConfigureCodeCategories?.({ disable: codeFeatureIds }); }}
      layerVisibility={layerVisibility}
      onLayerVisibilityChange={setLayerVisible}
      onResetLayerVisibility={() => {
        if (codeLayer.status !== 'idle') void onConfigureCodeCategories?.({ disable: codeFeatureIds, visible: false });
        setLayerVisibility(current => ({ ...DEFAULT_GRAPH_LAYER_VISIBILITY,
          codegraph: onConfigureCodeCategories ? current.codegraph : false }));
      }}
      layerCounts={{
        thinkgraph: projections.thinkgraph.nodes.length,
        knowgraph: projections.knowgraph.nodes.length,
        codegraph: visibleCodeProjection.nodes.length,
      }}
      codeLayerStatus={codeLayer.status}
      codeLayerFreshness={codeLayer.freshness}
      codeIndex={codeGraph?.index}
      checkoutRevision={codeGraph?.checkoutRevision}
      codeRefreshing={codeGraph?.refreshing}
      codeConnections={codeConnections}
      codeSelectionId={codeGraph?.selectionId}
    />
  );
}

type GraphViewport = {
  center: { x: number; y: number }; zoom: number;
  positions: Array<{ id: string; x?: number; y?: number; vx?: number; vy?: number; fx?: number; fy?: number; radius?: number }>;
};
type EngraphisRenderer = {
  captureView: () => GraphViewport;
  captureDepthScene: (data: { nodes: unknown[]; links?: unknown[] }, settings: Record<string, number | boolean | string>) => GraphDepthScene;
  setKnowledgePresentation: (presentation: KnowledgePresentation) => void;
  pause: () => void;
  resume: () => void;
  nodeWeights: () => Record<string, number>;
  setPreset: (name: RendererLayout) => Record<string, number | boolean | string>;
  setStyle: (name: RendererStyle) => void;
  setSettings: (settings: Record<string, number | boolean | string>) => void;
  setData: (data: { nodes: unknown[]; links?: unknown[]; edges?: unknown[] }, restoredView?: GraphViewport, paintOnly?: boolean) => void;
  setHighlight: (id: string | null, edgeId: string | null) => void;
  setThemeColors: (colors: Record<string, string>) => void;
  setColorBy: (name: string) => void;
  setTypeColors: (colors: Record<string, string>) => void;
  graphToScreen: (x: number, y: number) => { x: number; y: number };
  fit: () => void;
  resize: () => void;
  freeze: (on: boolean) => void;
  reheat: () => void;
  setCollapse: (mode: boolean | 'auto') => void;
  destroy: () => void;
};

declare global {
  interface Window {
    EngraphisGraph: {
      PRESETS: { constellation: Record<string, number | boolean | string> };
      limitGraphVelocity: (nodes: SpatialNode[], maximum: number) => void;
      relationshipRiverGuides: (nodes: SpatialNode[], edges: GraphProjectionEdge[]) => Map<string, { source: SpatialNode; target: SpatialNode }[]>;
      relationshipRiverCurvature: (edge: { source: SpatialNode; target: SpatialNode }, peers?: { source: SpatialNode; target: SpatialNode }[]) => number | undefined;
      codeCategoryForce: (nodes: SpatialNode[]) => ((alpha: number) => void) | null;
      paintKnowledgeMaterial: (ctx: CanvasRenderingContext2D, x: number, y: number, radius: number, node: GraphProjectionNode) => boolean;
      fitEntityLabels: <T extends { x: number; y: number; text: string; rank: number; isHilite: boolean; r?: number }>(
      labels: T[], project: (x: number, y: number) => { x: number; y: number }, measure: (text: string) => number,
      width: number, height: number, lineHeight: number, scale?: number,
      reserved?: { left: number; right: number; top: number; bottom: number }[],
    ) => (T & {arc?: {radius: number; side: number}})[];
      paintCurvedName: (ctx: CanvasRenderingContext2D, label: { x: number; y: number; text: string; arc?: { radius: number; side: number } }) => void;
      create: (host: HTMLElement, options: {
      onNodeClick: (node: { id: string }) => void;
      onNodeDoubleClick?: (node: { id: string }) => void;
      onLinkClick: (link: { id: string }) => void;
      onBackgroundClick: () => void;
      linkCurvature?: typeof magneticWireCurvature;
      originalLabelPlacement?: () => boolean;
    }) => EngraphisRenderer };
  }
}

export function KnowledgeGraphProjectionSurface({
  agents,
  messageTimeline,
  activityRevision = 0,
  projection,
  status,
  error,
  notices = [],
  authority = 'knowgraph',
  joinedPresentation,
  onRemoveEvidence,
  onRemoveKnowEvidence,
  onRemoveEmptyEntity,
  canonicalEntityDirectory,
  entityFocusRequest,
  onReadCodeGraphFiles,
  onReadCodeGraphSource,
  codeFeatures,
  selectedCodeFeatureIds,
  onViewContext,
  onToggleCodeGraphFeature,
  onClearCodeGraphFeature,
  layerVisibility,
  onLayerVisibilityChange,
  onResetLayerVisibility,
  layerCounts,
  codeLayerStatus,
  codeLayerFreshness,
  codeIndex,
  checkoutRevision,
  codeRefreshing,
  codeConnections,
  onLoadCodeCategories,
  codeSelectionId,
}: {
  agents?: KnowledgeGraphAgents;
  messageTimeline?: GraphMessageTimeline | null;
  activityRevision?: number;
  projection: GraphProjectionV1 | null;
  status: 'idle' | 'loading' | 'ready' | 'error';
  error: string | null;
  notices?: GraphNotice[];
  authority?: GraphSurfaceAuthority;
  joinedPresentation?: JoinedGraphPresentation;
  onRemoveEvidence?: (memoryId: string) => Promise<void>;
  onRemoveKnowEvidence?: (episodeId: string) => Promise<void>;
  onRemoveEmptyEntity?: (authority: GraphAuthority, entityId: string) => Promise<void>;
  canonicalEntityDirectory?: CanonicalEntityDirectory | null;
  entityFocusRequest?: CanonicalEntityFocusRequest | null;
  onReadCodeGraphFiles?: (filePaths: string[]) => Promise<GraphProjectionV1 | null>;
  onReadCodeGraphSource?: (filePath: string) => Promise<CodeGraphFileSource | null>;
  codeFeatures?: GraphProjectionNode[];
  selectedCodeFeatureIds?: string[];
  onViewContext?: (context: GraphViewContext) => void;
  onToggleCodeGraphFeature?: (featureId: string) => void;
  onClearCodeGraphFeature?: () => void;
  layerVisibility?: GraphLayerVisibility;
  onLayerVisibilityChange?: (
    layer: keyof GraphLayerVisibility,
    visible: boolean,
  ) => void;
  onResetLayerVisibility?: () => void;
  layerCounts?: Record<keyof GraphLayerVisibility, number>;
  codeLayerStatus?: 'idle' | 'loading' | 'ready' | 'error';
  codeLayerFreshness?: string;
  codeIndex?: CodeIndexHealth;
  checkoutRevision?: number;
  codeRefreshing?: boolean;
  codeConnections?: string;
  onLoadCodeCategories?: () => Promise<GraphProjectionV1 | null>;
  codeSelectionId?: string;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<EngraphisRenderer | null>(null);
  const depthPositions = useRef<GraphActivityPositions | null>(null);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [selectedMissionId, setSelectedMissionId] = useState('');
  const [magneticTab, setMagneticTab] = useState<'activity' | 'mission' | 'reports' | 'works'>('mission');
  const magneticTabsId = useId();
  const [graphMode, setGraphMode] = useState<'2d' | '3d'>('2d');
  const graphModeRef = useRef(graphMode);
  graphModeRef.current = graphMode;
  const [depthScene, setDepthScene] = useState<GraphDepthScene | null>(null);
  const [showAgents, setShowAgents] = useState(true);
  const [showLearnedSkills, setShowLearnedSkills] = useState(true);
  const depthCamera = useRef<DepthCamera | null>(null);
  type RangeIds = { start: string | null; end: string | null };
  const messageRange = useState<RangeIds>({ start: null, end: null });
  const acquisitionRange = useState<RangeIds>({ start: null, end: null });
  const [rangeIds, setRangeIds] = graphMode === '3d' ? acquisitionRange : messageRange;
  const capturedDepth = useRef<{ graph: EngraphisRenderer; scene: unknown; settings: unknown; depth: unknown } | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [riverMembers, setRiverMembers] = useState<string[]>([]);
  const [selectedAuthority, setSelectedAuthority] = useState<GraphAuthority | 'codegraph' | null>(null);
  const [selectedMemberKey, setSelectedMemberKey] = useState<string | null>(null);
  const [selectedKnowEpisodeId, setSelectedKnowEpisodeId] = useState<string | null>(null);
  const [selectedThinkMemoryId, setSelectedThinkMemoryId] = useState<string | null>(null);
  type ExactEvidence = { authority: GraphAuthority; ownerId: string; record: Record<string, any> };
  const [exactEvidence, setExactEvidence] = useState<ExactEvidence | null>(null);
  const [pendingEvidence, setPendingEvidence] = useState<ExactEvidence | null>(null);
  const evidenceRequestRef = useRef(0);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [controlsOpen, setControlsOpen] = useState(false);
  const [configurationLayer, setConfigurationLayer] = useState<'thinkgraph' | 'knowgraph' | 'codegraph' | null>(authority === 'joined' ? null : authority);
  const layerSettingsId = useId();
  const [expandedCodeFeatureId, setExpandedCodeFeatureId] = useState<string | null>(null);
  type NavigationEntry = {
    featureId: string | null; selectedId: string | null; selectedEdgeId: string | null;
    selectedAuthority: typeof selectedAuthority; selectedMemberKey: string | null;
    selectedKnowEpisodeId: string | null; selectedThinkMemoryId: string | null; inspectorOpen: boolean;
    viewport: GraphViewport; paper: { x: number; y: number; zoom: number };
    depthView?: ReturnType<DepthCamera['captureCamera']>;
    layers?: GraphLayerVisibility;
    codeSource: CodeGraphFileSource | null;
    exactEvidence: ExactEvidence | null;
  };
  const [navigation, setNavigation] = useState<NavigationEntry[]>([]);
  const restoreViewport = useRef<GraphViewport | undefined>(undefined);
  const modeViewports = useRef<Partial<Record<'2d' | '3d', GraphViewport>>>({});
  const restoringSelection = useRef(false);
  const rendererData = useRef<{ nodes: unknown[]; links?: unknown[] } | null>(null);
  const paintedProjection = useRef<{ graph: EngraphisRenderer; projection: GraphProjectionV1 | null;
    mode: '2d' | '3d' } | null>(null);
  const savedPresentation = useMemo(
    () => safePresentationPreferences(authority),
    [authority],
  );
  const [layout, setLayout] = useState<RendererLayout>(savedPresentation.layout || 'compact');
  const [style, setStyle] = useState<PresentationStyle>(savedPresentation.style
    || (authority === 'codegraph' ? 'cyber' : 'solarpunk'));
  const [physicsProfile, setPhysicsProfile] = useState<JevGraphPhysicsProfile>(savedPresentation.physicsProfile || 'galaxy');
  const [planarSettings, setSettings] = useState<Record<string, number | boolean | string>>({ labels: true, ...(savedPresentation.settings || {}) });
  const [depthSettings, setDepthSettings] = useState<Record<string, number | boolean | string>>(savedPresentation.depthSettings || {});
  const settings = useMemo(() => graphMode === '3d' ? {
    ...window.EngraphisGraph.PRESETS.constellation, labels: true, linkw: 1, ...depthSettings,
  } as Record<string, number | boolean | string> : planarSettings, [graphMode, depthSettings, planarSettings]);
  const [workingEntityLimit, setWorkingEntityLimit] = useState(savedPresentation.workingEntityLimit ?? DEFAULT_WORKING_ENTITY_LIMIT);
  const settingsOverrides = useRef<Record<string, number | boolean | string>>({ ...(savedPresentation.settings || {}) });
  const [solarpunkColors, setSolarpunkColors] = useState<SolarpunkColors>(
    savedPresentation.solarpunkColors || DEFAULT_SOLARPUNK_COLORS,
  );
  const workspaceTheme = useLiquidFilmAppearance()?.theme;
  useEffect(() => {
    const relationship = workspaceTheme?.relationship;
    if (!relationship) return;
    setSolarpunkColors(current =>
      current.thinkRelationship === relationship && current.knowRelationship === relationship
        ? current
        : { ...current, thinkRelationship: relationship, knowRelationship: relationship });
  }, [workspaceTheme?.relationship]);
  const inspectNodeRef = useRef<(id: string, details?: boolean) => void>(() => undefined);
  const consumedEntityFocusRequestRef = useRef<number | null>(null);
  const panelBodyRef = useRef<HTMLDivElement>(null);
  const [renderError, setRenderError] = useState<string | null>(null);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [confirmEntity, setConfirmEntity] = useState<string | null>(null);
  const [codeSource, setCodeSource] = useState<CodeGraphFileSource | null>(null);
  const [codeSourceLoading, setCodeSourceLoading] = useState(false);
  const [codeSourceError, setCodeSourceError] = useState<string | null>(null);
  const [codeFileLoading, setCodeFileLoading] = useState(false);
  const [codeFileError, setCodeFileError] = useState<string | null>(null);
  const codeSourceSelectionRef = useRef(0);
  const [paperViewport, setPaperViewport] = useState({ x: 0, y: 0, zoom: 1 });
  const [graphSpace, setGraphSpace] = useState(1);
  const cameraRef = useRef<{ x: number; y: number; scale: number } | null>(null);
  const codeOriginId = expandedCodeFeatureId ? navigation.filter(entry => !entry.featureId).at(-1)?.selectedId : null;
  const activeJoinedPresentation = useMemo(() => {
    if (!joinedPresentation?.codeProviderProjection) return joinedPresentation;
    const { providerProjections, codeProviderProjection } = joinedPresentation;
    const layers = joinedPresentation.layerVisibility || DEFAULT_GRAPH_LAYER_VISIBILITY;
    if (!expandedCodeFeatureId) return joinedPresentation;
    return composeVisibleGraphLayers(
      providerProjections.thinkgraph, providerProjections.knowgraph, codeProviderProjection,
      layers, expandedCodeFeatureId,
      selectedId?.startsWith('codegraph:') ? decodeURIComponent(selectedId.slice('codegraph:'.length)) : null,
      codeOriginId,
    );
  }, [joinedPresentation, expandedCodeFeatureId, selectedId, codeOriginId]);
  const activeProjection = activeJoinedPresentation?.projection || projection;
  const physicsProjection = useMemo(() => activeProjection && graphMode === '3d'
    ? knowledgePhysicsProjection(activeProjection) : activeProjection, [activeProjection, graphMode]);
  const baseProjection = useMemo(() => physicsProjection
    ? applyCodeGraphPhysics(authority === 'codegraph' ? physicsProjection : applyJevGraphPhysics(physicsProjection, physicsProfile))
    : null, [authority, physicsProfile, physicsProjection]);
  const savedMagnetic = !expandedCodeFeatureId && agents?.cards.find(card => card.cardId === agents.magneticCardId);
  const workProjectId = baseProjection?.projectId;
  const magneticStatus = useTaskgraphStatus(savedMagnetic ? savedMagnetic.profile : '', '', savedMagnetic && workProjectId
    ? { projectId: workProjectId, cardId: savedMagnetic.cardId } : undefined);
  const [workCounts, setWorkCounts] = useState<ReadonlyMap<string, number>>(() => new Map());
  const references = useContext(ReferenceContext);
  const setTasks = references?.setTasks;
  const activeReference = authority === 'joined' ? references?.active : null;
  useEffect(() => {
    if (!setTasks || authority !== 'joined') return;
    setTasks(magneticStatus.error ? [] : [
      ...(magneticStatus.roots ?? []).filter(root => root.title !== root.id)
        .map(root => ({ ...root, kind: 'mission' as const })),
      ...(magneticStatus.run?.tasks ?? []).filter(t => t.title !== t.taskId)
        .map(t => ({ id: t.taskId, title: t.title, kind: 'task' as const })),
    ]);
  }, [authority, setTasks, magneticStatus.roots, magneticStatus.run, magneticStatus.error]);
  const workRevision = joinedPresentation?.providerProjections.thinkgraph.revision;
  type NativeTurn = { card: string; session: string; turn: string };
  type Activity = { projectId: string; latest: (NativeTurn & { outcome: string })[];
    activeSessions: NativeTurn[]; workSubjects: (NativeTurn & { authority: GraphAuthority; entity: string })[];
    reads?: (NativeTurn & { authority: 'thinkgraph' | 'knowgraph'; record: string })[];
    activeReads?: (NativeTurn & { authority: 'thinkgraph' | 'knowgraph'; record: string })[];
    codeFiles: (NativeTurn & { file: string })[]; knowledge: (NativeTurn & { authority: GraphAuthority; record: string; role: string })[] };
  const [activity, setActivity] = useState<Activity | null>(null);
  useEffect(() => {
    if (!workProjectId || authority !== 'joined' || graphMode !== '3d') return;
    const controller = new AbortController();
    const query = new URLSearchParams({ projectId: workProjectId, view: 'activity' });
    void applicationFetch(`/api/thinkgraph/card-work?${query}`, { signal: controller.signal }).then(async response => {
      if (!response.ok) throw Error();
      const data = await response.json();
      if (data.projectId !== workProjectId || !Array.isArray(data.latest) ||
          !Array.isArray(data.activeSessions) || !Array.isArray(data.workSubjects)
          || (data.activeReads !== undefined && !Array.isArray(data.activeReads))) throw Error();
      if (!controller.signal.aborted) setActivity(data);
    }).catch(() => { if (!controller.signal.aborted) setActivity(null); });
    return () => controller.abort();
  }, [activityRevision, authority, graphMode, workProjectId]);
  const observed = activity?.projectId === workProjectId ? activity : null;
  const completedTaskIds = magneticStatus.run?.tasks.filter(task => task.status === 'done')
    .map(task => task.taskId).sort().join(',');
  useEffect(() => {
    if (authority !== 'joined' || !workProjectId || !savedMagnetic) return undefined;
    const controller = new AbortController();
    const query = new URLSearchParams({ projectId: workProjectId, view: 'counts' });
    void applicationFetch(`/api/thinkgraph/card-work?${query}`, { signal: controller.signal }).then(async response => {
      if (!response.ok) return;
      const result = await response.json();
      if (controller.signal.aborted || result?.projectId !== workProjectId || !result.workCounts
        || typeof result.workCounts !== 'object' || Array.isArray(result.workCounts)) return;
      setWorkCounts(new Map(Object.entries(result.workCounts).flatMap(([id, count]) =>
        typeof count === 'number' && Number.isSafeInteger(count) && count >= 0 ? [[id, count]] : [])));
    }).catch(() => undefined);
    return () => controller.abort();
  }, [authority, completedTaskIds, savedMagnetic, workProjectId, workRevision]);
  const graphAgents = useMemo(() => {
    if (!baseProjection || !agents || expandedCodeFeatureId) return [];
    const contributionsByCard = new Map<string, { subjects: Set<string>; thinks: Set<string>; knows: Set<string> }>();
    const sharedSubjects = new Map(canonicalEntityDirectory?.entities.flatMap(entity =>
      entity.authority === 'both' ? [[entity.graphitiEntityId, `thinkgraph:${entity.engraphisEntityId}`] as const] : []) || []);
    for (const provider of ['thinkgraph', 'knowgraph'] as const) {
      for (const subject of joinedPresentation?.providerProjections[provider].nodes || []) {
        const properties = subject.properties;
        const key = (provider === 'knowgraph' ? sharedSubjects.get(subject.id) : undefined) || `${provider}:${subject.id}`;
        const listed = Array.isArray(properties?.contributorCardIds) ? properties.contributorCardIds : [];
        const remember = (author: unknown, record?: string) => {
          if (typeof author !== 'string' || author === properties?.savedCardId || author === agents.magneticCardId) return;
          const contributions = contributionsByCard.get(author) || { subjects: new Set<string>(), thinks: new Set<string>(), knows: new Set<string>() };
          contributions.subjects.add(key);
          if (record) (provider === 'thinkgraph' ? contributions.thinks : contributions.knows).add(record);
          contributionsByCard.set(author, contributions);
        };
        for (const author of listed) remember(author);
        for (const ref of Array.isArray(properties?.contributionRefs) ? properties.contributionRefs : []) {
          const record = ref?.[provider === 'thinkgraph' ? 'thinkId' : 'knowId'];
          if (typeof record === 'string' && record) remember(ref.cardId, record);
        }
      }
    }
    const roster = agents.magneticCardId ? new Set([agents.magneticCardId, ...agents.blueWorkers]) : null;
    return agents.cards.filter(card => !roster || roster.has(card.cardId)).map(card => {
      const linked = activeProjection?.nodes.find(node => node.properties?.savedCardId === card.cardId);
      const id = linked?.id || `agentgraph:${encodeURIComponent(baseProjection.projectId)}:${encodeURIComponent(card.cardId)}`;
      const contributions = contributionsByCard.get(card.cardId);
      // CBM's repository projection supplies structure, but no verified saved-Card author records.
      const diameter = agentContributionDiameter(contributions?.thinks.size || 0, contributions?.knows.size || 0,
        0, card.cardId === agents.magneticCardId ? 0 : workCounts.get(card.cardId) || 0, contributions?.subjects.size || 0);
      return { ...card, id, linked, diameter };
    });
  }, [agents, activeProjection, baseProjection, expandedCodeFeatureId, joinedPresentation, canonicalEntityDirectory, workCounts]);
  const displayProjection = useMemo(() => {
    if (!baseProjection || !graphAgents.length) return baseProjection;
    const existing = new Set(baseProjection.nodes.map(node => node.id));
    const added: GraphProjectionNode[] = graphAgents.filter(card => !existing.has(card.id)).map(card => card.linked ?? ({
      id: card.id, label: card.title, type: 'Entity', entityKind: 'Agent', authority: 'agentgraph',
      nodeImportance: { relationships: 0, records: 0, value: 0.4 + 0.6 * (card.diameter - 22) / 20 },
      properties: { savedCardId: card.cardId },
    }));
    return { ...baseProjection, nodes: [...baseProjection.nodes, ...added],
      edges: baseProjection.edges,
      ...(baseProjection.scene ? { scene: { ...baseProjection.scene,
        nodes: [...baseProjection.scene.nodes, ...added] } } : {}) };
  }, [agents?.magneticCardId, baseProjection, graphAgents]);
  const magnetic = graphAgents.find(card => card.cardId === agents?.magneticCardId);
  const blueWorkers = useMemo(() => magnetic ? graphAgents.filter(card => card.id !== magnetic.id
    && agents?.blueWorkers.includes(card.cardId)).sort((a, b) => a.cardId.localeCompare(b.cardId)) : [],
  [agents?.blueWorkers, graphAgents, magnetic]);
  const orbitalAnchors = useMemo(() => magnetic ? magneticLayoutAnchors(magnetic.id, blueWorkers) : null,
    [magnetic, blueWorkers]);
  const rendererProjection = baseProjection;
  const activityHomes = useMemo(() => !showAgents || !magnetic || !orbitalAnchors ? [] : [magnetic, ...blueWorkers].map(card => ({
    id: card.id, label: card.title, anchor: orbitalAnchors.get(card.id)!, workCount: workCounts.get(card.cardId),
  })), [showAgents, magnetic, blueWorkers, orbitalAnchors, workCounts]);
  const rangeProjection = graphMode === '3d' ? rendererProjection : displayProjection;
  const rangeModel = useMemo(() => buildKnowledgeRange(rangeProjection, messageTimeline), [rangeProjection, messageTimeline]);
  const galaxyRangeModel = useMemo(() => buildGalaxyKnowledgeRange(rendererProjection), [rendererProjection]);
  const ticks = useMemo(() => {
    if (graphMode !== '3d') return rangeModel.ticks;
    const times = new Map(galaxyRangeModel.ticks.map(tick => [tick.time, tick]));
    for (const root of magneticStatus.roots ?? []) {
      const time = root.createdAt;
      if (time && !times.has(time)) times.set(time, { id: 'mission:' + root.id, time, thinks: 0, knows: 0, entities: 0 });
    }
    return [...times.values()].sort((a, b) => a.time - b.time);
  }, [graphMode, rangeModel, galaxyRangeModel, magneticStatus.roots]);
  const startIndex = Math.max(0, ticks.findIndex(tick => tick.id === rangeIds.start));
  const selectedEnd = ticks.findIndex(tick => tick.id === rangeIds.end);
  const endIndex = selectedEnd >= startIndex ? selectedEnd : ticks.length;
  const rangeStart = startIndex === 0 && endIndex === ticks.length ? -Infinity : ticks[startIndex]?.time ?? -Infinity;
  const rangeEnd = ticks[endIndex]?.time ?? Infinity;
  const browsing = graphMode === '3d' && Number.isFinite(rangeEnd);
  const previousStatus = useTaskgraphStatus(browsing && savedMagnetic && workProjectId ? savedMagnetic.profile : '', '',
    savedMagnetic && workProjectId ? { projectId: workProjectId, cardId: savedMagnetic.cardId } : undefined, rangeEnd);
  const shownStatus = browsing ? previousStatus : magneticStatus;
  const workingTasks = browsing || magneticStatus.error ? [] : magneticStatus.run?.tasks.filter(task =>
    task.executing && task.taskId !== magneticStatus.run?.rootTaskId) || [];
  const workers = blueWorkers.map(card => {
    const task = workingTasks.find(item => item.assignee === card.profile);
    return { ...card, task, workCount: workCounts.get(card.cardId),
      executing: !browsing && Boolean(task || card.executingSessions?.length) };
  });
  const magneticCoordinating = !browsing && Boolean(magnetic?.executingSessions?.length ||
    (!magneticStatus.error && magneticStatus.run?.tasks.some(task => task.executing)));
  const planarRange = useMemo(() => knowledgePresentation(rangeModel, { start: rangeStart, end: rangeEnd }),
    [rangeModel, rangeStart, rangeEnd]);
  const depthRange = useMemo(() => galaxyRangePresentation(galaxyRangeModel, { start: rangeStart, end: rangeEnd }),
    [galaxyRangeModel, rangeStart, rangeEnd]);
  const rangePresentation = graphMode === '3d' ? depthRange : planarRange;
  const rangeControl = <KnowledgeRangeSlider ticks={ticks} start={startIndex} end={endIndex}
    unlinked={rangeModel.unlinked} acquisitions={graphMode === '3d'}
    onChange={(start, end) => setRangeIds({ start: ticks[start]?.id ?? null, end: ticks[end]?.id ?? null })} />;
  const activityPositions: GraphActivityPositions = (ids, angles, arrows, light) => {
    if (graphMode === '3d') return depthPositions.current?.(ids, angles, arrows, light) || new Map();
    const graph = graphRef.current;
    const viewport = graph?.captureView();
    const points = new Map<string, GraphActivityPoint>();
    for (const point of viewport?.positions || []) {
      if (ids.includes(point.id) && typeof point.x === 'number' && Number.isFinite(point.x)
        && typeof point.y === 'number' && Number.isFinite(point.y)) {
        points.set(point.id, { ...graph!.graphToScreen(point.x, point.y), scale: viewport?.zoom,
          radius: point.radius !== undefined && viewport ? point.radius * viewport.zoom : undefined });
      }
    }
    return points;
  };
  const selectedVisual = displayProjection?.nodes.find(node => node.id === selectedId
    && (rangePresentation.nodeOpacity.get(node.id) ?? 1) > 0);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  useEffect(() => { setHoveredId(null); setSelectedMissionId(''); setSelectedTaskId(null); }, [graphMode, rangeEnd, workProjectId]);
  const selectedAgent = graphAgents.find(card => card.id === selectedId);
  const highlightedId = graphMode === '3d' ? hoveredId : selectedId;
  const highlightedAgent = graphAgents.find(card => card.id === highlightedId);
  const selectedKnowledgeId = graphMode === '3d' && highlightedAgent ? null : highlightedId;
  const contributionRecords = useMemo(() => {
    const all: Array<{ subjectId: string; cardId: string; recordId: string; authority: GraphAuthority; role?: string; runId?: string; findingId?: string; sessionId?: string; turnId?: string }> = [];
    for (const [subjectId, variants] of activeJoinedPresentation?.nodeVariants || []) {
      for (const { node, authority: provider } of variants) {
        const ids = node.properties?.supportingRecordIds;
        if (Array.isArray(ids)) for (const entry of observed?.knowledge ?? []) {
          if (entry.authority === provider && ids.includes(entry.record)) all.push({ subjectId, cardId:entry.card,
            recordId:entry.record, authority:provider, role:entry.role, sessionId:entry.session, turnId:entry.turn });
        }
        const references = node.properties?.contributionRefs;
        if (!Array.isArray(references)) continue;
        for (const ref of references) {
          if (!ref || typeof ref.cardId !== 'string') continue;
          if (typeof ref.thinkId === 'string') all.push({ subjectId, cardId: ref.cardId,
            recordId: ref.thinkId, authority: 'thinkgraph', sessionId: ref.sessionId, turnId: ref.turnId, ...(typeof ref.runId === 'string' ? { runId: ref.runId } : {}) });
          if (typeof ref.knowId === 'string') all.push({ subjectId, cardId: ref.cardId,
            recordId: ref.knowId, authority: 'knowgraph', sessionId: ref.sessionId, turnId: ref.turnId, findingId: typeof ref.findingId === 'string' ? ref.findingId : undefined });
        }
      }
    }
    return [...new Map(all.map(ref => [JSON.stringify([ref.subjectId, ref.cardId, ref.authority, ref.recordId, ref.runId]), ref])).values()];
  }, [activeJoinedPresentation, observed]);
  const workerSubjects = useMemo(() => [
    ...contributionRecords.map(ref => ({ card: ref.cardId, session: ref.sessionId, turn: ref.turnId, subject: ref.subjectId })),
    ...(observed?.workSubjects ?? []).flatMap(ref => {
      const subject = activeJoinedPresentation?.visualNodeIdByProviderMember.get(providerMemberKey(ref.authority, ref.entity));
      return subject ? [{ ...ref, subject }] : [];
    }),
    ...(observed?.codeFiles ?? []).flatMap(ref => [...(activeJoinedPresentation?.codeNodeVariants ?? [])].flatMap(([subject, variant]) =>
      (variant.properties?.filePath === ref.file || (Array.isArray(variant.properties?.memberFilePaths) &&
        variant.properties.memberFilePaths.includes(ref.file))) ? [{ ...ref, subject }] : [])),
  ], [contributionRecords, observed, activeJoinedPresentation]);
  const historicalSubjects = useMemo(() => highlightedAgent && highlightedAgent.id !== magnetic?.id
    ? new Set(workerSubjects.filter(ref => ref.card === highlightedAgent.cardId).map(ref => ref.subject))
    : null, [highlightedAgent, magnetic, workerSubjects]);
  const [inspectedRun, setInspectedRun] = useState<typeof magneticStatus.run | undefined>();
  const assignmentRun = inspectedRun !== undefined ? inspectedRun : shownStatus.error ? null : shownStatus.run;
  const selectedSessions = new Map(assignmentRun?.tasks.flatMap(task =>
    task.assignee && task.activitySessionId ? [[task.assignee, task.activitySessionId] as const] : []));
  const arrows = new Map<string, { from: string; to: string; label: string;
    kind: 'coordination' | 'contribution' | 'consumption' }>();
  if (graphMode === '3d' && magnetic) {
    const latest = new Map(observed?.latest.map(turn => [turn.card, turn]));
    const entities = new Map(baseProjection?.nodes.map(node => [node.id, node]));
    for (const worker of workers) {
      const assigned = assignmentRun?.tasks.filter(task =>
        task.taskId !== assignmentRun.rootTaskId && task.assignee === worker.profile) ?? [];
      if (assigned.length && (!magneticCoordinating || assigned.some(task => task.executing))) {
        arrows.set(worker.id, { from: magnetic.id, to: worker.id, kind: 'coordination',
          label: `${magnetic.title} assignments to ${worker.title} · ${assigned.length}` });
      }
      const turn = latest.get(worker.cardId);
      const session = selectedSessions.get(worker.profile);
      for (const ref of workerSubjects) {
        if (ref.card !== worker.cardId) continue;
        const inMission = !!session && ref.session === session;
        if (browsing && !inMission) continue;
        const inLatest = !!turn?.session && !!turn.turn && ref.session === turn.session && ref.turn === turn.turn;
        if (worker.executing || (ref.session && ref.turn && !inLatest && !inMission)) continue;
        if ((rangePresentation.nodeOpacity.get(ref.subject) ?? 1) <= 0) continue;
        const node = entities.get(ref.subject);
        if (node && !node.properties?.savedCardId) arrows.set(JSON.stringify([worker.id, ref.subject]), {
          from: worker.id, to: ref.subject, kind: 'contribution', label: `${worker.title} contribution to ${node.label}`,
        });
      }
    }
  }
  if (graphMode === '3d' && observed) {
    for (const read of observed.reads ?? observed.activeReads ?? []) {
      const reader = workers.find(worker => worker.cardId === read.card);
      if (!reader || !read.turn || !read.session) continue;
      const owned = selectedSessions.get(reader.profile) === read.session;
      const live = !browsing && reader.executing && reader.executingSessions?.includes(read.session)
        && observed.activeSessions.some(turn => turn.card === read.card && turn.session === read.session && turn.turn === read.turn);
      if (!live && (!owned || reader.executing)) continue;
      for (const [subject, variants] of activeJoinedPresentation?.nodeVariants ?? []) {
        if ((rangePresentation.nodeOpacity.get(subject) ?? 1) <= 0) continue;
        const hit = variants.find(({ node, authority }) => authority === read.authority && !node.properties?.savedCardId
          && Array.isArray(node.properties?.supportingRecordIds) && node.properties.supportingRecordIds.includes(read.record));
        if (hit) arrows.set(JSON.stringify([subject, reader.id]), {
          from: subject, to: reader.id, kind: 'consumption', label: `${reader.title} retrieved evidence from ${hit.node.label}`,
        });
      }
    }
  }
  const missionRoot = assignmentRun?.tasks.find(task => task.taskId === assignmentRun.rootTaskId);
  const assignments = assignmentRun?.tasks.filter(task => task.taskId !== assignmentRun.rootTaskId) ?? [];
  const selectedTasks = assignments.filter(task => selectedAgent && task.assignee === selectedAgent.profile);
  const tabs = selectedAgent && selectedAgent.id === magnetic?.id
    ? ['mission', 'reports', 'activity'] as const : ['activity', 'works'] as const;
  const selectedContributions = contributionRecords.filter(ref => selectedAgent
    ? ref.cardId === selectedAgent.cardId : ref.subjectId === selectedId);
  const workRuns = [...new Map(selectedContributions.flatMap(ref => {
    const id = ref.runId || ref.findingId;
    return id && ref.cardId !== magnetic?.cardId ? [[id, { id, finding: Boolean(ref.findingId),
      cardId: ref.cardId, author: graphAgents.find(card => card.cardId === ref.cardId)?.title || ref.cardId,
    }] as const] : [];
  })).values()];
  const subjectsByRun = new Map<string, { id: string; title: string }[]>();
  for (const ref of selectedContributions) {
    const workId = ref.runId || ref.findingId;
    if (!workId) continue;
    const subjects = subjectsByRun.get(workId) || [];
    const subject = displayProjection?.nodes.find(node => node.id === ref.subjectId);
    if (subject && !subjects.some(item => item.id === subject.id)) {
      subjectsByRun.set(workId, [...subjects, { id: subject.id, title: subject.label }]);
    }
  }
  function resolveWorkSubject(member: RecordSubject) {
    const visualId = activeJoinedPresentation?.visualNodeIdByProviderMember.get(providerMemberKey(member.authority, member.id))
      ?? (authority === member.authority ? member.id : undefined);
    const node = displayProjection?.nodes.find(item => item.id === visualId);
    return node && { title: node.label, open: () => openNodeInspector(node.id) };
  }
  const foregroundIds = useMemo(() => {
    const edges = displayProjection?.edges || [];
    if (!selectedId) {
      const edge = edges.find(item => item.id === selectedEdgeId);
      return edge ? new Set([edge.source, edge.target]) : null;
    }
    const nearby = new Set([selectedId]);
    if (selectedId === magnetic?.id) for (const worker of blueWorkers) nearby.add(worker.id);
    for (const { source, target } of edges) {
      if (source === selectedId) nearby.add(target);
      if (target === selectedId) nearby.add(source);
    }
    return nearby;
  }, [displayProjection, selectedId, selectedEdgeId, magnetic, blueWorkers]);
  const visualAttention = useMemo(() => {
    const result = new Map<string, number>();
    if (Number.isFinite(rangeEnd) || !activeJoinedPresentation) return result;
    for (const item of messageTimeline?.visualAttention || []) {
      const id = activeJoinedPresentation.visualNodeIdByProviderMember.get(providerMemberKey(item.authority, item.nativeId));
      if (id) result.set(id, Math.max(result.get(id) ?? 0, item.probability));
    }
    return result;
  }, [activeJoinedPresentation, messageTimeline?.visualAttention, rangeEnd]);
  const workingView = useMemo(() => {
    if (authority !== 'joined' || graphMode !== '2d' || expandedCodeFeatureId || !baseProjection) return null;
    return workingKnowledgePresentation(baseProjection, rangePresentation,
      workingEntityLimit === 'all' ? Infinity : workingEntityLimit, rangeEnd, foregroundIds,
      visualAttention,
      new Set(Number.isFinite(rangeEnd) ? [] : contributionRecords.map(record => record.subjectId)));
  }, [authority, baseProjection, contributionRecords, expandedCodeFeatureId, foregroundIds, graphMode,
    rangeEnd, rangePresentation, visualAttention, workingEntityLimit]);
  const signalKey = JSON.stringify([rendererProjection?.projectId, [...galaxyRangeModel.chronologyByEntity]]);
  const depthAsOf = useMemo(() => Math.min(rangeEnd, Date.now()), [signalKey, rangeEnd]);
  const buoyancy = useMemo(() => galaxyBuoyancy(rendererProjection?.nodes || [],
    new Set(), depthAsOf), [rendererProjection, depthAsOf]);
  const visibleBudget = Math.max(28, Math.min(112, Math.round((64 + 32 * Math.log2(paperViewport.zoom)) * graphSpace / 8) * 8));
  const overviewLabelDensity = Math.max(10, Math.min(Number(settings.labelDensity) || 40, Math.round(visibleBudget * 0.36)));
  const depthPresentation = useMemo(() => {
    if (!rendererProjection) return rangePresentation;
    const base = galaxyDepthPresentation(rangePresentation, buoyancy, null);
    if (!historicalSubjects) return base;
    return { ...base,
      nodeOpacity: new Map(rendererProjection.nodes.map(node => [node.id, (base.nodeOpacity.get(node.id) ?? 1) * (historicalSubjects.has(node.id) ? 1 : 0.18)])),
      linkOpacity: new Map(rendererProjection.edges.map(edge => [edge.id, (base.linkOpacity.get(edge.id) ?? 1) *
        (historicalSubjects.has(edge.source) && historicalSubjects.has(edge.target) ? 1 : 0.18)])),
    };
  }, [buoyancy, rendererProjection, rangePresentation, historicalSubjects]);
  const availableCodeNode = authority === 'codegraph'
    ? selectedVisual
    : selectedVisual && authority === 'joined'
      ? activeJoinedPresentation?.codeNodeVariants?.get(selectedVisual.id)
      : undefined;
  const selectedNodeVariants: JoinedGraphNodeVariant[] = selectedVisual
    && authority !== 'codegraph'
    ? activeJoinedPresentation?.nodeVariants.get(selectedVisual.id)
      || (authority !== 'joined' ? [{ authority, node: selectedVisual }] : [])
    : [];
  const directThinkAvailable = selectedNodeVariants.some(
    variant => variant.authority === 'thinkgraph',
  );
  const directKnowAvailable = selectedNodeVariants.some(
    variant => variant.authority === 'knowgraph',
  );
  const defaultSelectedAuthority = directKnowAvailable
    ? 'knowgraph'
    : directThinkAvailable ? 'thinkgraph' : availableCodeNode ? 'codegraph' : null;
  const inspectedNodeAuthority = selectedAuthority
    && ((selectedAuthority === 'thinkgraph' && directThinkAvailable)
      || (selectedAuthority === 'knowgraph' && directKnowAvailable)
      || (selectedAuthority === 'codegraph' && availableCodeNode))
    ? selectedAuthority
    : defaultSelectedAuthority;
  const selectedAuthorityVariants = selectedNodeVariants.filter(
    variant => variant.authority === inspectedNodeAuthority,
  );
  const selectedNodeVariant = selectedAuthorityVariants.find(
    variant => providerMemberKey(variant.authority, variant.node.id) === selectedMemberKey,
  ) || selectedAuthorityVariants[0];
  const selectedCodeNode = inspectedNodeAuthority === 'codegraph' && availableCodeNode
    ? { ...availableCodeNode, properties: { ...selectedVisual?.properties, ...availableCodeNode.properties } }
    : undefined;
  const selected = selectedCodeNode || selectedNodeVariant?.node || (selectedAgent ? selectedVisual : undefined);
  const selectedEdgeVisual = displayProjection?.edges.find(edge => edge.id === selectedEdgeId
    && (rangePresentation.linkOpacity.get(edge.id) ?? 1) > 0);
  const selectedCodeEdge = authority === 'codegraph'
    ? selectedEdgeVisual
    : selectedEdgeVisual && authority === 'joined'
      ? activeJoinedPresentation?.codeEdgeVariants?.get(selectedEdgeVisual.id)
      : undefined;
  const selectedEdgeVariant: JoinedGraphEdgeVariant | undefined = selectedEdgeVisual
    && !selectedCodeEdge
    && authority !== 'codegraph'
    ? activeJoinedPresentation?.edgeVariants.get(selectedEdgeVisual.id)
      || (authority !== 'joined' ? { authority, edge: selectedEdgeVisual } : undefined)
    : undefined;
  const selectedEdge = selectedCodeEdge || selectedEdgeVariant?.edge;
  const inspectedAuthority: GraphAuthority | 'codegraph' | null = selectedCodeNode || selectedCodeEdge
    ? 'codegraph'
    : selectedEdgeVariant?.authority || selectedNodeVariant?.authority || null;
  const inspectedProjection = authority === 'joined' && inspectedAuthority
    ? inspectedAuthority === 'codegraph'
      ? activeJoinedPresentation?.codeProviderProjection || null
      : activeJoinedPresentation?.providerProjections[inspectedAuthority] || null
    : displayProjection;
  const selectedProperties = selected?.properties || {};
  const filePaths = new Set<string>();
  for (const ref of observed?.codeFiles ?? []) if (selectedAgent?.cardId === ref.card) filePaths.add(ref.file);
  if (typeof availableCodeNode?.properties?.filePath === 'string') filePaths.add(availableCodeNode.properties.filePath);
  if (Array.isArray(availableCodeNode?.properties?.memberFilePaths))
    for (const file of availableCodeNode.properties.memberFilePaths) if (typeof file === 'string') filePaths.add(file);
  const workFiles = [...filePaths].map(path => ({ path, authors: [...new Set((observed?.codeFiles ?? [])
    .filter(ref => ref.file === path).map(ref => ref.card))] }));
  useEffect(() => {
    if (restoringSelection.current) return;
    codeSourceSelectionRef.current += 1;
    setCodeSource(null);
    setCodeSourceLoading(false);
    setCodeSourceError(null);
    setCodeFileError(null);
  }, [selectedEdgeId, selectedId]);
  const openNodeInspector = (visualNodeId: string, open = true) => {
    if (activeReference) references?.open(null);
    setSelectedTaskId(null);
    setSelectedMissionId('');
    setMagneticTab(visualNodeId !== magnetic?.id ? 'works' : 'mission');
    evidenceRequestRef.current += 1;
    setPendingEvidence(null); setExactEvidence(null);
    setControlsOpen(false);
    setRemoveError(null);
    setSelectedMemberKey(null);
    setSelectedKnowEpisodeId(null);
    setSelectedThinkMemoryId(null);
    setSelectedId(visualNodeId);
    setSelectedEdgeId(null);
    setInspectorOpen(open);
    setCodeSource(null);
    setCodeSourceError(null);
  };
  useEffect(() => {
    setPendingEvidence(null); setExactEvidence(null);
    return () => { evidenceRequestRef.current += 1; };
  }, [projection?.projectId]);
  const openResearchReference = async (targetAuthority: GraphAuthority, id: string) => {
    if (rangeIds.end !== null) setRangeIds(current => ({ ...current, end: null }));
    if (!projection?.projectId) return;
    const requestId = ++evidenceRequestRef.current;
    setRemoveError(null);
    try {
      const query = new URLSearchParams({ projectId: projection.projectId,
        [targetAuthority === 'thinkgraph' ? 'memoryId' : 'knowId']: id });
      const response = await applicationFetch(`/api/${targetAuthority}/record?${query}`);
      const value = await response.json();
      if (!response.ok) throw new Error(value.error || 'Research reference unavailable.');
      if (requestId !== evidenceRequestRef.current) return;
      const record = targetAuthority === 'thinkgraph'
        ? { ...value.memory, summary: value.memory.content, ingestedAt: value.memory.ingested_at }
        : value;
      if (!value.ownerEntityId || !record.id) throw new Error('Research reference has no current Entity owner.');
      if (layerVisibility && !layerVisibility[targetAuthority]) onLayerVisibilityChange?.(targetAuthority, true);
      setPendingEvidence({ authority: targetAuthority, ownerId: value.ownerEntityId, record });
    } catch (error) {
      if (requestId === evidenceRequestRef.current) setRemoveError(error instanceof Error ? error.message : String(error));
    }
  };
  useEffect(() => {
    if (!pendingEvidence) return;
    const { authority: provider, ownerId, record } = pendingEvidence;
    const visualId = authority === 'joined'
      ? [...(activeJoinedPresentation?.nodeVariants.entries() || [])]
          .find(([, variants]) => variants.some(variant => variant.authority === provider && variant.node.id === ownerId))?.[0]
      : authority === provider ? ownerId : null;
    if (!visualId || !displayProjection?.nodes.some(node => node.id === visualId)) return;
    const target = pendingEvidence;
    openNodeInspector(visualId);
    setSelectedAuthority(provider);
    setSelectedMemberKey(providerMemberKey(provider, ownerId));
    setExactEvidence(target);
    if (provider === 'thinkgraph') setSelectedThinkMemoryId(record.id);
    else setSelectedKnowEpisodeId(record.id);
  }, [pendingEvidence, activeJoinedPresentation, displayProjection, authority]);
  const rememberNavigation = () => {
    const viewport = graphRef.current?.captureView();
    if (!viewport) return;
    setNavigation(current => [...current, { featureId: expandedCodeFeatureId, selectedId,
      selectedEdgeId, selectedAuthority, selectedMemberKey, selectedKnowEpisodeId, selectedThinkMemoryId, inspectorOpen,
      viewport, paper: { ...paperViewport }, codeSource, exactEvidence,
      depthView: graphMode === '3d' ? depthCamera.current?.captureCamera() : undefined,
      layers: layerVisibility ? { ...layerVisibility } : undefined }]);
  };
  const returnToView = (project = false) => {
    const index = project ? 0 : navigation.length - 1;
    const previous = navigation[index];
    if (!previous) return;
    restoreViewport.current = previous.viewport;
    if (previous.depthView) depthCamera.current?.restoreCamera(previous.depthView);
    // Invalidate the departing file even when Back has cached source to restore.
    codeSourceSelectionRef.current += 1;
    setCodeSourceLoading(false);
    setCodeSourceError(null);
    setCodeFileError(null);
    restoringSelection.current = Boolean(previous.codeSource);
    setNavigation(current => current.slice(0, index));
    setExpandedCodeFeatureId(previous.featureId);
    setSelectedId(previous.selectedId); setSelectedEdgeId(previous.selectedEdgeId);
    setSelectedAuthority(previous.selectedAuthority); setSelectedMemberKey(previous.selectedMemberKey);
    setSelectedKnowEpisodeId(previous.selectedKnowEpisodeId);
    setSelectedThinkMemoryId(previous.selectedThinkMemoryId);
    setInspectorOpen(previous.inspectorOpen); setControlsOpen(false);
    setCodeSource(previous.codeSource);
    setExactEvidence(previous.exactEvidence);
    setPaperViewport(previous.paper); cameraRef.current = null;
    if (previous.layers && layerVisibility) Object.entries(previous.layers).forEach(([layer, enabled]) => {
      if (layerVisibility[layer as keyof GraphLayerVisibility] !== enabled)
        onLayerVisibilityChange?.(layer as keyof GraphLayerVisibility, enabled);
    });
  };
  const openCodeFile = (file: GraphProjectionNode) => {
    const visualId = `codegraph:${encodeURIComponent(file.id)}`;
    if (visualId === selectedId) { setInspectorOpen(true); setControlsOpen(false); return; }
    rememberNavigation();
    if (!expandedCodeFeatureId && selected?.properties?.recordKind === 'feature') setExpandedCodeFeatureId(selected.id);
    setSelectedAuthority('codegraph');
    openNodeInspector(visualId);
  };
  inspectNodeRef.current = (visualId, details = true) => {
    if (!details) {
      openNodeInspector(visualId, false);
      return;
    }
    const file = activeJoinedPresentation?.codeNodeVariants?.get(visualId);
    if (expandedCodeFeatureId && file?.properties?.recordKind === 'file') openCodeFile(file);
    else openNodeInspector(visualId);
  };
  const openMissionReport = magnetic ? (rootId: string) => {
    openNodeInspector(magnetic.id);
    setSelectedMissionId(rootId);
    setMagneticTab('reports');
  } : undefined;
  const mentionVisualId = (target: CanonicalEntityFocusTarget) => displayProjection
    ? resolveCanonicalEntityFocusVisualId({ projection: displayProjection,
      joinedPresentation: activeJoinedPresentation, directory: canonicalEntityDirectory,
      request: { ...target, requestId: 1 } })
    : null;
  const openMention = (target: CanonicalEntityFocusTarget) => {
    const visualId = mentionVisualId(target);
    if (!visualId) return;
    openNodeInspector(visualId);
    setSelectedAuthority(target.view === 'all' ? null : target.view);
  };
  const entityMatcher = useMemo(() => activeJoinedPresentation
    ? createCanonicalEntityMatcher(activeJoinedPresentation.providerProjections, graphAgents)
    : null, [activeJoinedPresentation, graphAgents]);
  const renderLinkedText = (text: string, mentions?: unknown) => {
    const persisted = createPersistedEntityMentionMatcher(canonicalEntityDirectory, mentions);
    const segments = persisted?.segmentMessage('assistant', text) || [{ text }];
    return segments.flatMap(segment => !segment.target && entityMatcher
      ? entityMatcher.segmentMessage('assistant', segment.text) : [segment])
      .map((segment, index) => segment.target && mentionVisualId(segment.target)
        ? <button key={index} type="button" aria-label={`Open ${segment.text} in graph`}
          style={{ display: 'inline', width: 'auto', margin: 0, padding: 0, border: 0,
            background: 'transparent', color: 'inherit', font: 'inherit', fontStyle: 'italic',
            textDecoration: 'underline dotted', textUnderlineOffset: 3, cursor: 'pointer' }}
          onClick={() => openMention(segment.target!)}>{segment.text}</button>
        : inlineReferences(segment.text));
  };
  const syncPaper = () => {
    const graph = graphRef.current;
    if (!graph) return;
    const origin = graph.graphToScreen(0, 0);
    const unit = graph.graphToScreen(1, 0);
    const current = { x: origin.x, y: origin.y, scale: unit.x - origin.x };
    const previous = cameraRef.current;
    cameraRef.current = current;
    if (previous && previous.scale > 0) setPaperViewport(paper => ({
      x: paper.x + current.x - previous.x, y: paper.y + current.y - previous.y,
      zoom: paper.zoom * current.scale / previous.scale,
    }));
  };
  const beginCameraGesture = () => { cameraRef.current = null; syncPaper(); };
  const zoom = (key: '+' | '-') => {
    beginCameraGesture();
    const canvas = hostRef.current?.querySelector('canvas');
    if (!canvas) return;
    const bounds = canvas.getBoundingClientRect();
    canvas.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true,
      clientX: bounds.left + bounds.width / 2, clientY: bounds.top + bounds.height / 2,
      deltaY: key === '+' ? -120 : 120 }));
  };
  const fitGraph = () => {
    cameraRef.current = null;
    setPaperViewport({ x: 0, y: 0, zoom: 1 });
    graphRef.current?.fit();
  };

  const inspectEdge = (id: string, members: string[] = []) => {
    setRiverMembers(members);
    evidenceRequestRef.current += 1; setPendingEvidence(null); setExactEvidence(null);
    setControlsOpen(false);
    setRemoveError(null);
    setSelectedMemberKey(null);
    setSelectedKnowEpisodeId(null);
    setSelectedId(null);
    setSelectedEdgeId(id);
    setInspectorOpen(true);
  };

  const openedProjectReferenceRef = useRef('');
  useEffect(() => {
    if (!activeReference) {
      openedProjectReferenceRef.current = '';
      return;
    }
    const { id, kind } = activeReference;
    const key = `${kind}:${id}`;
    if (!['entity', 'think', 'know', 'relationship', 'code'].includes(kind)
      || openedProjectReferenceRef.current === key) return;
    if (kind === 'think' || kind === 'know') {
      openedProjectReferenceRef.current = key;
      setRemoveError(null);
      void openResearchReference(kind === 'think' ? 'thinkgraph' : 'knowgraph', id);
      return;
    }
    if (authority !== 'joined') return;
    if (!displayProjection) {
      if (status === 'ready') { openedProjectReferenceRef.current = key; setRemoveError('Project graph projection is unavailable.'); }
      return;
    }
    if (kind === 'entity') {
      const directoryEntity = canonicalEntityDirectory?.entities.find(entity =>
        readCanonicalEntityProviderPointers(entity)?.some(pointer => pointer.entityId === id));
      const members = directoryEntity && readCanonicalEntityProviderPointers(directoryEntity);
      if (!directoryEntity || !members?.length) {
        if (status === 'ready') { openedProjectReferenceRef.current = key; setRemoveError('Entity not found in this Project graph.'); }
        return;
      }
      openedProjectReferenceRef.current = key;
      openMention({ projectId: canonicalEntityDirectory!.projectId, directorySha256: canonicalEntityDirectory!.sha256,
        canonicalName: directoryEntity.canonicalName, view: members.length > 1 ? 'all' : members[0].authority, members });
      references?.open(null);
      return;
    }
    if (kind === 'relationship') {
      const match = [...(activeJoinedPresentation?.edgeVariants.entries() || [])]
        .find(([, variant]) => variant.edge.id === id || variant.edge.underlying_edge_ids?.includes(id));
      const rendered = match
        ? displayProjection.edges.find(edge => edge.id === match[0])
        : displayProjection.edges.find(edge => edge.id === id || edge.underlying_edge_ids?.includes(id));
      const visualId = match?.[0] || rendered?.id;
      if (!visualId || !rendered) {
        if (status === 'ready') { openedProjectReferenceRef.current = key; setRemoveError('Relationship not found in this Project graph.'); }
        return;
      }
      openedProjectReferenceRef.current = key;
      references?.open(null);
      inspectEdge(visualId);
      const authority = match?.[1].authority || rendered.layer;
      if (authority === 'thinkgraph' || authority === 'knowgraph') setSelectedAuthority(authority);
      return;
    }
    const codeNodes = activeJoinedPresentation?.codeNodeVariants;
    const codeMatch = [...(codeNodes?.entries() || [])].find(([visualId, node]) => visualId === id
      || node.id === id || node.properties?.filePath === id);
    if (codeMatch) {
      openedProjectReferenceRef.current = key;
      references?.open(null);
      setSelectedAuthority('codegraph');
      if (codeMatch[1].properties?.recordKind === 'file') openCodeFile(codeMatch[1]);
      else inspectNodeRef.current(codeMatch[0]);
    } else if (codeLayerStatus === 'idle') {
      void onLoadCodeCategories?.();
    } else if (codeLayerStatus === 'ready' || codeLayerStatus === 'error') {
      openedProjectReferenceRef.current = key;
      setRemoveError('Code record not found in the loaded CodeGraph.');
    }
  }, [activeReference, activeJoinedPresentation, authority, canonicalEntityDirectory, codeLayerStatus,
    displayProjection, onLoadCodeCategories, status, workProjectId]);

  const clearGraphSelection = () => {
    evidenceRequestRef.current += 1; setPendingEvidence(null); setExactEvidence(null);
    setSelectedMemberKey(null);
    setSelectedKnowEpisodeId(null);
    setSelectedId(null);
    setSelectedEdgeId(null);
    setInspectorOpen(false);
    setControlsOpen(false);
  };

  useEffect(() => {
    if (!hostRef.current) return;
    try {
      const inspectNode = (node: { id: string }) => {
        inspectNodeRef.current(node.id);
      };
      const graph = window.EngraphisGraph.create(hostRef.current, {
        linkCurvature: magneticWireCurvature,
        originalLabelPlacement: () => graphModeRef.current === '2d',
        onNodeClick: inspectNode,
        onNodeDoubleClick: inspectNode,
        onLinkClick: link => inspectEdge(String(link.id)),
        onBackgroundClick: clearGraphSelection,
      });
      graph.setCollapse(false);
      graphRef.current = graph;
      return () => { graph.destroy(); graphRef.current = null; };
    } catch (failure) {
      setRenderError(failure instanceof Error ? failure.message : String(failure));
      return undefined;
    }
  }, [authority]);

  useEffect(() => {
    const graph = graphRef.current;
    if (!graph) return;
    const defaults = graph.setPreset(layout);
    const restoredSettings: Record<string, number | boolean | string> = {
      ...defaults,
      labels: true,
      ...(authority !== 'codegraph' && layout === 'compact' ? { linkw: 1 } : {}),
      ...(authority === 'joined' && layout === 'compact' ? { labelDensity: 35 } : {}),
      ...settingsOverrides.current,
    };
    graph.setSettings(restoredSettings);
    setSettings(restoredSettings);
  }, [authority]);

  const savePresentation = (patch: Record<string, unknown>) => {
    window.localStorage.setItem(presentationStorageKey(authority), JSON.stringify({
      schemaVersion: 8, layout, style, physicsProfile, settings: planarSettings, depthSettings, solarpunkColors, workingEntityLimit, ...patch,
    }));
  };
  const changeSettings = (patch: Record<string, number | boolean>) => {
    if (graphMode === '3d') {
      const next = { ...depthSettings, ...patch };
      setDepthSettings(next); savePresentation({ depthSettings: next }); return;
    }
    const next = { ...settings, ...patch };
    settingsOverrides.current = { ...settingsOverrides.current, ...patch };
    graphRef.current?.setSettings(patch);
    setSettings(next);
    savePresentation({ settings: next });
  };
  const changeLayout = (nextLayout: RendererLayout) => {
    const defaults = graphRef.current?.setPreset(nextLayout) || {};
    const nextSettings = {
      ...defaults,
      labels: settings.labels !== false,
      ...(authority !== 'codegraph' && nextLayout === 'compact' ? { linkw: 1 } : {}),
    };
    setLayout(nextLayout);
    settingsOverrides.current = { ...nextSettings };
    graphRef.current?.setSettings(nextSettings);
    setSettings(nextSettings);
    savePresentation({ layout: nextLayout, settings: nextSettings });
  };

  useEffect(() => {
    graphRef.current?.setStyle(style === 'solarpunk' ? 'cyber' : style);
  }, [style]);

  useEffect(() => {
    graphRef.current?.setThemeColors(style === 'solarpunk' && authority !== 'codegraph' ? {
      material_blue: solarpunkColors.think,
      material_orange: solarpunkColors.know,
      material_code: CODE_GRAPH_LAYER_COLOR,
      material_surface: GRAPH_THEME.surface.base,
      accent: solarpunkColors.think,
      solar: solarpunkColors.know,
      surface: GRAPH_THEME.surface.base,
      label: GRAPH_THEME.surface.text,
    } : { material_code: CODE_GRAPH_LAYER_COLOR });
  }, [authority, solarpunkColors, style]);

  useEffect(() => {
    const host = hostRef.current;
    const graph = graphRef.current;
    if (!host || !graph || typeof ResizeObserver === 'undefined') return undefined;
    let frame = 0;
    const apply = () => {
      frame = 0;
      const area = Math.sqrt(host.clientWidth * host.clientHeight) / 620;
      if (area > 0) setGraphSpace(Math.max(0.6, Math.min(1.35, Math.round(area * 10) / 10)));
      graph.resize();
    };
    const schedule = () => {
      if (frame) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(apply);
    };
    const observer = new ResizeObserver(schedule);
    observer.observe(host);
    schedule();
    return () => {
      observer.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, [authority]);

  useEffect(() => {
    if (!controlsOpen) return;
    const scrollHost = panelBodyRef.current?.parentElement;
    if (scrollHost) scrollHost.scrollTop = 0;
  }, [controlsOpen]);

  useEffect(() => {
    // Engraphis scenes retain all engine-owned layout and evidence fields.
    // Graphiti uses the renderer's supported field aliases; no graph is inferred here.
    const scene = rendererProjection?.scene;
    const sceneNodes = Array.isArray(scene?.nodes) ? scene.nodes : rendererProjection?.nodes || [];
    const sceneLinks = Array.isArray(scene?.links)
      ? scene.links
      : Array.isArray(scene?.edges)
        ? scene.edges
        : rendererProjection?.edges || [];
    const projectionEdgesById = new Map((rendererProjection?.edges || []).map(edge => [edge.id, edge]));
    const projectedNodes = rendererProjection?.nodes || [];
    const projectionNodesById = new Map(projectedNodes.map(node => [node.id, node]));
    const importance = authority === 'joined' || authority === 'codegraph'
      ? null : graphNodeImportance(projectedNodes, rendererProjection?.edges || []);
    const data = {
      ...(scene || {}),
      nodes: sceneNodes.map((rawNode) => {
        const sourceNode = rawNode as GraphProjectionNode;
        const projectedNode = projectionNodesById.get(sourceNode.id);
        const node: GraphProjectionNode = authority === 'codegraph' || sourceNode.authority === 'codegraph'
          ? sourceNode
          : {
            ...sourceNode,
            properties: { ...sourceNode.properties, ...projectedNode?.properties },
            nodeImportance: projectedNode?.nodeImportance ?? importance?.get(sourceNode.id),
          };
        if (node.authority === 'agentgraph') return withoutSolarpunkMaterial(node);
        const codeNode = authority === 'joined'
          ? activeJoinedPresentation?.codeNodeVariants?.get(node.id)
          : null;
        if (authority === 'codegraph' || (codeNode && !activeJoinedPresentation?.nodeVariants.get(node.id)?.length)) {
          return { ...withoutSolarpunkMaterial(node), ...CODE_GRAPH_MATERIAL };
        }
        if (style !== 'solarpunk') {
          return withoutSolarpunkMaterial(node);
        }
        const variants = authority === 'joined'
          ? activeJoinedPresentation?.nodeVariants.get(node.id) || []
          : [{ authority, node }] as JoinedGraphNodeVariant[];
        const sourceKind = authority === 'joined'
          ? visualSourceKind(variants)
          : authority === 'knowgraph' ? 'know' : 'think';
        const thinkActive = typeof node.material_think_active === 'boolean'
          ? node.material_think_active
          : false;
        const knowActive = typeof node.material_know_active === 'boolean'
          ? node.material_know_active
          : false;
        return {
          ...node,
          authority: node.authority || authority,
          ...solarpunkMaterialFields(sourceKind, thinkActive, knowActive, solarpunkColors),
          material_code_present: node.material_code_present === true,
        };
      }),
      links: sceneLinks.map(rawEdge => {
        const edge = rawEdge as GraphProjectionEdge;
        const projected = projectionEdgesById.get(String(edge.id));
        const properties = { ...(edge.properties || {}), ...(projected?.properties || {}) };
        const semanticEdge = { ...edge, ...(projected || {}), properties };
        const codeEdge = authority === 'joined'
          ? activeJoinedPresentation?.codeEdgeVariants?.get(String(semanticEdge.id))
          : undefined;
        const edgeAuthority: GraphAuthority | 'codegraph' | undefined = authority === 'joined'
          ? codeEdge
            ? 'codegraph'
            : activeJoinedPresentation?.edgeVariants.get(String(semanticEdge.id))?.authority
          : authority === 'codegraph' ? 'codegraph' : authority;
        const materialEdge = edgeAuthority === 'codegraph'
          ? { ...semanticEdge, material_kind: 'solarpunk' as const, material_authority: edgeAuthority,
            material_color: CODE_GRAPH_LAYER_COLOR }
          : style === 'solarpunk' && edgeAuthority
          ? { ...semanticEdge, ...solarpunkEdgeFields(edgeAuthority, solarpunkColors) }
          : withoutSolarpunkEdgeMaterial(semanticEdge);
        if (edgeAuthority === 'codegraph') {
          return {
            ...materialEdge,
            relation: materialEdge.predicate,
            label: '',
            hover_label: materialEdge.predicate,
            directional_arrow_length: 3,
            directional_arrow_rel_pos: 0.88,
          };
        }
        if (edgeAuthority !== 'thinkgraph' && edgeAuthority !== 'knowgraph') {
          return {
            ...materialEdge,
            relation: materialEdge.predicate,
            label: '',
            hover_label: materialEdge.predicate,
          };
        }
        const jev = materialEdge.properties?.jev;
        const distribution = jev && typeof jev === 'object' && !Array.isArray(jev)
          && (jev as Record<string, unknown>).distribution
          && typeof (jev as Record<string, unknown>).distribution === 'object'
          ? (jev as Record<string, any>).distribution as Record<string, unknown>
          : null;
        const winner = jev && typeof jev === 'object' && !Array.isArray(jev)
          ? String((jev as Record<string, unknown>).winner || materialEdge.predicate)
          : materialEdge.predicate;
        const probability = compactProbability(
          distribution?.[winner]
            ?? materialEdge.properties?.relationship_strength
            ?? materialEdge.relationship_strength,
        );
        return {
          ...materialEdge,
          relation: materialEdge.predicate,
          label: '',
          hover_label: `${winner}${probability ? ` · ${probability}` : ''}`,
          directional_arrow_length: 3,
          directional_arrow_rel_pos: 0.9,
        };
      }),
    };
    const graph = graphRef.current;
    rendererData.current = data;
    const paintOnly = paintedProjection.current?.graph === graph && paintedProjection.current.mode === graphMode
      && paintedProjection.current.projection === rendererProjection
      && !restoreViewport.current;
    if (graph) {
      graph.setData(data, restoreViewport.current, paintOnly);
      paintedProjection.current = { graph, projection: rendererProjection, mode: graphMode };
    }
    restoreViewport.current = undefined;
  }, [
    activeJoinedPresentation,
    authority,
    graphMode,
    rendererProjection,
    solarpunkColors,
    style,
  ]);

  useEffect(() => {
    if (restoreViewport.current && rendererData.current) {
      graphRef.current?.setData(rendererData.current, restoreViewport.current);
      restoreViewport.current = undefined;
    }
  }, [navigation.length]);

  useEffect(() => {
    graphRef.current?.setHighlight(selectedKnowledgeId, selectedEdgeId);
  }, [authority, selectedKnowledgeId, selectedEdgeId]);
  useEffect(() => {
    graphRef.current?.setKnowledgePresentation?.(workingView?.presentation || rangePresentation);
  }, [authority, rendererProjection, rangePresentation, workingView]);
  useEffect(() => {
    graphRef.current?.setSettings({ labelDensity: graphMode === '3d' ? overviewLabelDensity : Number(settings.labelDensity) || 40 });
  }, [authority, graphMode, overviewLabelDensity, settings.labelDensity]);

  function changeGraphMode(next: '2d' | '3d') {
    if (next === graphMode) return;
    const viewport = graphRef.current?.captureView();
    if (viewport) {
      modeViewports.current[graphMode] = viewport;
      restoreViewport.current = modeViewports.current[next] || viewport;
    }
    setGraphMode(next);
  }

  function updateDepthScene() {
    const graph = graphRef.current;
    if (!graph || !rendererData.current || paintedProjection.current?.mode !== '3d') return;
    const previous = capturedDepth.current;
    if (previous?.graph === graph && previous.scene === rendererData.current && previous.settings === depthSettings
      && previous.depth === depthPresentation.depth) return;
    const captured = graph.captureDepthScene(rendererData.current, depthSettings);
    const nodes = captured.nodes.map(node => {
      const variants = activeJoinedPresentation?.nodeVariants.get(node.id);
      if (node.material_role || !variants?.length) return node;
      return { ...node, ...solarpunkMaterialFields(visualSourceKind(variants), false, false, solarpunkColors) };
    });
    capturedDepth.current = { graph, scene: rendererData.current, settings: depthSettings, depth: depthPresentation.depth };
    setDepthScene({ ...captured, nodes, spiral: true, knowledgeDepth: depthPresentation.depth });
  }

  useEffect(() => {
    graphRef.current?.resume();
    if (graphMode !== '3d') return undefined;
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        updateDepthScene();
        graphRef.current?.pause();
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [activeJoinedPresentation, authority, depthPresentation, rendererProjection,
    graphMode, depthSettings, settings, solarpunkColors, style]);


  useEffect(() => {
    if (!entityFocusRequest
      || consumedEntityFocusRequestRef.current === entityFocusRequest.requestId
      || !displayProjection
      || authority !== 'joined') return;
    const baseProjection = joinedPresentation?.projection;
    if (!baseProjection) return;
    const visualNodeId = resolveCanonicalEntityFocusVisualId({
      projection: entityFocusRequest.savedCardId ? displayProjection : baseProjection,
      joinedPresentation,
      directory: canonicalEntityDirectory,
      request: entityFocusRequest,
    });
    if (!visualNodeId) return;
    if (!displayProjection.nodes.some(node => node.id === visualNodeId)) {
      return;
    }
    consumedEntityFocusRequestRef.current = entityFocusRequest.requestId;
    inspectNodeRef.current(visualNodeId);
    if (entityFocusRequest.graphitiEpisodeId) {
      const knowMember = entityFocusRequest.members.find(
        member => member.authority === 'knowgraph',
      );
      if (knowMember) {
        setSelectedAuthority('knowgraph');
        setSelectedMemberKey(providerMemberKey('knowgraph', knowMember.entityId));
        setSelectedKnowEpisodeId(entityFocusRequest.graphitiEpisodeId);
      }
    }
    if (entityFocusRequest.engraphisMemoryId) {
      const member = entityFocusRequest.members.find(item => item.authority === 'thinkgraph');
      if (member) {
        setSelectedAuthority('thinkgraph');
        setSelectedMemberKey(providerMemberKey('thinkgraph', member.entityId));
        setSelectedThinkMemoryId(entityFocusRequest.engraphisMemoryId);
      }
    }
  }, [
    authority,
    canonicalEntityDirectory,
    displayProjection,
    joinedPresentation,
    projection,
    entityFocusRequest,
  ]);

  useEffect(() => {
    if (selectedId && !displayProjection?.nodes.some(node => node.id === selectedId)) {
      setSelectedId(null);
      setInspectorOpen(false);
      setControlsOpen(true);
    }
    if (selectedEdgeId && !displayProjection?.edges.some(edge => edge.id === selectedEdgeId)) {
      setSelectedEdgeId(null);
      setInspectorOpen(false);
      setControlsOpen(true);
    }
  }, [displayProjection, selectedId, selectedEdgeId]);

  useEffect(() => {
    if (inspectorOpen || controlsOpen) {
      const panel = panelBodyRef.current;
      (panel?.querySelector<HTMLElement>('[tabindex="-1"], .graph-layer-legend button') || panel)?.focus();
    }
  }, [controlsOpen, inspectorOpen, selectedAuthority, selectedEdgeId, selectedId, selectedMemberKey]);

  const closePanel = () => {
    if (activeReference) references?.open(null);
    evidenceRequestRef.current += 1; setPendingEvidence(null);
    setInspectorOpen(false);
    setControlsOpen(false);
  };
  const deleteThink = async (memoryId: string) => {
    if (!onRemoveEvidence) return;
    setRemovingId(memoryId);
    setRemoveError(null);
    try { await onRemoveEvidence(memoryId); }
    catch (failure) { setRemoveError(failure instanceof Error ? failure.message : String(failure)); }
    finally { setRemovingId(null); }
  };
  const deleteKnow = async (episodeId: string) => {
    if (!onRemoveKnowEvidence) return;
    setRemovingId(episodeId);
    setRemoveError(null);
    try {
      await onRemoveKnowEvidence(episodeId);
      if (selectedVisual) inspectNodeRef.current(selectedVisual.id);
    } catch (failure) {
      setRemoveError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setRemovingId(null);
    }
  };
  const loadCodeSource = async (filePath: string) => {
    if (!onReadCodeGraphSource) return;
    const requestId = ++codeSourceSelectionRef.current;
    setCodeSourceLoading(true);
    setCodeSourceError(null);
    try {
      const source = await onReadCodeGraphSource(filePath);
      if (requestId !== codeSourceSelectionRef.current) return;
      if (!source || source.properties.file !== filePath) {
        throw new Error('codegraph_source_identity_mismatch');
      }
      setCodeSource(source);
    } catch (failure) {
      if (requestId !== codeSourceSelectionRef.current) return;
      setCodeSource(null);
      setCodeSourceError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      if (requestId === codeSourceSelectionRef.current) setCodeSourceLoading(false);
    }
  };
  useEffect(() => {
    if (restoringSelection.current) { restoringSelection.current = false; return; }
    let cancelled = false;
    if (expandedCodeFeatureId && selectedCodeNode?.properties?.recordKind === 'file') {
      void onReadCodeGraphFiles?.([String(selectedCodeNode.properties.filePath)]).catch(error => {
        if (!cancelled) setCodeFileError(error instanceof Error ? error.message : String(error));
      });
      void loadCodeSource(String(selectedCodeNode.properties.filePath));
    }
    return () => { cancelled = true; };
  }, [selectedId, expandedCodeFeatureId, checkoutRevision, selectedCodeNode?.properties?.filePath]);
  useEffect(() => {
    if (expandedCodeFeatureId && (!layerVisibility?.codegraph || !selectedCodeFeatureIds?.includes(expandedCodeFeatureId))) {
      restoreViewport.current = navigation[0]?.viewport;
      setExpandedCodeFeatureId(null); setNavigation([]);
      setSelectedId(null); setSelectedEdgeId(null); setInspectorOpen(false); setControlsOpen(true);
    }
  }, [expandedCodeFeatureId, layerVisibility?.codegraph, selectedCodeFeatureIds]);
  const allNodes = displayProjection?.nodes.length ?? 0;
  const noVisibleLayers = authority === 'joined'
    && layerVisibility
    && !layerVisibility.thinkgraph
    && !layerVisibility.knowgraph
    && !layerVisibility.codegraph;
  const selectedEvidence = (selectedEdge?.properties || selectedProperties).evidence;
  const projectedEvidenceRecords = Array.isArray(selectedEvidence) ? selectedEvidence.filter((item): item is Record<string, any> =>
    item !== null && typeof item === 'object' && typeof item.id === 'string') : [];
  const evidenceRecords = exactEvidence && !selectedEdge && exactEvidence.authority === inspectedAuthority
    && exactEvidence.ownerId === selected?.id
    ? [projectedEvidenceRecords.find(item => item.id === exactEvidence.record.id) || exactEvidence.record,
        ...projectedEvidenceRecords.filter(item => item.id !== exactEvidence.record.id)]
    : projectedEvidenceRecords;
  const directThinks = inspectedAuthority === 'thinkgraph' && selected && !selectedEdge
    ? evidenceRecords
    : [];
  const thinks = directThinks.map((item, index) => ({ item, index }))
    .sort((left, right) => {
      const leftTime = graphEntryTime(left.item.ingestedAt)?.dateTime || '';
      const rightTime = graphEntryTime(right.item.ingestedAt)?.dateTime || '';
      return rightTime.localeCompare(leftTime) || left.index - right.index;
    })
    .map(({ item }) => item);
  const focusedThink = selectedThinkMemoryId
    ? thinks.find(item => item.id === selectedThinkMemoryId
      || item.metadata?.supersedes?.includes(selectedThinkMemoryId)) : null;
  const visibleThinks = (focusedThink ? [focusedThink] : thinks).slice(0, INSPECTOR_RECORD_LIMIT);
  useEffect(() => {
    if (activeReference?.kind === 'file') void loadCodeSource(activeReference.id);
    if (activeReference && panelBodyRef.current) panelBodyRef.current.scrollTop = 0;
  }, [activeReference]);
  const entryTitle = selected?.label || (selectedEdge ? selectedEdge.predicate : '');
  const showSelection = inspectorOpen || (!controlsOpen && Boolean(selectedId || selectedEdgeId));
  const providerNodeLabel = (id: string) => inspectedProjection?.nodes.find(node => node.id === id)?.label
    || activeProjection?.nodes.find(node=>node.id===id)?.label || id;
  const directKnowItems: KnowInspectorRecord[] = inspectedAuthority === 'knowgraph' && selected && !selectedEdge
    ? evidenceRecords.flatMap((item): KnowInspectorRecord[] => {
        const episodeId = knowEvidenceIdentity(item);
        if (!episodeId) return [];
        const observation = typeof item.observation === 'string'
          ? item.observation.trim()
          : '';
        const interpretation = typeof item.interpretation === 'string'
          ? item.interpretation.trim()
          : '';
        const citation = item.citation
          && typeof item.citation === 'object'
          && !Array.isArray(item.citation)
          ? item.citation as Record<string, unknown>
          : {};
        const direction = item.direction
          && typeof item.direction === 'object'
          && !Array.isArray(item.direction)
          ? item.direction as Record<string, unknown>
          : {};
        if (!observation || !interpretation || !Object.keys(citation).length) return [];
        const properties = item.properties
          && typeof item.properties === 'object'
          && !Array.isArray(item.properties)
          ? item.properties as Record<string, unknown>
          : {};
        return [{
          episodeId,
          know: {
            title: String(item.title || properties.name || 'Know'),
            kind: 'Know',
            observation,
            interpretation,
            citation,
            researchOriginThinkId: item.researchOriginThinkId,
            researchRequestVersion: item.researchRequestVersion,
            ...(Array.isArray(item.mentions) ? { mentions: item.mentions } : {}),
            ...(Object.keys(direction).length ? { direction } : {}),
            observedAt: item.ingestedAt ?? properties.created_at,
            sourceDate: item.validFrom ?? properties.valid_at,
          },
          episode: { ...properties, ...item },
        }];
      }).sort((left, right) => {
        const leftTime = graphEntryTime(left.know.observedAt)?.dateTime || '';
        const rightTime = graphEntryTime(right.know.observedAt)?.dateTime || '';
        return rightTime.localeCompare(leftTime) || left.episodeId.localeCompare(right.episodeId);
      })
    : [];
  const focusedKnowItem = selectedKnowEpisodeId
    ? directKnowItems.find(item => item.episodeId === selectedKnowEpisodeId)
    : null;
  const visibleKnowItems = (
    focusedKnowItem
      ? [focusedKnowItem, ...directKnowItems.filter(item => item !== focusedKnowItem)]
      : directKnowItems
  ).slice(0, INSPECTOR_RECORD_LIMIT);
  const turnCutoff = Number.isFinite(rangeEnd) ? rangeEnd : null;
  const shownThinks = turnCutoff === null ? visibleThinks : (
    focusedThink && graphEvidenceWasAvailable(focusedThink, turnCutoff) ? [focusedThink]
      : thinks.filter(item => graphEvidenceWasAvailable(item, turnCutoff))
  ).slice(0, INSPECTOR_RECORD_LIMIT);
  const currentKnowList = turnCutoff === null ? directKnowItems
    : directKnowItems.filter(item => graphEvidenceWasAvailable(item.know, turnCutoff));
  const shownKnowItems = turnCutoff === null ? visibleKnowItems : (
    focusedKnowItem && currentKnowList.includes(focusedKnowItem)
      ? [focusedKnowItem, ...currentKnowList.filter(item => item !== focusedKnowItem)] : currentKnowList
  ).slice(0, INSPECTOR_RECORD_LIMIT);
  const viewContextText = activeJoinedPresentation ? JSON.stringify({
    selectionId: codeSelectionId,
    map: displayedEntityMap(activeJoinedPresentation),
    openNode: inspectorOpen && selected && !selectedEdge ? {
      id: selected.id, name: selected.label, authority: inspectedAuthority,
      ...(inspectedAuthority === 'thinkgraph' ? { thinks: shownThinks.map(item => ({
        id: item.id, title: item.title, text: item.summary || item.content || '',
        ...(Array.isArray(item.mentions) ? { mentions: item.mentions } : {}),
      })) } : {}),
      ...(inspectedAuthority === 'knowgraph' ? { knows: shownKnowItems.map(item => ({
        id: item.episodeId, ...item.know,
      })) } : {}),
      ...(inspectedAuthority === 'codegraph' ? { filePath: selected.properties?.filePath,
        categories: selected.properties?.features, contributions: selected.properties?.contributions,
        ...(codeSource?.properties.file === selected.properties?.filePath ? { source: codeSource } : {}) } : {}),
    } : null,
  } satisfies GraphViewContext) : '';
  useEffect(() => {
    if (!viewContextText) return;
    const context: GraphViewContext = JSON.parse(viewContextText);
    const weights = graphRef.current?.nodeWeights() || {};
    context.map.entities = context.map.entities.map(entity => ({
      ...entity,
      ...(Number.isFinite(weights[entity.id]) ? { weight: weights[entity.id] } : {}),
    }));
    onViewContext?.(context);
  }, [onViewContext, viewContextText, displayProjection, settings.size]);
  const jev = selectedEdge?.properties?.jev
    && typeof selectedEdge.properties.jev === 'object'
    && !Array.isArray(selectedEdge.properties.jev)
    ? selectedEdge.properties.jev as Record<string, unknown>
    : null;
  const jevDistribution = jev?.distribution
    && typeof jev.distribution === 'object'
    ? Object.entries(jev.distribution as Record<string, unknown>)
      .filter((entry): entry is [string, number] => Number.isFinite(Number(entry[1])))
      .sort((left, right) => Number(right[1]) - Number(left[1]))
    : [];
  const jevWinner = jev ? String(jev.winner || selectedEdge?.predicate || '') : '';
  const naturalRelationship = jev && typeof jev.natural_relationship === 'string'
    ? jev.natural_relationship
    : '';
  const jevWinnerProbability = probabilityLabel(
    jevDistribution.find(([choice]) => choice === jevWinner)?.[1],
  );
  const availableNodeAuthorities = (['thinkgraph', 'knowgraph', 'codegraph'] as const)
    .filter(candidate => candidate === 'thinkgraph'
      ? directThinkAvailable
      : candidate === 'knowgraph' ? directKnowAvailable : Boolean(availableCodeNode));
  const visualNodeIdForProvider = (providerId: string) => inspectedAuthority === 'codegraph'
    ? authority === 'joined'
      ? activeJoinedPresentation?.visualNodeIdByCodeProviderMember?.get(providerId) || providerId
      : providerId
    : inspectedAuthority
    ? activeJoinedPresentation?.visualNodeIdByProviderMember.get(
      providerMemberKey(inspectedAuthority, providerId),
    ) || providerId
    : providerId;
  const layerSwatches = { ...codeSwatches, '--think-tone': solarpunkColors.think,
    '--know-tone': solarpunkColors.know } as CSSProperties;
  const displayed = graphMode === '3d' ? depthPresentation : workingView?.presentation ?? rangePresentation;
  const relationships = inspectorOpen && selectedNodeVariant && selectedVisual && !selectedCodeNode && !selectedAgent
    ? displayProjection?.edges.flatMap(link => {
      if (link.source !== selectedVisual.id && link.target !== selectedVisual.id) return [];
      if ((displayed.linkOpacity.get(link.id) ?? 1) <= 0) return [];
      const member = authority === 'joined' ? activeJoinedPresentation?.edgeVariants.get(link.id)
        : { authority, edge: link };
      if (!member || member.authority !== selectedNodeVariant.authority) return [];
      const { edge } = member;
      const outgoing = edge.source === selectedNodeVariant.node.id;
      if (!outgoing && edge.target !== selectedNodeVariant.node.id) return [];
      const peer = outgoing ? edge.target : edge.source;
      const visualId = outgoing ? link.target : link.source;
      if ((displayed.nodeOpacity.get(visualId) ?? 1) <= 0) return [];
      const jev = edge.properties?.jev as Record<string, unknown> | undefined;
      const description = [jev?.natural_relationship, edge.properties?.authoredRelationship,
        edge.properties?.fact, edge.properties?.summary, edge.properties?.reason]
        .find((text): text is string => typeof text === 'string' && Boolean(text.trim()));
      const direction = edge.directed === false ? 'Related' : outgoing ? 'Outgoing' : 'Incoming';
      return [{ id: link.id, peer, visualId, direction, label: providerNodeLabel(peer),
        predicate: edge.predicate, description }];
    }) || [] : [];
  return (
    <div data-testid={`knowledge-${authority}-surface`} className="knowledge-authority-graph" data-graph-mode={graphMode} data-layout={layout} data-style={style} data-physics-profile={physicsProfile} data-panel-open={controlsOpen || inspectorOpen} aria-busy={status === 'loading'}
      data-inspector-canvas="" style={wallControlStyle}
      onKeyDown={event => {
        if (event.key !== 'Escape') return;
        if (inspectorOpen || controlsOpen) {
          event.stopPropagation();
          closePanel();
        }
      }}>
      <GraphPaperBackground viewport={paperViewport} />
      <div className="knowledge-view-switch" role="group" aria-label="Graph view">
        <button type="button" aria-pressed={graphMode === '2d'} onClick={() => changeGraphMode('2d')}>2D</button>
        <button type="button" aria-pressed={graphMode === '3d'} onClick={() => changeGraphMode('3d')}>3D</button>
      </div>
      {navigation.length > 0 ? <nav aria-label="Graph navigation" className="graph-breadcrumb">
        <button type="button" onClick={() => returnToView()}>Back</button>
        <button type="button" onClick={() => returnToView(true)}>Project graph</button>
        <span>{expandedCodeFeatureId
          ? ` / ${codeFeatures?.find(feature => feature.id === expandedCodeFeatureId)?.label || 'Source'} / Code`
          : ` / ${entryTitle}`}</span>
      </nav> : null}
      <div className="knowledge-authority-canvas">
        <div ref={hostRef} className="knowledge-authority-network graph-canvas"
          data-renderer="engraphis-1.7.1"
          style={graphMode === '3d' ? { visibility: 'hidden' } : undefined}
          aria-hidden={graphMode === '3d' || undefined}
          tabIndex={graphMode === '2d' ? 0 : -1}
          role="region" aria-label="2D graph viewport" aria-keyshortcuts="Plus Minus Home"
          onWheelCapture={beginCameraGesture}
          onWheel={syncPaper}
          onPointerDown={beginCameraGesture}
          onPointerMove={event => { if (event.buttons) syncPaper(); }}
          onKeyDownCapture={beginCameraGesture}
          onKeyDown={event => {
            if (event.key === '+' || event.key === '=' || event.key === '-') {
              event.preventDefault();
              zoom(event.key === '-' ? '-' : '+');
            } else if (event.key === 'Home') {
              event.preventDefault();
              fitGraph();
            }
            syncPaper();
          }}
        />
        {depthScene ? <Suspense fallback={graphMode === '3d'
          ? <div className="knowledge-authority-empty" role="status">Loading 3D graph…</div> : null}>
          <KnowledgeGraphDepthView scene={depthScene} cameraRef={depthCamera} activityHomes={activityHomes} active={graphMode === '3d'}
            selectedId={highlightedId} selectedEdgeId={null} subjects={historicalSubjects}
            labels={settings.labels !== false} font={Number(settings.font) || 13}
            labelDensity={overviewLabelDensity}
            presentation={depthPresentation} activityPositions={depthPositions} range={graphMode === '3d' ? rangeControl : undefined}
            onNode={(id, details) => details ? inspectNodeRef.current(id) : setHoveredId(id || null)} onEdge={inspectEdge} onClear={clearGraphSelection} />
        </Suspense> : null}
        {graphMode === '3d' && showAgents && magnetic ? <MagneticGraphActivity key={magnetic.id} magnetic={magnetic}
          coordinating={magneticCoordinating} workers={workers}
          arrows={[...arrows.values()]} onSubject={openNodeInspector}
          selectedId={selectedId} foregroundIds={foregroundIds} getPositions={activityPositions}
          onHover={setHoveredId}
          onAgent={id => inspectNodeRef.current(id)}
          onMagnetic={() => inspectNodeRef.current(magnetic.id)}
          onDetails={id => inspectNodeRef.current(id)}
          onWorker={(id, task) => { inspectNodeRef.current(id); setSelectedTaskId(task.taskId); setMagneticTab('activity'); }} /> : null}
        {graphMode === '2d' ? <GraphNavigationControls
          onZoomIn={() => zoom('+')}
          onZoomOut={() => zoom('-')}
          onFit={fitGraph}
        /> : null}
        {graphMode === '2d' && rangeControl}
        {status === 'error' || renderError ? <div className="knowledge-authority-empty">Graph failed: {renderError || error}</div> : null}
        {!renderError && notices.length > 0 && (
          <details className="graph-provider-health" data-testid="knowledge-authority-warning"
            data-failed={notices.some(notice => notice.failed)}>
            <summary><span role="status">{notices.map(notice => notice.title).join(' · ')}</span></summary>
            {notices.map(notice => <p key={notice.title}>{notices.length > 1 && <strong>{notice.title} </strong>}{notice.detail}</p>)}
          </details>
        )}
        {status === 'ready' && allNodes === 0 ? <div className="knowledge-authority-empty">
          {noVisibleLayers
            ? 'No graph sources enabled.'
            : authority === 'codegraph' ? 'No CodeGraph data available.' : 'No knowledge yet.'}
        </div> : null}
      </div>
        <RightGlassDrawer
          isOpen={!!activeReference || controlsOpen || inspectorOpen}
          title={activeReference?.kind || (showSelection ? (selectedEdge ? '' : entryTitle) : 'Graph settings')}
          onClose={closePanel}
          onOpen={() => {
            const reopenInspector = Boolean(selectedId || selectedEdgeId);
            setControlsOpen(!reopenInspector);
            setInspectorOpen(reopenInspector);
          }}
          collapsedLabel={null}
          openAriaLabel={selectedId || selectedEdgeId ? 'Graph Inspector' : 'Open graph settings'}
          compact defaultWidth={300} minWidth={260} maxWidth={520} fillHeight
          storageKey={`liquidaity.drawer.${authority}.graph.width`}
          top={40} right={5} bottom={5} zIndex={6}
        >
          {activeReference && workProjectId ? <div ref={panelBodyRef} className="knowledge-authority-controls" role="region" aria-label="Referenced record">
            {activeReference.work && <AgentGraphWorkInspector projectId={workProjectId}
              focusedWork={activeReference.work} onTeamReport={openMissionReport} renderText={renderLinkedText} />}
            {!activeReference.work && ['entity', 'think', 'know', 'relationship', 'code'].includes(activeReference.kind)
              ? <p role={removeError ? 'alert' : 'status'}>{removeError || `Opening ${activeReference.kind} in its graph Inspector…`}</p> : null}
            {activeReference.kind === 'task' && agents && <TaskgraphInspector status={magneticStatus}
              cardTitlesByProfile={agents.cardTitlesByProfile} openTaskId={activeReference.id} renderText={renderLinkedText} />}
            {(activeReference.kind === 'mission' || activeReference.kind === 'report') && agents && savedMagnetic && <MagneticTaskHistory
              key={activeReference.id} view="reports" profile={savedMagnetic.profile} label={savedMagnetic.title}
              scope={{ projectId: workProjectId, cardId: savedMagnetic.cardId }} initialRootId={activeReference.id}
              cardTitlesByProfile={agents.cardTitlesByProfile} renderText={renderLinkedText} />}
            {activeReference.kind === 'file' && <><h4>{activeReference.title}</h4>
              {codeSourceLoading ? 'Opening source…' : codeSource?.properties.file === activeReference.id
                ? <pre>{codeSource.content}</pre> : codeSourceError || 'Source unavailable.'}</>}
            {activeReference.kind === 'forecast' && <ForecastReference key={activeReference.id} projectId={workProjectId} entry={activeReference} />}
            <details><summary>Technical details</summary><code>{activeReference.id}</code></details>
          </div> : !showSelection ? <div ref={panelBodyRef} className="knowledge-authority-controls" style={layerSwatches} tabIndex={-1}>
            {authority === 'joined' && layerVisibility && onLayerVisibilityChange
              ? <fieldset className="graph-layer-controls" aria-label="Graph layers">
                <legend>Layers</legend>
                <div className="graph-layer-legend">
                  {([
                    ['thinkgraph', 'Think'], ['knowgraph', 'Know'], ['codegraph', 'Code'],
                  ] as const).map(([layer, label]) => {
                    const codeStatus = layer === 'codegraph' && codeLayerStatus !== 'ready'
                      ? codeLayerStatus : undefined;
                    const shown = !codeStatus && layerVisibility[layer];
                    return (
                    <div key={layer} className="graph-layer-control">
                    <button
                      type="button"
                      role="switch"
                      aria-label={`${label} layer`}
                      aria-checked={shown}
                      disabled={codeStatus === 'loading'}
                      title={codeStatus === 'error' ? 'Retry loading Code' : codeStatus === 'idle' ? 'Load Code'
                        : codeStatus === 'loading' ? 'Loading Code…' : `Turn ${label} ${shown ? 'off' : 'on'}`}
                      data-layer={layer}
                      onClick={() => {
                        if (layer==='codegraph' && !shown) setConfigurationLayer('codegraph');
                        onLayerVisibilityChange(layer, !shown);
                      }}
                    >
                      <LayerSphere layer={layer} colors={solarpunkColors} />
                      <span>{label}</span>
                      {codeStatus ? <small className="graph-layer-state" data-state={codeStatus}>
                        <span className="sr-only">{codeStatus === 'loading' ? 'Loading…' : codeStatus === 'error' ? 'Retry' : 'Not loaded'}</span>
                        <span aria-hidden="true">{codeStatus === 'loading' ? '…' : codeStatus === 'error' ? '!' : '–'}</span>
                      </small> : <small>{layerCounts?.[layer] ?? 0}</small>}
                    </button>
                    <button
                      type="button"
                      className="graph-layer-settings"
                      data-layer={layer}
                      aria-label={`${label} settings`}
                      aria-expanded={configurationLayer === layer}
                      aria-controls={configurationLayer === layer ? layerSettingsId : undefined}
                      title={`${label} settings`}
                      onClick={() => {
                        setConfigurationLayer(current => current === layer ? null : layer);
                        if (configurationLayer !== layer && layer === 'codegraph'
                           && (codeLayerStatus === 'idle' || codeLayerStatus === 'error'))
                          void onLoadCodeCategories?.();
                      }}
                    >
                      <span aria-hidden="true">⚙</span>
                    </button>
                    </div>
                    );
                  })}
                </div>
                {graphMode === '3d' && agents && <label style={{display:'inline-flex',gap:6,alignItems:'center',marginRight:12}}>
                  <input type="checkbox" checked={showAgents} onChange={event=>{
                    setShowAgents(event.target.checked);
                    if(highlightedAgent)setHoveredId(null);
                  }}/> Agents
                </label>}
                {graphMode === '3d' && <label style={{display:'inline-flex',gap:6,alignItems:'center',marginRight:12}}>
                  <input type="checkbox" checked={showLearnedSkills}
                    onChange={event => setShowLearnedSkills(event.target.checked)} /> Learned skills
                </label>}
                {onResetLayerVisibility ? <button
                  type="button"
                  aria-label="Reset graph sources"
                  disabled={codeLayerStatus === 'loading'}
                  onClick={()=>{setShowAgents(true);setShowLearnedSkills(true);onResetLayerVisibility()}}
                >
                  Reset sources
                </button> : null}
              </fieldset>
              : null}
            {configurationLayer ? <section id={layerSettingsId}
              className="graph-layer-settings-panel"
              data-layer={configurationLayer}
              aria-label={`${configurationLayer === 'thinkgraph' ? 'Think' : configurationLayer === 'knowgraph' ? 'Know' : 'Code'} settings`}>
              <h4>{configurationLayer === 'thinkgraph' ? 'Think' : configurationLayer === 'knowgraph' ? 'Know' : 'Code'} settings</h4>
              {notices.filter(notice => !notice.layer || notice.layer === configurationLayer).map(notice =>
                <details key={notice.title} className="graph-layer-health" data-failed={notice.failed}>
                  <summary>{notice.title}</summary><small>{notice.detail}</small>
                </details>)}
              {configurationLayer === 'codegraph' ? <>
                <small className="graph-layer-scope" data-testid="codegraph-scope">
                  CodeGraph · {codeRefreshing ? 'updating' : codeLayerStatus === 'error' ? 'failed'
                    : codeLayerStatus !== 'ready' ? codeLayerStatus || 'idle'
                    : codeLayerFreshness === 'partial' ? 'partially indexed'
                    : codeLayerFreshness === 'unverified' ? 'freshness unverified' : codeLayerFreshness}
                </small>
                {codeIndex && <details className="graph-layer-health">
                  <summary>{codeIndex.paths.every(row => typeof row.indexed === 'boolean')
                    ? `${codeIndex.paths.filter(row => row.indexed).length} / ${codeIndex.paths.length} files indexed`
                    : 'Index coverage'}</summary>
                  <small>{codeIndex.paths.filter(row => row.state === 'current' && row.indexed !== false).length}
                    {' / '}{codeIndex.paths.length} files verified current</small>
                  <small>Coverage recorded · {codeIndex.recordedAt || codeIndex.generation}</small>
                  {codeIndex.paths.filter(row => row.state !== 'current' || row.indexed === false).map(row =>
                    <small key={row.path}>{row.path} · {row.indexed === false ? 'missing from index'
                      : row.state === 'unverified' ? 'metadata differs, content unverified'
                      : row.state === 'coverage_issue' ? row.status.replaceAll('_', ' ') : row.freshness.replaceAll('_', ' ')}</small>)}
                </details>}
                {projection?.projectId ? <CodeGraphChangeReview key={projection.projectId} projectId={projection.projectId} /> : null}
          {Boolean(codeFeatures?.length) && onToggleCodeGraphFeature ? (
            <details className="knowledge-authority-controls codegraph-categories" open>
              <summary>Code categories · {selectedCodeFeatureIds?.length || 0} / {codeFeatures?.length} selected</summary>
              {codeConnections ? <p role="status">{codeConnections}</p> : null}
              {[...new Set(codeFeatures?.map(feature => String(feature.properties?.category || 'Code features')))].sort()
                .map(category => <fieldset key={category} aria-label={category}>
                <legend>{category}</legend>
                {codeFeatures?.filter(feature => String(feature.properties?.category || 'Code features') === category).map(feature => (
                  <div key={feature.id} className="codegraph-category-row"><label>
                    <input type="checkbox" disabled={!layerVisibility?.codegraph} checked={selectedCodeFeatureIds?.includes(feature.id) || false}
                      onChange={() => onToggleCodeGraphFeature(feature.id)} />
                    {feature.label}
                    {Array.isArray(feature.properties?.backtests) &&
                      <small> · {new Set(feature.properties.backtests.map(run=>run.symbol)).size} tickers</small>}
                  </label></div>
                ))}
              </fieldset>)}
              <div className="knowledge-authority-actions">
                <button type="button" disabled={!layerVisibility?.codegraph} onClick={onClearCodeGraphFeature} aria-label="Clear category selection">None</button>
              </div>
            </details>
          ) : null}
              </> : style === 'solarpunk' ? <fieldset aria-label="Solarpunk colors">
                <legend>Solarpunk colors</legend>
                {([['Think nodes', 'think'], ['Know nodes', 'know'],
                  ['Think edges', 'thinkRelationship'], ['Know edges', 'knowRelationship']] as const)
                  .filter(([, key]) => configurationLayer === 'thinkgraph'
                    ? key === 'think' || key === 'thinkRelationship'
                    : key === 'know' || key === 'knowRelationship')
                  .map(([label, key]) => <label key={key}>
                    <span>{label}</span>
                    <input type="color" aria-label={label} value={solarpunkColors[key]}
                      onChange={event => {
                        const value = event.target.value;
                        if (!SOLARPUNK_HEX.test(value)) return;
                        const next = { ...solarpunkColors, [key]: value };
                        setSolarpunkColors(next);
                        savePresentation({ solarpunkColors: next });
                      }} />
                  </label>)}
              </fieldset> : <p>Layer colors are available with the shared Solarpunk style.</p>}
            </section> : null}
            {graphMode === '2d' && magnetic ? <button type="button"
              onClick={() => openNodeInspector(magnetic.id)}>Inspect Magnetic</button> : null}
            <h4>Shared graph presentation</h4>
            {workingView ? <label>2D working Entities<select value={workingEntityLimit} onChange={event => {
              const next = WORKING_ENTITY_LIMITS.find(limit => String(limit) === event.target.value);
              if (next === undefined) return;
              setWorkingEntityLimit(next);
              savePresentation({ workingEntityLimit: next });
            }}>
              {WORKING_ENTITY_LIMITS.map(limit => <option key={limit} value={limit}>{limit === 'all' ? 'All' : limit}</option>)}
            </select><output>{workingView.visible} of {workingView.eligible} eligible</output></label> : null}
{graphMode === '2d' && <label>Layout<select aria-label="Layout" value={layout}
              onChange={event => changeLayout(event.target.value as RendererLayout)}>
              <option value="compact">Compact clusters</option>
              <option value="original">Original force</option>
              <option value="communities">Community islands</option>
            </select></label>}
            {authority !== 'codegraph' ? <label>Physics profile<select aria-label="Physics profile" value={physicsProfile}
              onChange={event => { setPhysicsProfile(event.target.value as JevGraphPhysicsProfile); savePresentation({ physicsProfile: event.target.value }); }}>
              {JEV_GRAPH_PHYSICS_PROFILES.map(profile => <option key={profile} value={profile}>{JEV_GRAPH_PHYSICS_PROFILE_LABELS[profile]}</option>)}
            </select></label> : null}
            <label>Style<select aria-label="Style" value={style}
              onChange={event => { setStyle(event.target.value as PresentationStyle); savePresentation({ style: event.target.value }); }}>
              <option value="classic">Classic</option><option value="cyber">Cyberpunk</option>
              <option value="solarpunk">Solarpunk</option><option value="galaxy">Galaxy</option><option value="solar">Solar</option>
            </select></label>
            <label><input type="checkbox" checked={settings.labels === true}
              onChange={event => changeSettings({ labels: event.target.checked })} />Entity labels</label>
            {([
              [authority === 'codegraph' ? 'Node size' : 'Node max radius', 'size', 1, 12, 1], ['Text size', 'font', 6, 24, 1],
              ['Line width', 'linkw', 0.1, 2, 0.01], ['Label density', 'labelDensity', 1, 100, 1],
              ['Repel force', 'repel', 0, 400, 1], ['Link distance', 'link', 4, 80, 1],
              ['Center gravity', 'gravity', 0, 400, 1],
            ] as const).map(([label, key, min, max, step]) => {
              const offset = key === 'size' && authority !== 'codegraph' ? 2 : 0;
              const value = Number(settings[key] ?? (key === 'size' ? 5 : min)) + offset;
              return <label key={key}>
                <span>{label}</span><input aria-label={label} type="range" min={min + offset} max={max + offset} step={step}
                  value={value} onChange={event => changeSettings({ [key]: Number(event.target.value) - offset })} />
                <output>{value}</output>
              </label>;
            })}
            <button type="button" onClick={() => {
              if (graphMode === '3d') {
                setDepthSettings({}); savePresentation({ depthSettings: {} }); return;
              }
              const defaults = graphRef.current?.setPreset(layout) || {};
              changeSettings({ ...defaults, labels: true, linkw: Math.max(1, Number(defaults.linkw) || 1) } as Record<string, number | boolean>);
            }}>Reset to preset defaults</button>
          </div> : (selected || selectedEdge) ? <div ref={panelBodyRef} className="knowledge-authority-controls" style={layerSwatches} data-layer={inspectedAuthority} role="region" aria-label={`${entryTitle} details`}>
        {selectedAgent && agents ? <>
          <div className="magnetic-inspector-tabs" role="tablist" aria-label={`${selectedAgent.title} mission`}>
              {tabs.map((tab, index) => <button key={tab} type="button" role="tab"
                id={`${magneticTabsId}-${tab}`} aria-controls={`${magneticTabsId}-panel`}
                aria-selected={magneticTab === tab} tabIndex={magneticTab === tab ? 0 : -1}
                onClick={() => setMagneticTab(tab)} onKeyDown={event => {
                  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
                  event.preventDefault();
                  const next = tabs[(index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
                  setMagneticTab(next);
                  document.getElementById(`${magneticTabsId}-${next}`)?.focus();
                }}>
                {tab === 'activity' ? 'Tasks' : tab === 'reports' ? 'Reports' : tab === 'works' ? 'Works' : 'Missions'}
              </button>)}
            </div>
            <div id={`${magneticTabsId}-panel`} role="tabpanel" aria-labelledby={`${magneticTabsId}-${magneticTab}`}>
            {selectedAgent.id === magnetic?.id ? <MagneticTaskHistory key={selectedMissionId || (browsing ? rangeEnd : '')} profile={selectedAgent.profile} label={selectedAgent.title}
              cardTitlesByProfile={agents.cardTitlesByProfile}
              scope={projection?.projectId ? { projectId: projection.projectId, cardId: selectedAgent.cardId } : undefined}
              current={shownStatus} initialRootId={selectedMissionId} renderText={renderLinkedText} view={magneticTab === 'works' ? 'mission' : magneticTab}
              onInspectedRun={setInspectedRun} /> : <>
            {magneticTab === 'activity' && (selectedTasks.length
              ? <TaskgraphInspector status={{ ...shownStatus, run: assignmentRun && { ...assignmentRun, state: '',
                  tasks: selectedTasks.filter(task => !selectedTaskId || selectedTaskId === task.taskId) } }}
                  label={selectedAgent.title} cardTitlesByProfile={agents.cardTitlesByProfile}
                  view="activity" renderText={renderLinkedText} />
              : !selectedAgent.hasTaskHistory && <p>{shownStatus.error ? 'Task history unavailable.' : 'No assignment in this mission.'}</p>)}
            {magneticTab === 'works' && selectedTasks.map(task => {
              if (task.status !== 'done' || (!task.result && !task.summary && !task.reports?.length)) return null;
              const report = missionRoot?.dependencyIds.includes(task.taskId) &&
                (missionRoot.reports?.length || missionRoot.result) ? missionRoot : null;
              return <section key={task.taskId} className="magnetic-task-instructions">
                <h4>{task.title}</h4>
                {task.reports?.length ? task.reports.map(item => <div key={item.id}>{renderLinkedText(item.body)}</div>)
                  : <div>{renderLinkedText(task.result || task.summary || '')}</div>}
                {report && openMissionReport && <button type="button"
                  onClick={() => openMissionReport(report.taskId)}>Open Magnetic report</button>}
              </section>;
            })}
          {magneticTab === 'activity' && selectedAgent.hasTaskHistory && !selectedTaskId ? <MagneticTaskHistory key={`${selectedAgent.id}:${selectedMissionId}`}
            profile={selectedAgent.profile} label={selectedAgent.title} cardTitlesByProfile={agents.cardTitlesByProfile}
            scope={projection?.projectId ? { projectId: projection.projectId, cardId: selectedAgent.cardId } : undefined}
            initialRootId={selectedMissionId} renderText={renderLinkedText} /> : null}
          {projection?.projectId && magneticTab === 'works' ? <AgentGraphWorkInspector key={`${projection.projectId}:${selectedAgent.cardId}`}
            projectId={projection.projectId} cardId={selectedAgent.cardId} author={selectedAgent.title} subjectsByRun={subjectsByRun} onSubject={openNodeInspector} runs={workRuns} renderText={renderLinkedText} through={turnCutoff}
            resolveSubject={resolveWorkSubject} cardName={id => graphAgents.find(agent => agent.cardId === id)?.title}
            files={workFiles} readFile={onReadCodeGraphSource}
            onTeamReport={openMissionReport} /> : null}
          {magneticTab === 'works' && selectedContributions.length ? <details><summary>Contributed Entities and evidence</summary><ul>
            {selectedContributions.map(ref => <li key={`${ref.authority}:${ref.cardId}:${ref.subjectId}:${ref.recordId}`}>
              {ref.role && <span>{ref.role} · </span>}
              <button type="button" onClick={() => openNodeInspector(ref.subjectId)}>
                {displayProjection?.nodes.find(node => node.id === ref.subjectId)?.label || ref.subjectId}
              </button>{' '}
              <button type="button" onClick={() => { void openResearchReference(ref.authority, ref.recordId); }}>
                {ref.authority === 'thinkgraph' ? 'Open Think' : 'Open Know'}
              </button>
            </li>)}
          </ul></details> : null}
          </>}
          </div>
        </> : null}
        {authority === 'joined' && selected && availableNodeAuthorities.length > 0
          && (availableNodeAuthorities.length > 1 || visibleThinks.length > 0 || visibleKnowItems.length > 0 || availableCodeNode) ? (
          <div role="tablist" aria-label={`${selected.label} graph evidence`} className="graph-evidence-tabs">
            {availableNodeAuthorities.map(candidate => (
              <button
                key={candidate}
                type="button"
                role="tab"
                data-layer={candidate}
                aria-selected={candidate === inspectedAuthority}
                onClick={() => {
                  setSelectedAuthority(candidate);
                  setSelectedMemberKey(null);
                  setSelectedKnowEpisodeId(null);
                }}
              >
                <LayerSphere layer={candidate} colors={solarpunkColors} />
                {candidate === 'thinkgraph' ? 'Think' : candidate === 'knowgraph' ? 'Know' : 'Code'}
              </button>
            ))}
          </div>
        ) : null}
        {selectedNodeVariant && relationships.length > 0 ? (
          <details key={providerMemberKey(selectedNodeVariant.authority, selectedNodeVariant.node.id)}
            className="graph-linked-entities">
            <summary>Relationships · {relationships.length}</summary>
            <ul>{relationships.map(row => <li key={row.id}>
              <button type="button" onClick={() => {
                rememberNavigation();
                openNodeInspector(row.visualId);
                setSelectedAuthority(selectedNodeVariant.authority);
                setSelectedMemberKey(providerMemberKey(selectedNodeVariant.authority, row.peer));
              }}>{row.label}</button>
              <button type="button" className="graph-link-predicate" aria-label={`Inspect ${row.direction} ${row.predicate} · ${row.label}`}
                onClick={() => { rememberNavigation(); inspectEdge(row.id); }}>
                {row.direction} · {row.predicate}
              </button>
              {row.description ? <p>{row.description}</p> : null}
            </li>)}</ul>
          </details>
        ) : null}
        {selected ? <span className="graph-inspector-entity" tabIndex={-1} aria-hidden="true"
          data-testid={`${inspectedAuthority}-node-inspector`} data-provider-id={selected.id}>
          {selected.label}
        </span> : null}
        {inspectedAuthority === 'codegraph' && projection?.projectId ? <CodeGraphChangeReview
          key={projection.projectId} projectId={projection.projectId} selectedNode={selectedCodeNode || null} /> : null}
        {inspectedAuthority === 'codegraph' && selected && !selectedEdge ? <CodeGraphNodeDetails
          node={selected}
          source={codeSource}
          sourceLoading={codeSourceLoading}
          sourceError={codeSourceError}
          files={inspectedProjection?.nodes.filter(node => codeFeatureIncludes(selected,node))}
          onExpand={() => {
            rememberNavigation(); setExpandedCodeFeatureId(selected.id);
            setSelectedId(null); setSelectedEdgeId(null); setInspectorOpen(false);
          }}
          onLoadSource={onReadCodeGraphSource ? filePath => { void loadCodeSource(filePath); } : undefined}
          connectionLoading={codeFileLoading}
          connectionError={codeFileError}
          onLoadConnections={onReadCodeGraphFiles ? async () => {
            setCodeFileLoading(true);
            setCodeFileError(null);
            try { await onReadCodeGraphFiles([String(selected.properties?.filePath || '')]); }
            catch (failure) { setCodeFileError(failure instanceof Error ? failure.message : String(failure)); }
            finally { setCodeFileLoading(false); }
          } : undefined}
          connections={inspectedProjection?.edges.flatMap(edge => {
            if (!['CALLS', 'IMPORTS'].includes(edge.predicate)) return [];
            const direction = edge.target === selected.id ? 'incoming' as const
              : edge.source === selected.id ? 'outgoing' as const : null;
            const neighborId = direction === 'incoming' ? edge.source : edge.target;
            const file = inspectedProjection.nodes.find(node => node.id === neighborId);
            return direction && file?.properties?.recordKind === 'file'
              ? [{ filePath: String(file.properties.filePath), direction, kind: edge.predicate }] : [];
          })}
          onOpenFile={path => {
            const file = inspectedProjection?.nodes.find(node => node.properties?.recordKind === 'file'
              && node.properties?.filePath === path);
            if (file) openCodeFile(file);
          }}
        /> : null}
        {shownThinks.length ? <section className="graph-inspector-records" data-testid="knowledge-think-records">
          <h4>{turnCutoff !== null ? 'Thinks through range end' : shownThinks.length > 1 ? 'Recent Thinks' : 'Recent Think'}</h4>
          {shownThinks.map(item => <ThinkRecordCard
            key={item.id}
            item={item}
            projectId={projection?.projectId}
            heading="Think"
            onOpenResearchReference={(provider, id) => { void openResearchReference(provider, id); }}
            renderText={text => renderLinkedText(text, item.mentions)}
            removing={removingId === item.id}
            onRemove={inspectedAuthority === 'thinkgraph' && onRemoveEvidence
              ? () => { void deleteThink(item.id); }
              : undefined}
          />)}
        </section> : null}
        {inspectedAuthority === 'thinkgraph' && selected && !selectedEdge && !shownThinks.length
          ? <p>{turnCutoff === null ? 'No Think is attached yet.' : 'No loaded Think was available by the range end.'}</p>
          : null}
        {inspectedAuthority === 'thinkgraph' && selected && !selectedEdge
          && Array.isArray(selectedProperties.references) && selectedProperties.references.length > 0
          ? <section className="graph-inspector-records" aria-label="Mention references">
            <h4>Mentioned in</h4>
            {selectedProperties.references.map((reference: Record<string, string>) => {
              const target: CanonicalEntityFocusTarget = {
                  projectId: reference.projectId, directorySha256: canonicalEntityDirectory?.sha256 || '',
                  canonicalName: reference.canonicalName, view: 'thinkgraph',
                  members: [{ authority: 'thinkgraph', entityId: reference.engraphisEntityId }],
              };
              return mentionVisualId(target)
                ? <button type="button" key={reference.id} data-reference-memory-id={reference.engraphisMemoryId}
                  onClick={() => openMention(target)}>{reference.title}</button>
                : <p key={reference.id}>{reference.title}</p>;
            })}
          </section>
          : null}
        {shownKnowItems.length ? <section className="graph-inspector-records" data-testid="knowledge-know-records">
          <h4>{turnCutoff !== null ? 'Knows through range end' : shownKnowItems.length > 1 ? 'Current Knows' : 'Current Know'}</h4>
          {shownKnowItems.map((record, index) => <KnowGraphKnow
            key={record.episodeId}
            projectId={projection?.projectId}
            record={record}
            onOpenResearchReference={(provider, id) => { void openResearchReference(provider, id); }}
            heading={shownKnowItems.length > 1 ? `Know ${index + 1}` : 'Know'}
            renderText={text => renderLinkedText(text, record.know.mentions)}
            removing={removingId === record.episodeId}
            onRemove={onRemoveKnowEvidence
              ? () => { void deleteKnow(record.episodeId); }
              : undefined}
          />)}
        </section> : null}
        {inspectedAuthority === 'knowgraph' && selected && !selectedEdge && !shownKnowItems.length
          ? <p>{turnCutoff === null ? 'No Know is attached yet.' : 'No loaded Know was available by the range end.'}</p>
          : null}
        {inspectedAuthority === 'knowgraph' && selected && !selectedEdge
          ? <KnowSourceList records={currentKnowList} />
          : null}
        {!selectedAgent && selected && !selectedEdge && projection?.projectId && (workRuns.length || selectedNodeVariant || workFiles.length) ? <AgentGraphWorkInspector
          key={`${projection.projectId}:${selected.id}`} projectId={projection.projectId} subjectsByRun={subjectsByRun} onSubject={openNodeInspector} runs={workRuns} renderText={renderLinkedText} through={turnCutoff}
          showLearnedSkills={showLearnedSkills}
          subject={selectedNodeVariant && { authority: selectedNodeVariant.authority, id: selectedNodeVariant.node.id }}
          resolveSubject={resolveWorkSubject} cardName={id => graphAgents.find(agent => agent.cardId === id)?.title}
          files={workFiles} readFile={onReadCodeGraphSource}
          contributorAction={cardId => {
            const agent = graphAgents.find(card => card.cardId === cardId);
            return agent && (() => { changeGraphMode('3d'); openNodeInspector(agent.id); });
          }}
          onTeamReport={openMissionReport} /> : null}
        {selectedEdge && graphMode === '3d' && riverMembers.length > 1 && riverMembers.includes(selectedEdgeId || '') &&
          <section className="graph-inspector-records" aria-label="River relationships">
            <h4>River relationships</h4>
            <ul>{riverMembers.flatMap(id => {
              const relationship = displayProjection?.edges.find(edge => edge.id === id);
              if (!relationship || (rangePresentation.linkOpacity.get(id) ?? 1) <= 0) return [];
              const label = (nodeId: string) => displayProjection?.nodes.find(node => node.id === nodeId)?.label ?? nodeId;
              return [<li key={id}><button type="button" aria-pressed={id === selectedEdgeId} onClick={() => inspectEdge(id, riverMembers)}>
                {label(relationship.source)} → {relationship.predicate} → {label(relationship.target)}
              </button></li>];
            })}</ul>
          </section>}
        {selectedEdge ? <article data-testid={`${inspectedAuthority}-edge-inspector`} data-provider-id={selectedEdge.id}>
          <h4 tabIndex={-1}>{providerNodeLabel(selectedEdge.source)} → {selectedEdge.predicate} → {providerNodeLabel(selectedEdge.target)}</h4>
          {(['fact', 'summary', 'reason'] as const).map(key => typeof selectedEdge.properties?.[key] === 'string'
            && selectedEdge.properties[key] ? <p key={key}>{String(selectedEdge.properties[key])}</p> : null)}
          <button type="button" onClick={() => {
            const visualId = visualNodeIdForProvider(selectedEdge.source);
            inspectNodeRef.current(visualId);
            setSelectedAuthority(inspectedAuthority === 'codegraph' ? null : inspectedAuthority);
            setSelectedMemberKey(inspectedAuthority && inspectedAuthority !== 'codegraph'
              ? providerMemberKey(inspectedAuthority, selectedEdge.source)
              : null);
          }}>{providerNodeLabel(selectedEdge.source)}</button>
          <button type="button" onClick={() => {
            const visualId = visualNodeIdForProvider(selectedEdge.target);
            inspectNodeRef.current(visualId);
            setSelectedAuthority(inspectedAuthority === 'codegraph' ? null : inspectedAuthority);
            setSelectedMemberKey(inspectedAuthority && inspectedAuthority !== 'codegraph'
              ? providerMemberKey(inspectedAuthority, selectedEdge.target)
              : null);
          }}>{providerNodeLabel(selectedEdge.target)}</button>
        </article> : null}
        {selected && selectedVisual?.nodeImportance && !selectedAgent ? <dl className="graph-record-fields">
          <div><dt>Relationships</dt><dd>{selectedVisual.nodeImportance.relationships}</dd></div>
          <div><dt>Supporting records</dt><dd>{selectedVisual.nodeImportance.records}</dd></div>
          {typeof selectedVisual.properties?.attachedWordCount === 'number'
            ? <div><dt>Attached words</dt><dd>{selectedVisual.properties.attachedWordCount}</dd></div> : null}
        </dl> : null}
        {selectedEdge ? <dl className="graph-record-fields graph-edge-meaning">
          <div><dt>Direction</dt><dd>{providerNodeLabel(selectedEdge.source)} → {providerNodeLabel(selectedEdge.target)}</dd></div>
          {selectedCodeEdge && typeof selectedCodeEdge.properties?.relationship === 'string'
            ? <div><dt>Declared relationship</dt><dd>{selectedCodeEdge.properties.relationship}</dd></div> : null}
          {selectedCodeEdge && typeof selectedCodeEdge.properties?.evidence === 'string'
            ? <div><dt>Relationship source</dt><dd>{selectedCodeEdge.properties.evidence}</dd></div> : null}
          {jevWinner ? <div><dt>Jev winner</dt><dd>{jevWinner}</dd></div> : null}
          {jevWinnerProbability ? <div><dt>Descriptor probability</dt><dd>{jevWinnerProbability}</dd></div> : null}
          {jevWinner ? <>
            <div><dt>Extracted closeness</dt><dd>{probabilityLabel(selectedEdge.properties?.llm_closeness) || 'Unavailable'}</dd></div>
            <div><dt>Combined weight</dt><dd>{probabilityLabel(selectedEdge.properties?.combined_relationship_weight) || 'Unavailable'}</dd></div>
          </> : null}
          {naturalRelationship ? <div><dt>Natural extracted relationship</dt><dd>{naturalRelationship}</dd></div> : null}
        </dl> : null}
        {jevDistribution.length ? <details className="graph-jev-distribution" open>
          <summary>Jev relationship probabilities</summary>
          <dl>{jevDistribution.map(([choice, probability]) => {
            const probabilityText = probabilityLabel(probability) || '0.0%';
            return <div key={choice} data-winner={choice === jevWinner}>
              <dt>{choice}</dt><dd>
                <span className="graph-jev-probability-track" aria-hidden="true">
                  <span className="graph-jev-probability-fill" style={{ width: probabilityText }} />
                </span>
                <span>{probabilityText}</span>
              </dd>
            </div>;
          })}</dl>
        </details> : null}
        {onRemoveEmptyEntity && selected && !selectedEdge && !selectedAgent
          && (inspectedAuthority === 'thinkgraph' || inspectedAuthority === 'knowgraph')
          && !inspectedProjection?.edges.some(edge => edge.source === selected.id || edge.target === selected.id)
          ? confirmEntity === providerMemberKey(inspectedAuthority, selected.id)
            ? <div role="group" aria-label="Confirm Entity removal">
              <p>Remove {selected.label} from {inspectedAuthority === 'thinkgraph' ? 'ThinkGraph' : 'KnowGraph'}? Its evidence and relationships must be clear.</p>
              <button type="button" onClick={() => setConfirmEntity(null)}>Cancel</button>
              <button type="button" disabled={removingId !== null} onClick={async () => {
                setRemovingId(selected.id); setRemoveError(null);
                try { await onRemoveEmptyEntity(inspectedAuthority, selected.id); setConfirmEntity(null); }
                catch (failure) { setRemoveError(failure instanceof Error ? failure.message : String(failure)); }
                finally { setRemovingId(null); }
              }}>Remove Entity</button>
            </div>
            : <button type="button" onClick={() => setConfirmEntity(providerMemberKey(inspectedAuthority, selected.id))}>Remove empty Entity…</button>
          : null}
        {removeError ? <p role="alert">{removeError}</p> : null}
      </div> : null}
        </RightGlassDrawer>
    </div>
  );
}
