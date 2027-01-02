/**
 * Entity: Trading
 * Relationship: Shares the pull tab across Trading layouts and preserves the chart and sheet split in workspaces without saved setups.
 */
import {useEffect, useLayoutEffect, useRef, useState, type ReactNode, type Ref} from 'react';

const dividerHeight = 20;
const midpoint = .5;

export function TradingSplitLayout({children,share,className,layoutRef}:{children:ReactNode;share:number;className?:string;
  layoutRef?:Ref<HTMLDivElement>}){
  return <div ref={layoutRef} className={`trading-split-layout ${className??''}`}
    style={{gridTemplateRows:`minmax(0,${share}fr) ${dividerHeight}px minmax(0,${1-share}fr)`}}>{children}</div>;
}

export function TradingWorkspaceSplit({chart, sheet, label, storageKey, defaultShare = midpoint}: {
  chart: ReactNode; sheet: ReactNode; label: string; storageKey: string; defaultShare?: number;
}) {
  const layout = useRef<HTMLDivElement>(null);
  const lastSplit = useRef(defaultShare);
  const [room, setRoom] = useState(1);
  const [share, setShare] = useState(defaultShare);

  useLayoutEffect(() => {
    lastSplit.current = defaultShare;
    let initial = lastSplit.current;
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) ?? 'null');
      if (Number.isFinite(saved?.split) && saved.split > 0 && saved.split < 1) lastSplit.current = saved.split;
      initial = Number.isFinite(saved?.share) && saved.share >= 0 && saved.share <= 1 ? saved.share : lastSplit.current;
    } catch { /* The split still works with storage disabled. */ }
    setShare(initial);
  }, [storageKey]);

  useLayoutEffect(() => {
    const element = layout.current;
    if (!element) return;
    const measure = () => setRoom(Math.max(1, element.clientHeight - dividerHeight));
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  function resize(next: number, released: boolean) {
    setShare(next);
    if (!released) return;
    if (next > 0 && next < 1) lastSplit.current = next;
    try { localStorage.setItem(storageKey, JSON.stringify({share: next, split: lastSplit.current})); }
    catch { /* Keep the in-memory split. */ }
  }

  return <TradingSplitLayout layoutRef={layout} share={share}>
    <div className="trading-split-chart" inert={share === 0}>{chart}</div>
    <TradingPullTab label={label} size={Math.round(share * room)} room={room}
      onResize={(size, released) => resize(size / room, released)}
      onRestore={() => resize(lastSplit.current, true)} />
    <div className="trading-split-sheet" inert={share === 1}>{sheet}</div>
  </TradingSplitLayout>;
}

export function TradingPullTab({label,size,room,onResize,onRestore,onStart,hint,grab}:{label:string;size:number;room:number;
  onResize:(size:number,released:boolean)=>void;onRestore:()=>void;onStart?:()=>void;hint?:string;grab?:boolean}){
  const drag=useRef<{pointer:number;y:number;size:number;moved:boolean}|null>(null);
  const latest=useRef({room,onResize,onRestore,grab});
  latest.current={room,onResize,onRestore,grab};
  const [dragging,setDragging]=useState(false);

  // Pointer capture is not dependable in every embedded webview. Keep the
  // gesture on the window once it starts so the handle keeps tracking the
  // pointer outside the divider and still releases cleanly.
  useEffect(()=>{
    const move=(event:PointerEvent)=>{
      const start=drag.current;
      if(!start||start.pointer!==event.pointerId)return;
      const delta=event.clientY-start.y;
      if(Math.abs(delta)>3)start.moved=true;
      if(start.moved){const next=latest.current;next.onResize(
        Math.max(0,Math.min(next.room,start.size+(next.grab?-delta:delta))),false);}
    };
    const up=(event:PointerEvent)=>{
      const start=drag.current;
      if(!start||start.pointer!==event.pointerId)return;
      drag.current=null;setDragging(false);
      window.getSelection()?.removeAllRanges();
      const {room:limit,onResize:resize,onRestore:restore,grab:invert}=latest.current;
      const delta=event.clientY-start.y;
      if(start.moved||Math.abs(delta)>3)resize(
        Math.max(0,Math.min(limit,start.size+(invert?-delta:delta))),true);
      else restore();
    };
    const cancel=(event:PointerEvent)=>{
      if(drag.current?.pointer!==event.pointerId)return;
      drag.current=null;setDragging(false);
    };
    window.addEventListener('pointermove',move);
    window.addEventListener('pointerup',up);
    window.addEventListener('pointercancel',cancel);
    return()=>{
      window.removeEventListener('pointermove',move);
      window.removeEventListener('pointerup',up);
      window.removeEventListener('pointercancel',cancel);
    };
  },[]);

  return <div className="wb-divider lab-pull-handle" role="separator" tabIndex={0}
    data-dragging={dragging||undefined}
    aria-label={label} aria-orientation="horizontal" aria-valuemin={0} aria-valuemax={room} aria-valuenow={size}
    title={hint??"Drag to resize or dock either side. Click to restore the split."}
    onPointerDown={event=>{
      if(event.button!==0||drag.current)return;
      event.preventDefault();event.stopPropagation();onStart?.();
      drag.current={pointer:event.pointerId,y:event.clientY,size,moved:false};
      setDragging(true);
      event.currentTarget.focus({preventScroll:true});
      try{event.currentTarget.setPointerCapture?.(event.pointerId);}catch{/* Window tracking remains active. */}
    }}
    onKeyDown={event=>{
      if(['Enter',' ','Home'].includes(event.key)){event.preventDefault();onRestore();}
      else if(event.key==='ArrowUp'||event.key==='ArrowDown'){
        event.preventDefault();onStart?.();
        const up=event.key==='ArrowUp';
        onResize(event.ctrlKey?(up?0:room):Math.max(0,Math.min(room,size+(up?-16:16))),true);
      }
    }}><span/></div>;
}
