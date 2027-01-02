/**
 * Entity: Application Shell
 * Relationship: Keeps each glass Inspector mounted above its workspace, restores its docked width and free geometry, and handles dismissal and accessible resizing.
 */
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { graphInspectorPanelStyle } from './graphVisualTokens';
import { WallGrip } from './WallGrip';

type RightGlassDrawerProps = {
  isOpen: boolean;
  title: string;
  onClose: () => void;
  onOpen?: () => void;
  children: React.ReactNode;
  dataTestId?: string;
  defaultWidth?: number;
  minWidth?: number;
  maxWidth?: number;
  storageKey?: string;
  top?: number;
  right?: number;
  bottom?: number;
  zIndex?: number;
  /** Initial height ceiling; a user-resized height then becomes authoritative. */
  maxHeight?: number;
  collapsedLabel?: string | null;
  openAriaLabel?: string;
  compact?: boolean;
  wide?:boolean;
  toggleWide?:()=>void;
  fillHeight?: boolean;
  gripSide?: 'left' | 'right';
  gripPlacement?: 'side' | 'top';
};

type Rect = { left: number; top: number; width: number; height: number };
type Room = { left: number; top: number; right: number; bottom: number };
const handles = ['w', 'e', 'n', 's', 'nw', 'ne', 'sw', 'se'] as const;
type Handle = typeof handles[number];
type Gesture = Handle | 'move';
const labels: Record<Handle, string> = {
  w: 'left', e: 'right', n: 'top', s: 'bottom',
  nw: 'top left', ne: 'top right', sw: 'bottom left', se: 'bottom right',
};
const clamp = (v: number, min: number, max: number) => Math.max(min, Math.min(max, v));

function readPlacement(key?: string): Partial<Rect> {
  if (!key) return {};
  try {
    const saved = JSON.parse(localStorage.getItem(key + '.bounds') || 'null');
    if (saved && Number.isFinite(saved.left) && Number.isFinite(saved.top)) {
      return {
        left: saved.left, top: saved.top,
        width: Number.isFinite(saved.width) && saved.width > 0 ? saved.width : undefined,
        height: Number.isFinite(saved.height) && saved.height > 0 ? saved.height : undefined,
      };
    }
    const width = Number(localStorage.getItem(key));
    if (Number.isFinite(width) && width > 0) return { width };
  } catch { /* Storage can be disabled. Keep the in-memory placement. */ }
  return {};
}

function workspace(panel: HTMLElement) {
  const parent = (panel.offsetParent as HTMLElement | null) ?? panel.parentElement!;
  const viewport = parent.closest<HTMLElement>('[data-companion-visible-viewport="true"]')
    ?? parent.querySelector<HTMLElement>(':scope > [data-companion-visible-viewport="true"]');
  return { parent, viewport };
}

function availableRoom(panel: HTMLElement): Room {
  const { parent, viewport } = workspace(panel);
  const rect = parent.getBoundingClientRect();
  const clip = viewport?.getBoundingClientRect();
  const left = rect.left + parent.clientLeft, top = rect.top + parent.clientTop;
  const width = parent.clientWidth || rect.width || window.innerWidth;
  const height = parent.clientHeight || rect.height || window.innerHeight;
  const x0 = Math.max(0, clip?.width ? clip.left : 0, left) - left;
  const y0 = Math.max(0, clip?.height ? clip.top : 0, top) - top;
  const x1 = Math.min(width, window.innerWidth - left, clip?.width ? clip.right - left : width);
  const y1 = Math.min(height, window.innerHeight - top, clip?.height ? clip.bottom - top : height);
  return {
    left: parent.scrollLeft + x0 + 5, top: parent.scrollTop + y0 + (parent.hasAttribute('data-inspector-canvas')?37:5),
    right: parent.scrollLeft + Math.max(x0 + 11, x1) - 5,
    bottom: parent.scrollTop + Math.max(y0 + 11, y1 - (parent.hasAttribute('data-inspector-canvas') && width<380 ? 74 : 0)) - 5,
  };
}

function handleStyle(edge: Handle): React.CSSProperties {
  const corner = edge.length === 2;
  const horizontal = edge === 'n' || edge === 's';
  return {
    position: 'absolute', zIndex: 3, touchAction: 'none', userSelect: 'none',
    cursor: edge + '-resize', outlineOffset: -2,
    left: edge.includes('w') ? 0 : horizontal ? 14 : undefined,
    right: edge.includes('e') ? 0 : horizontal ? 14 : undefined,
    top: edge.includes('n') ? 0 : !corner && !horizontal ? 14 : undefined,
    bottom: edge.includes('s') ? 0 : !corner && !horizontal ? 14 : undefined,
    width: corner ? 15 : horizontal ? undefined : 6,
    height: corner ? 15 : horizontal ? 6 : undefined,
    background: edge === 'se' ? 'linear-gradient(135deg, transparent 44%, rgba(126,232,226,.35) 50%, transparent 60%)' : undefined,
  };
}

export default function RightGlassDrawer({
  isOpen, title, onClose, onOpen, children, dataTestId, defaultWidth = 420,
  minWidth = 320, maxWidth = 720, storageKey, top = 48, right = 12, bottom = 12,
  zIndex = 30, maxHeight, collapsedLabel, openAriaLabel, wide=false, toggleWide, compact = false, fillHeight = false, gripSide = 'right', gripPlacement = 'side',
}: RightGlassDrawerProps): React.ReactElement {
  const panelRef = useRef<HTMLElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const [pull, setPull] = useState(0);
  const [placement, place] = useState(() => readPlacement(storageKey));
  const [room, setRoom] = useState<Room>({left:5,top:5,right:defaultWidth+5,bottom:430});
  const [natural, measure] = useState({width:defaultWidth,height:0});
  const drag = useRef<{pointer:number; action:Gesture; x:number; y:number; rect:Rect; before:Partial<Rect>} | null>(null);
  function cancelDrag(pointerId?:number) {
    const active=drag.current;
    if (!active || (pointerId!==undefined && active.pointer!==pointerId)) return;
    drag.current=null;
    place(active.before);
  }
  const focusTab = useRef(false);
  const close = useRef(onClose);
  close.current = onClose;

  useLayoutEffect(() => {
    place(readPlacement(storageKey));
    drag.current = null;
  }, [storageKey]);
  useLayoutEffect(() => {
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
  }, [title, storageKey]);

  // Reopening the hex returns to a slim panel. Expansion never changes saved geometry.
  useLayoutEffect(()=>{
    if(!isOpen||!compact)return;
    place(previous=>{
      if((previous.width??defaultWidth)<=defaultWidth)return previous;
      return {height:previous.height,top:previous.top,width:defaultWidth};
    });
  },[isOpen,compact,defaultWidth]);

  // Keep saved dimensions independent of temporary changes in available space.
  useLayoutEffect(() => {
    const panel = panelRef.current;
    if (!panel) return;
    if (!isOpen) {
      cancelDrag();
      if (focusTab.current) {
        const tab = panel.previousElementSibling;
        if (tab instanceof HTMLElement && tab.matches('[data-wall-grip]')) tab.focus({preventScroll:true});
        focusTab.current = false;
      }
      return;
    }
    const {parent, viewport} = workspace(panel);
    const update = () => {
      const r = availableRoom(panel);
      setRoom(old => old.left===r.left && old.right===r.right && old.top===r.top && old.bottom===r.bottom ? old : r);
      const width = panel.offsetWidth, height = panel.offsetHeight;
      if (width && height) measure(old => old.width===width && old.height===height ? old : {width,height});
    };
    update();
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(update) : null;
    observer?.observe(parent);
    observer?.observe(panel);
    if (viewport && viewport!==parent) observer?.observe(viewport);
    window.addEventListener('resize',update);
    window.addEventListener('scroll',update,true);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize',update);
      window.removeEventListener('scroll',update,true);
    };
  }, [isOpen,storageKey]);

  useEffect(() => {
    const panel = panelRef.current;
    if (!isOpen || !panel) return;
    const outside = (event: MouseEvent) => {
      if (drag.current || event.composedPath().includes(panel) || panel.closest('[hidden]')) return;
      const target = event.target;
      // The graph picks or clears its own selection on pointer-up. Its following
      // click must not immediately dismiss the Inspector it just opened.
      if (target instanceof HTMLCanvasElement && panel.parentElement &&
          target.closest('[data-inspector-canvas]') === panel.parentElement) return;
      if (target instanceof Element && target.closest(
        '[data-wall-grip],[data-testid="workspace-chat-resize-handle"],[role="listbox"],[role="option"],[role="menu"],[popover],[data-radix-popper-content-wrapper]'
      )) return;
      close.current();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || panel.closest('[hidden]')) return;
      event.preventDefault();
      focusTab.current = panel.contains(document.activeElement);
      cancelDrag();
      close.current();
    };
    document.addEventListener('click', outside, true);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('click', outside, true);
      document.removeEventListener('keydown', escape);
    };
  }, [isOpen]);

  const roomWidth = room.right-room.left, roomHeight = room.bottom-room.top;
  const minW = Math.min(minWidth,roomWidth), minH = Math.min(100,roomHeight);
  const maxW = Math.min(maxWidth,roomWidth);
  const width = clamp(placement.width ?? (fillHeight ? defaultWidth : natural.width),minW,maxW);
  const availableHeight = Math.max(minH,roomHeight-Math.max(0,top-5)-Math.max(0,bottom-5));
  const height = clamp(placement.height ?? (fillHeight ? availableHeight : natural.height),minH,roomHeight);
  const rect: Rect = wide?{left:room.left,top:Math.max(35,room.top),width:roomWidth,height:Math.max(minH,roomHeight)}:{
    width, height,
    left: clamp(placement.left ?? room.right-width-Math.max(0,right-5),room.left,room.right-width),
    top: clamp(placement.top ?? Math.max(room.top,top),room.top,room.bottom-height),
  };

  function adjust(start:Rect, action:Gesture, dx:number, dy:number): Partial<Rect> {
    if (action==='move') return {...placement,
      left:clamp(start.left+dx,room.left,room.right-start.width),
      top:clamp(start.top+dy,room.top,room.bottom-start.height)};
    const endX=start.left+start.width, endY=start.top+start.height;
    const next:Partial<Rect>={...placement,left:start.left,top:start.top};
    if(action.includes('w')){
      next.left=clamp(start.left+dx,Math.max(room.left,endX-maxW),endX-minW);
      next.width=endX-next.left;
    }
    if(action.includes('e'))next.width=clamp(start.width+dx,minW,Math.min(maxW,room.right-start.left));
    if(action.includes('n')){
      next.top=clamp(start.top+dy,room.top,endY-minH);
      next.height=endY-next.top;
    }
    if(action.includes('s'))next.height=clamp(start.height+dy,minH,room.bottom-start.top);
    return next;
  }

  function commit(next:Partial<Rect>){
    place(next);
    if (!storageKey) return;
    try { localStorage.setItem(storageKey+'.bounds',JSON.stringify(next)); }
    catch { /* In-memory placement remains available on reopen. */ }
  }

  function start(event:React.PointerEvent<HTMLElement>,action:Gesture){
    if(wide&&action==='move')return;
    if(event.button!==0 || event.isPrimary===false || drag.current)return;
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.focus({preventScroll:true});
    event.currentTarget.setPointerCapture?.(event.pointerId);
    drag.current={pointer:event.pointerId,action,x:event.clientX,y:event.clientY,rect,before:placement};
  }
  function track(event:React.PointerEvent<HTMLElement>,finished:boolean){
    const d=drag.current;
    if(!d||event.pointerId!==d.pointer)return;
    event.stopPropagation();
    const dx=event.clientX-d.x,dy=event.clientY-d.y;
    if(!dx&&!dy){
      place(d.before);
      if(finished)drag.current=null;
      return;
    }
    if(finished)drag.current=null;
    if(wide&&d.action!=='move')toggleWide?.();
    const next=adjust(d.rect,d.action,dx,dy);
    if(finished)commit(next);else place(next);
  }
  function keyboard(event:React.KeyboardEvent,action:Gesture){
    const step=event.shiftKey?32:16;
    const dx=event.key==='ArrowLeft'?-step:event.key==='ArrowRight'?step:0;
    const dy=event.key==='ArrowUp'?-step:event.key==='ArrowDown'?step:0;
    if(!dx&&!dy)return;
    event.preventDefault();
    event.stopPropagation();
    if(wide&&action!=='move')toggleWide?.();
    commit(adjust(rect,action,dx,dy));
  }

  return (
    <>
      {!isOpen && onOpen ? (
        <WallGrip side={gripSide} placement={gripPlacement} label={openAriaLabel || `Open ${title}`}
          caption={collapsedLabel === null ? null : collapsedLabel ?? title}
          onToggle={onOpen} onPull={setPull} pull={Math.max(-width,pull)} zIndex={zIndex}/>
      ) : null}
      <aside ref={panelRef} data-film-instrument="" data-material="inspector" data-film-edge="inspector"
        aria-label={title || openAriaLabel || 'Drawer'}
        aria-hidden={!isOpen} inert={!isOpen} data-testid={dataTestId} data-open={isOpen} data-layout="floating"
        onPointerMove={e=>track(e,false)} onPointerUp={e=>track(e,true)}
        onPointerCancel={e=>cancelDrag(e.pointerId)} onLostPointerCapture={e=>cancelDrag(e.pointerId)}
        onKeyDown={event=>{
          if((event.target instanceof Element&&event.target.closest('.cf-editor,.cf-wiki'))||event.key!=='Escape'||event.defaultPrevented||event.nativeEvent.isComposing)return;
          event.preventDefault();event.stopPropagation();
          focusTab.current=true;
          cancelDrag();
          onClose();
        }}
        style={graphInspectorPanelStyle({
          position:'absolute',left:rect.left,top:rect.top,zIndex,
          // Absolute positioning with one horizontal inset makes auto shrink to content.
          width:placement.width==null && !fillHeight?'auto':width,
          minWidth:minW,maxWidth:placement.width==null?clamp(defaultWidth,minW,maxW):maxW,
          height:placement.height==null && !fillHeight?'auto':height,
          maxHeight:placement.height==null?Math.min(availableHeight,maxHeight??availableHeight):roomHeight,
          display:'flex',flexDirection:'column',boxSizing:'border-box',borderRadius:compact?12:16,overflow:'hidden',
          ...(compact && {border:'none',lineHeight:'16px'}),
          ...(wide&&{left:room.left,top:Math.max(35,room.top),width:roomWidth,maxWidth:roomWidth,height:roomHeight,maxHeight:roomHeight}),
          pointerEvents:isOpen?'auto':'none',visibility:isOpen?'visible':'hidden',opacity:isOpen?1:0,
          transition:'opacity var(--app-motion-fast, 140ms) ease-out',
        })}>
        {!compact && <div aria-hidden="true" style={{height:1,flexShrink:0,
          background:'linear-gradient(90deg, transparent, rgba(255,255,255,.42), rgba(255,255,255,.12), transparent)',
          boxShadow:'0 0 14px rgba(255,255,255,.08)'}}/>}
        <div role="button" aria-label="Move panel" aria-roledescription="movable panel header"
          tabIndex={isOpen?0:-1} title="Drag or use arrow keys to move. Escape to close."
          onDoubleClick={toggleWide} onPointerDown={e=>start(e,'move')} onKeyDown={e=>keyboard(e,'move')}
          style={{
            padding:compact?'3px 10px':'10px 16px',flexShrink:0,minHeight:compact?19:36,
            cursor:'move',touchAction:'none',userSelect:'none',outlineOffset:-3,
            borderBottom:compact?'none':'1px solid rgba(126,232,226,.12)',
            background:compact?'transparent':'linear-gradient(110deg, rgba(255,255,255,.055), rgba(255,255,255,.018), transparent 68%)',
            display:'grid',placeItems:'center',
          }}>
          <span aria-hidden="true" style={{display:'block',margin:compact?'2px auto':'5px auto',width:32,height:3,
            background:'var(--app-text-muted, #a7b0ba)',borderRadius:2}}/>
        </div>
        {toggleWide&&<button className="glass-inspector-expand" aria-label={wide?'Restore Inspector':'Expand Inspector'} title={wide?'Restore width':'Expand to read or edit'}
          onClick={toggleWide}>{wide?'↙':'↗'}</button>}
        <div ref={bodyRef} className="dg-inspector-drawer-body"
          style={{padding:compact?'0 5px 8px 10px':'12px',color:'var(--app-text-muted, #A7B0BA)',
            scrollbarWidth:'thin',scrollbarGutter:compact?'stable':undefined,
            scrollbarColor:'rgba(126,232,226,.28) transparent'}}>
          {children}
        </div>
        {handles.map(edge=>
          <div key={edge} role="button" tabIndex={isOpen?0:-1} aria-label={'Resize panel '+labels[edge]}
            title={'Resize '+labels[edge]+' with drag or arrow keys'}
            onPointerDown={e=>start(e,edge)} onKeyDown={e=>keyboard(e,edge)} style={handleStyle(edge)}/>
        )}
      </aside>
    </>
  );
}
