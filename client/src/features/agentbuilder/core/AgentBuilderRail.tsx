/**
 * Entity: Agent Builder
 * Relationship: Renders the persistent product rail, shares its workspace glyphs with Card identity marks, and routes destinations to existing workspace owners.
 */

import { useId, type ReactNode } from 'react';

import {
  GRAPH_THEME,
  SOLARPUNK_PALETTE,
} from '../../../components/graph/graphVisualTokens';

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
};

type AgentBuilderRailProps = {
  colors: RailColors;
  workspaceView: string;
  visibleRailItems: RailVisibility;
  moonOrb: ReactNode;
  onShowWorldviewWorkspace: () => void;
  onShowCanvasWorkspace: () => void;
  onOpenAddAgent: () => void;
  onShowKnowledgeWorkspace: () => void;
  onShowTradingWorkspace: () => void;
  onShowQuantWorkspace?: () => void;
  onShowAnalystWorkspace?: () => void;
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
    : 'M4 18h16M6 15l3-3 3 2 4-6 2 2'} />;
}

function KnowledgeTriadIcon({ active }: { active: boolean }) {
  const id = useId();
  return (
    <svg width={22} height={22} viewBox="0 0 32 32" aria-hidden="true">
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
      <path d="M16 6.5L5.65 25H26.35Z" fill="none" stroke={active ? 'currentColor' : '#FFF'}
        strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" opacity={active ? .86 : 1} />
      {active && <g>
        <circle cx="16" cy="6.5" r="5.3" fill="#57C2CD" opacity=".11" />
        <circle cx="5.65" cy="25" r="5.3" fill="#F1B44D" opacity=".11" />
        <circle cx="26.35" cy="25" r="5.3" fill="#99D6B3" opacity=".11" />
      </g>}
      <circle cx="16" cy="6.5" r="3.9" fill={active ? `url(#${id}-think)` : '#FFF'}
        stroke={active ? '#B3E3E4' : undefined} strokeWidth=".45" />
      <circle cx="5.65" cy="25" r="3.9" fill={active ? `url(#${id}-know)` : '#FFF'}
        stroke={active ? '#FAD69F' : undefined} strokeWidth=".45" />
      <circle cx="26.35" cy="25" r="3.9" fill={active ? `url(#${id}-code)` : '#FFF'}
        stroke={active ? '#C0E5D0' : undefined} strokeWidth=".45" />
    </svg>
  );
}

function HexPlusIcon({ size = 32 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      stroke="currentColor"
      strokeWidth="4.75"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M32 4.5L55.5 18V46L32 59.5L8.5 46V18L32 4.5Z" />
      <path d="M32 19V45" strokeLinecap="round" />
      <path d="M19 32H45" strokeLinecap="round" />
    </svg>
  );
}

export default function AgentBuilderRail({
  colors,
  workspaceView,
  visibleRailItems,
  moonOrb,
  onShowWorldviewWorkspace,
  onShowCanvasWorkspace,
  onOpenAddAgent,
  onShowKnowledgeWorkspace,
  onShowTradingWorkspace,
  onShowQuantWorkspace,
  onShowAnalystWorkspace,
  onOpenNavigationDrawer,
}: AgentBuilderRailProps) {
  return (
    <aside
      className="h-full flex flex-col items-center gap-3 py-3"
      style={{
        width: 54,
        background: colors.panel,
        borderRight: `1px solid ${colors.border}`,
      }}
    >
      {visibleRailItems.showWorldview ? (
        <button
          type="button"
          title="WorldView"
          aria-label="WorldView"
          data-testid="rail-worldview-button"
          onClick={onShowWorldviewWorkspace}
          className="p-2 rounded"
          style={{ color: workspaceView === 'worldview' ? colors.primary : colors.text }}
        >
          <div
            style={{
              position: 'relative',
              width: 28,
              height: 28,
              borderRadius: '50%',
              overflow: 'visible',
              filter: workspaceView === 'worldview' ? undefined : 'grayscale(1) brightness(1.12)',
              animation: 'builder-orb-float 21s ease-in-out infinite',
              boxShadow: [
                'inset 0 1px 1px rgba(255,255,255,0.12)',
                `0 0 14px ${SOLARPUNK_PALETTE.sea}24`,
                `0 0 26px ${SOLARPUNK_PALETTE.sun}14`,
              ].join(', '),
            }}
          >
            {moonOrb}
          </div>
        </button>
      ) : null}
      <button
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
        className="p-2 rounded"
        style={{ color: workspaceView === 'canvas' ? colors.primary : colors.text }}
      >
        <HexPlusIcon />
      </button>
      {visibleRailItems.showKnowledge ? (
        <button
          title="Graphs"
          aria-label="Graphs"
          data-testid="rail-graphs-button"
          onClick={onShowKnowledgeWorkspace}
          className="p-2 rounded"
          style={{
            color: workspaceView === 'knowledge' ? colors.primary : colors.text,
          }}
        >
          <KnowledgeTriadIcon active={workspaceView === 'knowledge'} />
        </button>
      ) : null}
      {visibleRailItems.showAnalyst && (
        <button type="button" title="Analyst Screener" aria-label="Analyst Screener" data-testid="rail-analyst-button"
          onClick={onShowAnalystWorkspace} className="p-2 rounded"
          style={{ color: workspaceView === 'analyst' ? colors.primary : colors.text }}>
          <WorkspaceIcon workspace="analyst" />
        </button>
      )}
      {visibleRailItems.showTrading ? (
        <button
          title="Trading"
          aria-label="Trading"
          data-testid="rail-trading-button"
          onClick={onShowTradingWorkspace}
          className="p-2 rounded"
          style={{
            color:
              workspaceView === 'trading'
                ? GRAPH_THEME.accent.solar
                : colors.text,
          }}
        >
          <WorkspaceIcon workspace="trading" />
        </button>
      ) : null}
      {visibleRailItems.showQuant ? (
        <button type="button" title="Quant" aria-label="Quant" data-testid="rail-quant-button"
          onClick={onShowQuantWorkspace} className="p-2 rounded"
          style={{ color: workspaceView === 'quant' ? colors.primary : colors.text }}>
          <WorkspaceIcon workspace="quant" />
        </button>
      ) : null}
      <div className="flex-1" />

      <button
        title="Menu"
        aria-label="Menu"
        data-testid="rail-three-lines-button"
        onClick={onOpenNavigationDrawer}
        className="p-2 rounded"
        style={{
          color: colors.text,
          background: 'transparent',
        }}
      >
        <Icon d="M4 7h16M4 12h16M4 17h16" />
      </button>
    </aside>
  );
}
