// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies study selection, grouped and matrix filtering, playback and chart interactions without launching additional Quant work.
 */
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { act, cleanup, renderHook, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { applicationFetch } from '../../lib/applicationApi';
import { axisFrontier, bubbleRadius, QuantOptimization } from './QuantOptimization';
import { QuantSurface, accountPoints, elevationColor, performanceMesh, contourLines, terrainSections, surfaceAxes, surfaceFields } from './QuantSurface';
import {accountBatch,contribution,pickMark,researchTotals} from './QuantTrajectoryLayer';
import type {Accounts} from './useNativeTrials';
import type {Point} from './QuantResultsSheet';
import {periodRanks,useCandidates} from './QuantResultsSheet';
import { nativeRows, nativeCatalog } from './useNativeTrials';
import {submitWithReceipt} from './QuantStudyControls';

vi.mock('../../lib/applicationApi',()=>({applicationFetch:vi.fn()}));
afterEach(()=>{cleanup();vi.resetAllMocks();});

it('joins only the same receipt, steps on booking dates and carries held and flat balances to the cutoff',()=>{
  const days=['2026-01-05','2026-01-06','2026-01-07','2026-01-08','2026-01-09','2026-01-12'];
  const rows=['a','b','c'].map((id,i)=>({id,ticker:'IRDM',bot:i===2?'other':'channel',mode:'Original',timeframe:'1Day'}));
  const accounts:Accounts={
    a:[[days[1],100,1,0,0,0,100],[days[3],100,2,55,0,1,100],[days[4],100,4,31,24,2,160]],
    b:[[days[0],100,1,0,0,0,100],[days[2],100,2,-15,15,1,100]],c:[]};
  const project=(r:Point)=>({x:10*Number(r.profit_session),y:Number(r.cumulative_net),depth:0,u:Number(r.profit_session)/5,v:Number(r.cumulative_capital)/160,h:0,ink:0});
  const full=accountBatch(rows,accounts,days,0,5,project,new Map(),r=>r.id==='a'?2:0);
  expect(full.count).toBe(3);expect(full.sessions).toBe(18);
  expect(full.spans.every(p=>p.a.row.id===p.b.row.id&&p.a.y===p.previousEnd.y&&p.b.x===p.previousEnd.x)).toBe(true);
  const last=full.marks.filter(m=>m.row.profit_session===5);
  expect(last.map(m=>[m.row.id,m.row.cumulative_capital,m.row.cumulative_net])).toEqual([['a',160,31],['b',100,-15],['c',0,0]]);
  expect(full.marks.some(m=>m.row.cumulative_net===55)).toBe(true);
  expect(full.marks.filter(m=>m.row.id==='a').every(m=>m.emphasis===2)).toBe(true);
  const single=accountBatch([rows[0]],accounts,days,0,5,project,new Map(),()=>1);
  expect(pickMark(single,20,0)?.row).toMatchObject({id:'a',booked:days[2],holding:true,measured:false,cumulative_capital:100});
  expect(pickMark(single,30,55)?.row).toMatchObject({id:'a',booked:days[3],holding:false,cumulative_net:55});
  expect(pickMark(single,30,25)).toBeUndefined();
  const cut=accountBatch(rows,accounts,days,2,3,project,new Map(),()=>1);
  expect(cut.marks.filter(m=>m.row.id==='a').map(m=>[m.row.profit_session,m.row.cumulative_capital,m.row.cumulative_net])).toEqual([[2,100,0],[3,100,55]]);
  expect(cut.spans.every(s=>Number(s.b.row.profit_session)<=3)).toBe(true);
  const singleTotals=researchTotals([rows[0]],accounts,days);
  expect(contribution(singleTotals,5)).toMatchObject({id:'a',cumulative_net:31,cumulative_capital:160});
  expect(contribution(singleTotals,5).sum_count).toBeUndefined();
  const group=researchTotals([rows[1],rows[0],rows[1]],accounts,days);
  expect(group.count).toBe(2);
  expect(contribution(group,11)).toMatchObject({sum_count:2,sum_capital:260,sum_net:16});
  expect(group.net).toEqual(researchTotals([rows[0],rows[1]],accounts,days).net);
});

it('omits incomplete purchase evidence instead of inventing a zero-balance trajectory',()=>{
  const data:Accounts={missing:[['2026-01-06',10,1,0,0,0]]};
  const batch=accountBatch([{id:'missing',bot:'channel',mode:'Original'}],data,['2026-01-06'],0,0,
    ()=>({x:0,y:0,u:0,v:0,h:0,depth:0,ink:0}),new Map(),()=>1);
  expect(batch.count).toBe(0);
});

it('assigns signed colors around neutral and interpolates only inside occupied bins',()=>{
  const low=elevationColor(-100,100),high=elevationColor(100,100),zero=elevationColor(0,100);
  expect(low[0]).toBeGreaterThan(low[1]);
  expect(high[1]).toBeGreaterThan(high[0]);
  expect(elevationColor(-0,100)).toEqual(zero);
  expect(low[0]).toBeGreaterThan(elevationColor(-25,100)[0]);
  expect(high[1]).toBeGreaterThan(elevationColor(25,100)[1]);
  const samples=[0,1,6,7].map(i=>({row:{id:String(i),bot:'trend',mode:'test'},u:(i+.5)/8,v:.5,h:.25}));
  const mesh=performanceMesh(samples,(u,v,h)=>({x:u,y:v,depth:h}),8);
  expect(mesh.length).toBe(16);
  expect(mesh.every(t=>t.every(v=>v.x<=.25)||t.every(v=>v.x>=.75))).toBe(true);
  expect(accountPoints([{id:'a',bot:'trend',mode:'test'}],{a:[['2026-01-01',100,1,10,3,2,350]]},['2026-01-01'])[0])
    .toMatchObject({cumulative_capital:350,profit_session:0,cumulative_net:10});
});

it('replays independent receipts on the session clock without revealing later account balances or submitting work',async()=>{
  const calendar=['2026-01-05','2026-01-06','2026-01-07','2026-01-08'];
  const studies=['SPY','QQQ'].map((ticker,i)=>({id:'year'+i,status:'completed',definition:{
    ticker,first:'2025-12-15',last:'2026-12-11',timeframe:'1Day',name:'Swing',bot:'a',periodMode:'bot_only',budget:4,
    evolution:{generations:1,baseBots:['b','c','d']}},
    candidates:['a','b','c','d'].map((baseBot,j)=>({id:ticker+j,status:'completed',family:'original',phase:'training',
      genes:{baseBot},metrics:{pnl:600+j,gross_wins:30+j,gross_losses:10+i,peak_commitment:3000+j,
        purchase_history:[200,3200+j],
        realized_sessions:[{session:calendar[0],profit:-10-i,trades:1,capital:200},{session:calendar[3],profit:30+j,trades:1,capital:3000}],
        account_history:[[calendar[0],200,1,-10-i,10+i,1],[calendar[3],3000+j,3,20+j-i,10+i,2]]}}))}));
  const api=vi.mocked(applicationFetch);
  api.mockImplementation(async(_url,opts)=>{
    const body=JSON.parse(String(opts?.body));
    return new Response(JSON.stringify({studies:body.ticker?studies.filter(s=>s.definition.ticker===body.ticker):studies,
      botSessions:{SPY:calendar,QQQ:calendar}}));
  });
  render(<QuantOptimization parametric projectId="project" deckId="deck" cardId="quant"/>);
  const scrub=await screen.findByLabelText('Last trading session',{}, {timeout:10000});
  const dot=()=>Array.from(document.querySelectorAll('[data-configuration="SPY0"]')).sort((a,b)=>String(b.getAttribute('data-session')).localeCompare(String(a.getAttribute('data-session'))))[0];
  const values=()=>['x','y','z'].map(k=>dot().getAttribute('data-'+k));
  expect(values()).toEqual(['4','3200','20']);
  const captionX=(metric:string)=>Number(document.querySelector('[data-axis="'+metric+'"] text')?.getAttribute('x'));
  expect(captionX('profit_session')).toBeLessThan(captionX('cumulative_capital'));
  for(const metric of ['profit_session','cumulative_capital','cumulative_net']){
    const ticks=[...document.querySelectorAll('[data-axis="'+metric+'"] [data-tick]')];
    expect(ticks.length).toBeGreaterThan(2);
    if(metric==='profit_session')expect(ticks.every(t=>Number.isInteger(Number(t.getAttribute('data-tick'))))).toBe(true);
  }
  const calls=api.mock.calls.length;
  const domain=document.querySelector('.surface-scale')?.textContent;
  fireEvent.change(screen.getByLabelText('First trading session'),{target:{value:'3'}});
  expect(document.querySelectorAll('[data-configuration="SPY0"]')).toHaveLength(1);
  expect(values()).toEqual(['4','3200','20']);
  expect(document.querySelector('tr[data-receipt="SPY0"]')?.textContent).toContain('$30.00');
  fireEvent.change(screen.getByLabelText('First trading session'),{target:{value:'0'}});
  fireEvent.change(scrub,{target:{value:'2'}});
  expect(values()).toEqual(['1','200','-10']);
  expect(document.querySelector('.surface-scale')?.textContent).toBe(domain);
  expect(document.querySelector('[data-receipt="SPY0"]')?.textContent).not.toContain('$600');
  const toolbar=screen.getByRole('group',{name:'Analysis views'});
  expect([...toolbar.querySelectorAll('select,button')].map(e=>e.getAttribute('aria-label')||e.textContent))
    .toEqual(['Saved study','Landscape']);
  const preset=screen.getByLabelText('Landscape') as HTMLSelectElement;
  expect([...preset.options].map(o=>o.text)).toEqual(['Combined cumulative P&L','Cumulative P&L','Session P&L']);
  const axisTitle=(key:string)=>document.querySelector('[data-axis="'+key+'"]')?.getAttribute('aria-label');
  expect(axisTitle('cumulative_net')).toBe('Combined cumulative P&L ($)');
  const plot=document.querySelector('.surface-plot')!;
  fireEvent.keyDown(plot,{key:'ArrowRight'});
  const orientation=()=>plot.querySelector('.surface-grid path')?.getAttribute('d');
  const rotated=orientation();
  fireEvent.change(preset,{target:{value:'historical'}});
  expect([...document.querySelectorAll('[data-axis="ticker_axis"] [data-ticker]')].map(e=>e.getAttribute('data-ticker'))).toEqual(['QQQ','SPY']);
  expect(axisTitle('cumulative_net')).toBe('Individual cumulative P&L ($)');
  expect(document.querySelector('.surface-mappings option[value="bot_axis"]')).toBeNull();
  expect(document.querySelector('.surface-mappings [aria-label="Color by"] option[value="ticker_axis"]')).toBeNull();
  expect(document.querySelectorAll('.surface-dot')).toHaveLength(8);
  expect(dot().getAttribute('data-session')).toBe(calendar[0]);
  fireEvent.click(screen.getByRole('button',{name:'Full Year'}));
  expect(document.querySelectorAll('.surface-dot')).toHaveLength(16);
  expect(document.querySelector('[data-configuration="SPY0"][data-session="2026-01-08"]')?.getAttribute('data-z')).toBe('20');
  fireEvent.change(preset,{target:{value:'session'}});
  expect(axisTitle('session_net')).toBe('Session P&L ($)');
  expect(document.querySelector('.scale-name')?.textContent).toBe('Session P&L');
  expect(dot().getAttribute('data-z')).toBe('30');
  fireEvent.change(preset,{target:{value:'performance'}});
  expect(orientation()).toBe(rotated);
  expect(document.querySelector('.scale-name')?.textContent).toBe('Combined cumulative P&L');
  fireEvent.change(screen.getByLabelText('Color by'),{target:{value:'gross_wins'}});
  expect(document.querySelector('.scale-name')?.textContent).toBe('Gross profits');
  fireEvent.change(screen.getByLabelText('Color by'),{target:{value:'height'}});
  fireEvent.keyDown(plot,{key:'Home'});
  const count=()=>Number(document.querySelector('.trajectory-layer')?.getAttribute('data-trajectories'));
  const figure=()=>document.querySelector('.lab-surface')?.getAttribute('aria-label');
  expect(count()).toBe(8);
  expect(figure()).toContain('Combined research');
  const low=screen.getByLabelText('Minimum visible color value') as HTMLInputElement;
  const high=screen.getByLabelText('Maximum visible color value') as HTMLInputElement;
  const gradient=()=>document.querySelector('.legend-range i')!.getAttribute('style');
  const originalGradient=gradient();
  const before=dot().getAttribute('style');
  fireEvent.change(low,{target:{value:'0.2'}});
  fireEvent.change(high,{target:{value:'0.8'}});
  expect(low.value).toBe('0.2');
  expect(high.value).toBe('0.8');
  expect(gradient()).toBe(originalGradient);
  expect(dot().getAttribute('style')).toBe(before);
  expect(count()).toBe(8);
  const bounds=[low.ariaValueText,high.ariaValueText];
  fireEvent.change(preset,{target:{value:'session'}});
  expect([low.value,high.value]).toEqual(['0','1']);
  fireEvent.change(preset,{target:{value:'performance'}});
  expect([low.value,high.value]).toEqual(['0.2','0.8']);
  expect(count()).toBe(8);
  fireEvent.change(scrub,{target:{value:'2'}});
  expect([low.ariaValueText,high.ariaValueText]).toEqual(bounds);
  fireEvent.click(screen.getByRole('button',{name:'Full Year'}));
  fireEvent.keyDown(low,{key:'Escape'});
  expect([low.value,high.value]).toEqual(['0','1']);
  expect(document.querySelector('.lab-surface figcaption')?.textContent).not.toMatch(/Research aggregate|Adaptive|Cumulative realized/);
  expect(document.querySelector('.lab-analysis-tabs select')?.getAttribute('aria-label')).toBe('Saved study');
  const divider=screen.getByRole('separator',{name:'Resize chart and results'});
  const pullTo=(target:number)=>{
    const y=Number(divider.getAttribute('aria-valuenow'));
    for(const type of ['pointerdown','pointermove','pointerup']){
      const event=new MouseEvent(type,{bubbles:true,button:0,clientY:type==='pointerdown'?y:target});
      fireEvent(divider,Object.assign(event,{pointerId:1}));
    }
    expect(Number(divider.getAttribute('aria-valuenow'))).toBe(target);
  };
  const maxHeight=Number(divider.getAttribute('aria-valuemax'));
  pullTo(0);
  pullTo(Math.round(maxHeight/2));
  fireEvent.click(screen.getByLabelText('Chart settings'));
  expect(Number(divider.getAttribute('aria-valuenow'))).toBe(Math.round(maxHeight/2));
  fireEvent.keyDown(screen.getByLabelText('Parametric settings'),{key:'Escape'});
  pullTo(maxHeight);
  fireEvent.keyDown(divider,{key:'Enter'});
  const tab=(name:string)=>screen.getByRole('tab',{name});
  expect(screen.queryByText('Criteria')).toBeNull();
  expect(document.querySelector('.research-sheet input[type="date"]')).toBeNull();
  for(const label of ['Tickers','Bots','Backtests'])expect(tab(label).closest('.research-sheet')).toBeTruthy();
  expect(Number(divider.getAttribute('aria-valuenow'))).toBeGreaterThan(0);
  fireEvent.keyDown(divider,{key:'ArrowUp',ctrlKey:true});
  expect(divider.getAttribute('aria-valuenow')).toBe('0');
  expect(screen.getByRole('region',{name:'Scrollable results'}).closest('.lab-sheet-only')).toBeTruthy();
  expect(screen.queryByText('Choose multiple…')).toBeNull();
  const search=screen.getByLabelText('Search results');
  fireEvent.change(search,{target:{value:'SPY'}});
  expect(count()).toBe(8);
  expect(document.querySelectorAll('tr[data-receipt]')).toHaveLength(4);
  fireEvent.click(screen.getByText('Select all matching'));
  expect(count()).toBe(4);
  fireEvent.click(tab('Bots'));
  expect(screen.getByText('4 on graph')).toBeTruthy();
  expect((screen.getByLabelText('Select bot a') as HTMLInputElement).checked).toBe(true);
  fireEvent.click(screen.getByLabelText('Only a'));
  expect(figure()).toContain('Individual cumulative backtest for SPY');
  expect(count()).toBe(1);
  fireEvent.click(screen.getByLabelText('Select bot b'));
  expect(count()).toBe(2);
  fireEvent.click(tab('Tickers'));
  fireEvent.click(screen.getByLabelText('Select ticker QQQ'));
  expect(count()).toBe(4);
  fireEvent.click(tab('Backtests'));
  expect([...document.querySelectorAll('tr[data-receipt]')].map(r=>r.getAttribute('data-receipt')).sort())
    .toEqual(['QQQ0','QQQ1','SPY0','SPY1']);
  fireEvent.click(screen.getByLabelText('Select QQQ a QQQ0'));
  expect(count()).toBe(3);
  fireEvent.click(screen.getByText('Strategy'));
  expect(count()).toBe(3);
  fireEvent.click(tab('Bots'));
  expect((screen.getByLabelText('Select bot a') as HTMLInputElement).indeterminate).toBe(true);
  fireEvent.click(screen.getByLabelText('Select bot a'));
  expect(count()).toBe(4);
  fireEvent.click(tab('Tickers'));
  fireEvent.click(screen.getByLabelText('Only SPY'));
  expect(count()).toBe(2);
  fireEvent.click(screen.getByLabelText('Select ticker QQQ'));
  expect(count()).toBe(4);
  fireEvent.click(screen.getByLabelText('Expand QQQ'));
  expect(document.querySelectorAll('tr[data-receipt]')).toHaveLength(2);
  fireEvent.click(screen.getByLabelText('Select QQQ b QQQ1'));
  expect(count()).toBe(3);
  fireEvent.click(tab('Matrix'));
  const cell=screen.getByLabelText('Select QQQ b QQQ1');
  expect(cell.getAttribute('aria-pressed')).toBe('false');
  expect(cell.textContent).toContain('$20.00');
  fireEvent.click(cell);
  expect(count()).toBe(4);
  fireEvent.click(screen.getByLabelText('Select ticker SPY'));
  expect(count()).toBe(2);
  fireEvent.click(screen.getByLabelText('Select bot b'));
  expect(count()).toBe(1);
  expect(figure()).toContain('QQQ');
  fireEvent.change(screen.getByLabelText('Matrix metric'),{target:{value:'pnl'}});
  expect(screen.getByLabelText('Select QQQ a QQQ0').textContent).toContain('$600.00');
  fireEvent.click(tab('Bots'));
  fireEvent.click(screen.getByLabelText('Expand a'));
  expect(document.querySelectorAll('tr[data-receipt]')).toHaveLength(1);
  fireEvent.click(tab('Tickers'));
  fireEvent.click(screen.getByText('Deselect all'));
  expect(document.querySelector('.trajectory-layer')).toBeNull();
  expect(figure()).toBe('No backtests selected');
  fireEvent.click(screen.getByText('Select all'));
  expect(count()).toBe(8);
  expect(divider.getAttribute('aria-valuenow')).toBe('0');
  fireEvent.keyDown(divider,{key:'ArrowDown',ctrlKey:true});
  fireEvent.click(dot());
  expect(divider.getAttribute('aria-valuenow')).toBe(divider.getAttribute('aria-valuemax'));
  expect(document.querySelector('.receipt-tabs [aria-selected="true"]')?.textContent).toBe('Tickers');
  expect(count()).toBe(8);
  expect(api.mock.calls).toHaveLength(calls);
});

it('unmounts the prior plot and table in both directions when switching timeframes',async()=>{
  const studies=['1Day','5Min'].map((timeframe,i)=>({id:'scope'+i,status:'completed',
    definition:{timeframe,ticker:'SPY',name:timeframe,first:'2026-01-05',last:'2026-01-07',bot:'test',periodMode:'bot_only',budget:2},
    candidates:[1,2].map(n=>({id:timeframe+n,phase:'training',status:'completed',family:'original',
      metrics:{pnl:n,gross_losses:n*2,peak_commitment:n*10},genes:{baseBot:'test'+n}}))}));
  vi.mocked(applicationFetch).mockImplementation(async()=>new Response(JSON.stringify({studies})));
  render(<QuantOptimization parametric projectId="probe" deckId="deck" cardId="quant"/>);
  await waitFor(()=>expect(document.querySelector('[data-configuration="1Day1"]')).toBeTruthy(),{timeout:10000});
  for(const i of [1,0]){
    fireEvent.change(screen.getByLabelText('Saved study'),{target:{value:studies[i].id}});
    await waitFor(()=>expect(document.querySelector('[data-configuration="'+studies[i].definition.timeframe+'1"]')).toBeTruthy());
    expect(document.querySelectorAll('.lab-surface')).toHaveLength(1);
    expect(document.querySelectorAll('.surface-dot')).toHaveLength(2);
    expect(document.querySelectorAll('tr[data-receipt]')).toHaveLength(2);
  }
});

it('ranks net realized results within an inclusive period and excludes unobserved sessions',()=>{
  const rows=['a','b','c'].map((id,i)=>({id,bot:id,mode:'original',ticker:'ABC',pnl:10000*i}));
  const event=(session:string,profit:number)=>({session,profit,capital:100,trades:1});
  const ranked=periodRanks(rows,{a:[event('2026-01-01',1000),event('2026-01-02',-3),event('2026-01-03',2)],
    b:[event('2026-01-02',4)],c:[]},{from:'2026-01-02',to:'2026-01-03'});
  expect(ranked.map(r=>[r.period_net,r.profit_percentile])).toEqual([[-1,0],[4,100],[null,null]]);
});

it('uses the measured mean per ticker and leaves missing five-session groups empty',()=>{
  const points=[[0,0,-10],[0,2,50],[0,7,-3],[0,15,70],[1,3,120],[2,6,99]].map(([x,y,z],i)=>({
    id:String(i),mode:'Original',bot:'bot'+i,ticker_axis:x,profit_session:y,session_net:z}));
  expect(terrainSections(points,'session_net')).toEqual([{x:0,i:0,y0:1,z0:20,y1:7,z1:-3}]);
});

it('requires explicit opt-in to aggregate completed measurements and toggles it without moving a dot',()=>{
  const rows=['AB','XY'].map((ticker,i)=>({id:'t'+i,ticker,mode:'Original',bot:'b'+i,pnl:12}));
  const events=Array.from({length:9},(_,i)=>({session:'2026-01-0'+(i+1),capital:100,trades:1,profit:i-4}));
  const draw=(state:string)=><QuantSurface rows={rows} loadedRows={rows} timeline={{t0:events,t1:events}}
    executionStatus={state} live={state==='running'} expected={2} loaded={2} pending={false} fields={[]}
    metrics={['pnl']} label={k=>k} format={(_,v)=>String(v)} selected="" onSelect={()=>{}}/>;
  const {rerender}=render(draw('running'));
  expect(document.querySelector('.surface-terrain')).toBeNull();
  rerender(draw('completed'));
  expect(document.querySelector('.surface-terrain')).toBeNull();
  fireEvent.change(screen.getByLabelText('Axis Z'),{target:{value:'interpolated'}});
  expect(document.querySelector('.surface-terrain')).toBeTruthy();
  const coords=()=>Array.from(document.querySelectorAll('.surface-dot'),el=>el.getAttribute('style'));
  const before=coords();
  expect(before).toHaveLength(18);
  fireEvent.change(screen.getByLabelText('Axis Z'),{target:{value:'session_net'}});
  expect(document.querySelector('.surface-terrain')).toBeNull();
  expect(coords()).toEqual(before);
});

it('only contours complete, unique parameter cells from a single study and bot',()=>{
  const points=[0,1,2,3].map(i=>({u:i%2,v:Math.floor(i/2),h:i/3,row:{id:String(i),ticker:'SPY',bot:'a',
    studyId:'s',mode:'original',pnl:i-1.5,'param:entryLength':i%2,'param:exitLength':Math.floor(i/2)}}));
  const fields=['param:entryLength','param:exitLength','pnl'];
  expect(contourLines(points,fields,[0])).toHaveLength(1);
  expect(contourLines(points.slice(1),fields,[0])).toHaveLength(0);
  expect(contourLines([...points,points[1]],fields,[0])).toHaveLength(0);
  expect(contourLines(points,['bot','ticker','pnl'],[0])).toHaveLength(0);
  points[0].row.bot='b';
  expect(contourLines(points,fields,[0])).toHaveLength(0);
});

it('reconciles a lost submission response before any retry and keeps the original study ID',async()=>{
  const scope={projectId:'project',deckId:'deck',cardId:'quant'};
  const spec={name:'Swing',ticker:'SPY',bot:'turtle',first:'2026-01-05',last:'2026-01-30',budget:2,
    objectives:{pnl:'max'},limits:{},alternatives:{}};
  const pending=new Set<string>();
  const records:string[]=[];
  const api=vi.mocked(applicationFetch);
  api.mockImplementation(async(_url,opts)=>{
    const body=JSON.parse(String(opts?.body));
    records.push(body.action);
    if(body.action==='submit'){
      expect(body.studyId).toBe('request-a');
      throw new Error('Gateway timed out');
    }
    return new Response(JSON.stringify({studies:records.length===2?[]:[{id:'request-a',status:'running',definition:spec}]}));
  });
  await expect(submitWithReceipt(scope,'request-a',spec,pending)).rejects.toThrow('Gateway timed out');
  expect((await submitWithReceipt(scope,'request-a',spec,pending)).id).toBe('request-a');
  expect(records).toEqual(['submit','catalog','catalog']);
});

it('keeps context and valid axes when a background study appears and the active run receives more results',async()=>{
  const study={id:'watch',status:'running',definition:{name:'Observed',ticker:'SPY',bot:'a',
    periodMode:'bot_only',first:'2026-01-05',last:'2026-01-30',budget:4,timeframe:'5Min'}};
  const other={...study,id:'another',definition:{...study.definition,ticker:'QQQ',name:'Other study'}};
  const candidates=[1,2,3,4].map(i=>({id:'id-'+i,status:'completed',phase:'training',family:'original',
    metrics:{pnl:i,fees:5*i,peak_commitment:100*i,gross_losses:i>3?25:0},genes:{baseBot:'a',strategyCategory:'Scalping'}}));
  let refreshed=false;
  vi.mocked(applicationFetch).mockImplementation(async(_url,opts)=>{
    const body=JSON.parse(String(opts?.body));
    if(body.action==='catalog')return new Response(JSON.stringify({studies:refreshed?[other,{...study,status:'completed'}]:[study]}));
    return new Response(JSON.stringify({studies:[{...study,candidates:candidates.slice(0,refreshed?4:3)}]}));
  });
  render(<QuantOptimization parametric projectId="project" deckId="deck" cardId="quant"/>);
  await waitFor(()=>expect(document.querySelectorAll('.surface-dot')).toHaveLength(3),{timeout:10000});
  const field=(label:string)=>screen.getByLabelText(label,{exact:true}) as HTMLSelectElement;
  fireEvent.keyDown(screen.getByRole('separator',{name:'Resize chart and results'}),{key:'Enter'});
  fireEvent.click(screen.getByRole('tab',{name:'Bots'}));
  fireEvent.change(screen.getByLabelText('Search results'),{target:{value:'a'}});
  fireEvent.change(field('Axis Z'),{target:{value:'fees'}});
  const before=['Saved study','Search results','Axis X','Axis Y','Axis Z'].map(k=>field(k).value);
  expect(before[0]).toBe('watch');
  refreshed=true;
  await waitFor(()=>expect(document.querySelectorAll('.surface-dot')).toHaveLength(4),{timeout:10000});
  expect(['Saved study','Search results','Axis X','Axis Y','Axis Z'].map(k=>field(k).value)).toEqual(before);
  expect(screen.getByRole('tab',{name:'Bots'}).getAttribute('aria-selected')).toBe('true');
  expect(screen.getByText('4 on graph')).toBeTruthy();
  expect(document.querySelector('.surface-count')).toBeNull();
});

it('plots only completed bot trials and shares their identity with the spreadsheet and Optimizer',async()=>{
  const study={id:'study',status:'completed',definition:{name:'Native trial',ticker:'SPY',bot:'channel_20_10',
    periodMode:'bot_only',first:'2026-01-05',last:'2026-01-30'}};
  const candidates=[[1,10],[2,10],[1,20],[2,20]].map(([x,y],i)=>({
    id:'trial'+i,status:'completed',phase:'training',family:'original',metrics:{gross_wins:5,gross_losses:i,pnl:i+2,peak_commitment:i*10+50},
    genes:{baseBot:'channel_20_10',entryLength:x,exitLength:y},
  }));
  const api=vi.mocked(applicationFetch);
  api.mockImplementation(async(_url,options)=>{
    const body=JSON.parse(String(options?.body));
    return new Response(JSON.stringify(body.action==='catalog'?{studies:[study]}:
      body.action==='ticker_results'?{studies:[{...study,candidates}]}:{detail:null}));
  });
  const {rerender}=render(<QuantOptimization parametric projectId="project" deckId="deck" cardId="quant"/>);
  await screen.findByLabelText('Axis Z');
  await waitFor(()=>expect(document.querySelectorAll('.surface-plot [data-configuration]')).toHaveLength(4));
  expect(document.querySelectorAll('.surface-plot polygon')).toHaveLength(0);
  const axis=(id:string)=>screen.getByLabelText('Axis '+id) as HTMLSelectElement;
  expect([axis('X').value,axis('Y').value,axis('Z').value]).toEqual(['gross_losses','peak_commitment','pnl']);
  const coloring=screen.getByLabelText('Color by') as HTMLSelectElement;
  expect(coloring.value).toBe('height');
  expect([...coloring.options].map(o=>o.value)).toEqual(['height','pnl','gross_losses','peak_commitment','uniform']);
  for(const field of [axis('X'),axis('Y'),axis('Z'),coloring]){
    for(const key of ['bot','ticker','category','timeframe','profit_factor'])expect(field.querySelector('[value="'+key+'"]')).toBeNull();
  }
  fireEvent.change(axis('X'),{target:{value:'param:entryLength'}});
  fireEvent.change(axis('Y'),{target:{value:'param:exitLength'}});
  expect([axis('X').value,axis('Y').value,axis('Z').value]).toEqual(['param:entryLength','param:exitLength','pnl']);
  const first=document.querySelector('[data-configuration="trial0"]')!;
  expect(first.getAttribute('data-x')).toBe('1');
  expect(first.getAttribute('data-y')).toBe('10');
  expect(first.getAttribute('data-z')).toBe('2');
  expect(screen.queryAllByText(/profit factor/i)).toHaveLength(0);
  expect(axis('X').querySelector<HTMLOptionElement>('[value="trades"]')?.disabled).toBe(true);
  const calls=api.mock.calls.length;
  expect(axis('X').querySelector<HTMLOptionElement>('[value="param:exitLength"]')?.disabled).toBe(false);
  fireEvent.change(axis('X'),{target:{value:'param:exitLength'}});
  expect([axis('X').value,axis('Y').value,axis('Z').value]).toEqual(['param:exitLength','param:entryLength','pnl']);
  fireEvent.change(axis('Y'),{target:{value:'pnl'}});
  expect([axis('X').value,axis('Y').value,axis('Z').value]).toEqual(['param:exitLength','pnl','param:entryLength']);
  fireEvent.change(axis('Z'),{target:{value:'pnl'}});
  expect([axis('X').value,axis('Y').value,axis('Z').value]).toEqual(['param:exitLength','param:entryLength','pnl']);
  fireEvent.click(document.querySelector('[data-receipt="trial1"] td:first-child button')!);
  expect(document.querySelector('.surface-plot [data-highlight="trial1"]')).toBeTruthy();
  fireEvent.change(axis('Z'),{target:{value:'gross_losses'}});
  fireEvent.change(screen.getByLabelText('Color by'),{target:{value:'gross_losses'}});
  expect(first.getAttribute('data-z')).toBe('0');
  expect(first.getAttribute('data-color')).toBe('0');
  expect(first.isConnected).toBe(true);
  const settings=screen.getByLabelText('Chart settings');
  expect(screen.queryByRole('button',{name:'Inspector'})).toBeNull();
  fireEvent.click(settings);
  expect(screen.queryByLabelText('Chart settings')).toBeNull();
  expect(axis('Z').value).toBe('gross_losses');
  const inspector=screen.getByLabelText('Parametric settings');
  expect(inspector.getAttribute('data-open')).toBe('true');
  expect(inspector.querySelectorAll('select')).toHaveLength(4);
  expect(inspector.querySelector('input:not([type="color"]), .research-sheet, .surface-time, .surface-camera')).toBeNull();
  expect(inspector.querySelectorAll('input[type="color"]')).toHaveLength(2);
  expect(document.querySelector('.lab-surface select')).toBeNull();
  expect(screen.queryByLabelText('Cap outliers')).toBeNull();
  expect(screen.queryByLabelText('Landscape')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Single Cyan'}));
  expect(screen.getByRole('button',{name:'Single Cyan'}).getAttribute('aria-pressed')).toBe('true');
  fireEvent.click(screen.getByText('Reset mappings'));
  expect([axis('X').value,axis('Y').value,axis('Z').value]).toEqual(['gross_losses','peak_commitment','pnl']);
  expect(coloring.value).toBe('height');
  expect(screen.getByRole('button',{name:'Red / Ice Blue'}).getAttribute('aria-pressed')).toBe('true');
  expect(inspector.querySelectorAll('input[type="color"]')).toHaveLength(4);
  fireEvent.keyDown(screen.getByLabelText('Parametric settings'),{key:'Escape'});
  expect(screen.getByLabelText('Chart settings')).toBeTruthy();
  fireEvent.click(document.querySelector('.surface-plot [data-configuration="trial2"]')!);
  expect(document.querySelector('tr[aria-selected="true"]')?.getAttribute('data-receipt')).toBe('trial2');
  rerender(<QuantOptimization parametric={false} projectId="project" deckId="deck" cardId="quant"/>);
  await screen.findByRole('button',{name:'Results (2)'});
  expect(document.querySelector('[data-highlight="trial2"]')).toBeTruthy();
  expect(api.mock.calls).toHaveLength(calls);
  fireEvent.click(document.querySelector('[data-receipt="trial2"] td:nth-child(2) button')!);
  await waitFor(()=>expect(api.mock.calls.some(([,options])=>{
    const body=JSON.parse(String(options?.body));return body.solution==='trial2'&&body.studyId==='study';
  })).toBe(true));
});

it('keeps categorical comparisons distinct from variations within one bot',()=>{
  const rows=[1,2].map(i=>({id:'trial'+i,bot:'native',ticker:'SPY',mode:'original','param:entryLength':i,'param:exitLength':10}));
  expect(surfaceFields(rows,['param:entryLength','param:exitLength'])).toEqual(['param:entryLength']);
  expect(surfaceFields([rows[0],{...rows[1],bot:'other'}],['param:entryLength'])).toEqual([]);
});

it('retains valid overrides through filtering and replaces constants without duplicating axes',()=>{
  const rows=['a','b','a','b'].map((bot,i)=>({bot,id:String(i),ticker:i<2?'A':'B',mode:'original',category:'Swing',
    pnl:i-2,peak_commitment:90-i,gross_losses:i,fees:null}));
  const metrics=['pnl','peak_commitment','gross_losses','fees'];
  const resolve=(n:number,manual:string[])=>surfaceAxes(rows.slice(0,n),metrics,[],manual);
  expect(resolve(4,[]).axes).toEqual(['gross_losses','peak_commitment','pnl']);
  expect(resolve(2,['gross_losses','ticker','pnl']).axes).toEqual(['gross_losses','peak_commitment','pnl']);
  expect(resolve(2,['gross_losses','gross_losses','pnl']).axes).toEqual(['gross_losses','peak_commitment','pnl']);
  expect(resolve(1,[]).axes).toEqual(['','','']);
  expect(resolve(4,[]).available).not.toContain('fees');
  expect(resolve(4,[]).available).not.toContain('category');
  const sparse=surfaceAxes([{...rows[0],gross_losses:null},...rows.slice(1)],metrics,[],['gross_losses']);
  expect(sparse.plotted.map(r=>r.id)).toEqual(['1','2','3']);
});

it('keeps legacy research and missing measurements intact',()=>{
  const study={id:'s',status:'completed',definition:{ticker:'SPY',bot:'a',first:'2026-01-01',last:'2026-01-31',budget:3,
    name:'SPY native study',periodMode:'bot_only',timeframe:'1Day'}};
  const bundle=nativeCatalog([study])[0];
  expect(bundle.name).toBe('SPY Baseline study');
  const [a,b]=nativeRows([{...study,candidates:[
    {id:'1',status:'completed',metrics:{gross_wins:12,gross_losses:0}},
    {id:'2',status:'completed',metrics:{gross_wins:12,gross_losses:3,pnl:-5}},
    {id:'3',status:'pending'}]}],bundle);
  expect(a.profit_factor).toBeNull();
  expect(a.pnl).toBeUndefined();
  expect(b.profit_factor).toBe(4);
  expect(b.pnl).toBe(-5);
});

it('projects fixed and searched parameters into native rows without double prefixes',()=>{
  const study={id:'s',status:'completed',definition:{ticker:'SPY',bot:'swing_trend_vwap',first:'2026-01-01',
    last:'2026-01-31',budget:3,name:'SPY parameter study',periodMode:'bot_only',timeframe:'1Day'}};
  const bundle=nativeCatalog([study])[0];
  const [row]=nativeRows([{...study,candidates:[{
    id:'1',status:'completed',genes:{baseBot:'swing_trend_vwap','param:emaFast':8},
    parameters:{emaFast:8,emaSlow:30},metrics:{pnl:12},
  }]}],bundle);
  expect(row['param:emaFast']).toBe(8);
  expect(row['param:emaSlow']).toBe(30);
  expect(row['param:param:emaFast']).toBeUndefined();
});

it('animates only newly completed receipts, retains signed dollar values and handles 2D and individual cases',()=>{
  const first={id:'first',ticker:'FSLR',bot:'a',mode:'original',pnl:-1200,gross_losses:1200};
  const second={...first,id:'second',bot:'b',pnl:2500,gross_losses:100};
  const third={...first,id:'third',bot:'c',pnl:600,gross_losses:50};
  const draw=(loadedRows:typeof first[],live:boolean,rows=loadedRows)=><QuantSurface rows={rows} loadedRows={loadedRows}
    live={live} pending={false} fields={[]} metrics={['pnl','gross_losses']} expected={3} loaded={loadedRows.length}
    label={k=>k} format={(_,n)=>String(n)} onSelect={()=>{}} selected=""/>;
  const {rerender}=render(draw([first,second],true));
  expect(document.querySelectorAll('.surface-arrival')).toHaveLength(0);
  expect(document.querySelectorAll('.surface-axis')).toHaveLength(2);
  expect(document.querySelector('[data-zero]')).toBeTruthy();
  expect(document.querySelector('[data-configuration="first"]')?.getAttribute('data-z')).toBe('-1200');
  rerender(draw([first,second,third],false));
  expect(document.querySelector('.surface-arrival[data-configuration]')?.getAttribute('data-configuration')).toBe('third');
  rerender(draw([first,second,third],false,[first]));
  expect(screen.getByText('Backtest details')).toBeTruthy();
  expect(document.querySelectorAll('.surface-dot')).toHaveLength(0);
});

it('uses the visible color scale while keeping exact raw values and preserving missing readings and a uniform color',()=>{
  const rows=[-80,-30,0,10,10,40,9300].map((pnl,i)=>({id:'r'+i,ticker:'SPY',bot:'b'+i,mode:'original',
    pnl,gross_losses:i,peak_commitment:100*i,fees:i===1?null:10*i,trades:i}));
  const draw=(measured:boolean)=><QuantSurface accounts={measured?{}:undefined} rows={rows} loadedRows={rows} live={false} pending={false} fields={[]}
    metrics={['pnl','gross_losses','peak_commitment','fees']} expected={7} loaded={7}
    label={k=>k} format={(_,n)=>'$'+n} onSelect={()=>{}} selected=""/>;
  const {rerender}=render(draw(false));
  const colors=()=>Array.from(document.querySelectorAll('[data-configuration]'),e=>e.getAttribute('fill'));
  const by=screen.getByLabelText('Color by');
  const start=colors();
  expect(document.querySelector('.surface-scale')?.textContent).toContain('$70');
  expect(document.querySelector('[data-configuration=r6]')?.getAttribute('data-z')).toBe('9300');
  expect(document.querySelector('[data-configuration=r3]')?.getAttribute('fill')).toBe(document.querySelector('[data-configuration=r4]')?.getAttribute('fill'));
  expect(screen.queryByLabelText('Cap outliers')).toBeNull();
  rerender(draw(true));
  expect(colors()).not.toEqual(start);
  expect(document.querySelector('.surface-scale')?.textContent).toContain('$9300');
  expect(document.querySelector('[data-configuration=r6]')?.getAttribute('data-z')).toBe('9300');
  fireEvent.change(by,{target:{value:'fees'}});
  expect(document.querySelector('[data-configuration=r1]')?.getAttribute('fill')).toBe('none');
  expect(document.querySelector('[data-configuration=r1]')?.hasAttribute('data-color')).toBe(false);
  fireEvent.change(by,{target:{value:'uniform'}});
  expect(new Set(colors()).size).toBe(1);
  expect(document.querySelector('.surface-scale')).toBeNull();
});

it('keeps real exposure and exact numeric coordinates across multiple ranges and a persistent shortlist',async()=>{
  localStorage.clear();
  const study={id:'time',status:'completed',definition:{name:'Annual',ticker:'SPY',bot:'a',
    periodMode:'bot_only',first:'2025-12-15',last:'2026-12-11',budget:5,timeframe:'1Day'}};
  const candidates=[0,1,2,3,4].map(i=>({id:'b'+i,phase:'training',family:'original',status:'completed',
    genes:{baseBot:'bot'+i},metrics:{pnl:25*i,peak_commitment:100*i,invested_days:i===1?null:2*i,
      drawdown:i/100,gross_losses:i+1,peak_efficiency:i?0.25:null}}));
  const api=vi.mocked(applicationFetch);
  api.mockImplementation(async(_url,opts)=>{
    const body=JSON.parse(String(opts?.body));
    expect(['catalog','ticker_results']).toContain(body.action);
    return new Response(JSON.stringify({studies:[{...study,candidates}]}));
  });
  const studyView=<QuantOptimization parametric projectId="project" deckId="deck" cardId="quant"/>;
  const {unmount}=render(studyView);
  const point=()=>document.querySelector('[data-configuration=b3]')!;
  await waitFor(()=>expect(point()).toBeTruthy(),{timeout:10000});
  expect(['x','y','z'].map(k=>point().getAttribute('data-'+k))).toEqual(['300','6','75']);
  expect(document.querySelectorAll('tr[data-receipt]')).toHaveLength(5);
  expect(document.querySelectorAll('.surface-dot')).toHaveLength(4);
  const initial=point().closest('.surface-dot')?.getAttribute('style');
  fireEvent.click(screen.getByLabelText('Chart settings'));
  const beforeRamp=document.querySelector('.legend-range i')?.getAttribute('style');
  fireEvent.click(screen.getByRole('button',{name:'Purple / Cyan'}));
  fireEvent.change(screen.getByLabelText('Maximum profit'),{target:{value:'#e3da42'}});
  const afterRamp=document.querySelector('.legend-range i')?.getAttribute('style');
  expect(afterRamp).not.toBe(beforeRamp);
  expect(screen.getByRole('button',{name:'Custom'}).getAttribute('aria-pressed')).toBe('true');
  expect(['x','y','z'].map(k=>point().getAttribute('data-'+k))).toEqual(['300','6','75']);
  fireEvent.keyDown(screen.getByLabelText('Parametric settings'),{key:'Escape'});
  fireEvent.keyDown(screen.getByRole('separator',{name:'Resize chart and results'}),{key:'Enter'});
  fireEvent.click(screen.getByLabelText('Filter Net P&L ($)'));
  fireEvent.change(screen.getByLabelText('Net P&L ($) min'),{target:{value:'50'}});
  fireEvent.click(screen.getByLabelText('Filter Maximum drawdown (%)'));
  fireEvent.change(screen.getByLabelText('Maximum drawdown (%) max'),{target:{value:'3'}});
  fireEvent.keyDown(screen.getByLabelText('Maximum drawdown (%) max'),{key:'Escape'});
  expect(screen.getByText('Clear filters (2)')).toBeTruthy();
  expect(document.querySelectorAll('tr[data-receipt]')).toHaveLength(2);
  expect(point().closest('.surface-dot')?.getAttribute('style')).toBe(initial);
  fireEvent.click(screen.getByText('Select all matching'));
  fireEvent.click(screen.getByLabelText('Select SPY bot2 b2'));
  fireEvent.click(screen.getByText('Save selection'));
  expect(api.mock.calls).toHaveLength(2);
  unmount();
  const {rerender}=render(studyView);
  await waitFor(()=>expect(point()).toBeTruthy(),{timeout:10000});
  fireEvent.click(screen.getByLabelText('Chart settings'));
  fireEvent.keyDown(screen.getByLabelText('Parametric settings'),{key:'Escape'});
  fireEvent.keyDown(screen.getByRole('separator',{name:'Resize chart and results'}),{key:'Enter'});
  fireEvent.click(screen.getByText('1 on graph'));
  expect(document.querySelectorAll('tr[data-receipt]')).toHaveLength(1);
  expect(document.querySelector('tr[data-receipt=b3]')).toBeTruthy();
  const requests=api.mock.calls.length;
  rerender(<QuantOptimization parametric={false} projectId="project" deckId="deck" cardId="quant"/>);
  await screen.findByRole('button',{name:'Results (1)'});
  expect(document.querySelector('tr[data-receipt=b3]')).toBeTruthy();
  expect(Array.from((screen.getByLabelText('Bot') as HTMLSelectElement).options).map(o=>o.value))
    .toEqual(['','bot3/long']);
  expect(api.mock.calls).toHaveLength(requests);
  rerender(studyView);
  fireEvent.click(screen.getByText('Deselect all'));
  fireEvent.click(screen.getByText('Select all'));
  fireEvent.click(screen.getByLabelText('Chart settings'));
  expect((screen.getByLabelText('Maximum profit') as HTMLInputElement).value).toBe('#e3da42');
  expect(document.querySelector('.legend-range i')?.getAttribute('style')).toBe(afterRamp);
  localStorage.clear();
});

it('plots dated swing profits and losses once per receipt-session without substituting annual totals',()=>{
  const rows=[{id:'a',ticker:'ASTS',bot:'trend',pnl:44,mode:'Original'},{id:'b',ticker:'SPY',bot:'test',pnl:100,mode:'Original'}];
  const timeline={a:[{session:'2026-01-06',profit:-10,capital:300,trades:1},{session:'2026-01-07',profit:54,capital:300,trades:2}],
    b:[{session:'2026-01-06',profit:100,capital:400,trades:1}]};
  const select=vi.fn();
  render(<QuantSurface timeline={timeline} period={['2026-01-05','2026-01-07']} rows={rows} loadedRows={rows} live={false}
    pending={false} fields={[]} metrics={['pnl']} expected={2} loaded={2} label={k=>k} format={(_,v)=>String(v)} onSelect={select} selected=""/>);
  expect([...document.querySelectorAll('.surface-mappings select')].slice(0,4).map(el=>(el as HTMLSelectElement).value)).toEqual(['ticker_axis','profit_session','session_net','height']);
  const dates=[...document.querySelectorAll('[data-configuration=a]')];
  expect(dates.map(el=>el.getAttribute('data-z')).sort()).toEqual(['-10','54']);
  expect(new Set(dates.map(el=>el.getAttribute('data-y'))).size).toBe(2);
  fireEvent.click(dates[1]);expect(select).toHaveBeenCalledWith('a');
  expect(document.querySelector('.surface-count')).toBeNull();
});

it('changes chart dimensions locally and requests the chosen simulation from the scoped study',async()=>{
  const api=vi.mocked(applicationFetch);
  api.mockImplementation(async(_url,options)=>new Response(JSON.stringify(JSON.parse(String(options?.body)).action==='catalog'?{
    studies:[],domains:{},markets:['SPY'],bots:['turtle'],sessions:['2025-12-01'],metrics:{pnl:'Net profit'},objectives:{pnl:'max'},
  }:{
    period:['2025-12-01','2026-11-30'],markets:['SPY'],bots:['turtle/long'],parameters:['pyramid'],
    metrics:{pnl:'Net profit',dollar_drawdown:'Max drawdown ($)',mean_trade:'Average trade P&L ($)',trades:'Closed trades',drawdown:'Drawdown',capital_return:'Efficiency',exposure:'Exposure',peak_commitment:'Principal'},
    configurations:{base:{pyramid:'strategy'}},
    rows:[{id:'selected-id',bot:'turtle/long',mode:'base',pnl:2,dollar_drawdown:5,mean_trade:1,trades:2,drawdown:.1,capital_return:.01,exposure:500,peak_commitment:500}],
    frontier:['selected-id'],generations:[],detail:null,
  })));
  render(<QuantOptimization projectId="project" deckId="deck" cardId="quant"/>);
  await screen.findByRole('button',{name:'Results (1)'});
  expect(screen.getByRole('table',{name:'Configurations'}).closest('.lab-compact')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Show settings'}));
  expect(screen.getByRole('button',{name:'X'}).closest('.lab-legends')).toBeTruthy();
  expect(screen.getByRole('button',{name:'Y'}).closest('.lab-legends')).toBeTruthy();
  expect(document.querySelector('figure polyline,figure g[role=button] text')).toBeNull();
  const before=api.mock.calls.length;
  for(const field of ['X','Y','Color','Area']){
    const control=screen.getByRole('button',{name:field});
    fireEvent.click(control);
    const menu=screen.getByRole('group',{name:field+' metrics'});
    const keys=Array.from(menu.querySelectorAll('button'),b=>b.getAttribute('data-metric'));
    expect(keys.length).toBeLessThanOrEqual(5);
    expect(keys).toContain('dollar_drawdown');
    expect(keys).toContain('drawdown');
    expect(Math.abs(keys.indexOf('drawdown')-keys.indexOf('dollar_drawdown'))).toBe(1);
    expect(menu.querySelector('select option[value="mean_trade"]')).toBeTruthy();
    fireEvent.keyDown(control,{key:'Escape'});
    expect(screen.queryByRole('group',{name:field+' metrics'})).toBeNull();
  }
  fireEvent.click(screen.getByRole('button',{name:'Y'}));
  fireEvent.change(screen.getByRole('combobox',{name:'More Y metrics'}),{target:{value:'mean_trade'}});
  expect(screen.getByRole('button',{name:'Y'}).getAttribute('data-metric')).toBe('mean_trade');
  fireEvent.click(screen.getByRole('button',{name:'Change X axis metric'}));
  fireEvent.click(screen.getByRole('group',{name:'X metrics'}).querySelector('button[data-metric="dollar_drawdown"]')!);
  expect(screen.getByRole('button',{name:'X'}).getAttribute('data-metric')).toBe('dollar_drawdown');
  expect(api.mock.calls).toHaveLength(before);
  fireEvent.click(screen.getByRole('button',{name:'Area'}));
  fireEvent.click(screen.getByRole('group',{name:'Area metrics'}).querySelector('button[data-metric="exposure"]')!);
  expect(api.mock.calls).toHaveLength(before);
  fireEvent.click(screen.getByRole('button',{name:'Color'}));
  fireEvent.click(screen.getByRole('group',{name:'Color metrics'}).querySelector('button[data-metric="mode"]')!);
  expect(screen.getByText('Count policy color legend · 1')).toBeTruthy();
  expect(api.mock.calls).toHaveLength(before);
  fireEvent.change(screen.getByLabelText('Inspect solution'),{target:{value:'selected-id'}});
  await waitFor(()=>expect(api.mock.calls.length).toBeGreaterThan(before));
  expect(JSON.parse(String(api.mock.calls.at(-1)?.[1]?.body))).toMatchObject({
    projectId:'project',deckId:'deck',cardId:'quant',solution:'selected-id',
    annualProfile:'profit16',population:'profitable',objectives:{pnl:'max',peak_commitment:'min'},
  });
});

it('compares the displayed axes using unrounded values and keeps exact equivalents',()=>{
  const points=[
    ['same-x-loss',1,-8],['lower-risk',1,-4],['equivalent',1,-4],
    ['same-y',2,-4],['trade-off',3,7],['worse',4,6],['missing',0,null],
    ['strict-unrounded',3,7.00001],
  ].map(([id,x,y])=>({id:String(id),x:Number(x),y:y==null?null:Number(y),bot:'b',mode:'m'}));
  expect([...axisFrontier(points,'x','y','min','max')]).toEqual(['lower-risk','equivalent','strict-unrounded']);
});

it('identifies each overlapping dot, opens its saved receipt and expands the same results sheet',async()=>{
  const api=vi.mocked(applicationFetch);
  const rows=['Cross','Channel'].map(bot=>({id:bot,bot,ticker:'RKLB',mode:'Original',pnl:370,
    peak_commitment:12000,drawdown:.04,dollar_drawdown:100,trades:3,mean_trade:123}));
  api.mockImplementation(async(_url,options)=>{
    const body=JSON.parse(String(options?.body));
    const row=rows.find(r=>r.id===body.solution);
    return new Response(JSON.stringify(body.action==='catalog'?{studies:[],domains:{},bots:[],markets:['RKLB'],sessions:[],metrics:{},objectives:{}}:
      {period:['2025-12-15','2026-12-11'],markets:['RKLB'],bots:[],parameters:[],configurations:{},generations:[],rows,
       metrics:{pnl:'Net P&L',drawdown:'Max drawdown'},frontier:rows.map(r=>r.id),
       detail:row?{simulation:row,referenceModels:{},strategy:{},configuration:{},months:[],fills:[],validation:'Historical only'}:null}));
  });
  render(<QuantOptimization projectId="project" deckId="deck" cardId="quant"/>);
  await screen.findByRole('button',{name:'Results (2)'});
  const table=screen.getByRole('table',{name:'Configurations'});
  const count=api.mock.calls.length;
  const dot=document.querySelector('circle[data-configuration="Channel"]')!;
  fireEvent.mouseOver(dot);
  const tip=screen.getByRole('tooltip').textContent;
  expect(tip).toContain('RKLB · Channel');
  expect(tip).toContain('2 configurations');
  expect(tip).toContain('Drawdown');
  expect(api.mock.calls).toHaveLength(count);
  fireEvent.click(dot);
  await screen.findByRole('button',{name:'Export solution'});
  expect(screen.getByRole('heading',{name:'RKLB · Channel · Original'})).toBeTruthy();
  expect(JSON.parse(String(api.mock.calls.at(-1)?.[1]?.body)).solution).toBe('Channel');
  fireEvent.change(screen.getByLabelText(/2 configurations at this point/),{target:{value:'Cross'}});
  await screen.findByRole('button',{name:'Export solution'});
  expect(screen.getByRole('heading',{name:'RKLB · Cross · Original'})).toBeTruthy();
  fireEvent.keyDown(document,{key:'Escape'});
  expect(screen.queryByRole('button',{name:'Export solution'})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Show settings'}));
  expect(table.closest('.lab-compact')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Hide settings'}));
  expect(table.closest('.lab-compact')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Expand table'}));
  expect(table.closest('.lab-sheet-only')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Restore chart'}));
  expect(table.closest('.lab-sheet-only')).toBeNull();
  expect(screen.getByRole('table',{name:'Configurations'})).toBe(table);
  expect(table.querySelector('tr[aria-selected=true]')?.getAttribute('data-receipt')).toBe('Cross');
});

it('keeps the spreadsheet beneath all charts and pins clicked records or distribution groups',async()=>{
  const make=(id:string,pnl:number,mode:string)=>({id,bot:id+'/long',ticker:'SPY',mode,pnl,peak_commitment:100*pnl,drawdown:.1,peak_efficiency:.01,trades:2});
  const rows=[make('alpha',30,'a'),make('beta',20,'b'),make('gamma',10,'b')];
  vi.mocked(applicationFetch).mockImplementation(async(_url,options)=>{
    const body=JSON.parse(String(options?.body));
    return new Response(JSON.stringify(body.action==='catalog'?{studies:[],domains:{},bots:['alpha'],markets:['SPY'],sessions:['2025-12-01'],metrics:{},objectives:{}}:
      {rows,period:['2025-12-01','2026-11-30'],markets:['SPY'],bots:rows.map(r=>r.bot),parameters:['pyramid'],
       metrics:{pnl:'Net P&L',peak_commitment:'Capital',drawdown:'Drawdown',peak_efficiency:'Efficiency'},
       configurations:{a:{pyramid:'strategy'},b:{pyramid:'raw'}},generations:[],frontier:[],detail:null}));
  });
  render(<QuantOptimization projectId="project" deckId="deck" cardId="quant"/>);
  await screen.findByRole('button',{name:'Results (3)'});
  const first=()=>document.querySelector('.lab-results tbody tr')?.getAttribute('data-receipt');
  const table=screen.getByRole('table',{name:'Configurations'});
  const show=screen.getByLabelText('Show');
  fireEvent.change(show,{target:{value:'pareto'}});
  expect(table.querySelectorAll('tbody tr')).toHaveLength(1);
  expect(first()).toBe('alpha');
  expect(document.querySelectorAll('circle[data-configuration]')).toHaveLength(1);
  fireEvent.change(show,{target:{value:'profitable'}});
  expect(table.querySelectorAll('tbody tr')).toHaveLength(3);
  const split=screen.getByRole('separator',{name:'Resize chart and results'});
  const height=Number(split.getAttribute('aria-valuenow'));
  fireEvent.keyDown(split,{key:'ArrowDown'});
  expect(Number(split.getAttribute('aria-valuenow'))).toBe(height+16);
  fireEvent.keyDown(split,{key:'Home'});
  expect(Number(split.getAttribute('aria-valuenow'))).toBe(height);
  fireEvent.keyDown(split,{key:'ArrowUp',ctrlKey:true});
  expect(split.getAttribute('aria-valuenow')).toBe('0');
  expect(table.closest('.lab-sheet-only')).toBeTruthy();
  fireEvent.keyDown(split,{key:'ArrowDown',ctrlKey:true});
  expect(split.getAttribute('aria-valuenow')).toBe(split.getAttribute('aria-valuemax'));
  expect(table.closest('.lab-chart-only')).toBeTruthy();
  fireEvent.keyDown(split,{key:'Enter'});
  expect(Number(split.getAttribute('aria-valuenow'))).toBe(height);
  const edge=screen.getByRole('separator',{name:'Resize Strategy'});
  const width=Number(edge.getAttribute('aria-valuenow'));
  fireEvent.keyDown(edge,{key:'ArrowRight'});
  expect(Number(edge.getAttribute('aria-valuenow'))).toBe(width+10);
  fireEvent.doubleClick(edge);
  expect(Number(edge.getAttribute('aria-valuenow'))).toBe(width);
  expect(table.querySelectorAll('[data-tone=profit]')).toHaveLength(3);
  expect(table.querySelector('[data-receipt=gamma] [data-tone=profit]')?.getAttribute('style')).toMatch(/33\.3/);
  expect(table.querySelectorAll('[data-tone=risk]')).toHaveLength(3);
  fireEvent.click(screen.getByRole('button',{name:'Net P&L ($)'}));
  expect(first()).toBe('gamma');
  fireEvent.click(screen.getByRole('button',{name:'Net P&L ($)'}));
  expect(first()).toBe('alpha');
  fireEvent.click(document.querySelector('circle[data-configuration=gamma]')!);
  expect(first()).toBe('gamma');
  fireEvent.click(screen.getByRole('button',{name:'Net P&L ($)'}));
  fireEvent.click(screen.getByRole('button',{name:'Net P&L ($)'}));
  expect(first()).toBe('alpha');
  expect(table.querySelector('tr[aria-selected=true]')?.getAttribute('data-receipt')).toBe('gamma');
  for(const label of ['Ticker','Strategy','Configuration']){
    const header=screen.getByRole('button',{name:label});
    fireEvent.click(header);
    expect(header.closest('th')?.getAttribute('aria-sort')).toBe('ascending');
    fireEvent.click(header);
    expect(header.closest('th')?.getAttribute('aria-sort')).toBe('descending');
    if(label==='Strategy')expect(first()).toBe('gamma');
  }
  fireEvent.click(screen.getByRole('button',{name:'Net P&L ($)'}));
  fireEvent.click(screen.getByRole('button',{name:'Parallel coordinates'}));
  expect(screen.getByRole('table',{name:'Configurations'})).toBe(table);
  fireEvent.click(document.querySelector('polyline[data-configuration=beta]')!);
  expect(first()).toBe('beta');
  fireEvent.click(screen.getByRole('button',{name:'Parameter distributions'}));
  fireEvent.click(document.querySelector('.lab-bin[data-bin=raw]')!);
  expect(Array.from(table.querySelectorAll('tbody tr'),r=>r.getAttribute('data-receipt'))).toEqual(['beta','gamma','alpha']);
  expect(table.querySelectorAll('tr[aria-selected=true]')).toHaveLength(2);
});

it('uses proportional positive bubble areas and leaves nonpositive sizes to markers',()=>{
  const full=bubbleRadius(16,16)!;
  expect(bubbleRadius(4,16)!**2/full**2).toBe(.25);
  expect(bubbleRadius(0,16)).toBeNull();
  expect(bubbleRadius(-1,16)).toBeNull();
  expect(bubbleRadius(null,16)).toBeNull();
});

it('switches the saved demo between USO, SPY and GLD and resets the bot filter without submitting any work',async()=>{
  const api=vi.mocked(applicationFetch);
  const markets=['USO','SPY','GLD'];
  const ids=Object.fromEntries(markets.map(t=>[t,t+'-demo']));
  const studies=markets.map(t=>({id:ids[t],name:t+' demo',archivedDemo:true,status:'completed',
    definition:{name:t+' demo',ticker:t,bot:'aroon_trend',first:'2025-12-01',last:'2026-11-30',
      alternatives:{},objectives:{pnl:'max',drawdown:'min'},limits:{},budget:2,countProfile:'profit16'}}));
  api.mockImplementation(async(_url,options)=>{
    const body=JSON.parse(String(options?.body));
    if(body.action==='catalog')return new Response(JSON.stringify({studies,domains:{},markets,bots:['aroon_trend'],
      sessions:['2025-12-01','2026-11-30'],metrics:{pnl:'P&L'},objectives:{pnl:'max',drawdown:'min'}}));
    return new Response(JSON.stringify({period:['2025-12-01','2026-11-30'],markets,bots:['aroon_trend/long'],
      marketStudies:ids,parameters:[],configurations:{},metrics:{pnl:'P&L',drawdown:'Drawdown',peak_commitment:'Principal'},
      rows:[],eligibleIds:[],frontier:[],detail:null,generations:[],archivedDemo:!!body.studyId}));
  });
  render(<QuantOptimization projectId="project" deckId="deck" cardId="quant"/>);
  fireEvent.change(await screen.findByLabelText('Study',{exact:true}),{target:{value:ids.USO}});
  for(const ticker of markets){
    if(ticker!=='USO') fireEvent.change(await screen.findByLabelText('Market',{exact:true}),{target:{value:ticker}});
    await waitFor(()=>expect(api.mock.calls.some(([,options])=>{
      const body=JSON.parse(String(options?.body));
      return body.studyId===ids[ticker]&&body.ticker===ticker&&body.bot==='';
    })).toBe(true));
  }
  expect(api.mock.calls.some(([,options])=>JSON.parse(String(options?.body)).action==='submit')).toBe(false);
});

it('preserves independent facets, sparse combinations, saved exceptions and incoming results',()=>{
  const r=(id:string,ticker:string,bot:string)=>({id,ticker,bot,mode:'test'});
  const rows=[r('s1','SPY','a'),r('s2','SPY','a'),r('s3','SPY','b'),r('g1','GLD','a'),r('q1','QQQ','c')];
  const scope='faceted';
  const key=scope+'-candidates';
  const open=()=>renderHook((inputs:Point[])=>useCandidates(scope,inputs,new Set()),{initialProps:rows});
  const first=open();
  const pick=()=>first.result.current;
  const ids=()=>pick().included.map(row=>row.id);
  act(()=>pick().isolate('ticker',['SPY']));
  act(()=>pick().isolate('bot',['a']));
  expect(ids()).toEqual(['s1','s2']);
  act(()=>pick().update(['s2'],false));
  act(()=>pick().isolate('ticker',['GLD']));
  expect(ids()).toEqual(['g1']);
  act(()=>pick().isolate('ticker',['SPY']));
  expect(ids()).toEqual(['s1']);
  act(()=>pick().isolate('bot',['c']));
  expect(ids()).toEqual([]);
  act(()=>pick().isolate('ticker',['QQQ']));
  expect(ids()).toEqual(['q1']);
  act(()=>pick().isolate('bot',['a']));
  act(()=>pick().isolate('ticker',['SPY']));
  expect(ids()).toEqual(['s1']);
  act(()=>pick().save());
  first.unmount();
  const second=open();
  expect([...second.result.current.selected]).toEqual(['s1']);
  act(()=>second.result.current.group('ticker',['GLD'],true));
  expect([...second.result.current.selected]).toEqual(['s1','g1']);
  act(()=>second.result.current.toggleAll());
  act(()=>second.result.current.save());
  second.unmount();
  const empty=open();
  expect(empty.result.current.included).toEqual([]);
  empty.unmount();
  localStorage.setItem(key,JSON.stringify(['s2','g1']));
  const legacy=open();
  expect([...legacy.result.current.selected]).toEqual(['s2','g1']);
  legacy.unmount();
  localStorage.removeItem(key);
  const live=open();
  act(()=>live.result.current.update(['s1'],false));
  live.rerender([...rows,r('inbound','D','d')]);
  expect([...live.result.current.selected]).toEqual(['s2','s3','g1','q1','inbound']);
});

it('renders the same result columns in candles with the minimal toolbar and opens the highlighted backtest',async()=>{
  window.history.replaceState({},'','/');
  localStorage.clear();
  const study={id:'study',status:'completed',definition:{name:'Native trial',ticker:'SPY',bot:'channel_20_10',
    periodMode:'bot_only',first:'2026-01-05',last:'2026-01-30',timeframe:'1Day'}};
  const candidates=[[1,10],[2,10],[1,20],[2,20]].map(([x,y],i)=>({
    id:'trial'+i,status:'completed',phase:'training',family:'original',
    metrics:{gross_wins:10,gross_losses:6-i*2,pnl:i+2,peak_commitment:i*10+50,
      realized_sessions:[{session:'2026-01-05',profit:i+1,trades:1,capital:100},
        {session:'2026-01-30',profit:i+3,trades:1,capital:120}]},
    genes:{baseBot:'channel_20_10',entryLength:x,exitLength:y},
  }));
  const api=vi.mocked(applicationFetch);
  api.mockImplementation(async(_url,options)=>{
    const body=JSON.parse(String(options?.body));
    return new Response(JSON.stringify(body.action==='catalog'?{studies:[study]}:
      body.action==='ticker_results'?{studies:[{...study,candidates}]}:{detail:null}));
  });
  const header=()=>[...document.querySelectorAll('.lab-results thead th')].map(th=>th.textContent?.trim());
  const rows=()=>[...document.querySelectorAll('tr[data-receipt]')].map(row=>row.textContent);
  const first=render(<QuantOptimization parametric projectId="project" deckId="deck" cardId="quant"/>);
  await screen.findByLabelText('Axis Z');
  await waitFor(()=>expect(document.querySelectorAll('tr[data-receipt]')).toHaveLength(4));
  expect(header()).toContain('Period net P&L ($)');
  expect(header()).toContain('Profit percentile');
  const parametricHeader=header();
  const parametricRows=rows();
  first.unmount();
  const host=document.createElement('div');
  document.body.appendChild(host);
  const onCandles=vi.fn();
  render(<QuantOptimization parametric candleBacktestsSlot={host} onOpenCandles={onCandles}
    projectId="project" deckId="deck" cardId="quant"/>);
  await waitFor(()=>expect(host.querySelectorAll('tr[data-receipt]')).toHaveLength(4),{timeout:10000});
  expect(header()).toEqual(parametricHeader);
  expect(rows()).toEqual(parametricRows);
  expect(host.querySelector('.receipt-tabs')).toBeNull();
  expect(host.textContent).toContain('Deselect all');
  expect(host.querySelector('input[aria-label="Search results"]')).toBeTruthy();
  expect(Array.from(host.querySelectorAll('button')).some(button=>button.textContent==='Copy')).toBe(true);
  expect(host.querySelector('button[aria-label="Filter Net P&L ($)"]')).toBeTruthy();
  expect(host.querySelectorAll('input[type=checkbox]').length).toBeGreaterThan(0);
  const firstRow=host.querySelector('tr[data-receipt]')!;
  fireEvent.click(firstRow.querySelector('td:first-child button')!);
  expect(onCandles).toHaveBeenCalledTimes(1);
  expect(onCandles.mock.calls[0][0]).toMatchObject({receiptId:firstRow.getAttribute('data-receipt')});
  host.remove();
});
