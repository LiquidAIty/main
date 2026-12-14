// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies how Quant's solution explorer separates visual changes from evidence queries.
 */
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { applicationFetch } from '../../lib/applicationApi';
import { axisFrontier, bubbleRadius, QuantOptimization } from './QuantOptimization';

vi.mock('../../lib/applicationApi',()=>({applicationFetch:vi.fn()}));
afterEach(()=>{cleanup();vi.resetAllMocks();});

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
