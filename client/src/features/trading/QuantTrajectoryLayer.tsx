/**
 * Entity: Trading
 * Relationship: Presents the selected receipts on the indexed research surface and applies the legend’s visibility range consistently to drawing and inspection.
 */
import {useLayoutEffect,useRef,useState} from 'react';
import type {Point} from './QuantResultsSheet';
import type {Accounts} from './useNativeTrials';

type Screen={x:number;y:number;depth:number};
type Mark=Screen & {row:Point;u:number;v:number;h:number;ink:number;arrival:number;emphasis:number};
type Span={a:Mark;b:Mark;previousEnd:Screen};
type Project=(row:Point)=>Screen & {u:number;v:number;h:number;ink:number};
export type Batch={marks:Mark[];spans:Span[];dates:string[];sessions:number;count:number;first:number;last:number};

function identity(row:Point){
  return {id:row.id,bot:row.bot,botLabel:row.botLabel,ticker:row.ticker,mode:row.mode,
    timeframe:row.timeframe,category:row.category,studyId:row.studyId};
}

function checkpoint(row:Point,dates:string[],index:number):Point{
  return {...row,profit_session:index,booked:dates[index],observation:row.id+'@'+dates[index]};
}

// Sparse per-receipt balances are the single source for both the inspector
// and the date-by-receipt arrays. A carry never incurs another purchase.
function ledger(rows:Point[],accounts:Accounts,dates:string[],first:number,last:number){
  const index=new Map(dates.map((date,i)=>[date,i]));
  const output:{row:Point;changes:Point[]}[]=[];
  for(const row of rows){
    const events=accounts[row.id];
    if(!events||events.some(e=>!index.has(e[0])||!Number.isFinite(e[6])||!Number.isFinite(e[3])))continue;
    const base=identity(row),changes:Point[]=[];
    let balance:Point={...base,cumulative_capital:0,cumulative_net:0,peak_commitment:0,fees:0,
      gross_losses:0,gross_wins:0,trades:0};
    let holding:boolean|null=false;
    function emit(i:number,measured:boolean){
      changes.push({...checkpoint(balance,dates,i),measured,holding});
    }
    for(const [session,peak,fees,net,losses,trades,invested] of events){
      const i=index.get(session)!;
      if(i>last)break;
      if(!changes.length&&i>first)emit(first,false);
      const purchased=invested!>Number(balance.cumulative_capital),closed=trades>Number(balance.trades);
      if(row.timeframe==='5Min')holding=false;
      else if(closed)holding=purchased?null:false;
      else if(purchased)holding=true;
      balance={...base,cumulative_net:net,cumulative_capital:invested!,peak_commitment:peak,
        fees,trades,gross_wins:net+losses,gross_losses:losses};
      if(i>=first)emit(i,true);
    }
    if(!changes.length)emit(first,false);
    if(changes.at(-1)!.profit_session!==last)emit(last,false);
    output.push({row,changes});
  }
  return output;
}

export function accountBatch(rows:Point[],accounts:Accounts,dates:string[],first:number,last:number,
  project:Project,arrivals:Map<string,number>,emphasis:(row:Point)=>number):Batch{
  const marks:Mark[]=[],spans:Span[]=[];
  const entries=ledger(rows,accounts,dates,first,last);
  for(const {row,changes} of entries){
    let previous:Mark|undefined;
    for(const value of changes){
      const arrival=arrivals.get(String(value.observation))??-1;
      const b={...project(value),row:value,emphasis:emphasis(row),arrival};
      if(previous)spans.push({a:previous,b,previousEnd:project({...previous.row,profit_session:value.profit_session})});
      marks.push(b);previous=b;
    }
  }
  const count=entries.length;
  return {marks,spans,dates,count,sessions:count*(last-first+1),first,last};
}

export function pointBatch(rows:Point[],project:Project,arrivals:Map<string,number>,emphasis:(row:Point)=>number):Batch{
  const marks=rows.map(row=>({...project(row),row,emphasis:emphasis(row),arrival:arrivals.get(String(row.observation??row.id))??-1}));
  return {marks,spans:[],dates:[],count:0,sessions:marks.length,first:0,last:0};
}

export function pickMark(batch:Batch,x:number,y:number,radius=5):Mark|undefined{
  let hit:Mark|undefined,nearest=radius*radius;
  function offer(p:Mark){
    const square=(p.x-x)**2+(p.y-y)**2;
    if(square>nearest)return;
    if(hit&&square===nearest&&(hit.emphasis>p.emphasis||hit.emphasis===p.emphasis&&hit.depth<p.depth))return;
    hit=p;nearest=square;
  }
  for(const p of batch.marks)offer(p);
  // Skip the vertical jump itself. It has no intermediate observations.
  for(const {a,b,previousEnd:end} of batch.spans){
    const start=Number(a.row.profit_session),length=Number(b.row.profit_session)-start;
    if(length<2||x<Math.min(a.x,end.x)-radius||x>Math.max(a.x,end.x)+radius||
       y<Math.min(a.y,end.y)-radius||y>Math.max(a.y,end.y)+radius)continue;
    const dx=end.x-a.x,dy=end.y-a.y;
    const offset=Math.round(length*((x-a.x)*dx+(y-a.y)*dy)/(dx*dx+dy*dy||1));
    if(offset<=0||offset>=length)continue;
    const f=offset/length,px=a.x+dx*f,py=a.y+dy*f;
    if((px-x)**2+(py-y)**2>=nearest)continue;
    offer({...a,row:{...checkpoint(a.row,batch.dates,start+offset),measured:false},x:px,y:py,depth:a.depth+(end.depth-a.depth)*f});
  }
  return hit;
}

// Row-major [session, accumulation position]. Each row has one calendar
// label. Its columns are immutable receipt identities, not a profit ranking.
export function researchTotals(rows:Point[],accounts:Accounts,dates:string[]){
  const distinct=new Map(rows.map(r=>[r.id,r]));
  const compare=(a:string,b:string)=>a<b?-1:a>b?1:0;
  const ordered=Array.from(distinct.values()).sort((a,b)=>compare(String(a.ticker),String(b.ticker))||
    compare(a.bot,b.bot)||compare(a.id,b.id));
  const entries=dates.length?ledger(ordered,accounts,dates,0,dates.length-1):[];
  const count=entries.length,length=count*dates.length;
  const capital=new Float64Array(length),net=new Float64Array(length);
  const balances=new Array<Point>(length);
  const column=new Map<string,number>();
  const cursors=new Uint32Array(count);
  entries.forEach(({row},i)=>column.set(row.id,i));
  for(let day=0;day<dates.length;day++){
    let invested=0,profit=0;
    for(let i=0;i<count;i++){
      const {changes}=entries[i];
      if(changes[cursors[i]+1]?.profit_session===day)cursors[i]++;
      const current=changes[cursors[i]],k=day*count+i;
      balances[k]=current;
      capital[k]=invested+=Number(current.cumulative_capital);
      net[k]=profit+=Number(current.cumulative_net);
    }
  }
  return {dates,count,capital,net,balances,column,missing:distinct.size-count};
}
type Totals=ReturnType<typeof researchTotals>;
export function contribution(totals:Totals,k:number):Point{
  const {balances,dates,count,capital,net}=totals;
  const day=Math.floor(k/count),balance=balances[k];
  const individual={...checkpoint(balance,dates,day),measured:balance.profit_session===day&&balance.measured===true};
  if(count===1)return individual;
  return {...individual,sum_capital:capital[k],sum_net:net[k],sum_count:k%count+1};
}

type Terrain={payload:Float32Array;indices:Uint32Array;offsets:Uint32Array;stride:number;
  get:(k:number)=>Point;animated:boolean};
type Position=(u:number,v:number,h:number)=>Screen;

// Exact index order per time strip. Within a date, equal Y and Z means
// zero width for that side alone. The other half may still have area.
export function accumulationMesh(totals:Totals,capital:(n:number)=>number,net:(n:number)=>number,
  project:Position,ink:(p:Point,v:number,h:number)=>number,arrivals:Map<string,number>):Terrain{
  const {count,dates,balances}=totals,n=balances.length;
  const payload=new Float32Array(n*8);
  const indices=new Uint32Array(Math.max(0,(dates.length-1)*(count-1)*6));
  const offsets=new Uint32Array(dates.length+1);
  let used=0,animated=false;
  const delays=new Map<string,number>();
  for(const [key,order] of arrivals)delays.set(key.slice(0,key.lastIndexOf('@')),Math.min(.30,order*.012));
  for(let day=0;day<dates.length;day++){
    const u=dates.length>1?day/(dates.length-1):.5;
    for(let i=0;i<count;i++){
      const k=day*count+i,j=k*8;
      const v=capital(totals.capital[k]),h=net(totals.net[k]);
      const p=project(u,v,h);
      payload[j]=p.x;payload[j+1]=p.y;payload[j+2]=p.depth;
      payload[j+3]=u;payload[j+4]=v;payload[j+5]=h;
      payload[j+6]=ink(balances[k],v,h);
      payload[j+7]=delays.get(balances[k].id)??-1;
      if(payload[j+7]>=0)animated=true;
    }
    if(!day)continue;
    for(let i=0;i<count-1;i++){
      const a=(day-1)*count+i,b=a+1,c=a+count,d=c+1;
      const av=8*a+4,bv=8*b+4,cv=8*c+4,dv=8*d+4;
      if(payload[av]!==payload[bv]||payload[av+1]!==payload[bv+1]){
        indices[used++]=a;indices[used++]=b;indices[used++]=c;
      }
      if(payload[cv]!==payload[dv]||payload[cv+1]!==payload[dv+1]){
        indices[used++]=b;indices[used++]=d;indices[used++]=c;
      }
    }
    offsets[day]=used;
  }
  return {payload,indices:indices.subarray(0,used),offsets,stride:count,get:k=>contribution(totals,k),animated};
}

export function trialMesh(batch:Batch):Terrain{
  const payload=new Float32Array(batch.marks.length*8);
  batch.marks.forEach((p,i)=>payload.set([p.x,p.y,p.depth,p.u,p.v,p.h,p.ink,p.arrival],i*8));
  return {payload,indices:new Uint32Array(),offsets:new Uint32Array(2),stride:batch.marks.length,
    get:k=>batch.marks[k].row,animated:batch.marks.some(m=>m.arrival>=0)};
}

// Only the visible strip participates in picking. Interpolation locates
// the front face, but inspection always returns a measured corner.
export function pickTerrain(model:Terrain,x:number,y:number,first:number,last:number,minInk=0,maxInk=1){
  const {payload:p,indices,offsets,stride}=model;
  let best=-1,depth=Infinity;
  const visible=(n:number)=>n>=minInk&&n<=maxInk;
  const dist=(j:number)=>(p[j]-x)**2+(p[j+1]-y)**2;
  for(let i=offsets[first];i<offsets[last];i+=3){
    const a=8*indices[i],b=8*indices[i+1],c=8*indices[i+2];
    if(x<Math.min(p[a],p[b],p[c])||x>Math.max(p[a],p[b],p[c])||
       y<Math.min(p[a+1],p[b+1],p[c+1])||y>Math.max(p[a+1],p[b+1],p[c+1]))continue;
    const ax=p[a]-p[c],ay=p[a+1]-p[c+1],bx=p[b]-p[c],by=p[b+1]-p[c+1];
    const det=ax*by-ay*bx;
    if(Math.abs(det)<1e-9)continue;
    const u=((x-p[c])*by-(y-p[c+1])*bx)/det;
    const v=((y-p[c+1])*ax-(x-p[c])*ay)/det;
    const w=1-u-v;
    if(Math.min(u,v,w)<-1e-6)continue;
    if(!visible(u*p[a+6]+v*p[b+6]+w*p[c+6]))continue;
    const z=u*p[a+2]+v*p[b+2]+w*p[c+2];
    if(z>depth)continue;
    depth=z;
    best=-1;
    for(const j of [a,b,c])if(visible(p[j+6])&&(best<0||dist(j)<dist(best)))best=j;
  }
  if(best<0&&depth===Infinity){
    let closest=25;
    for(let j=first*stride*8;j<(last+1)*stride*8;j+=8){
      if(!visible(p[j+6]))continue;
      const d=dist(j);
      if(d<closest||d===closest&&p[j+2]<depth){best=j;closest=d;depth=p[j+2];}
    }
  }
  return best<0?null:model.get(best/8);
}

const vertex=`#version 300 es
layout(location=0) in vec3 pixel;
layout(location=1) in vec3 location;
layout(location=2) in vec2 style;
uniform vec2 size;
uniform float elapsed;
uniform highp int mode;
uniform float ratio;
out vec3 position;
out float ink;
out float presence;
void main(){
  float age=style.y<0.?1.:clamp((elapsed-style.y)/.46,0.,1.);
  float fall=mode==2?pow(1.-min(1.,age/.74),2.):0.;
  vec2 xy=pixel.xy-vec2(0.,44.*fall);
  gl_Position=vec4((xy/size*2.-1.)*vec2(1.,-1.),pixel.z,1.);
  gl_PointSize=(mode==2?3.6:2.6)*ratio;
  position=location;
  ink=style.x;
  presence=mode==2?(style.y<0.?0.:1.-smoothstep(.76,1.,age)):smoothstep(.74,1.,age);
}`;
const fragment=`#version 300 es
precision highp float;
uniform highp int mode;
uniform sampler2D ramp;
uniform vec2 visibleInk;
in vec3 position;
in float ink;
in float presence;
out vec4 surface;
void main(){
  if(presence<=0.||ink<visibleInk.x||ink>visibleInk.y)discard;
  vec3 color=texture(ramp,vec2((clamp(ink,0.,1.)*512.+.5)/513.,.5)).rgb;
  if(mode!=0){
    float r=length(gl_PointCoord-.5);
    if(r>=.5)discard;
    surface=vec4(color,presence*(1.-smoothstep(.27,.5,r)));
    return;
  }
  // Screen derivatives of the interpolated position give the face normal.
  vec3 n=normalize(cross(dFdx(position),dFdy(position)));
  if(n.z<0.)n=-n;
  float shade=.76+.31*max(0.,dot(n,normalize(vec3(-.42,-.58,.80))));
  surface=vec4(color*shade,presence);
}`;

function resources(gl:WebGL2RenderingContext){
  const program=gl.createProgram(),buffer=gl.createBuffer(),indices=gl.createBuffer(),ramp=gl.createTexture();
  const dispose=()=>{
    gl.deleteTexture(ramp);gl.deleteBuffer(buffer);gl.deleteBuffer(indices);gl.deleteProgram(program);
  };
  try{
    if(!program||!buffer||!indices||!ramp)throw Error('Cannot allocate terrain buffers.');
    for(const [type,source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]] as const){
      const shader=gl.createShader(type);
      if(!shader)throw Error('Cannot allocate a terrain shader.');
      gl.shaderSource(shader,source);
      gl.compileShader(shader);gl.attachShader(program,shader);gl.deleteShader(shader);
      if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader)??'Terrain shader compilation failed.');
    }
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program)??'Terrain program link failed.');
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,indices);
    for(const [index,count,offset] of [[0,3,0],[1,3,12],[2,2,24]]){
      gl.vertexAttribPointer(index,count,gl.FLOAT,false,32,offset);
      gl.enableVertexAttribArray(index);
    }
    gl.bindTexture(gl.TEXTURE_2D,ramp);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
    return {program,dispose};
  }catch(e){dispose();throw e;}
}

export function TrajectoryLayer({model,first,last,minInk,maxInk,combined,width,height,color,inspect,select}:{
  model:Terrain;first:number;last:number;minInk:number;maxInk:number;combined:boolean;width:number;height:number;color:(t:number)=>number[];
  inspect:(row:Point|null)=>void;select:(row:Point)=>void;
}){
  const ref=useRef<HTMLCanvasElement>(null);
  const gpu=useRef<ReturnType<typeof resources>|null>(null);
  const [error,report]=useState('');
  const [revision,restore]=useState(0);
  useLayoutEffect(()=>{
    if(typeof WebGL2RenderingContext==='undefined'){report('WebGL 2 is required for the terrain.');return;}
    const canvas=ref.current!;
    const gl=canvas.getContext('webgl2',{alpha:true,depth:true,antialias:true});
    if(!gl||!gl.getParameter(gl.DEPTH_BITS)){report('WebGL 2 with depth testing is required.');return;}
    const lost=(e:Event)=>{e.preventDefault();report('Graphics context lost. Waiting for restoration.');};
    const restored=()=>restore(v=>v+1);
    canvas.addEventListener('webglcontextlost',lost);
    canvas.addEventListener('webglcontextrestored',restored);
    try{gpu.current=resources(gl);report('');}catch(e){report(String(e));}
    return ()=>{
      canvas.removeEventListener('webglcontextlost',lost);
      canvas.removeEventListener('webglcontextrestored',restored);
      gpu.current?.dispose();gpu.current=null;
    };
  },[revision]);
  useLayoutEffect(()=>{
    const canvas=ref.current!,program=gpu.current?.program;
    if(!program)return;
    const gl=canvas.getContext('webgl2')!;
    const ratio=Math.min(2,window.devicePixelRatio||1);
    const w=Math.max(1,Math.round(width*ratio)),h=Math.max(1,Math.round(height*ratio));
    if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}
    gl.viewport(0,0,gl.drawingBufferWidth,gl.drawingBufferHeight);
    gl.bufferData(gl.ARRAY_BUFFER,model.payload,gl.DYNAMIC_DRAW);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,model.indices,gl.DYNAMIC_DRAW);
    const palette=new Uint8Array(513*4);
    for(let i=0;i<=512;i++){palette.set(color(i/512),4*i);palette[4*i+3]=255;}
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,513,1,0,gl.RGBA,gl.UNSIGNED_BYTE,palette);
    gl.uniform2f(gl.getUniformLocation(program,'size'),width,height);
    gl.uniform1f(gl.getUniformLocation(program,'ratio'),ratio);
  },[model,width,height,color,revision]);

  useLayoutEffect(()=>{
    const program=gpu.current?.program;
    if(!program)return;
    const gl=ref.current!.getContext('webgl2')!;
    const mode=gl.getUniformLocation(program,'mode'),elapsed=gl.getUniformLocation(program,'elapsed');
    gl.uniform2f(gl.getUniformLocation(program,'visibleInk'),minInk,maxInk);
    const motion=model.animated&&!window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const startIndex=model.offsets[first],indexCount=model.offsets[last]-startIndex;
    const vertexStart=first*model.stride,vertexCount=(last-first+1)*model.stride;
    const start=performance.now();
    let frame=0;
    function draw(now:number){
      if(gl.isContextLost())return;
      const t=motion?(now-start)/1000:1;
      gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      gl.uniform1f(elapsed,t);
      if(indexCount){
        gl.uniform1i(mode,0);
        gl.drawElements(gl.TRIANGLES,indexCount,gl.UNSIGNED_INT,startIndex*4);
      }else{
        // A single receipt or date has no adjacent strip to triangulate.
        gl.uniform1i(mode,1);
        gl.drawArrays(gl.POINTS,vertexStart,vertexCount);
      }
      if(t<.77){
        gl.uniform1i(mode,2);
        gl.drawArrays(gl.POINTS,vertexStart,vertexCount);
        frame=requestAnimationFrame(draw);
      }
    }
    draw(start);
    return ()=>cancelAnimationFrame(frame);
  },[model,width,height,color,first,last,minInk,maxInk,revision]);
  function pick(e:{clientX:number;clientY:number}){
    const r=ref.current!.getBoundingClientRect();
    return pickTerrain(model,(e.clientX-r.left)*width/r.width,(e.clientY-r.top)*height/r.height,first,last,minInk,maxInk);
  }
  return <foreignObject className="trajectory-layer" width={width} height={height}
      data-trajectories={combined?model.stride:0} data-sessions={(last-first+1)*model.stride}
      data-faces={(model.offsets[last]-model.offsets[first])/3}>
    <canvas ref={ref} aria-label={!combined?'Measured backtests':model.stride===1?'Individual backtest history':'Combined research results from independently funded backtests'}
      style={{display:'block',width:'100%',height:'100%'}} onPointerMove={e=>{if(!e.buttons)inspect(pick(e));}}
      onPointerLeave={()=>inspect(null)} onClick={e=>{const row=pick(e);if(row)select(row);}}/>
    {error&&<div role="alert" className="trajectory-error">{error}</div>}
  </foreignObject>;
}
