/**
 * Entity: Creative Canvas
 * Relationship: Edits and presents Project reports, including timed video previews, SVG drawings, diagrams and nested slides.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type PointerEvent, type DragEvent, type KeyboardEvent } from 'react';
import { ReactFlow, type ReactFlowInstance, type Viewport } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import RightGlassDrawer from '../../../components/graph/RightGlassDrawer';
import { GraphNavigationControls, GraphPaperBackground } from '../../../components/graph/GraphCanvasChrome';
import { GRAPH_THEME } from '../../../components/graph/graphVisualTokens';
import { applicationApiUrl, applicationFetch } from '../../../lib/applicationApi';
import DOMPurify from 'dompurify';
import { BookChart, type BookReader } from './BookChart';
import MarketStory from './MarketStory';
import { safeSvg, diagramSvg, type Story } from './storyRenderer';

export type Frame = { seconds?: number; caption?: string; transition?: 'turn' | 'cut' | 'fade'; inPresentation?: boolean; id: string; parentId: string | null; name: string; x: number; y: number; width: number; height: number; rotation: number };
export type CanvasObject = { id: string; type: 'text' | 'image' | 'pdf' | 'svg' | 'diagram' | 'book'; symbol?:string; bookId?:string|null; pageKey: string; frameId: string | null; x: number; y: number; width: number; height: number; rotation: number; font: string; fontSize: number; color: string; bold: boolean; italic: boolean; align: 'left' | 'center' | 'right'; mediaName?: string };
type CanvasWire = { id: string; source: string; target: string; color: 'blue' | 'orange'; order?: number; relationshipPageKey?: string };
type Layout = { frames: Frame[]; objects: CanvasObject[]; wires: CanvasWire[] };
export type CanvasPage = { text: string; html: string; baseRevision: number | null; dirty?: boolean; saving?: boolean; error?: string };
type Camera = Viewport & { angle: number };
type Point = { x: number; y: number };
function turn(p: Point, degrees: number): Point {
  const a = degrees * Math.PI / 180;
  return { x: p.x * Math.cos(a) - p.y * Math.sin(a), y: p.x * Math.sin(a) + p.y * Math.cos(a) };
}
type Selection = { type: 'frame' | 'object' | 'wire'; id: string } | null;
type Wand = 'select' | 'bracket' | 'text' | 'image' | 'pdf' | 'svg' | 'diagram' | 'shape' | 'blue-wire' | 'orange-wire';
type ShapeKind = 'rectangle' | 'circle' | 'line';
type Gesture = { kind: 'draw-frame' | 'move' | 'resize' | 'rotate'; start: { x: number; y: number }; selection: Selection; layout: Layout; corner?: string };
const MIN_ZOOM = .002;
const MAX_ZOOM = 4096;
const EMPTY: Layout = { frames: [], objects: [], wires: [] };
const TOOLS: Array<{ wand: Wand; label: string }> = [
  { wand: 'select', label: 'Select' },
  { wand: 'bracket', label: 'Draw slide frame' },
  { wand: 'text', label: 'Text' },
  { wand: 'image', label: 'Image' },
  { wand: 'pdf', label: 'PDF' },
  { wand: 'svg', label: 'SVG drawing' },
  { wand: 'diagram', label: 'Diagram' },
  { wand: 'shape', label: 'Shape' },
  { wand: 'blue-wire', label: 'Blue reading wire' },
  { wand: 'orange-wire', label: 'Orange relationship wire' },
];
const MEDIA_TYPES: Record<string,string> = {'image/png':'png','image/jpeg':'jpg','image/gif':'gif','image/webp':'webp','application/pdf':'pdf'};
const SHAPE_SVGS: Record<ShapeKind,string> = {
  rectangle: '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" viewBox="0 0 320 180"><rect x="10" y="10" width="300" height="160" rx="16" fill="none" stroke="#d7dce2" stroke-width="3"/></svg>',
  circle: '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" viewBox="0 0 320 180"><circle cx="160" cy="90" r="68" fill="none" stroke="#d7dce2" stroke-width="3"/></svg>',
  line: '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" viewBox="0 0 320 180"><line x1="20" y1="90" x2="300" y2="90" stroke="#d7dce2" stroke-width="3" stroke-linecap="round"/></svg>',
};

function canvasToolButtonStyle(selected: boolean, color = '#d0d5db'): React.CSSProperties {
  return {
    display: 'grid', placeItems: 'center', width: 40, height: 40, padding: 0,
    borderRadius: 8, border: `1px solid ${selected ? 'rgba(225,230,236,.62)' : 'rgba(197,205,214,.16)'}`,
    background: selected ? 'rgba(226,231,236,.11)' : 'rgba(226,231,236,.025)',
    color, cursor: 'pointer', boxShadow: 'inset 0 1px 0 rgba(255,255,255,.035)',
  };
}

function canvasHandleStyle(): React.CSSProperties {
  return { border: '1px solid rgba(220,225,231,.48)', color: '#e0e4e9', background: 'rgba(20,24,28,.82)', borderRadius: 7, cursor: 'pointer' };
}

const propertyLabelStyle: React.CSSProperties = { display: 'grid', gap: 4, color: '#aeb6bf', fontSize: 11 };
const propertyInputStyle: React.CSSProperties = { width: '100%', boxSizing: 'border-box', border: '1px solid rgba(197,205,214,.18)', borderRadius: 6, background: 'rgba(10,13,17,.45)', color: '#e2e6ea', padding: '6px 8px', fontSize: 12 };
const propertyButtonStyle: React.CSSProperties = { border: '1px solid rgba(197,205,214,.18)', borderRadius: 6, background: 'rgba(226,231,236,.035)', color: '#cbd1d8', padding: '6px 8px', fontSize: 11, cursor: 'pointer' };

function canvasErrorMessage(raw: string): string {
  if (raw === 'mediawiki_not_configured') return 'MediaWiki login is not configured. This Wiki revision or upload was not saved.';
  if (raw === 'mediawiki_login_failed') return 'MediaWiki rejected its configured account. This Wiki revision or upload was not saved.';
  if (raw === 'mediawiki_upload_denied') return 'MediaWiki denied the upload. The canvas file was not saved.';
  if (raw.startsWith('mediawiki_')) return 'MediaWiki could not complete this request. The canvas content was not saved.';
  if (raw === 'Canvas storage unavailable') return 'Canvas storage is unavailable. Layout changes are not saved.';
  if (raw === 'Canvas save failed.') return 'Canvas layout could not be saved.';
  return raw;
}

function ToolGlyph({ wand }: { wand: Wand }) {
  const stroke = wand === 'blue-wire' ? '#67b7e2' : wand === 'orange-wire' ? '#e9a554' : '#cbd1d8';
  const common = { fill: 'none', stroke, strokeWidth: 1.7, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };
  const paths: Record<Wand, React.ReactNode> = {
    select: <path d="M5 4v15l4-4 3 5 2-1-3-5 6-1z" {...common} />,
    bracket: <path d="M8 4H4v5M16 4h4v5M20 15v5h-4M8 20H4v-5" {...common} />,
    text: <><path d="M5 5h14M12 5v14M8 19h8" {...common} /></>,
    image: <><rect x="3.5" y="4.5" width="17" height="15" rx="2" {...common} /><circle cx="9" cy="10" r="1.4" {...common} /><path d="m5 17 5-5 3 3 2-2 4 4" {...common} /></>,
    pdf: <><path d="M6 3.5h8l4 4v13H6zM14 3.5v4h4" {...common} /><path d="M8.5 16v-5h2a1.5 1.5 0 0 1 0 3h-2m5-3v5m0-5h1a2.5 2.5 0 0 1 0 5h-1" {...common} /></>,
    svg: <><path d="M4 17c3-9 5-9 8 0s5 9 8-1" {...common} /><circle cx="4" cy="17" r="1.4" {...common} /><circle cx="20" cy="16" r="1.4" {...common} /></>,
    diagram: <path d="M9 3h6v5H9zM3 16h6v5H3zm12 0h6v5h-6zM12 8v4m-6 4v-4h12v4" {...common}/>,
    shape: <><rect x="3.5" y="4" width="8" height="7" rx="1" {...common} /><circle cx="16.5" cy="15.5" r="4" {...common} /></>,
    'blue-wire': <><path d="M5 12c3-7 11-7 14 0-3 7-11 7-14 0Z" {...common} /><circle cx="5" cy="12" r="1.5" fill={stroke} /><circle cx="19" cy="12" r="1.5" fill={stroke} /></>,
    'orange-wire': <><path d="M5 12h14" {...common} /><circle cx="5" cy="12" r="2" fill={stroke} /><circle cx="12" cy="12" r="2" fill="#33281b" stroke={stroke} /><circle cx="19" cy="12" r="2" fill={stroke} /></>,
  };
  return <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24">{paths[wand]}</svg>;
}

function localToWorld(x: number, y: number, parent: Frame | undefined, frames: Frame[]): {x:number;y:number} {
  if (!parent) return {x,y};
  const a=parent.rotation*Math.PI/180;
  const p={x:parent.x+x*Math.cos(a)-y*Math.sin(a),y:parent.y+x*Math.sin(a)+y*Math.cos(a)};
  return localToWorld(p.x,p.y,frames.find(f=>f.id===parent.parentId),frames);
}
function frameWorld(frame: Frame, frames: Frame[]): {x:number;y:number;rotation:number} {
  if (!frame.parentId) return {x:frame.x,y:frame.y,rotation:frame.rotation};
  const parent=frames.find(f=>f.id===frame.parentId);
  if (!parent) return {x:frame.x,y:frame.y,rotation:frame.rotation};
  const pos=localToWorld(frame.x,frame.y,parent,frames), outer=frameWorld(parent,frames);
  return {x:pos.x,y:pos.y,rotation:frame.rotation+outer.rotation};
}
function objectWorld(object: CanvasObject, frames: Frame[]) {
  if (!object.frameId) return {x:object.x,y:object.y,rotation:object.rotation};
  const parent=frames.find(f=>f.id===object.frameId);
  if (!parent) return {x:object.x,y:object.y,rotation:object.rotation};
  const pos=localToWorld(object.x,object.y,parent,frames), outer=frameWorld(parent,frames);
  return {x:pos.x,y:pos.y,rotation:object.rotation+outer.rotation};
}
function positionInParent(point:{x:number;y:number},parentId:string|null,frames:Frame[]) {
  if(!parentId)return point;const parent=frames.find(f=>f.id===parentId);if(!parent)return point;const world=frameWorld(parent,frames),a=-world.rotation*Math.PI/180;
  const x=point.x-world.x,y=point.y-world.y;return{x:x*Math.cos(a)-y*Math.sin(a),y:x*Math.sin(a)+y*Math.cos(a)};
}
function frameAtPoint(point:{x:number;y:number},frames:Frame[]):string|null {
  return [...frames].filter(frame=>{const local=positionInParent(point,frame.id,frames);return local.x>=0&&local.y>=0&&local.x<=frame.width&&local.y<=frame.height})
    .sort((a,b)=>a.width*a.height-b.width*b.height)[0]?.id??null;
}

export default function HomeCanvas({ projectId, active=true, homeVisit=0, bookReader, placement, onPlaced }: {
  homeVisit?:number;
  bookReader?:BookReader;
  placement?:{bookId:string;symbol:string;latest:boolean};
  onPlaced?:()=>void;
  projectId: string;
  active?: boolean;
}) {
  const endpoint = `/api/projects/${encodeURIComponent(projectId)}/creative-canvas`;
  const cameraKey=`liquidaity.home-canvas.camera.${projectId}`;
  const [viewport,setViewport]=useState<Camera>(()=>{try{const value=JSON.parse(localStorage.getItem(cameraKey)||'null');if(value&&[value.x,value.y,value.zoom].every(Number.isFinite)&&value.zoom>=MIN_ZOOM&&value.zoom<=MAX_ZOOM)return {...value,angle:Number.isFinite(value.angle)?value.angle:0}}catch{}return{x:0,y:0,zoom:1,angle:0}});
  // Author in screen-sized increments at any magnification. Store unrounded world coordinates.
  const unit=1/Math.max(1,viewport.zoom);
  const paperZoom=viewport.zoom/Math.pow(4,Math.floor(Math.log(viewport.zoom*2)/Math.log(4)));
  const [layout,setLayout]=useState<Layout>(EMPTY);
  const [selection,setSelection]=useState<Selection>(null);
  const [wand,setWand]=useState<Wand>('select');
  const [shapeKind,setShapeKind]=useState<ShapeKind>('rectangle');
  const [inspectorOpen,setInspectorOpen]=useState(false);
  const dragSlide=useRef<string|null>(null);
  const [slideList,setSlideList]=useState(true);
  const [toolsOpen,setToolsOpen]=useState(false);
  const [panHeld,setPanHeld]=useState(false);
  const [presenting,setPresenting]=useState(false);
  const [story,setStory]=useState<Story|null>(null);
  useEffect(()=>{if(!active)setStory(null)},[active]);
  const reading=useRef<{id:string;top:number;bottom:number}|null>(null);
  const [readingId,setReadingId]=useState('');
  const focusedItem=useRef<{id:string;fitWhole:boolean}|null>(null);
  const stopReading=()=>{
    focusedItem.current=null;
    reading.current=null;
    setReadingId('');
  };
  const returnView=useRef<{camera:Camera;selection:Selection;panel:boolean;tools:boolean;publication?:string}|null>(null);
  const editing=toolsOpen&&!presenting;
  const [palette,setPalette]=useState<Point|null>(null);
  const paletteRef=useRef<HTMLDivElement>(null);
  const openPalette=(x:number,y:number)=>{
    const bounds=host.current!.getBoundingClientRect();
    setPalette({x:x-bounds.left,y:y-bounds.top});
    setInspectorOpen(false);
  };
  useLayoutEffect(()=>{
    if(!active||!editing){setPalette(null);return}
    if(palette)paletteRef.current?.querySelector('button')?.focus({preventScroll:true});
  },[active,editing,palette]);
  const [showWires,setShowWires]=useState(true);
  const [editingText,setEditingText]=useState<string|null>(null);
  const [pages,setPages]=useState<Record<string,CanvasPage>>({});
  const pageState=useRef<Record<string,CanvasPage>>({});
  const [pageLoadError,setPageLoadError]=useState('');
  const [previewWarning,setPreviewWarning]=useState(false);
  const [layoutError,setLayoutError]=useState('');
  const [revision,setRevision]=useState<number|null>(null);
  const [dirty,setDirty]=useState(false);
  const [saving,setSaving]=useState(false);
  const [saveStatus,setSaveStatus]=useState<'saved'|'unsaved'|'saving'|'error'>('saved');
  const [error,setError]=useState('');
  const [wireFrom,setWireFrom]=useState<Selection>(null);
  const [replaceObjectId,setReplaceObjectId]=useState<string|null>(null);
  const [undo,setUndo]=useState<Layout[]>([]);
  const [redo,setRedo]=useState<Layout[]>([]);
  const textEditor=useRef<HTMLTextAreaElement|null>(null);
  const saveLayoutRef=useRef<()=>Promise<void>>(async()=>{});
  const uploadInput=useRef<HTMLInputElement>(null);
  const uploadPoint=useRef<Point|null>(null);
  useEffect(()=>{
    const input=uploadInput.current;
    const cancel=()=>{uploadPoint.current=null;setReplaceObjectId(null);setWand('select')};
    input?.addEventListener('cancel',cancel);
    return()=>input?.removeEventListener('cancel',cancel);
  },[]);
  const host=useRef<HTMLDivElement>(null);
  const flow=useRef<Pick<ReactFlowInstance,'setViewport'|'getViewport'>|null>(null);
  const [ready,setReady]=useState(false);
  const landed=useRef<number|null>(null);
  const gesture=useRef<Gesture|null>(null);
  const animation=useRef<number|null>(null);
  const cameraAngle=useRef(viewport.angle);
  const currentLayout=useRef(layout); currentLayout.current=layout;
  const onMove=useCallback((event:unknown,next:Viewport)=>{
    if(event){focusedItem.current=null;reading.current=null;setReadingId('')}
    setViewport({...next,angle:cameraAngle.current});
  },[]);
  const slides=layout.frames.filter(frame=>frame.inPresentation!==false);
  const covers=slides.filter(frame=>!frame.parentId);
  const landingCover=covers.filter(cover=>layout.objects.some(object=>
    object.type==='image'&&object.frameId===cover.id)).at(-1)??covers.at(-1);
  const selectedFrame=selection?.type==='frame'?layout.frames.find(f=>f.id===selection.id):undefined;
  const selectedObject=selection?.type==='object'?layout.objects.find(o=>o.id===selection.id):undefined;
  const selectedWire=selection?.type==='wire'?layout.wires.find(w=>w.id===selection.id):undefined;
  const articleFrame=selectedFrame??layout.frames.find(frame=>frame.id===selectedObject?.frameId);
  const selectedWikiPageKey=selectedObject?.pageKey??selectedWire?.relationshipPageKey;
  const activePage=selectedWikiPageKey?pages[selectedWikiPageKey]:undefined;
  const pageText=activePage?.text??'';
  const wikiDirty=Object.values(pages).some(p=>p.dirty);
  const wikiSaving=Object.values(pages).some(p=>p.saving);
  const failure=layoutError||pageLoadError||Object.values(pages).find(p=>p.error)?.error||error;
  const updatePage=useCallback((key:string,patch:Partial<CanvasPage>)=>{
    const prior=pageState.current[key]??{text:'',html:'',baseRevision:null};
    pageState.current={...pageState.current,[key]:{...prior,...patch}};
    setPages(pageState.current);
  },[]);
  const setPageText=(text:string)=>{
    if(selectedWikiPageKey&&activePage)updatePage(selectedWikiPageKey,{text,html:'',dirty:true,error:''});
  };
  const renderWiki=useCallback(async(key:string,text:string,signal?:AbortSignal)=>{
    if(!text)return;
    const response=await applicationFetch(endpoint+'/preview',{signal,method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})});
    if(!response.ok)throw Error('Wiki preview unavailable. Showing the original text.');
    const data=await response.json();
    if(!signal?.aborted&&pageState.current[key]?.text===text)updatePage(key,{html:DOMPurify.sanitize(data.html,{USE_PROFILES:{html:true},FORBID_TAGS:['style','form','input','button','img','video','audio'],FORBID_ATTR:['style']})});
  },[endpoint,updatePage]);
  useEffect(()=>{
    const controller=new AbortController(),signal=controller.signal;
    async function load(){
      const reply=await applicationFetch(endpoint,{signal});
      if(!reply.ok)throw Error('Canvas storage unavailable');
      const data=await reply.json();
      if(signal.aborted)return;
      const next:Layout=data.layout;
      setLayout(next);setRevision(data.revision);setSaveStatus('saved');
      const queue=next.objects.filter(o=>o.type==='text'||o.type==='svg'||o.type==='diagram').map(o=>({key:o.pageKey,preview:o.type==='text'}));
      for(const wire of next.wires)if(wire.relationshipPageKey)queue.push({key:wire.relationshipPageKey,preview:false});
      // Bound concurrent Wiki requests even on a large Project. Selection never owns content.
      const read=async()=>{
        while(queue.length&&!signal.aborted){
          const {key,preview}=queue.shift()!;
          try{
            const response=await applicationFetch(endpoint+'/content/'+encodeURIComponent(key),{signal});
            if(!response.ok)throw Error('Wiki read failed');
            const page=await response.json();
            if(signal.aborted||pageState.current[key]?.dirty)continue;
            updatePage(key,{text:page.text,baseRevision:page.baseRevision,html:''});
            if(preview)await renderWiki(key,page.text,signal).catch(()=>{if(!signal.aborted)setPreviewWarning(true)});
          }catch{if(!signal.aborted)setPageLoadError('Some Wiki content could not load. Reload to try again.')}
        }
      };
      await Promise.all(Array.from({length:Math.min(4,queue.length)},read));
    }
    void load().catch(()=>{if(!signal.aborted){setLayoutError('Canvas storage is unavailable. Layout changes are not saved.');setSaveStatus('error')}});
    return()=>{controller.abort();if(animation.current!==null)cancelAnimationFrame(animation.current)};
  },[endpoint,renderWiki,updatePage]);
  useEffect(()=>{
    if(!active||presenting)return;
    const timer=window.setTimeout(()=>{try{localStorage.setItem(cameraKey,JSON.stringify(viewport))}catch{}},180);
    return()=>window.clearTimeout(timer);
  },[active,cameraKey,presenting,viewport]);
  const changed=(next:Layout, previous=currentLayout.current)=>{setUndo(items=>[...items.slice(-79),previous]);setRedo([]);setLayout(next);currentLayout.current=next;setDirty(true);setSaveStatus('unsaved');};
  const screenToWorld=(cx:number,cy:number)=>{
    const bounds=host.current!.getBoundingClientRect();
    return turn({x:(cx-bounds.left-viewport.x)/viewport.zoom,y:(cy-bounds.top-viewport.y)/viewport.zoom},-viewport.angle);
  };
  const select=(s:Selection)=>{
    if(!s)setSlideList(true);
    setSelection(s);setEditingText(null);setError('');
  };
  const cancelCamera=()=>{if(animation.current!==null){cancelAnimationFrame(animation.current);animation.current=null}};
  const panHistory=useRef<Camera[]>([]);
  const [hasBack,setHasBack]=useState(false);
  const area=()=>{
    const el=host.current!;
    const width=el.clientWidth,height=el.clientHeight;
    const playing=el.dataset.presenting==='true';
    const inset=playing?24:30;
    return {width:Math.max(80,width-inset-28),height:Math.max(80,height-(playing?94:toolsOpen?196:144)),x:(width+inset-28)/2,y:height/2+(playing?-23:toolsOpen?-25:0)};
  };
  const cameraTo=(target:Camera,record=true,instant=false)=>{
    if(!flow.current||!host.current)return;
    cancelCamera();
    const start=viewport,center=area();
    if(record){panHistory.current=[...panHistory.current.slice(-39),start];setHasBack(true)}
    const anchor=(v:Camera)=>turn({x:(center.x-v.x)/v.zoom,y:(center.y-v.y)/v.zoom},-v.angle);
    const from=anchor(start),to=anchor(target);
    const travel=Math.hypot(to.x-from.x,to.y-from.y)*Math.min(start.zoom,target.zoom);
    const delta=Math.atan2(Math.sin((target.angle-start.angle)*Math.PI/180),Math.cos((target.angle-start.angle)*Math.PI/180))*180/Math.PI;
    const duration=instant||window.matchMedia('(prefers-reduced-motion: reduce)').matches?0:
      Math.min(3300,480+travel*1.45+Math.abs(Math.log(target.zoom/start.zoom))*570+Math.abs(delta)*7);
    const lift=Math.min(5,Math.max(0,travel/Math.max(240,center.width)-.35)*.62);
    const began=performance.now();
    const tick=(time:number)=>{
      const t=duration?Math.min(1,Math.max(0,(time-began)/duration)):1;
      const u=t*t*(3-2*t);
      const align=u*u*(3-2*u);
      const angle=start.angle+delta*align;
      const zoom=Math.max(MIN_ZOOM,start.zoom*Math.pow(target.zoom/start.zoom,u)/(1+lift*16*u*u*(1-u)*(1-u)));
      // Lead a zoom-in with the pan so the chosen detail stays in view during the approach.
      const path=u/(u+(1-u)*Math.sqrt(start.zoom/target.zoom));
      const point=turn({x:from.x+(to.x-from.x)*path,y:from.y+(to.y-from.y)*path},angle);
      cameraAngle.current=angle;
      const view={x:center.x-point.x*zoom,y:center.y-point.y*zoom,zoom};
      setViewport({...view,angle});void flow.current?.setViewport(view,{duration:0});
      animation.current=t<1?requestAnimationFrame(tick):null;
    };
    if(duration===0)tick(began);
    else animation.current=requestAnimationFrame(tick);
  };
  const focusItem=(item:Frame|CanvasObject,instant=false,fitWhole=false)=>{
    if(!host.current||!flow.current||!host.current.clientWidth||!host.current.clientHeight)return false;
    const object='frameId' in item;
    const pos=object?objectWorld(item,layout.frames):frameWorld(item,layout.frames);
    const cover=!object && !item.parentId && !editing;
    const {clientWidth:width,clientHeight:height}=host.current;
    const a=cover ? {width,height,x:width/2,y:height/2} : area();
    const angle=-pos.rotation,origin=turn(pos,angle);
    const containsText=object?item.type==='text':layout.objects.some(o=>o.frameId===item.id&&o.type==='text');
    const illustratedCover=cover&&layout.objects.some(o=>o.frameId===item.id&&o.type==='image');
    const article=containsText&&(!fitWhole||!illustratedCover);
    const readingZoom=article&&!fitWhole;
    if(!instant)host.current.querySelectorAll<HTMLElement>('.home-wiki').forEach(el=>{el.scrollTop=0});
    // A reading stop uses the visible paper width. Overview and diagrams fit both axes.
    const zoom=Math.max(MIN_ZOOM,Math.min(MAX_ZOOM,a.width/item.width,readingZoom?840/item.width:a.height/item.height));
    const top=a.y-a.height/2-origin.y*zoom;
    const fullHeight=item.height*zoom;
    const y=readingZoom||fullHeight>a.height?top:a.y-(origin.y+item.height/2)*zoom;
    if(article){
      reading.current={id:item.id,top:y,bottom:y-Math.max(0,fullHeight-a.height)};
      setReadingId(item.id);
    }else stopReading();
    focusedItem.current={id:item.id,fitWhole};
    cameraTo({x:a.x-(origin.x+item.width/2)*zoom,y,zoom,angle},!returnView.current&&!instant,instant);
    if(!instant)select({type:object?'object':'frame',id:item.id});
    return true;
  };
  const currentFocus=useRef(focusItem);
  currentFocus.current=focusItem;
  // Reflow the focused article for this viewport only. Never persist reading offsets.
  const articleOverflow=useRef(0);
  const contentEnd=useRef<number|null>(null);
  useLayoutEffect(()=>{
    const root=host.current;
    articleOverflow.current=0;
    contentEnd.current=null;
    if(!root||!readingId||editing)return;
    const boxes=Array.from(root.querySelectorAll<HTMLElement>('[data-reading="true"]'));
    const blocks=boxes.filter(box=>box.querySelector('.home-wiki')).sort((a,b)=>a.offsetTop-b.offsetTop);
    let shift=0;
    let lastLine=0;
    for(const block of blocks){
      const text=block.querySelector<HTMLElement>('.home-wiki')!;
      block.style.translate='0 '+shift+'px';
      const range=document.createRange();
      range.selectNodeContents(text);
      const bounds=range.getBoundingClientRect();
      if(bounds.height>0)lastLine=Math.max(lastLine,block.offsetTop+shift+bounds.bottom-block.getBoundingClientRect().top);
      shift+=Math.max(0,text.scrollHeight-block.clientHeight);
    }
    const sheets=boxes.filter(box=>box.dataset.sheet==='true');
    for(const sheet of sheets)sheet.style.height=(Number(sheet.dataset.height)+shift)+'px';
    articleOverflow.current=shift;
    // Use the actual last line. In a mixed slide also retain its authored visual extent.
    const view=flow.current?.getViewport();
    const stop=reading.current;
    if(view&&stop&&lastLine>0){
      const measuredEnd=view.y+root.clientHeight-84-lastLine;
      const textOnly=boxes.every(box=>box.dataset.sheet==='true'||blocks.includes(box));
      contentEnd.current=textOnly?measuredEnd:Math.min(measuredEnd,stop.bottom-shift);
    }
    return()=>{
      for(const block of blocks)block.style.removeProperty('translate');
      for(const sheet of sheets)sheet.style.height=sheet.dataset.height+'px';
    };
  },[editing,readingId,viewport.zoom,pages,layout]);
  const scrollReading=(dy:number)=>{
    const stop=reading.current,view=flow.current?.getViewport();
    if(!stop||!view)return;
    const end=Math.min(stop.top,contentEnd.current??(stop.bottom-articleOverflow.current));
    const y=Math.min(stop.top,Math.max(end,view.y-dy));
    if(y!==view.y)void flow.current?.setViewport({...view,y},{duration:0});
  };
  useEffect(()=>{
    const el=host.current;
    if(!el||!active)return;
    const wheel=(event:WheelEvent)=>{
      if(!reading.current||(event.target as HTMLElement).closest('aside,input,textarea,select'))return;
      if(event.ctrlKey||event.metaKey){stopReading();return}
      event.preventDefault();event.stopPropagation();cancelCamera();
      scrollReading(event.deltaY*(event.deltaMode===1?16:event.deltaMode===2?el.clientHeight:1));
    };
    el.addEventListener('wheel',wheel,{capture:true,passive:false});
    return()=>el.removeEventListener('wheel',wheel,true);
  },[active]);
  const saveLayout=useCallback(async()=>{if(revision===null||!dirty||saving||gesture.current)return;setSaving(true);setSaveStatus('saving');setLayoutError('');try{
    const response=await applicationFetch(endpoint,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,layout})});
    if(response.status===409)throw Error('Canvas changed elsewhere. Reload and merge before saving.');if(!response.ok)throw Error('Canvas save failed.');
    const d=await response.json();setRevision(d.revision);const pending=currentLayout.current!==layout;setDirty(pending);setSaveStatus(pending?'unsaved':'saved');
  }catch(e){setLayoutError(e instanceof Error?e.message:'Canvas save failed.');setSaveStatus('error')}finally{setSaving(false)}},[endpoint,layout,revision,saving,dirty]);
  saveLayoutRef.current=saveLayout;
  useEffect(()=>{if(!dirty||revision===null||saving||saveStatus!=='unsaved')return;const timer=window.setTimeout(()=>void saveLayoutRef.current(),650);return()=>window.clearTimeout(timer)},[dirty,layout,revision,saving,saveStatus]);
  const mediaUrl=(id:string)=>applicationApiUrl(`${endpoint}/media/${encodeURIComponent(id)}?v=${encodeURIComponent(layout.objects.find(o=>o.id===id)?.mediaName||'')}`);
  const savePage=async(pageKey:string,text:string,baseRevision:number|null)=>{
    const response=await applicationFetch(`${endpoint}/content/${encodeURIComponent(pageKey)}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({text,baseRevision})});
    const data=await response.json();if(response.status===409)throw Error('This Wiki page changed. Reload its latest revision before saving.');if(!response.ok)throw Error(data.error||'Wiki save failed.');return data.baseRevision as number;
  };
  const saveWikiDraft=async(key=selectedWikiPageKey)=>{
    if(!key)return;
    const page=pageState.current[key];
    if(!page?.dirty||page.saving)return;
    const object=currentLayout.current.objects.find(o=>o.pageKey===key);
    const text=object?.type==='svg'?safeSvg(page.text):page.text;
    if(object?.type==='svg'&&!text){updatePage(key,{error:'Invalid SVG. This drawing has not been saved.'});return}
    if(object?.type==='diagram'&&!diagramSvg(text)){updatePage(key,{error:'Check diagram labels and connections. This drawing has not been saved.'});return}
    updatePage(key,{saving:true,error:''});
    try{
      const baseRevision=await savePage(key,text,page.baseRevision);
      const pending=pageState.current[key].text!==page.text;
      updatePage(key,{baseRevision,saving:false,dirty:pending,...(!pending?{text}:{})});
      if(!pending&&object?.type==='text')await renderWiki(key,text).catch(()=>setPreviewWarning(true));
    }catch(e){updatePage(key,{saving:false,error:e instanceof Error?e.message:'Wiki save failed.'})}
  };
  useEffect(()=>{
    const keys=Object.keys(pages).filter(key=>pages[key].dirty&&!pages[key].saving&&!pages[key].error);
    if(!keys.length)return;
    const timer=window.setTimeout(()=>{for(const key of keys)void saveWikiDraft(key)},700);
    return()=>window.clearTimeout(timer);
  },[pages]);
  const editObject=(object:CanvasObject)=>{
    select({type:'object',id:object.id});
    const open=()=>{if(object.type==='text')setEditingText(object.id);else{setSlideList(false);setInspectorOpen(true)}};
    if(pages[object.pageKey]){open();return}
    void applicationFetch(endpoint+'/content/'+encodeURIComponent(object.pageKey)).then(async response=>{
      if(!response.ok)throw Error('Canvas content unavailable.');
      const page=await response.json();
      updatePage(object.pageKey,{text:page.text,baseRevision:page.baseRevision,html:''});
      open();
    }).catch(()=>setError('Canvas content could not be loaded for editing.'));
  };
  const placeObject=(type:CanvasObject['type'],p:{x:number;y:number},frameId:string|null,mediaName?:string,initialSvg?:string)=>{
    const id=crypto.randomUUID(),local=positionInParent(p,frameId,layout.frames);const obj:CanvasObject={id,type,pageKey:id,frameId,x:local.x,y:local.y,width:(type==='text'?320:240)*unit,height:(type==='text'?160:180)*unit,rotation:0,font:'Inter',fontSize:18*unit,color:'#f1eee7',bold:false,italic:false,align:'left',...(mediaName?{mediaName}:{})};
    changed({...layout,objects:[...layout.objects,obj]});
    updatePage(id,{text:initialSvg??'',html:'',baseRevision:null,dirty:!!initialSvg});
    select({type:'object',id});setWand('select');
    if(type==='text')setEditingText(id);
    else if(!initialSvg){setSlideList(false);setInspectorOpen(true)}
  };
  const uploadFile=async(file:File,p:{x:number;y:number},frameId:string|null,replaceId:string|null=null)=>{
    const mimeType=file.type;
    if(!MEDIA_TYPES[mimeType]||(replaceId&&mimeType==='application/pdf')){setError('Choose a supported image or PDF.');return}
    if(file.size>8*1024*1024){setError('Media is limited to 8 MB.');return}
    try{
      const id=crypto.randomUUID();
      const data=await new Promise<string>((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result));reader.onerror=()=>reject(Error('File could not be read'));reader.readAsDataURL(file)});
      const pdf=mimeType==='application/pdf';
      let ratio=260/190;
      if(!pdf){const img=new Image();img.src=data;await img.decode();ratio=img.naturalWidth/img.naturalHeight}
      const response=await applicationFetch(endpoint+'/media',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({objectId:id,name:file.name,mimeType,data})});
      const saved=await response.json();if(!response.ok)throw Error(saved.error||'Media upload failed');
      const cur=currentLayout.current;
      if(replaceId){
        changed({...cur,objects:cur.objects.map(o=>o.id===replaceId?{...o,mediaName:saved.mediaName,height:o.width/ratio}:o)});
      }else{
        if(!cur.frames.some(f=>f.id===frameId))frameId=null;
        const local=positionInParent(p,frameId,cur.frames);
        const obj:CanvasObject={id,type:pdf?'pdf':'image',pageKey:id,frameId,...local,width:260*unit,height:260*unit/ratio,rotation:0,font:'Inter',fontSize:18,color:'#f1eee7',bold:false,italic:false,align:'left',mediaName:saved.mediaName};
        changed({...cur,objects:[...cur.objects,obj]});
      }
      select({type:'object',id:replaceId??id});setWand('select');
    }catch(e){setError(e instanceof Error?e.message:'Media upload failed')}
  };
  const begin=(event:PointerEvent,kind:Gesture['kind'],s:Selection,corner='br')=>{
    if(!editing||event.button!==0||(event.target as HTMLElement).closest('a,textarea'))return;
    event.stopPropagation();event.preventDefault();cancelCamera();stopReading();select(s);
    gesture.current={kind,start:screenToWorld(event.clientX,event.clientY),selection:s,layout:currentLayout.current,corner};
    host.current?.focus({preventScroll:true});host.current?.setPointerCapture(event.pointerId);
  };
  const finishGesture=()=>{
    const g=gesture.current;if(!g)return;gesture.current=null;
    if(g.kind==='draw-frame'){
      setWand('select');
      host.current?.focus({preventScroll:true});
    }
    if(g.layout!==currentLayout.current)changed(currentLayout.current,g.layout);
  };
  const updateGesture=(event:PointerEvent)=>{
    const g=gesture.current,s=g?.selection;if(!g||!s)return;
    const p=screenToWorld(event.clientX,event.clientY);
    const cur=currentLayout.current;
    const frame=s.type==='frame';
    const base=g.kind==='draw-frame'?cur.frames.find(f=>f.id===s.id):
      frame?g.layout.frames.find(f=>f.id===s.id):g.layout.objects.find(o=>o.id===s.id);
    if(!base)return;
    const parent='frameId' in base?base.frameId:base.parentId;
    const start=positionInParent(g.start,parent,cur.frames),end=positionInParent(p,parent,cur.frames);
    const delta={x:end.x-start.x,y:end.y-start.y};
    if(g.kind!=='draw-frame'&&Math.hypot(delta.x,delta.y)*viewport.zoom<5&&cur===g.layout)return;
    const patch={x:base.x,y:base.y,width:base.width,height:base.height,rotation:base.rotation};
    if(g.kind==='draw-frame'){
      patch.x=Math.min(start.x,end.x);patch.y=Math.min(start.y,end.y);
      patch.width=Math.min(10000,Math.max(40*unit,Math.abs(delta.x)));patch.height=Math.min(10000,Math.max(40*unit,Math.abs(delta.y)));
    }else if(g.kind==='move'){
      patch.x+=delta.x;patch.y+=delta.y;
    }else if(g.kind==='resize'){
      const local=turn(delta,-base.rotation),left=g.corner?.endsWith('l'),top=g.corner?.startsWith('t');
      patch.width=Math.min(10000,Math.max(Math.min(base.width,40*unit),base.width+(left?-1:1)*local.x));
      patch.height='type' in base&&base.type==='image'?patch.width*base.height/base.width:
        Math.min(10000,Math.max(Math.min(base.height,40*unit),base.height+(top?-1:1)*local.y));
      const shift=turn({x:left?base.width-patch.width:0,y:top?base.height-patch.height:0},base.rotation);
      patch.x+=shift.x;patch.y+=shift.y;
    }else{
      const half={x:base.width/2,y:base.height/2},offset=turn(half,base.rotation);
      const center={x:base.x+offset.x,y:base.y+offset.y};
      const angle=(q:Point)=>Math.atan2(q.y-center.y,q.x-center.x);
      patch.rotation+=(angle(end)-angle(start))*180/Math.PI;
      const rotated=turn(half,patch.rotation);
      patch.x=center.x-rotated.x;patch.y=center.y-rotated.y;
    }
    const next=frame?{...cur,frames:cur.frames.map(f=>f.id===s.id?{...f,...patch}:f)}:
      {...cur,objects:cur.objects.map(o=>o.id===s.id?{...o,...patch}:o)};
    currentLayout.current=next;setLayout(next);
  };
  const onPaperClick=(event:React.MouseEvent)=>{
    if((event.target as HTMLElement).closest('a,button,textarea'))return;
    if(presenting){
      if(!selection){
        const id=frameAtPoint(screenToWorld(event.clientX,event.clientY),layout.frames);
        const hit=layout.frames.find(f=>f.id===id);
        const root=returnView.current?.publication;
        if(hit&&(root?publicationSlides(root):slides).includes(hit)){focusItem(hit);return}
      }
      travelSequence(1);return;
    }
    if(!editing){
      const at=screenToWorld(event.clientX,event.clientY);
      const frame=layout.frames.find(f=>f.id===frameAtPoint(at,layout.frames));
      const cover = frame && coverFor(frame);
      if(cover && covers.includes(cover)) { startPresentation(cover.id); return; }
      if(frame&&frame.id!==readingId)focusItem(frame);
      else if(!frame)select(null);
      return;
    }
    if(wand==='select'){stopReading();select(null);return}
    if(revision===null)return;
    const p=screenToWorld(event.clientX,event.clientY),frame=frameAtPoint(p,layout.frames);
    if(wand==='text')placeObject('text',p,frame);
    else if(wand==='image'||wand==='pdf'){uploadPoint.current=p;uploadInput.current?.click()}
    else if(wand==='svg'||wand==='shape')placeObject('svg',p,frame,undefined,wand==='shape'?SHAPE_SVGS[shapeKind]:undefined);
    else if(wand==='diagram')placeObject('diagram',p,frame);
  };
  const removeSelection=()=>{if(!selection)return;if(selection.type==='wire')changed({...layout,wires:layout.wires.filter(w=>w.id!==selection.id)});else if(selection.type==='object')changed({...layout,objects:layout.objects.filter(o=>o.id!==selection.id),wires:layout.wires.filter(w=>w.source!==selection.id&&w.target!==selection.id)});else{const ids=new Set([selection.id]);let found=true;while(found){found=false;for(const f of layout.frames)if(f.parentId&&ids.has(f.parentId)&&!ids.has(f.id)){ids.add(f.id);found=true}}for(const o of layout.objects)if(o.frameId&&ids.has(o.frameId))ids.add(o.id);changed({...layout,frames:layout.frames.filter(f=>!ids.has(f.id)),objects:layout.objects.filter(o=>!o.frameId||!ids.has(o.frameId)),wires:layout.wires.filter(w=>!ids.has(w.source)&&!ids.has(w.target))})}select(null)};
  const setObject=(id:string,update:Partial<CanvasObject>)=>{const objects=layout.objects.map(o=>o.id===id?{...o,...update}:o);changed({...layout,objects})};
  const setFrame=(id:string,update:Partial<Frame>)=>changed({...layout,frames:layout.frames.map(f=>f.id===id?{...f,...update}:f)});
  const reorderFrame=(id:string,direction:number)=>{const frames=[...layout.frames],index=frames.findIndex(frame=>frame.id===id),target=index+direction;if(index<0||target<0||target>=frames.length)return;[frames[index],frames[target]]=[frames[target],frames[index]];changed({...layout,frames})};
  const connectionName=(id:string)=>{const frame=layout.frames.find(item=>item.id===id);if(frame)return frame.name||`Bracket ${id.slice(0,5)}`;const object=layout.objects.find(item=>item.id===id);return object?.mediaName||object?.type||id};
  const reorderBlueWire=(id:string,direction:number)=>{const ordered=layout.wires.filter(wire=>wire.color==='blue').sort((a,b)=>(a.order||0)-(b.order||0)),index=ordered.findIndex(wire=>wire.id===id),other=ordered[index+direction];if(index<0||!other)return;const current=ordered[index],wires=layout.wires.map(wire=>wire.id===current.id?{...wire,order:other.order||0}:wire.id===other.id?{...wire,order:current.order||0}:wire);changed({...layout,wires})};
  const moveFrameToParent=(frameId:string,parentId:string|null)=>{const frame=layout.frames.find(f=>f.id===frameId);if(!frame)return;let ancestor=parentId;while(ancestor){if(ancestor===frameId){setError('Circular bracket nesting is not allowed.');return}ancestor=layout.frames.find(f=>f.id===ancestor)?.parentId??null}
    const world=frameWorld(frame,layout.frames),local=positionInParent({x:world.x,y:world.y},parentId,layout.frames),parentRotation=parentId?frameWorld(layout.frames.find(f=>f.id===parentId)!,layout.frames).rotation:0;
    changed({...layout,frames:layout.frames.map(f=>f.id===frameId?{...f,parentId,x:local.x,y:local.y,rotation:world.rotation-parentRotation}:f)})};
  const formatWikiText=(before:string,after=before)=>{const input=textEditor.current;if(!input)return;const start=input.selectionStart,end=input.selectionEnd,selected=pageText.slice(start,end),value=selected||'text';setPageText(pageText.slice(0,start)+before+value+after+pageText.slice(end));requestAnimationFrame(()=>{input.focus();input.setSelectionRange(start+before.length,start+before.length+value.length)})};
  const connect=(s:Selection)=>{if(!s)return;if(!wireFrom){setWireFrom(s);select(s);return}if(wireFrom.id===s.id){setWireFrom(null);return}
    const color=wand==='blue-wire'?'blue':'orange';
    if(color==='blue'&&(wireFrom.type!=='object'||s.type!=='object'||layout.objects.find(o=>o.id===wireFrom.id)?.frameId!==layout.objects.find(o=>o.id===s.id)?.frameId||!layout.objects.find(o=>o.id===s.id)?.frameId)){setError('Blue wires connect objects inside the same bracket.');setWireFrom(null);return}
    if(color==='orange'&&(wireFrom.type!=='frame'||s.type!=='frame')){setError('Orange wires connect brackets.');setWireFrom(null);return}
    const id=crypto.randomUUID();const source=wireFrom.id,target=s.id;
    const wire:CanvasWire={id,source,target,color,...(color==='blue'?{order:layout.wires.filter(w=>w.color==='blue').length}:{relationshipPageKey:id})};
    if(color==='orange')updatePage(id,{text:'',html:'',baseRevision:null});changed({...layout,wires:[...layout.wires,wire]});setWireFrom(null);select({type:'wire',id});setWand('select');setSlideList(false);setInspectorOpen(true);
  };
  const navigateWire=(wire:CanvasWire)=>{
    const target=layout.objects.find(o=>o.id===wire.target)??layout.frames.find(f=>f.id===wire.target);
    if(!target)return;
    if(presenting && returnView.current){
      const frame='frameId' in target ? framesById.get(target.frameId || '') : target;
      const cover=frame&&coverFor(frame);
      if(!cover||!covers.includes(cover))return;
      returnView.current.publication=cover.id;
      select({type:'frame',id:frame!.id});
    }
    focusItem(target);
  };
  const undoAction=()=>{if(!undo.length)return;const prev=undo[undo.length-1];setRedo(r=>[...r,layout]);setUndo(u=>u.slice(0,-1));setLayout(prev);setDirty(true);setSaveStatus('unsaved')};
  const redoAction=()=>{if(!redo.length)return;const next=redo[redo.length-1];setUndo(u=>[...u,layout]);setRedo(r=>r.slice(0,-1));setLayout(next);setDirty(true);setSaveStatus('unsaved')};
  const keyDown=(e:KeyboardEvent<HTMLDivElement>)=>{
    if((e.target as HTMLElement).closest('select,input,textarea,[contenteditable=true]')&&e.key!=='Escape')return;
    if(palette&&e.key==='Escape'){
      e.preventDefault();setPalette(null);host.current?.focus({preventScroll:true});return;
    }
    if(editing&&(e.key==='ContextMenu'||(e.shiftKey&&e.key==='F10'))){
      e.preventDefault();const box=host.current!.getBoundingClientRect();
      openPalette(box.left+box.width/2,box.top+box.height/2);return;
    }
    if(editing&&e.code==='Space'&&!(e.target as HTMLElement).closest('input,textarea,select,button,[contenteditable=true]')){
      e.preventDefault();setPanHeld(true);return;
    }
    if(reading.current&&['ArrowUp','ArrowDown','PageDown','PageUp'].includes(e.key)&&!(e.target as HTMLElement).closest('input,textarea,select,aside')){
      e.preventDefault();cancelCamera();
      scrollReading((e.key==='ArrowUp'||e.key==='PageUp'?-1:1)*(e.key.startsWith('Page')?area().height*.85:55));return;
    }
    if(presenting){
      if(e.key==='Escape'){e.preventDefault();endPresentation()}
      else if(e.key==='Home'){e.preventDefault();cameraHome()}
      else if(['ArrowLeft','ArrowRight','PageUp','PageDown',' '].includes(e.key)&&!(e.key===' '&&(e.target as HTMLElement).closest('button'))){
        e.preventDefault();travelSequence(e.key==='ArrowLeft'||e.key==='PageUp'?-1:1);
      }
      return;
    }
    if(e.key==='Escape'){e.preventDefault();setWand('select');setWireFrom(null);setEditingText(null);return}const target=e.target as HTMLElement;
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();void saveLayout();for(const key of Object.keys(pages))void saveWikiDraft(key);return}
    if(target.closest('input,textarea,select,[contenteditable=true]'))return;
    if(!editing&&e.key==='Delete')return;
    if(!editing&&(e.ctrlKey||e.metaKey))return;
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();e.shiftKey?redoAction():undoAction();return}if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='y'){e.preventDefault();redoAction();return}
    if(e.key==='Home'||e.key==='ArrowLeft'||e.key==='ArrowRight'||e.key==='f'){
      e.preventDefault();if(e.key==='Home')cameraHome();else if(e.key==='f')fitSelection();else travelSequence(e.key==='ArrowRight'?1:-1);return;
    }
    if(selection&&e.key==='Delete'){e.preventDefault();removeSelection()}
  };
  const drop=async(event:DragEvent)=>{
    event.preventDefault();cancelCamera();const file=event.dataTransfer.files[0];if(!file||revision===null)return;
    const p=screenToWorld(event.clientX,event.clientY);await uploadFile(file,p,frameAtPoint(p,layout.frames));
  };
  const chooseReplacement=(objectId:string)=>{setReplaceObjectId(objectId);uploadInput.current?.click()};
  const project=(point:Point)=>{
    const rotated=turn(point,viewport.angle);
    return {x:viewport.x+rotated.x*viewport.zoom,y:viewport.y+rotated.y*viewport.zoom};
  };
  const cameraFitAll=(landing=false)=>{
    stopReading();
    const items=[...layout.frames,...layout.objects.filter(o=>!o.frameId||!layout.frames.some(f=>f.id===o.frameId))];
    if(!items.length){cameraTo({x:0,y:0,zoom:1,angle:0});return}
    const corners=items.flatMap(item=>{
      const pos='frameId' in item?objectWorld(item,layout.frames):frameWorld(item,layout.frames);
      return [0,item.width].flatMap(x=>[0,item.height].map(y=>{
        const d=turn({x,y},pos.rotation);return {x:pos.x+d.x,y:pos.y+d.y};
      }));
    });
    const xs=corners.map(p=>p.x),ys=corners.map(p=>p.y);
    const x1=Math.min(...xs),x2=Math.max(...xs),y1=Math.min(...ys),y2=Math.max(...ys),a=area();
    const zoom=Math.max(MIN_ZOOM,Math.min(2.5,a.width/(x2-x1),a.height/(y2-y1)));
    cameraTo({x:a.x-(x1+x2)*zoom/2,y:a.y-(y1+y2)*zoom/2,zoom,angle:0},!landing,landing);
  };
  const landHome=()=>{
    if(!active){landed.current=null;return false}
    if(!ready||revision===null||landed.current===homeVisit||editing||presenting||placement
      ||!host.current?.clientWidth||!host.current.clientHeight)return false;
    if(landingCover){
      if(!focusItem(landingCover,true,true))return false;
      select({type:'frame',id:landingCover.id});
    }else if(layout.frames.length||layout.objects.length){
      cameraFitAll(true);
    }else return false;
    landed.current=homeVisit;
    return true;
  };
  const currentLanding=useRef(landHome);
  currentLanding.current=landHome;
  useLayoutEffect(()=>{
    currentLanding.current();
  },[active,homeVisit,ready,revision,editing,presenting,placement,landingCover?.id]);
  const cameraHome=()=>{
    const cover=presenting && returnView.current?.publication && framesById.get(returnView.current.publication);
    if(cover){focusItem(cover,false,true);return}
    select(null);cameraFitAll();
  };
  const cameraBack=()=>{stopReading();const prior=panHistory.current.pop();if(prior)cameraTo(prior,false);setHasBack(!!panHistory.current.length)};
  const travelSequence=(direction:number)=>{
    const publication=presenting?returnView.current?.publication:(!editing?selectedTour?.id:undefined);
    if(!publication&&!editing&&covers.length){
      const first=direction>0?covers[0]:covers[covers.length-1];
      focusItem(first,false,true);return;
    }
    const steps=publication?publicationSlides(publication):slides;
    // The slide path is the saved frame order. Inside an explicitly selected object,
    // the same arrows follow that bracket's blue reading links.
    if(!presenting&&selectedObject?.frameId){
      const wired=layout.wires.filter(w=>w.color==='blue').sort((a,b)=>(a.order??0)-(b.order??0));
      const link=wired.find(w=>(direction>0?w.source:w.target)===selectedObject.id);
      const next=link&&layout.objects.find(o=>o.id===(direction>0?link.target:link.source)&&o.frameId===selectedObject.frameId);
      if(next){focusItem(next);return}
    }
    if(!steps.length)return;
    const index=steps.findIndex(s=>s.id===(selectedObject?.frameId??selection?.id));
    if(presenting&&index===0&&direction<0){cameraHome();return}
    const nextIndex=index<0?(direction>0?0:steps.length-1):index+direction;
    if(presenting&&nextIndex>=steps.length)return;
    focusItem(steps[Math.min(steps.length-1,Math.max(0,nextIndex))]);
  };
  // The saved top-level frames are the reports. Nested frames remain their pages.
  const framesById=new Map(layout.frames.map(frame=>[frame.id,frame]));
  const coverFor=(frame:Frame)=>{
    let current:Frame|undefined=frame;
    const seen=new Set<string>();
    while(current?.parentId){
      if(seen.has(current.id))return undefined;
      seen.add(current.id);current=framesById.get(current.parentId);
    }
    return current;
  };
  const publicationSlides=(id:string)=>[
    ...slides.filter(frame=>frame.id===id),
    ...slides.filter(frame=>frame.id!==id&&coverFor(frame)?.id===id),
  ];
  const activeCover=articleFrame&&coverFor(articleFrame);
  const selectedTour=presenting && returnView.current?.publication ? framesById.get(returnView.current.publication)
    : activeCover&&publicationSlides(activeCover.id).length ? activeCover : undefined;
  const reportSlides=selectedTour ? publicationSlides(selectedTour.id) : covers;
  const coverLinks=layout.wires.filter(wire=>wire.color==='orange'
    && covers.some(frame=>frame.id===wire.source)&&covers.some(frame=>frame.id===wire.target));
  const startPresentation=(publication?:string)=>{
    const root=publication ?? (covers.length===1?covers[0].id:undefined);
    if(!root){setSlideList(true);setInspectorOpen(true);return}
    const steps=publicationSlides(root);
    if(!steps.length)return;
    returnView.current={camera:viewport,selection,panel:inspectorOpen,tools:toolsOpen,publication:root};
    setWand('select');setEditingText(null);setWireFrom(null);setInspectorOpen(false);setToolsOpen(false);select(null);setPresenting(true);
    host.current?.focus({preventScroll:true});
    requestAnimationFrame(()=>focusItem(steps[0],false,true));
  };
  const endPresentation=()=>{
    stopReading();
    const prior=returnView.current;returnView.current=null;
    setPresenting(false);
    if(prior){
      setInspectorOpen(prior.panel);setToolsOpen(prior.tools);select(prior.selection);
      requestAnimationFrame(()=>cameraTo(prior.camera,false));
    }
  };
  useEffect(()=>{if(!active)cancelCamera()},[active]);
  const visitedReference = useRef(false);
  useEffect(() => {
    if (!active || !ready || revision === null || !host.current || visitedReference.current) return;
    visitedReference.current = true;
    const query = new URLSearchParams(window.location.search);
    if (query.get('projectId') !== projectId || query.get('workspace') !== 'home') return;
    const publication = query.get('publication');
    const wiki = query.get('wiki');
    if (publication && covers.some(cover => cover.id === publication)) startPresentation(publication);
    else if (wiki) {
      const article = layout.objects.find(o => o.pageKey === wiki && o.type === 'text');
      if (article) focusItem(article);
    }
  }, [active, ready, revision, projectId]);
  const lastPlacement=useRef<typeof placement>(undefined);
  useEffect(()=>{
    if(!active||!ready||revision===null||!placement||!bookReader||!host.current||lastPlacement.current===placement)return;
    lastPlacement.current=placement;
    cancelCamera();stopReading();
    const rect=host.current.getBoundingClientRect(),center=area();
    const p=screenToWorld(rect.left+center.x,rect.top+center.y);
    const frameId=frameAtPoint(p,layout.frames);
    const local=positionInParent(p,frameId,layout.frames);
    const width=Math.min(9000,Math.max(.1,Math.min(520,center.width*.8)/viewport.zoom)),height=width*.44;
    const id=crypto.randomUUID();
    const chart:CanvasObject={type:'book',id,pageKey:id,frameId,x:local.x-width/2,y:local.y-height/2,width,height,
      rotation:0,font:'Inter',fontSize:18,color:'#f1eee7',bold:false,italic:false,align:'left',
      symbol:placement.symbol,bookId:placement.latest?null:placement.bookId};
    changed({...layout,objects:[...layout.objects,chart]});
    returnView.current=null;setPresenting(false);setToolsOpen(true);setInspectorOpen(false);
    setWand('select');select({type:'object',id});onPlaced?.();
  },[active,ready,revision,placement,bookReader,onPlaced]);
  // The closed wall is translated offscreen and retains its full DOM width.
  // Refit the actual reading destination when the visible rectangle changes.
  const priorArea=useRef<{width:number;height:number}|null>(null);
  useLayoutEffect(()=>{
    const el=host.current;
    if(!el||!active||!ready||typeof ResizeObserver==='undefined')return;
    const resize=()=>{
      const width=el.clientWidth;
      const height=el.clientHeight;
      if(width<120||height<80)return;
      const before=priorArea.current;
      priorArea.current={width,height};
      if(currentLanding.current())return;
      if(!before||gesture.current||(before.width===width&&before.height===height))return;
      const focus=focusedItem.current;
      const items=currentLayout.current;
      const item=focus&&(items.frames.find(f=>f.id===focus.id)??items.objects.find(o=>o.id===focus.id));
      if(item&&focus){
        currentFocus.current(item,true,focus.fitWhole);
        return;
      }
      cancelCamera();
      const view=flow.current?.getViewport();
      if(view)void flow.current?.setViewport({
        ...view,x:view.x+(width-before.width)/2,y:view.y+(height-before.height)/2,
      },{duration:0});
    };
    const observer=new ResizeObserver(resize);
    resize();
    observer.observe(el);
    return()=>observer.disconnect();
  },[active,ready]);
  const zoomAtCenter=(factor:number)=>{
    stopReading();
    const center=area(),zoom=Math.max(MIN_ZOOM,Math.min(MAX_ZOOM,viewport.zoom*factor));
    cameraTo({x:center.x-(center.x-viewport.x)*zoom/viewport.zoom,y:center.y-(center.y-viewport.y)*zoom/viewport.zoom,zoom,angle:viewport.angle});
  };
  const fitSelection=()=>{
    const item=selectedFrame??selectedObject??(!editing?landingCover:undefined);
    if(item)focusItem(item,false,true);
    else cameraFitAll();
  };
  const wireAnchor=(item:Frame|CanvasObject,other:Frame|CanvasObject)=>{
    const pos='frameId' in item?objectWorld(item,layout.frames):frameWorld(item,layout.frames);
    const dest='frameId' in other?objectWorld(other,layout.frames):frameWorld(other,layout.frames);
    const half=turn({x:item.width/2,y:item.height/2},pos.rotation);
    const far=turn({x:other.width/2,y:other.height/2},dest.rotation);
    const dx=dest.x+far.x-pos.x-half.x,dy=dest.y+far.y-pos.y-half.y;
    const d=turn({x:dx,y:dy},-pos.rotation);
    const scale=.5/Math.max(Math.abs(d.x)/item.width,Math.abs(d.y)/item.height,1e-6);
    return project({x:pos.x+half.x+dx*scale,y:pos.y+half.y+dy*scale});
  };

  return <div ref={host} tabIndex={0} aria-label="Home Creative Canvas" data-testid="home-canvas" onKeyDown={keyDown}
    onKeyUp={e=>{if(e.code==='Space')setPanHeld(false)}} onBlur={()=>setPanHeld(false)} data-pan-held={panHeld} data-presenting={active&&presenting}
    onDragOver={e=>{e.preventDefault();e.dataTransfer.dropEffect=editing?'copy':'none'}} onDrop={event=>editing?void drop(event):event.preventDefault()}
    onPointerMove={updateGesture} onPointerUp={finishGesture} onPointerCancel={finishGesture} onLostPointerCapture={finishGesture}
    onContextMenuCapture={e=>{
      if(!editing||(e.target as HTMLElement).closest('input,textarea,select,button,a,[contenteditable=true],.home-tools,[data-testid="home-creative-inspector"]'))return;
      e.preventDefault();e.stopPropagation();
      const frame=frameAtPoint(screenToWorld(e.clientX,e.clientY),layout.frames);
      if(frame)select({type:'frame',id:frame});
      openPalette(e.clientX,e.clientY);
    }}
    onPointerDownCapture={e=>{
      cancelCamera();
      if(palette&&!(e.target as HTMLElement).closest('.home-tools,[aria-label="Canvas tools"]'))setPalette(null);
      if(editing&&e.button===2&&!(e.target as HTMLElement).closest('input,textarea,select,[contenteditable=true]'))e.stopPropagation();
    }} onWheelCapture={()=>{cancelCamera();if(palette)setPalette(null)}}
    style={{width:'100%',height:'100%',position:'relative',overflow:'clip',touchAction:'none',outline:'none'}}>
    <input ref={uploadInput} type="file" hidden accept={wand==='pdf'&&!replaceObjectId?'application/pdf':'image/png,image/jpeg,image/webp,image/gif'}
      onChange={e=>{
        const file=e.target.files?.[0];e.target.value='';if(!file)return;
        const a=area(),rect=host.current!.getBoundingClientRect();
        const p=uploadPoint.current??screenToWorld(rect.left+a.x-130*unit*viewport.zoom,rect.top+a.y-95*unit*viewport.zoom);
        uploadPoint.current=null;
        void uploadFile(file,p,frameAtPoint(p,layout.frames),replaceObjectId);setReplaceObjectId(null);
      }}/>
    <GraphPaperBackground viewport={{...viewport,zoom:paperZoom}}/>
    <ReactFlow nodes={[]} edges={[]} defaultViewport={viewport} onMove={onMove} onInit={instance=>{flow.current=instance;setReady(true)}} minZoom={MIN_ZOOM} maxZoom={MAX_ZOOM} panOnDrag zoomOnScroll
      zoomOnPinch zoomOnDoubleClick={false} proOptions={{hideAttribution:true}} style={{background:'transparent'}}
      onPaneClick={onPaperClick}/>
    {!presenting&&<GraphNavigationControls
      onZoomIn={()=>zoomAtCenter(1.45)} onZoomOut={()=>zoomAtCenter(1/1.45)} onFit={fitSelection}
      onHome={cameraHome} onBack={hasBack?cameraBack:undefined}
      onPrevious={slides.length>0||Boolean(selectedObject?.frameId)?()=>travelSequence(-1):undefined}
      onNext={slides.length>0||Boolean(selectedObject?.frameId)?()=>travelSequence(1):undefined}
      style={{left:'50%',transform:'translateX(-50%)',right:'auto',bottom:12,zIndex:12,flexDirection:'row',maxWidth:'calc(100% - 16px)',padding:3,gap:1,background:'var(--paper-tools,rgba(27,30,33,.8))',backdropFilter:'var(--paper-filter,blur(4px))',border:'1px solid rgba(255,255,255,.16)',borderRadius:22}}
    />}
    {toolsOpen&&layout.wires.length? <button type="button" aria-label={showWires?'Hide wires':'Show wires'} title={showWires?'Hide wires':'Show wires'} onClick={()=>setShowWires(value=>!value)}
      style={{position:'absolute',right:12,top:12,zIndex:12,...canvasToolButtonStyle(false)}}>
      <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24"><path d="M3 12s3.2-6 9-6 9 6 9 6-3.2 6-9 6-9-6-9-6Z" fill="none" stroke="currentColor" strokeWidth="1.7"/><circle cx="12" cy="12" r="2.4" fill="none" stroke="currentColor" strokeWidth="1.7"/>{showWires?null:<path d="M5 5l14 14" stroke="currentColor" strokeWidth="1.7"/>}</svg>
    </button>:null}
    <svg aria-label="Creative presentation connections" style={{position:'absolute',inset:0,width:'100%',height:'100%',pointerEvents:'none',zIndex:3}}>
      <defs>
        <marker id="home-wire-arrow-blue" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path d="M0 0L8 4L0 8Z" fill="#67b7e2"/></marker>
        <marker id="home-wire-arrow-orange" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path d="M0 0L8 4L0 8Z" fill="#e9a554"/></marker>
      </defs>
      {!presenting&&(!readingId||toolsOpen)&&showWires&&layout.wires.map(w=>{const a=layout.objects.find(o=>o.id===w.source)||layout.frames.find(f=>f.id===w.source);const b=layout.objects.find(o=>o.id===w.target)||layout.frames.find(f=>f.id===w.target);if(!a||!b||(!editing&&w.color==='blue'&&a.width*viewport.zoom<100))return null;
        const {x:x1,y:y1}=wireAnchor(a,b),{x:x2,y:y2}=wireAnchor(b,a);
        const bend=(x2-x1)*.35,color=w.color==='blue'?'#67b7e2':'#e9a554',mx=(x1+x2)/2,my=(y1+y2)/2;return <g key={w.id}><path d={`M${x1},${y1} C${x1+bend},${y1} ${x2-bend},${y2} ${x2},${y2}`} fill="none" stroke={color} strokeWidth={1.7} markerEnd={`url(#home-wire-arrow-${w.color})`} opacity={selection?.id===w.id?1:.6}/><path d={`M${x1},${y1} C${x1+bend},${y1} ${x2-bend},${y2} ${x2},${y2}`} fill="none" stroke="transparent" strokeWidth={18} style={{pointerEvents:'stroke'}} onClick={()=>select({type:'wire',id:w.id})}/>{w.color==='orange'&&<g onClick={()=>{select({type:'wire',id:w.id});setSlideList(false);setInspectorOpen(true)}} style={{cursor:'pointer',pointerEvents:'auto'}}><circle cx={mx} cy={my} r="9" fill="#2c2925" stroke={color}/><text x={mx} y={my+4} textAnchor="middle" fill={color} fontSize="11">i</text><title>Open relationship description</title></g>}</g>})}
    </svg>
    <div className="home-content" style={{position:'absolute',inset:0,pointerEvents:wand==='bracket'?'auto':'none',
      clipPath:readingId&&!editing?'inset(0 0 60px 0)':undefined,
      cursor:wand==='bracket'?'crosshair':undefined,zIndex:4}}
      onPointerDown={e=>{
        if(!editing||wand!=='bracket'||e.button!==0||revision===null)return;
        e.preventDefault();e.stopPropagation();cancelCamera();
        const p=screenToWorld(e.clientX,e.clientY),before=currentLayout.current;
        const id=crypto.randomUUID(),parentId=frameAtPoint(p,before.frames),local=positionInParent(p,parentId,before.frames);
        const frame:Frame={id,parentId,name:'',...local,width:80*unit,height:60*unit,rotation:0};
        const next={...before,frames:[...before.frames,frame]};
        currentLayout.current=next;setLayout(next);
        gesture.current={kind:'draw-frame',start:p,selection:{type:'frame',id},layout:before};
        select({type:'frame',id});host.current?.setPointerCapture(e.pointerId);
      }}>
      {layout.frames.map((frame,frameIndex)=>{
        const world=frameWorld(frame,layout.frames),p=project(world),chosen=editing&&selection?.type==='frame'&&selection.id===frame.id;
        return <div key={frame.id} data-frame-id={frame.id} aria-label={frame.name||'Bracket'} onPointerDown={e=>{
          if(wand==='orange-wire'){e.stopPropagation();connect({type:'frame',id:frame.id})}
          else if(wand==='select')begin(e,'move',{type:'frame',id:frame.id});
          else if(wand!=='bracket'){e.stopPropagation();onPaperClick(e)}
        }} onDoubleClick={()=>focusItem(frame)}
        className={editing?(chosen?'home-frame current':'home-frame'):undefined}
        style={{position:'absolute',left:p.x,top:p.y,width:frame.width*viewport.zoom,height:frame.height*viewport.zoom,transformOrigin:'0 0',transform:'rotate('+(world.rotation+viewport.angle)+'deg)',zIndex:chosen?3:wand==='select'?1:0,pointerEvents:!editing||wand==='bracket'||wand==='select'?'none':'auto',cursor:wand==='select'?'move':'pointer',boxSizing:'border-box'}}>
        {editing&&wand==='select'&&<button type="button" aria-label={'Select frame '+(frameIndex+1)} title={frame.name||'Select frame'}
          onPointerDown={e=>begin(e,'move',{type:'frame',id:frame.id})}
          style={{position:'absolute',top:-12,left:-12,pointerEvents:'auto',borderRadius:99,width:24,height:24,color:'#fff',
            border:'1px solid #ffffff77',background:chosen?'#3b7478':'#272d30',fontSize:11,cursor:'move'}}>{slides.indexOf(frame)+1||'–'}</button>}
        {chosen&&['tl','tr','bl','br'].map(c=>{const top=c[0]==='t',left=c[1]==='l';return <span key={c} onPointerDown={e=>begin(e,'resize',{type:'frame',id:frame.id},c)} style={{position:'absolute',top:top?-2:undefined,bottom:!top?-2:undefined,left:left?-2:undefined,right:!left?-2:undefined,width:13,height:13,borderTop:top?'2px solid #d0d5db':undefined,borderBottom:!top?'2px solid #d0d5db':undefined,borderLeft:left?'2px solid #d0d5db':undefined,borderRight:!left?'2px solid #d0d5db':undefined,pointerEvents:'auto',zIndex:2}}/>})}
        {chosen&&<button aria-label="Rotate bracket" title="Rotate bracket" onPointerDown={e=>begin(e,'rotate',{type:'frame',id:frame.id})} style={{position:'absolute',left:'50%',top:-25,zIndex:2,pointerEvents:'auto',...canvasHandleStyle(),width:24,height:24,padding:0}}>↻</button>}
      </div>})}
      {layout.objects.map(object=>{
        const world=objectWorld(object,layout.frames),p=project(world),chosen=editing&&selection?.type==='object'&&selection.id===object.id;
        const readingObject=!editing&&!!readingId&&(object.id===readingId||object.frameId===readingId)
          &&(object.type==='text'||object.width*viewport.zoom>120);
        const page=pages[object.pageKey],svg=page?.text?(object.type==='svg'?safeSvg(page.text):object.type==='diagram'?diagramSvg(page.text):''):'';
        const container=layout.frames.find(f=>f.id===object.frameId);
        const sheet=readingObject&&object.type==='svg'&&container&&object.x===0&&object.y===0&&object.width===container.width&&object.height===container.height;
        const reveal=container?.parentId&&!editing?Math.max(0,Math.min(1,(container.width*viewport.zoom-47)/105)):1;
        const style:React.CSSProperties={position:'absolute',opacity:reveal,left:p.x,top:p.y,width:object.width*viewport.zoom,height:object.height*viewport.zoom,
          transformOrigin:'0 0',transform:'rotate('+(world.rotation+viewport.angle)+'deg)',pointerEvents:!editing||wand==='bracket'||wand==='orange-wire'?'none':'auto',
          boxSizing:'border-box',cursor:wand==='select'?'move':'pointer',outline:chosen?'1px dashed rgba(188,205,212,.8)':'none',
          color:object.color,fontFamily:object.font,fontSize:readingObject?Math.max(object.height<70?11:17,Math.min(object.bold?48:23,object.fontSize*viewport.zoom)):object.fontSize*viewport.zoom,fontWeight:object.bold?'700':'400',fontStyle:object.italic?'italic':'normal',textAlign:object.align};
        return <div key={object.id} data-canvas-object={object.id} data-reading={readingObject} data-sheet={!!sheet} data-height={object.height*viewport.zoom} style={style} onPointerDown={e=>{
          if(!editing)return;
          if(wand==='blue-wire'){e.stopPropagation();connect({type:'object',id:object.id})}
          else if(wand==='select')begin(e,'move',{type:'object',id:object.id});
          else if(wand!=='bracket')onPaperClick(e);
        }} onDoubleClick={e=>{
          if(!editing||(e.target as HTMLElement).closest('a,textarea'))return;
          if(object.type==='text'||object.type==='svg'||object.type==='diagram')editObject(object);else focusItem(object);
        }}>
          {object.type==='text'?editingText===object.id?
            <textarea ref={textEditor} aria-label="Edit canvas text" autoFocus value={pageText} onChange={e=>setPageText(e.target.value)}
              onPointerDown={e=>e.stopPropagation()} onBlur={()=>setEditingText(null)}
              style={{width:'100%',height:'100%',boxSizing:'border-box',resize:'none',background:'rgba(12,14,16,.68)',color:'inherit',font:'inherit',textAlign:'inherit',border:0,outline:0}}/>:
            <div className="home-wiki" style={{width:'100%',height:'100%',overflow:readingObject?'visible':'hidden',overflowWrap:'anywhere',lineHeight:1.38,whiteSpace:'pre-wrap',scrollbarWidth:'thin'}}>
              {page?.html?<div dangerouslySetInnerHTML={{__html:page.html}}/>:page?.text}
            </div>
          :object.type==='book' ? (active && bookReader && object.symbol && object.bookId!==undefined
            ? <BookChart key={object.id} reader={bookReader} symbol={object.symbol} bookId={object.bookId}
                interactive={!editing && reveal>.9 && object.width*viewport.zoom>180} />
            : <span>Book reader unavailable</span>)
          :object.type==='image'?<img alt={object.mediaName||'Canvas image'} src={mediaUrl(object.id)} draggable={false} style={{width:'100%',height:'100%',objectFit:'contain'}}/>
          :object.type==='pdf'?<a href={mediaUrl(object.id)} target="_blank" rel="noreferrer" style={{display:'inline-block',maxWidth:'100%',color:'inherit',background:'rgba(20,24,28,.7)'}}>PDF · Open document</a>
          :svg?<img alt="SVG drawing" draggable={false} src={'data:image/svg+xml,'+encodeURIComponent(sheet?svg.replace('<svg ','<svg preserveAspectRatio="none" '):svg)} style={{width:'100%',height:'100%',objectFit:sheet?'fill':'contain'}}/>:null}
          {chosen&&<><button aria-label="Rotate object" title="Rotate object" onPointerDown={e=>begin(e,'rotate',{type:'object',id:object.id})} style={{position:'absolute',left:'50%',top:-26,...canvasHandleStyle(),width:24,height:24,padding:0}}>↻</button><span onPointerDown={e=>begin(e,'resize',{type:'object',id:object.id})} style={{position:'absolute',right:0,bottom:0,width:14,height:14,cursor:'nwse-resize',background:'rgba(220,225,231,.78)'}}/></>}
        </div>})}
    </div>
    <style>{`
      [data-reading=true] .home-wiki {text-rendering:optimizeLegibility}
      .home-wiki .mw-parser-output > :first-child { margin-top: 0 }
      .home-wiki p { margin: 0 0 .65em }
      .home-wiki a { color: inherit; text-decoration: underline; cursor: pointer }
      .home-wiki .mw-editsection { display: none }
      .home-wiki a {pointer-events:auto}
      [data-reading=true] .home-wiki {pointer-events:auto;cursor:text;user-select:text;scrollbar-color:currentColor transparent}
      [data-testid="home-canvas"] .home-wiki {overscroll-behavior:contain}
      [data-reading=true] .home-wiki p:last-child {margin-bottom:0}
      [data-testid="home-creative-inspector"] {text-shadow:0 1px 3px rgba(0,0,0,.4)}
      .home-slide {display:grid;grid-template-columns:19px 78px 1fr;align-items:center;gap:8px;border:none;background:transparent;color:#e5e7e9;padding:6px 4px;border-radius:8px;font-size:12px;text-align:left;cursor:pointer}
      .home-slide:hover,.home-slide[aria-current=true] {background:rgba(255,255,255,.09)}
      .home-slide-thumb {position:relative;display:block;width:78px;height:52px;border-radius:5px;overflow:hidden;background:#12171a;box-shadow:0 0 0 1px #ffffff20}
      [data-reading=true] .home-wiki a {cursor:pointer}
      .home-actions .home-mode {width:auto;gap:5px;padding:0 10px;font:500 12px var(--app-font-sans,system-ui)}
      .home-tools button[aria-pressed=true] {outline:1px solid #c7d0d7}
      .home-tools [role=toolbar] {align-items:center}
      .home-tools [role=toolbar] button {height:38px;min-width:32px}
      [data-testid="home-canvas"] {container-type:inline-size}
      [data-pan-held=true] .home-content,[data-pan-held=true] .home-content * {pointer-events:none!important}
      .home-actions,.home-tools,.home-save {position:absolute;z-index:15;display:flex;align-items:center;gap:3px;
        color:#f3f4f5;background:var(--paper-tools,linear-gradient(145deg,rgba(51,54,57,.78),rgba(23,25,28,.78)));backdrop-filter:var(--paper-filter,blur(4px));
        border:1px solid rgba(255,255,255,.2);border-radius:24px;padding:4px;box-shadow:inset 0 1px 0 #ffffff15,0 4px 18px #0002}
      [data-testid="home-canvas"] [data-testid="graph-navigation-controls"] button {background:transparent!important;border:none!important;border-radius:20px;width:clamp(24px,10cqw,34px)!important;height:32px!important}
      [data-testid="home-canvas"] [data-testid="graph-navigation-controls"] button:hover {background:#b8f7ff33!important}
      .home-actions {left:14px;top:12px}
      .home-wiki .mw-parser-output {white-space:normal}
      .home-wiki .mw-parser-output p:last-child {margin-bottom:0}
      .home-frame {outline:1px dashed #c4e8ed60}
      .home-frame.current {outline:1px solid #baf7ffcc}
      .home-frame.current button:first-of-type {transform:translate(-6px,-6px)}
      .home-frame.current button[aria-label="Rotate bracket"] {transform:translateX(-50%)}
      .home-tools {flex-direction:column;max-width:calc(100% - 16px);width:max-content;border-radius:16px;z-index:25}
      .home-tools button:focus-visible {outline:1px solid #baf7ff}
      .home-save {bottom:64px;right:16px;max-width:65%;font-size:11px;padding:6px 12px;pointer-events:none}
      .home-actions button,.home-tools button {display:inline-flex;gap:8px;align-items:center;justify-content:center;
        color:inherit;width:34px;height:34px;background:none;border:none;border-radius:20px;cursor:pointer}
      .home-actions button:hover,.home-tools button:hover,.home-tools button[aria-pressed=true],.home-actions button[aria-pressed=true] {background:#b9f8ff30}
      .home-actions .home-present {font:600 13px var(--app-font-sans,system-ui);width:auto;padding:0 13px 0 10px}
      [data-presenting=true] .home-actions {top:auto;bottom:10px;left:50%;transform:translateX(-50%);opacity:.68}
      [data-presenting=true] .home-actions:hover {opacity:1}
      @media (prefers-reduced-motion:reduce){.home-actions,.home-tools{transition:none}}
    `}</style>
    <div className="home-actions" role="group" aria-label="Presentation controls">
      {!presenting&&<button type="button" className="home-mode" title={editing?'Finish editing and lock the page':'Unlock editing'} aria-label={editing?'Done editing':'Edit canvas'} aria-pressed={editing}
        onClick={()=>{stopReading();setToolsOpen(!toolsOpen);setWand('select');setWireFrom(null);setEditingText(null);setSlideList(true);setInspectorOpen(false)}}>
        <svg width="19" height="19" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.6" fill="none" strokeLinecap="round">
          <path d="M3 19 15 7l2 2L5 21zM12 10l2 2M7 3v5M4.5 5.5h5M19 13v5m-2.5-2.5h5M19 2v4m-2-2h4"/>
        </svg>
        {editing?'Done':'Edit'}
      </button>}
      {active && (selectedTour || covers.length===1) && <button type="button" className="home-present"
        disabled={dirty||saving||wikiDirty||wikiSaving||revision===null}
        title="Preview timed slides and export a video" onClick={()=>{
          const frames=publicationSlides((selectedTour??covers[0]).id);
          if(frames.length)setStory({frames,objects:layout.objects,pages,reader:bookReader,mediaUrl});
        }}>Video</button>}
      {editing&&<button type="button" aria-label="Canvas tools" aria-expanded={!!palette}
        className="home-present" title="Right-click the canvas for tools (Shift+F10)"
        onClick={e=>{const box=e.currentTarget.getBoundingClientRect();if(palette)setPalette(null);else openPalette(box.left,box.bottom+6)}}>
        <ToolGlyph wand={wand}/>{wand==='select'?'Tools':TOOLS.find(t=>t.wand===wand)?.label}
      </button>}
      {!presenting&&slides.length>0&&<button type="button" className="home-present"
        onClick={()=>startPresentation(selectedTour?.id)}
        title={selectedTour?'Present '+selectedTour.name:'Select a report'}>
        <svg width="12" height="14" viewBox="0 0 12 14" fill="currentColor"><path d="M1 1 11 7 1 13Z"/></svg>
        {selectedTour||covers.length<2?'Present':'Reports'}
      </button>}
      {presenting&&<>
        <button aria-label="Previous presentation step" title="Previous" onClick={()=>travelSequence(-1)}>←</button>
        <button aria-label="Overview" title="Overview" onClick={cameraHome}><svg width="16" height="16" viewBox="0 0 16 16" stroke="currentColor" fill="none"><path d="M1 1h6v6H1zM9 1h6v6H9zM1 9h6v6H1zM9 9h6v6H9z"/></svg></button>
        <button aria-label="Next presentation step" title="Next" onClick={()=>travelSequence(1)}>→</button>
        <button aria-label="End presentation" title="End presentation (Esc)" onClick={endPresentation}>×</button>
      </>}
      {editing&&selection&&<button aria-label="Selection properties" title="Selection properties" onClick={()=>{setSlideList(false);setInspectorOpen(!inspectorOpen||slideList)}}>
        <svg viewBox="0 0 20 20" width="17" height="17" stroke="currentColor" fill="none" strokeWidth="1.5"><path d="M2 5h16M2 10h16M2 15h16"/><path strokeWidth="4" d="M6 3v4m8 1v4m-6 1v4"/></svg>
      </button>}
    </div>
    {active && story && <MarketStory story={story} close={()=>setStory(null)}/>}
    {editing&&palette&&<div className="home-tools" ref={paletteRef}
      style={{left:`clamp(8px,${palette.x}px,100% - 126px)`,top:`clamp(8px,${palette.y}px,100% - 172px)`}}
      onBlur={e=>{if(e.relatedTarget&&!e.currentTarget.contains(e.relatedTarget as Node)&&!(e.relatedTarget as Element).closest('[aria-label="Canvas tools"]'))setPalette(null)}}>
        <div role="toolbar" aria-label="Home canvas tools" style={{display:'grid',gridTemplateColumns:'repeat(3,34px)',gap:2}}>
          {TOOLS.map(item=><button key={item.wand} type="button" aria-label={item.label} title={item.label} aria-pressed={wand===item.wand}
            onClick={()=>{
              setWireFrom(null);setWand(item.wand);
              if(item.wand==='shape')return;
              setPalette(null);host.current?.focus({preventScroll:true});
              if(item.wand==='image'||item.wand==='pdf'){
                const rect=host.current!.getBoundingClientRect();
                setReplaceObjectId(null);uploadPoint.current=screenToWorld(rect.left+palette.x,rect.top+palette.y);
                requestAnimationFrame(()=>uploadInput.current?.click());
              }
            }}
            style={{color:item.wand==='blue-wire'?'#70caff':item.wand==='orange-wire'?'#ffb664':'#eefbff'}}>
            <ToolGlyph wand={item.wand}/>
          </button>)}
        </div>
        {wand==='shape'?<div role="group" aria-label="Shape kind" style={{display:'flex',justifyContent:'center',gap:6}}>
          {(['rectangle','circle','line'] as const).map(kind=><button key={kind} type="button" aria-label={kind} title={kind} aria-pressed={shapeKind===kind} onClick={()=>{setShapeKind(kind);setPalette(null);host.current?.focus({preventScroll:true})}} style={{...canvasToolButtonStyle(shapeKind===kind),width:32,height:32}}>
            <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24">{kind==='rectangle'?<rect x="4" y="6" width="16" height="12" rx="2" fill="none" stroke="currentColor" strokeWidth="1.7"/>:kind==='circle'?<circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" strokeWidth="1.7"/>:<path d="M4 17 20 7" fill="none" stroke="currentColor" strokeWidth="1.7"/>}</svg>
          </button>)}
        </div>:null}

    </div>}
    {!inspectorOpen&&!presenting&&(failure||dirty||wikiDirty||saving||wikiSaving)&&<span className="home-save" role="status">
      {failure?canvasErrorMessage(failure):'Saving…'}
    </span>}
    <RightGlassDrawer
      isOpen={inspectorOpen}
      title={!slideList&&selection&&(editing||selectedWire) ? (selectedObject ? (selectedObject.type === 'svg' ? 'DRAWING' : selectedObject.type.toUpperCase()) : selection.type === 'frame' ? 'BRACKET' : 'WIRE') : 'SLIDES'}
      onClose={()=>setInspectorOpen(false)}
      onOpen={()=>setInspectorOpen(true)}
      collapsedLabel={null}
      openAriaLabel="Open slides"
      defaultWidth={252}
      minWidth={248}
      maxWidth={310}
      top={0}
      right={0}
      bottom={0}
      storageKey="liquidaity.drawer.home-creative.v1.width"
      dataTestId="home-creative-inspector"
    >
      <div style={{display:'grid',alignContent:'start',gap:14,minHeight:'100%'}}>
        {slideList&&<>
          {covers.length > 0 && <label style={propertyLabelStyle}>Report
            <select style={propertyInputStyle} value={selectedTour?.id ?? ''} onChange={event=>{
              const id=event.target.value;
              const cover=covers.find(item=>item.id===id);
              if(!cover){
                if(presenting){returnView.current=null;setPresenting(false)}
                select(null);cameraFitAll();return;
              }
              if(presenting&&returnView.current)returnView.current.publication=id;
              focusItem(cover,false,true);
            }}>
              <option value="">All reports</option>
              {covers.map((cover,i)=><option key={cover.id} value={cover.id}>
                {i+1} · {cover.name || 'Untitled report'}
              </option>)}
            </select>
          </label>}
          {(editing?layout.frames:reportSlides).map((frame,i)=>{
            if(editing&&selectedTour&&coverFor(frame)?.id!==selectedTour.id)return null;
            const members=layout.objects.filter(o=>o.frameId===frame.id);
            const headline=members.filter(o=>o.type==='text').sort((a,b)=>b.fontSize-a.fontSize)[0];
            const image=members.find(o=>o.type==='image');
            const beneath=layout.objects.find(o=>o.type==='image'&&o.frameId===frame.parentId&&frame.x>=o.x&&frame.y>=o.y&&frame.x<o.x+o.width&&frame.y<o.y+o.height);
            const art=image??beneath;
            const name=frame.name||(headline&&pages[headline.pageKey]?.text.split('\n')[0].slice(0,64))||'Untitled frame';
            const number=(editing?slides:reportSlides).indexOf(frame)+1;
            if(!number&&!editing)return null;
            return <div key={frame.id} style={{display:'grid',gap:3}}>
            <div style={{display:'flex',alignItems:'center',gap:3,paddingLeft:frame.parentId?10:0}}>
            <button className="home-slide" style={{flex:1,minWidth:0,opacity:number?1:.64}} type="button" aria-current={selection?.id===frame.id}
              draggable={editing} onDragStart={event=>{dragSlide.current=frame.id;event.dataTransfer.setData('text/plain',frame.id)}}
              onDragEnd={()=>{dragSlide.current=null}} onDragOver={event=>{if(editing&&dragSlide.current){event.stopPropagation();event.preventDefault()}}}
              onDrop={event=>{
                if(!editing||!dragSlide.current)return;
                event.stopPropagation();event.preventDefault();
                const frames=[...layout.frames],from=frames.findIndex(f=>f.id===dragSlide.current);dragSlide.current=null;
                if(from<0||i===from)return;frames.splice(i,0,...frames.splice(from,1));changed({...layout,frames});
              }}
              onClick={()=>{
                if(!editing&&!presenting&&!frame.parentId){startPresentation(frame.id);return}
                setInspectorOpen(false);requestAnimationFrame(()=>focusItem(frame,false,editing||!frame.parentId))
              }}>
              <span>{number||'–'}</span>
              <span className="home-slide-thumb">
                {art?<img draggable={false} alt="" src={mediaUrl(art.id)} style={image?{width:'100%',height:'100%',objectFit:'contain'}:
                  {position:'absolute',maxWidth:'none',width:78*art.width/frame.width,left:(art.x-frame.x)*78/frame.width,top:(art.y-frame.y)*78/frame.width}}/>:
                <span style={{position:'absolute',inset:6,fontSize:5,lineHeight:1.4,overflow:'hidden'}}>{members.map(o=>pages[o.pageKey]?.text).join(' ')}</span>}
              </span>
              <span style={{lineHeight:1.4,fontWeight:frame.parentId?400:600,overflowWrap:'anywhere'}}>{name}</span>
            </button>
            {editing&&<button type="button" title={number?'Skip in presentation':'Include in presentation'}
              aria-label={(number?'Skip in presentation: ':'Include in presentation: ')+name} aria-pressed={!!number}
              style={{...propertyButtonStyle,width:28,padding:5,fontSize:15}}
              onClick={()=>setFrame(frame.id,{inPresentation:!number})}>{number?'−':'+'}</button>}
            </div>
            {!editing&&coverLinks.filter(w=>w.source===frame.id).map(w=>
              <button key={w.id} type="button" title={pages[w.id]?.text}
                aria-label={'Follow relationship to '+connectionName(w.target)}
                onClick={()=>{setInspectorOpen(false);requestAnimationFrame(()=>navigateWire(w))}}
                style={{border:0,background:'transparent',fontSize:12,textAlign:'left',padding:'0 6px 5px 28px',cursor:'pointer',color:'#f0b477'}}>
                ↗ {connectionName(w.target)}
              </button>)}
            </div>
          })}
          {!editing&&articleFrame&&layout.wires.filter(w=>w.color==='orange'&&w.source===articleFrame.id
            &&!coverLinks.includes(w)&&!reportSlides.some(frame=>frame.id===w.target))
            .map(w=><button key={w.id} type="button" title={pages[w.id]?.text} style={{...propertyButtonStyle,textAlign:'left'}}
              onClick={()=>{setInspectorOpen(false);requestAnimationFrame(()=>navigateWire(w))}}>
              <span aria-hidden="true" style={{color:'#ecac60'}}>↗ </span>{connectionName(w.target)}
            </button>)}
          {editing&&<button type="button" style={propertyButtonStyle} onClick={()=>{setWand('bracket');setInspectorOpen(false)}}>＋ Add frame</button>}
        </>}
        {!slideList&&editing&&<>
        {selectedObject?.type==='text'?<div style={{display:'grid',gap:10}}>
          <label style={propertyLabelStyle}>Font
            <select value={selectedObject.font} onChange={e=>setObject(selectedObject.id,{font:e.target.value})} style={propertyInputStyle}>
              <option>Inter</option><option>Georgia</option><option>Arial</option><option>Times New Roman</option>
            </select>
          </label>
          <div style={{display:'grid',gridTemplateColumns:'1fr 1fr',gap:8}}>
            <label style={propertyLabelStyle}>Size<input type="number" min={0.001} step="any" max={144} value={selectedObject.fontSize} onChange={e=>setObject(selectedObject.id,{fontSize:Number(e.target.value)})} style={propertyInputStyle}/></label>
            <label style={propertyLabelStyle}>Color<input type="color" value={selectedObject.color} onChange={e=>setObject(selectedObject.id,{color:e.target.value})} style={{...propertyInputStyle,height:30,padding:2}}/></label>
          </div>
          <div style={{display:'flex',gap:10,alignItems:'center',color:'#cbd1d8',fontSize:11}}>
            <label style={{display:'flex',gap:5,alignItems:'center'}}><input type="checkbox" checked={selectedObject.bold} onChange={e=>setObject(selectedObject.id,{bold:e.target.checked})}/> Bold</label>
            <label style={{display:'flex',gap:5,alignItems:'center'}}><input type="checkbox" checked={selectedObject.italic} onChange={e=>setObject(selectedObject.id,{italic:e.target.checked})}/> Italic</label>
          </div>
          <label style={propertyLabelStyle}>Alignment
            <select value={selectedObject.align} onChange={e=>setObject(selectedObject.id,{align:e.target.value as CanvasObject['align']})} style={propertyInputStyle}>
              <option value="left">Left</option><option value="center">Center</option><option value="right">Right</option>
            </select>
          </label>
          {editingText===selectedObject.id
            ? <div style={{fontSize:10,color:GRAPH_THEME.drawer.inputMuted}}>Editing on paper</div>
            : <button type="button" style={propertyButtonStyle} onClick={()=>{setInspectorOpen(false);editObject(selectedObject)}}>Edit on paper</button>}
          {editingText===selectedObject.id?<div onMouseDown={event=>event.preventDefault()} style={{display:'flex',gap:5,flexWrap:'wrap'}}>
            <button type="button" style={propertyButtonStyle} onClick={()=>formatWikiText("'''")}>B</button>
            <button type="button" style={propertyButtonStyle} onClick={()=>formatWikiText("''")}><i>I</i></button>
            <button type="button" style={propertyButtonStyle} onClick={()=>formatWikiText(String.fromCharCode(10)+'== ',' =='+String.fromCharCode(10))}>Heading</button>
            <button type="button" style={propertyButtonStyle} onClick={()=>formatWikiText('[[',']]')}>Link</button>
          </div>:null}
        </div>:null}
        {selectedObject?.type==='book' && <p>{selectedObject.symbol} · {selectedObject.bookId ? 'Saved Book' : 'Latest Book'}</p>}
        {selectedObject?.type==='image'?<div style={{display:'grid',gap:10}}>
          <div style={{fontSize:10,color:GRAPH_THEME.drawer.inputMuted,overflowWrap:'anywhere'}}>{selectedObject.mediaName||'Image'}</div>
          <button type="button" style={propertyButtonStyle} onClick={()=>chooseReplacement(selectedObject.id)}>Replace image</button>
        </div>:null}
        {selectedObject?.type==='pdf'?<div style={{display:'grid',gap:10}}>
          <div style={{fontSize:10,color:GRAPH_THEME.drawer.inputMuted,overflowWrap:'anywhere'}}>{selectedObject.mediaName||'PDF'}</div>
          <a href={mediaUrl(selectedObject.id)} target="_blank" rel="noreferrer" style={{color:'#cbd1d8',fontSize:11}}>Open original PDF</a>
        </div>:null}
        {selectedObject?.type==='svg'||selectedObject?.type==='diagram'?<div style={{display:'grid',gap:8}}>
          <label style={propertyLabelStyle}>{selectedObject.type==='diagram'?'Diagram · node labels and index pairs':'SVG drawing'}<textarea
            placeholder={selectedObject.type==='diagram'?'{"nodes":["A","B"],"edges":[[0,1]]}':undefined} rows={7} value={pageText} disabled={!activePage} onChange={e=>setPageText(e.target.value)} style={{...propertyInputStyle,minHeight:120,resize:'vertical',fontFamily:'monospace'}}/></label>
        </div>:null}
        {selectedObject&&<details key={selectedObject.id} style={{fontSize:12,color:'#cbd1d8'}}>
          <summary style={{cursor:'pointer',padding:'4px 0'}}>Arrange</summary>
          <div style={{display:'grid',gap:10,paddingTop:8}}>
        {selectedObject&&<div style={{display:'flex',gap:6}}>
          {[-1,1].map(dir=><button type="button" key={dir} style={propertyButtonStyle} onClick={()=>{
            const objects=[...layout.objects],from=objects.indexOf(selectedObject),to=from+dir;
            if(to<0||to>=objects.length)return;
            [objects[from],objects[to]]=[objects[to],objects[from]];changed({...layout,objects});
          }}>{dir<0?'Send back':'Bring forward'}</button>)}
          {selectedObject.frameId&&<button type="button" style={propertyButtonStyle} onClick={()=>select({type:'frame',id:selectedObject.frameId!})}>Parent</button>}
        </div>}

          </div>
        </details>}
        {selectedFrame?<div style={{display:'grid',gap:10}}>
          <label style={propertyLabelStyle}>Name<input value={selectedFrame.name} onChange={e=>setFrame(selectedFrame.id,{name:e.target.value})} style={propertyInputStyle}/></label>
          <label style={propertyLabelStyle}>Video caption<textarea rows={3} maxLength={180} style={propertyInputStyle}
            value={selectedFrame.caption??''} onChange={e=>setFrame(selectedFrame.id,{caption:e.target.value})}/></label>
          <label style={propertyLabelStyle}>Duration · {selectedFrame.seconds??6} s
            <input type="range" min={2} max={30} step={1} value={selectedFrame.seconds??6}
              onChange={e=>setFrame(selectedFrame.id,{seconds:Number(e.target.value)})}/></label>
          <label style={propertyLabelStyle}>Transition
            <select style={propertyInputStyle} value={selectedFrame.transition??'turn'}
              onChange={e=>setFrame(selectedFrame.id,{transition:e.target.value as Frame['transition']})}>
              <option value="turn">3D page turn</option><option value="fade">Fade</option><option value="cut">Cut</option>
            </select></label>
          <label style={propertyLabelStyle}>Parent bracket
            <select value={selectedFrame.parentId||''} onChange={e=>moveFrameToParent(selectedFrame.id,e.target.value||null)} style={propertyInputStyle}>
              <option value="">Paper</option>{layout.frames.filter(frame=>frame.id!==selectedFrame.id).map(frame=><option key={frame.id} value={frame.id}>{frame.name||'Bracket '+frame.id.slice(0,5)}</option>)}
            </select>
          </label>
          <div style={{display:'flex',gap:6}}>
            <button type="button" style={propertyButtonStyle} onClick={()=>reorderFrame(selectedFrame.id,-1)}>Earlier frame</button>
            <button type="button" style={propertyButtonStyle} onClick={()=>reorderFrame(selectedFrame.id,1)}>Later frame</button>
          </div>
        </div>:null}
        </>}
        {!slideList&&selectedWire?<div style={{display:'grid',gap:10}}>
          <div style={{fontSize:11,color:selectedWire.color==='blue'?'#67b7e2':'#e9a554'}}>{selectedWire.color==='blue'?'Blue reading order':'Orange relationship'}</div>
          <div style={{fontSize:11,color:GRAPH_THEME.drawer.inputMuted,overflowWrap:'anywhere'}}>From {connectionName(selectedWire.source)} to {connectionName(selectedWire.target)}</div>
          {!editing ? <div style={{fontSize:13,lineHeight:1.5,whiteSpace:'pre-wrap'}}>{pageText}</div> : selectedWire.color==='blue'
            ? <div style={{display:'flex',gap:6}}><button type="button" style={propertyButtonStyle} onClick={()=>reorderBlueWire(selectedWire.id,-1)}>Earlier</button><button type="button" style={propertyButtonStyle} onClick={()=>reorderBlueWire(selectedWire.id,1)}>Later</button></div>
            : <><label style={propertyLabelStyle}>Relationship<textarea rows={5} value={pageText} disabled={!activePage} onChange={e=>setPageText(e.target.value)} style={{...propertyInputStyle,minHeight:84,resize:'vertical'}}/></label></>}
          <button type="button" style={propertyButtonStyle} onClick={()=>{setInspectorOpen(false);requestAnimationFrame(()=>navigateWire(selectedWire))}}>Follow connection</button>
        </div>:null}
        {editing&&<div style={{display:'flex',alignItems:'center',gap:6,paddingTop:8,borderTop:'1px solid rgba(200,208,216,.10)'}}>
          <button type="button" aria-label="Undo" title="Undo" disabled={!undo.length} style={{...propertyButtonStyle,width:30,height:28,padding:0,fontSize:16}} onClick={undoAction}>↶</button>
          <button type="button" aria-label="Redo" title="Redo" disabled={!redo.length} style={{...propertyButtonStyle,width:30,height:28,padding:0,fontSize:16}} onClick={redoAction}>↷</button>
          {selection&&<button type="button" aria-label="Delete selection" title="Delete selection" style={propertyButtonStyle} onClick={removeSelection}>Delete</button>}
          {layoutError&&dirty&&<button type="button" style={propertyButtonStyle} disabled={saving||revision===null} onClick={()=>void saveLayout()}>Retry</button>}
          {activePage?.error&&activePage.dirty&&<button type="button" style={propertyButtonStyle} disabled={activePage.saving} onClick={()=>void saveWikiDraft()}>Retry edit</button>}
          <span role="status" aria-live="polite" style={{marginLeft:'auto',fontSize:10,color:failure?'#d9a195':saveStatus==='saving'||wikiSaving?'#c1c8cf':dirty||wikiDirty?'#c5ad76':'#94a59a'}}>
            {failure?'Needs attention':revision===null?'Loading…':wikiSaving?'Saving Wiki…':saving?'Saving…':wikiDirty?'Wiki edit pending':dirty?'Layout pending':'Saved'}
          </span>
        </div>}
        {failure?<div role="alert" aria-live="polite" style={{fontSize:11,lineHeight:1.4,color:'#d9a195'}}>{canvasErrorMessage(failure)}</div>:null}
        {previewWarning&&!failure&&<div role="status" style={{fontSize:11,lineHeight:1.4,color:GRAPH_THEME.drawer.inputMuted}}>Showing original Wiki text. Formatting is unavailable.</div>}
      </div>
    </RightGlassDrawer>
  </div>;
}
