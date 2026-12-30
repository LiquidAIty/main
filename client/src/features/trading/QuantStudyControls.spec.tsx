// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies fixed/search parameter controls submit explicit study definitions through the existing Quant plan request.
 */
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { applicationFetch } from '../../lib/applicationApi';
import { QuantStudyControls } from './QuantStudyControls';

vi.mock('../../lib/applicationApi',()=>({applicationFetch:vi.fn()}));
afterEach(()=>{cleanup();vi.resetAllMocks();});

it('authors a fixed value and a searched parameter in the existing study definition',async()=>{
  const sessions=['2026-01-02','2026-01-05','2026-01-06','2026-01-07','2026-01-08'];
  const field=(key:string,label:string,defaultValue:number)=>({
    key,label,type:'integer',default:defaultValue,bounds:[2,60],searchable:true,reason:null,
  });
  const catalog={
    studies:[],markets:['SPY'],sessions,botSessions:{SPY:sessions},bots:['swing_trend_vwap'],domains:{},
    templates:['swing_trend_vwap'],metrics:{pnl:'Net P&L ($)'},objectives:{pnl:'max'},defaults:{},
    parameterContracts:{swing_trend_vwap:{version:'quant.parameters.v1',bot:'swing_trend_vwap',
      evaluator:'pinewasm.daily.v1',searchable:true,maxParametersPerStudy:8,maxAlternativesPerParameter:6,
      fields:[field('emaFast','EMA fast',12),field('emaSlow','EMA slow',26)]}},
  };
  const api=vi.mocked(applicationFetch);
  api.mockImplementation(async(_url,options)=>{
    const body=JSON.parse(String(options?.body));
    if(body.action==='catalog')return new Response(JSON.stringify(catalog));
    if(body.action==='plan')return new Response(JSON.stringify({requested:5,distinct:5,reused:0,new:5,
      method:'evolution',coverage:{marketAvailable:['2026-01-02','2026-01-08'],forecastEvaluation:null,
        evaluationSessions:5,marketBarsBeforeStart:250,newForecasts:0}}));
    throw new Error('Unexpected Quant action '+body.action);
  });
  render(<QuantStudyControls scope={{projectId:'p',deckId:'d',cardId:'c'}} selected=""
    annualProfile="profit16" reference={{ticker:'SPY',bot:'swing_trend_vwap'}} onOpen={()=>undefined}/>);
  await waitFor(()=>expect(api).toHaveBeenCalled());
  fireEvent.click(await screen.findByRole('button',{name:'Optimize bot parameters'}));
  expect(screen.getByLabelText('Research period')).toHaveProperty('value','bot_only');
  expect(screen.getByRole('button',{name:'Preview evaluations'})).toHaveProperty('disabled',false);
  fireEvent.change(screen.getByLabelText('Study name'),{target:{value:'Contract study'}});
  fireEvent.change(screen.getByLabelText('EMA fast minimum'),{target:{value:'15'}});
  fireEvent.blur(screen.getByLabelText('EMA fast minimum'));
  fireEvent.change(screen.getByLabelText('EMA slow minimum'),{target:{value:'30'}});
  fireEvent.blur(screen.getByLabelText('EMA slow minimum'));
  fireEvent.change(screen.getByLabelText('EMA slow maximum'),{target:{value:'40'}});
  fireEvent.blur(screen.getByLabelText('EMA slow maximum'));
  expect(screen.getByText('6 values')).toBeTruthy();
  expect(screen.getByLabelText('Search method')).toHaveProperty('value','genetic');
  expect(api.mock.calls.some(([,options])=>JSON.parse(String(options?.body)).action==='plan')).toBe(false);
  fireEvent.change(screen.getByLabelText('EMA fast minimum'),{target:{value:'61'}});
  fireEvent.blur(screen.getByLabelText('EMA fast minimum'));
  expect((screen.getByLabelText('EMA fast minimum') as HTMLInputElement).value).toBe('15');
  fireEvent.click(screen.getByRole('button',{name:'Preview evaluations'}));
  await waitFor(()=>expect(api.mock.calls.some(([,options])=>{
    return JSON.parse(String(options?.body)).action==='plan';
  })).toBe(true));
  const body=api.mock.calls.map(([,options])=>JSON.parse(String(options?.body)))
    .find(call=>call.action==='plan');
  expect(body.definition.bot).toBe('swing_trend_vwap');
  expect(body.definition.evolution.parameterValues).toEqual({emaFast:15});
  expect(body.definition.evolution.parameterAlternatives).toEqual({emaSlow:[30,32,34,36,38,40]});
});
