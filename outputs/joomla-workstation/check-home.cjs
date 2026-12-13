// Entity: Projects
// Relationship: Checks the installed HTTPS homepage and the deployed React Flow renderer with pointer input in a DOM harness.
const {JSDOM, VirtualConsole}=require('jsdom');
const {strict:assert}=require('node:assert');
const fs=require('node:fs');
const https=require('node:https');
const ca=fs.readFileSync('.local/keys/ca.crt');
const root='https://127.0.0.1:8443/';
function read(file){ return new Promise((resolve,reject)=>{
 const u=new URL(file,root);
 assert.equal(u.origin,new URL(root).origin);
 https.get(u,{ca,timeout:90000},r=>{ const data=[];r.on('data',chunk=>data.push(chunk));r.on('end',()=>{
 if(r.statusCode!==200)return reject(Error('HTTP '+r.statusCode));
 resolve(Buffer.concat(data).toString());
 });}).on('error',reject);
});}
(async()=>{
 const html=await read('/');
 const vc=new VirtualConsole();const errors=[];
 vc.on('jsdomError',e=>errors.push(e.message));vc.on('error',s=>errors.push(String(s)));
 const dom=new JSDOM(html,{url:root,runScripts:'outside-only',pretendToBeVisual:true,virtualConsole:vc});
 const win=dom.window,doc=win.document;
 win.ResizeObserver=class {constructor(fn){this.fn=fn;}observe(el){this.fn([{target:el,contentRect:{width:1280,height:800}}]);}unobserve(){}disconnect(){}};
 win.matchMedia=()=>({matches:false,addEventListener(){},removeEventListener(){}});
 for (const [prop,value] of Object.entries({clientWidth:1280,clientHeight:800,offsetWidth:1280,offsetHeight:800}))
   Object.defineProperty(win.HTMLElement.prototype,prop,{get:()=>value});
 win.HTMLElement.prototype.getBoundingClientRect=()=>({x:0,y:0,left:0,top:0,width:1280,height:800,right:1280,bottom:800});
 const host=doc.querySelector('[data-project-canvas]');
 assert(host && doc.querySelectorAll('[data-project-canvas]').length===1);
 assert.equal(doc.querySelectorAll('iframe,header,footer,article,nav,section[slot]').length,0);
 assert.equal(doc.body.textContent.trim(),'');
 const script=doc.querySelector('script[src*="mod_projectcanvas"]').src;
 const code=await read(script);
 win.eval(code);
 const delay=ms=>new Promise(ok=>setTimeout(ok,ms));
 await delay(450);
 const shadow=host.shadowRoot;
 assert(shadow,'The site did not mount its canvas');
 const view=shadow.querySelector('.react-flow__viewport');
 const pane=shadow.querySelector('.react-flow__pane');
 const paper=Array.from(shadow.querySelectorAll('[aria-hidden]')).find(el=>el.style.backgroundSize.includes('24px'));
 assert(paper&&view&&pane,'The native paper or camera failed to load: '+JSON.stringify(errors).slice(0,300));
 assert(paper.style.backgroundSize.includes('96px'));
 assert.equal(shadow.querySelectorAll('.react-flow__node').length,0);
 function snapshot(){return [view.style.transform,paper.style.backgroundPosition,paper.style.backgroundSize];}
 const before=snapshot();
 function mouse(target,type,x,y,buttons){
   target.dispatchEvent(new win.MouseEvent(type,{view:win,bubbles:true,cancelable:true,clientX:x,clientY:y,buttons,button:0}));
 }
 mouse(pane,'mousedown',245,215,1);
 mouse(win,'mousemove',355,277,1);
 mouse(win,'mouseup',355,277,0);
 await delay(300);const after=snapshot();
 console.log('Start and pan',before,after,'errors',errors.slice(0,2));
 assert.notEqual(before[0],after[0]);assert.notEqual(before[1],after[1]);
 pane.dispatchEvent(new win.WheelEvent('wheel',{view:win,bubbles:true,cancelable:true,ctrlKey:true,deltaY:-100,clientX:460,clientY:340}));
 await delay(350);const zoom=snapshot();console.log('Zoom',zoom);
 assert.notEqual(zoom[2],after[2]);assert.deepEqual(errors,[]);
 console.log('PASS: served HTTPS home, zero nodes, native graph paper, pan and zoom.');
 dom.window.close();
})().catch(e=>{console.error(e.message.slice(0,500));process.exitCode=1;});
