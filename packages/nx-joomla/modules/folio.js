// Entity: Projects
// Relationship: Computes the article reading order, rotated frame coordinates and topic relationship positions.
export const limit = (n, a, b) => Math.min(b, Math.max(a, n));
export function placement(article, i = 0) {
  return { x:0, y:i * 780, width:590, height:600, angle:0, order:article.id, agent:'',
    margin:'', reference:'', links:[], ink:[], image:'', ...article.layout };
}
export function pagePoint(page, u, v) {
  const {x,y,width,height,angle}=page.layout;
  const theta=angle*Math.PI/180, dx=(u-.5)*width,dy=(v-.5)*height;
  return { x:x+width/2+dx*Math.cos(theta)-dy*Math.sin(theta),
    y:y+height/2+dx*Math.sin(theta)+dy*Math.cos(theta) };
}
export function localPoint(page, point) {
  const center=pagePoint(page,.5,.5), {width,height,angle}=page.layout;
  const r=angle*Math.PI/180, dx=point.x-center.x,dy=point.y-center.y;
  return {u:limit(.5+(dx*Math.cos(r)+dy*Math.sin(r))/width,0,1),
    v:limit(.5+(dy*Math.cos(r)-dx*Math.sin(r))/height,0,1)};
}
export function sequence(pages) {
  return [...pages].sort((a,b)=>a.layout.order-b.layout.order || a.id-b.id);
}
export function wires(pages) {
  const blue=[], orange=[], previous=new Map(), index=new Map(pages.map(p=>[p.id,p]));
  for (const page of sequence(pages)) {
    const lane=page.catid;
    const last=previous.get(lane);
    if (last) blue.push({from:last,to:page});
    previous.set(lane,page);
    page.layout.links.forEach((link,i)=>{
      const to=index.get(link.target);
      if(!to || to===page || to.catid===page.catid)return;
      const a=pagePoint(page,.5,.5), b=pagePoint(to,link.u,link.v);
      const dir=b.x>=a.x ? 1 : -1;
      const start=pagePoint(page,dir===1?1:0,.5);
      const offset=24*(i%5-2);
      orange.push({id:'relationship-'+page.id+'-'+i,from:page,to,index:i,label:link.label,
        start,end:b,x:(start.x+b.x)/2,y:(start.y+b.y)/2+offset});
    });
  }
  return {blue,orange};
}
export function nextPlacement(pages, agent) {
  const lane=pages.filter(p=>p.layout.agent.toLowerCase()===agent.toLowerCase());
  const x=lane.length?lane[0].layout.x:pages.length?Math.max(...pages.map(p=>p.layout.x+p.layout.width))+760:0;
  const y=lane.length?Math.max(...lane.map(p=>p.layout.y+p.layout.height))+260:0;
  return {...placement({id:0}),agent,x,y,order:1+Math.max(0,...pages.map(p=>p.layout.order))};
}
export function packet(page,pages) {
  const {id,title,text,version,revision,layout:l}=page;
  return {articleId:id,version,layoutRevision:revision,title,text,authorArea:l.agent,
    editorialNote:l.margin,reference:l.reference,illustration:l.image?'Attached to the saved article frame':null,
    drawing:l.ink,relationships:l.links.map(link=>({...link,title:pages.find(p=>p.id===link.target)?.title}))};
}
