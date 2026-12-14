// @vitest-environment jsdom
// Entity: Trading
// Relationship: Checks read-only sheet selections, display targeting and isolation of timestamps from forecast and bot operations.
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { applicationFetch } from '../../lib/applicationApi';
import { IndicatorSheet, useIndicatorSheet } from './IndicatorSheet';
vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));

it('uses one checkbox per study, finds by name and keeps readings behind disclosure',async()=>{
  const bars=[{timestamp:'2026-01-02T14:30:00Z',availableAfter:'2026-01-02T14:35:00Z',open:42,high:44,low:41,close:43,volume:1520}];
  vi.mocked(applicationFetch).mockResolvedValueOnce(Response.json({points:[{timestamp:bars[0].timestamp,projected:false,
    macd:1,macdSignal:.8}],lines:[{id:'ema',name:'EMA 9',values:[42.25]}]}));
  const {result}=renderHook(()=>useIndicatorSheet('projectId=p&deckId=d&cardId=q',bars,true,true));
  await waitFor(()=>expect(result.current.columns.length).toBeGreaterThan(0));
  const view=render(<IndicatorSheet sheet={result.current}/>);
  const checks=screen.getAllByRole('checkbox') as HTMLInputElement[];
  expect(checks.every(c=>!c.checked)).toBe(true);
  expect(screen.queryByRole('table')).toBeNull();
  fireEvent.click(screen.getByRole('checkbox',{name:'Show MACD'}));
  expect(result.current.plots).toHaveLength(2);
  expect(result.current.plots[0].pane).toBe(1);
  view.rerender(<IndicatorSheet sheet={result.current}/>);
  fireEvent.click(screen.getByRole('checkbox',{name:'Show MACD'}));
  expect(result.current.plots).toHaveLength(0);
  fireEvent.change(screen.getByRole('searchbox'),{target:{value:'ema'}});
  expect(screen.queryByRole('checkbox',{name:'Show MACD'})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Readings for EMA'}));
  expect(screen.getByText('42.25')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Settings for EMA'}));
  expect(result.current.inspect).toBe(true);
  expect(screen.queryByRole('combobox')).toBeNull();
  view.unmount();
  vi.mocked(applicationFetch).mockClear();
});

it('starts off, moves existing readings between panes without a strategy request, and clears stale values',async()=>{
  const api=vi.mocked(applicationFetch);
  const bars=[{timestamp:'2026-01-02T14:30:00Z',availableAfter:'2026-01-02T14:35:00Z',open:42,high:44,low:41,close:43,volume:1520}];
  api.mockResolvedValueOnce(Response.json({points:[{timestamp:bars[0].timestamp,projected:false}],
    lines:[{id:'ema',name:'EMA 9',values:[42.25]}]}));
  const { result,rerender }=renderHook(({scope})=>useIndicatorSheet(scope,bars,true,true),
    { initialProps:{scope:'projectId=p&deckId=d&cardId=q'} });
  await waitFor(()=>expect(result.current.columns[0].values).toEqual([42.25]));
  expect(result.current.plots).toEqual([]);
  act(()=>result.current.open('ema'));
  expect(result.current.inspect).toBe(true);
  act(()=>result.current.update({place:'price'}));
  expect(result.current.plots[0]).toMatchObject({pane:0,scale:'right',values:[42.25]});
  act(()=>result.current.update({place:'volume'}));
  expect(result.current.plots[0]).toMatchObject({pane:1,scale:'study-ema'});
  act(()=>result.current.update({place:'off'}));
  expect(result.current.plots).toEqual([]);
  expect(api).toHaveBeenCalledTimes(1);
  expect(api.mock.calls[0][0]).toBe('/api/trading/forecast/indicators');
  const body=JSON.parse(String(api.mock.calls[0][1]?.body));
  expect(body.history).toEqual(bars);
  expect(body).not.toHaveProperty('action');
  expect(body).not.toHaveProperty('bot');
  api.mockResolvedValueOnce(Response.json({points:[{timestamp:'2027-01-01',projected:true}],lines:[]}));
  rerender({scope:'projectId=other&deckId=d&cardId=q'});
  expect(result.current.columns).toEqual([]);
  await waitFor(()=>expect(result.current.error).toMatch(/do not match/));
});
