/**
 * Entity: Agent Builder
 * Relationship: This file composes the Project-scoped Agent Builder workspace and delegates each surface to its established state, transport, and persistence owner.
 * Entity: Projects
 * Relationship: Mounts a workspace per owned Project and connects its chat, terminals, editor and activity only to the verified agent installation.
 * Entity: Main Chat
 * Relationship: Binds Main, direct Hermes targets, draft text and reference navigation to the mounted Project.
 * Entity: Creative Canvas
 * Relationship: Retains Home during Book visits and exchanges exact chart selections with the Screener and publication context with Main.
 * Entity: Agent Input
 * Relationship: Maps Hermes approval and clarification requests plus their response callbacks into the Main conversation surface without creating another request owner.
 * Entity: Builder Card
 * Relationship: Mounts Builder's lower terminal using the connected Project's saved Builder identity.
 * Entity: Saved Cards
 * Relationship: Composes exact deck hydration, persistence, Card attachment/authoring/editing, pending-save departure guards, and explicit first-panel Card removal from the Project.
 * Entity: Card Topology
 * Relationship: This file owns the visible saved Card canvas composition, Card and edge selection, edge deletion, Hermes-sourced activity projection, and camera focus requests.
 * Entity: Card Terminals
 * Relationship: This file mounts the selected non-Main Card terminal in its CLI tab and keeps Builder's terminal separate from other Cards.
 * Entity: Magnetic Membership
 * Relationship: Supplies the saved blue roster to the mission Inspector and matches executing TaskGraph sessions to React Flow wires.
 * Entity: Project Knowledge Graph
 * Relationship: Mounts the shared graph, routes chat Entity focus and republishes the current display after its Project connection recovers.
 * Entity: CodeGraph
 * Relationship: This file passes category inventory, File connection reads, and explicit File opening into the shared graph workspace.
 * Entity: Building Modeling
 * Relationship: Mounts the existing NRGSIM workspace and its Inspector only through the explicit modeling workspace URL, without probing other Projects on open.
 * Entity: Trading
 * Relationship: Opens the saved Trading Card's application surface and saves its Inspector configuration through the existing Card editor owner.
 * Entity: WorldView
 * Relationship: Resolves the saved WorldView profile and mounts its surface and controls through the shared workspace and Inspector.
 * Entity: Hermes
 * Relationship: Supplies the saved Magnetic profile, Card and Project scope to the Hermes Controller Inspector recovery section.
 */

import React, {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { tradingForecastCard } from '../features/trading/tradingState';

import MainProjectChat from '../components/main/MainProjectChat';
import { ProjectReferences } from '../components/builder/ProjectReferences';
import {
  createCanonicalEntityMatcher,
  type CanonicalEntityFocusRequest,
  type CanonicalEntityFocusTarget,
} from '../components/builder/canonicalEntityLinks';
import {
  isCanonicalEntityDirectory,
  readCanonicalEntityProviderPointers,
} from '../components/knowledge/canonicalEntityDirectory';
import FrontendCrashBoundary from '../components/diagnostics/FrontendCrashBoundary';
import type { GodsEyeBridge } from '../components/worldsignal/GodsEyeSurface';
import WorldViewSurface from '../features/worldview/WorldViewSurface';
import AgentCanvasPane from '../features/agentbuilder/canvas/AgentCanvasPane';
import AgentBuilderRail from '../features/agentbuilder/core/AgentBuilderRail';
import AgentBuilderWorkspace from '../features/agentbuilder/core/AgentBuilderWorkspace';
import HomeCanvas from '../features/agentbuilder/home/HomeCanvas';
import useAgentBuilderWorkspaceLayout from '../features/agentbuilder/core/useAgentBuilderWorkspaceLayout';
import CompanionSurfaceHost from '../features/agentbuilder/core/CompanionSurfaceHost';
import KnowledgeGraphFramework from '../components/knowledge/KnowledgeGraphFramework';
import type { GraphViewContext } from '../components/knowledge/knowledgeGraphProjection';
import AgentTerminalPanel, { type BuilderTerminalConnection } from '../features/agentbuilder/console/AgentTerminalPanel';
import AgentTeamInspector, { type AgentTeamMember } from '../features/agentbuilder/console/AgentTeamInspector';
import useCodeForestActivity from '../features/agentbuilder/core/useCodeForestActivity';
import MainBuilderSplitPanel from '../features/agentbuilder/console/MainBuilderSplitPanel';
import useHermesMainChat from '../features/hermes/useHermesMainChat';
import { bindHermesWorkspace } from '../features/hermes/hermesHost';
import useHermesCardRuntime from '../features/hermes/useHermesCardRuntime';
import { useTaskgraphStatus } from '../features/agentbuilder/tasks/MagneticTasksTab';
import { applicationFetch } from '../lib/applicationApi';
import useAgentBuilderAutosave, {
  projectDeckForPersistence,
} from '../features/agentbuilder/state/useAgentBuilderAutosave';
import useAgentBuilderCardEditor from '../features/agentbuilder/state/useAgentBuilderCardEditor';
import useAgentBuilderDeck from '../features/agentbuilder/state/useAgentBuilderDeck';
import useAgentBuilderDeckLoad from '../features/agentbuilder/state/useAgentBuilderDeckLoad';
import useAgentBuilderProject from '../features/agentbuilder/state/useAgentBuilderProject';
import AgentBuilderProjectDrawer from '../features/agentbuilder/project/AgentBuilderProjectDrawer';
import { WorkspaceFilm } from '../components/graph/LiquidFilmSettings';
import type { MoonObservation } from '../components/graph/lunarBioluminescence';
import useAgentBuilderSelection from '../features/agentbuilder/state/useAgentBuilderSelection';
import useAgentBuilderKnowledgeGraphs from '../features/agentbuilder/state/useAgentBuilderKnowledgeGraphs';
import TradingUI from './tradingui';
import type { BookSelection } from '../features/trading/AnalystPicks';
import { AnalystResearch } from '../features/trading/AnalystResearch';
import TradingUiInspectorPanel from '../features/trading/TradingUiInspectorPanel';
import type { KnowledgeGraphAgents } from '../components/knowledge/MagneticGraphActivity';
import {
  GRAPH_THEME,
  graphDrawerButtonStyle,
  graphCompanionTabButtonStyle,
  graphCompanionTabGroupStyle,
  graphDrawerSectionStyle,
} from '../components/graph/graphVisualTokens';
import RightGlassDrawer from '../components/graph/RightGlassDrawer';
// Decomposed Agent Builder modules (2026-07-08): the page is composition only;
// deck primitives/new-project template/document logic and rail derivation live in the feature.
import {
  cloneDeckDocument,
  safeText,
  wiredBotTargets,
} from '../features/agentbuilder/deck/deckPrimitives';
import {
  BUILDER_CARD_ID,
  BUILDER_DECK_ID,
} from '../features/agentbuilder/deck/newProjectDeck';
import {
  buildProjectlessDeckDocument,
  buildQuickAddAssistCard,
  formatBuilderStatusMessage,
  readDeckDocument,
  resolveProjectDeckLoadResult,
} from '../features/agentbuilder/deck/deckDocument';
import {
  cardRailWorkspace, professionalIcon,
  isAnalystCard,
  isHedgerScreenerCard,
  deriveVisibleRailItems,
  isWorldViewCard,
  isQuantCard,
} from '../features/agentbuilder/rail/railVisibility';
import { WorldcyclerOrb } from '../features/agentbuilder/core/BuilderRailWorldView';
import type {
  AgentCardInstance,
  DeckEdge,
  DeckDocument,
} from '../types/agentgraph';

type SavedCardChoice = {
  cardId: string;
  cardRevisionId: string;
  title: string;
  subtitle: string | null;
  runtimeProfile: string;
};

const loadCardEditor = () => import('../components/CardEditor');
const CardEditor = lazy(async () => {
  const mod = await loadCardEditor();
  return { default: mod.CardEditor };
});
void loadCardEditor();

// Agent Builder page: left workspace rail, Main Chat, canvas, and one six-tab Card inspector.
// No external deps. Persists per-project to localStorage. Includes mini force-graph.

const C = {
  primary: 'var(--app-accent-primary, #4FA2AD)',
  bg: 'var(--app-surface-base, #10181d)',
  panel: 'var(--app-surface-panel, #151f26)',
  border: 'var(--app-edge, rgb(221 167 125 / .48))',
  text: 'var(--app-text, #F5F7FA)',
  neutral: 'var(--app-text-muted, #A7B0BA)',
  accent: 'var(--app-accent-secondary, #DDA77D)',
  warn: '#D98458',
};

class KnowledgeSurfaceErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <div
          data-testid="knowledge-surface-error"
          style={{
            height: '100%',
            width: '100%',
            padding: 16,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            background: GRAPH_THEME.background.knowledgeSurface,
          }}
        >
          <div
            style={graphDrawerSectionStyle({
              width: 'min(560px, 100%)',
              padding: 16,
              color: GRAPH_THEME.drawer.inputMuted,
              lineHeight: 1.5,
            })}
          >
            <div
              style={{
                color: GRAPH_THEME.drawer.inputText,
                fontWeight: 700,
                marginBottom: 6,
              }}
            >
              Knowledge graph unavailable
            </div>
            <div>
              {this.state.error.message || 'The Knowledge graph failed to load.'}
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

class CardEditorErrorBoundary extends React.Component<
  { cardTitle: string; children: React.ReactNode },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div
        role="alert"
        data-testid="card-editor-error"
        style={graphDrawerSectionStyle({
          padding: '12px 14px',
          color: 'rgba(255,162,162,0.95)',
        })}
      >
        {this.props.cardTitle} configuration could not be rendered: {this.state.error.message}
      </div>
    );
  }
}

const BUILDER_PROJECT_TABS = ['Plan'] as const;
const BUILDER_NODE_TABS = ['Prompt', 'Runtime', 'Skills', 'Tools'] as const;
const AGENT_EDITOR_DEFAULT_WIDTH = 344;

function hasTaskLedger(card: AgentCardInstance | null | undefined): boolean {
  return card?.id === 'card_magentic' || card?.id === 'card_team';
}

// The Graphs workspace presents independently visible Think, Know, and opt-in Code
// layers on one canvas; all three remain backed by their own provider authority.
const PROJECTS_API = '/api/projects';
const NrgsimWorkspace = lazy(() => import('../../../agent-products/nrgsim/client/src/components/energy/NrgsimWorkspace'));
const CodeForestSurface = lazy(() => import('../features/agentbuilder/core/CodeForestSurface'));

type WorkspaceView = 'chat' | 'canvas' | 'home' | 'knowledge' | 'trading' | 'quant'
  | 'analyst' | 'hedger' | 'designer' | 'worldview' | 'nrgsim' | 'codeforest';
type ChatDrafts = Map<string, { cardId: string; text: string }>;

export default function AgentBuilder({ embedded = false }: { embedded?: boolean } = {}): React.ReactElement {
  const [workspaceView, setWorkspaceView] = useState<WorkspaceView>(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('workspace') === 'home') return 'home';
    if (params.get('workspace') === 'knowledge') return 'knowledge';
    if (params.get('workspace') === 'quant') return 'quant';
    if (params.get('workspace') === 'analyst') return 'analyst';
    if (params.get('workspace') === 'hedger') return 'hedger';
    if (params.get('workspace') === 'designer') return 'designer';
    if (params.get('workspace') === 'trading') return 'trading';
    if (params.get('workspace') === 'worldview') return 'worldview';
    if (params.get('workspace') === 'nrgsim') return 'nrgsim';
    if (params.get('workspace') === 'codeforest') return 'codeforest';
    return params.get('projectId') ? 'canvas' : 'chat';
  });
  const project = useAgentBuilderProject({
    projectsApi: PROJECTS_API,
    workspaceView,
    openCanvasWorkspace: () => setWorkspaceView('canvas'),
  });
  const [drafts, setDrafts] = useState<ChatDrafts>(() => new Map());
  useEffect(() => {
    const owned = new Set(project.builderProjects.map(item => item.id));
    setDrafts(current => {
      if ([...current.keys()].every(id => owned.has(id))) return current;
      return new Map([...current].filter(([id]) => owned.has(id)));
    });
  }, [project.builderProjects]);

  // A Project owns the mounted deck, writer, editors and Hermes subscriptions.
  // Moving between views within that Project must keep all of them mounted.
  return <ProjectWorkspace key={project.canvasProjectId} project={project} embedded={embedded}
    workspaceView={workspaceView} setWorkspaceView={setWorkspaceView} drafts={drafts} setDrafts={setDrafts} />;
}

function ProjectWorkspace({ project, embedded, workspaceView, setWorkspaceView, drafts, setDrafts }: {
  project: ReturnType<typeof useAgentBuilderProject>;
  embedded: boolean;
  workspaceView: WorkspaceView;
  setWorkspaceView: React.Dispatch<React.SetStateAction<WorkspaceView>>;
  drafts: ChatDrafts;
  setDrafts: React.Dispatch<React.SetStateAction<ChatDrafts>>;
}): React.ReactElement {
  const BUILDER_DEV = import.meta.env.DEV;
  const largeSurface = 'chat' as const;
  // Left-rail camera focus: carries a requested pan/zoom-to-fit to BuilderCanvas;
  // bumping nonce re-triggers the camera fit without swapping node sets.
  const [canvasFocusZone, setCanvasFocusZone] = useState<
    { zone: 'agents'; nonce: number } | null
  >(null);
  const {
    activeProject,
    canvasProjectId,
    builderProjects,
    projectsError,
    setProjectsError,
    setActiveProjectWithUrl,
    refreshProjects,
  } = project;
  const publishGraphView = useCallback(async (body: string) => {
    const response = await applicationFetch('/api/thinkgraph/view-context', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body,
    });
    if (!response.ok) throw new Error('The displayed graph context could not be delivered.');
  }, []);
  const {
    chatMinWidth,
    toggleChat,
    chatPanelWidth,
    companionContentMinWidth,
    companionMinWidth,
    companionOverlayWidth,
    companionViewportWidth,
    companionVisibleWidth,
    handleSplitterPointerDown,
    onSplitterPointerEnter,
    onSplitterPointerLeave,
    splitterActive,
    workspaceShellRef,
  } = useAgentBuilderWorkspaceLayout({
    workspaceView,
  });
  const {
    deck,
    setDeckState,
    deckRevision,
    setDeckRevision,
    hermesBound,
    setHermesBound,
    deckLoadBusy,
    setDeckLoadBusy,
    deckSaveBusy,
    setDeckSaveBusy,
    deckStatusMessage,
    setDeckStatusMessage,
    deckLoadError,
    setDeckLoadError,
  } = useAgentBuilderDeck({
    createInitialDeck: buildProjectlessDeckDocument,
  });
  useLayoutEffect(() => bindHermesWorkspace(canvasProjectId, BUILDER_DECK_ID, hermesBound),
    [canvasProjectId, hermesBound]);
  const [stateLoaded, setStateLoaded] = useState(false);
  const [deletingCardId, setDeletingCardId] = useState<string | null>(null);
  const [deleteCardError, setDeleteCardError] = useState<string | null>(null);
  const [savedCardChooserOpen, setSavedCardChooserOpen] = useState(false);
  const [savedCardChoices, setSavedCardChoices] = useState<SavedCardChoice[]>([]);
  const [savedCardChooserBusy, setSavedCardChooserBusy] = useState(false);
  const [savedCardChooserError, setSavedCardChooserError] = useState<string | null>(null);
  const [transientNewCardIds, setTransientNewCardIds] = useState<Set<string>>(
    () => new Set(),
  );
  const canonicalDeckReady = Boolean(
    canvasProjectId
      && stateLoaded
      && !deckLoadBusy
      && !deckLoadError
      && deckRevision
      && deck.id === BUILDER_DECK_ID,
  );
  const runtimeIdentities = useMemo(() => canonicalDeckReady && hermesBound
    ? deck.nodes.flatMap((card) => (
        card.enabled !== false && card.runtime.kind === 'hermes'
          ? [{ cardId: card.id, profile: card.runtime.profile }]
          : []
      ))
    : [], [canonicalDeckReady, hermesBound, deck.nodes]);
  const cardRuntimeSnapshots = useHermesCardRuntime(runtimeIdentities);
  const activeCardIds = useMemo(() => Object.entries(cardRuntimeSnapshots)
    .filter(([, snapshot]) => snapshot.running)
    .map(([cardId]) => cardId), [cardRuntimeSnapshots]);
  const activeAgentCounts = useMemo(() => Object.fromEntries(
    Object.entries(cardRuntimeSnapshots).map(([cardId, snapshot]) => [
      cardId,
      snapshot.activeModelCount,
    ]),
  ), [cardRuntimeSnapshots]);
  const currentDeckRef = useRef(deck);
  useEffect(() => {
    currentDeckRef.current = deck;
  }, [deck]);
  const visibleRailItems = useMemo(
    () => ({ ...deriveVisibleRailItems({ deck }), showHedger: false }),
    [deck],
  );
  useEffect(() => {
    const visibility: Partial<Record<typeof workspaceView, boolean>> = {
      knowledge: visibleRailItems.showKnowledge,
      worldview: visibleRailItems.showWorldview,
      trading: visibleRailItems.showTrading,
      quant: visibleRailItems.showQuant,
      analyst: visibleRailItems.showAnalyst,
      hedger: visibleRailItems.showHedger,
      designer: visibleRailItems.showDesigner,
    };
    if (!canonicalDeckReady || visibility[workspaceView] !== false) return;
    setWorkspaceView('canvas');
    const params = new URLSearchParams(window.location.search);
    if (params.get('workspace') !== workspaceView) return;
    params.delete('workspace');
    const query = params.toString();
    window.history.replaceState({}, '', window.location.pathname + (query ? '?' + query : '') + window.location.hash);
  }, [canonicalDeckReady, visibleRailItems, workspaceView]);
  const {
    inspectorDrawerOpen,
    setInspectorDrawerOpen,
    selectedCardId,
    setSelectedCardId,
    selectedEdgeId,
    setSelectedEdgeId,
    setBuilderCanvasFocusRequest,
    tab,
    setTab,
    openDrawer,
    setOpenDrawer,
  } = useAgentBuilderSelection({
    deck,
  });
  const [tradingOptionsActive,setTradingOptionsActive]=useState(false);
  useEffect(() => {
    if (!canvasProjectId && projectsError) setOpenDrawer('navigation');
  }, [canvasProjectId, projectsError, setOpenDrawer]);
  const cardLeaveRef = useRef<(() => Promise<boolean>) | null>(null);
  const registerCardLeaveGuard = useCallback((guard: (() => Promise<boolean>) | null) => {
    cardLeaveRef.current = guard;
  }, []);
  const [worldViewInspectorHost, setWorldViewInspectorHost] = useState<HTMLDivElement | null>(null);
  const [worldViewInspectorOpen, setWorldViewInspectorOpen] = useState(false);
  const [modelingInspectorHost, setModelingInspectorHost] = useState<HTMLDivElement | null>(null);
  const [modelingInspectorOpen, setModelingInspectorOpen] = useState(true);
  const mainCardId = useMemo(
    () => deck.nodes.find((card) => (
      card.runtime.kind === 'hermes' && card.runtime.mode === 'main'
    ))?.id || null,
    [deck.nodes],
  );
  const builderCard = useMemo(
    () => deck.nodes.find((card) => (
      card.runtime.kind === 'hermes'
      && card.id === BUILDER_CARD_ID
    )) || null,
    [deck.nodes],
  );
  const [builderTerminal,setBuilderTerminal]=useState<BuilderTerminalConnection|null>(null);
  const [moonObservation, setMoonObservation] = useState<MoonObservation | null>(null);
  const onMooncyclerFrame = useCallback((observation: MoonObservation) => {
    setMoonObservation(observation);
  }, []);
  const builderProfile=hermesBound&&builderCard?.runtime.kind==='hermes'?builderCard.runtime.profile:'';
  const {liveWork:builderActivity,nativeGoal:builderGoal}=useCodeForestActivity(builderProfile,builderTerminal);
  const builderCodingActive=builderActivity.active>0||builderGoal?.goal.phase==='active';
  const defaultCodeForestWorkspace=String(import.meta.env.VITE_CODEFOREST_REPOSITORY_ROOT||'').replaceAll('\\','/');
  const [codeForestWorkspaceRoot,setCodeForestWorkspaceRoot]=useState(defaultCodeForestWorkspace);
  const [pendingBuilderWorkspaceRoot,setPendingBuilderWorkspaceRoot]=useState<string|null>(null);
  const mentionTargets = useMemo(() => {
    if (!hermesBound || !mainCardId) return [];
    const cardById = new Map(deck.nodes.map((card) => [card.id, card] as const));
    const targets = new Set<string>();
    for (const edge of deck.edges) {
      if (edge.enabled === false) continue;
      if (edge.edgeType === 'flow' && edge.source === mainCardId) targets.add(edge.target);
      if (edge.edgeType === 'magentic_option') {
        targets.add(edge.source);
        targets.add(edge.target);
      }
    }
    targets.delete(mainCardId);
    return [...targets].flatMap((cardId) => {
      const card = cardById.get(cardId);
      if (!card || card.enabled === false || card.runtime.kind !== 'hermes') return [];
      const title = safeText(card.title || card.id).trim();
      return title ? [{ cardId: card.id, title, address: title, icon: professionalIcon(card), profile: card.runtime.profile }] : [];
    });
  }, [deck.edges, deck.nodes, hermesBound, mainCardId]);
  const mainChatCard = hermesBound ? deck.nodes.find((card) => card.id === mainCardId) : undefined;
  const disconnected = !hermesBound && mainCardId ? 'This Project has no connected agent workspace.' : null;
  const draft = drafts.get(canvasProjectId);
  function updateDraft(edit: (text: string) => string) {
    if (!canvasProjectId || !mainCardId) return;
    setDrafts(current => {
      const entry = current.get(canvasProjectId);
      const value = edit(entry?.cardId === mainCardId ? entry.text : '');
      const next = new Map(current);
      if (value) next.set(canvasProjectId, { cardId: mainCardId, text: value });
      else next.delete(canvasProjectId);
      return next;
    });
  }
  const stageBuilderContext=useCallback((text:string)=>{
    if(!canvasProjectId||!mainCardId)return;
    setDrafts(current=>{
      const entry=current.get(canvasProjectId);
      const previous=entry?.cardId===mainCardId?entry.text:'';
      const next=new Map(current);
      next.set(canvasProjectId,{cardId:mainCardId,text:(previous.trim()?previous.trimEnd()+'\n\n':'')+'@Builder '+text});
      return next;
    });
  },[canvasProjectId,mainCardId,setDrafts]);
  const mainChat = useHermesMainChat(
    mainChatCard ? canvasProjectId : '',
    mainChatCard?.runtime.kind === 'hermes' ? mainChatCard.runtime.profile : '',
    mainChatCard?.title || 'Main',
    mentionTargets,
  );
  function changeCodeForestRepository(root:string){
    if(!root)return;
    if(mainChat.busy||builderCodingActive){setPendingBuilderWorkspaceRoot(root);return;}
    setCodeForestWorkspaceRoot(root);setPendingBuilderWorkspaceRoot(null);
  }
  useEffect(()=>{
    if(!pendingBuilderWorkspaceRoot||mainChat.busy||builderCodingActive)return;
    setCodeForestWorkspaceRoot(pendingBuilderWorkspaceRoot);
    setPendingBuilderWorkspaceRoot(null);
  },[pendingBuilderWorkspaceRoot,mainChat.busy,builderCodingActive]);
  const [worldViewBridge, setWorldViewBridge] = useState<GodsEyeBridge | null>(null);
  const worldViewCard = useMemo(
    () => {
      const owners = deck.nodes.filter((node) => isWorldViewCard(node));
      return owners.length === 1 ? owners[0] : null;
    },
    [deck.nodes],
  );
  const tradingCard = useMemo(
    () => deck.nodes.find((card) => card.id === 'card_trading_workbench') || null,
    [deck.nodes],
  );
  const forecastCard = tradingForecastCard(tradingCard);
  const quantCard = tradingForecastCard(deck.nodes.find(isQuantCard) || null);
  const analystCard = deck.nodes.find(card => card.enabled !== false && isAnalystCard(card)) || null;
  const hedgerCard = deck.nodes.find(card => card.enabled !== false && isHedgerScreenerCard(card));
  const designerCard = deck.nodes.find(node => node.enabled !== false && node.runtime?.kind === 'hermes'
    && node.runtime.profile === 'agent-gjt2ed');
  const conversationId = canvasProjectId;
  const knowledgeGraphs = useAgentBuilderKnowledgeGraphs({
    projectId: activeProject,
    deckId: BUILDER_DECK_ID,
    conversationId,
    homeVisible: workspaceView === 'home',
    worldView: workspaceView === 'worldview' && worldViewCard?.enabled !== false && worldViewCard && worldViewBridge
      ? { cardId: worldViewCard.id, bridge: worldViewBridge } : null,
  });
  const graphMapKeyRef = useRef('');
  const onGraphViewContext = useCallback((view: GraphViewContext) => {
    if (view.map.projectId !== canvasProjectId) return;
    const body = JSON.stringify({ projectId: view.map.projectId, map: view.map, openNode: view.openNode, selectionId: view.selectionId });
    const key = knowledgeGraphs.viewRevision + ':' + body;
    if (graphMapKeyRef.current === key) return;
    graphMapKeyRef.current = key;
    void publishGraphView(body).catch(() => {
      if (graphMapKeyRef.current === key) graphMapKeyRef.current = '';
    });
  }, [canvasProjectId, publishGraphView, knowledgeGraphs.viewRevision]);
  const canonicalEntityMatcher = useMemo(
    () => createCanonicalEntityMatcher({
      thinkgraph: knowledgeGraphs.projections.thinkgraph,
      knowgraph: knowledgeGraphs.projections.knowgraph,
    }, canonicalDeckReady ? deck.nodes.filter(card => card._cardRevisionId).map(card => ({ cardId: card.id, title: card.title })) : []),
    [knowledgeGraphs.projections.knowgraph, knowledgeGraphs.projections.thinkgraph, canonicalDeckReady, deck.nodes],
  );
  const entityFocusRequestIdentityRef = useRef(0);
  const [entityFocusRequest, setEntityFocusRequest] =
    useState<CanonicalEntityFocusRequest | null>(null);
  useEffect(() => {
    if (workspaceView !== 'knowledge') setEntityFocusRequest(null);
  }, [activeProject, workspaceView]);
  const handleCanonicalEntityFocus = useCallback((target: CanonicalEntityFocusTarget) => {
    if (!activeProject || target.projectId !== activeProject) return;
    entityFocusRequestIdentityRef.current += 1;
    setWorkspaceView('knowledge');
    setEntityFocusRequest({
      ...target,
      requestId: entityFocusRequestIdentityRef.current,
    });
  }, [activeProject]);
  const consumedEntityLink = useRef('');
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const authority = params.get('entityAuthority');
    const entityId = params.get('entityId');
    const directory = knowledgeGraphs.projections.thinkgraph.canonicalEntityDirectory;
    if (!activeProject || params.get('projectId') !== activeProject || !entityId
      || (authority !== 'thinkgraph' && authority !== 'knowgraph')
      || !isCanonicalEntityDirectory(directory) || directory.projectId !== activeProject) return;
    const key = JSON.stringify([activeProject, authority, entityId]);
    if (key === consumedEntityLink.current) return;
    const entry = directory.entities.find(entity => readCanonicalEntityProviderPointers(entity)
      ?.some(member => member.authority === authority && member.entityId === entityId));
    const members = entry && readCanonicalEntityProviderPointers(entry);
    if (!entry || !members?.length) return;
    consumedEntityLink.current = key;
    handleCanonicalEntityFocus({ projectId: activeProject, directorySha256: directory.sha256,
      canonicalName: entry.canonicalName, view: authority, members });
  }, [activeProject, handleCanonicalEntityFocus, knowledgeGraphs.projections.thinkgraph.canonicalEntityDirectory]);
  const handleKnowEvidenceFocus = useCallback((episodeId: string) => {
    const exactEpisodeId = episodeId.trim();
    const knowProjection = knowledgeGraphs.projections.knowgraph;
    const directory = knowledgeGraphs.projections.thinkgraph.canonicalEntityDirectory;
    if (!activeProject || !exactEpisodeId || !isCanonicalEntityDirectory(directory)) return;
    const entityNode = knowProjection.nodes.find((node) => {
      const evidence = Array.isArray(node.properties?.evidence)
        ? node.properties.evidence
        : [];
      return evidence.some((item) => (
        item && typeof item === 'object'
        && String((item as Record<string, unknown>).graphitiEpisodeId || '').trim()
          === exactEpisodeId
      ));
    });
    if (!entityNode) return;
    const directoryEntity = directory.entities.find((entity) => (
      readCanonicalEntityProviderPointers(entity)?.some((pointer) => (
        pointer.authority === 'knowgraph' && pointer.entityId === entityNode.id
      ))
    ));
    const members = directoryEntity
      ? readCanonicalEntityProviderPointers(directoryEntity)
      : null;
    if (!directoryEntity || !members?.length) return;
    handleCanonicalEntityFocus({
      projectId: activeProject,
      directorySha256: directory.sha256,
      canonicalName: directoryEntity.canonicalName,
      view: 'knowgraph',
      members,
      graphitiEpisodeId: exactEpisodeId,
    });
  }, [
    activeProject,
    handleCanonicalEntityFocus,
    knowledgeGraphs.projections.knowgraph,
    knowledgeGraphs.projections.thinkgraph.canonicalEntityDirectory,
  ]);

  // agent builder state
  const lastBuilderDeckWriteReasonRef = useRef<string | null>(null);
  const lastBuilderUiOnlyActionRef = useRef<string | null>(null);
  const lastBuilderDeckFingerprintRef = useRef<string | null>(null);
  const lastPersistedBoardFingerprintRef = useRef<string | null>(null);
  const lastPersistedBoardSnapshotRef = useRef<{
    nodes: AgentCardInstance[];
    edges: DeckEdge[];
  } | null>(null);
  const lastDeckPersistReasonRef = useRef<string | null>(null);

  const recordDeckWriteReason = useCallback(
    (reason: string) => {
      lastBuilderDeckWriteReasonRef.current = reason;
      lastDeckPersistReasonRef.current = reason;
      lastBuilderUiOnlyActionRef.current = null;
    },
    [],
  );

  const recordUiOnlyAction = useCallback(
    (action: string) => {
      if (!BUILDER_DEV) return;
      lastBuilderUiOnlyActionRef.current = action;
    },
    [BUILDER_DEV],
  );

  const snapshotDeckBoard = useCallback(
    (document: DeckDocument) => ({
      nodes: cloneDeckDocument(document.nodes),
      edges: cloneDeckDocument(document.edges),
    }),
    [],
  );

  const savedGraphBoard = canonicalDeckReady ? lastPersistedBoardSnapshotRef.current : null;
  const knowledgeGraphAgents = useMemo<KnowledgeGraphAgents | undefined>(() => {
    if (!savedGraphBoard) return undefined;
    const saved = savedGraphBoard.nodes.filter(card => card._cardRevisionId && card.runtime.kind === 'hermes');
    const buses = saved.filter(card => card.enabled !== false && card.runtime.mode === 'magentic_one');
    const magnetic = buses.length === 1 ? buses[0] : null;
    return {
      cards: saved.map(card => ({ cardId: card.id, title: card.title, profile: card.runtime.profile,
        hasTaskHistory: hermesBound && hasTaskLedger(card), icon: professionalIcon(card), color: card.stellarColorOverride,
        outputting: Boolean(cardRuntimeSnapshots[card.id]?.streamingSessionIds?.length), working: cardRuntimeSnapshots[card.id]?.running === true,
        executingSessions: cardRuntimeSnapshots[card.id]?.executingSessionIds,
        runtimeKnown: cardRuntimeSnapshots[card.id]?.available === true })),
      magneticCardId: magnetic?.id || null,
      blueWorkers: magnetic ? wiredBotTargets(savedGraphBoard, magnetic.id)
        .filter(worker => worker.edgeType === 'magentic_option' && worker.cardRevisionId).map(worker => worker.cardId) : [],
      cardTitlesByProfile: Object.fromEntries(saved.map(card => [card.runtime.profile, card.title])),
    };
  }, [savedGraphBoard, cardRuntimeSnapshots, hermesBound]);

  // Internal Kanban workers can be absent from the chat session list. Use the
  // Inspector's verified live attempts for the visible canvas and its saved wires.
  const bus = knowledgeGraphAgents?.cards.find(card=>card.cardId===knowledgeGraphAgents.magneticCardId);
  const canvasMission = useTaskgraphStatus(
    workspaceView==='canvas' && hermesBound && canvasProjectId && bus ? bus.profile : '', '',
    bus ? {projectId:canvasProjectId, cardId:bus.cardId} : undefined);
  const canvasActivity = useMemo(()=>{
    const cards = new Set(activeCardIds);
    const counts = {...activeAgentCounts};
    const wires: string[] = [];
    if (workspaceView==='canvas' && hermesBound && savedGraphBoard && knowledgeGraphAgents && bus
        && canvasMission.run && !canvasMission.error && !canvasMission.loading) {
      const assigned = new Set<string>();
      for (const card of knowledgeGraphAgents.cards) {
        const root = card.cardId===bus.cardId;
        if (!root && !knowledgeGraphAgents.blueWorkers.includes(card.cardId)) continue;
        const sessions = new Set(canvasMission.run.tasks.flatMap(task=>
          task.executing && task.assignee===card.profile && task.activitySessionId
          && (task.taskId===canvasMission.run?.rootTaskId)===root ? [task.activitySessionId] : []));
        if (!sessions.size) continue;
        cards.add(bus.cardId);
        cards.add(card.cardId);
        if (!root) assigned.add(card.cardId);
        for (const id of sessions) if (!card.executingSessions?.includes(id))
          counts[card.cardId]=(counts[card.cardId]??0)+1;
      }
      for (const edge of savedGraphBoard.edges) {
        if (edge.enabled===false || edge.edgeType!=='magentic_option') continue;
        if ((edge.source===bus.cardId && assigned.has(edge.target))
            || (edge.target===bus.cardId && assigned.has(edge.source))) wires.push(edge.id);
      }
    }
    return {cards:[...cards], counts, wires};
  },[workspaceView,hermesBound,savedGraphBoard,knowledgeGraphAgents,bus,canvasMission.run,
    canvasMission.loading,canvasMission.error,activeCardIds,activeAgentCounts]);

  const evaluateBoardIntegrityForSave = useCallback(
    (nextDeck: DeckDocument, reason: string) => {
      const lastPersisted = lastPersistedBoardSnapshotRef.current;
      if (!lastPersisted) {
        return {
          ok: true,
          removedNodeIds: [] as string[],
        };
      }
      const nextNodeIds = new Set(nextDeck.nodes.map((node) => node.id));
      const removedNodeIds = lastPersisted.nodes
        .map((node) => node.id)
        .filter((nodeId) => !nextNodeIds.has(nodeId));
      if (lastPersisted.nodes.length > 0 && nextDeck.nodes.length === 0) {
        return {
          ok: false,
          removedNodeIds,
          message:
            'Blocked saving an empty board because the previous saved deck still had nodes.',
        };
      }
      if (removedNodeIds.length > 1) {
        return {
          ok: false,
          removedNodeIds,
          message: `Blocked saving a partial board because ${removedNodeIds.length} nodes disappeared during ${reason}.`,
        };
      }
      return {
        ok: true,
        removedNodeIds,
      };
    },
    [],
  );

  const setDeck = useCallback<
    React.Dispatch<React.SetStateAction<DeckDocument>>
  >(
    (update) => {
      setDeckState((prev) => {
        const next =
          typeof update === 'function'
            ? (update as (prevState: DeckDocument) => DeckDocument)(prev)
            : update;
        if (BUILDER_DEV) {
          const prevFingerprint = JSON.stringify(prev);
          const nextFingerprint = JSON.stringify(next);
          if (prevFingerprint === nextFingerprint) {
            console.warn(
              '[builder] ignored deck write without persisted graph mutation',
              {
                reason: lastBuilderDeckWriteReasonRef.current || 'unknown',
              },
            );
          }
        }
        return next;
      });
    },
    [BUILDER_DEV],
  );
  const setDeckFromPersistence = useCallback<
    React.Dispatch<React.SetStateAction<DeckDocument>>
  >(
    (update) => {
      setDeck((current) => {
        const persisted = typeof update === 'function'
          ? (update as (previous: DeckDocument) => DeckDocument)(current)
          : update;
        if (transientNewCardIds.size === 0) return persisted;
        const nextNodeIds = new Set(persisted.nodes.map((node) => node.id));
        const transientNodes = current.nodes.filter((node) => (
          transientNewCardIds.has(node.id) && !nextNodeIds.has(node.id)
        ));
        const nextEdgeIds = new Set(persisted.edges.map((edge) => edge.id));
        const transientEdges = current.edges.filter((edge) => (
          (transientNewCardIds.has(edge.source) || transientNewCardIds.has(edge.target))
          && !nextEdgeIds.has(edge.id)
        ));
        return {
          ...persisted,
          version: Math.max(current.version, persisted.version),
          nodes: [...persisted.nodes, ...transientNodes],
          edges: [...persisted.edges, ...transientEdges],
        };
      });
    },
    [setDeck, transientNewCardIds],
  );
  useEffect(() => {
    setTransientNewCardIds(new Set());
  }, [canvasProjectId]);
  const {
    handleSaveDeck,
    flushProjectEdits,
    handleDeleteCard,
    persistenceFrozen,
    reloadCanonical,
    reloadToken,
  } = useAgentBuilderAutosave({
    builderDev: BUILDER_DEV,
    canvasProjectId,
    projectsApi: PROJECTS_API,
    builderDeckId: BUILDER_DECK_ID,
    deck,
    deckRevision,
    deckLoadBusy,
    deckLoadError,
    stateLoaded,
    transientCardIds: transientNewCardIds,
    lastPersistedBoardFingerprintRef,
    lastPersistedBoardSnapshotRef,
    lastDeckPersistReasonRef,
    evaluateBoardIntegrityForSave,
    snapshotDeckBoard,
    readDeckDocument,
    formatBuilderStatusMessage,
    setDeck: setDeckFromPersistence,
    setDeckRevision,
    setDeckSaveBusy,
    setDeckStatusMessage,
  });
  useAgentBuilderDeckLoad({
    canvasProjectId,
    projectsApi: PROJECTS_API,
    builderDeckId: BUILDER_DECK_ID,
    resolveProjectDeckLoadResult,
    formatBuilderStatusMessage,
    recordDeckWriteReason,
    snapshotDeckBoard,
    lastPersistedBoardFingerprintRef,
    lastPersistedBoardSnapshotRef,
    setDeck,
    setDeckRevision,
    setHermesBound,
    setDeckLoadBusy,
    setDeckLoadError,
    setStateLoaded,
    setDeckStatusMessage,
    reloadToken,
  });



  const showDeckBuilder = workspaceView === 'canvas';
  const prepareDeckForCardSave = useCallback(
    (document: DeckDocument, cardId: string) => projectDeckForPersistence(
      document,
      transientNewCardIds,
      new Set([cardId]),
    ),
    [transientNewCardIds],
  );
  const handleCardPersisted = useCallback((cardId: string) => {
    setTransientNewCardIds((current) => {
      if (!current.has(cardId)) return current;
      const next = new Set(current);
      next.delete(cardId);
      return next;
    });
  }, []);
  const {
    handleSaveCardConfiguration,
    handleSaveSelectedCardConfig,
    handleWorkspaceEnabledChange,
    handleRenameSelectedCard,
    selectedCard,
    selectedCardConfig,
  } = useAgentBuilderCardEditor({
    persistDeck: handleSaveDeck,
    deck,
    recordDeckWriteReason,
    selectedCardId,
    setDeck,
    prepareDeckForCardSave,
    onCardPersisted: handleCardPersisted,
  });
  const selectedWiredConnections = useMemo(() => {
    return selectedCard ? wiredBotTargets(deck, selectedCard.id) : [];
  }, [deck.edges, deck.nodes, selectedCard]);
  useEffect(() => { setDeleteCardError(null); }, [selectedCardId]);
  const deleteSelectedCard = async () => {
    if (!selectedCard || deletingCardId || deckSaveBusy || activeCardIds.includes(selectedCard.id)) return;
    const { id } = selectedCard;
    setDeletingCardId(id);
    setDeleteCardError(null);
    try {
      await handleDeleteCard(id);
      handleCardPersisted(id);
      setSelectedCardId(current => current === id ? null : current);
    } catch (error) {
      setDeleteCardError(error instanceof Error ? error.message : 'Card deletion failed.');
    } finally {
      setDeletingCardId(null);
    }
  };
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (workspaceView !== 'canvas' || event.defaultPrevented || !selectedCardId || selectedEdgeId
        || (event.key !== 'Backspace' && event.key !== 'Delete')
        || event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target;
      if (target instanceof HTMLElement && target.closest('input, textarea, select, [contenteditable="true"]')) return;
      event.preventDefault();
      void deleteSelectedCard();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  });
  const builderTabs = useMemo(() => {
    if (selectedCard) return [
      ...BUILDER_NODE_TABS,
      ...(selectedCard.runtime.kind === 'hermes'
        && !hasTaskLedger(selectedCard)
        && selectedCard.id !== mainCardId
        && selectedCard.id !== builderCard?.id
        ? ['CLI']
        : []),
    ];
    return [...BUILDER_PROJECT_TABS];
  }, [selectedCard, mainCardId, builderCard?.id]);
  const activeTabs = useMemo(() => {
    if (workspaceView === 'canvas') return builderTabs;
    return [];
  }, [builderTabs, workspaceView]);
  const deckPersistFingerprint = useMemo(
    () => (BUILDER_DEV ? JSON.stringify(deck) : ''),
    [BUILDER_DEV, deck],
  );

  useEffect(() => {
    if (!BUILDER_DEV) return;
    const previousFingerprint = lastBuilderDeckFingerprintRef.current;
    lastBuilderDeckFingerprintRef.current = deckPersistFingerprint;
    if (
      previousFingerprint === null ||
      previousFingerprint === deckPersistFingerprint
    )
      return;

    const writeReason = lastBuilderDeckWriteReasonRef.current;
    const uiOnlyAction = lastBuilderUiOnlyActionRef.current;
    if (!writeReason) {
      console.warn(
        '[builder] deck payload changed without an explicit write reason',
        {
          action: uiOnlyAction || 'unknown',
        },
      );
    } else if (uiOnlyAction) {
      console.warn('[builder] deck payload changed after a UI-only action', {
        action: uiOnlyAction,
        reason: writeReason,
      });
    }
    lastBuilderDeckWriteReasonRef.current = null;
    lastBuilderUiOnlyActionRef.current = null;
  }, [BUILDER_DEV, deckPersistFingerprint]);

  useEffect(() => {
    if (activeTabs.some((entry) => entry === tab)) return;
    setTab(activeTabs[0] || 'Plan');
  }, [activeTabs, tab]);

  useEffect(() => {
    if (workspaceView !== 'canvas') return;
    recordUiOnlyAction('tab-switch');
  }, [recordUiOnlyAction, tab, workspaceView]);

  useEffect(() => {
    if (workspaceView !== 'canvas') return;
    recordUiOnlyAction('drawer-toggle');
  }, [openDrawer, recordUiOnlyAction, workspaceView]);

  const handleOpenSavedCardChooser = useCallback(async () => {
    if (!canonicalDeckReady) {
      setDeckStatusMessage('Wait for the canvas to load.');
      return;
    }
    if (cardLeaveRef.current && !(await cardLeaveRef.current())) return;
    setSavedCardChooserOpen(true);
    setSavedCardChooserBusy(true);
    setSavedCardChooserError(null);
    try {
      const response = await applicationFetch(
        `${PROJECTS_API}/${canvasProjectId}/decks/${BUILDER_DECK_ID}/saved-cards`,
      );
      const payload = await response.json().catch(() => null);
      if (!response.ok || payload?.ok !== true || !Array.isArray(payload.cards)) {
        throw new Error(String(payload?.error || 'Saved Cards unavailable.'));
      }
      setSavedCardChoices(payload.cards as SavedCardChoice[]);
    } catch (error) {
      setSavedCardChoices([]);
      setSavedCardChooserError(
        error instanceof Error ? error.message : 'Saved Cards unavailable.',
      );
    } finally {
      setSavedCardChooserBusy(false);
    }
  }, [
    canonicalDeckReady,
    canvasProjectId,
    setDeckStatusMessage,
  ]);

  const handleAttachSavedCard = useCallback(async (choice: SavedCardChoice) => {
    if (!canvasProjectId || !deckRevision || savedCardChooserBusy) return;
    setSavedCardChooserBusy(true);
    setSavedCardChooserError(null);
    const rightMostX = currentDeckRef.current.nodes.reduce(
      (maximum, node) => Math.max(maximum, Number(node.position?.x || 0)),
      -220,
    );
    try {
      const response = await applicationFetch(
        `${PROJECTS_API}/${canvasProjectId}/decks/${BUILDER_DECK_ID}/memberships`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            cardId: choice.cardId,
            cardRevisionId: choice.cardRevisionId,
            expectedDeckRevision: deckRevision,
            position: { x: rightMostX + 320, y: 40 },
          }),
        },
      );
      const payload = await response.json().catch(() => null);
      if (!response.ok || payload?.ok !== true || !payload.deck) {
        throw new Error(String(payload?.error || 'Card attachment failed.'));
      }
      const loaded = readDeckDocument(payload.deck);
      const nextRevision = typeof payload?.meta?.deckRevision === 'string'
        ? payload.meta.deckRevision
        : null;
      if (!nextRevision) throw new Error('deck_revision_missing');
      recordDeckWriteReason('saved-card-attach');
      lastPersistedBoardFingerprintRef.current = JSON.stringify({
        nodes: loaded.nodes,
        edges: loaded.edges,
      });
      lastPersistedBoardSnapshotRef.current = snapshotDeckBoard(loaded);
      setDeckFromPersistence(loaded);
      setDeckRevision(nextRevision);
      setSavedCardChoices((current) => current.filter((card) => card.cardId !== choice.cardId));
      setSavedCardChooserOpen(false);
      setSelectedEdgeId(null);
      setSelectedCardId(choice.cardId);
      setBuilderCanvasFocusRequest((current) => ({
        kind: 'card',
        cardId: choice.cardId,
        nonce: (current?.nonce || 0) + 1,
      }));
      setDeckStatusMessage(`Added existing saved Card ${choice.title} to this Project.`);
    } catch (error) {
      setSavedCardChooserError(error instanceof Error ? error.message : 'Card attachment failed.');
    } finally {
      setSavedCardChooserBusy(false);
    }
  }, [
    canvasProjectId,
    deckRevision,
    lastPersistedBoardFingerprintRef,
    lastPersistedBoardSnapshotRef,
    recordDeckWriteReason,
    savedCardChooserBusy,
    setBuilderCanvasFocusRequest,
    setDeckFromPersistence,
    setDeckRevision,
    setDeckStatusMessage,
    setSelectedCardId,
    setSelectedEdgeId,
    snapshotDeckBoard,
  ]);

  const handleCreateNewAgent = useCallback(async () => {
    if (!canonicalDeckReady || savedCardChooserBusy) return;
    setSavedCardChooserBusy(true);
    setSavedCardChooserError(null);
    try {
      const response = await applicationFetch('/api/idd/card-editor');
      const dictionary = await response.json().catch(() => null);
      const binding = dictionary?.templates?.template_assist?.runtime;
      if (!response.ok || dictionary?.ok !== true
        || binding?.kind !== 'hermes' || binding?.mode !== 'delegate') {
        throw new Error('Template unavailable.');
      }
      const { nextNode } = buildQuickAddAssistCard(currentDeckRef.current, binding);
      recordDeckWriteReason('deck-quick-add');
      setTransientNewCardIds((current) => new Set(current).add(nextNode.id));
      setDeck((current) => ({
        ...current,
        version: current.version + 1,
        nodes: [...current.nodes, nextNode],
      }));
      setSavedCardChooserOpen(false);
      setSelectedEdgeId(null);
      setInspectorDrawerOpen(true);
      setSelectedCardId(nextNode.id);
      setBuilderCanvasFocusRequest((current) => ({
        kind: 'card',
        cardId: nextNode.id,
        nonce: (current?.nonce || 0) + 1,
      }));
      if (!BUILDER_NODE_TABS.some((entry) => entry === tab)) setTab('Prompt');
      setDeckStatusMessage(
        `Added ${nextNode.title}. Save the Card to establish its permanent Card/profile authority.`,
      );
    } catch (error) {
      setSavedCardChooserError(error instanceof Error ? error.message : 'Template unavailable.');
    } finally {
      setSavedCardChooserBusy(false);
    }
  }, [
    BUILDER_NODE_TABS,
    canonicalDeckReady,
    recordDeckWriteReason,
    savedCardChooserBusy,
    setBuilderCanvasFocusRequest,
    setDeck,
    setDeckStatusMessage,
    setInspectorDrawerOpen,
    setSelectedCardId,
    setSelectedEdgeId,
    tab,
  ]);

  const handleSelectCard = useCallback(
    async (cardId: string | null) => {
      if (cardLeaveRef.current && !(await cardLeaveRef.current())) return;
      recordUiOnlyAction('node-selection');
      setSelectedCardId(cardId);
      const selectedNode = cardId
        ? deck.nodes.find((node) => node.id === cardId) || null
        : null;
      // Canvas selection always opens the saved-card editor. Agent app surfaces
      // are opened from their connected rail icons.
      setInspectorDrawerOpen(Boolean(selectedNode));
      const isMagenticSelection = Boolean(
        selectedNode &&
          selectedNode.runtime.kind === 'hermes'
          && selectedNode.runtime.mode === 'magentic_one',
      );
      if (cardId) {
        setBuilderCanvasFocusRequest((current) => ({
          kind: isMagenticSelection ? 'deck' : 'card',
          cardId: isMagenticSelection ? null : cardId,
          nonce: (current?.nonce || 0) + 1,
        }));
        setSelectedEdgeId(null);
        setTab('Prompt');
      } else {
        setBuilderCanvasFocusRequest((current) => ({
          kind: 'deck',
          cardId: null,
          nonce: (current?.nonce || 0) + 1,
        }));
      }
    },
    [deck.nodes, recordUiOnlyAction, tab, mainCardId, builderCard?.id],
  );

  const handleSelectEdge = useCallback(
    async (edgeId: string | null) => {
      if (cardLeaveRef.current && !(await cardLeaveRef.current())) return;
      recordUiOnlyAction('edge-selection');
      setInspectorDrawerOpen(false);
      setBuilderCanvasFocusRequest((current) => ({
        kind: 'deck',
        cardId: null,
        nonce: (current?.nonce || 0) + 1,
      }));
      setSelectedEdgeId(edgeId);
      if (edgeId) {
        setSelectedCardId(null);
      }
    },
    [recordUiOnlyAction],
  );

  const handleDeleteSelectedEdge = useCallback(() => {
    if (!selectedEdgeId) return;
    recordDeckWriteReason('edge-delete');
    setDeck((currentDeck) => ({
      ...currentDeck,
      version: currentDeck.version + 1,
      edges: currentDeck.edges.filter((edge) => edge.id !== selectedEdgeId),
    }));
    setSelectedEdgeId(null);
  }, [recordDeckWriteReason, selectedEdgeId]);

  const renderAgentBuilderPanel = () => {
    if (!showDeckBuilder) {
      return (
        <div
          style={graphDrawerSectionStyle({
            padding: '16px',
            borderStyle: 'dashed',
            color: GRAPH_THEME.drawer.inputMuted,
          })}
        >
          Select a Project to open its Agent Builder configuration.
        </div>
      );
    }

    const renderEditorContent = () => {
      if (selectedCard && selectedCardConfig) {
        if (!hermesBound) return <div role="status">{disconnected ?? 'Connecting to the Project…'}</div>;
        if (
          tab === 'CLI'
          && selectedCard.runtime.kind === 'hermes'
          && !hasTaskLedger(selectedCard)
          && selectedCard.id !== mainCardId
          && selectedCard.id !== builderCard?.id
        ) {
          return <AgentTerminalPanel
            key={`${canvasProjectId}:${BUILDER_DECK_ID}:${selectedCard.id}:${selectedCard.runtime.profile}`}
            identity={{
              projectId: canvasProjectId,
              deckId: BUILDER_DECK_ID,
              cardId: selectedCard.id,
              profile: selectedCard.runtime.profile,
            }}
          />;
        }
        if (BUILDER_NODE_TABS.some((entry) => entry === tab)) {
          return (
            <>
              {deleteCardError && <div role="alert" style={{ color: '#D9A5A5', fontSize: 12 }}>{deleteCardError}</div>}
              <CardEditorErrorBoundary
                key={`card-editor-boundary:${selectedCard.id}`}
                cardTitle={String(selectedCard.title || 'Selected card')}
              >
                <Suspense
                  fallback={
                    <div
                      style={graphDrawerSectionStyle({
                        padding: '12px 14px',
                        borderRadius: 8,
                        color: GRAPH_THEME.drawer.inputMuted,
                      })}
                    >
                      Loading card configuration…
                    </div>
                  }
                >
                  {tab === 'Prompt' && visibleRailItems.showDesigner && selectedCard.id === designerCard?.id && <button type="button"
                    style={graphDrawerButtonStyle({})} onClick={showDesignerWorkspace}>Open Options</button>}
                  {tab === 'Prompt' && visibleRailItems.showAnalyst && selectedCard.id === analystCard?.id && <button type="button"
                    style={graphDrawerButtonStyle({})} onClick={() => void showAnalystWorkspace()}>Open Analyst</button>}
                  {tab === 'Prompt' && visibleRailItems.showHedger && selectedCard.id === hedgerCard?.id && <button type="button"
                    style={graphDrawerButtonStyle({})} onClick={()=>void showHedgerWorkspace()}>Open Hedger Screener</button>}
                  <CardEditor
                    key="deck-card-editor"
                    cardId={selectedCard.id}
                    projectId={canvasProjectId}
                    deckId={BUILDER_DECK_ID}
                    activeTab={tab}
                    cardName={selectedCard.title}
                    onChangeCardName={handleRenameSelectedCard}
                    localConfig={selectedCardConfig}
                    onSaveLocalConfig={handleSaveSelectedCardConfig}
                    onRegisterLeaveGuard={registerCardLeaveGuard}
                    workspaceEnabled={cardRailWorkspace(selectedCard) ? selectedCard.workspaceEnabled !== false : undefined}
                    onWorkspaceEnabledChange={handleWorkspaceEnabledChange}
                    wiredConnections={selectedWiredConnections}
                  />
                </Suspense>
              </CardEditorErrorBoundary>
            </>
          );
        }
      }

      if (tab === 'Plan') {
        return (
          <>
            <div
              style={graphDrawerSectionStyle({
                padding: '12px 14px',
                borderRadius: 8,
              })}
            >
              <div
                className="flex items-center gap-2"
              >
                <button
                  onClick={() => {
                    recordDeckWriteReason('save-board-now');
                    void handleSaveDeck(
                      projectDeckForPersistence(deck, transientNewCardIds),
                    ).catch(() => undefined);
                  }}
                  disabled={deckSaveBusy || !canonicalDeckReady}
                  style={graphDrawerButtonStyle({
                    opacity:
                      deckSaveBusy || !canonicalDeckReady
                        ? 0.58
                        : 1,
                    cursor:
                      deckSaveBusy || !canonicalDeckReady
                        ? 'not-allowed'
                        : 'pointer',
                  })}
                >
                  {deckSaveBusy ? 'Saving...' : 'Save Board Now'}
                </button>
              </div>
              {deckStatusMessage && (
                <div
                  className="text-xs"
                  style={{ marginTop: 8, color: GRAPH_THEME.drawer.inputMuted }}
                >
                  {deckStatusMessage}
                </div>
              )}
            </div>
          </>
        );
      }

      return null;
    };

    return <div className="space-y-3">{renderEditorContent()}</div>;
  };

  const inspectorDrawerRole = useMemo<'agent' | 'agent-team' | 'trading' | 'worldview' | 'nrgsim' | null>(() => {
    if (workspaceView === 'nrgsim') return 'nrgsim';
    if (workspaceView === 'canvas' && canonicalDeckReady && selectedCard) return 'agent';
    if (workspaceView === 'canvas' && canonicalDeckReady) return 'agent-team';
    if (workspaceView === 'worldview' && worldViewCard) return 'worldview';
    if (workspaceView === 'trading' && tradingCard && !tradingOptionsActive) return 'trading';
    return null;
  }, [canonicalDeckReady, selectedCard, tradingCard, tradingOptionsActive, worldViewCard, workspaceView]);
  useEffect(() => { if (tradingOptionsActive) setInspectorDrawerOpen(false); }, [setInspectorDrawerOpen, tradingOptionsActive]);
  const agentTeamMembers = useMemo<AgentTeamMember[]>(() => deck.nodes
    .filter(node => node.enabled !== false && node.runtime?.kind === 'hermes' && node.runtime?.profile)
    .map(node => {
      const snapshot = cardRuntimeSnapshots[node.id];
      return {
        cardId: node.id,
        title: safeText(node.title || node.id),
        profile: String(node.runtime.profile),
        icon: professionalIcon(node),
        runtime: {
          available: snapshot?.available === true,
          running: canvasActivity.cards.includes(node.id) || snapshot?.running === true,
        },
      };
    }),
    [deck.nodes, cardRuntimeSnapshots, canvasActivity]);
  const magneticRecoveryScope = useMemo(() => {
    const node = deck.nodes.find(candidate => candidate.enabled !== false
      && candidate.runtime?.kind === 'hermes' && candidate.runtime?.mode === 'magentic_one');
    return { profile: node?.runtime?.profile ? String(node.runtime.profile) : '', cardId: node?.id || '' };
  }, [deck.nodes]);
  const isInspectorDrawerVisible =
    inspectorDrawerRole === 'nrgsim'
      ? modelingInspectorOpen
      : inspectorDrawerRole === 'worldview'
        ? worldViewInspectorOpen
      : inspectorDrawerOpen && inspectorDrawerRole !== null;
  const inspectorDrawerDefaultWidth = AGENT_EDITOR_DEFAULT_WIDTH;
  const inspectorDrawerStorageKey = 'liquidaity.drawer.inspector.agent.v1.width';

  const closeInspectorDrawer = useCallback(async () => {
    if (cardLeaveRef.current && !(await cardLeaveRef.current())) return false;
    setInspectorDrawerOpen(false);
    setSelectedCardId(null);
    setSelectedEdgeId(null);
    setBuilderCanvasFocusRequest((current) => ({
      kind: 'deck',
      cardId: null,
      nonce: (current?.nonce || 0) + 1,
    }));
    return true;
  }, []);

  const hideInspectorDrawer = useCallback(async () => {
    if (cardLeaveRef.current && !(await cardLeaveRef.current())) return false;
    setInspectorDrawerOpen(false);
    return true;
  }, []);

  const getSurfaceShellStyle = useCallback(
    (compact: boolean, extra?: React.CSSProperties): React.CSSProperties => {
      return {
        height: '100%',
        minHeight: compact ? 320 : undefined,
        ...extra,
      };
    },
    [],
  );

  const renderChatSurface = (
    projectId: string,
    compact = false,
    surfaceRole: 'large' | 'companion' = compact ? 'companion' : 'large',
  ) => {
    const canChangeCapture = Boolean(hermesBound && mainCardId &&
      (workspaceView === 'chat' || workspaceView === 'canvas' && selectedCardId === mainCardId));
    const chat = (
      <div style={{ height: '100%', minHeight: 0 }}>
        <MainProjectChat
          messages={hermesBound ? mainChat.messages : []}
          mentionTargets={mentionTargets}
          onSend={(text, input) => {
            knowledgeGraphs.clearDeepthought();
            return mainChat.send(text, input);
          }}
          deepthought={knowledgeGraphs.deepthought}
          captureEnabled={mainChat.captureEnabled}
          onCaptureChange={canChangeCapture ? mainChat.changeCapture : undefined}
          savingCapture={mainChat.savingCapture}
          busy={mainChat.busy}
          historyLoading={!hermesBound || mainChat.historyLoading}
          error={disconnected ?? mainChat.error}
          voiceError={mainChat.voiceError}
          voicePhase={mainChat.voicePhase}
          onVoiceStart={mainChat.startVoice}
          onVoiceStop={mainChat.stopVoice}
          onStop={mainChat.stop}
          onResumeQueue={mainChat.queueHeld ? mainChat.resumeQueue : undefined}
          pendingRequest={hermesBound ? mainChat.pendingRequest : undefined}
          onApproval={mainChat.answerApproval}
          onClarify={mainChat.answerClarify}
          onRequestCancel={mainChat.cancelRequest}
          draft={draft?.cardId === mainCardId ? draft.text : ''}
          onDraftChange={value => updateDraft(() => value)}
          knowledgeProjectId={projectId}
          entityMatcher={canonicalEntityMatcher}
          onEntityFocus={handleCanonicalEntityFocus}
          onEvidenceFocus={handleKnowEvidenceFocus}
          colors={C}
        />
      </div>
    );
    const cardWorkSurface = () => (
      hermesBound && builderCard?.runtime.kind === 'hermes' && canvasProjectId ? (
        <div
          data-testid="under-chat-card-work-surface"
          data-card-id={builderCard.id}
          style={{ height: '100%', minHeight: 0 }}
        >
          <AgentTerminalPanel
            key={`${canvasProjectId}:${builderCard.id}:${builderCard.runtime.profile}`}
            onBuilderTerminal={setBuilderTerminal}
            identity={{
              projectId: canvasProjectId,
              deckId: BUILDER_DECK_ID,
              cardId: builderCard.id,
              profile: builderCard.runtime.profile,
            }}
          />
        </div>
      ) : null
    );
    return (
      <div
        data-testid={`${surfaceRole}-surface-chat`}
        style={getSurfaceShellStyle(compact)}
      >
        {compact ? (
          <div style={{ height: '100%' }}>{chat}</div>
        ) : (
          <MainBuilderSplitPanel
            storageKey={`liquidaity.main.agent-builder.split.v1:${projectId}`}
            chat={chat}
            terminal={cardWorkSurface()}
            workSurfaceLabel={builderCard?.title || 'Builder'}
          />
        )}
      </div>
    );
  };

  const renderCanvasSurface = (
    compact = false,
    surfaceRole: 'large' | 'companion' = compact ? 'companion' : 'large',
  ) => {
    const canvasPane = canonicalDeckReady ? (
      <AgentCanvasPane
        surfaceRole={surfaceRole}
        shellStyle={getSurfaceShellStyle(compact)}
        document={deck}
        setDocument={setDeck}
        onPersistGraphMutation={recordDeckWriteReason}
        activeCardIds={canvasActivity.cards}
        activeAgentCounts={canvasActivity.counts}
        activeEdgeIds={canvasActivity.wires}
        selectedCardId={selectedCardId}
        selectedEdgeId={selectedEdgeId}
        onSelectCard={handleSelectCard}
        onSelectEdge={handleSelectEdge}
        onDeleteSelectedEdge={handleDeleteSelectedEdge}
        onDeleteSelectedCard={() => { void deleteSelectedCard(); }}
        inspectMode={false}
        focusZone={canvasFocusZone}
        presentationViewportKey={canvasProjectId}
      />
    ) : persistenceFrozen ? (
      <div
        role="alert"
        data-testid="canonical-canvas-reload-required"
        style={graphDrawerSectionStyle({
          height: '100%',
          display: 'grid',
          placeItems: 'center',
          border: 0,
          borderRadius: 0,
          color: 'rgba(255,162,162,0.95)',
        })}
      >
        <div style={{ display: 'grid', justifyItems: 'center', gap: 12, maxWidth: 460 }}>
          <div style={{ textAlign: 'center' }}>
            {deckStatusMessage || 'The saved canvas must be reloaded before editing can continue.'}
          </div>
          <button
            type="button"
            data-testid="reload-canonical-canvas"
            onClick={reloadCanonical}
            disabled={deckSaveBusy}
            style={{
              border: `1px solid ${C.primary}`,
              borderRadius: 8,
              background: C.panel,
              color: C.text,
              padding: '8px 12px',
            }}
          >
            Reload saved canvas
          </button>
        </div>
      </div>
    ) : (
      <div
        role={deckLoadError ? 'alert' : 'status'}
        data-testid="canonical-canvas-load-state"
        style={graphDrawerSectionStyle({
          height: '100%',
          display: 'grid',
          placeItems: 'center',
          border: 0,
          borderRadius: 0,
          color: deckLoadError
            ? 'rgba(255,162,162,0.95)'
            : GRAPH_THEME.drawer.inputMuted,
        })}
      >
        {deckLoadError
          ? `Canvas unavailable: ${deckLoadError}`
          : 'Loading…'}
      </div>
    );
    return (
      <div
        data-testid="workspace-canvas-surface"
        style={{ position: 'relative', height: '100%', minHeight: 0, overflow: 'hidden' }}
      >
        <div style={{ position: 'absolute', inset: 0 }}>{canvasPane}</div>
      </div>
    );
  };

  const canvasSurface = renderCanvasSurface(false, 'large');

  const renderKnowledgeGraphSurface = ({
    minHeight = 280,
    surfaceRole = minHeight > 320 ? 'large' : 'companion',
  }: {
    minHeight?: number;
    surfaceRole?: 'large' | 'companion';
  }) => {
    return (
      <div style={getSurfaceShellStyle(minHeight <= 320)}>
        <KnowledgeSurfaceErrorBoundary>
          <KnowledgeGraphFramework
            minHeight={minHeight}
            surfaceRole={surfaceRole}
            agents={knowledgeGraphAgents}
            projections={knowledgeGraphs.projections}
            activityRevision={knowledgeGraphs.activityRevision}
            messageTimeline={mainChat.messageTimeline}
            onRemoveThinkGraphEvidence={knowledgeGraphs.removeThinkGraphEvidence}
            onRemoveKnowGraphEvidence={knowledgeGraphs.removeKnowGraphEvidence}
            onRemoveEmptyEntity={knowledgeGraphs.removeEmptyEntity}
            errors={knowledgeGraphs.errors}
            statuses={knowledgeGraphs.statuses}
            entityFocusRequest={entityFocusRequest}
            codeGraph={knowledgeGraphs.codeGraph}
            onOpenCodeGraph={knowledgeGraphs.loadCodeGraph}
            onReadCodeGraphFiles={knowledgeGraphs.readCodeGraphFiles}
            onReadCodeGraphSource={knowledgeGraphs.readCodeGraphSource}
            onConfigureCodeCategories={knowledgeGraphs.configureCodeCategories}
            onViewContext={onGraphViewContext}
          />
        </KnowledgeSurfaceErrorBoundary>
      </div>
    );
  };

  const showCanvasWorkspace = useCallback(async () => {
    if (!(await closeInspectorDrawer())) return;
    setWorkspaceView('canvas');
    const params = new URLSearchParams(window.location.search);
    params.delete('workspace');
    const nextQuery = params.toString();
    window.history.replaceState(
      {},
      '',
      nextQuery ? `${window.location.pathname}?${nextQuery}` : window.location.pathname,
    );
    // Camera focus only — pan to the agent/bus zone on the same scene.
    setCanvasFocusZone({ zone: 'agents', nonce: Date.now() });
  }, [closeInspectorDrawer]);

  const showKnowledgeWorkspace = useCallback(async () => {
    if (!(await closeInspectorDrawer())) return;
    setWorkspaceView('knowledge');
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'knowledge');
    window.history.replaceState(
      {},
      '',
      `${window.location.pathname}?${params.toString()}`,
    );
  }, [closeInspectorDrawer]);

  const showCodeForestWorkspace = useCallback(async () => {
    if (!canvasProjectId) { setOpenDrawer('navigation'); return; }
    if (!builderCard) { setDeckStatusMessage('Builder saved Card is unavailable.'); return; }
    if (!(await closeInspectorDrawer())) return;
    setWorkspaceView('codeforest');
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'codeforest');
    window.history.replaceState(window.history.state, '', `${window.location.pathname}?${params}${window.location.hash}`);
  }, [builderCard,canvasProjectId,closeInspectorDrawer,setDeckStatusMessage,setOpenDrawer]);

  const showTradingWorkspace = useCallback(async () => {
    if (cardLeaveRef.current && !(await cardLeaveRef.current())) return;
    if (!tradingCard?.id) return setDeckStatusMessage('Trading saved Card is unavailable.');
    // Hide the editor while the operational presentation is open, but preserve
    // the Canvas selection. Returning to the Canvas therefore restores the
    // same Card context instead of treating app navigation as a Card edit.
    setInspectorDrawerOpen(false);
    setWorkspaceView('trading');
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'trading');
    window.history.replaceState({}, '', `${window.location.pathname}?${params.toString()}`);
  }, [setDeckStatusMessage, setInspectorDrawerOpen, tradingCard?.id]);

  async function showDesignerWorkspace() {
    if (!canvasProjectId || !designerCard || !visibleRailItems.showDesigner || (cardLeaveRef.current && !(await cardLeaveRef.current()))) return;
    setInspectorDrawerOpen(false);
    setWorkspaceView('designer');
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'designer');
    window.history.replaceState(window.history.state, '', `${window.location.pathname}?${params}${window.location.hash}`);
  }

  const [bookVisit,setBookVisit]=useState<(BookSelection & {projectId:string})>();
  const [chartPlacement,setChartPlacement]=useState<(BookSelection & {projectId:string; latest:boolean})>();
  const [homeVisit,setHomeVisit]=useState(0);
  function showHomeWorkspace(){
    setHomeVisit(current=>current+1);
    setWorkspaceView('home');
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'home');
    window.history.replaceState(null, '', `${window.location.pathname}?${params.toString()}`);
  }
  async function showHedgerWorkspace(target?:BookSelection) {
    if (!canvasProjectId || !hedgerCard || !visibleRailItems.showHedger || (cardLeaveRef.current && !(await cardLeaveRef.current()))) return;
    setInspectorDrawerOpen(false);
    setBookVisit(target ? {...target,projectId:canvasProjectId} : undefined);
    setWorkspaceView('hedger');
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'hedger');
    window.history.replaceState({}, '', `${window.location.pathname}?${params.toString()}`);
  }

  const showQuantWorkspace = useCallback(async (optionsView?: 'options') => {
    if (cardLeaveRef.current && !(await cardLeaveRef.current())) return;
    if (!quantCard?.id) return setDeckStatusMessage('Quant forecast Card is unavailable.');
    setInspectorDrawerOpen(false);
    setWorkspaceView('quant');
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'quant');
    if (optionsView === 'options') params.set('quantView', 'options');
    window.history.replaceState({}, '', `${window.location.pathname}?${params.toString()}`);
  }, [quantCard?.id, setDeckStatusMessage, setInspectorDrawerOpen]);

  const showAnalystWorkspace = useCallback(async () => {
    if (cardLeaveRef.current && !(await cardLeaveRef.current())) return;
    if (!analystCard?.id || !visibleRailItems.showAnalyst) return;
    setInspectorDrawerOpen(false);
    setBookVisit(undefined);
    setWorkspaceView('analyst');
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'analyst');
    window.history.replaceState({}, '', `${window.location.pathname}?${params.toString()}`);
  }, [analystCard?.id, visibleRailItems.showAnalyst, setInspectorDrawerOpen]);

  const showAnalystScreener = useCallback(async (target?: BookSelection) => {
    if (cardLeaveRef.current && !(await cardLeaveRef.current())) return;
    if (!canvasProjectId || !analystCard?.id || !visibleRailItems.showAnalyst) return;
    setInspectorDrawerOpen(false);
    setBookVisit(target ? { ...target, projectId: canvasProjectId } : undefined);
    setWorkspaceView('analyst');
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'analyst');
    window.history.replaceState({}, '', `${window.location.pathname}?${params.toString()}`);
  }, [analystCard?.id, canvasProjectId, setInspectorDrawerOpen, visibleRailItems.showAnalyst]);

  const showWorldviewWorkspace = useCallback(async () => {
    if (!(await closeInspectorDrawer())) return;
    if (!worldViewCard?.id) return setDeckStatusMessage('WorldView saved Card is unavailable.');
    setWorkspaceView('worldview');
    setWorldViewInspectorOpen((workspaceShellRef.current?.clientWidth ?? 0) - chatPanelWidth >= 680);
    const params = new URLSearchParams(window.location.search);
    params.set('workspace', 'worldview');
    window.history.replaceState(
      {},
      '',
      `${window.location.pathname}?${params.toString()}`,
    );
  }, [chatPanelWidth, closeInspectorDrawer, setDeckStatusMessage, worldViewCard?.id, workspaceShellRef]);

  const handleCompanionTabClick = useCallback(async (nextTab: string) => {
    if (cardLeaveRef.current && !(await cardLeaveRef.current())) return;
    setTab(nextTab);
  }, []);

  const workspaceRail = (
    <AgentBuilderRail
      colors={C}
      workspaceView={workspaceView}
      visibleRailItems={visibleRailItems}
      identities={Object.fromEntries(deck.nodes.flatMap(card => {
        const workspace = cardRailWorkspace(card);
        return workspace && card.enabled !== false && card.workspaceEnabled !== false
          ? [[workspace, {
              icon: professionalIcon(card),
              color: card.stellarColorOverride,
              running: canvasActivity.cards.includes(card.id),
            }]] : [];
      }))}
      agentsRunning={canvasActivity.cards.length > 0}
      codeForestRunning={builderActivity.available && builderActivity.commands.some(command =>
        command.state === 'running' && command.name.startsWith('codeforest_'))}
      moonOrb={<WorldcyclerOrb onFrame={onMooncyclerFrame} />}
      onShowWorldviewWorkspace={showWorldviewWorkspace}
      onShowCanvasWorkspace={showCanvasWorkspace}
      onShowCodeForestWorkspace={showCodeForestWorkspace}
      onShowHomeWorkspace={canvasProjectId ? showHomeWorkspace : undefined}
      onOpenAddAgent={handleOpenSavedCardChooser}
      onShowKnowledgeWorkspace={showKnowledgeWorkspace}
      onShowTradingWorkspace={showTradingWorkspace}
      onShowQuantWorkspace={showQuantWorkspace}
      onShowAnalystWorkspace={showAnalystWorkspace}
      onShowHedgerWorkspace={canvasProjectId && hedgerCard ? ()=>void showHedgerWorkspace() : undefined}
      onShowDesignerWorkspace={canvasProjectId && designerCard ? showDesignerWorkspace : undefined}
      navigationOpen={openDrawer === 'navigation'}
      onOpenNavigationDrawer={() => setOpenDrawer('navigation')}
    />
  );
  // Existing Hermes runtime state drives the ambient film highlight. No timer,
  // watcher or synthetic state is needed: removing activity removes the CSS animation.
  const agentsRunning = mainChat.busy || builderActivity.active > 0 || canvasActivity.cards.length > 0;

  const [visitedHome,setVisitedHome]=useState('');
  useEffect(()=>{
    if(workspaceView==='home'&&canvasProjectId)setVisitedHome(canvasProjectId);
    else if(canvasProjectId!==visitedHome)setVisitedHome('');
  },[canvasProjectId,workspaceView,visitedHome]);
  const workspaceCompanionSurfaceHost = (
    workspaceView === 'home' ? null : workspaceView === 'nrgsim' && canvasProjectId ? <Suspense fallback={null}>
      <NrgsimWorkspace key={canvasProjectId} projectId={canvasProjectId} inspectorContainer={modelingInspectorHost} />
    </Suspense> : <CompanionSurfaceHost
      workspaceView={workspaceView}
      codeForestSurface={workspaceView === 'codeforest' && canvasProjectId
        ? <Suspense fallback={null}><CodeForestSurface projectId={canvasProjectId} onDraft={stageBuilderContext}
          liveWork={builderActivity} sessionId={builderTerminal?.sessionId||null}
          agentActivity={agentsRunning ? 'running' : 'idle'}
          sourceRevision={knowledgeGraphs.codeRevision} repositoryRoot={codeForestWorkspaceRoot}
          onRepositoryChange={changeCodeForestRepository}/></Suspense> : null}
      knowledgeSurface={
        renderKnowledgeGraphSurface({
          minHeight: 420,
          surfaceRole: 'companion',
        })
      }
      analystSurface={canvasProjectId && analystCard ? <AnalystResearch
        key={canvasProjectId + ':' + analystCard.id} projectId={canvasProjectId} deckId={BUILDER_DECK_ID} cardId={analystCard.id}
        tradingCardId={tradingCard?.id}
        visit={bookVisit?.projectId===canvasProjectId ? bookVisit : undefined}
        onReturn={showHomeWorkspace}
        onPlace={(target,latest)=>{setChartPlacement({...target,latest,projectId:canvasProjectId});showHomeWorkspace()}}
        directory={isCanonicalEntityDirectory(knowledgeGraphs.projections.thinkgraph.canonicalEntityDirectory)
          ? knowledgeGraphs.projections.thinkgraph.canonicalEntityDirectory : undefined}
        projections={knowledgeGraphs.projections}
        onEntity={(entity, evidence) => {
          const directory = knowledgeGraphs.projections.thinkgraph.canonicalEntityDirectory;
          const members = readCanonicalEntityProviderPointers(entity);
          if (activeProject && members?.length && isCanonicalEntityDirectory(directory))
            handleCanonicalEntityFocus({ projectId:activeProject, directorySha256:directory.sha256,
              canonicalName:entity.canonicalName, view:evidence?.authority ?? (entity.authority === 'both' ? 'all' : entity.authority), members,
              ...(evidence?.authority==='thinkgraph' ? {engraphisMemoryId:evidence.id}
                : evidence?.authority==='knowgraph' ? {graphitiEpisodeId:evidence.id} : {}) });
        }} /> : null}
      tradingSurface={
        <TradingUI
          key={`${canvasProjectId}:${workspaceView}:${workspaceView === 'quant' ? quantCard?.id : workspaceView === 'designer' ? designerCard?.id : tradingCard?.id}`}
          projectId={canvasProjectId || null}
          deckId={BUILDER_DECK_ID}
          card={workspaceView === 'designer' ? designerCard : tradingCard}
          portfolioCardId={tradingCard?.id}
          workspace={workspaceView === 'quant' || workspaceView === 'designer' ? workspaceView : 'trading'}
          forecastCard={workspaceView === 'quant' ? quantCard : forecastCard ?? quantCard}
          onSaveConfiguration={tradingCard ? configuration => handleSaveCardConfiguration(tradingCard.id, configuration) : undefined}
          onOpenTradingInspector={() => setInspectorDrawerOpen(true)}
          onOptionsViewChange={setTradingOptionsActive}
          onOpenQuantOptions={() => void showQuantWorkspace('options')}
        />
      }
      worldviewSurface={
        <WorldViewSurface
          projectId={canvasProjectId || null}
          cardId={worldViewCard?.id || null}
          onBridgeChange={setWorldViewBridge}
          inspectorContainer={worldViewInspectorHost}
        />
      }
    />
  );

  const workspaceDrawer =
    inspectorDrawerRole !== null ? (
      <RightGlassDrawer
        isOpen={isInspectorDrawerVisible}
        title={
          inspectorDrawerRole === 'nrgsim' ? '' : inspectorDrawerRole === 'worldview'
              ? ''
            : inspectorDrawerRole === 'trading'
              ? 'Trading settings'
            : inspectorDrawerRole === 'agent-team'
              ? 'Hermes Controller'
            : safeText(selectedCard?.title || 'Agent')
        }
        onClose={
          inspectorDrawerRole === 'nrgsim' ? () => setModelingInspectorOpen(false) : inspectorDrawerRole === 'worldview'
              ? () => setWorldViewInspectorOpen(false)
            : inspectorDrawerRole === 'trading'
              ? () => setInspectorDrawerOpen(false)
              : hideInspectorDrawer
        }
        onOpen={inspectorDrawerRole === 'nrgsim' ? () => setModelingInspectorOpen(true) : inspectorDrawerRole === 'worldview'
            ? () => setWorldViewInspectorOpen(true)
            : inspectorDrawerRole === 'trading' || inspectorDrawerRole === 'agent' || inspectorDrawerRole === 'agent-team'
              ? () => setInspectorDrawerOpen(true)
              : undefined}
        collapsedLabel={null}
        openAriaLabel={inspectorDrawerRole === 'nrgsim' ? 'Open modeling Inspector' : inspectorDrawerRole === 'worldview'
            ? 'Open WorldView controls'
            : inspectorDrawerRole === 'agent-team'
              ? 'Open Hermes Controller'
            : inspectorDrawerRole === 'agent'
              ? 'Open Card editor'
              : 'Open Trading Inspector'}
        defaultWidth={inspectorDrawerDefaultWidth}
        minWidth={300}
        maxWidth={560}
        fillHeight={inspectorDrawerRole === 'agent-team'}
        storageKey={
          inspectorDrawerRole === 'nrgsim' ? 'building.inspector.width' : inspectorDrawerRole === 'worldview'
              ? 'liquidaity.drawer.inspector.worldview.v1.width'
            : inspectorDrawerRole === 'trading'
              ? 'card.drawer.inspector.trading.v1.width'
            : inspectorDrawerStorageKey
        }
        dataTestId="workspace-inspector-drawer"
        right={12}
        top={48}
      >
        {inspectorDrawerRole === 'nrgsim' ? <div ref={setModelingInspectorHost} /> : null}
        {inspectorDrawerRole === 'worldview' ? <div ref={setWorldViewInspectorHost} /> : null}
        {inspectorDrawerRole === 'trading' && tradingCard ? (
          <TradingUiInspectorPanel
            configuration={tradingCard.runtimeOptions?.configuration || {}}
            onSave={(configuration) => {
              handleSaveCardConfiguration(tradingCard.id, configuration);
            }}
          />
        ) : null}
        {inspectorDrawerRole === 'agent' && activeTabs.length > 0 ? (
          <div
            className="flex min-w-0"
            style={graphCompanionTabGroupStyle({
              gap: hasTaskLedger(selectedCard) ? 3 : 6,
              padding: hasTaskLedger(selectedCard) ? 4 : 6,
              flexWrap: hasTaskLedger(selectedCard) ? 'nowrap' : 'wrap',
              overflowX: hasTaskLedger(selectedCard) ? 'auto' : 'visible',
              marginBottom: 10,
            })}
          >
            {activeTabs.map((t) => {
              const selected = tab === t;
              return (
                <button
                  key={t}
                  data-testid={`companion-tab-${t.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`}
                  aria-pressed={selected}
                  onClick={(event) => {
                    event.stopPropagation();
                    handleCompanionTabClick(t);
                  }}
                  className="whitespace-nowrap transition-colors duration-150 ease-out"
                  style={graphCompanionTabButtonStyle(selected, hasTaskLedger(selectedCard) ? {
                    padding: '5px 6px',
                    fontSize: 10,
                    flex: '0 0 auto',
                  } : undefined)}
                >
                  {t}
                </button>
              );
            })}
          </div>
        ) : null}
        {inspectorDrawerRole === 'agent' ? (
          <div
            data-testid="companion-surface-editor"
            style={{
              display: 'grid',
              gap: 8,
            }}
          >
            {renderAgentBuilderPanel()}
          </div>
        ) : null}
        {inspectorDrawerRole === 'agent-team' ? <AgentTeamInspector agents={agentTeamMembers} open={isInspectorDrawerVisible}
          magneticProfile={isInspectorDrawerVisible ? magneticRecoveryScope.profile : ''}
          magneticCardId={magneticRecoveryScope.cardId} projectId={canvasProjectId || ''} /> : null}
      </RightGlassDrawer>
    ) : null;

  return (
    <FrontendCrashBoundary scopeLabel="AgentBuilder">
      <ProjectReferences projectId={hermesBound ? canvasProjectId : ''} cards={knowledgeGraphAgents?.cards ?? []} quantCard={quantCard?.id}
        magneticCardId={knowledgeGraphAgents?.magneticCardId} workerCardIds={knowledgeGraphAgents?.blueWorkers ?? []}
        entityMatcher={canonicalEntityMatcher}
        onEntityFocus={handleCanonicalEntityFocus} showGraph={() => setWorkspaceView('knowledge')}>
      <WorkspaceFilm
        projectId={builderProjects.some(project => project.id === activeProject) ? activeProject : ''}
        activity={agentsRunning ? 'running' : 'idle'}
        observation={moonObservation}
        className={`${embedded ? 'h-full' : 'h-screen'} w-full flex overflow-hidden`}
        style={{ background: 'var(--app-workspace-background, var(--app-surface-base))', color: C.text }}
      >
        <AgentBuilderWorkspace
          rail={workspaceRail}
          workspaceShellRef={workspaceShellRef}
          workspaceView={workspaceView}
          surfaceName={largeSurface}
          chatPanelWidth={chatPanelWidth}
          chatMinWidth={chatMinWidth}
          chat={renderChatSurface(activeProject, false, 'large')}
          onToggleChat={toggleChat}
          home={canvasProjectId&&(workspaceView==='home'||visitedHome===canvasProjectId)
            ? <HomeCanvas key={canvasProjectId} projectId={canvasProjectId} active={workspaceView==='home'} homeVisit={homeVisit}
                bookReader={analystCard ? {projectId:canvasProjectId,
                  deckId:BUILDER_DECK_ID,cardId:analystCard.id,open:target=>void showAnalystScreener(target)} : undefined}
                placement={chartPlacement?.projectId===canvasProjectId ? chartPlacement : undefined}
                onPlaced={()=>setChartPlacement(undefined)}
              /> : null}
          splitterActive={splitterActive}
          onSplitterPointerEnter={onSplitterPointerEnter}
          onSplitterPointerLeave={onSplitterPointerLeave}
          onSplitterPointerDown={handleSplitterPointerDown}
          companionMinWidth={companionMinWidth}
          companionContentMinWidth={companionContentMinWidth}
          companionOverlayWidth={companionOverlayWidth}
          companionViewportWidth={companionViewportWidth}
          companionVisibleWidth={companionVisibleWidth}
          canvas={canvasSurface}
          companion={workspaceCompanionSurfaceHost}
          drawer={workspaceDrawer}
        />

      {savedCardChooserOpen ? (
        <div
          data-testid="saved-card-chooser"
          className="fixed inset-0 z-50 flex items-center justify-center"
          style={{ background: 'rgba(0,0,0,0.58)' }}
          onClick={() => !savedCardChooserBusy && setSavedCardChooserOpen(false)}
        >
          <div
            className="w-[min(560px,calc(100vw-32px))] max-h-[72vh] overflow-auto rounded-xl p-4"
            style={{ background: C.panel, border: `1px solid ${C.border}` }}
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-3 mb-3">
              <div>
                <div className="text-sm font-semibold">Add Agent</div>
                <div className="text-xs mt-1" style={{ color: C.neutral }}>
                  Reuse a saved Card unchanged, or create and save one new Card.
                </div>
              </div>
              <button
                type="button"
                aria-label="Close Add Agent"
                onClick={() => setSavedCardChooserOpen(false)}
                disabled={savedCardChooserBusy}
              >
                ×
              </button>
            </div>
            {savedCardChooserError ? (
              <div className="text-xs mb-3" style={{ color: C.warn }}>{savedCardChooserError}</div>
            ) : null}
            <button
              type="button"
              className="w-full text-left rounded-lg p-3 mb-3"
              style={{ border: `1px solid ${C.primary}`, background: C.bg }}
              disabled={savedCardChooserBusy}
              onClick={() => void handleCreateNewAgent()}
              data-testid="add-agent-new-card"
            >
              <div className="text-sm font-medium">New Agent</div>
              <div className="text-xs mt-1" style={{ color: C.neutral }}>
                Open one new editable Card, then save it as the permanent authority.
              </div>
            </button>
            <div className="text-xs font-semibold mb-2" style={{ color: C.neutral }}>
              Saved Agents
            </div>
            {savedCardChooserBusy && savedCardChoices.length === 0 ? (
              <div className="text-sm" style={{ color: C.neutral }}>Loading saved Cards…</div>
            ) : null}
            {!savedCardChooserBusy && savedCardChoices.length === 0 ? (
              <div className="text-sm" style={{ color: C.neutral }}>
                Every available saved Card is already in this Project.
              </div>
            ) : null}
            <div className="grid gap-2">
              {savedCardChoices.map((choice) => (
                <button
                  key={`${choice.cardId}:${choice.cardRevisionId}`}
                  type="button"
                  className="text-left rounded-lg p-3"
                  style={{ border: `1px solid ${C.border}`, background: C.bg }}
                  disabled={savedCardChooserBusy}
                  onClick={() => void handleAttachSavedCard(choice)}
                  data-testid={`saved-card-choice-${choice.cardId}`}
                >
                  <div className="text-sm font-medium">{choice.title}</div>
                  <div className="text-xs mt-1" style={{ color: C.neutral }}>
                    {choice.subtitle || 'Saved Card'} · {choice.runtimeProfile}
                  </div>
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : null}

      <AgentBuilderProjectDrawer
        activeProject={activeProject}
        beforeProjectChange={async () => {
          if (cardLeaveRef.current && !(await cardLeaveRef.current())) return false;
          await flushProjectEdits();
          return true;
        }}
        colors={C}
        open={openDrawer === 'navigation'}
        projects={builderProjects}
        projectsApi={PROJECTS_API}
        projectsError={projectsError}
        onClose={() => setOpenDrawer(null)}
        refreshProjects={refreshProjects}
        setActiveProjectWithUrl={setActiveProjectWithUrl}
        setProjectsError={setProjectsError}
      />
      </WorkspaceFilm>
      </ProjectReferences>
    </FrontendCrashBoundary>
  );
}
