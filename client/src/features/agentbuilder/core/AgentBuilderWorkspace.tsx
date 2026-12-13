/**
 * Entity: Agent Builder
 * Relationship: Lays out Main, the canvas and drawer and places the same rail in the optional Joomla module position.
 * Entity: Main Chat
 * Relationship: Keeps Main mounted in a full-height glass wall with a draggable divider and a docked restore tab.
 * Entity: Creative Canvas
 * Relationship: Retains the Home editor and moves the visible workspace between independently rendered publication, graph and Screener destinations.
 * Entity: Card Topology
 * Relationship: This file keeps one saved Card canvas mounted in the companion pane while the Main pane is resized.
 * Entity: Agent Canvas
 * Relationship: Positions the Card canvas beside Main and keeps its working width stable as the visible pane narrows.
 * Entity: Project Knowledge Graph
 * Relationship: This file gives the Project graph companion its bounded viewport and collision behavior without owning graph data.
 */

import { useEffect, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { GraphPaperBackground } from '../../../components/graph/GraphCanvasChrome';
import { mainWallStyle } from '../../../components/graph/graphVisualTokens';
import { WallGrip, wallTransition } from '../../../components/graph/WallGrip';

type AgentBuilderWorkspaceProps = {
  rail: ReactNode;
  workspaceShellRef: RefObject<HTMLDivElement | null>;
  workspaceView: string;
  surfaceName: string;
  chatPanelWidth: number;
  chatMinWidth: number;
  chat: ReactNode;
  home?: ReactNode;
  onToggleChat?: () => void;
  splitterActive: boolean;
  onSplitterPointerEnter: () => void;
  onSplitterPointerLeave: () => void;
  onSplitterPointerDown: (event: PointerEvent<HTMLDivElement>) => void;
  companionMinWidth: number;
  companionContentMinWidth: number;
  companionOverlayWidth: number;
  companionViewportWidth: number;
  companionVisibleWidth: number;
  canvas: ReactNode;
  companion: ReactNode;
  drawer: ReactNode;
};

export default function AgentBuilderWorkspace({
  rail,
  workspaceShellRef,
  workspaceView,
  surfaceName,
  chatPanelWidth,
  chatMinWidth,
  chat,
  home,
  onToggleChat,
  splitterActive,
  onSplitterPointerEnter,
  onSplitterPointerLeave,
  onSplitterPointerDown,
  companionMinWidth,
  companionContentMinWidth,
  companionOverlayWidth,
  companionViewportWidth,
  companionVisibleWidth,
  canvas,
  companion,
  drawer,
}: AgentBuilderWorkspaceProps) {
  const railSlot = document.getElementById('project-rail');
  const companionUnderMain = companionOverlayWidth > 0;
  const [pull, setPull] = useState(0);
  const wallOpen = chatPanelWidth > 0;
  const revealing = !wallOpen && pull > 0;
  const lastWidth = useRef(chatPanelWidth || chatMinWidth);
  if (wallOpen) lastWidth.current = chatPanelWidth;
  const travel = Math.max(-lastWidth.current, Math.min(pull, lastWidth.current));
  const transition = wallTransition(wallOpen, Boolean(pull || splitterActive));
  const companionRef=useRef<HTMLDivElement>(null);
  const lastWorkspace=useRef(workspaceView);
  useEffect(()=>{
    const node=companionRef.current;
    const previous=lastWorkspace.current;lastWorkspace.current=workspaceView;
    if(!node?.animate||previous===workspaceView||window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)return;
    const zones:Record<string,readonly [number,number]>={home:[0,0],knowledge:[0,-1],hedger:[1,0]};
    const from=zones[previous],to=zones[workspaceView];
    const motion=from && to ? node.animate([
      {transform:`translate(${(to[0]-from[0])*11}%,${(to[1]-from[1])*10}%) scale(.92)`,opacity:.32},
      {transform:'none',opacity:1}
    ],{duration:690,easing:'cubic-bezier(.2,.68,.18,1)'}) :
      node.animate([{transform:'translateY(9px) scale(.985)',opacity:.82},{transform:'none',opacity:1}],
        {duration:360,easing:'cubic-bezier(.18,.74,.2,1)'});
    const cancel=()=>motion.cancel();
    node.addEventListener('pointerdown',cancel,{once:true});
    return()=>{node.removeEventListener('pointerdown',cancel);cancel()};
  },[workspaceView]);
  return (
    <>
      <div className="flex flex-1 overflow-hidden min-h-0 min-w-0">
        {railSlot ? createPortal(rail, railSlot) : rail}
        <div
          ref={workspaceShellRef}
          className="flex flex-1 overflow-hidden min-h-0 min-w-0"
          style={{ position: 'relative',
            '--main-edge': `${workspaceView === 'chat' ? 0 : chatPanelWidth + 10}px`,
          } as CSSProperties}
        >
          <GraphPaperBackground />
          <div
            data-testid="workspace-large-region"
            data-surface={surfaceName}
            data-main-over-companion={companionUnderMain ? 'true' : undefined}
            className="h-full min-w-0 relative"
            style={{
              ...mainWallStyle,
              zIndex: 2, overflow: 'hidden', boxSizing: 'border-box',
              ...(workspaceView === 'chat' ? { width: '100%', minWidth: 0, flex: '1 1 auto' } : {
                width: lastWidth.current,
                visibility: wallOpen || revealing ? 'visible' as const : 'hidden' as const,
                minWidth: Math.min(chatMinWidth, chatPanelWidth), flex: '0 0 auto',
                position: wallOpen ? 'relative' as const : 'absolute' as const,
                pointerEvents: wallOpen ? 'auto' as const : 'none' as const,
                opacity: wallOpen || revealing ? 1 : 0, transition,
                transform: `translateX(${travel - (wallOpen ? 0 : lastWidth.current)}px)`,
              }),
            }}
          >
            <div style={{position:'relative',height:'100%',minHeight:0}}>{chat}</div>
          </div>
          {workspaceView !== 'chat' ? (
            <div
              data-testid="workspace-chat-resize-handle"
              aria-label="Resize chat panel"
              title={chatPanelWidth ? "Drag to resize · double-click to retract chat" : "Pull right or double-click to restore chat"}
              role="separator"
              aria-orientation="vertical"
              aria-valuenow={chatPanelWidth}
              aria-valuemax={Math.max(chatPanelWidth,chatPanelWidth+companionVisibleWidth)}
              tabIndex={0}
              onDoubleClick={onToggleChat}
              onKeyDown={event=>{
                if (event.key==='Enter'||event.key===' ') {event.preventDefault();onToggleChat?.()}
              }}
              onPointerEnter={onSplitterPointerEnter}
              onPointerLeave={onSplitterPointerLeave}
              onPointerDown={onSplitterPointerDown}
              style={{
                width: 10,
                height: '100%',
                cursor: 'col-resize',
                flexShrink: 0,
                position: 'relative',
                zIndex: 3, touchAction: 'none', userSelect: 'none',
                boxSizing: 'border-box',
                borderLeft: `1px solid ${splitterActive ? 'rgba(79,162,173,.34)' : 'rgba(79,162,173,.18)'}`,
                borderRight: `1px solid rgba(255,255,255,${splitterActive ? '.16' : '.06'})`,
                boxShadow: splitterActive ? 'inset 0 0 0 1px rgba(79,162,173,.16), 0 0 10px rgba(79,162,173,.12)' : 'none',
                background: 'linear-gradient(90deg, rgba(79,162,173,.05), rgba(255,255,255,.09), rgba(79,162,173,.05))',
                transition: 'border-color 120ms ease, box-shadow 120ms ease',
              }}
            >
              {wallOpen && <span aria-hidden="true" style={{ position: 'absolute', top: '50%', left: 2,
                width: 4, height: 30, borderRadius: 5, transform: 'translateY(-50%)', pointerEvents: 'none',
                background: splitterActive ? '#a2d6d7' : '#a5afb369' }} />}
            </div>
          ) : null}
          {workspaceView !== 'chat' && !wallOpen && onToggleChat && (
            <WallGrip side="left" label="Show Main" pull={travel}
              onToggle={onToggleChat} onPull={setPull} zIndex={32} />
          )}
          {workspaceView !== 'chat' ? (
            <div
              data-testid="workspace-companion-clip"
              data-companion-visible-viewport="true"
              data-companion-min-width={companionMinWidth}
              data-companion-overlay-width={companionOverlayWidth}
              data-companion-viewport-width={companionViewportWidth}
              data-companion-visible-width={companionVisibleWidth}
              className="h-full flex-1 min-w-0 relative"
              style={{ minWidth: 0, overflow: 'visible', zIndex: 0 }}
            >
              <div
                data-testid="workspace-companion-content"
                ref={companionRef}
                className="h-full relative"
                style={{
                  position: 'absolute',
                  top: 0,
                  bottom: 0,
                  // Stay physically adjacent to Main until the surface-specific
                  // collision edge is reached. After that, hold the companion
                  // at that edge while Main covers only its underplane.
                  left: -companionOverlayWidth,
                  width: companionViewportWidth,
                  minWidth: companionContentMinWidth,
                  paddingInlineStart: workspaceView === 'quant' ? companionOverlayWidth : undefined,
                }}
              >
                {home && <div hidden={workspaceView!=='home'} style={{position:'absolute',inset:0}}>{home}</div>}
                {workspaceView === 'canvas' ? canvas : workspaceView === 'home' && home ? null : companion}
              </div>
            </div>
          ) : null}
          {drawer}
        </div>
      </div>
    </>
  );
}
