// @vitest-environment jsdom

/**
 * Entity: Application Shell
 * Relationship: Verifies shared Inspector movement, edge and corner resizing, dismissal, content fit and saved geometry without moving its workspace.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import RightGlassDrawer from './RightGlassDrawer';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});

function Harness({title='Chart',storageKey='chart.width',close=()=>{}}:{
  title?:string;storageKey?:string;close?:()=>void;
}){
  const [open,setOpen]=useState(true);
  const [count,setCount]=useState(0);
  return <div data-testid="parent" style={{position:'relative',width:800,height:600}}>
    <button onClick={()=>setOpen(false)}>External collapse</button>
    <RightGlassDrawer isOpen={open} title={title} onClose={()=>{close();setOpen(false);}}
      onOpen={()=>setOpen(true)} storageKey={storageKey} defaultWidth={400} dataTestId="drawer">
      <button onClick={()=>setCount(c=>c+1)}>Child {count}</button>
      <input type="color" aria-label="Color" defaultValue="#005588"/>
      <select aria-label="Field"><option>A</option><option>B</option></select>
      <div style={{height:1200}}>Long content</div>
    </RightGlassDrawer>
  </div>;
}

function setup(){
  const parent=screen.getByTestId('parent'),panel=screen.getByTestId('drawer');
  let width=800,height=600;
  vi.spyOn(parent,'getBoundingClientRect').mockImplementation(()=>({
    x:0,y:0,left:0,top:0,right:width,bottom:height,width,height,toJSON:()=>({}),
  }));
  vi.spyOn(panel,'offsetWidth','get').mockImplementation(()=>parseFloat(panel.style.width)||360);
  vi.spyOn(panel,'offsetHeight','get').mockImplementation(()=>parseFloat(panel.style.height)||225);
  const resize=(w:number,h:number)=>{width=w;height=h;fireEvent.resize(window);};
  resize(width,height);
  return {parent,panel,resize};
}

function pointer(el:Element,type:string,x=0,y=0){
  const event=new MouseEvent(type,{bubbles:true,button:0,clientX:x,clientY:y});
  fireEvent(el,Object.assign(event,{isPrimary:true,pointerId:1}));
}
function drag(label:string,dx:number,dy:number){
  const handle=screen.getByLabelText(label);
  pointer(handle,'pointerdown',200,200);
  pointer(handle,'pointermove',200+dx,200+dy);
  pointer(handle,'pointerup',200+dx,200+dy);
}
const move=(x:number,y:number)=>drag('Move panel',x,y);
const frame=(panel:HTMLElement)=>[panel.style.left,panel.style.top,panel.style.width,panel.style.height];

describe('shared glass Inspector',()=>{
  it('opens the graph panel tall on the right without shrinking on a short selection',()=>{
    render(<div data-testid="parent" style={{position:'relative'}}>
      <RightGlassDrawer isOpen title="Graph" onClose={()=>{}} dataTestId="drawer"
        top={40} right={5} bottom={5} minWidth={260} defaultWidth={300} fillHeight>
        Worker
      </RightGlassDrawer>
    </div>);
    const {panel,resize}=setup();
    expect([panel.style.left,panel.style.top,panel.style.width,panel.style.height])
      .toEqual(['495px','40px','300px','555px']);
    resize(240,420);
    expect([panel.style.left,panel.style.width,panel.style.height]).toEqual(['5px','230px','375px']);
  });

  it('fits short content initially, opens from the grip and keeps settings and children mounted',()=>{
    render(<Harness/>);
    const {parent,panel}=setup();
    expect(panel.style.width).toBe('auto');
    expect(panel.style.height).toBe('auto');
    expect(screen.queryByRole('button',{name:'Close drawer'})).toBeNull();
    expect(document.querySelector('[data-wall-grip]')).toBeNull();
    const child=screen.getByText('Child 0');
    fireEvent.click(child);
    fireEvent.change(screen.getByLabelText('Field'),{target:{value:'B'}});
    fireEvent.click(screen.getByLabelText('Color'));
    fireEvent.change(screen.getByLabelText('Color'),{target:{value:'#abcdef'}});
    expect(panel.dataset.open).toBe('true');
    fireEvent.click(parent);
    expect(panel.getAttribute('aria-hidden')).toBe('true');
    expect(panel.style.visibility).toBe('hidden');
    const tab=screen.getByRole('button',{name:'Open Chart'});
    fireEvent.click(tab);
    expect(screen.getByText('Child 1')).toBe(child);
    expect((screen.getByLabelText('Field') as HTMLSelectElement).value).toBe('B');
    expect((screen.getByLabelText('Color') as HTMLInputElement).value).toBe('#abcdef');
    expect(document.querySelector('[data-wall-grip]')).toBeNull();
  });

  it('moves immediately, never snaps or closes against the wall and stays inside the parent',()=>{
    render(<Harness/>);
    const {panel,parent}=setup();
    const before=parent.style.cssText;
    expect(frame(panel)).toEqual(['428px','48px','auto','auto']);
    move(-3,1);
    expect(frame(panel)).toEqual(['425px','49px','auto','auto']);
    move(-1000,1000);
    expect(frame(panel).slice(0,2)).toEqual(['5px','370px']);
    move(1000,-1000);
    expect(frame(panel)).toEqual(['435px','5px','auto','auto']);
    expect(panel.dataset.layout).toBe('floating');
    expect(panel.dataset.open).toBe('true');
    expect(parent.style.cssText).toBe(before);
  });

  it.each([
    ['left',-20,0,380,0],['right',20,0,380,0],['top',0,-25,0,250],['bottom',0,25,0,250],
    ['top left',-20,-25,380,250],['top right',20,-25,380,250],
    ['bottom left',-20,25,380,250],['bottom right',20,25,380,250],
  ] as const)('resizes from %s while keeping the opposite sides still',(edge,dx,dy,w,h)=>{
    render(<Harness/>);
    const {panel}=setup();
    move(-200,100);
    drag('Resize panel '+edge,dx,dy);
    expect(frame(panel)).toEqual([
      (228+Math.min(0,dx))+'px',(148+Math.min(0,dy))+'px',w?w+'px':'auto',h?h+'px':'auto',
    ]);
    expect(panel.dataset.open).toBe('true');
  });

  it('preserves size and position on Escape, reopen, and a fresh mount',()=>{
    const close=vi.fn();
    const view=render(<Harness close={close}/>);
    const {panel}=setup();
    move(-200,100);
    drag('Resize panel bottom right',30,40);
    const saved=frame(panel);
    const child=screen.getByText('Child 0');
    child.focus();
    fireEvent.keyDown(child,{key:'Escape'});
    expect(close).toHaveBeenCalledTimes(1);
    const tab=screen.getByRole('button',{name:'Open Chart'});
    expect(document.activeElement).toBe(tab);
    fireEvent.click(tab);
    expect(frame(panel)).toEqual(saved);
    view.unmount();
    render(<Harness/>);
    expect(frame(setup().panel)).toEqual(saved);
  });

  it('constrains a saved panel while the workspace shrinks and restores it when space returns',()=>{
    render(<Harness/>);
    const {panel,resize}=setup();
    move(-125,60);
    drag('Resize panel bottom right',35,75);
    const original=frame(panel);
    resize(245,100);
    expect(frame(panel)).toEqual(['5px','5px','235px','90px']);
    resize(800,600);
    expect(frame(panel)).toEqual(original);
  });

  it('honors saved widths, keeps workspaces independent and tolerates invalid geometry',()=>{
    localStorage.setItem('chart.width','440');
    localStorage.setItem('other.width.bounds','invalid');
    const view=render(<Harness/>);
    const {panel}=setup();
    expect(panel.style.width).toBe('440px');
    drag('Resize panel left',50,0);
    expect(panel.style.width).toBe('390px');
    view.rerender(<Harness storageKey="other.width"/>);
    expect(panel.style.width).toBe('auto');
    view.rerender(<Harness/>);
    expect(panel.style.width).toBe('390px');
  });

  it('supports keyboard movement, both resize axes and Escape with focus outside',()=>{
    render(<Harness/>);
    const {panel}=setup();
    const header=screen.getByLabelText('Move panel');
    fireEvent.keyDown(header,{key:'ArrowLeft',shiftKey:true});
    fireEvent.keyDown(header,{key:'ArrowDown'});
    fireEvent.keyDown(screen.getByLabelText('Resize panel left'),{key:'ArrowLeft'});
    fireEvent.keyDown(screen.getByLabelText('Resize panel bottom'),{key:'ArrowDown'});
    expect(frame(panel)).toEqual(['380px','64px','376px','241px']);
    fireEvent.keyDown(document,{key:'Escape'});
    expect(panel.dataset.open).toBe('false');
  });

  it('ignores portaled menu clicks and cancels interrupted pointer gestures',()=>{
    render(<Harness/>);
    const {panel}=setup();
    const h=screen.getByLabelText('Move panel');
    const before=frame(panel);
    pointer(h,'pointerdown');
    pointer(h,'pointercancel');
    pointer(h,'pointermove',100,20);
    expect(frame(panel)).toEqual(before);
    const option=document.createElement('button');
    option.setAttribute('role','option');
    document.body.append(option);
    fireEvent.click(option);
    option.remove();
    expect(panel.dataset.open).toBe('true');
    pointer(h,'pointerdown');
    fireEvent.click(screen.getByText('External collapse'));
    pointer(h,'pointermove',60,90);
    expect(panel.dataset.open).toBe('false');
    fireEvent.click(screen.getByRole('button',{name:'Open Chart'}));
    expect(frame(panel)).toEqual(before);
  });

  it('restores the last committed position and auto-sizing after interrupted movement or resizing',()=>{
    render(<Harness/>);
    const {panel}=setup();
    move(-80,20);
    const before=frame(panel),saved=localStorage.getItem('chart.width.bounds');
    const h=screen.getByLabelText('Move panel');
    pointer(h,'pointerdown',120,120);
    pointer(h,'pointermove',60,85);
    expect(frame(panel)).not.toEqual(before);
    pointer(h,'pointercancel',60,85);
    expect(frame(panel)).toEqual(before);
    const handle=screen.getByLabelText('Resize panel bottom left');
    pointer(handle,'pointerdown',120,120);
    pointer(handle,'pointermove',60,185);
    expect(frame(panel)).not.toEqual(before);
    pointer(handle,'lostpointercapture',60,185);
    expect(frame(panel)).toEqual(before);
    expect(localStorage.getItem('chart.width.bounds')).toBe(saved);
  });

  it('does not save a transient position when the pointer returns to its origin or Escape closes the panel',()=>{
    render(<Harness/>);
    const {panel}=setup();
    const before=frame(panel),h=screen.getByLabelText('Move panel');
    pointer(h,'pointerdown',120,120);
    pointer(h,'pointermove',60,140);
    pointer(h,'pointermove',120,120);
    expect(frame(panel)).toEqual(before);
    pointer(h,'pointerup',120,120);
    expect(localStorage.getItem('chart.width.bounds')).toBeNull();
    pointer(h,'pointerdown',120,120);
    pointer(h,'pointermove',60,140);
    fireEvent.keyDown(h,{key:'Escape'});
    fireEvent.click(screen.getByRole('button',{name:'Open Chart'}));
    expect(frame(panel)).toEqual(before);
  });

  it('retains body scroll on reopen and starts at the top when the subject changes',()=>{
    const view=render(<Harness/>);
    const {parent}=setup();
    const body=screen.getByText('Long content').parentElement!;
    body.scrollTop=180;
    fireEvent.click(parent);
    fireEvent.click(screen.getByRole('button',{name:'Open Chart'}));
    expect(body.scrollTop).toBe(180);
    view.rerender(<Harness title="Other"/>);
    expect(body.scrollTop).toBe(0);
  });
});
