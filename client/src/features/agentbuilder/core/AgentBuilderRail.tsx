/**
 * Entity: Agent Builder
 * Relationship: Renders the persistent rail, shares its glyphs with the Card canvas and routes destinations to existing workspace owners.
 */

import { WorldcyclerOrb } from './BuilderRailWorldView';
import type { ProfessionalIcon } from '../rail/railVisibility';
import { useId, useState, type ReactNode } from 'react';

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
  showHedger?: boolean;
  showDesigner?: boolean;
};

type AgentBuilderRailProps = {
  colors: RailColors;
  workspaceView: string;
  visibleRailItems: RailVisibility;
  moonOrb: ReactNode;
  identities?: Readonly<Record<string, { icon?: ProfessionalIcon; color?: string }>>;
  onShowWorldviewWorkspace: () => void;
  onShowCanvasWorkspace: () => void;
  onShowHomeWorkspace?: () => void;
  projectSiteLogo?: string;
  onOpenAddAgent: () => void;
  onShowKnowledgeWorkspace: () => void;
  onShowTradingWorkspace: () => void;
  onShowQuantWorkspace?: () => void;
  onShowAnalystWorkspace?: () => void;
  onShowHedgerWorkspace?: () => void;
  onShowDesignerWorkspace?: () => void;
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

const professionalPaths = {
  draft: 'M12 3v4m0 0L5 21m7-14 7 14M8 15h8',
  shield: 'M12 3 4 6v5c0 5 3 8 8 10 5-2 8-5 8-10V6z',
  book: 'M12 6v15M3 4c4 0 6 1 9 3 3-2 5-3 9-3v15c-4 0-6 0-9 2-3-2-5-2-9-2z',
  building: 'M5 21V4h14v17M3 21h18M9 8h1m4 0h1m-6 4h1m4 0h1m-4 9v-5h2v5',
  code: 'm8 6-6 6 6 6m8-12 6 6-6 6m-3-14-2 16',
  home: 'm3 10 9-7 9 7M5 9v12h14V9m-9 12v-7h4v7',
  person: 'M20 21a8 8 0 0 0-16 0m12-13a4 4 0 1 1-8 0 4 4 0 0 1 8 0z',
};

export function ProfessionalGlyph({ icon, size = 22, active = false, inheritColor = false }: { icon: ProfessionalIcon; size?: number; active?: boolean; inheritColor?: boolean }) {
  if (icon === 'presenter') return <PresentationMark size={size} />;
  if (icon === 'hedger' || icon === 'designer') {
    const selectedColor = icon === 'hedger' ? '#58BDC7' : '#E8AD58';
    return <svg xmlns="http://www.w3.org/2000/svg" width={size} height={size} viewBox="0 0 24 24" fill="none"
      aria-hidden="true" data-professional-icon={icon} color={inheritColor ? 'inherit' : active ? selectedColor : '#EEEEEE'}>
      {icon === 'hedger'
        ? <path d="M3 6 H11 L21 18 H13 M3 18 H11 L21 6 H13" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
        : <g stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="5" />
          <path d="M12 1 V4 M12 20 V23 M1 12 H4 M20 12 H23 M4 4 L6 6 M18 18 L20 20 M4 20 L6 18 M18 6 L20 4" />
        </g>}
    </svg>;
  }
  return <span aria-hidden="true" data-professional-icon={icon} style={{ display: 'inline-flex' }}>
    {icon === 'worldview' ? <WorldcyclerOrb size={size} />
      : icon === 'analyst' || icon === 'trading' || icon === 'quant'
      ? <WorkspaceIcon workspace={icon} size={size} />
      : <Icon d={professionalPaths[icon]} size={size} />}
  </span>;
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

function ProjectMark({ active, src }: { active: boolean; src?: string }) {
  const [failed, setFailed] = useState<string>();
  if (src && src !== failed) return <img src={src} width={28} height={28} alt=""
    style={{ width:28, height:28, objectFit:'contain' }} onError={() => setFailed(src)} />;
  return <PresentationMark size={28} background="#050607"
    ring={active ? '#ffbe81' : '#e5e5e5'} lines={active ? '#fff4e9' : '#e5e5e5'} />;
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
  identities = {},
  onShowWorldviewWorkspace,
  onShowCanvasWorkspace,
  onShowHomeWorkspace,
  projectSiteLogo,
  onOpenAddAgent,
  onShowKnowledgeWorkspace,
  onShowTradingWorkspace,
  onShowQuantWorkspace,
  onShowAnalystWorkspace,
  onShowHedgerWorkspace,
  onShowDesignerWorkspace,
  onOpenNavigationDrawer,
}: AgentBuilderRailProps) {
  const moduleMark = import.meta.env.MODE === 'joomla'
    ? document.getElementById('project-rail')?.dataset.mark : undefined;
  return (
    <aside
      className="h-full flex flex-col items-center gap-3 py-3"
      style={{
        width: 54, flexShrink: 0, overflowY: 'auto', overflowX: 'hidden',
        background: colors.panel,
        borderRight: `1px solid ${colors.border}`,
      }}
    >
      {onShowHomeWorkspace && (
        <button type="button" className="p-2 rounded" title="Project Home" aria-label="Project Home"
          aria-pressed={workspaceView === 'home'} onClick={onShowHomeWorkspace}
          style={{ color: workspaceView === 'home' ? colors.primary : colors.text }}>
          <ProjectMark active={workspaceView === 'home'} src={moduleMark || projectSiteLogo} />
        </button>
      )}
      {visibleRailItems.showWorldview ? (
        <button
          type="button"
          title="Open WorldView"
          aria-label="WorldView"
          data-testid="rail-worldview-button"
          onClick={onShowWorldviewWorkspace}
          className="p-2 rounded"
          style={{ color: workspaceView === 'worldview' ? identities.worldview?.color ?? colors.primary : colors.text }}
        >
          <div
            style={{
              position: 'relative',
              width: 28,
              height: 28,
              borderRadius: '50%',
              overflow: 'visible',
              filter: workspaceView === 'worldview' ? undefined : 'grayscale(1) brightness(1.20) contrast(1.16)',
              boxShadow: [
                'inset 0 1px 1px rgba(255,255,255,0.12)',
                `0 0 14px ${SOLARPUNK_PALETTE.sea}24`,
                `0 0 26px ${SOLARPUNK_PALETTE.sun}14`,
              ].join(', '),
            }}
          >
            {identities.worldview?.icon && identities.worldview.icon !== 'worldview' ? <ProfessionalGlyph icon={identities.worldview.icon} size={28} /> : moonOrb}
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
        <button type="button" title="Analyst" aria-label="Analyst" data-testid="rail-analyst-button"
          onClick={onShowAnalystWorkspace} className="p-2 rounded"
          style={{ color: workspaceView === 'analyst' ? identities.analyst?.color ?? colors.primary : colors.text }}>
          <ProfessionalGlyph icon={identities.analyst?.icon ?? 'analyst'} />
        </button>
      )}
      {visibleRailItems.showHedger && onShowHedgerWorkspace && (
        <button type="button" title="Hedger Screener" aria-label="Hedger Screener" aria-pressed={workspaceView === 'hedger'}
          data-testid="rail-hedger-button" className="p-2 rounded" onClick={onShowHedgerWorkspace}>
          <ProfessionalGlyph icon="hedger" active={workspaceView === 'hedger'} />
        </button>
      )}
      {visibleRailItems.showDesigner && onShowDesignerWorkspace && (
        <button type="button" title="Designer" aria-label="Designer" aria-pressed={workspaceView === 'designer'}
          className="p-2 rounded" onClick={onShowDesignerWorkspace}>
          <ProfessionalGlyph icon={identities.designer?.icon ?? 'designer'} active={workspaceView === 'designer'} />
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
                ? identities.trading?.color ?? GRAPH_THEME.accent.solar
                : colors.text,
          }}
        >
          <ProfessionalGlyph icon={identities.trading?.icon ?? 'trading'} />
        </button>
      ) : null}
      {visibleRailItems.showQuant ? (
        <button type="button" title="Quant" aria-label="Quant" data-testid="rail-quant-button"
          onClick={onShowQuantWorkspace} className="p-2 rounded"
          style={{ color: workspaceView === 'quant' ? identities.quant?.color ?? colors.primary : colors.text }}>
          <ProfessionalGlyph icon={identities.quant?.icon ?? 'quant'} />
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
