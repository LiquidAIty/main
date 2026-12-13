// Entity: Projects
// Relationship: Renders editorial pages, their drawing surfaces and the two kinds of publication links.
import React, { createContext, useContext, useRef, useState } from 'react';
import { useReactFlow, ViewportPortal } from '@xyflow/react';
import { limit, pagePoint, localPoint } from './folio';
export const Book = createContext(null);
const glyphs={
  Edit:'M4 20l5-1L21 7l-4-4L5 15zM14 6l4 4',New:'M12 4v16M4 12h16',Previous:'M17 4l-9 8 9 8',Next:'M7 4l9 8-9 8',
  Home:'M2 12a10 10 0 1 0 20 0a10 10 0 1 0-20 0M7 10h10M7 14h10',
  Present:'M6 3l14 9-14 9z',Exit:'M5 5l14 14M5 19L19 5',Save:'M4 12l5 5L20 6',
  Rotate:'M20 10A8 8 0 1 0 19 17M20 4v6h-6',Image:'M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M14 8h.5',
  Draw:'M3 17C6 3 11 4 9 14s5-5 6 1 5 0 6-2',Undo:'M9 4L3 10l6 6M3 10h11a6 6 0 0 1 6 6v3',
  Link:'M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2',
  Article:'M5 3h14v18H5zM9 8h6M9 12h6M9 16h4',Details:'M3 5h18M3 12h18M3 19h18M8 3v4M16 10v4M10 17v4',
  WikiLog:'M12 5Q6 2 2 4v15q5-2 10 1 5-3 10-1V4q-4-2-10 1v15',
  Context:'M8 8H4v12h12v-4M8 4h12v12H8z',Fit:'M3 9V3h6M15 3h6v6M3 15v6h6M15 21h6v-6',
  Remove:'M4 7h16M6 7l1 14h10l1-14M9 7V3h6v4M10 11v6M14 11v6',
};
export function Tool({name,href,onClick,style='',...props}){
  const Tag=href?'a':'button';
  return <Tag href={href} className={'icon '+style} onClick={onClick} aria-label={name} {...props}>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d={glyphs[name]} /></svg>
  </Tag>;
}
function Drawing({page,active,change}){
  const [line,setLine]=useState('');
  const drawing=useRef(null);
  const {image,ink}=page.layout;
  if(!active && !image && !ink.length)return null;
  function point(e){
    const matrix=e.currentTarget.getScreenCTM().inverse();
    const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix);
    return Math.round(limit(p.x,0,1000))+','+Math.round(limit(p.y,0,600));
  }
  return <div className={'art '+(image?'':'inkonly ')+(active?' drawing':'')}>
    {image && <img alt={page.title} src={image} draggable={false}/>}
    <svg viewBox="0 0 1000 600" preserveAspectRatio="none" aria-label="Drawing"
      onPointerDown={e=>{if(!active || e.button!==0 || ink.length>=100)return;
        e.stopPropagation();e.currentTarget.setPointerCapture(e.pointerId);drawing.current='M'+point(e);setLine(drawing.current);}}
      onPointerMove={e=>{if(drawing.current && drawing.current.length<11976){drawing.current+='L'+point(e);setLine(drawing.current);}}}
      onPointerCancel={()=>{drawing.current=null;setLine('');}}
      onPointerUp={e=>{if(!drawing.current)return;
        change({ink:ink.concat(drawing.current+'L'+point(e))});drawing.current=null;setLine('');}}>
      {ink.concat(line||[]).map((d,i)=><path key={i} d={d} stroke="#f4b65d" fill="none" strokeWidth="4" strokeLinejoin="round" strokeLinecap="round"/>)}
    </svg>
  </div>;
}
export function ArticleNode({data:{page}}) {
  const book=useContext(Book);
  const flow=useReactFlow();
  const l=page.layout, id=page.id;
  const edit=book.active===id && book.edit && page.editable && !book.tour;
  const change=patch=>book.update(id,patch);
  const point=e=>flow.screenToFlowPosition({x:e.clientX,y:e.clientY});
  function gesture(e,mode){
    e.stopPropagation();e.preventDefault();
    if (book.saving)return;
    const element=e.currentTarget, center=pagePoint(page,.5,.5);
    element.setPointerCapture(e.pointerId);
    const start=point(e);
    const angle=p=>Math.atan2(p.y-center.y,p.x-center.x)*180/Math.PI;
    element.onpointermove=ev=>{
      const p=point(ev);
      if(mode==='angle') {
        const deg=l.angle+angle(p)-angle(start);
        change({angle:((Math.round(deg/(ev.shiftKey?15:1))*(ev.shiftKey?15:1)+540)%360)-180});
      }else {
        const local=localPointUnbounded(page,p,center);
        const width=limit(Math.round(local.x*2),320,1800);
        const height=limit(Math.round(local.y*2),260,2400);
        change({x:center.x-width/2,y:center.y-height/2,width,height});
      }
    };
    element.onlostpointercapture=()=>{element.onpointermove=null;};
  }
  return <article className={'story '+(edit?'editing':'')} style={{width:l.width,height:l.height,'--illustration-height':Math.round(l.height*.43)+'px',transform:'rotate('+l.angle+'deg)'}}
      onClickCapture={e=>{if(book.connecting){e.preventDefault();e.stopPropagation();book.target(page,localPoint(page,point(e)));}}}
      onDoubleClick={()=>{if(!book.edit)book.visit(page,true);}}>
    <div className="leaf nodrag nopan nowheel" tabIndex={0}>
      <div className="byline">
        {l.agent && <button onClick={e=>{e.stopPropagation();book.journal(l.agent);}}>{l.agent}</button>}
        <time>{page.date}</time><span>{page.category}</span>{!page.published && <em>Draft</em>}
      </div>
      {edit&&page.plain&&!page.published ? <textarea className="headline" aria-label="Article title" maxLength={160}
        value={page.title} onChange={e=>book.articleField('title',e.target.value)} /> : <h2>{page.title}</h2>}
      <Drawing page={page} active={edit&&book.draw} change={change}/>
      {edit&&page.plain&&!page.published ? <textarea className="bodycopy" aria-label="Article text" maxLength={30000}
        value={page.text} onChange={e=>book.articleField('text',e.target.value)} /> : <p>{page.text}</p>}
      {l.reference && <a className="source" href={l.reference} rel="noreferrer" onClick={e=>book.follow(e,page)}>↗ {new URL(l.reference).hostname}</a>}
    </div>
    {!book.edit && book.active===id && !book.stopover && <div className="page-buttons nodrag nopan">
      {l.agent && <Tool name="WikiLog" onClick={e=>{e.stopPropagation();book.journal(l.agent);}}/>}
      {book.paths.orange.filter(link=>link.from.id===page.id).map(link=>
        <Tool key={link.id} name="Link" title={link.label} aria-label={link.label} style="warm"
          onClick={e=>{e.stopPropagation();book.openLink(link);}}/>)}
      {book.next && <Tool name="Next" onClick={e=>{e.stopPropagation();book.step(1);}}/>}
    </div>}
    {edit && <>
      <div className="handle" aria-label="Move frame" />
      <button className="knob nodrag nopan" title="Rotate · Shift snaps to 15° · Double-click to level" aria-label="Rotate"
        onPointerDown={e=>gesture(e,'angle')} onDoubleClick={()=>change({angle:0})}
        onKeyDown={e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.stopPropagation();change({angle:limit(l.angle+(e.key==='ArrowRight'?1:-1),-180,180)});}}}>
        <svg viewBox="0 0 24 24"><path d={glyphs.Rotate}/></svg>
      </button>
      <div className="size nodrag nopan" aria-label="Resize" onPointerDown={e=>gesture(e,'size')}/>
      <label className="margin nodrag nopan nowheel"><small>Margin</small>
        <textarea aria-label="Margin note" placeholder="Leave a note for this frame…" maxLength={1600} rows={2}
          value={l.margin} onChange={e=>change({margin:e.target.value})}/></label>
    </>}
  </article>;
}
function localPointUnbounded(page,point,center) {
  const r=-page.layout.angle*Math.PI/180,x=point.x-center.x,y=point.y-center.y;
  return {x:x*Math.cos(r)-y*Math.sin(r),y:y*Math.cos(r)+x*Math.sin(r)};
}
export function RelationNode({data:{link}}) {
  const book=useContext(Book);
  return <button className={'nodrag nopan relation '+(book.edit&&book.active===link.from.id?'lit':'')}
    aria-label={link.label} onClick={()=>book.openLink(link)}><span>{link.label}</span></button>;
}
export function ThreadLines({paths}) {
  const book=useContext(Book);
  return <ViewportPortal><svg className="wire" aria-hidden="true">
    {paths.blue.map(({from,to})=>{
      const a=pagePoint(from,.5,1),b=pagePoint(to,.5,0),dir=b.y>=a.y?1:-1;
      const d='M'+a.x+','+a.y+' C'+a.x+','+(a.y+dir*135)+' '+b.x+','+(b.y-dir*135)+' '+b.x+','+b.y;
      return <g key={from.id} fill="none">
        <path d={d} stroke="#55aeff" strokeWidth="2"/>
        <path d={d} stroke="transparent" strokeWidth="16" style={{pointerEvents:'stroke',cursor:'pointer'}}
          className="nopan" onClick={()=>book.visit(to,true)}><title>{to.title}</title></path>
      </g>;
    })}
    {paths.orange.map(({id,start:a,end:b,x,y})=><g key={id} stroke="#f3a044" strokeWidth="2">
      <path d={'M'+a.x+','+a.y+' C'+x+','+a.y+' '+(x-28)+','+y+' '+x+','+y+' S'+x+','+b.y+' '+b.x+','+b.y} fill="none"/>
      <circle cx={b.x} cy={b.y} r="4" fill="#f3a044"/>
    </g>)}
  </svg></ViewportPortal>;
}
