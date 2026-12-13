// Entity: Projects
// Relationship: Coordinates the authenticated article editor, category sequence, topic links and rotated presentation camera.
import React,{useEffect,useRef,useState} from 'react';
import {useReactFlow} from '@xyflow/react';
import {Tool} from './pages';
import {nextPlacement,packet,pagePoint,placement,sequence,wires} from './folio';

const shortMotion=()=>window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
async function convert(file) {
  if(!['image/jpeg','image/webp','image/png'].includes(file.type) || file.size>16000000)throw Error('Choose a JPEG, PNG or WebP up to 16 MB.');
  const bitmap=await createImageBitmap(file);
  try {
    const scale=Math.min(1,1800/Math.max(bitmap.width,bitmap.height));
    const c=document.createElement('canvas');
    c.width=Math.max(1,Math.round(bitmap.width*scale));c.height=Math.max(1,Math.round(bitmap.height*scale));
    c.getContext('2d').drawImage(bitmap,0,0,c.width,c.height);
    for(const quality of [.9,.75,.55]) {
      const value=c.toDataURL('image/webp',quality);
      if(value.startsWith('data:image/webp;base64,') && value.length<=1400000)return value;
    }
    throw Error('This image is too large. Use a smaller copy.');
  }finally{bitmap.close();}
}

export function useBook(host) {
  const [edition]=useState(()=>JSON.parse(host.dataset.edition||'{"articles":[]}'));
  const [pages,setPages]=useState(()=>edition.articles.map((p,i)=>({...p,layout:placement(p,i)})));
  const [edit,setEdit]=useState(false),[active,setActive]=useState(null),[tour,setTour]=useState(false);
  const [dialog,setDialog]=useState(null),[draw,setDraw]=useState(false),[connecting,setConnecting]=useState(false);
  const [dirty,setDirty]=useState(false),[saving,setSaving]=useState(false),[error,setError]=useState('');
  const [angle,setAngle]=useState(0),[jump,setJump]=useState(null);
  const [stopover,setStopover]=useState(null);
  const trip=useRef(0);
  useEffect(()=>()=>{trip.current++;},[]);
  const flow=useReactFlow(), baseline=useRef(pages), detours=useRef([]);
  const selected=pages.find(p=>p.id===active);
  const ordered=sequence(pages.filter(p=>p.catid===selected?.catid));
  const pos=ordered.findIndex(p=>p.id===active);
  const paths=wires(pages);
  const root=edition.root||'';
  const url=root+'/index.php?option=com_workpage&Itemid='+edition.menu;
  function camera(page,align=false,point=null){
    const r=host.getBoundingClientRect(), l=page.layout;
    const z=Math.min(1.3,Math.max(.22,Math.min((r.width-54)/(l.width+36),(r.height-140)/(l.height+76))));
    setAngle(align?-l.angle:0);
    const p=point||pagePoint(page,.5,.5);
    flow.setCenter(p.x,p.y,{duration:shortMotion()?0:720,zoom:z,interpolate:'smooth'});
  }
  function reset(){
    trip.current++;setStopover(null);setDraw(false);setConnecting(false);setError('');setDialog(null);
  }
  function okToLeave() {
    if(saving)return false;
    if(!dirty)return true;
    setError('Save or undo the current frame first.');return false;
  }
  function visit(p,align=tour,point=null){
    if(!p || (active!==p.id && !okToLeave()))return;
    reset();if(align)setEdit(false);setTour(align);setActive(p.id);camera(p,align,point);
  }
  function home(){
    if(!okToLeave())return;
    reset();detours.current=[];setTour(false);setAngle(0);setActive(null);
    const all=flow.getNodes().filter(n=>n.type!=='relation');
    if(all.length)flow.fitView({nodes:all,padding:1.1,maxZoom:.92,minZoom:.22,duration:shortMotion()?0:700});
    else flow.setCenter(0,0,{zoom:1,duration:shortMotion()?0:450});
  }
  function step(direction){
    if(!okToLeave())return;
    if(direction<0 && detours.current.length){
      const back=detours.current.pop();visit(pages.find(p=>p.id===back),true);return;
    }
    const destination=ordered[pos+direction];
    if(destination)visit(destination,true);
    else if(direction<0)home();
  }
  function pick(p){
    if(connecting || saving || (p.id!==active && !okToLeave()))return;
    if(!edit){if(p.id!==active)visit(p,true);return;}
    if(active!==p.id){reset();setActive(p.id);}
  }
  function update(id,patch){
    if(!edit || saving || id!==active || !selected?.editable)return;
    setPages(all=>all.map(p=>p.id===id?{...p,layout:{...p.layout,...patch}}:p));setDirty(true);
  }
  function discard(){
    setPages(baseline.current);setDirty(false);reset();
    if(active===0)setActive(null);
  }
  function newFrame(){
    if(!okToLeave())return;
    reset();setEdit(true);setTour(false);setAngle(0);
    setDialog({type:'new',agent:selected?.layout.agent||'',catid:selected?.catid||edition.categories[0]?.id});
  }
  function target(page,spot){
    if(!selected||page.id===active)return;
    if(page.catid===selected.catid){setError('Blue joins pages in this category. Choose another category for orange.');return;}
    setError('');setDialog({type:'link',to:page,...spot});setConnecting(false);
  }
  async function openLink(link){
    if(edit && selected?.id===link.from.id && selected.editable){
      setDialog({type:'link',to:link.to,index:link.index,...link.from.layout.links[link.index]});return;
    }
    if(!okToLeave())return;
    const dst=link.from.layout.links[link.index];
    const pin=pagePoint(link.to,dst.u,dst.v);
    reset();
    const serial=trip.current;
    const instant=shortMotion();
    const move=(x,y,z,ms)=>flow.setCenter(x,y,{zoom:z,duration:instant?0:ms,interpolate:'smooth'});
    setEdit(false);setTour(true);setAngle(0);
    const origin=pagePoint(link.from,.5,.5);
    if(!instant)await move((origin.x+link.x)/2,(origin.y+link.y)/2,Math.min(.54,flow.getZoom()),440);
    if(serial!==trip.current)return;
    await move(link.x,link.y,1.04,640);
    if(serial!==trip.current)return;
    setStopover(link);
    await new Promise(resolve=>setTimeout(resolve,Math.max(1550,Math.min(5400,link.label.length*46))));
    if(serial!==trip.current)return;
    setStopover(null);
    detours.current.push(link.from.id);
    setAngle(-link.to.layout.angle);setActive(link.to.id);
    const pageCenter=pagePoint(link.to,.5,.5);
    const r=host.getBoundingClientRect();
    await move(pageCenter.x,pageCenter.y,Math.max(.22,Math.min(1.2,(r.width-80)/link.to.layout.width,(r.height-120)/link.to.layout.height)),650);
    if(serial!==trip.current)return;
    await move(pin.x,pin.y,1.36,490);
  }
  function journal(name){
    if(okToLeave())setDialog({type:'journal',agent:name});
  }
  function follow(event,page){
    event.stopPropagation();
    if(event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
    event.preventDefault();
    if(!okToLeave())return;
    const url=new URL(page.layout.reference);
    if(url.protocol!=='https:'||url.username||url.password)return;
    if(shortMotion()||url.pathname!=='/agentbuilder'||!url.searchParams.get('entityId')){
      location.assign(url.href);return;
    }
    const center=pagePoint(page,.5,.5);
    setAngle(-page.layout.angle+18);
    flow.setCenter(center.x,center.y,{zoom:.36,duration:480,interpolate:'smooth'}).then(completed=>{
      if(!completed)return;
      setAngle(0);
      flow.setCenter(center.x+page.layout.width*.12,center.y,{zoom:1.34,duration:540,interpolate:'smooth'})
        .then(done=>{if(done)location.assign(url.href);});
    });
  }
  function submit(form){
    const values=Object.fromEntries(new FormData(form)), kind=dialog.type;
    if(kind==='link'){
      if(!values.label.trim())return;
      const item={target:dialog.to.id,u:dialog.u,v:dialog.v,label:values.label.trim()};
      const links=selected.layout.links.slice();
      if(dialog.index===undefined)links.push(item);else links[dialog.index]=item;
      update(active,{links});
    } else if(kind==='new'){
      if(!values.title.trim())return;
      const agent=values.agent.trim();
      const layout=nextPlacement(pages,agent);
      const catid=Number(values.catid);
      const page={id:0,revision:0,version:0,title:values.title.trim(),text:values.body.trim(),catid,
        category:edition.categories.find(c=>c.id===catid).title,layout,date:new Date().toISOString().slice(0,10),
        editable:true,published:false,plain:true};
      setPages(all=>[...all,page]);setActive(0);setDirty(true);setJump(0);
    } else if(kind==='details'){
      if(values.reference && !/^https:\/\/[^/]+/i.test(values.reference)) {setError('Use an HTTPS reference.');return;}
      update(active,{order:Number(values.order),agent:values.agent.trim(),reference:values.reference.trim()});
    }
    setDialog(null);
  }
  function articleField(key,value){
    if(!selected?.editable||selected.published||!selected.plain||saving)return;
    setPages(all=>all.map(p=>p.id===active?{...p,[key]:value}:p));setDirty(true);
  }
  async function save(){
    if(!selected?.editable||saving||!dirty)return;
    if(!selected.title.trim()){setError('Add an article title.');return;}
    setSaving(true);setError('');setDraw(false);setConnecting(false);
    try{
      const form=new FormData();form.append(edition.token,'1');
      form.append('frame',JSON.stringify(selected));
      const response=await fetch(url+'&task=frame',{method:'POST',body:form,credentials:'same-origin',redirect:'error'});
      if(!response.headers.get('Content-Type')?.includes('application/json'))throw Error('The server did not confirm the save. Check your session.');
      const saved=await response.json();
      if(!response.ok||!saved.id)throw Error(saved.error||'Save was not confirmed.');
      const next=pages.map(p=>p.id===active?{...p,...saved,title:p.title.trim(),text:p.text.trim()}:p);
      baseline.current=next;setPages(next);setActive(saved.id);setDirty(false);
    }catch(e){setError(e.message);}finally{setSaving(false);}
  }
  useEffect(()=>{
    if(jump==null)return;
    const p=pages.find(a=>a.id===jump);if(p)camera(p,false);
    setJump(null);
  },[jump]);
  useEffect(()=>{
    if(!dirty)return;
    const guard=e=>{e.preventDefault();e.returnValue='';};
    window.addEventListener('beforeunload',guard);return()=>window.removeEventListener('beforeunload',guard);
  },[dirty]);
  useEffect(()=>{
    function key(e){
      if(e.key==='Escape'){
        if(dialog||connecting||draw||error)reset();else if(tour)home();
        return;
      }
      if(dialog||e.composedPath().some(el=>['INPUT','TEXTAREA','SELECT'].includes(el.tagName)))return;
      if(e.key==='Home')home();
      if(tour && ['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();step(e.key==='ArrowLeft'?-1:1);}
    }
    window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key);
  });
  return {edition,active,setActive,selected,pages,paths,angle,edit,tour,draw,connecting,dialog,dirty,saving,error,
    stopover,level:()=>{trip.current++;setStopover(null);setAngle(0);setTour(false);},
    pick,visit,step,home,save,update,discard,target,openLink,journal,submit,newFrame,articleField,follow,
    setDialog,setDraw,setConnecting,setError,setEdit,reset,okToLeave,root,url,back:pos>0||detours.current.length>0,next:pos+1<ordered.length};
}

export function Controls({book:b}){
  const pickFile=useRef(null);
  const p=b.selected,d=b.dialog;
  if(!b.edition.menu)return null;
  const author=b.edit&&p?.editable;
  const show=(name,fields={})=>b.setDialog({type:name,...fields});
  const source=p?.layout;
  const request=Number(new URLSearchParams(window.location.search).get('frame'));
  const goEditor=b.root+'/index.php?option=com_users&view=login&return='+encodeURIComponent(btoa(b.url+(Number.isSafeInteger(request)&&request>0?'&frame='+request:'')));
  const textEdit=p?b.root+'/index.php?option=com_content&task=article.edit&a_id='+p.id:'';
  return <>
    {b.stopover && <aside className="stopover" role="status">
      <small>{b.stopover.from.title}</small>
      <strong>{b.stopover.label}</strong>
      <small>↳ {b.stopover.to.title}</small>
    </aside>}
      {b.edition.guest && !b.tour && <a className="map-link" aria-label="Edit" href={goEditor}><svg viewBox="0 0 24 24"><path d="M4 20l5-1L21 7l-4-4L5 15zM14 6l4 4"/></svg></a>}
    {(!b.edition.guest || b.pages.length>0) && <div className="tools bottom">
      {b.pages.length>0 && <>
        <Tool name="Home" onClick={b.home}/>
        <Tool name="Previous" disabled={!b.back||b.dirty} onClick={()=>b.step(-1)}/>
        <Tool name="Next" disabled={!b.next||b.dirty} onClick={()=>b.step(1)}/>
        <Tool name={b.tour?'Exit':'Present'} disabled={b.dirty} onClick={()=>{
          if(b.tour){b.home();return;}b.setEdit(false);b.visit(p||sequence(b.pages)[0],true);
        }}/>
        <Tool name="WikiLog" onClick={()=>b.journal('')}/>
      </>}
      {!!b.edition.token && !b.tour && <>
        <Tool name="Edit" style={b.edit?'on':''} onClick={()=>{if(b.okToLeave()){b.reset();b.setEdit(!b.edit);if(!p&&b.pages.length)b.visit(b.pages[0],false);}}}/>
        {b.edition.create && <Tool name="New" onClick={b.newFrame} disabled={b.dirty}/>}
      </>}
    </div>}
    {author && <div className="tools top">
      <Tool name="Details" onClick={()=>show('details')}/>
      {!!p.id && !b.dirty && <Tool name="Article" href={textEdit}/>}
      <Tool name="Image" onClick={()=>pickFile.current.click()}/>
      <input type="file" accept="image/png,image/webp,image/jpeg" hidden ref={pickFile} onChange={async e=>{
        const input=e.target,file=input.files?.[0];input.value='';if(!file)return;
        try{b.update(p.id,{image:await convert(file)});}catch(err){b.setError(err.message);}
      }}/>
      <Tool name="Draw" style={b.draw?'on':''} onClick={()=>{b.setDraw(!b.draw);b.setConnecting(false);}}/>
      {b.draw && <Tool name="Undo" disabled={!source.ink.length} onClick={()=>b.update(p.id,{ink:source.ink.slice(0,-1)})}/>}
      <Tool name="Link" style="warm" disabled={!p.id||b.dirty} onClick={()=>{b.setConnecting(!b.connecting);b.setDraw(false);}}/>
      <Tool name="Context" onClick={()=>show('context')}/>
      {b.dirty && <><span className="divider"/><Tool name="Exit" disabled={b.saving} onClick={b.discard}/><Tool name="Save" style="save" disabled={b.saving} onClick={b.save}/></>}
    </div>}
    {d && <><div className="shade" onClick={()=>b.setDialog(null)}/>
    <form className="lightbox" role="dialog" aria-modal="true" onSubmit={e=>{e.preventDefault();b.submit(e.currentTarget);}}>
      {d.type==='new' && <>
        <h3>New article</h3>
        <label>Title<input required autoFocus name="title" maxLength={160}/></label>
        <label>Category<select name="catid" defaultValue={d.catid}>{b.edition.categories.map(c=><option key={c.id} value={c.id}>{c.title}</option>)}</select></label>
        <label>Agent area<input name="agent" defaultValue={d.agent} maxLength={60}/></label>
        <label>Opening text<textarea name="body" maxLength={30000}/></label>
      </>}
      {d.type==='link' && <>
        <h3>What connects them?</h3><small>{p.title} → {d.to.title}</small>
        <label>Relationship<input required autoFocus name="label" maxLength={140} defaultValue={d.label||''}/></label>
        {d.index!==undefined && <button type="button" onClick={()=>{b.update(p.id,{links:source.links.filter((_,i)=>i!==d.index)});b.setDialog(null);}}>Remove link</button>}
      </>}
      {d.type==='details' && <>
        <h3>{p.title}</h3><small>{p.category}</small>
        <label>Agent area<input name="agent" defaultValue={source.agent} maxLength={60}/></label>
        <label>Reading order in category<input name="order" type="number" min="0" max="10000000" required defaultValue={source.order}/></label>
        <label>Source, WikiLog or Entity URL<input type="url" name="reference" maxLength={900} defaultValue={source.reference} placeholder="https://"/></label>
        {source.image && <button type="button" onClick={()=>{b.update(p.id,{image:''});b.setDialog(null);}}>Remove image</button>}
      </>}
      {d.type==='journal' && <>
        <h3>{d.agent||'Agent areas'}</h3>
        {!d.agent && Array.from(new Set(b.pages.map(a=>a.layout.agent).filter(Boolean))).map(name=>
          <button key={name} type="button" className="row" onClick={()=>b.journal(name)}>{name}</button>)}
        {b.pages.filter(a=>a.layout.agent===(d.agent||'')).sort((a,b)=>b.date.localeCompare(a.date)||b.id-a.id).map(a=>
          <button key={a.id} type="button" className="row" onClick={()=>b.visit(a,!b.edit)}>{a.title}<small>{a.category} · {a.date}</small></button>)}
      </>}
      {d.type==='context' && <>
        <h3>Frame context</h3><small>Review the selected article and its references before sharing.</small>
        <textarea aria-label="Frame context" readOnly value={JSON.stringify(packet(p,b.pages),null,2)} onFocus={e=>e.target.select()}/>
        <button type="button" onClick={async()=>{try{await navigator.clipboard.writeText(JSON.stringify(packet(p,b.pages),null,2));b.setDialog(null);}catch{b.setError('Select the text to copy it.');}}}>Copy context</button>
        {!!p.id && <p><a href={b.url+'&frame='+p.id}>Open this frame</a></p>}
      </>}
      <footer><button type="button" onClick={()=>b.setDialog(null)}>Close</button>
        {['new','link','details'].includes(d.type)&&<button className="primary" type="submit">{d.type==='new'?'Place frame':'Apply'}</button>}
      </footer>
    </form></>}
    {(b.error||b.connecting||b.saving) && <div role="status" className="notice" onClick={b.reset}>{b.error||(b.saving?'Saving…':'Select a point on an article in another category. Esc cancels.')}</div>}
  </>;
}
