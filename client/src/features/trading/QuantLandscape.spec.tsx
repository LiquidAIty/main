// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Checks measured Quant surfaces, independent parameter slices and user-initiated refinement.
 */
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { applicationFetch } from '../../lib/applicationApi';
import { QuantOptimization } from './QuantOptimization';
import { landscapeFaces } from './QuantLandscape';

vi.mock('../../lib/applicationApi',()=>({applicationFetch:vi.fn()}));
afterEach(()=>{cleanup();vi.resetAllMocks();});

it('leaves missing and ambiguous cells unpainted and accepts three distinct corners',()=>{
  const vertex=(x:number,y:number)=>({x,y,z:x+y,c:x,row:{id:x+'-'+y,bot:'turtle',mode:'count'}});
  const points=[vertex(0,0),vertex(1,0),vertex(0,1)];
  expect(landscapeFaces(points)).toHaveLength(1);
  expect(landscapeFaces([...points,vertex(1,1)])).toHaveLength(2);
  expect(landscapeFaces([...points,vertex(0,0)])).toEqual([]);
  expect(landscapeFaces([vertex(0,0),vertex(1,1),vertex(2,2)])).toEqual([]);
});

it('pins unplotted settings, links a measured point and stages only legal refinements',async()=>{
  const api=vi.mocked(applicationFetch);
  const settings=[[.5,1,'K3'],[1,1,'K3'],[1,1.5,'K3'],[.5,1.5,'K3'],[1,1,'K1']];
  const rows=settings.map(([, ,k],i)=>({id:'r'+i,ticker:'SPY',bot:'frogtrader/long',mode:String(k),
    pnl:150+i,drawdown:.05,peak_commitment:3020+i,strategyFamily:'Count-enhanced bot'}));
  const configurations=Object.fromEntries(settings.map(([opening_allocation,agreement_multiplier,kronos],i)=>
    ['r'+i,{opening_allocation,agreement_multiplier,kronos}]));
  const definition={name:'Daily',ticker:'SPY',bot:'frogtrader',first:'2025-12-01',last:'2026-11-30',
    alternatives:{},objectives:{pnl:'max'},limits:{},budget:2,countProfile:'profit16'};
  const metrics={pnl:'Net profit',drawdown:'Drawdown',peak_commitment:'Principal'};
  const requests:Record<string,any>[]=[];
  api.mockImplementation(async(_url,options)=>{
    const body=JSON.parse(String(options?.body));requests.push(body);
    return new Response(JSON.stringify(body.action==='catalog'?{
      studies:[{id:'daily',name:'Daily',status:'completed',definition}],domains:{},bots:['frogtrader'],markets:['SPY'],
      sessions:[definition.first,definition.last],metrics,objectives:definition.objectives,
      studiedDomains:{opening_allocation:[.5,.75,1],agreement_multiplier:[1,1.5,2],kronos:['K1','K3']},
    }:body.action==='plan'?{requested:6,reused:4,new:2,distinct:6}:{
      rows,period:[definition.first,definition.last],markets:['SPY'],bots:['frogtrader/long'],metrics,
      parameters:Object.keys(configurations.r0),configurations,generations:[],frontier:['r1'],studyStatus:'completed',detail:null,
    }));
  });
  render(<QuantOptimization projectId="project" deckId="deck" cardId="quant"/>);
  fireEvent.change(await screen.findByLabelText('Study',{exact:true}),{target:{value:'daily'}});
  fireEvent.click(await screen.findByRole('button',{name:'Landscape'}));
  expect(document.querySelectorAll('[data-trial]')).toHaveLength(4);
  expect(document.querySelector('[data-trial="r4"]')).toBeNull();
  expect(document.querySelector('polygon')).toBeTruthy();
  const calls=requests.length;
  fireEvent.click(screen.getByText('2D contour'));
  expect(requests).toHaveLength(calls);
  fireEvent.click(document.querySelector('[data-trial="r1"]')!);
  await waitFor(()=>expect(requests.at(-1)?.solution).toBe('r1'));
  expect(document.querySelector('tr[data-receipt="r1"]')?.getAttribute('aria-selected')).toBe('true');
  fireEvent.click(screen.getByText('Refine region'));
  await waitFor(()=>expect((screen.getByLabelText('Study name') as HTMLInputElement).value).toContain('region'));
  fireEvent.click(screen.getByText('Preview evaluations'));
  await waitFor(()=>expect(requests.at(-1)).toMatchObject({action:'plan',definition:{
    parentStudyId:'daily',budget:7,alternatives:{opening_allocation:[.5,.75,1],agreement_multiplier:[1,1.5],kronos:['K3']},
  }}));
  expect(requests.some(r=>r.action==='submit')).toBe(false);
});
