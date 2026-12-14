// @vitest-environment jsdom
// Entity: Trading
// Relationship: Verifies sortable indicators, the combined price study, independent pane selection and scoped timestamped readings.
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

it('sorts without switching indicators and uses returned range, confirmed VWAP and crossover events together',async()=>{
  const candles=[0,1,2].map(i=>({...bars[0],timestamp:new Date(Date.parse(bars[0].timestamp)+i*300000).toISOString()}));
  const points=candles.map(({timestamp},i)=>({timestamp,projected:false,ema9:42+i,macd:[-1,1,-1][i],macdSignal:0,
    bollingerMacdMeanPrice:43+i,vwap:i?42.1:null,bollingerUpper:46,bollingerMiddle:43,bollingerLower:40}));
  api.mockImplementation(async()=>Response.json({points,lines:[]}));
  const {result}=renderHook(()=>useIndicatorSheet(scope,candles,true,true));
  const choice=()=>result.current.choices.find(c=>c.id==='trendRange')!;
  await waitFor(()=>expect(result.current.ready(choice(),'price')).toBe(true));
  expect(result.current.plots).toEqual([]);
  act(()=>result.current.select(choice(),'volume'));
  expect(result.current.plots).toEqual([]);
  act(()=>result.current.select(choice(),'price'));
  expect(result.current.plots.map(p=>p.values)).toEqual([[42,43,44],[43,44,45],[null,42.1,42.1],[46,46,46],[43,43,43],[40,40,40]]);
  expect(result.current.plots.every(p=>p.pane===0&&p.scale==='right')).toBe(true);
  expect([...result.current.events.values()]).toEqual(['MACD Buy','MACD Sell']);
  expect(result.current.macdSignals?.points).toEqual(points);
  act(()=>result.current.update({colors:{'Upper band':'#ab12cd'}},'trendRange'));
  expect(result.current.plots.map(p=>p.color)).toEqual(['#e6c568','#9fb7c9','#54e1ca','#ab12cd','#7199b6','#8db5d0']);
  render(<IndicatorSheet sheet={result.current}/>);
  const sort=within(screen.getByRole('group',{name:'Sort indicators'}));
  fireEvent.click(sort.getByRole('button',{name:'Display'}));
  expect(screen.getAllByRole('group',{name:/ display$/})[0].getAttribute('aria-label')).toBe('MACD / VWAP range display');
  fireEvent.click(sort.getByRole('button',{name:'Indicator'}));
  expect(screen.getAllByRole('group',{name:/ display$/})[0].getAttribute('aria-label')).toBe('ADX display');
  expect(result.current.plots).toHaveLength(6);
  act(()=>result.current.select(choice(),'off'));
  expect(result.current.plots).toHaveLength(0);
  expect(result.current.macdSignals).toBeUndefined();
  act(()=>result.current.select(result.current.choices.find(c=>c.id==='macdSignals')!,'price'));
  act(()=>result.current.update({colors:{MACD:'#123456',Signal:'#78abcd'},color:'#fedcba'},'macdSignals'));
  expect(result.current.plots.map(p=>[p.scale,p.color])).toEqual([['study-macd','#123456'],['study-macd','#78abcd']]);
  expect(result.current.macdSignals?.color).toBe('#fedcba');
  expect(result.current.plots.map(p=>p.values)).toEqual([[-1,1,-1],[0,0,0]]);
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
