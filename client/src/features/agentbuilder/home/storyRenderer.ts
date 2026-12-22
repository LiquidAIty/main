// Entity: Creative Canvas
// Relationship: Lays out editable diagrams and renders selected Home frames, pinned Book observations and Three.js page turns on a shared video clock.
import { SVG } from '@svgdotjs/svg.js';
import dagre from '@dagrejs/dagre';
import { readBook, type BookReader } from './BookChart';
import type { CanvasObject, Frame, CanvasPage } from './HomeCanvas';

export function safeSvg(source: string): string {
  const doc = new DOMParser().parseFromString(source, 'image/svg+xml');
  const allowed = new Set(['svg','g','path','rect','circle','ellipse','line','polyline','polygon','text','tspan']);
  const attrs = new Set(['viewBox','width','height','x','y','x1','x2','y1','y2','cx','cy','r','rx','ry','d','points','fill','stroke','stroke-width','stroke-linecap','stroke-linejoin','font-size','font-family','font-weight','text-anchor','transform','opacity']);
  if (doc.querySelector('parsererror') || doc.documentElement.localName !== 'svg') return '';
  const all=[...doc.querySelectorAll('*')];
  for (const node of all) {
    if (!allowed.has(node.localName)) { node.remove(); continue; }
    for (const attr of [...node.attributes]) if (!attrs.has(attr.name) || /url\s*\(|javascript:|data:/i.test(attr.value)) node.removeAttribute(attr.name);
  }
  if (doc.documentElement.namespaceURI && doc.documentElement.namespaceURI !== 'http://www.w3.org/2000/svg') return '';
  if (!doc.documentElement.namespaceURI) doc.documentElement.setAttribute('xmlns','http://www.w3.org/2000/svg');
  return new XMLSerializer().serializeToString(doc.documentElement);
}

export function diagramSvg(source: string) {
  try {
    const { nodes, edges } = JSON.parse(source);
    if (!Array.isArray(nodes) || !nodes.length || nodes.length > 32 || !Array.isArray(edges) || edges.length > 64
      || nodes.some(n => typeof n !== 'string' || !n.trim() || n.length > 48)
      || edges.some(e => !Array.isArray(e) || e.length !== 2 ||
        e.some(i => !Number.isInteger(i) || i < 0 || i >= nodes.length))) return '';
    const graph = new dagre.graphlib.Graph().setGraph({rankdir:'LR', marginx:10, marginy:10});
    nodes.forEach((label, i) => graph.setNode(String(i), {width:Math.max(112,label.length*12+32),height:56}));
    for (const [from, to] of edges) graph.setEdge(String(from),String(to),{});
    dagre.layout(graph);
    const {width,height} = graph.graph();
    const svg = SVG().size(width!,height!).viewbox(0,0,width!,height!);
    for (const edge of graph.edges()) {
      const points = graph.edge(edge).points;
      const end = points.at(-1)!, prior = points.at(-2)!;
      const angle = Math.atan2(end.y-prior.y,end.x-prior.x)*180/Math.PI;
      svg.polyline(points.map(p => [p.x,p.y] as [number,number])).fill('none').stroke({color:'#7ed4c6',width:2});
      svg.polygon('0,0 -12,-6 -12,6').fill('#7ed4c6').attr('transform','translate('+end.x+' '+end.y+') rotate('+angle+')');
    }
    nodes.forEach((label,i) => {
      const {x,y,width:w} = graph.node(String(i));
      svg.rect(w,56).radius(12).move(x-w/2,y-28).fill('#173336').stroke({color:'#76bfb5',width:1.5});
      svg.plain(label).attr({x,y:y+6,'text-anchor':'middle','font-size':17,'font-family':'sans-serif',fill:'#f1eee7'});
    });
    return safeSvg(svg.svg());
  } catch { return ''; }
}

export type Story = {
  frames: Frame[]; objects: CanvasObject[]; pages: Record<string,CanvasPage>;
  reader?: BookReader; mediaUrl: (id:string)=>string;
};

export function storyboard(frames: Frame[]) {
  let duration = 0;
  const steps = frames.map(frame => {
    const start = duration;
    duration += frame.seconds ?? 6;
    return {frame,start,end:duration};
  });
  if (!steps.length || duration > 180) throw Error('Choose a report of up to three minutes.');
  return {duration, steps};
}

type Ctx = CanvasRenderingContext2D;
function surface(width:number,height:number) {
  const canvas = document.createElement('canvas');
  canvas.width=width; canvas.height=height;
  const ctx=canvas.getContext('2d');
  if (!ctx) throw Error('Canvas drawing is unavailable.');
  return ctx;
}

function lines(ctx:Ctx, text:string, width:number, height:number, font:number) {
  const rows:string[]=[];
  for(const paragraph of text.split('\n')){
    let row='';
    for (const word of paragraph.split(/\s+/)) {
      const next = row ? row+' '+word : word;
      if(row && ctx.measureText(next).width>width){ rows.push(row); row=word; }
      else row=next;
    }
    rows.push(row);
  }
  const lineHeight=font*1.25;
  if (rows.length*lineHeight > height+1) throw Error('Text does not fit. Shorten it or enlarge the text box.');
  ctx.textBaseline='top';
  const left=ctx.textAlign==='center'?width/2:ctx.textAlign==='right'?width:0;
  rows.forEach((row,i)=>ctx.fillText(row,left,i*lineHeight,width));
}

async function drawObject(ctx:Ctx,item:CanvasObject,story:Story,signal:AbortSignal) {
  const {width:w,height:h}=item;
  const page=story.pages[item.pageKey];
  if (item.type==='book') {
    if (!story.reader || !item.bookId) throw Error('Use a saved Book for video. Replace any Latest Book chart with a pinned chart.');
    const book=await readBook(story.reader,item.bookId,signal);
    const pick=book?.candidates.find(row=>row.symbol===item.symbol);
    const bars=pick?.history;
    if (!book || !pick || !bars || bars.length<2 || bars.some(bar=>!Number.isFinite(bar.close) || !bar.timestamp))
      throw Error('No matching observed history for '+item.symbol+'.');
    const prices=bars.map(bar=>bar.close), min=Math.min(...prices), max=Math.max(...prices);
    ctx.fillStyle='#102a2b';ctx.fillRect(0,0,w,h);
    ctx.fillStyle='#e7f5ef';ctx.font='600 '+Math.min(h*.13,w*.045)+'px system-ui';
    ctx.fillText(item.symbol+'   '+prices.at(-1)+'   ·   '+bars.at(-1)!.timestamp+'   ·   '+book.horizon+' × '+book.timeframe,w*.04,h*.21,w*.92);
    ctx.strokeStyle=prices.at(-1)!>=prices[0]?'#79d0bd':'#e3919a';ctx.lineWidth=h*.018;
    ctx.beginPath();
    prices.forEach((v,i)=>ctx.lineTo(w*(.04+.92*i/(prices.length-1)),h*(max===min?.56:.78-.47*(v-min)/(max-min))));
    ctx.stroke();
    ctx.font=Math.min(h*.09,w*.03)+'px system-ui';
    ctx.fillText('Observed closes   ·   '+(book.producer || 'Book')+'   ·   '+item.bookId,w*.04,h*.94,w*.92);
    return;
  }
  if (item.type==='pdf') throw Error('PDF pages need an image or an article excerpt for video.');
  if (item.type!=='image' && (!page?.text || page.dirty || page.saving || page.error)) throw Error('Save all slide content before playback.');
  if (item.type==='text') {
    const text=page.html ? new DOMParser().parseFromString(page.html,'text/html').body.textContent?.trim() : page.text;
    ctx.font=(item.italic?'italic ':'')+(item.bold?'700 ':'400 ')+item.fontSize+'px "'+item.font+'",system-ui';
    ctx.fillStyle=item.color;ctx.textAlign=item.align;
    lines(ctx,text || page.text,w,h,item.fontSize);
    return;
  }
  const image=new Image();
  let objectUrl='';
  try {
    if(item.type==='image') {
      // The canvas already cached this media as a no-cors <img>; that entry cannot satisfy
      // a CORS read, so bypass the HTTP cache and decode a fresh same-origin blob.
      const response=await fetch(story.mediaUrl(item.id),{signal,cache:'no-store'});
      if(!response.ok) throw Error('Media unavailable ('+response.status+').');
      objectUrl=URL.createObjectURL(await response.blob());
      image.src=objectUrl;
    } else {
      const svg=item.type==='svg'?safeSvg(page.text):diagramSvg(page.text);
      if (!svg) throw Error('Check the drawing on this slide.');
      image.src='data:image/svg+xml,'+encodeURIComponent(svg);
    }
    await image.decode();
    const size=Math.min(w/image.naturalWidth,h/image.naturalHeight);
    const iw=image.naturalWidth*size, ih=image.naturalHeight*size;
    ctx.drawImage(image,(w-iw)/2,(h-ih)/2,iw,ih);
  } finally {
    if(objectUrl) URL.revokeObjectURL(objectUrl);
  }
}

const W=1280, H=720;
export async function prepareStory(story:Story, signal:AbortSignal) {
  const {steps,duration}=storyboard(story.frames);
  const slides: HTMLCanvasElement[]=[];
  await document.fonts?.ready;
  for (const {frame} of steps) {
    signal.throwIfAborted();
    const ctx=surface(W,H);
    const bg=ctx.createLinearGradient(0,0,W,H);
    bg.addColorStop(0,'#14292d');bg.addColorStop(1,'#090f14');
    ctx.fillStyle=bg;ctx.fillRect(0,0,W,H);
    const items=story.objects.filter(o=>o.frameId===frame.id);
    const height=frame.caption?496:610;
    const scale=Math.min((W-64)/frame.width,height/frame.height);
    ctx.save();
    ctx.translate((W-frame.width*scale)/2,82+(height-frame.height*scale)/2);
    ctx.scale(scale,scale);
    ctx.beginPath();ctx.rect(0,0,frame.width,frame.height);ctx.clip();
    for(const item of items){
      signal.throwIfAborted();
      ctx.save();ctx.translate(item.x,item.y);ctx.rotate(item.rotation*Math.PI/180);
      try { await drawObject(ctx,item,story,signal); }
      catch (error) { throw Error(frame.name+' — '+(error instanceof Error ? error.message : 'Media unavailable')); }
      ctx.restore();
    }
    ctx.restore();
    ctx.font='600 30px system-ui';ctx.fillStyle='#e5ede8';
    ctx.fillText(frame.name,40,54,W-226);
    ctx.textAlign='right';ctx.fillStyle='#87d2c1';ctx.font='500 22px system-ui';
    ctx.fillText((slides.length+1)+' / '+steps.length,W-40,51);
    if(frame.caption){
      ctx.textAlign='left';ctx.fillStyle='#f5f1e6';ctx.font='500 28px system-ui';ctx.translate(42,590);
      lines(ctx,frame.caption,W-84,120,28);
    }
    slides.push(ctx.canvas);
  }
  signal.throwIfAborted();
  const reduced=window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const needsTurn=steps.slice(1).some(s=>(s.frame.transition??'turn')==='turn');
  const turn=!reduced && needsTurn ? await makePageTurn() : null;
  const render=(canvas:HTMLCanvasElement,time:number)=>{
    const ctx=canvas.getContext('2d')!;
    const index=steps.findIndex(s=>time<s.end);
    const i=index<0?steps.length-1:index;
    const {frame,start}=steps[i], transition=frame.transition??'turn';
    const t=Math.min(1,Math.max(0,(time-start)/.65));
    ctx.drawImage(slides[i],0,0);
    if(i && !reduced && t<1 && transition!=='cut'){
      if(transition==='turn' && turn) turn.draw(ctx,slides[i-1],t);
      else {
        ctx.globalAlpha=1-t;ctx.drawImage(slides[i-1],0,0);ctx.globalAlpha=1;
      }
    }
    return i;
  };
  return {steps,duration,render,dispose:()=>{turn?.dispose();slides.length=0},
    flat:!reduced && needsTurn && !turn};
}

// Only the outgoing page rotates. Keep labels flat while a slide is being read.
async function makePageTurn() {
  const {Scene,PerspectiveCamera,WebGLRenderer,Mesh,MeshBasicMaterial,PlaneGeometry,CanvasTexture,SRGBColorSpace}
    = await import('three');
  const canvas=document.createElement('canvas');
  const context=canvas.getContext('webgl2',{alpha:true,antialias:true});
  if (!context) return null;
  const renderer=new WebGLRenderer({canvas,context,alpha:true,antialias:true});
  renderer.setSize(W,H,false);
  const camera=new PerspectiveCamera(36,W/H,.1,20);
  camera.position.z=1/Math.tan(Math.PI/10);
  const scene=new Scene(), geometry=new PlaneGeometry(2*W/H,2);
  geometry.translate(W/H,0,0);
  const texture=new CanvasTexture(canvas);
  texture.colorSpace=SRGBColorSpace;
  const material=new MeshBasicMaterial({map:texture});
  const page=new Mesh(geometry,material);
  page.position.x=-W/H;
  scene.add(page);
  return {
    draw(ctx:Ctx,image:HTMLCanvasElement,t:number){
      if(texture.image!==image){texture.image=image;texture.needsUpdate=true}
      page.rotation.y=t*t*(3-2*t)*(Math.PI/2+Math.atan(W/H/camera.position.z));
      material.color.setScalar(1-.55*t);
      renderer.render(scene,camera);
      ctx.drawImage(canvas,0,0);
    },
    dispose(){texture.dispose();material.dispose();geometry.dispose();renderer.dispose();renderer.forceContextLoss()},
  };
}
export type PreparedStory = Awaited<ReturnType<typeof prepareStory>>;
