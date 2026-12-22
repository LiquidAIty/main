// @vitest-environment jsdom
// Entity: Creative Canvas
// Relationship: Exercises editable SVG diagrams, the shared video clock and pinned chart checks for Home reports.
import {expect, it, vi} from 'vitest';
import {diagramSvg, safeSvg, storyboard, prepareStory} from './storyRenderer';
import type {Frame, CanvasObject} from './HomeCanvas';

const cover:Frame={id:'cover',parentId:null,name:'Market',x:0,y:0,width:1280,height:720,rotation:0};
it('preserves supplied order and captions with a bounded clock',()=>{
  const next={...cover,id:'next',parentId:'cover',caption:'Evidence',seconds:9};
  const timeline=storyboard([cover,next]);
  expect(timeline.duration).toBe(15);
  expect(timeline.steps[1]).toEqual({frame:next,start:6,end:15});
  expect(()=>storyboard([])).toThrow();
  expect(()=>storyboard(Array(31).fill(cover))).toThrow();
});

it('draws labelled arrows as safe SVG primitives and rejects invalid references',()=>{
  const drawing=diagramSvg(JSON.stringify({nodes:['A & B','<script>'],edges:[[0,1]]}));
  expect(drawing).toContain('A &amp; B');
  expect(drawing).toContain('&lt;script&gt;');
  expect(drawing).toContain('<polygon');
  expect(drawing).toContain('<polyline');
  expect(safeSvg(drawing)).toContain('A &amp; B');
  expect(diagramSvg('{"nodes":["A"],"edges":[[0,2]]}')).toBe('');
  expect(safeSvg('<svg><script>alert(1)</script><path onclick="bad()" fill="url(#id)" d="M0 0"/></svg>'))
    .not.toMatch(/script|onclick|url\(/);
});

it('decodes slide media from a fresh blob fetch that bypasses the cached no-cors image',async()=>{
  const noop=()=>{};
  const context={createLinearGradient:()=>({addColorStop:noop}),fillRect:noop,save:noop,restore:noop,translate:noop,
    scale:noop,beginPath:noop,rect:noop,clip:noop,rotate:noop,drawImage:noop,fillText:noop,stroke:noop,lineTo:noop,
    moveTo:noop,closePath:noop,measureText:(text:string)=>({width:String(text).length*7})};
  const getContext=vi.spyOn(HTMLCanvasElement.prototype,'getContext').mockReturnValue(context as any);
  const fetchMock=vi.fn(async()=>({ok:true,status:200,blob:async()=>new Blob(['x'],{type:'image/png'})}));
  const createUrl=vi.fn(()=> 'blob:slide'); const revokeUrl=vi.fn();
  class FakeImage { crossOrigin=''; naturalWidth=100; naturalHeight=50; src=''; async decode(){} }
  vi.stubGlobal('fetch',fetchMock); vi.stubGlobal('Image',FakeImage);
  vi.stubGlobal('matchMedia',()=>({matches:false,addEventListener:noop,removeEventListener:noop}));
  const originalUrl=globalThis.URL;
  (originalUrl as any).createObjectURL=createUrl; (originalUrl as any).revokeObjectURL=revokeUrl;
  try{
    const item={type:'image',id:'pic',frameId:cover.id,x:0,y:0,width:100,height:50,rotation:0,fontSize:18,
      color:'#fff',bold:false,italic:false,align:'left',font:'Inter',pageKey:'pic'} as CanvasObject;
    const prepared=await prepareStory({frames:[cover],objects:[item],pages:{},mediaUrl:()=> 'http://127.0.0.1:4000/api/pic'},
      new AbortController().signal);
    expect(fetchMock).toHaveBeenCalledWith('http://127.0.0.1:4000/api/pic',expect.objectContaining({cache:'no-store'}));
    expect(createUrl).toHaveBeenCalled(); expect(revokeUrl).toHaveBeenCalledWith('blob:slide');
    prepared.dispose();
  }finally{
    delete (originalUrl as any).createObjectURL; delete (originalUrl as any).revokeObjectURL;
    vi.unstubAllGlobals(); getContext.mockRestore();
  }
});

it('refuses to silently substitute a newer Book during export',async()=>{
  const noop=()=>{};
  const context={createLinearGradient:()=>({addColorStop:noop}),fillRect:noop,save:noop,translate:noop,
    scale:noop,beginPath:noop,rect:noop,clip:noop,rotate:noop};
  const getContext=vi.spyOn(HTMLCanvasElement.prototype,'getContext').mockReturnValue(context as any);
  try{
    const item={type:'book',bookId:null,frameId:cover.id} as CanvasObject;
    await expect(prepareStory({frames:[cover],objects:[item],pages:{},mediaUrl:()=>''},
      new AbortController().signal)).rejects.toThrow('saved Book');
  }finally{getContext.mockRestore()}
});
