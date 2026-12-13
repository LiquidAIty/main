/**
 * Entity: Trading
 * Relationship: Projects individual Quant trials in contour and rotatable height views and passes selected parameter bounds to the study editor.
 */
import { useMemo, useRef, useState } from 'react';

type Trial = { id:string; bot:string; mode:string } & Record<string,string|number|boolean|null>;
type Settings = Record<string,string|number|boolean|null>;
type Vertex = {x:number;y:number;z:number;c:number|null;row:Trial};
type Bounds = [number,number,number,number];
export type StudyRegion = {bot:string;ticker:string;fixed:Settings;ranges:Record<string,[number,number]>};
type Props = {
  rows:Trial[]; configurations:Record<string,Settings>; metrics:Record<string,string>;
  selected:string; frontier:string[]; canRefine:boolean;
  choose:(id:string)=>void; pin:(ids:string[])=>void; refine:(value:StudyRegion)=>void;
  label:(key:string)=>string; display:(key:string,value:unknown)=>string;
};
const finite=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value);
const unit=(n:number,lo:number,hi:number)=>lo===hi?.5:(n-lo)/(hi-lo);
const extent=(values:number[])=>[Math.min(...values),Math.max(...values)] as const;
const field=(key:string)=>'param:'+key;
const print=(x:unknown)=>String(x??'—').replaceAll('_',' ');
const levels=[.125,.25,.375,.5,.625,.75,.875];
const tones=['#2f568e','#337bb1','#409eaf','#50b69f','#91c785','#d7d477','#f4b459','#f08051'];
const shade=(c:number|null)=>c==null?'#88949a':tones[Math.min(7,Math.floor(c*8))];

// A triangle needs three unambiguous measured corners of one adjacent grid cell.
// No extrapolation across empty rows, competing configurations, or categorical axes.
export function landscapeFaces(points:Vertex[]){
  const columns=new Map<number,Map<number,Vertex|null>>();
  const ys=[...new Set(points.map(p=>p.y))].sort((a,b)=>a-b);
  const next=new Map(ys.slice(1).map((y,i)=>[ys[i],y]));
  for(const point of points){
    const column=columns.get(point.x)??new Map<number,Vertex|null>();
    column.set(point.y,column.has(point.y)?null:point);
    columns.set(point.x,column);
  }
  const xs=[...columns.keys()].sort((a,b)=>a-b);
  const faces:Vertex[][]=[];
  for(const [i,x] of xs.slice(1).entries()){
    const left=columns.get(xs[i])!,right=columns.get(x)!;
    for(const y of new Set([...left.keys(),...right.keys()])){
      const top=next.get(y);
      if(top===undefined)continue;
      const corners=[left.get(y),right.get(y),right.get(top),left.get(top)];
      if(corners.includes(null))continue;
      const face=corners.filter((v):v is Vertex=>!!v);
      if(face.length>=3)faces.push(face.slice(0,3));
      if(face.length===4)faces.push([face[2],face[3],face[0]]);
    }
  }
  return faces;
}

function blend(a:Vertex,b:Vertex,t:number){
  return {...a,x:a.x+t*(b.x-a.x),y:a.y+t*(b.y-a.y),z:a.z+t*(b.z-a.z),
    c:a.c==null||b.c==null?null:a.c+t*(b.c-a.c)};
}
function isoline(face:Vertex[],height:number){
  const line:Vertex[]=[];
  face.forEach((a,i)=>{
    const b=face[(i+1)%3];
    if((a.z<height)!==(b.z<height))line.push(blend(a,b,(height-a.z)/(b.z-a.z)));
  });
  return line;
}
function subdivide([a,b,c]:Vertex[],depth:number):Vertex[][]{
  if(!depth)return [[a,b,c]];
  const ab=blend(a,b,.5),bc=blend(b,c,.5),ca=blend(c,a,.5);
  return [[a,ab,ca],[ab,b,bc],[ca,bc,c],[ab,bc,ca]].flatMap(t=>subdivide(t,depth-1));
}

export function QuantLandscape({rows,configurations,metrics,selected,frontier,canRefine,choose,pin,refine,label,display}:Props){
  const [fields,setFields]=useState<string[]>([]);
  const [slice,setSlice]=useState('');
  const [three,setThree]=useState(true);
  const [angle,rotate]=useState(-32);
  const [tilt,elevate]=useState(28);
  const [focus,inspect]=useState('');
  const [bounds,setBounds]=useState<Bounds>();
  const drag=useRef<{x:number;y:number;angle:number;tilt:number}|null>(null);
  const config=(r:Trial):Settings=>configurations[r.id]??configurations[r.mode]??{};
  const parameters=useMemo(()=>[...new Set(rows.flatMap(r=>Object.keys(r).filter(k=>k.startsWith('param:'))))]
    .filter(k=>new Set(rows.map(r=>r[k]).filter(finite)).size>1),[rows]);
  const values=Object.keys(metrics).filter(k=>rows.some(r=>finite(r[k])));
  const axes=[...parameters,...values];
  const axis=(i:number,fallback:string)=>axes.includes(fields[i])?fields[i]:fallback;
  const x=axis(0,parameters[0]??(values.includes('peak_commitment')?'peak_commitment':values[0]));
  const y=axis(1,parameters[1]??(values.includes('drawdown')?'drawdown':axes.find(k=>k!==x)!));
  const z=axis(2,values.includes('pnl')?'pnl':values[0]);
  const color=axis(3,z);
  const numeric=x?.startsWith('param:')&&y?.startsWith('param:');
  const groups=useMemo(()=>{
    const result=new Map<string,{trials:Trial[];fixed:Settings;name:string}>();
    for(const row of rows){
      if(!finite(row[x])||!finite(row[y])||!finite(row[z]))continue;
      const fixed=Object.fromEntries(Object.entries(config(row)).filter(([k])=>field(k)!==x&&field(k)!==y).sort(([a],[b])=>a.localeCompare(b)));
      const key=numeric?JSON.stringify([row.studyId,row.ticker,row.bot,row.strategyFamily,fixed]):'all';
      const group=result.get(key)??{trials:[],fixed,name:''};
      group.trials.push(row);result.set(key,group);
    }
    return [...result].sort((a,b)=>b[1].trials.length-a[1].trials.length);
  },[rows,configurations,x,y,z,numeric]);
  const chosen=groups.find(([key])=>key===slice)??groups.find(([,g])=>g.trials.some(r=>r.id===selected))??groups[0];
  const trials=chosen?.[1].trials??[];
  const [x0,x1]=extent(trials.map(r=>Number(r[x]))),[y0,y1]=extent(trials.map(r=>Number(r[y])));
  const [z0,z1]=extent(trials.map(r=>Number(r[z]))),[c0,c1]=extent(trials.map(r=>r[color]).filter(finite));
  const points=useMemo(()=>trials.map(row=>({row,x:unit(Number(row[x]),x0,x1),y:unit(Number(row[y]),y0,y1),
    z:unit(Number(row[z]),z0,z1),c:finite(row[color])?unit(row[color],c0,c1):null})),[trials,x,y,z,color,x0,x1,y0,y1,z0,z1,c0,c1]);
  const faces=useMemo(()=>numeric?landscapeFaces(points):[],[points,numeric]);
  const mesh=useMemo(()=>faces.flatMap(f=>subdivide(f,faces.length<12?3:faces.length<120?2:0)),[faces]);
  const best=new Set(frontier);
  const active=points.find(p=>p.row.id===(focus||selected));
  const az=angle*Math.PI/180,el=tilt*Math.PI/180;
  const depth=(a:number,b:number)=>(b-.5)*Math.cos(az)-(a-.5)*Math.sin(az);
  function project(a:number,b:number,h:number){
    if(!three)return [84+a*548,315-b*273];
    const side=(a-.5)*Math.cos(az)+(b-.5)*Math.sin(az);
    return [355+side*394,255-depth(a,b)*265*Math.sin(el)-h*176*Math.cos(el)];
  }
  const xy=(v:Vertex)=>project(v.x,v.y,v.z).join(',');
  const inside=(p:Vertex)=>!bounds||(p.x>=bounds[0]&&p.x<=bounds[1]&&p.y>=bounds[2]&&p.y<=bounds[3]);
  const region=points.filter(inside);
  const coords=(event:React.PointerEvent<SVGSVGElement>)=>{
    const svg=event.currentTarget,pt=svg.createSVGPoint();
    pt.x=event.clientX;pt.y=event.clientY;
    const local=pt.matrixTransform(svg.getScreenCTM()!.inverse());
    return {x:local.x,y:local.y};
  };
  const clamp=(n:number)=>Math.max(0,Math.min(1,n));
  function clear(){
    setBounds(undefined);inspect('');pin([]);
  }
  if(!rows.length||!x||!y||!z)return <figure className="lab-analysis-graph"><p>Choose a population with at least two measured fields.</p></figure>;
  const trial=trials[0];
  const sliceTitle=(r:Trial)=>[r.ticker,r.botLabel??print(r.bot.split('/')[0]),r.strategyFamily].filter(Boolean).join(' · ');
  const varying=[...new Set(groups.flatMap(([,g])=>Object.keys(g.fixed)))].filter(k=>
    new Set(groups.map(([,g])=>JSON.stringify(g.fixed[k]))).size>1);
  const selectedX=extent(region.map(p=>Number(p.row[x]))),selectedY=extent(region.map(p=>Number(p.row[y])));
  const canZoom=canRefine&&numeric&&selectedX[0]<selectedX[1]&&selectedY[0]<selectedY[1];
  const ticks=(key:string,lo:number,hi:number)=>lo===hi?[.5]:key.startsWith('param:')?
    [...new Set(points.map(p=>key===x?p.x:p.y))].sort((a,b)=>a-b).filter((v,i,list)=>!i||i===list.length-1||list.length<=5):[0,.5,1];
  const summary=(r:Trial)=>[sliceTitle(r),...([x,y,z,...(color===z?[]:[color])].map(k=>label(k)+' '+display(k,r[k])))].join(' · ');
  const ordered=[...points].sort((a,b)=>depth(b.x,b.y)-depth(a.x,a.y));
  const axisLabel=(key:string,n:number)=>display(key,n);
  const layout=three?'3D topography':'2D contour';
  return <figure className="lab-analysis-graph lab-landscape" aria-label="Optimization landscape">
    <div className="land-toolbar">
      <div role="group" aria-label="Landscape projection">{['2D contour','3D topography'].map((v,i)=>
        <button type="button" key={v} aria-pressed={layout===v} onClick={()=>setThree(i===1)}>{v}</button>)}</div>
      <span>{points.length} of {rows.length} measured · {points.filter(p=>best.has(p.row.id)).length} on study frontier</span>
    </div>
    <div className="land-fields">{[x,y,z,color].map((key,i)=>
      <label key={i}>{['X','Y','Height','Color'][i]}<select aria-label={'Landscape '+['X','Y','height','color'][i]} value={key} onChange={e=>{
        const next=[x,y,z,color];next[i]=e.target.value;
        if(i<2&&next[0]===next[1])next[1-i]=key;
        setFields(next);setSlice('');clear();
      }}>{(i<2?axes:values).map(k=><option key={k} value={k}>{label(k)}</option>)}</select></label>)}</div>
    {numeric&&chosen&&<label className="land-slice">Fixed settings
      <select value={chosen[0]} onChange={e=>{setSlice(e.target.value);clear();}}>
        {groups.map(([key,g])=><option key={key} value={key}>
          {[sliceTitle(g.trials[0]),...varying.map(k=>label(field(k))+' '+print(g.fixed[k])),g.trials.length+' trials'].join(' · ')}
        </option>)}
      </select></label>}
    {!trial?<p role="status">No trials have all three selected values. Change an axis or filter.</p>:<>
    <div className="lab-axis-layout">
      <svg viewBox="0 0 708 378" aria-label={layout+' of completed trials'} style={{touchAction:'none',cursor:three?'grab':'crosshair'}}
        onPointerDown={e=>{
          if(e.button!==0||(e.target as Element).closest('[data-trial]'))return;
          drag.current={...coords(e),angle,tilt};e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={e=>{
          const from=drag.current;if(!from)return;
          const to=coords(e);
          if(three){
            rotate(Math.round(((from.angle+(to.x-from.x)*.5+540)%360)-180));
            elevate(Math.max(15,Math.min(48,Math.round(from.tilt+(to.y-from.y)*.2))));
          }else{
            setBounds([clamp((Math.min(from.x,to.x)-84)/548),clamp((Math.max(from.x,to.x)-84)/548),
              clamp((315-Math.max(from.y,to.y))/273),clamp((315-Math.min(from.y,to.y))/273)]);
          }
        }}
        onPointerCancel={()=>{drag.current=null;}}
        onPointerUp={e=>{
          if(!drag.current)return;
          if(!three){
            const to=coords(e);
            if(Math.abs(to.x-drag.current.x)<3||Math.abs(to.y-drag.current.y)<3)clear();
            else pin(region.map(p=>p.row.id));
          }
          drag.current=null;
        }}>
        <g className="land-grid">
          {Array.from({length:11},(_,i)=>i/10).map(t=><path key={t}
            d={'M'+project(t,0,0)+'L'+project(t,1,0)+'M'+project(0,t,0)+'L'+project(1,t,0)}/>)}
          {three&&[0,.5,1].map(t=><path key={t} d={'M'+project(0,1,t)+'L'+project(1,1,t)+'L'+project(1,0,t)}/>)}
        </g>
        <g pointerEvents="none">
          {ticks(x,x0,x1).map(t=>{const [a,b]=project(t,0,0);return <text key={t} x={a} y={b+22} textAnchor="middle">{axisLabel(x,x0+t*(x1-x0))}</text>;})}
          {ticks(y,y0,y1).map(t=>{const [a,b]=project(0,t,0);return <text key={t} x={a-10} y={b+4} textAnchor="end">{axisLabel(y,y0+t*(y1-y0))}</text>;})}
          <text x="354" y="368" textAnchor="middle">{label(x)}</text>
          <text x="14" y="22">{label(y)}</text>
          <text x="694" y="22" textAnchor="end">{display(z,z0)} – {display(z,z1)}</text>
        </g>
        <g pointerEvents="none">
          {[...mesh].sort((a,b)=>depth(b[0].x,b[0].y)-depth(a[0].x,a[0].y)).map((face,i)=>{
            const fill=shade(face.some(p=>p.c==null)?null:face.reduce((sum,p)=>sum+p.c!,0)/3);
            return <polygon key={i} points={face.map(xy).join(' ')} fill={fill} stroke={fill} opacity=".76" strokeWidth=".6"/>;
          })}
          {faces.map((f,i)=><g key={i}>
            {three&&<polygon points={f.map(xy).join(' ')} stroke="#c6eef06b" fill="none"/>}
            {levels.map(t=>{const line=isoline(f,t);return line.length===2?<path key={t} d={'M'+xy(line[0])+'L'+xy(line[1])}
              stroke="#efffff" opacity={t===.5?.85:.46} strokeWidth={t===.5?1.4:.85}/>:null;})}
          </g>)}
          {bounds&&<polygon points={[[bounds[0],bounds[2]],[bounds[0],bounds[3]],[bounds[1],bounds[3]],[bounds[1],bounds[2]]].map(([a,b])=>project(a,b,0).join(',')).join(' ')}
            fill="#7de6ef1a" stroke="#bff9ff" strokeDasharray="5 3"/>}
        </g>
        {ordered.map(p=>{
          const id=p.row.id,[a,b]=project(p.x,p.y,p.z),hot=selected===id||focus===id;
          const radius=points.length>300?3:points.length>100?4:6;
          return <g data-trial={id} key={id} role="button" aria-label={summary(p.row)} aria-pressed={id===selected}
            tabIndex={0} onMouseEnter={()=>inspect(id)} onMouseLeave={()=>inspect('')} onFocus={()=>inspect(id)} onBlur={()=>inspect('')}
            opacity={inside(p)||hot?1:.25} onClick={()=>choose(id)}
            onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose(id);}}}>
            {three&&<path d={'M'+project(p.x,p.y,0)+'L'+[a,b]} pointerEvents="none" stroke={hot?'white':'#88bac4'} opacity={hot?1:.24}/>}
            <circle cx={a} cy={b} r={radius+4} fill="transparent"/>
            {(best.has(id)||hot)&&<circle cx={a} cy={b} r={radius+3} fill="none" stroke={hot?'white':'#ffda90'} strokeWidth={hot?2.5:1.5}/>}
            <circle cx={a} cy={b} r={radius} fill={shade(p.c)} stroke="#07181d" strokeWidth={1.5}/>
            <title>{summary(p.row)}</title>
          </g>;
        })}
      </svg>
    </div>
    <figcaption>
      <div className="land-toolbar">
        <span>● Completed · ◎ Pareto · {faces.length?'Shading and contours interpolated':'Measured points only'}</span>
        <span>{display(color,Number.isFinite(c0)?c0:null)} <i style={{background:'linear-gradient(90deg,'+tones.join(',')+')'}}/> {display(color,Number.isFinite(c1)?c1:null)}</span>
      </div>
      <div className="land-readout">{active?summary(active.row):numeric?
        'Each point opens the recorded settings, equity and fills. Other dimensions are fixed.':
        'Performance view · Select two numeric parameters to interpolate within one strategy. No surface is estimated across bots.'}</div>
      <div className="land-toolbar">
        {three?<><label>Rotate <input aria-label="Rotate topography" type="range" min="-180" max="180" value={angle} onChange={e=>rotate(Number(e.target.value))}/></label>
          <label>Tilt <input aria-label="Tilt topography" type="range" min="15" max="48" value={tilt} onChange={e=>elevate(Number(e.target.value))}/></label>
          <button type="button" onClick={()=>{rotate(-32);elevate(28);}}>Reset angle</button></>:
          <><span>Drag to select · {region.length} trials</span>
          {([0,1,2,3] as const).map(i=>{
            const key=i<2?x:y,lo=i<2?x0:y0,hi=i<2?x1:y1;
            return <label key={i}>{['X min','X max','Y min','Y max'][i]}
            <select value={bounds?.[i]??i%2} onChange={e=>{
              const next:Bounds=bounds?[...bounds]:[0,1,0,1];next[i]=Number(e.target.value);
              setBounds(next);pin(points.filter(p=>p.x>=next[0]&&p.x<=next[1]&&p.y>=next[2]&&p.y<=next[3]).map(p=>p.row.id));
            }}>
              {[...new Set([0,1,...points.map(p=>i<2?p.x:p.y),...(bounds?[bounds[i]]:[])])].sort((a,b)=>a-b)
                .map(v=><option key={v} value={v}>{display(key,lo+v*(hi-lo))}</option>)}
            </select></label>;
          })}</>}
        {bounds&&<button type="button" onClick={clear}>Clear region</button>}
        {numeric&&canRefine&&<button type="button" disabled={!canZoom} onClick={()=>refine({bot:trial.bot.split('/')[0],
          ticker:String(trial.ticker),fixed:chosen[1].fixed,ranges:{[x.slice(6)]:[...selectedX],[y.slice(6)]:[...selectedY]}})}>Refine region</button>}
      </div>
    </figcaption></>}
  </figure>;
}
