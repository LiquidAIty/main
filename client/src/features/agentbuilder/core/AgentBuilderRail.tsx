/**
 * Entity: Agent Builder
 * Relationship: Renders the persistent rail, shares its glyphs with the Card canvas and routes destinations to existing workspace owners.
 */

import { CanvasHexButton, CanvasHexCluster } from '../../../components/CanvasHexCluster';
import { WorldcyclerOrb } from './BuilderRailWorldView';
import type { ProfessionalIcon } from '../rail/railVisibility';
import { useId, useState, type ButtonHTMLAttributes, type CSSProperties, type ReactNode } from 'react';
import { CODE_GRAPH_LAYER_COLOR } from '../../../components/knowledge/knowledgeGraphProjection';

import {
  CALM_STATE_COLORS,
  SOLARPUNK_PALETTE,
  type CalmState,
} from '../../../components/graph/graphVisualTokens';

const RAIL_STATE_COLORS = { ...CALM_STATE_COLORS, running: SOLARPUNK_PALETTE.sea };

type RailColors = {
  panel: string;
  border: string;
  primary: string;
  text: string;
};

type RailVisibility = {
  showKnowledge: boolean;
  showWorldview: boolean;
  showTrading: boolean;
  showQuant?: boolean;
  showAnalyst?: boolean;
  showHedger?: boolean;
  showDesigner?: boolean;
};

type AgentBuilderRailProps = {
  colors: RailColors;
  workspaceView: string;
  visibleRailItems: RailVisibility;
  moonOrb: ReactNode;
  identities?: Readonly<Record<string, { icon?: ProfessionalIcon; color?: string; running?: boolean }>>;
  agentsRunning?: boolean;
  codeForestRunning?: boolean;
  onShowWorldviewWorkspace: () => void;
  onShowCanvasWorkspace: () => void;
  onShowCodeForestWorkspace?: () => void;
  onShowHomeWorkspace?: () => void;
  onOpenAddAgent: () => void;
  onShowKnowledgeWorkspace: () => void;
  onShowTradingWorkspace: () => void;
  onShowQuantWorkspace?: () => void;
  onShowAnalystWorkspace?: () => void;
  onShowHedgerWorkspace?: () => void;
  onShowDesignerWorkspace?: () => void;
  navigationOpen?: boolean;
  onOpenNavigationDrawer: () => void;
};

function Icon({ d, size = 22 }: { d: string; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={d} />
    </svg>
  );
}

export function WorkspaceIcon({ workspace, size = 22 }: { workspace: 'knowledge' | 'trading' | 'quant' | 'analyst'; size?: number }) {
  if (workspace === 'quant') return <Icon size={size} d="M18 4H6l7 8-7 8h12" />;
  if (workspace === 'analyst') return <Icon size={size} d="M8 3H3v5m13-5h5v5M3 16v5h5m8 0h5v-5M8 15v-4m4 4V8m4 7v-5" />;
  return <Icon size={size} d={workspace === 'knowledge'
    ? 'M12 1v3M12 20v3M4.22 4.22l2.12 2.12M17.66 17.66l2.12 2.12M1 12h3M20 12h3M4.22 19.78l2.12-2.12M17.66 6.34l2.12-2.12M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z'
    : 'M4 17h16M6 14l3-3 3 2 4-6 2 2'} />;
}

const professionalPaths = {
  draft: 'M12 3v4m0 0L5 21m7-14 7 14M8 15h8',
  shield: 'M12 3 4 6v5c0 5 3 8 8 10 5-2 8-5 8-10V6z',
  book: 'M12 6v15M3 4c4 0 6 1 9 3 3-2 5-3 9-3v15c-4 0-6 0-9 2-3-2-5-2-9-2z',
  building: 'M5 21V4h14v17M3 21h18M9 8h1m4 0h1m-6 4h1m4 0h1m-4 9v-5h2v5',
  code: 'm8 6-6 6 6 6m8-12 6 6-6 6m-3-14-2 16',
  home: 'm3 10 9-7 9 7M5 9v12h14V9m-9 12v-7h4v7',
  person: 'M20 21a8 8 0 0 0-16 0m12-13a4 4 0 1 1-8 0 4 4 0 0 1 8 0z',
};

export function agentGlyphFilter(icon: ProfessionalIcon | null | undefined, state: CalmState): string | undefined {
  if (icon !== 'worldview') return state === 'inactive' ? 'grayscale(1)' : undefined;
  if (state === 'inactive') return 'grayscale(1) brightness(1.20) contrast(1.16)';
  return undefined;
}

export function NoIconGlyph({ size = 22, state = 'inactive', inheritColor = false }: {
  size?: number;
  state?: CalmState;
  inheritColor?: boolean;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      data-professional-icon="none"
      data-icon-state={state}
      style={{ color: inheritColor ? 'inherit' : CALM_STATE_COLORS[state], display: 'block' }}
    >
      <circle cx="12" cy="12" r="8" />
      <path d="m6.4 17.6 11.2-11.2" />
    </svg>
  );
}

export function ProfessionalGlyph({ icon, size = 22, state = 'inactive', inheritColor = false }: {
  icon: ProfessionalIcon;
  size?: number;
  state?: CalmState;
  inheritColor?: boolean;
}) {
  const color = inheritColor ? 'inherit' : CALM_STATE_COLORS[state];
  const filter = icon === 'worldview' && !inheritColor ? agentGlyphFilter(icon, state) : undefined;
  const body = icon === 'presenter'
    ? <PresentationMark size={size} />
    : icon === 'hedger' || icon === 'designer'
      ? <svg xmlns="http://www.w3.org/2000/svg" width={size} height={size} viewBox="0 0 24 24" fill="none"
        aria-hidden="true" data-professional-icon={icon} color="currentColor">
        {icon === 'hedger'
          ? <path d="M3 6 H11 L21 18 H13 M3 18 H11 L21 6 H13" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
          : <g stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="5" />
            <path d="M12 1 V4 M12 20 V23 M1 12 H4 M20 12 H23 M4 4 L6 6 M18 18 L20 20 M4 20 L6 18 M18 6 L20 4" />
          </g>}
      </svg>
      : icon === 'worldview'
        ? <WorldcyclerOrb size={size} />
        : icon === 'knowledge'
          ? <KnowledgeTriadIcon active={false} size={size} ink="currentColor" />
          : icon === 'analyst' || icon === 'trading' || icon === 'quant'
            ? <WorkspaceIcon workspace={icon} size={size} />
            : <Icon d={professionalPaths[icon]} size={size} />;
  return (
    <span aria-hidden="true" data-professional-icon={icon} data-icon-state={state}
      style={{ display: 'inline-flex', color, filter }}>
      {body}
    </span>
  );
}

export function KnowledgeTriadIcon({ active, size=22, ink='#FFF' }: { active: boolean; size?: number; ink?: string }) {
  const id = useId();
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      {active && <defs>
        <radialGradient id={`${id}-think`} cx="28%" cy="22%" r="78%">
          <stop offset="0" stopColor="#B1EBEA" /><stop offset=".42" stopColor="#57C2CD" /><stop offset="1" stopColor="#318997" />
        </radialGradient>
        <radialGradient id={`${id}-know`} cx="28%" cy="22%" r="78%">
          <stop offset="0" stopColor="#FFDEAA" /><stop offset=".42" stopColor="#F1B44D" /><stop offset="1" stopColor="#BA7931" />
        </radialGradient>
        <radialGradient id={`${id}-code`} cx="28%" cy="22%" r="78%">
          <stop offset="0" stopColor="#D8F7E5" /><stop offset=".42" stopColor="#99D6B3" /><stop offset="1" stopColor="#568D74" />
        </radialGradient>
      </defs>}
      <path d="M16 6.5L5.65 25H26.35Z" fill="none" stroke={active ? 'currentColor' : ink}
        strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" opacity={active ? .86 : 1} />
      {active && <g>
        <circle cx="16" cy="6.5" r="5.3" fill="#57C2CD" opacity=".11" />
        <circle cx="5.65" cy="25" r="5.3" fill="#F1B44D" opacity=".11" />
        <circle cx="26.35" cy="25" r="5.3" fill="#99D6B3" opacity=".11" />
      </g>}
      <circle cx="16" cy="6.5" r="3.9" fill={active ? `url(#${id}-think)` : ink}
        stroke={active ? '#B3E3E4' : undefined} strokeWidth=".45" />
      <circle cx="5.65" cy="25" r="3.9" fill={active ? `url(#${id}-know)` : ink}
        stroke={active ? '#FAD69F' : undefined} strokeWidth=".45" />
      <circle cx="26.35" cy="25" r="3.9" fill={active ? `url(#${id}-code)` : ink}
        stroke={active ? '#C0E5D0' : undefined} strokeWidth=".45" />
    </svg>
  );
}

function PresentationMark({ size, ring = 'currentColor', lines = ring, background = 'none' }: {
  size: number; ring?: string; lines?: string; background?: string;
}) {
  return <svg aria-hidden="true" viewBox="0 0 32 32" width={size} height={size}
    data-professional-icon="presenter" style={{ display: 'block' }} fill="none" strokeWidth={2} strokeLinecap="round">
    <circle cx={16} cy={16} r={14} fill={background} stroke={ring} />
    <path d="M9.5 13h13 M9.5 19h13" stroke={lines} />
  </svg>;
}

const RAIL_ORB_SIZE = 28;
const RAIL_WIDTH = 54;
const RAIL_BORDER_WIDTH = 1;
/** Tailwind p-2 on every rail icon button — the old buttons carried this padding above and below the glyph. */
const RAIL_ICON_PADDING = 8;
/** 16px of clearance above the hex cluster — slightly farther from the top edge. */
const RAIL_TOP_CLEARANCE = 16;
/** The shared cluster is drawn at 75% of the rail width (40.5px), centred by items-center. */
const CANVAS_HEX_CLUSTER_WIDTH = RAIL_WIDTH * 0.75;
/** Agent icons share a fixed 44px slot with a 6px gap → identical 50px center-to-center pitch. */
const AGENT_SLOT_HEIGHT = 44;
const AGENT_GROUP_GAP = 6;
const AGENT_ICON_PITCH = AGENT_SLOT_HEIGHT + AGENT_GROUP_GAP;
/** The taller hex cluster sits outside the 50px pitch; gap-3 (12px) + this margin (6px) + slot centring (8px) puts MoonEarthCycler 26px below its bottom edge. */
const AGENT_GROUP_TOP_MARGIN = 6;
const CLUSTER_TO_AGENT_CLEARANCE = 12 + AGENT_GROUP_TOP_MARGIN + (AGENT_SLOT_HEIGHT - RAIL_ORB_SIZE) / 2;
const AGENT_SLOT_STYLE: CSSProperties = {
  height: AGENT_SLOT_HEIGHT, display: 'flex', alignItems: 'center', justifyContent: 'center',
};
export default function AgentBuilderRail({
  colors,
  workspaceView,
  visibleRailItems,
  moonOrb,
  identities = {},
  agentsRunning = false,
  codeForestRunning = false,
  onShowWorldviewWorkspace,
  onShowCanvasWorkspace,
  onShowCodeForestWorkspace,
  onShowHomeWorkspace,
  onOpenAddAgent,
  onShowKnowledgeWorkspace,
  onShowTradingWorkspace,
  onShowQuantWorkspace,
  onShowAnalystWorkspace,
  onShowHedgerWorkspace,
  onShowDesignerWorkspace,
  navigationOpen = false,
  onOpenNavigationDrawer,
}: AgentBuilderRailProps) {
  const [focusedWorkspace, setFocusedWorkspace] = useState<string | null>(null);
  const stateFor = (workspace: string, running = false): CalmState => (
    running
      ? 'running'
      : workspaceView === workspace || focusedWorkspace === workspace
        ? 'selected'
        : 'inactive'
  );
  const focusHandlers = (workspace: string) => ({
    onFocus: () => setFocusedWorkspace(workspace),
    onBlur: () => setFocusedWorkspace((current) => (current === workspace ? null : current)),
  });
  const railIcon = (workspace: string, fallback: ProfessionalIcon): ProfessionalIcon | undefined => (
    Object.hasOwn(identities, workspace)
      ? identities[workspace]?.icon
      : fallback
  );
  const runningFor = (workspace: string) => identities[workspace]?.running === true;
  const glyphFor = (workspace: string, fallback: ProfessionalIcon, size = 22) => {
    const icon = railIcon(workspace, fallback);
    const state = stateFor(workspace, runningFor(workspace));
    return icon
      ? <ProfessionalGlyph icon={icon} size={size} state={state} inheritColor />
      : <NoIconGlyph size={size} state={state} inheritColor />;
  };
  const worldviewIcon = railIcon('worldview', 'worldview');
  const worldviewState = stateFor('worldview', runningFor('worldview'));
  const knowledgeState = stateFor('knowledge', runningFor('knowledge'));
  const agentsState = stateFor('canvas', agentsRunning);
  const homeState = stateFor('home', runningFor('home'));
  // The CodeForest hex is silver at rest and takes the CodeForest green only
  // while its workspace is open or its graph is genuinely running.
  const codeForestRunningNow = codeForestRunning || runningFor('codeforest');
  const codeForestState = codeForestRunningNow || workspaceView === 'codeforest'
    ? (codeForestRunningNow ? 'running' : 'selected') : 'inactive';
  const codeForestColor = codeForestState === 'inactive' ? CALM_STATE_COLORS.inactive : CODE_GRAPH_LAYER_COLOR;
  const menuState = navigationOpen ? 'selected' : stateFor('menu');
  return (
    <aside
      className="h-full flex flex-col items-center gap-3 pb-3"
      style={{
        paddingTop: RAIL_TOP_CLEARANCE,
        width: RAIL_WIDTH, flexShrink: 0, overflowY: 'auto', overflowX: 'hidden', scrollbarWidth: 'none',
        // Original rail colours from the pre-appearance Git baseline. The rail
        // is not a Liquid Film surface and never follows lunar appearance tokens.
        background: '#2B2B2B',
        borderRight: `${RAIL_BORDER_WIDTH}px solid #3A3A3A`,
      }}
    >
      <CanvasHexCluster
        states={{ graphs: knowledgeState, agents: agentsState, home: homeState, codeforest: codeForestState }}
        palette={RAIL_STATE_COLORS}
        cellColors={{ codeforest: codeForestColor }}
        width={CANVAS_HEX_CLUSTER_WIDTH}
      >
        {visibleRailItems.showKnowledge ? (
          <CanvasHexButton
            cell="graphs"
            state={knowledgeState}
            color={RAIL_STATE_COLORS[knowledgeState]}
            title="Knowledge"
            aria-label="Graphs"
            data-testid="rail-graphs-button"
            onClick={onShowKnowledgeWorkspace}
            {...focusHandlers('knowledge')}
          />
        ) : null}
        <CanvasHexButton
          cell="agents"
          state={agentsState}
          color={RAIL_STATE_COLORS[agentsState]}
          title="Agents"
          aria-label="Agents"
          data-testid="rail-plus-button"
          // One normal Add Agent control owns both saved-Card reuse and new-Card
          // creation. Off-canvas it first switches to the canvas workspace.
          onClick={() => {
            if (workspaceView === 'canvas') {
              onOpenAddAgent();
            } else {
              onShowCanvasWorkspace();
            }
          }}
          {...focusHandlers('canvas')}
        />
        {onShowHomeWorkspace && (
          <CanvasHexButton
            cell="home"
            state={homeState}
            color={RAIL_STATE_COLORS[homeState]}
            title="Presentation"
            aria-label="Project Home"
            aria-pressed={workspaceView === 'home'}
            onClick={onShowHomeWorkspace}
            {...focusHandlers('home')}
          />
        )}
        {onShowCodeForestWorkspace && (
          <CanvasHexButton
            cell="codeforest"
            state={codeForestState}
            color={codeForestColor}
            title="Code"
            aria-label="CodeForest"
            aria-pressed={workspaceView === 'codeforest'}
            data-testid="rail-codeforest-button"
            onClick={onShowCodeForestWorkspace}
            {...focusHandlers('codeforest')}
          />
        )}
      </CanvasHexCluster>
      <div data-testid="rail-agent-group"
        style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: AGENT_GROUP_GAP, marginTop: AGENT_GROUP_TOP_MARGIN }}>
      {visibleRailItems.showWorldview ? (
        <button
          type="button"
          title="Open WorldView"
          aria-label="WorldView"
          data-testid="rail-worldview-button"
          data-icon-state={worldviewState}
          onClick={onShowWorldviewWorkspace}
          className="p-2 rounded"
          style={{ ...AGENT_SLOT_STYLE, color: RAIL_STATE_COLORS[worldviewState] }}
          {...focusHandlers('worldview')}
        >
          <div
            data-icon-state={worldviewState}
            style={{
              position: 'relative',
              width: RAIL_ORB_SIZE,
              height: RAIL_ORB_SIZE,
              borderRadius: '50%',
              overflow: 'visible',
              filter: worldviewIcon === 'worldview' ? agentGlyphFilter('worldview', worldviewState) : undefined,
              boxShadow: [
                'inset 0 1px 1px rgba(255,255,255,0.12)',
                `0 0 14px ${SOLARPUNK_PALETTE.sea}24`,
                `0 0 26px ${SOLARPUNK_PALETTE.sun}14`,
              ].join(', '),
            }}
          >
            {worldviewIcon === 'worldview'
              ? (moonOrb ?? <WorldcyclerOrb size={RAIL_ORB_SIZE} />)
              : worldviewIcon
                ? <ProfessionalGlyph icon={worldviewIcon} size={RAIL_ORB_SIZE} state={worldviewState} inheritColor />
                : <NoIconGlyph size={RAIL_ORB_SIZE} state={worldviewState} inheritColor />}
          </div>
        </button>
      ) : null}
      {visibleRailItems.showAnalyst && (
        <button type="button" title="Analyst" aria-label="Analyst" data-testid="rail-analyst-button"
          data-icon-state={stateFor('analyst', runningFor('analyst'))}
          onClick={onShowAnalystWorkspace} className="p-2 rounded"
          style={{ ...AGENT_SLOT_STYLE, color: RAIL_STATE_COLORS[stateFor('analyst', runningFor('analyst'))] }}
          {...focusHandlers('analyst')}>
          {glyphFor('analyst', 'analyst')}
        </button>
      )}
      {visibleRailItems.showHedger && onShowHedgerWorkspace && (
        <button type="button" title="Hedger Screener" aria-label="Hedger Screener" aria-pressed={workspaceView === 'hedger'}
          data-testid="rail-hedger-button" data-icon-state={stateFor('hedger', runningFor('hedger'))}
          className="p-2 rounded" onClick={onShowHedgerWorkspace}
          style={{ ...AGENT_SLOT_STYLE, color: RAIL_STATE_COLORS[stateFor('hedger', runningFor('hedger'))] }}
          {...focusHandlers('hedger')}>
          {glyphFor('hedger', 'hedger')}
        </button>
      )}
      {visibleRailItems.showDesigner && onShowDesignerWorkspace && (
        <button type="button" title="Designer" aria-label="Designer" aria-pressed={workspaceView === 'designer'}
          data-testid="rail-designer-button" data-icon-state={stateFor('designer', runningFor('designer'))}
          className="p-2 rounded" onClick={onShowDesignerWorkspace}
          style={{ ...AGENT_SLOT_STYLE, color: RAIL_STATE_COLORS[stateFor('designer', runningFor('designer'))] }}
          {...focusHandlers('designer')}>
          {glyphFor('designer', 'designer')}
        </button>
      )}
      {visibleRailItems.showTrading ? (
        <button
          title="Trading"
          aria-label="Trading"
          data-testid="rail-trading-button"
          data-icon-state={stateFor('trading', runningFor('trading'))}
          onClick={onShowTradingWorkspace}
          className="p-2 rounded"
          style={{ ...AGENT_SLOT_STYLE, color: RAIL_STATE_COLORS[stateFor('trading', runningFor('trading'))] }}
          {...focusHandlers('trading')}
        >
          {glyphFor('trading', 'trading')}
        </button>
      ) : null}
      {visibleRailItems.showQuant ? (
        <button type="button" title="Quant" aria-label="Quant" data-testid="rail-quant-button"
          data-icon-state={stateFor('quant', runningFor('quant'))}
          onClick={onShowQuantWorkspace} className="p-2 rounded"
          style={{ ...AGENT_SLOT_STYLE, color: RAIL_STATE_COLORS[stateFor('quant', runningFor('quant'))] }}
          {...focusHandlers('quant')}>
          {glyphFor('quant', 'quant')}
        </button>
      ) : null}
      </div>
      <button
        type="button"
        title="Menu"
        aria-label="Menu"
        aria-expanded={navigationOpen}
        data-testid="rail-three-lines-button"
        data-icon-state={menuState}
        onClick={onOpenNavigationDrawer}
        className="p-2 rounded"
        style={{
          marginTop: 'auto',
          color: menuState === 'inactive' ? colors.text : RAIL_STATE_COLORS[menuState],
          background: 'transparent',
        }}
        {...focusHandlers('menu')}
      >
        <Icon d="M4 7h16M4 12h16M4 17h16" />
      </button>
    </aside>
  );
}
