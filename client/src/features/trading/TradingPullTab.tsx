/**
 * Entity: Trading
 * Relationship: Shares the Parametric divider across candle, results and exposure layouts.
 */
import {useRef, type ReactNode, type Ref} from 'react';

export function TradingSplitLayout({children,share,className,layoutRef}:{children:ReactNode;share:number;className?:string;
  layoutRef?:Ref<HTMLDivElement>}){
  return <div ref={layoutRef} className={`trading-split-layout ${className??''}`}
    style={{gridTemplateRows:`minmax(0,${share}fr) 20px minmax(0,${1-share}fr)`}}>{children}</div>;
}

export function TradingPullTab({label,size,room,onResize,onRestore,onStart}:{label:string;size:number;room:number;
  onResize:(size:number,released:boolean)=>void;onRestore:()=>void;onStart?:()=>void}){
  const drag=useRef<{pointer:number;y:number;size:number;moved:boolean}|null>(null);
  return <div className="wb-divider lab-pull-handle" role="separator" tabIndex={0}
    aria-label={label} aria-orientation="horizontal" aria-valuemin={0} aria-valuemax={room} aria-valuenow={size}
    title="Drag to resize or dock either side. Click to restore the split."
    onPointerDown={event=>{
      if(event.button!==0||drag.current)return;
      event.preventDefault();onStart?.();
      drag.current={pointer:event.pointerId,y:event.clientY,size,moved:false};
      event.currentTarget.setPointerCapture?.(event.pointerId);
    }} onPointerMove={event=>{
      const start=drag.current;
      if(!start||start.pointer!==event.pointerId)return;
      const delta=event.clientY-start.y;
      if(Math.abs(delta)>3)start.moved=true;
      if(start.moved)onResize(Math.max(0,Math.min(room,start.size+delta)),false);
    }} onPointerUp={event=>{
      const start=drag.current;
      if(!start||start.pointer!==event.pointerId)return;
      drag.current=null;
      const delta=event.clientY-start.y;
      if(start.moved||Math.abs(delta)>3)onResize(Math.max(0,Math.min(room,start.size+delta)),true);
      else onRestore();
    }} onLostPointerCapture={()=>{drag.current=null;}} onPointerCancel={()=>{drag.current=null;}}
    onKeyDown={event=>{
      if(['Enter',' ','Home'].includes(event.key)){event.preventDefault();onRestore();}
      else if(event.key==='ArrowUp'||event.key==='ArrowDown'){
        event.preventDefault();onStart?.();
        const up=event.key==='ArrowUp';
        onResize(event.ctrlKey?(up?0:room):Math.max(0,Math.min(room,size+(up?-16:16))),true);
      }
    }}><span/></div>;
}
