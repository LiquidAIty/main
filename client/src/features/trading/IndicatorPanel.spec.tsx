// @vitest-environment jsdom
// Entity: Trading
// Relationship: Checks independent chart choices, display defaults and that no bot or order command is emitted.
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { chartDefaults, IndicatorPanel, useChartReadings } from './IndicatorPanel';
vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));

it('keeps the original price studies with independent lower indicators and adjustable overlays', () => {
  function Panel() {
    const [choices,change] = useState(chartDefaults);
    return <IndicatorPanel catalog={[{id:'rsi',label:'RSI',category:'momentum',parameters:['length'],
      fields:['close'],configurableLength:true,description:'RSI',enabled:true}]} choices={choices} change={change}/>;
  }
  expect(Object.keys(chartDefaults).filter(id=>chartDefaults[id].visible)).toEqual(['volume','macd','ema','composite','anchored','bands']);
  render(<Panel/>);
  fireEvent.click(screen.getByLabelText('RSI'));
  expect((screen.getByLabelText('Bollinger Bands placement') as HTMLSelectElement).value).toBe('price');
  fireEvent.change(screen.getByLabelText('Bollinger Bands placement'),{target:{value:'lower'}});
  const period = screen.getByLabelText('RSI bars');
  fireEvent.change(period,{target:{value:'21'}});
  fireEvent.blur(period);
  expect((screen.getByLabelText('RSI bars') as HTMLInputElement).value).toBe('21');
  expect((screen.getByLabelText('Bollinger Bands placement') as HTMLSelectElement).value).toBe('lower');
  expect(vi.mocked(applicationFetch)).not.toHaveBeenCalled();
});

it('binds a reading to its supplied timestamps without dispatching a strategy', async () => {
  const rows=[{timestamp:'2026-01-05T14:30:00Z',availableAfter:'2026-01-05T14:35:00Z',open:20,high:21,low:19,close:20,volume:40}];
  const fetch = vi.mocked(applicationFetch);
  fetch.mockResolvedValueOnce(Response.json({points:[{timestamp:rows[0].timestamp}],lines:[]}));
  const { result, rerender }=renderHook(({choices})=>useChartReadings('projectId=p&deckId=d&cardId=q',rows,choices,true),
    {initialProps:{choices:chartDefaults}});
  await waitFor(()=>expect(result.current?.output?.points).toHaveLength(1));
  act(()=>rerender({choices:{...chartDefaults,volume:{...chartDefaults.volume,color:'#ffffff'}}}));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0][0]).toBe('/api/trading/forecast/indicators');
  expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toEqual({projectId:'p',deckId:'d',cardId:'q',
    history:rows, lines:[{id:'volume',length:20}]});
});
