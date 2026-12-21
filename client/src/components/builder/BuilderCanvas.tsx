// Entity: Card Topology
// Relationship: This file renders and edits persisted Card positions and orange or blue connections while enforcing endpoint, direction, duplicate-edge, and saved-authority rules.
// Entity: Saved Cards
// Relationship: This file projects the saved deck into Card nodes, applies user mutations back to that deck, and preserves selection, activity, and viewport behavior.
// Entity: Agent Canvas
// Relationship: Translates Card and wire gestures on the canvas into saved deck changes and handles selection and camera focus.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import {
  ConnectionMode,
  Controls,
  ReactFlow,
  addEdge,
  applyEdgeChanges,
  applyNodeChanges,
  reconnectEdge,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
  type EdgeChange,
  type Node,
  type NodeChange,
  type OnNodeDrag,
  type OnReconnect,
  type ReactFlowInstance,
} from '@xyflow/react';

import '@xyflow/react/dist/style.css';
import type { QueueLeafData } from './nodes/QueueLeaf';

import type {
  AgentCardInstance,
  DeckDocument,
  DeckEdge,
  DeckEdgeType,
} from '../../types/agentgraph';
import { hasAgentOrchestratorAuthority, normalizeDeckEdgeType } from '../../features/agentbuilder/deck/deckPrimitives';
import {
  GRAPH_THEME,
  graphPillButtonStyle,
} from '../graph/graphVisualTokens';
import { buildPresentationLandingViewport } from '../../features/agentbuilder/core/agentBuilderViewportMath';
import { GraphPaperBackground } from '../graph/GraphCanvasChrome';
import {
  GRAPH_WORKSPACE,
  buildFocusedNodeSet,
  buildUndirectedNeighborMap,
  isEdgeConnectedToNode,
} from '../graph/graphWorkspaceContract';
import TurboFlowEdge from './edges/TurboFlowEdge';
import AgentCardNode from './nodes/AgentCardNode';
import MagenticBusNode from './nodes/MagenticBusNode';

const DEV_MODE = import.meta.env.DEV;
const PERSISTED_NODE_CHANGE_TYPES = new Set<NodeChange['type']>(['add', 'remove', 'replace']);
const PERSISTED_EDGE_CHANGE_TYPES = new Set<EdgeChange['type']>(['add', 'remove', 'replace']);

const nodeTypes = {
  agentCard: AgentCardNode,
  magenticBus: MagenticBusNode,
};
const edgeTypes = {
  turboFlow: TurboFlowEdge,
};

export type BuilderCanvasFocusRequest = {
  kind: 'deck' | 'card';
  cardId?: string | null;
  nonce: number;
};

export function fitBuilderCanvasView(
  reactFlowInstance: Pick<ReactFlowInstance, 'fitView'>,
): void {
  void reactFlowInstance.fitView({
    duration: GRAPH_THEME.nav.fitDurationMs,
    maxZoom: GRAPH_WORKSPACE.fitMaxZoom,
    padding: GRAPH_WORKSPACE.fitPadding,
  });
}

export function syncFlowNodesForRender(currentNodes: Node[], nextNodes: Node[]): Node[] {
  const currentNodeById = new Map(currentNodes.map((node) => [node.id, node] as const));

  return nextNodes.map((nextNode) => {
    const currentNode = currentNodeById.get(nextNode.id);
    if (!currentNode) return nextNode;
    return {
      ...currentNode,
      ...nextNode,
      // ReactFlow owns the pointer position for the duration of a drag. Deck,
      // selection, edge, and runtime-status refreshes may update presentation
      // data, but they must not snap the node back to its last saved position
      // before onNodeDragStop commits the exact final coordinates.
      position: currentNode.dragging ? currentNode.position : nextNode.position,
      data: nextNode.data,
      style: nextNode.style,
      selected: nextNode.selected,
    };
  });
}

export function syncFlowEdgesForRender(currentEdges: Edge[], nextEdges: Edge[]): Edge[] {
  const currentEdgeById = new Map(currentEdges.map((edge) => [edge.id, edge] as const));

  return nextEdges.map((nextEdge) => {
    const currentEdge = currentEdgeById.get(nextEdge.id);
    if (!currentEdge) return nextEdge;
    return {
      ...currentEdge,
      ...nextEdge,
      data: nextEdge.data,
      style: nextEdge.style,
      markerEnd: nextEdge.markerEnd,
      selected: nextEdge.selected,
      className: nextEdge.className,
    };
  });
}

export function toFlowNodes(
  document: DeckDocument,
  selectedCardId: string | null,
  hoveredCardId: string | null,
  inspectMode: boolean,
  activeCardIds: Set<string>,
  activeAgentCounts: Record<string, number> = {},
  queues?: Record<string, QueueLeafData>,
): Node[] {
  const bus = document.nodes.find((node) => node.runtime.kind === 'hermes' && node.runtime.mode === 'magentic_one');
  const neighborsByNode = buildUndirectedNeighborMap(
    document.nodes.map((node) => node.id),
    document.edges.map((edge) => ({ source: edge.source, target: edge.target })),
  );
  const hoveredRelatedNodeIds = buildFocusedNodeSet(hoveredCardId, neighborsByNode);
  return document.nodes.map((node) => {
    const isMagenticBus = node.runtime.kind === 'hermes' && node.runtime.mode === 'magentic_one';
    return {
      id: node.id,
      type: isMagenticBus ? 'magenticBus' : 'agentCard',
      position: node.position,
      draggable: !isMagenticBus,
      selectable: true,
      focusable: true,
      style: hoveredCardId
        ? {
            opacity:
              node.id === hoveredCardId || hoveredRelatedNodeIds.has(node.id) || node.id === selectedCardId
                ? 1
                : 0.44,
          }
        : undefined,
      data: {
        ...node,
        busX: bus?.position.x,
        isRuntimeActive: activeCardIds.has(node.id),
        activeAgentCount: activeAgentCounts[node.id] ?? 0,
        queueLeaf: queues?.[node.id],
        isInspecting: inspectMode && selectedCardId === node.id,
      },
      selected: node.id === selectedCardId,
    };
  });
}

type FlowEdgeData = {
  edgeType?: DeckEdgeType | null;
  enabled?: boolean;
  isActive?: boolean;
  isSelected?: boolean;
  isHoverConnected?: boolean;
  isLoopEdge?: boolean;
  isReturnEdge?: boolean;
};

const MAGNETIC_DIRECT_HANDLE = 'card-control';

// Older boards retain up to sixteen numbered bus handles. Only the drawn
// endpoint needs a current socket; saved membership is identified by Card IDs.
function legacyBusSocket(handle: string | null | undefined, endpoint: 'source' | 'target') {
  const match = /^stellar-([1-9]|1[0-6])$/.exec(handle ?? '');
  if (!match) return undefined;
  const index = Number(match[1]) - 1;
  const side = endpoint === 'target' && index % 12 >= 6 ? 'in' : 'out';
  return `bus-${side}-${index % 6 + 1}`;
}

export function buildDeckEdgeIdentityKey(
  edge: Pick<DeckEdge, 'source' | 'sourceHandle' | 'target' | 'targetHandle' | 'edgeType'>,
): string {
  const edgeType = normalizeDeckEdgeType(edge.edgeType);
  const endpoints = [String(edge.source || '').trim(), String(edge.target || '').trim()];
  return JSON.stringify([
    edgeType,
    ...(edgeType === 'magentic_option' ? endpoints.sort() : endpoints),
  ]);
}

/** Classify a user-drawn connection from Card identities and the Magnetic
 * node's one semantic direct-Card handle. Other Magnetic handles are blue
 * worker membership; an orchestrator's outbound direct connection is orange
 * flow. Orange authority is outbound and never implies reverse control. */
function resolveCanvasConnectionEdgeType(
  document: DeckDocument,
  connection: Pick<Connection, 'source' | 'sourceHandle' | 'target' | 'targetHandle'>,
): DeckEdgeType | null {
  if (!connection.source || !connection.target || connection.source === connection.target) {
    return null;
  }

  const nodeMap = new Map(document.nodes.map((node) => [node.id, node] as const));
  const sourceNode = nodeMap.get(connection.source);
  const targetNode = nodeMap.get(connection.target);
  if (!sourceNode || !targetNode) return null;

  const sourceIsBus = sourceNode.runtime.kind === 'hermes' && sourceNode.runtime.mode === 'magentic_one';
  const targetIsBus = targetNode.runtime.kind === 'hermes' && targetNode.runtime.mode === 'magentic_one';
  if (sourceIsBus && targetIsBus) return null;

  if (targetIsBus && connection.targetHandle === MAGNETIC_DIRECT_HANDLE) {
    return hasAgentOrchestratorAuthority(sourceNode) && targetNode.enabled !== false
      ? 'flow'
      : null;
  }

  if (sourceIsBus || targetIsBus) {
    return 'magentic_option';
  }

  const targetProfile = targetNode.runtime.kind === 'hermes' ? targetNode.runtime.profile.trim().toLowerCase() : '';
  if (!hasAgentOrchestratorAuthority(sourceNode)
    || targetNode.enabled === false
    || targetNode.runtime.kind !== 'hermes'
    || targetNode.runtime.mode === 'magentic_one'
    || !targetProfile
    || document.nodes.filter((card) => card.runtime.kind === 'hermes'
      && card.runtime.profile.trim().toLowerCase() === targetProfile).length !== 1
    || (sourceNode.runtime.kind === 'hermes'
      && sourceNode.runtime.profile.trim().toLowerCase() === targetNode.runtime.profile.trim().toLowerCase())) {
    return null;
  }
  return 'flow';
}

export function toFlowEdges(
  document: DeckDocument,
  selectedEdgeId: string | null,
  hoveredCardId: string | null,
  activeEdgeIds: Set<string>,
): Edge[] {
  const nodeById = new Map(document.nodes.map((node) => [node.id, node] as const));
  return document.edges.flatMap((edge) => {
    const isSelected = edge.id === selectedEdgeId;
    const isHoverConnected = isEdgeConnectedToNode(edge.source, edge.target, hoveredCardId);
    const isActive = edge.enabled !== false && activeEdgeIds.has(edge.id);
    const edgeType = normalizeDeckEdgeType(edge.edgeType);
    const sourceNode = nodeById.get(edge.source) as AgentCardInstance | undefined;
    const targetNode = nodeById.get(edge.target) as AgentCardInstance | undefined;
    if (!sourceNode || !targetNode) return [];
    const sourceCanOrchestrate = hasAgentOrchestratorAuthority(sourceNode);
    const targetCanOrchestrate = hasAgentOrchestratorAuthority(targetNode);
    const targetIsMagnetic = targetNode.runtime.kind === 'hermes'
      && targetNode.runtime.mode === 'magentic_one';
    const sourceSocket = edgeType === 'magentic_option' && sourceNode.runtime.mode === 'magentic_one'
      ? legacyBusSocket(edge.sourceHandle, 'source') : undefined;
    const targetSocket = edgeType === 'magentic_option' && targetIsMagnetic
      ? legacyBusSocket(edge.targetHandle, 'target') : undefined;
    return {
      id: edge.id,
      hidden: edgeType === 'flow' && (!sourceCanOrchestrate || edge.enabled === false),
      source: edge.source,
      sourceHandle: edgeType === 'flow' && sourceCanOrchestrate
        ? 'card-control' : sourceSocket ?? edge.sourceHandle ?? undefined,
      target: edge.target,
      targetHandle: edgeType === 'flow' && sourceCanOrchestrate
        ? (
            targetIsMagnetic
              ? MAGNETIC_DIRECT_HANDLE
              : targetCanOrchestrate && edge.targetHandle === 'card-control'
                ? 'card-control'
                : undefined
          )
        : targetSocket ?? edge.targetHandle ?? undefined,
      data: {
        edgeType,
        enabled: edge.enabled !== false,
        isActive,
        isSelected,
        isHoverConnected,
        isLoopEdge: false,
        isReturnEdge: false,
      } satisfies FlowEdgeData,
      type: 'turboFlow',
      animated: isActive,
      className: [
        isActive ? 'edge-active' : null,
        isSelected ? 'edge-selected' : null,
        edgeType === 'magentic_option'
          ? 'edge-magentic-option'
          : edgeType === 'invalid'
            ? 'edge-invalid'
            : 'edge-flow',
      ]
        .filter(Boolean)
        .join(' '),
      selected: isSelected,
      selectable: true,
      focusable: true,
      reconnectable: true,
      interactionWidth: 32,
      markerEnd: 'agent-edge-circle',
      style: {
        strokeWidth: isSelected ? 1.56 : isActive ? 1.5 : 1.36,
        opacity: hoveredCardId
          ? (isHoverConnected ? 0.58 : 0.24)
          : (isSelected ? 0.6 : 0.44),
      },
    } as Edge;
  });
}

export function shouldPersistNodeChanges(changes: NodeChange[]): boolean {
  return changes.some((change) => PERSISTED_NODE_CHANGE_TYPES.has(change.type)
    || (change.type === 'position' && change.position !== undefined && change.dragging !== true));
}

export function shouldPersistEdgeChanges(changes: EdgeChange[]): boolean {
  return changes.some((change) => PERSISTED_EDGE_CHANGE_TYPES.has(change.type));
}

export function reduceCanvasNodeChanges(
  changes: NodeChange[],
  currentNodes: Node[],
): { nextNodes: Node[]; nextNodesForPersistence: Node[] | null } {
  const nextNodes = applyNodeChanges(changes, currentNodes);
  return {
    nextNodes,
    nextNodesForPersistence: shouldPersistNodeChanges(changes) ? nextNodes : null,
  };
}

export function reduceCanvasEdgeChanges(
  changes: EdgeChange[],
  currentEdges: Edge[],
): { nextEdges: Edge[]; nextEdgesForPersistence: Edge[] | null } {
  const nextEdges = applyEdgeChanges(changes, currentEdges);
  return {
    nextEdges,
    nextEdgesForPersistence: shouldPersistEdgeChanges(changes) ? nextEdges : null,
  };
}

export function mergeFlowNodesIntoDeck(nextNodes: Node[], prevNodes: AgentCardInstance[]): AgentCardInstance[] {
  const nextNodeById = new Map(nextNodes.map((node) => [node.id, node] as const));
  const merged = prevNodes
    .filter((node) => nextNodeById.has(node.id))
    .map((node) => ({
      ...node,
      position: nextNodeById.get(node.id)?.position || node.position,
    }));

  nextNodes.forEach((node) => {
    if (merged.some((entry) => entry.id === node.id)) return;
    merged.push({
      ...(node.data as AgentCardInstance),
      position: node.position,
    });
  });

  return merged;
}

export function mergeFlowEdgesIntoDeck(nextEdges: Edge[], prevEdges: DeckEdge[]): DeckEdge[] {
  const nextEdgeById = new Map(nextEdges.map((edge) => [edge.id, edge] as const));
  const merged = prevEdges
    .filter((edge) => nextEdgeById.has(edge.id))
    .map((edge) => {
      const nextEdge = nextEdgeById.get(edge.id);
      if (!nextEdge) return edge;
      const keepLegacySocket = (endpoint: 'source' | 'target') => {
        const field = endpoint === 'source' ? 'sourceHandle' : 'targetHandle';
        const projected = legacyBusSocket(edge[field], endpoint);
        return normalizeDeckEdgeType(edge.edgeType) === 'magentic_option' && projected !== undefined
          && nextEdge[endpoint] === edge[endpoint] && nextEdge[field] === projected;
      };
      return {
        ...edge,
        source: nextEdge.source,
        sourceHandle: keepLegacySocket('source') || (nextEdge.source === edge.source && nextEdge.sourceHandle === 'card-control'
          && normalizeDeckEdgeType(edge.edgeType) === 'flow')
          ? edge.sourceHandle ?? null : nextEdge.sourceHandle ?? null,
        target: nextEdge.target,
        targetHandle: keepLegacySocket('target') ? edge.targetHandle : nextEdge.targetHandle ?? null,
        edgeType:
          ((nextEdge.data as FlowEdgeData | undefined)?.edgeType as DeckEdgeType | null | undefined) ??
          edge.edgeType ??
          'flow',
      };
    });

  nextEdges.forEach((edge) => {
    if (merged.some((entry) => entry.id === edge.id)) return;
    merged.push({
      id: edge.id,
      source: edge.source,
      sourceHandle: edge.sourceHandle ?? null,
      target: edge.target,
      targetHandle: edge.targetHandle ?? null,
      edgeType:
        ((edge.data as FlowEdgeData | undefined)?.edgeType as DeckEdgeType | null | undefined) ??
        'flow',
    });
  });

  return merged;
}

export function isPlainConnectionAllowedForDocument(
  document: DeckDocument,
  connection: Pick<Connection, 'source' | 'sourceHandle' | 'target' | 'targetHandle'>,
  currentEdges: Edge[],
  ignoreEdgeId?: string,
): boolean {
  if (!connection.source || !connection.target) return false;
  if (connection.source === connection.target) return false;
  const edgeType = resolveCanvasConnectionEdgeType(document, connection);
  if (!edgeType) return false;

  const nodeById = new Map(document.nodes.map((node) => [node.id, node] as const));
  const masterAssignment = (
    sourceId: string,
    targetId: string,
    type: DeckEdgeType,
  ): { workerId: string; masterId: string } | null | false => {
    const source = nodeById.get(sourceId);
    const target = nodeById.get(targetId);
    if (!source || !target) return false;
    if (type === 'flow') {
      if (!hasAgentOrchestratorAuthority(source)) return false;
      if (target.runtime.kind === 'hermes' && target.runtime.mode === 'magentic_one') return null;
      return { workerId: targetId, masterId: sourceId };
    }
    if (type !== 'magentic_option') return null;
    const sourceIsMagnetic = source.runtime.kind === 'hermes'
      && source.runtime.mode === 'magentic_one';
    const targetIsMagnetic = target.runtime.kind === 'hermes'
      && target.runtime.mode === 'magentic_one';
    if (sourceIsMagnetic === targetIsMagnetic) return false;
    const worker = sourceIsMagnetic ? target : source;
    if (worker.kind !== 'agent'
      || worker.runtime.kind !== 'hermes'
      || worker.runtime.mode !== 'delegate'
      || !worker.runtime.profile.trim()
      || worker.enabled === false) return false;
    return {
      workerId: sourceIsMagnetic ? targetId : sourceId,
      masterId: sourceIsMagnetic ? sourceId : targetId,
    };
  };
  const candidateMaster = masterAssignment(connection.source, connection.target, edgeType);
  if (candidateMaster === false) return false;
  if (candidateMaster && currentEdges.some((edge) => {
    if (edge.id === ignoreEdgeId || !edge.source || !edge.target) return false;
    if ((edge.data as FlowEdgeData | undefined)?.enabled === false) return false;
    const existingType = (
      (edge.data as { edgeType?: DeckEdgeType | null } | undefined)?.edgeType ?? 'flow'
    ) as DeckEdgeType;
    if (existingType !== edgeType) return false;
    const existingMaster = masterAssignment(edge.source, edge.target, existingType);
    return Boolean(
      existingMaster
      && existingMaster.workerId === candidateMaster.workerId
      && existingMaster.masterId !== candidateMaster.masterId,
    );
  })) return false;

  const nextEdgeKey = buildDeckEdgeIdentityKey({
    source: connection.source,
    sourceHandle: connection.sourceHandle ?? null,
    target: connection.target,
    targetHandle: connection.targetHandle ?? null,
    edgeType,
  });

  return !currentEdges.some((edge) => {
    if (edge.id === ignoreEdgeId) return false;
    if (!edge.source || !edge.target) return false;
    return (
      buildDeckEdgeIdentityKey({
        source: edge.source,
        sourceHandle: edge.sourceHandle ?? null,
        target: edge.target,
        targetHandle: edge.targetHandle ?? null,
        edgeType:
          ((edge.data as { edgeType?: DeckEdgeType | null } | undefined)?.edgeType as DeckEdgeType | null | undefined) ??
          'flow',
      }) === nextEdgeKey
    );
  });
}

export function buildDeckEdgeFromConnection(
  connection: Pick<Connection, 'source' | 'sourceHandle' | 'target' | 'targetHandle'>,
  edgeId: string,
  edgeType: DeckEdgeType,
): DeckEdge | null {
  if (!connection.source || !connection.target) return null;
  return {
    id: edgeId,
    source: connection.source,
    sourceHandle: connection.sourceHandle ?? null,
    target: connection.target,
    targetHandle: connection.targetHandle ?? null,
    edgeType,
  };
}

export default function BuilderCanvas({
  document,
  setDocument,
  onPersistGraphMutation,
  selectedCardId,
  selectedEdgeId,
  onSelectCard,
  onSelectEdge,
  onDeleteSelectedEdge,
  onDeleteSelectedCard,
  activeCardIds = [],
  activeAgentCounts = {},
  queues,
  activeEdgeIds = [],
  inspectMode = false,
  focusZone = null,
  presentationViewportKey,
}: {
  document: DeckDocument;
  setDocument: Dispatch<SetStateAction<DeckDocument>>;
  onPersistGraphMutation?: (reason: string, detail?: Record<string, unknown>) => void;
  selectedCardId: string | null;
  selectedEdgeId: string | null;
  onSelectCard: (cardId: string | null) => void;
  onSelectEdge: (edgeId: string | null) => void;
  onDeleteSelectedEdge?: () => void;
  onDeleteSelectedCard?: () => void;
  activeCardIds?: string[];
  activeAgentCounts?: Record<string, number>;
  queues?: Record<string, QueueLeafData>;
  activeEdgeIds?: string[];
  inspectMode?: boolean;
  // Camera focus zone from the left rail (camera-only): pan/zoom to fit the
  // agent/bus nodes. Never hides any node.
  focusZone?: { zone: 'agents'; nonce: number } | null;
  presentationViewportKey?: string;
}) {
  const activeCardIdSet = useMemo(() => new Set(activeCardIds), [activeCardIds]);
  const activeEdgeIdSet = useMemo(() => new Set(activeEdgeIds), [activeEdgeIds]);
  const [hoveredCardId, setHoveredCardId] = useState<string | null>(null);
  const [paperViewport, setPaperViewport] = useState({ x: 0, y: 0, zoom: 1 });
  const [reactFlowInstance, setReactFlowInstance] = useState<ReactFlowInstance | null>(null);
  const initialViewportAppliedRef = useRef(false);
  const flowNodes = useMemo(
    () =>
      toFlowNodes(
        document,
        selectedCardId,
        hoveredCardId,
        inspectMode,
        activeCardIdSet,
        activeAgentCounts,
        queues,
      ),
    [activeAgentCounts, activeCardIdSet, document, hoveredCardId, inspectMode, selectedCardId, queues],
  );
  const flowEdges = useMemo(
    () =>
      toFlowEdges(
        document,
        selectedEdgeId,
        hoveredCardId,
        activeEdgeIdSet,
      ),
    [activeEdgeIdSet, document, hoveredCardId, selectedEdgeId],
  );
  const [nodes, setNodes] = useNodesState(flowNodes);
  const [edges, setEdges] = useEdgesState(flowEdges);
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const latestDocumentRef = useRef(document);
  const latestFlowNodesRef = useRef(nodes);
  const latestFlowEdgesRef = useRef(edges);
  const selectedEdge = useMemo(
    () => document.edges.find((edge) => edge.id === selectedEdgeId) || null,
    [document.edges, selectedEdgeId],
  );

  useEffect(() => {
    latestDocumentRef.current = document;
  }, [document]);

  useEffect(() => {
    setNodes((current) => syncFlowNodesForRender(current, flowNodes));
  }, [flowNodes, setNodes]);

  useEffect(() => {
    setEdges((current) => syncFlowEdgesForRender(current, flowEdges));
  }, [flowEdges, setEdges]);

  useEffect(() => {
    latestFlowNodesRef.current = nodes;
  }, [nodes]);

  useEffect(() => {
    latestFlowEdgesRef.current = edges;
  }, [edges]);

  const restoreLanding = useCallback((fitCore = true) => {
    if (!reactFlowInstance) return;
    const landingViewport = buildPresentationLandingViewport(
      latestDocumentRef.current,
      canvasRef.current,
      GRAPH_WORKSPACE.landingBaselineZoom,
    );
    if (landingViewport) void reactFlowInstance.setViewport(landingViewport, { duration: 0 });
    else if (fitCore) fitBuilderCanvasView(reactFlowInstance);
  }, [reactFlowInstance]);

  const hasCards = flowNodes.length > 0;
  useEffect(() => {
    if (!reactFlowInstance || !hasCards) return;
    const frame = window.requestAnimationFrame(() => {
      restoreLanding(!initialViewportAppliedRef.current);
      initialViewportAppliedRef.current = true;
    });
    return () => window.cancelAnimationFrame(frame);
  }, [hasCards, presentationViewportKey, reactFlowInstance, restoreLanding]);

  useEffect(() => {
    if (focusZone) restoreLanding();
  }, [focusZone, restoreLanding]);

  const isPlainConnectionAllowed = (
    connection: Pick<Connection, 'source' | 'sourceHandle' | 'target' | 'targetHandle'>,
    currentEdges: Edge[],
    ignoreEdgeId?: string,
  ): boolean => isPlainConnectionAllowedForDocument(document, connection, currentEdges, ignoreEdgeId);

  const onNodesChange = (changes: NodeChange[]) => {
    const reduced = reduceCanvasNodeChanges(changes, latestFlowNodesRef.current);
    latestFlowNodesRef.current = reduced.nextNodes;
    setNodes(reduced.nextNodes);
    if (!reduced.nextNodesForPersistence) {
      if (DEV_MODE && changes.every((change) => change.type === 'select')) {
        console.debug('[builder] ignored node selection-only canvas change', {
          changeTypes: changes.map((change) => change.type),
        });
      }
      return;
    }
    onPersistGraphMutation?.('canvas:nodes', {
      changeTypes: changes.map((change) => change.type),
    });
    setDocument((prev) => ({
      ...prev,
      version: prev.version + 1,
      nodes: mergeFlowNodesIntoDeck(reduced.nextNodesForPersistence as Node[], prev.nodes),
    }));
  };

  const onNodeDragStop: OnNodeDrag = (_event, draggedNode) => {
    const previous = latestDocumentRef.current.nodes.find((node) => node.id === draggedNode.id);
    if (
      previous &&
      previous.position.x === draggedNode.position.x &&
      previous.position.y === draggedNode.position.y
    ) {
      return;
    }
    const nextNodes = latestFlowNodesRef.current.map((node) =>
      node.id === draggedNode.id
        ? { ...node, position: { ...draggedNode.position } }
        : node,
    );
    latestFlowNodesRef.current = nextNodes;
    setNodes(nextNodes);
    onPersistGraphMutation?.('canvas:node-drag-stop', {
      cardId: draggedNode.id,
      x: draggedNode.position.x,
      y: draggedNode.position.y,
    });
    setDocument((prev) => ({
      ...prev,
      version: prev.version + 1,
      nodes: mergeFlowNodesIntoDeck(nextNodes, prev.nodes),
    }));
  };

  const onEdgesChange = (changes: EdgeChange[]) => {
    const reduced = reduceCanvasEdgeChanges(changes, latestFlowEdgesRef.current);
    latestFlowEdgesRef.current = reduced.nextEdges;
    setEdges(reduced.nextEdges);
    if (!reduced.nextEdgesForPersistence) {
      if (DEV_MODE && changes.every((change) => change.type === 'select')) {
        console.debug('[builder] ignored edge selection-only canvas change', {
          changeTypes: changes.map((change) => change.type),
        });
      }
      return;
    }
    onPersistGraphMutation?.('canvas:edges', {
      changeTypes: changes.map((change) => change.type),
    });
    setDocument((prev) => ({
      ...prev,
      version: prev.version + 1,
      edges: mergeFlowEdgesIntoDeck(reduced.nextEdgesForPersistence as Edge[], prev.edges),
    }));
  };
  const commitConnection = useCallback((connection: Connection) => {
    if (!connection.source || !connection.target) return;
    const edgeType = resolveCanvasConnectionEdgeType(document, connection);
    if (!edgeType) return;
    const edgeId = `edge_${Math.random().toString(36).slice(2, 10)}`;
    const nextDeckEdge = buildDeckEdgeFromConnection(connection, edgeId, edgeType);
    if (!nextDeckEdge) return;
    if (!isPlainConnectionAllowedForDocument(document, connection, latestFlowEdgesRef.current)) return;

    setEdges((current) => {
      if (!isPlainConnectionAllowed(connection, current)) return current;
      return addEdge(
        {
          ...connection,
          id: edgeId,
          data: {
            edgeType,
          } satisfies FlowEdgeData,
        },
        current,
      );
    });
    onPersistGraphMutation?.('canvas:connect', {
      source: connection.source,
      target: connection.target,
    });
    setDocument((prev) => {
      const nextEdgeKey = buildDeckEdgeIdentityKey(nextDeckEdge as DeckEdge);
      if (prev.edges.some((edge) => buildDeckEdgeIdentityKey(edge) === nextEdgeKey)) {
        return prev;
      }
      return {
        ...prev,
        version: prev.version + 1,
        edges: [...prev.edges, nextDeckEdge as DeckEdge],
      };
    });
  }, [document, onPersistGraphMutation, setDocument]);

  const onConnect = useCallback((connection: Connection) => {
    commitConnection(connection);
  }, [commitConnection]);

  const onReconnect: OnReconnect<Edge> = (oldEdge, newConnection) => {
    if (!newConnection.source || !newConnection.target) return;
    if (newConnection.source === newConnection.target) return;
    const nextEdgeType = resolveCanvasConnectionEdgeType(document, newConnection);
    if (!nextEdgeType) return;
    if (!isPlainConnectionAllowed(newConnection, latestFlowEdgesRef.current, oldEdge.id)) return;
    setEdges((current) => {
      if (!isPlainConnectionAllowed(newConnection, current, oldEdge.id)) return current;
      const reconnected = reconnectEdge(
        oldEdge,
        newConnection,
        current,
        { shouldReplaceId: false },
      );
      const next = reconnected.map((edge) =>
        edge.id === oldEdge.id
          ? {
              ...edge,
              data: {
                ...((edge.data as FlowEdgeData | undefined) || {}),
                edgeType: nextEdgeType,
              },
            }
          : edge,
      );
      return next;
    });
    onPersistGraphMutation?.('canvas:reconnect', {
      edgeId: oldEdge.id,
      source: newConnection.source,
      target: newConnection.target,
    });
    setDocument((prev) => {
      const reconnectedDeckEdge = buildDeckEdgeFromConnection(
        newConnection,
        oldEdge.id,
        nextEdgeType,
      );
      if (!reconnectedDeckEdge) return prev;
      const nextEdgeKey = buildDeckEdgeIdentityKey(reconnectedDeckEdge);
      if (
        prev.edges.some(
          (edge) => edge.id !== oldEdge.id && buildDeckEdgeIdentityKey(edge) === nextEdgeKey,
        )
      ) {
        return prev;
      }
      return {
        ...prev,
        version: prev.version + 1,
        edges: prev.edges.map((edge) =>
          edge.id === oldEdge.id
            ? {
                ...edge,
                source: reconnectedDeckEdge.source,
                sourceHandle: reconnectedDeckEdge.sourceHandle,
                target: reconnectedDeckEdge.target,
                targetHandle: reconnectedDeckEdge.targetHandle,
                edgeType: reconnectedDeckEdge.edgeType,
              }
            : edge,
        ),
      };
    });
    onSelectCard(null);
    onSelectEdge(oldEdge.id);
  };

  return (
    <div
      ref={canvasRef}
      className="builder-flow h-full w-full"
      style={{ position: 'relative', background: GRAPH_THEME.background.agentSurface }}
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.key === 'Backspace' || event.key === 'Delete') {
          const target = event.target as HTMLElement;
          if (target.closest('input, textarea, select, [contenteditable="true"]')) return;
          if (selectedEdgeId) {
            event.preventDefault();
            if (onDeleteSelectedEdge) {
              onDeleteSelectedEdge();
            } else {
              onPersistGraphMutation?.('canvas:delete-edge', { edgeId: selectedEdgeId });
              setDocument((prev) => ({
                ...prev,
                version: prev.version + 1,
                edges: prev.edges.filter((edge) => edge.id !== selectedEdgeId),
              }));
              onSelectEdge(null);
            }
            return;
          }
          if (selectedCardId && onDeleteSelectedCard) {
            event.preventDefault();
            onDeleteSelectedCard();
            return;
          }
        }
        if (event.key !== 'Escape') return;
        event.preventDefault();
        onSelectCard(null);
        onSelectEdge(null);
        setHoveredCardId(null);
      }}
    >
      <style>{`
        .builder-flow .react-flow__edge {
          cursor: pointer;
          transition: opacity 180ms cubic-bezier(0.22, 1, 0.36, 1);
        }
        .builder-flow .react-flow__edge:hover {
          opacity: 1;
        }
        .builder-flow .react-flow__edge.selected,
        .builder-flow .react-flow__edge.edge-selected {
          filter: none;
        }
        .builder-flow .react-flow__edge.edge-loop,
        .builder-flow .react-flow__edge.edge-return {
          filter: none;
        }
        .builder-flow .react-flow__node {
          transition: filter 180ms cubic-bezier(0.22, 1, 0.36, 1);
        }
        .builder-flow .react-flow__edge.edge-active .react-flow__edge-path {
          filter: drop-shadow(0 0 3px #22b8c7a8);
        }
        .builder-flow .react-flow__edge.edge-active.edge-flow .react-flow__edge-path {
          filter: drop-shadow(0 0 3px ${GRAPH_THEME.accent.solar});
        }
        @media (prefers-reduced-motion:reduce) {
          .builder-flow .react-flow__edge.animated .react-flow__edge-path { animation:none;stroke-dasharray:none }
        }
        .builder-flow .react-flow__node.selected {
          filter: drop-shadow(0 0 4px ${GRAPH_THEME.accent.primaryGlow});
        }
        .builder-flow .react-flow__handle {
          transition: box-shadow 140ms ease, border-color 140ms ease;
        }
        .builder-flow .react-flow__handle:hover,
        .builder-flow .react-flow__handle.connectionindicator {
          box-shadow:
            0 0 0 2px ${GRAPH_THEME.accent.primarySoft},
            0 0 0 5px ${GRAPH_THEME.accent.solarSoft};
        }
        .builder-flow .react-flow__connection-path {
          stroke: ${GRAPH_THEME.accent.primary};
          stroke-width: 2.35;
        }
        .builder-flow .react-flow__edge-interaction {
          cursor: pointer;
        }
        .builder-flow .react-flow__controls {
          background: ${GRAPH_THEME.controls.background};
          border: 1px solid ${GRAPH_THEME.controls.border};
          border-radius: 10px;
          box-shadow: ${GRAPH_THEME.controls.shadow};
          overflow: hidden;
        }
        .builder-flow .react-flow__controls-button {
          background: ${GRAPH_THEME.controls.background};
          border-bottom: 1px solid ${GRAPH_THEME.controls.border};
          color: ${GRAPH_THEME.controls.text};
        }
        .builder-flow .react-flow__controls-button:hover {
          background: ${GRAPH_THEME.controls.hoverBackground};
        }
        .builder-flow .react-flow__controls-button svg {
          fill: ${GRAPH_THEME.controls.text};
        }
        .builder-flow .react-flow__attribution {
          display: none;
        }
      `}</style>
      <svg width="0" height="0" style={{ position: 'absolute' }} aria-hidden>
        <defs>
          <marker
            id="agent-edge-circle"
            viewBox="-5 -5 10 10"
            refX="0"
            refY="0"
            markerUnits="strokeWidth"
            markerWidth="10"
            markerHeight="10"
            orient="auto"
          >
            <circle stroke={GRAPH_THEME.turboFlow.markerStroke} strokeOpacity="0.9" r="2" cx="0" cy="0" fill="none" />
          </marker>
          <marker
            id="agent-edge-circle-hot"
            viewBox="-5 -5 10 10"
            refX="0"
            refY="0"
            markerUnits="strokeWidth"
            markerWidth="10"
            markerHeight="10"
            orient="auto"
          >
            <circle stroke={GRAPH_THEME.turboFlow.markerHotStroke} strokeOpacity="0.92" r="2" cx="0" cy="0" fill="none" />
          </marker>
        </defs>
      </svg>
      {selectedEdge && onDeleteSelectedEdge ? (
        <div
          style={{
            position: 'absolute',
            left: 16,
            top: 16,
            zIndex: 20,
          }}
        >
          <button
            type="button"
            onClick={() => onDeleteSelectedEdge()}
            style={graphPillButtonStyle({
              border: `1px solid ${GRAPH_THEME.accent.workflow}`,
              color: GRAPH_THEME.surface.text,
            })}
          >
            Delete Link
          </button>
        </div>
      ) : null}
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        connectionMode={ConnectionMode.Loose}
        minZoom={GRAPH_THEME.nav.minZoom}
        maxZoom={GRAPH_THEME.nav.maxZoom}
        preventScrolling
        panOnDrag
        panOnScroll
        selectionOnDrag={false}
        connectOnClick={false}
        deleteKeyCode={null}
        isValidConnection={(connection) =>
          isPlainConnectionAllowed(
            {
              source: connection.source,
              target: connection.target,
              sourceHandle: connection.sourceHandle ?? null,
              targetHandle: connection.targetHandle ?? null,
            },
            edges,
          )
        }
        onInit={setReactFlowInstance}
        onMove={(_event, viewport) => setPaperViewport(viewport)}
        onNodesChange={onNodesChange}
        onNodeDragStop={onNodeDragStop}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        onReconnect={onReconnect}
        onNodeClick={(_, node) => {
          canvasRef.current?.focus();
          onSelectEdge(null);
          onSelectCard(node.id);
        }}
        onNodeMouseEnter={(_, node) => setHoveredCardId(node.id)}
        onNodeMouseLeave={(_, node) =>
          setHoveredCardId((current) => (current === node.id ? null : current))
        }
        onEdgeClick={(_, edge) => {
          canvasRef.current?.focus();
          onSelectCard(null);
          onSelectEdge(edge.id);
        }}
        onPaneClick={() => {
          canvasRef.current?.focus();
          onSelectCard(null);
          onSelectEdge(null);
          setHoveredCardId(null);
        }}
        defaultEdgeOptions={{
          type: 'turboFlow',
          selectable: true,
          focusable: true,
          reconnectable: true,
          interactionWidth: 32,
          markerEnd: 'agent-edge-circle',
        }}
      >
        <GraphPaperBackground viewport={paperViewport} />
        <Controls position="bottom-right" showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
