// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies how Quant's solution explorer separates visual changes from evidence queries.
 */
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { applicationFetch } from '../../lib/applicationApi';
import { QuantOptimization } from './QuantOptimization';

vi.mock('../../lib/applicationApi',()=>({applicationFetch:vi.fn()}));
afterEach(()=>{cleanup();vi.resetAllMocks();});

it('changes chart dimensions locally and requests the chosen simulation from the scoped study',async()=>{
  const api=vi.mocked(applicationFetch);
  api.mockImplementation(async(_url,options)=>new Response(JSON.stringify(JSON.parse(String(options?.body)).action==='catalog'?{
    studies:[],domains:{},markets:['SPY'],bots:['turtle'],sessions:['2025-12-01'],metrics:{pnl:'Net profit'},objectives:{pnl:'max'},
  }:{
    period:['2025-12-01','2026-11-30'],markets:['SPY'],bots:['turtle/long'],parameters:['pyramid'],
    metrics:{pnl:'Net profit',drawdown:'Drawdown',capital_return:'Efficiency',exposure:'Exposure'},
    configurations:{base:{pyramid:'strategy'}},
    rows:[{id:'selected-id',bot:'turtle/long',mode:'base',pnl:2,drawdown:.1,capital_return:.01,exposure:500}],
    frontier:['selected-id'],generations:[],detail:null,
  })));
  render(<QuantOptimization projectId="project" deckId="deck" cardId="quant"/>);
  await screen.findByText('1 feasible solutions · 1 Pareto optimal');
  const before=api.mock.calls.length;
  fireEvent.change(screen.getByLabelText('X',{exact:true}),{target:{value:'exposure'}});
  expect(api.mock.calls).toHaveLength(before);
  fireEvent.change(screen.getByLabelText('Inspect solution'),{target:{value:'selected-id'}});
  await waitFor(()=>expect(api.mock.calls.length).toBeGreaterThan(before));
  expect(JSON.parse(String(api.mock.calls.at(-1)?.[1]?.body))).toMatchObject({
    projectId:'project',deckId:'deck',cardId:'quant',solution:'selected-id',
    objectives:{pnl:'max',drawdown:'min',peak_commitment:'min'},
  });
});
