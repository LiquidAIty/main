/**
 * Entity: Trading
 * Relationship: Projects cumulative research sums and numerical trials with stable playback axes and inspection of each contributing receipt.
 */
import {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import type {Point} from './QuantResultsSheet';
import type {Accounts, Playback, Timeline} from './useNativeTrials';
import {accumulationMesh, pointBatch, researchTotals, trialMesh, TrajectoryLayer} from './QuantTrajectoryLayer';
import './quantSurface.css';

type Props = {
  rows: Point[];
  focusBot?:string;
  timeline?:Timeline;
  accounts?:Accounts;
  playback?:Playback;
  dates?:{from:string;to:string};
  period?:string[];
  loadedRows: Point[];
  loaded: number;
  expected: number;
  fields: string[];
  metrics: string[];
  label: (key:string)=>string;
  format: (key:string,v:number)=>string;
  selected: string;
  live: boolean;
  pending: boolean;
  executionStatus?:string;
  onSelect: (id:string)=>void;
};
const numeric=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
const clamp=(v:number,low:number,high:number)=>Math.max(low,Math.min(high,v));
const home={angle:.78,tilt:Math.PI/4,zoom:1};
const botName=(r:Point)=>String(r.botLabel||r.bot).replace('/long','').replaceAll('_',' ');
const parameterLabels:Record<string,string>={entryLength:'Entry length (bars)',exitLength:'Exit length (bars)',
  stopMultiple:'Stop distance (ATR)',allocation:'Allocation (%)'};
const moneyKeys=new Set(['cumulative_capital','pnl','realized_pnl','unrealized_pnl','median_trade','mean_trade','gross_wins','gross_losses',
  'peak_commitment','avg_commitment','exposure','peak_funding','minimum_cash','dollar_drawdown','worst_loss','cumulative_net','session_net','fees','avg_active_capital','pnl_per_1000']);
const choices=['X','Y','Z','Color by'];
function present(row:Point,k:string){
  return numeric(row[k]);
}
function varies(rows:Point[],key:string){
  let first:Point|undefined;
  for(const row of rows)if(present(row,key)){
    if(!first)first=row;
    else if(row[key]!==first[key])return true;
  }
  return false;
}
export function surfaceFields(rows:Point[],parameters:string[]){
  if(new Set(rows.map(r=>r.bot)).size!==1||new Set(rows.map(r=>r.ticker)).size!==1||
     new Set(rows.map(r=>r.studyId)).size!==1)return [];
  return parameters.filter(k=>varies(rows,k));
}
const neutral=[68,76,89];
const blue=[neutral,[11,58,140],[18,114,232],[58,181,255],[153,226,255]];
const aqua=[neutral,[5,100,96],[6,170,144],[34,230,186],[160,255,221]];
const loss=[neutral,[110,34,43],[172,48,53],[224,73,66],[255,133,114]];
const profitKeys=new Set(['session_net','cumulative_net','realized_pnl','pnl']);
export function elevationColor(value:number,maximum:number,green=false){
  const ramp=value<0?loss:green?aqua:blue;
  const magnitude=clamp(Math.abs(value)/(maximum||1),0,1);
  const at=Math.pow(magnitude,.73)*(ramp.length-1),i=Math.min(ramp.length-2,Math.floor(at));
  return ramp[i].map((v,j)=>Math.round(v+(ramp[i+1][j]-v)*(at-i)));
}
function palette(zero:number|null,green=false){
  const color=(t:number)=>{
    const level=clamp(t,0,1);
    if(zero==null)return elevationColor(.08+.92*level,1);
    return elevationColor(level-zero,level<zero?zero:1-zero,green);
  };
  const css=(t:number)=>'rgb('+color(t).join(',')+')';
  const stops=Array.from({length:33},(_,i)=>i/32);
  if(zero!=null&&zero>0&&zero<1)stops.push(zero);
  const gradient='linear-gradient(90deg,'+stops.sort((a,b)=>a-b).map(t=>css(t)+' '+100*t+'%').join(',')+')';
  return {color,css,gradient};
}
type Sample={row:Point;u:number;v:number;h:number};
type Edge={u:number;v:number};
function levels(low:number,high:number){
  const raw=(high-low)/6,base=10**Math.floor(Math.log10(raw));
  const step=base*([1,2,5,10].find(n=>n*base>=raw)??10);
  const marks:number[]=[];
  for(let i=Math.ceil(low/step);i<=Math.floor(high/step)&&marks.length<12;i++){
    if(i*step>low&&i*step<high)marks.push(i*step);
  }
  return marks;
}

// Only neighboring, uniquely measured cells of one parameter grid can support an isoline.
export function contourLines(points:Sample[],keys:string[],marks:number[]){
  const [x,y,z]=keys;
  if(!x?.startsWith('param:')||!y?.startsWith('param:')||!z||z.startsWith('param:'))return [];
  const otherInputs=new Set(points.flatMap(p=>Object.keys(p.row).filter(k=>k.startsWith('param:')&&k!==x&&k!==y)));
  if([...otherInputs,'studyId','bot','ticker','timeframe'].some(k=>new Set(points.map(p=>p.row[k])).size>1))return [];
  const xs=[...new Set(points.map(p=>p.u))].sort((a,b)=>a-b);
  const ys=[...new Set(points.map(p=>p.v))].sort((a,b)=>a-b);
  const grid=new Map<string,Sample|null>();
  for(const p of points){
    const cell=p.u+','+p.v;
    grid.set(cell,grid.has(cell)?null:p);
  }
  const lines:{level:number;a:Edge;b:Edge}[]=[];
  for(let i=1;i<xs.length;i++)for(let j=1;j<ys.length;j++){
    const cell=[[i-1,j-1],[i,j-1],[i,j],[i-1,j]].map(([a,b])=>grid.get(xs[a]+','+ys[b]));
    if(cell.some(p=>!p))continue;
    for(const level of marks){
      const hits:Edge[]=[];
      for(let side=0;side<4;side++){
        const a=cell[side]!,b=cell[(side+1)%4]!;
        const lo=Number(a.row[z]),hi=Number(b.row[z]);
        if((lo<level)===(hi<level))continue;
        const t=(level-lo)/(hi-lo);
        hits.push({u:a.u+t*(b.u-a.u),v:a.v+t*(b.v-a.v)});
      }
      // Leave ambiguous saddle cells open instead of assuming a direction.
      if(hits.length===2)lines.push({level,a:hits[0],b:hits[1]});
    }
  }
  return lines;
}

// Resolve overrides first. Sparse columns must vary on the same completed receipts.
export function surfaceAxes(rows:Point[],metrics:string[],parameters:string[],manual:string[]){
  const inputs=surfaceFields(rows,parameters);
  const available=[...inputs,...metrics.filter(k=>k!=='profit_factor'&&varies(rows,k))];
  const axes=['','',''];
  let plotted=rows;
  function assign(i:number,key:string){
    if(!available.includes(key)||axes.includes(key))return false;
    const shared=plotted.filter(row=>present(row,key));
    if(![key,...axes.filter(Boolean)].every(k=>varies(shared,k)))return false;
    axes[i]=key;
    plotted=shared;
    return true;
  }
  for(const i of [0,1,2])assign(i,manual[i]);
  const defaults=available.includes('profit_session')?['ticker_axis','profit_session','session_net']:
    available.includes('invested_days')?['peak_commitment','invested_days','pnl']:['gross_losses','peak_commitment','pnl'];
  for(const i of [2,0,1])if(!axes[i])assign(i,defaults[i]);
  for(const i of [0,1,2])if(!axes[i])[...inputs,'drawdown','trades',...available].some(k=>assign(i,k));
  return {axes,available,plotted};
}

// Keep the exact study endpoints and zero. Compression is display-only and
// uses one fixed transition scale per dollar axis across all playback dates.
export function visualAxis(rows:Point[],key:string,cap:boolean,position=true,adaptive=false){
  if(key==='ticker_axis'||key==='profit_session')cap=false;
  return numericAxis(rows.map(r=>r[key]).filter(numeric),key,cap,position,adaptive);
}
function numericAxis(values:number[]|Float64Array,key:string,cap:boolean,position:boolean,adaptive:boolean){
  values.sort((a,b)=>a-b);
  const q=(p:number)=>values[Math.floor((values.length-1)*p)];
  const spread=q(.75)-q(.25);
  const money=position&&moneyKeys.has(key);
  const lower=cap&&spread>0?Math.max(q(0),q(.25)-1.5*spread):q(0);
  const upper=cap&&spread>0?Math.min(q(1),q(.75)+1.5*spread):q(1);
  const low=money?Math.min(0,lower):lower,high=money?Math.max(0,upper):upper;
  const amounts=adaptive?values.filter(v=>v!==0).map(Math.abs).sort((a,b)=>a-b):[];
  const pivot=amounts[Math.floor(amounts.length/2)]*.5;
  const transform=pivot?(v:number)=>Math.asinh(v/pivot):(v:number)=>v;
  const offset=transform(low),span=transform(high)-offset;
  // A filter with no purchases still has a real capital origin.
  const constantPosition=key==='cumulative_capital'&&low===0?0:.5;
  const fraction=(v:number)=>span===0?constantPosition:clamp((transform(v)-offset)/span,0,1);
  const valueAt=(t:number)=>pivot?pivot*Math.sinh(offset+t*span):offset+t*span;
  return {key,low,high,fraction,valueAt,capped:(r:Point)=>Number(r[key])<low||Number(r[key])>high,
    coord:(r:Point)=>fraction(Number(r[key]))};
}
type Axis=ReturnType<typeof visualAxis>;

// A ribbon stays within a single ticker. Its vertices are five-session
// means of recorded results. Empty periods break the ribbon.
export function terrainSections(rows:Point[],height:string){
  const byTicker=new Map<number,Map<number,{count:number;date:number;value:number}>>();
  for(const row of rows){
    const x=row.ticker_axis,y=row.profit_session,z=row[height];
    if(!numeric(x)||!numeric(y)||!numeric(z))continue;
    const bins=byTicker.get(x)??new Map<number,{count:number;date:number;value:number}>();
    const index=Math.floor(y/5);
    const bin=bins.get(index)??{count:0,date:0,value:0};
    bin.count++;bin.date+=y;bin.value+=z;
    bins.set(index,bin);byTicker.set(x,bins);
  }
  return [...byTicker].flatMap(([x,bins])=>[...bins].flatMap(([i,a])=>{
    const b=bins.get(i+1);
    return b?[{x,i,y0:a.date/a.count,z0:a.value/a.count,y1:b.date/b.count,z1:b.value/b.count}]:[];
  }));
}

function terrainPaths(rows:Point[],dims:Axis[],project:(u:number,v:number,h:number)=>{x:number;y:number;depth:number},colors:ReturnType<typeof palette>){
  const [x,y,z]=dims;
  const point=(u:number,v:number,h:number)=>project(u,v,h);
  const step=.47/(x.high-x.low);
  const path=(p:{x:number;y:number})=>p.x.toFixed(2)+' '+p.y.toFixed(2);
  const elevations=levels(z.low,z.high);
  const cells=terrainSections(rows,z.key).map(c=>{
    const u=(c.x-x.low)/(x.high-x.low),l=clamp(u-step,0,1),r=clamp(u+step,0,1);
    const v0=(c.y0-y.low)/(y.high-y.low),v1=(c.y1-y.low)/(y.high-y.low);
    const h0=clamp((c.z0-z.low)/(z.high-z.low),0,1),h1=clamp((c.z1-z.low)/(z.high-z.low),0,1);
    const a=point(l,v0,h0),b=point(r,v0,h0),d=point(l,v1,h1),e=point(r,v1,h1);
    const h=(h0+h1)/2;
    let contours='';
    for(const level of elevations){
      if((c.z0<level)===(c.z1<level))continue;
      const v=v0+(v1-v0)*(level-c.z0)/(c.z1-c.z0);
      const at=(level-z.low)/(z.high-z.low);
      contours+='M'+path(point(l,v,at))+'L'+path(point(r,v,at));
    }
    return {key:c.x+'-'+c.i,depth:(a.depth+e.depth)/2,h,contours,
      shape:'M'+path(a)+'L'+path(b)+'L'+path(e)+'L'+path(d)+'Z',
      edge:'M'+path(a)+'L'+path(d)+'M'+path(b)+'L'+path(e)};
  }).sort((a,b)=>b.depth-a.depth);
  if(!cells.length)return null;
  return <g className="surface-terrain" aria-hidden="true" pointerEvents="none">
    {cells.map(c=><path key={c.key} d={c.shape} fill={colors.css(c.h)}
      stroke={colors.css(c.h)} strokeWidth=".7" opacity={.84-.085*c.depth}/>)}
    {cells.map(c=><path key={'edge'+c.key} className="terrain-contours" stroke={colors.css(c.h)} d={c.contours}/>)} 
  </g>;
}
type Vertex={x:number;y:number;depth:number;h:number};
type Triangle=[Vertex,Vertex,Vertex];
type Projection=(u:number,v:number,h:number)=>{x:number;y:number;depth:number};

// Only occupied measurement bins get a patch. Shared corners are interpolated
// from adjacent occupied bins. No triangle can span a missing bin.
export function performanceMesh(samples:Sample[],project:Projection,n:number,z?:Axis){
  const cells=new Map<number,{u:number;v:number;h:number;count:number}>();
  for(const p of samples){
    const k=Math.min(n-1,Math.floor(p.u*n))*(n+1)+Math.min(n-1,Math.floor(p.v*n));
    const c=cells.get(k)??{u:0,v:0,h:0,count:0};
    c.count++;c.u+=p.u;c.v+=p.v;c.h+=z?Number(p.row[z.key]):p.h;cells.set(k,c);
  }
  for(const c of cells.values()){c.u/=c.count;c.v/=c.count;c.h/=c.count;if(z)c.h=z.fraction(c.h);}
  const triangles:Triangle[]=[];
  // No area can be inferred from an isolated result.
  if(cells.size<4)return triangles;
  const vertex=(u:number,v:number,h:number)=>({...project(u,v,h),h});
  function corner(i:number,j:number){
    let h=0,count=0;
    for(const u of [i-1,i])for(const v of [j-1,j]){
      if(u<0||v<0||u>=n||v>=n)continue;
      const c=cells.get(u*(n+1)+v);
      if(c){h+=c.h;count++;}
    }
    return vertex(i/n,j/n,h/count);
  }
  for(const [key,cell] of cells){
    const i=Math.floor(key/(n+1)),j=key%(n+1);
    const center=vertex(cell.u,cell.v,cell.h);
    const edges=[corner(i,j),corner(i+1,j),corner(i+1,j+1),corner(i,j+1)];
    for(let k=0;k<4;k++)triangles.push([center,edges[k],edges[(k+1)%4]]);
  }
  return triangles;
}

function Terrain({mesh,width,height,colors}:{mesh:Triangle[];width:number;height:number;colors:ReturnType<typeof palette>}){
  const canvas=useRef<HTMLCanvasElement>(null);
  useLayoutEffect(()=>{
    const target=canvas.current,ctx=target?.getContext('2d');
    if(!target||!ctx)return;
    const ratio=Math.min(1.5,window.devicePixelRatio||1);
    const w=target.width=Math.ceil(width*ratio),h=target.height=Math.ceil(height*ratio);
    const pixels=ctx.createImageData(w,h),depth=new Float32Array(w*h).fill(Infinity);
    const ramp=Array.from({length:1025},(_,i)=>colors.color(i/1024));
    // Orthographic barycentric interpolation with depth testing. Luminance is
    // signed elevation only, apart from a faint contour and directional shading.
    for(const [a,b,c] of mesh){
      const det=(b.y-c.y)*(a.x-c.x)+(c.x-b.x)*(a.y-c.y);
      if(Math.abs(det)<.0001)continue;
      const l=Math.max(0,Math.floor(Math.min(a.x,b.x,c.x)*ratio)),r=Math.min(w-1,Math.ceil(Math.max(a.x,b.x,c.x)*ratio));
      const t=Math.max(0,Math.floor(Math.min(a.y,b.y,c.y)*ratio)),bottom=Math.min(h-1,Math.ceil(Math.max(a.y,b.y,c.y)*ratio));
      const dx=((b.y-c.y)*(a.h-c.h)+(c.y-a.y)*(b.h-c.h))/det;
      const dy=((c.x-b.x)*(a.h-c.h)+(a.x-c.x)*(b.h-c.h))/det;
      const contourWidth=Math.min(.085,Math.max(.009,Math.hypot(dx,dy)*8));
      const shade=.9+.1*Math.tanh((dy-dx)*60);
      for(let y=t;y<=bottom;y++)for(let x=l;x<=r;x++){
        const u=(x+.5)/ratio-c.x,v=(y+.5)/ratio-c.y;
        const m=((b.y-c.y)*u+(c.x-b.x)*v)/det;
        const k=((c.y-a.y)*u+(a.x-c.x)*v)/det;
        if(m<-.00001||k<-.00001||m+k>1.00001)continue;
        const z=m*a.h+k*b.h+(1-m-k)*c.h;
        const d=m*a.depth+k*b.depth+(1-m-k)*c.depth;
        const at=y*w+x;
        if(d>=depth[at])continue;
        depth[at]=d;
        const rgb=ramp[Math.round(clamp(z,0,1)*1024)];
        const edge=Math.abs(z*16-Math.round(z*16))/contourWidth;
        const light=shade+.48*Math.exp(-edge*edge)+.08*Math.exp(-edge*.45);
        for(let j=0;j<3;j++)pixels.data[at*4+j]=rgb[j]*light;
        pixels.data[at*4+3]=234;
      }
    }
    ctx.putImageData(pixels,0,0);
  },[mesh,width,height,colors]);
  return <foreignObject className="surface-terrain" pointerEvents="none" aria-hidden="true" width={width} height={height}>
    <canvas ref={canvas} style={{width:'100%',height:'100%',display:'block'}}/>
  </foreignObject>;
}

function TimeControl({playback:p}:{playback:Playback}){
  const last=p.calendar.length-1;
  if(last<1)return null;
  const text=(i:number)=>dateLabel.format(new Date(p.calendar[i]+'T00:00:00Z'));
  return <div className="surface-time" role="group" aria-label="Historical playback">
    <button type="button" aria-label={p.playing?'Pause':'Play'} onClick={()=>p.set(p.index===last?p.start:p.index,!p.playing)}>
      {p.playing?'Ⅱ':'▶'}</button>
    <time dateTime={p.calendar[p.start]}>{text(p.start)}</time>
    <div className="session-range">
      <i style={{left:100*p.start/last+'%',right:100*(last-p.index)/last+'%'}}/>
      <input type="range" min={0} max={last} step={1} value={p.start} aria-label="First trading session" aria-valuetext={text(p.start)}
        onChange={e=>p.set(p.index,false,Math.min(p.index,Number(e.target.value)))}/>
      <input type="range" min={0} max={last} step={1} value={p.index} aria-label="Last trading session" aria-valuetext={text(p.index)}
        onChange={e=>p.set(Math.max(p.start,Number(e.target.value)))}/>
    </div>
    <time dateTime={p.calendar[p.index]}>{text(p.index)}</time>
    <button type="button" aria-pressed={p.full} onClick={()=>p.set(-1)}>Full Year</button>
  </div>;
}

export function sessionRows(annual:Point[],timeline:Timeline,period:string[]){
  const dates=[...new Set([...period,...annual.flatMap(row=>(timeline[row.id]??[]).map(s=>s.session))])].sort();
  const order=new Map(dates.map((day,i)=>[day,i]));
  const tickers=[...new Set(annual.map(r=>String(r.ticker)))].sort();
  const points=annual.flatMap(row=>{
    let cumulative=0;
    return (timeline[row.id]??[]).map(s=>({
      id:row.id,bot:row.bot,botLabel:row.botLabel,ticker:row.ticker,mode:row.mode,timeframe:row.timeframe,category:row.category,
      ticker_axis:tickers.indexOf(String(row.ticker)),profit_session:order.get(s.session)!,booked:s.session,
      session_net:s.profit,cumulative_net:(cumulative+=s.profit),sessionTrades:s.trades,observation:row.id+'@'+s.session,
    }));
  });
  return {points,dates,tickers};
}
export function accountPoints(annual:Point[],accounts:Accounts,dates:string[]):Point[]{
  const ordinals=new Map(dates.map((day,i)=>[day,i]));
  const tickers=[...new Set(annual.map(r=>String(r.ticker)))].sort();
  return annual.flatMap(row=>(accounts[row.id]??[]).flatMap(([day,peak,fees,net,losses,trades,invested])=>{
    const sequence=ordinals.get(day);
    if(sequence==null||!numeric(invested))return [];
    return [{id:row.id,bot:row.bot,botLabel:row.botLabel,ticker:row.ticker,mode:row.mode,
      timeframe:row.timeframe,category:row.category,ticker_axis:tickers.indexOf(String(row.ticker)),
      profit_session:sequence,booked:day,cumulative_capital:invested,peak_commitment:peak,fees,
      cumulative_net:net,gross_losses:losses,gross_wins:net+losses,trades,observation:row.id+'@'+day}];
  }));
}
const dateLabel=new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'});
const keyOf=(row:Point)=>String(row.observation??row.id);

export function QuantSurface({rows:annual,loadedRows:all,loaded,expected,fields,metrics:annualMetrics,label,format,selected,onSelect,live,pending,executionStatus,timeline,period,dates,playback,accounts,focusBot}:Props){
  const [manual,choose]=useState<string[]>([]);
  const [cap,setCap]=useState(!accounts);
  const [colorChoice,setColor]=useState('height');
  const fullStudy=!!playback?.calendar.length;
  const playingHistory=!!playback?.through;
  const layout=fullStudy?playback!.view:undefined;
  const capitalTime=layout==='performance'&&!!accounts;
  const series=useMemo(()=>timeline&&Object.keys(timeline).length?
    sessionRows(all,timeline,fullStudy?playback!.calendar:period??[]):null,[all,timeline,period,fullStudy,playback?.calendar]);
  const dated=!!series&&(layout?true:manual.includes('profit_session')||manual.includes('session_net')||!manual[1]||!manual[2]);
  const loadedRows:Point[]=useMemo(()=>!dated||!series?all:capitalTime?accountPoints(all,accounts!,series.dates):series.points,
    [all,dated,series,capitalTime,accounts]);
  const rows=useMemo(()=>{
    if(!dated)return annual;
    const included=new Set(annual.map(row=>row.id));
    return loadedRows.filter(row=>included.has(row.id)&&(!dates?.from||String(row.booked)>=dates.from)
      &&(!dates?.to||String(row.booked)<=dates.to)&&(!playback?.through||String(row.booked)<=playback.through));
  },[annual,loadedRows,dated,dates,playback?.through]);
  const metrics=useMemo(()=>capitalTime?['cumulative_capital','profit_session','cumulative_net','peak_commitment','gross_wins','gross_losses','fees','trades']:
    dated?['ticker_axis','profit_session','session_net',...(fullStudy?['cumulative_net']:annualMetrics)]:
    playingHistory?['cumulative_capital','peak_commitment','gross_losses','realized_pnl','fees','trades','gross_wins','peak_efficiency']:annualMetrics,
    [capitalTime,dated,annualMetrics,fullStudy,playingHistory]);
  const pinned=useRef<{manual:string[];axes:string[]}|null>(null);
  const model=useMemo(()=>{
    if(fullStudy){
      const defaults=capitalTime?['profit_session','cumulative_capital','cumulative_net']:
        ['profit_session','ticker_axis',layout==='session'?'session_net':'cumulative_net'];
      const available=[...metrics,...(dated||playingHistory?[]:surfaceFields(rows,fields))].filter(k=>defaults.includes(k)||varies(loadedRows,k));
      const requested=manual.map(k=>available.includes(k)?k:'');
      const axes=defaults.map((d,i)=>requested[i]||(!requested.includes(d)?d:''));
      for(let i=0;i<3;i++)if(!axes[i])axes[i]=available.find(k=>!axes.includes(k))??'';
      return {axes,available,plotted:rows.filter(row=>axes.every(k=>numeric(row[k])))};
    }
    const prior=pinned.current;
    const overrides=prior?.manual===manual?prior.axes:manual;
    const requested=dated?['ticker_axis','profit_session','session_net'].map((key,i)=>overrides[i]||key):overrides;
    return surfaceAxes(rows,metrics,fields,requested);
  },[rows,metrics,fields,manual,capitalTime,loadedRows,dated,layout,fullStudy,playingHistory]);
  useEffect(()=>{
    if(!pending&&model.axes.every(Boolean))pinned.current={manual,axes:model.axes};
  },[model,pending,manual]);
  const {axes,available,plotted}=model;
  const active=axes.filter(Boolean);
  const flat=active.length===2,details=active.length<2;
  const paths=capitalTime&&!!series&&active[0]==='profit_session'&&active[1]==='cumulative_capital'&&active[2]==='cumulative_net';
  const [autoScale,setAutoScale]=useState(true);
  const [terrain,setTerrain]=useState(false);
  const adaptive=autoScale&&paths;
  // A range edit changes only the visible index interval. Recompute the
  // prefix arrays if and only if the study or included receipt set changes.
  const included=paths?JSON.stringify(annual.map(row=>row.id).sort()):'';
  const totals=useMemo(()=>{
    if(!included||!accounts||!series)return null;
    const ids=new Set<string>(JSON.parse(included));
    return researchTotals(all.filter(row=>ids.has(row.id)),accounts,series.dates);
  },[included,accounts,all,series]);
  const sumAxes=useMemo(()=>{
    if(!totals?.count)return null;
    return {
      capital:numericAxis(totals.capital.slice(),'cumulative_capital',cap,true,adaptive),
      net:numericAxis(totals.net.slice(),'cumulative_net',cap,true,adaptive),
    };
  },[totals,cap,adaptive]);
  // Preserve the study scale during filtering. A live batch establishes its range
  // once. Fit again at completion, on Reset, or when the cap setting changes.
  const [fit,setFit]=useState(0);
  const locked=useRef(new Map<string,Axis>());
  const scales=useMemo(()=>{
    const result=new Map<string,Axis>();
    for(const k of [...new Set([...active,colorChoice])]){
      if(!available.includes(k))continue;
      if(sumAxes&&k==='cumulative_capital'){result.set(k,sumAxes.capital);continue;}
      if(sumAxes&&k==='cumulative_net'){result.set(k,sumAxes.net);continue;}
      const source=k.startsWith('param:')?rows:loadedRows;
      const lockKey=JSON.stringify([fit,cap,adaptive,k,active.includes(k)]);
      let dim=live?locked.current.get(lockKey):undefined;
      if(!dim||(!cap&&source.some(r=>numeric(r[k])&&dim!.capped(r)))){
        dim=k==='profit_session'&&series?visualAxis([{...source[0],profit_session:0},{...source[0],profit_session:series.dates.length-1}],k,false):
          visualAxis(source,k,cap,active.includes(k),adaptive&&(k==='cumulative_capital'||k==='cumulative_net'));
      }
      result.set(k,dim);
    }
    return result;
  },[model,rows,loadedRows,live,cap,fit,colorChoice,adaptive,sumAxes]);
  useEffect(()=>{
    if(!live){locked.current.clear();return;}
    if(!pending)for(const [k,dim] of scales)if(dim.high>dim.low)
      locked.current.set(JSON.stringify([fit,cap,adaptive,k,active.includes(k)]),dim);
  },[scales,live,pending,cap,fit,adaptive]);
  const dims=active.map(key=>scales.get(key)!);
  const colorOptions=metrics.filter(k=>k!=='ticker_axis'&&k!=='profit_session'&&available.includes(k)&&varies(loadedRows,k));
  const color=colorChoice==='uniform'||colorOptions.includes(colorChoice)?colorChoice:'height';
  const colorKey=color==='height'?active.at(-1):color==='uniform'?undefined:color;
  const colorScale=colorKey?scales.get(colorKey):undefined;
  const [aquaGains,setAquaGains]=useState(false);
  const colorZero=colorScale&&profitKeys.has(colorScale.key)?colorScale.fraction(0):null;
  const colors=useMemo(()=>palette(colorZero,aquaGains),[colorZero,aquaGains]);
  const colorCoordinate=(r:Point)=>colorKey==='cumulative_net'&&numeric(r.sum_net)?colorScale!.fraction(r.sum_net):
    colorKey==='cumulative_capital'&&numeric(r.sum_capital)?colorScale!.fraction(r.sum_capital):colorScale?.coord(r);
  const inkFor=(r:Point)=>!colorKey?'#90bdcb':numeric(r[colorKey])&&colorScale?colors.css(colorCoordinate(r)!):'none';
  const missingColor=colorKey?plotted.filter(row=>!numeric(row[colorKey])).length:0;
  const name=(key:string)=>key==='cumulative_net'||key==='realized_pnl'?'Cumulative realized P&L ($)':key==='ticker_axis'?'Ticker':key==='profit_session'?'Date':key==='session_net'?'Session net P&L ($)':
    key==='pnl'&&series?'Annual net P&L ($)':parameterLabels[key.slice(6)]??label(key);
  const value=(key:string,v:Point[string])=>key==='ticker_axis'&&numeric(v)&&series?series.tickers[v]:key==='profit_session'&&numeric(v)&&series?.dates[v]?
    dateLabel.format(new Date(series.dates[v]+'T00:00:00Z')):numeric(v)?format(key==='session_net'||key==='cumulative_net'?'pnl':key,v):
    typeof v==='string'?v.replace('/long','').replaceAll('_',' '):'Unavailable';
  function control(i:number){
    const current=i===3?color:axes[i];
    const overridden=i===3?color!=='height':!!current&&current===manual[i];
    const option=(k:string)=>{
      const reason=!available.includes(k)?rows.some(r=>present(r,k))?'constant or incompatible':'unavailable':'';
      return <option key={k} value={k} disabled={!!reason}>{name(k)}{reason?' · '+reason:''}</option>;
    };
    return <label key={i} className="surface-selector" data-override={overridden}
      title={i===3?color==='height'?'Height (Z)':color==='uniform'?'Uniform color':name(color):current?name(current):'No varying value'}>
      <b>{choices[i]}</b>
      <select aria-label={i===3?'Color by':'Axis '+choices[i]} value={current} onChange={event=>{
        const next=event.target.value;
        if(i===3){setColor(next);return;}
        if(next&&!available.includes(next))return;
        const updates=axes.slice();
        const other=next?axes.indexOf(next):-1;
        if(other>=0&&other!==i)updates[other]=current;
        updates[i]=next;
        choose(updates);
      }}>
        {i===3?<><option value="height">Height (Z)</option>
          {colorOptions.map(option)}
          <option value="uniform">Uniform color</option></>:<>
          {!current&&<option value="" disabled>No varying value</option>}
          <optgroup label="Performance">{metrics.map(option)}</optgroup>
          <optgroup label="Strategy parameters">{fields.map(option)}</optgroup>
        </>}
      </select>
    </label>;
  }
  const [camera,move]=useState(home);
  const [hover,setHover]=useState('');
  const [chosenObservation,focusObservation]=useState('');
  const [size,resize]=useState({width:920,height:420});
  const svg=useRef<SVGSVGElement>(null);
  const drag=useRef<{x:number;y:number;camera:typeof home;moved:boolean}|null>(null);
  const previousArrivals=useRef<Set<string>|null>(null);
  const [arrivals,setArrivals]=useState(new Map<string,number>());
  const wasLive=useRef(false);
  useEffect(()=>{
    if(pending||!live&&!wasLive.current)return;
    const prev=previousArrivals.current;
    previousArrivals.current=new Set(loadedRows.map(keyOf));
    wasLive.current=live;
    if(!prev)return;
    const added=loadedRows.filter(r=>!prev.has(keyOf(r)));
    if(added.length)setArrivals(new Map(added.map((r,i)=>[keyOf(r),i])));
  },[loadedRows,live,pending]);
  useEffect(()=>{
    if(!arrivals.size)return;
    const timer=window.setTimeout(()=>setArrivals(new Map()),900);
    return ()=>window.clearTimeout(timer);
  },[arrivals]);
  useEffect(()=>{
    if(!svg.current||typeof ResizeObserver==='undefined')return;
    const observer=new ResizeObserver(([entry])=>{
      const {width,height}=entry.contentRect;
      if(width&&height)resize({width,height});
    });
    observer.observe(svg.current);
    return ()=>observer.disconnect();
  },[]);
  const [width,height]=[size.width,size.height];
  const compact=width<650||height<225;
  const mid=width/2;
  function resetCamera(){move(home);locked.current.clear();setFit(v=>v+1);}
  const {angle,tilt,zoom}=camera;
  const sin=Math.sin(angle),cos=Math.cos(angle);
  const depthSpan=(Math.abs(sin)+Math.abs(cos))/2;
  const diameter=Math.max(50,Math.min(width-(compact?66:92),height*2.85))*zoom;
  const vertical=Math.max(48,height-50)*zoom;
  // Leave room for both the zero plane and the most extreme session.
  const floorDepth=vertical*Math.sin(tilt)*(paths?.53:1);
  const rise=paths?Math.min(vertical-.60*floorDepth,vertical*1.13*Math.cos(tilt)):vertical*.82*Math.cos(tilt);
  const base=height*.5-10+rise*.5;
  const swapped=active[0]==='profit_session'&&active[1]==='ticker_axis';
  const calendarPlane=!flat&&!details&&(swapped||active[0]==='ticker_axis'&&active[1]==='profit_session');
  const performancePlane=fullStudy&&capitalTime&&!flat&&!details&&active.slice(0,2).includes('profit_session');
  const dateOnX=(calendarPlane||performancePlane)&&active[0]==='profit_session';
  function project(u:number,v:number,h:number){
    if(flat)return {x:mid+(u-.5)*diameter*.86,y:height*.46-(v-.5)*vertical,depth:0};
    if(calendarPlane||performancePlane){if(dateOnX)u=1-u;else v=1-v;}
    const depth=((u-.5)*sin+(v-.5)*cos)/depthSpan;
    return {x:mid+(dateOnX?-1:1)*((u-.5)*cos-(v-.5)*sin)*diameter/Math.SQRT2,
      y:base-depth*floorDepth*.30-h*rise,depth};
  }
  const topKey=active.at(-1)??'pnl';
  function cameraPoint(u:number,v:number,h:number){
    const p=project(u,v,h);
    return {...p,depth:flat?0:.49*(p.depth*Math.cos(tilt)-(2*h-1)*Math.sin(tilt))};
  }
  const top=dims[dims.length-1];
  const signed=dims.find(d=>profitKeys.has(d.key))??top;
  const zero=signed&&signed.low<=0&&signed.high>=0?signed.fraction(0):null;
  const onPlane=(s:number,t:number,level:number)=>signed===top?project(s,flat?level:t,level):
    signed===dims[0]?project(level,s,t):project(s,level,t);
  const points=useMemo(()=>details||paths&&plotted.length>128?[]:plotted.map(row=>{
    const u=dims[0].coord(row),v=dims[1].coord(row),h=flat?v:dims[2].coord(row);
    return {row,u,v,h,...project(u,v,h)};
  }).sort((a,b)=>b.depth-a.depth),[model,camera,size,cap,fit,sumAxes,adaptive]);
  const marks=top&&numeric(top.low)&&numeric(top.high)?levels(top.low,top.high):[];
  const contours=flat?[]:contourLines(points,active,marks);
  const noTrades=(r:Point)=>r.trades===0&&r.peak_commitment===0;
  const noLoss=(r:Point)=>!noTrades(r)&&r.gross_losses===0;
  const zoomBy=(delta:number)=>move(c=>({...c,zoom:clamp(c.zoom+delta,.5,3)}));
  const ticks=[0,.125,.25,.375,.5,.625,.75,.875,1];
  const readout=(r:Point,k:string)=>name(k)+' '+value(k,r[k]);
  const keys=[...new Set([...active,...(colorKey?[colorKey]:[]),...(!dated&&!playingHistory?['pnl']:[]),
    ...fields.filter(k=>available.includes(k))])];
  const title=(r:Point)=>[r.ticker,botName(r),r.category,r.timeframe,r.mode,...keys.map(k=>readout(r,k)),
    noTrades(r)?'No trades':noLoss(r)?'No gross losses':'',dims.some(d=>d.capped(r))?'Position capped':''].filter(Boolean).join(' · ');
  const fromX=dateOnX?(sin>=0?1:0):flat||sin>=0?0:1;
  const fromY=(performancePlane||calendarPlane)&&!dateOnX?(cos>=0?1:0):flat||cos>=0?0:1;
  const terrainLayer=useMemo(()=>{
    if(paths||!terrain||focusBot||live||pending||executionStatus!=='completed'||arrivals.size)return null;
    if(performancePlane){
      const mesh=performanceMesh(points,project,all.length>500?30:21,top);
      return mesh.length?<Terrain mesh={mesh} width={width} height={height} colors={colors}/>:null;
    }
    if(!calendarPlane)return null;
    return swapped?terrainPaths(plotted,[dims[1],dims[0],dims[2]],(u,v,h)=>project(v,u,h),colors):terrainPaths(plotted,dims,project,colors);
  },[model,paths,terrain,live,pending,executionStatus,arrivals,camera,size,cap,fit,sumAxes,adaptive,colors,all.length,focusBot]);
  const short=(key:string,v:number|string)=>{
    if(typeof v==='number'&&moneyKeys.has(key))
      return v.toLocaleString('en-US',{style:'currency',currency:'USD',notation:'compact',maximumFractionDigits:1});
    return value(key,v);
  };
  function axisTitle(dim:typeof dims[number],i:number){
    const at=(v:number)=>i===0?project(v,fromY,0):i===1?project(fromX,v,0):project(fromX,1-fromY,v);
    const start=at(0),end=at(1),center=at(.5);
    const verticalAxis=i===2||flat&&i===1;
    const side=center.x>mid?1:-1;
    const key=dim.key;
    const tx=clamp(center.x+(verticalAxis?side*53:flat?0:side*26),15,width-15);
    const ty=verticalAxis?center.y:Math.min(height-6,center.y+32);
    return <g key={key} className="surface-axis" data-axis={key}>
      <line x1={start.x} y1={start.y} x2={end.x} y2={end.y}/>
      <text x={tx} y={ty} transform={verticalAxis?'rotate(-90 '+tx+' '+ty+')':undefined}>
        {choices[axes.indexOf(key)]} · {paths&&key==='cumulative_net'?'Σ Realized net P&L ($)':paths&&key==='cumulative_capital'?'Σ Capital invested ($)':key==='cumulative_capital'?'Capital invested ($)':key==='gross_wins'?'Gross profits ($)':key==='realized_pnl'?'Net realized ($)':key==='avg_active_capital'?'Average invested ($)':key==='invested_days'?'Invested days':key==='peak_commitment'?'Peak capital ($)':key==='pnl_per_1000'?'Net P&L / $1K':name(key)}</text>
      {(key==='cumulative_capital'&&dim.low===0&&dim.high===0?[0]:[dim.low,dim.high]).map((v,j)=>{
        const p=at(j);
        const tick=short(key,v);
        const offset=verticalAxis?side*25:flat?0:side*(key==='profit_session'?48:j===fromX&&i===0||j===fromY&&i===1?36:16);
        return <text className="surface-tick" key={j} x={clamp(p.x+offset,38,width-38)} y={Math.min(height-3,p.y+(verticalAxis?3:15))}>
          {tick.length>17?tick.slice(0,16)+'…':tick}<title>{value(key,v)}</title></text>;
      })}
    </g>;
  }
  const resolved=!!terrainLayer&&new Set(annual.map(r=>r.bot)).size>1;
  const gpu=(paths||plotted.length>128)&&!details&&!terrainLayer;
  const [inspection,inspectPoint]=useState<Point|null>(null);
  const [picked,pickPoint]=useState<Point|null>(null);
  const locate=(r:Point)=>{
    const u=dims[0].coord(r),v=dims[1].coord(r),h=flat?v:dims[2].coord(r);
    return {...cameraPoint(u,v,h),u,v,h,ink:colorScale?colorScale.coord(r):.65};
  };
  const first=paths?playback?.start??0:0,last=paths?playback?.index??0:0;
  const land=useMemo(()=>{
    if(!gpu||!totals||!sumAxes)return null;
    const ink=(row:Point,v:number,h:number)=>colorKey==='cumulative_net'?h:
      colorKey==='cumulative_capital'?v:colorScale?colorScale.coord(row):.65;
    return accumulationMesh(totals,sumAxes.capital.fraction,sumAxes.net.fraction,cameraPoint,ink,arrivals);
  },[gpu,totals,sumAxes,camera,size,colorKey,arrivals,colorKey==='cumulative_net'||colorKey==='cumulative_capital'?null:colorScale]);
  const trials=useMemo(()=>gpu&&!paths?
    trialMesh(pointBatch(plotted,locate,arrivals,r=>r.id===selected?2:1)):null,
    [gpu,paths,model,camera,size,cap,fit,arrivals,selected,colorKey]);
  const geometry=land??trials;
  const selection=annual.find(r=>r.id===selected);
  const visiblePick=(row:Point|null)=>{
    if(!row||!geometry||!annual.some(r=>r.id===row.id))return null;
    if(!totals)return row;
    const day=Number(row.profit_session),index=totals.column.get(row.id);
    return index!=null&&day>=first&&day<=last?geometry.get(day*totals.count+index):null;
  };
  const selectedObservation=visiblePick(picked);
  const inspected=visiblePick(inspection);
  const locatePick=(r:Point)=>{
    const u=dims[0].coord(r);
    const v=numeric(r.sum_capital)?dims[1].fraction(r.sum_capital):dims[1].coord(r);
    const h=flat?v:numeric(r.sum_net)?dims[2].fraction(r.sum_net):dims[2].coord(r);
    return {row:r,u,v,h,...project(u,v,h)};
  };
  const column=totals?.column.get(selected);
  const lastMark=column!=null&&land?land.get(last*land.stride+column):undefined;
  const selectedMark=selectedObservation?.id===selected?selectedObservation:lastMark;
  const highlight=selectedMark?locatePick(selectedMark):points.find(p=>p.row.id===selected&&keyOf(p.row)===chosenObservation)
    ??points.find(p=>p.row.id===selected);
  const focused=inspected??rows.find(r=>keyOf(r)===hover)??highlight?.row??selection;
  const hoverMark=inspected&&locatePick(inspected);
  function inspect(r:Point|null){
    inspectPoint(old=>old&&r&&keyOf(old)===keyOf(r)?old:r);
  }
  function pick(r:Point){
    pickPoint(r);inspectPoint(null);focusObservation(keyOf(r));onSelect(r.id);
  }
  return <figure className="lab-surface" data-resolved={resolved} data-camera={totals?.count===1?'focused':'study'} aria-label="Performance landscape">
    <div className="surface-tools">
      {choices.map((_,i)=>control(i))}
      <button type="button" className="surface-auto" title="Restore the study axes. Keep the current filters and color."
        onClick={()=>{pinned.current=null;choose([]);}}>Reset axes</button>
    </div>
    <div className="surface-actions">
      {fullStudy&&<select aria-label="Landscape" value={layout} onChange={e=>{
        playback!.setView(e.target.value as Playback['view']);choose([]);setColor('height');pinned.current=null;
      }}><option value="performance">Performance</option><option value="historical">Historical</option>
        <option value="session">Session net P&amp;L</option></select>}
      <label className="surface-toggle">Cap outliers <input type="checkbox" checked={cap} onChange={e=>setCap(e.target.checked)}/></label>
      {paths&&<label className="surface-toggle" title="Compress extreme capital and profit values using an inverse hyperbolic sine scale. Turn off for linear dollars.">
        Adaptive scale <input type="checkbox" checked={autoScale} onChange={e=>setAutoScale(e.target.checked)}/></label>}
      <label className="surface-toggle">Aqua gains <input type="checkbox" checked={aquaGains} onChange={e=>setAquaGains(e.target.checked)}/></label>
      {!paths&&(calendarPlane||performancePlane)&&<label className="surface-toggle" title="Secondary view. Interpolated mean elevations in occupied cells.">
        Aggregated terrain <input type="checkbox" checked={terrain} onChange={e=>setTerrain(e.target.checked)}/></label>}
      <div className="surface-camera">
        <button type="button" aria-label="Zoom out" onClick={()=>zoomBy(-.15)}>−</button>
        <button type="button" aria-label="Zoom in" onClick={()=>zoomBy(.15)}>+</button>
        <button type="button" onClick={resetCamera}>Reset</button>
      </div>
    </div>
    <svg className="surface-plot" ref={svg} viewBox={'0 0 '+width+' '+height} role="group" tabIndex={0}
      aria-label="Drag to rotate, use arrow keys to tilt or turn. Select a dot to locate its backtest."
      onKeyDown={e=>{
        if(!['ArrowRight','ArrowLeft','ArrowUp','ArrowDown','Home','+','-'].includes(e.key))return;
        e.preventDefault();
        if(e.key==='Home')resetCamera();
        else if(e.key==='+'||e.key==='-')zoomBy(e.key==='+'?.15:-.15);
        else move(c=>({...c,angle:c.angle+(e.key==='ArrowLeft'?-.12:e.key==='ArrowRight'?.12:0),
          tilt:clamp(c.tilt+(e.key==='ArrowUp'?.05:e.key==='ArrowDown'?-.05:0),.20,1.22)}));
      }}
      onPointerDown={e=>{if(e.button===0)drag.current={x:e.clientX,y:e.clientY,camera,moved:false};}}
      onPointerMove={e=>{
        const d=drag.current;
        if(!d||!e.buttons)return;
        const dx=e.clientX-d.x,dy=e.clientY-d.y;
        if(!d.moved&&Math.hypot(dx,dy)<4)return;
        d.moved=true;e.currentTarget.setPointerCapture(e.pointerId);
        setHover('');inspect(null);move({...d.camera,angle:d.camera.angle+dx*.008,tilt:clamp(d.camera.tilt+dy*.003,.20,1.22)});
      }} onPointerUp={()=>{drag.current=null;}} onPointerCancel={()=>{drag.current=null;}}
      onPointerLeave={()=>{setHover('');inspect(null);if(!drag.current?.moved)drag.current=null;}}>
      {!details&&<><g className="surface-grid">{ticks.map(t=>{
        const a=project(0,t,0),b=project(1,t,0),c=project(t,0,0),d=project(t,1,0);
        return <path key={t} d={'M'+a.x+' '+a.y+'L'+b.x+' '+b.y+'M'+c.x+' '+c.y+'L'+d.x+' '+d.y}/>;
      })}</g>
      <g className="surface-contours" pointerEvents="none">
        {!calendarPlane&&!performancePlane&&marks.filter(v=>v!==0).map(v=>{
          const h=(v-Number(top.low))/(Number(top.high)-Number(top.low));
          const a=project(0,flat?h:1-fromY,h),b=project(1,flat?h:1-fromY,h);
          return <line key={v} x1={a.x} y1={a.y} x2={b.x} y2={b.y}/>;
        })}
        {contours.map(({a,b,level},i)=>{
          const h=(level-Number(top.low))/(Number(top.high)-Number(top.low));
          const start=project(a.u,a.v,h),end=project(b.u,b.v,h);
          return <line key={i} data-interpolated={level} x1={start.x} y1={start.y} x2={end.x} y2={end.y}/>;
        })}
      </g>
      {zero!=null&&<g className="surface-zero" data-zero={zero}>
        {ticks.map(t=>{
          const a=onPlane(0,t,zero),b=onPlane(1,t,zero),c=onPlane(t,0,zero),d=onPlane(t,1,zero);
          if(flat&&t!==0)return null;
          return <path key={t} d={'M'+a.x+' '+a.y+'L'+b.x+' '+b.y+(flat?'':'M'+c.x+' '+c.y+'L'+d.x+' '+d.y)}/>;
        })}
        {zero*rise>14&&(1-zero)*rise>14&&<text x={onPlane(fromX,1-fromY,zero).x-9} y={onPlane(fromX,1-fromY,zero).y-3}>
          {moneyKeys.has(signed.key)?'$0':'0'}</text>}
      </g>}
      {terrainLayer}
      {dims.map(axisTitle)}</>}
      {geometry&&<TrajectoryLayer model={geometry} first={first} last={last} combined={paths} width={width} height={height} color={colors.color} inspect={inspect} select={pick}/>}
      <g className="surface-marks" data-gpu={gpu}>
      {useMemo(()=>points.length>128?null:points.map(p=>{
        const {row}=p;
        const tickerMatch=selection?.ticker===row.ticker,botMatch=selection?.bot===row.bot;
        const related=tickerMatch||botMatch;
        const measurement=colorKey?row[colorKey]:null;
        const ink=inkFor(row);
        const radius=points.length>450?.97:1.55;
        const key=keyOf(row),delay=arrivals.get(key);
        const selectPoint=()=>pick(row);
        return <circle key={key} className={'surface-dot'+(delay==null?'':' surface-arrival')}
            style={{transform:'translate('+p.x+'px,'+p.y+'px)',animationDelay:delay==null?undefined:Math.min(300,delay*12)+'ms'}}
            data-ticker-highlight={tickerMatch?row.ticker:undefined} data-bot-highlight={botMatch?row.bot:undefined}
            data-inspected={row.id===selected||undefined}
            onPointerEnter={()=>setHover(key)} onPointerLeave={()=>setHover('')}
            onFocus={()=>setHover(key)} onBlur={()=>setHover('')}
            onClick={selectPoint} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();selectPoint();}}}
            role="button" tabIndex={0} aria-label={title(row)} data-configuration={row.id} data-session={row.booked}
            data-x={row[axes[0]]} data-y={row[axes[1]]} data-z={row[axes[2]]} data-color={measurement}
            r={radius} fill={ink} stroke={related||ink==='none'?'#d6e6f8':'transparent'}
            strokeWidth={related||ink==='none'?.85:2.1}/>;
      }),[model,camera,size,cap,fit,sumAxes,adaptive,arrivals,selected,colorKey,colors,live,pending,gpu])}
      </g>
      {hoverMark&&<circle cx={hoverMark.x} cy={hoverMark.y} r={3} fill={inkFor(hoverMark.row)} stroke={inkFor(hoverMark.row)} strokeWidth=".8" pointerEvents="none"/>}
      {resolved&&hover&&points.filter(p=>keyOf(p.row)===hover).map(p=>
        <circle key={hover} cx={p.x} cy={p.y} r="3.2" fill={inkFor(p.row)} stroke={inkFor(p.row)} strokeWidth=".8" pointerEvents="none"/>)}
      {highlight&&<g data-highlight={highlight.row.id} pointerEvents="none" className="surface-focus" stroke={inkFor(highlight.row)}>
        <circle cx={highlight.x} cy={highlight.y} r={6}/>
      </g>}
    </svg>
    {details?<div className="surface-details">
      <strong>{!annual.length?pending?'Loading backtests…':live?'Waiting for the first completed backtest':'No matching backtests':
        annual.length===1?'Backtest details':'Fewer than two varying dimensions'}</strong>
      {annual.map(r=><button type="button" key={r.id} aria-pressed={selected===r.id} onClick={()=>onSelect(r.id)}>
        {r.ticker} · {botName(r)} · {readout(r,'pnl')} · {readout(r,'peak_commitment')} · {readout(r,'trades')}
      </button>)}
    </div>:<aside className="surface-readout">
      {focused?<><strong>{focused.ticker} · {botName(focused)}</strong>
        {paths?<><span>{value('profit_session',focused.profit_session)} · {focused.timeframe}</span>
          <span>Invested {value('cumulative_capital',focused.cumulative_capital)}</span>
          <span>Realized {value('cumulative_net',focused.cumulative_net)}</span>
          {keys.filter(k=>!active.includes(k)).map(k=><span key={k}>{readout(focused,k)}</span>)}</>:
          <><span>{focused.mode} · {focused.category} · {focused.timeframe}</span>
          {keys.map(k=><span key={k}>{readout(focused,k)}</span>)}</>}
        {numeric(focused.sum_count)&&<><span>Sum through #{focused.sum_count} of {totals?.count}</span>
          <span>Σ invested {value('cumulative_capital',focused.sum_capital)}</span>
          <span>Σ realized {value('cumulative_net',focused.sum_net)}</span></>}
        {paths&&typeof focused.holding==='boolean'?<span>{focused.measured?'Transaction':'Idle'} · {focused.holding?'Holding shares':'Flat'}</span>:
          noTrades(focused)?<span>No trades</span>:noLoss(focused)&&<span>No gross losses</span>}</>:null}
    </aside>}
    {live&&<div className="surface-count"><small>Running · completed / expected</small>
      <strong>{loaded.toLocaleString('en-US')}<span> / {Number.isFinite(expected)?expected.toLocaleString('en-US'):'—'}</span></strong></div>}
    <figcaption>
      {live&&<small>{annual.length.toLocaleString('en-US')} backtests · {(totals?totals.count*(last-first+1):points.length).toLocaleString('en-US')} {dated?'session points':'points'}</small>}
      {paths&&<span className="surface-scale-note" title="Running totals of independent historical backtests in ticker, bot and receipt order. No funded portfolio is simulated.">Research aggregate · No shared portfolio</span>}
      {!!totals?.missing&&<small>{totals.missing} missing history</small>}
      {adaptive&&<span className="surface-scale-note" title="Capital and profit use inverse hyperbolic sine scaling. Settings restores the linear scale.">Adaptive Y/Z</span>}
      {details?null:colorKey&&colorScale?<div className="surface-scale" data-metric={colorKey}>
        <strong>{name(colorKey)}</strong><span>{value(colorKey,colorScale.low)}</span>
        <i aria-hidden="true" style={{background:colors.gradient}}/>
        <span>{value(colorKey,colorScale.high)}</span>
        {missingColor>0&&<small>{missingColor} unfilled · missing measurement</small>}
      </div>:<span>Uniform color</span>}
      {terrainLayer&&<small className="terrain-note" title="Interpolated from arithmetic means of measured checkpoints in occupied cells. Hover to inspect the underlying observations.">Interpolated means</small>}
      {contours.length>0&&<span>Interpolated contours · measured points</span>}
      {rows.length>plotted.length&&<small>{(rows.length-plotted.length).toLocaleString('en-US')} missing coordinates</small>}
    </figcaption>
    {fullStudy&&<TimeControl playback={playback!}/>}
  </figure>;
}
