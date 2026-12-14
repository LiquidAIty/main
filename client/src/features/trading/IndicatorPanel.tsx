// Entity: Trading
// Relationship: Selects independent, read-only chart indicators and binds returned values to the exact observed candles without changing bot settings.
import { useEffect, useMemo, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { PriceIndicatorPoint } from './ChartIndicators';
import type { ForecastBar } from './KronosForecastPanel';
import type { IndicatorDefinition } from './TradingBotPanel';

type Placement = 'price' | 'lower';
type Choice = { name: string; color: string; length?: number; multiplier?: number; pane: Placement; visible: boolean };
const price = (name:string, color:string, length?:number, visible=false):Choice =>
  ({name, color, length, pane:'price', visible});
const lower = (name:string, color:string, length?:number, visible=false):Choice =>
  ({name, color, length, pane:'lower', visible});

export const chartDefaults:Record<string,Choice> = {
  volume: lower('Volume · average', '#f69c4d', 20, true),
  macd: lower('MACD · 12 / 26 / 9', '#efac63', undefined, true),
  ema: price('EMA', '#e6c568', 9, true),
  composite: price('Bollinger / MACD mean', '#9fb7c9', undefined, true),
  anchored: price('Anchored VWAP · confirmed swing', '#54e1ca', undefined, true),
  bands: {...price('Bollinger Bands', '#8db5d0', 20, true), multiplier:2},
  volatility: lower('Volatility · expansion / contraction', '#b88afa'),
  sma: price('SMA','#b59eea',20), rma:price('Wilder moving average','#a8cfda',14),
  rsi:lower('RSI','#bd9aff',14), stoch:lower('Stochastic','#91cbc9',14), atr:lower('ATR','#f9c372',14),
  donchian:price('Donchian Channels','#a0cdcf',20), mom:lower('Momentum','#87c6ff',10),
  stdev:lower('Standard deviation','#bc95e7',20), roc:lower('Rate of change','#e9bf74',10),
  adx:lower('ADX','#edd881',14), obv:lower('On-balance volume','#9ec5bd',20),
  supertrend:{...price('Supertrend','#a6e1cc',10), multiplier:3},
  wma:price('WMA','#a397e9',20), vwma:price('Volume-weighted MA','#71e3e5',20),
  hma:price('Hull MA','#f7b681',20), dema:price('Double EMA','#9ac4f8',20),
  tema:price('Triple EMA','#f7b6da',20), mfi:lower('Money flow index','#8cd0ca',14),
  cci:lower('Commodity channel index','#99c7fc',14), willr:lower('Williams %R','#a6decf',14),
};
const local = new Set(['macd','anchored','volatility','composite']);
type Output = { points: PriceIndicatorPoint[]; lines: {id:string; name:string; values:(number|null)[]}[] };
export type StudyDisplay = { choices:typeof chartDefaults; output?:Output; issue?:string };

export function useChartReadings(scope:string, bars:ForecastBar[], choices:typeof chartDefaults, enabled:boolean) {
  const [result, setResult] = useState<{request:string;output?:Output;issue?:string}>();
  const request = useMemo(() => {
    if (!enabled || !bars.length) return '';
    const history = bars.map(({timestamp,availableAfter,open,high,low,close,volume}) =>
      ({timestamp,availableAfter,open,high,low,close,volume}));
    const lines = Object.entries(choices).flatMap(([id,option]) => !option.visible || local.has(id)
      || id === 'ema' && option.length === 9 || id === 'bands' && option.length === 20 && option.multiplier === 2
      ? [] : [{id, length:option.length, multiplier:option.multiplier}]);
    return JSON.stringify({ ...Object.fromEntries(new URLSearchParams(scope)), history, lines });
  }, [scope,bars,choices,enabled]);
  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void applicationFetch('/api/trading/forecast/indicators', { method:'POST', signal:controller.signal,
        headers:{'Content-Type':'application/json'}, body:request }).then(async response => {
        if (!response.ok) throw Error('Indicator readings unavailable (' + response.status + ').');
        const output:Output = await response.json();
        const input = JSON.parse(request).history;
        if (!Array.isArray(output.lines) || output.points.length !== input.length ||
          output.points.some((point,i) => point.projected || point.timestamp !== input[i].timestamp) ||
          output.lines.some(line => line.values.length && line.values.length !== input.length))
          throw Error('Readings do not match the chart history.');
        if (!controller.signal.aborted) setResult({request, output});
      }).catch(error => { if (!controller.signal.aborted) setResult({request, issue:error.message}); });
    }, 180);
    return () => { window.clearTimeout(timer); controller.abort(); };
  },[request]);
  return result?.request === request ? result : undefined;
}

export function IndicatorPanel({ choices, change, catalog, readings }: {
  choices:typeof chartDefaults; change:(choices:typeof chartDefaults)=>void; catalog:IndicatorDefinition[];
  readings?:{output?:Output;issue?:string};
}) {
  const [filter, setFilter] = useState('');
  const available = new Set(catalog.filter(item=>item.enabled).map(item=>item.id));
  const update = (key:string, delta:Partial<Choice>) => change({...choices,[key]:{...choices[key], ...delta}});
  return <div className="wb-indicators">
    <div><input type="search" aria-label="Find indicators" placeholder="Find indicators" value={filter} onChange={e=>setFilter(e.target.value)}/>
      <button type="button" onClick={()=>change(chartDefaults)}>Defaults</button></div>
    {readings?.issue && <small role="status">{readings.issue}</small>}
    {Object.entries(choices).map(([id, option])=>{
      if ((!local.has(id) && id !== 'volume' && id !== 'bands' && id !== 'ema' && !available.has(id))
        || !option.name.toLowerCase().includes(filter.toLowerCase().trim())) return null;
      const editable = option.pane === 'price' || chartDefaults[id].pane === 'price' || id === 'bands';
      return <div key={id}>
        <label><input type="checkbox" checked={option.visible} onChange={e=>update(id,{visible:e.target.checked})}/> {option.name}</label>
        {option.visible && <>
          {option.length != null && <label>Bars <input type="number" min={2} max={120} aria-label={option.name+' bars'}
            key={option.length} defaultValue={option.length} onBlur={e=>{
              if (e.target.value && e.target.validity.valid) update(id,{length:e.target.valueAsNumber});
              else e.target.value=String(option.length);
            }} onKeyDown={e=>{if(e.key==='Enter') e.currentTarget.blur();}}/></label>}
          {option.multiplier != null && <label>× <input type="number" min={.1} max={10} step={.1}
            aria-label={option.name+' multiplier'} value={option.multiplier} onChange={e=>{
              if(e.target.value && e.target.validity.valid)update(id,{multiplier:e.target.valueAsNumber});
            }}/></label>}
          <input type="color" aria-label={option.name+' color'} value={option.color} onChange={e=>update(id,{color:e.target.value})}/>
          {editable ? <select aria-label={option.name+' placement'} value={option.pane}
            onChange={e=>update(id,{pane:e.target.value as Placement})}>
            <option value="price">Price</option><option value="lower">Lower</option>
          </select> : <small>Lower</small>}
          {readings?.output?.lines.some(line=>line.id===id && !line.values.length) && <small>Insufficient history</small>}
        </>}
      </div>;
    })}
  </div>;
}
