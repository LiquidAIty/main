// @vitest-environment jsdom
// Entity: Trading
// Relationship: Verifies independent source and pane selection, price-range restrictions and scoped timestamped readings.
import { act, fireEvent, render, renderHook, screen, waitFor, within, cleanup } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { applicationFetch } from '../../lib/applicationApi';
import { IndicatorSheet, useIndicatorSheet } from './IndicatorSheet';
vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));

const bars=[{timestamp:'2026-01-02T14:30:00Z',availableAfter:'2026-01-02T14:35:00Z',open:42,high:44,low:41,close:43,volume:1520}];
const api=vi.mocked(applicationFetch);
const scope='projectId=p&deckId=d&cardId=q';
afterEach(()=>{cleanup();api.mockReset();});
function serve() {
  api.mockImplementation(async (_,init)=>{
    const req=JSON.parse(String(init?.body));
    const volume=req.lines[0].source==='volume';
    return Response.json({points:[{timestamp:bars[0].timestamp,projected:false,macd:1,macdSignal:.8,vwap:43}],
      lines:req.lines.flatMap(({id,source}:{id:string;source:string})=>
        (['macd','bands'].includes(id)?[0,1]:[0]).map(i=>({id,source,name:id,values:[(volume?1510:42.25)+i]})))});
  });
}

it('offers a single segment per destination, keeps the advanced controls outside rows and rejects incompatible inputs',async()=>{
  serve();
  function Sheet() {return <IndicatorSheet sheet={useIndicatorSheet(scope,bars,true,true)}/>;}
  render(<Sheet/>);
  const segment=(label:string,place:string)=>within(screen.getByRole('group',{name:label+' display'}))
    .getByRole('button',{name:place}) as HTMLButtonElement;
  await waitFor(()=>expect(segment('EMA','Volume').disabled).toBe(false));
  expect(screen.queryByRole('checkbox')).toBeNull();
  expect(screen.queryByRole('combobox')).toBeNull();
  expect(screen.queryByRole('table')).toBeNull();
  for(const choice of screen.getAllByRole('button',{name:'Off'}))expect(choice.getAttribute('aria-pressed')).toBe('true');
  for(const name of ['Anchored VWAP','ATR','Donchian','Supertrend'])expect(segment(name,'Volume').disabled).toBe(true);
  expect(segment('Volume SMA','Price').disabled).toBe(true);
  fireEvent.click(segment('EMA','Price'));
  fireEvent.click(screen.getByRole('button',{name:'Readings for EMA'}));
  expect(screen.getByText('42.25')).toBeTruthy();
  fireEvent.click(segment('EMA','Volume'));
  expect(screen.getByText('1,510')).toBeTruthy();
  fireEvent.click(segment('EMA','Off'));
  expect(screen.getByRole('table')).toBeTruthy();
  fireEvent.change(screen.getByRole('searchbox'),{target:{value:'ema'}});
  expect(screen.queryByRole('group',{name:'MACD display'})).toBeNull();
  expect(api).toHaveBeenCalledTimes(2);
});

it('routes actual source values to independent scales with no strategy request or stale cross-Project result',async()=>{
  serve();
  const {result,rerender}=renderHook(({owner})=>useIndicatorSheet(owner,bars,true,true),{initialProps:{owner:scope}});
  const choice=(id:string)=>result.current.choices.find(c=>c.id===id)!;
  await waitFor(()=>expect(result.current.ready(choice('ema'),'volume')).toBe(true));
  expect(result.current.plots).toEqual([]);
  act(()=>result.current.open('ema'));
  expect(result.current.inspect).toBe(true);
  for (const id of ['ema','bands','rsi','macd']) {
    const scaled=id==='ema'||id==='bands';
    act(()=>result.current.select(choice(id),'price'));
    expect(result.current.plots[0]).toMatchObject({pane:0,scale:scaled?'right':'study-'+id,values:[id==='macd'?1:42.25]});
    act(()=>result.current.select(choice(id),'volume'));
    expect(result.current.plots[0]).toMatchObject({pane:1,scale:scaled?'left':'study-'+id,values:[1510]});
    expect(result.current.plots).toHaveLength(['macd','bands'].includes(id)?2:1);
    act(()=>result.current.select(choice(id),'off'));
    expect(result.current.plots).toHaveLength(0);
  }
  act(()=>{result.current.select(choice('ema'),'price');result.current.select(choice('macd'),'volume');});
  expect(result.current.plots.map(p=>p.pane)).toEqual([0,1,1]);
  act(()=>result.current.select(choice('ema'),'off'));
  expect(result.current.plots.map(p=>p.pane)).toEqual([1,1]);
  expect(api).toHaveBeenCalledTimes(2);
  for(const [url,init] of api.mock.calls){
    expect(url).toBe('/api/trading/forecast/indicators');
    const body=JSON.parse(String(init?.body));
    expect(body.history).toEqual(bars);
    expect(body).not.toHaveProperty('action');
    expect(body).not.toHaveProperty('bot');
  }
  api.mockImplementation(async()=>Response.json({points:[{timestamp:'2027-01-01',projected:true}],lines:[]}));
  rerender({owner:'projectId=other&deckId=d&cardId=q'});
  expect(result.current.columns).toEqual([]);
  expect(result.current.plots).toEqual([]);
  await waitFor(()=>expect(result.current.error).toMatch(/do not match/));
});
