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
  expect(screen.getByRole('button',{name:'X',exact:true}).closest('.lab-legends')).toBeTruthy();
  expect(screen.getByRole('button',{name:'Y',exact:true}).closest('.lab-legends')).toBeTruthy();
  expect(document.querySelector('figure polyline,figure g[role=button] text')).toBeNull();
  const before=api.mock.calls.length;
  fireEvent.click(screen.getByRole('button',{name:'Change X axis metric'}));
  fireEvent.click(screen.getByRole('group',{name:'X metrics'}).querySelector('button[data-metric="dollar_drawdown"]')!);
  expect(screen.getByRole('button',{name:'X',exact:true}).getAttribute('data-metric')).toBe('dollar_drawdown');
  expect(api.mock.calls).toHaveLength(before);
  fireEvent.click(screen.getByRole('button',{name:'Area',exact:true}));
  fireEvent.click(screen.getByRole('group',{name:'Area metrics'}).querySelector('button[data-metric="exposure"]')!);
  expect(api.mock.calls).toHaveLength(before);
  fireEvent.click(screen.getByRole('button',{name:'Color',exact:true}));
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
  fireEvent.click(screen.getByRole('button',{name:'Net P&L ($)',exact:true}));
  expect(first()).toBe('gamma');
  fireEvent.click(screen.getByRole('button',{name:'Net P&L ($)',exact:true}));
  expect(first()).toBe('alpha');
  fireEvent.click(document.querySelector('circle[data-configuration=gamma]')!);
  expect(first()).toBe('gamma');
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
