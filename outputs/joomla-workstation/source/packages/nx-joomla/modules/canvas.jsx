// Entity: Projects
// Relationship: Mounts article frames, publication wires and assigned native modules on the Joomla page's React Flow camera.
import React, { useCallback, useMemo } from 'react';
import { createRoot } from 'react-dom/client';
import { ReactFlow, useViewport, useNodesState, useReactFlow, ReactFlowProvider } from '@xyflow/react';
import { GraphPaperBackground } from '../../../client/src/components/graph/GraphCanvasChrome';
import { GRAPH_WORKSPACE } from '../../../client/src/components/graph/graphWorkspaceContract';
import { GRAPH_THEME } from '../../../client/src/components/graph/graphVisualTokens';
import flowCss from '@xyflow/react/dist/style.css';
import {Book,ArticleNode,RelationNode,ThreadLines} from './pages';
import {Controls,useBook} from './desk';
import paperCss from './paper.css';

// Slots keep native forms, media, styles and event handlers in the Joomla document.
function Block({ data }) {
  const { fitView } = useReactFlow();
  const focus = () => fitView({ nodes: [{ id: data.slot }], duration: matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 480,
    padding: 0.14, maxZoom: 1.15 });
  return <div style={{ width: data.width }}>
    <div className="grip" role="button" tabIndex={0} aria-label={data.label} onDoubleClick={focus}
      onKeyDown={e => { if (e.key === 'Enter') focus(); }} />
    <div className="nodrag nopan nowheel"><slot name={data.slot} /></div>
  </div>;
}
const nodeTypes = { block: Block, story: ArticleNode, relation: RelationNode };
function Paper() {
  const viewport = useViewport();
  return <GraphPaperBackground viewport={viewport} zIndex={-1} />;
}
const coord = (v, fallback) => Number.isFinite(v) ? v : fallback;
function Canvas({ host }) {
  const book=useBook(host);
  const initial = useMemo(() => Array.from(host.children).map((item, i) => {
    const p = JSON.parse(item.dataset.placement) || {};
    return { id: item.slot, type: 'block', dragHandle: '.grip', ariaLabel: item.dataset.label,
      position: { x: coord(p.x, (i % 2) * 528 + 24), y: coord(p.y, Math.floor(i / 2) * 408 + 24) },
      data: { slot: item.slot, label: item.dataset.label, width: Math.max(180, Math.min(3200, coord(p.width, 480))) } };
  }), [host]);
  const [nodes, , change] = useNodesState(initial);
  const instance = useReactFlow();
  const focus = useCallback(event => {
    const node = nodes.find(n => n.id === 'block-' + String(event.detail));
    if (node) instance.fitView({ nodes: [node], padding: 0.14, maxZoom: 1.15,
      duration: matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 480 });
  }, [nodes, instance]);
  React.useEffect(() => {
    host.addEventListener('project:focus', focus);
    return () => host.removeEventListener('project:focus', focus);
  }, [host, focus]);
  const frames=book.pages.map(page=>({
    id:'article-'+page.id, type:'story', position:{x:page.layout.x,y:page.layout.y},data:{page},
    width:page.layout.width,height:page.layout.height,dragHandle:'.handle',
    draggable:book.edit && !book.saving && book.active===page.id && page.editable && !book.connecting,
    selectable:false,ariaLabel:page.title,zIndex:book.active===page.id?3:1,
  }));
  const relations=book.paths.orange.map(link=>({id:link.id,type:'relation',position:{x:link.x-9,y:link.y-9},
    width:18,height:18,selectable:false,draggable:false,zIndex:4,data:{link},ariaLabel:link.label}));
  function apply(changes){
    const local=changes.filter(item=>item.id?.startsWith('block-'));
    if(local.length)change(local);
    for(const item of changes)if(item.type==='position' && item.position && item.id==='article-'+book.active)
      book.update(book.active,{x:item.position.x,y:item.position.y});
  }
  const full=Boolean(book.edition.menu);
  return <Book.Provider value={book}><div className={'folio '+(book.connecting?'choosing':'')}>
    <div className={full?'plane':'single-plane'} style={{transform:'rotate('+book.angle+'deg)'}}>
    <ReactFlow nodes={[...nodes,...frames,...relations]} edges={[]} nodeTypes={nodeTypes} onNodesChange={apply}
    onNodeClick={(event,node)=>{if(node.type==='story'&&!event.defaultPrevented)book.pick(node.data.page);}}
    onInit={api=>{if(frames.length){
      const request=Number(new URLSearchParams(window.location.search).get('frame'));
      const target=frames.find(n=>n.data.page.id===request);
      requestAnimationFrame(()=>book.visit((target||frames[0]).data.page,Boolean(target)));}
      else if(full&&!nodes.length)api.setCenter(0,0,{zoom:1});}}
    onPaneClick={()=>{if(book.connecting||book.draw)book.reset();else if(book.okToLeave()){book.level();book.setActive(null);}}}
    onMoveStart={event=>{if(event && book.tour)book.level();}}
    nodesConnectable={false} deleteKeyCode={null} minZoom={GRAPH_WORKSPACE.minZoom} maxZoom={GRAPH_WORKSPACE.maxZoom}
    proOptions={{ hideAttribution: true }}
    panOnScroll panOnDrag fitView={nodes.length > 0 && !frames.length} fitViewOptions={{ padding: 0.08, maxZoom: 1 }}>
    <ThreadLines paths={book.paths}/>
    <div aria-hidden="true" style={{ position:'absolute', inset:0, pointerEvents:'none', zIndex:-2, background:GRAPH_THEME.background.agentSurface }} />
    <Paper />
  </ReactFlow></div>
  <Controls book={book}/>
  </div></Book.Provider>;
}
for (const host of document.querySelectorAll('[data-project-canvas]')) {
  if (host.shadowRoot) continue;
  const shadow = host.attachShadow({ mode: 'open' });
  const style = document.createElement('style');
  style.textContent = flowCss + '\n:host{display:block;min-width:0;color:#f5f7fa}' +
    '.react-flow{background:' + GRAPH_THEME.surface.base + ';isolation:isolate}.grip{height:16px;cursor:grab}.grip:hover,.grip:focus-visible{box-shadow:inset 0 1px #4fa2ad}' +
    '::slotted(section){display:block;overflow:auto;max-height:75vh;overflow-wrap:anywhere}';
  style.textContent += '\n'+paperCss;
  const mount = document.createElement('div');
  mount.style.height = host.closest('main[data-canvas-home]') ? '100dvh' : host.dataset.height + 'px';
  shadow.append(style, mount);
  createRoot(mount).render(<ReactFlowProvider><Canvas host={host} /></ReactFlowProvider>);
}
