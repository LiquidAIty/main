/**
 * Entity: Trading
 * Relationship: Edits saved normalization settings and renders Python-calculated evidence for one trade.
 */
import { useEffect, useRef, useState } from 'react';
import { createChart, LineSeries, type UTCTimestamp } from 'lightweight-charts';
import { applicationFetch } from '../../lib/applicationApi';

type Contributor = {
  modelId: string; forecastId: string; nativeExecutionId: string; nativeOutput: unknown;
  nativeUnits: string; nativeTimeBasis: string; referenceMeasurement: unknown;
  normalizationFormula: string; normalizationVersion: string; formulaInputs: unknown;
  normalizedValue: number; basePoints: number; relevanceWeight: number; weightedContribution: number;
};
export type TradeCountResult = {
  tradeId: string; count: number | null; countChange: number | null; cutoff: string; configurationVersion: string;
  contributors: Contributor[]; unavailableModels: { modelId: string; applicability: string; reason: string }[];
  series?: { cutoff: string; count: number | null }[];
};
type Normalization = {
  method: 'native' | 'difference' | 'relative_difference' | 'log2_ratio';
  measurement?: 'default' | 'path_first_hit';
  pointsPerUnit: number;
  quantile: 'p10' | 'p50' | 'p90';
  referenceValue?: number | null; referenceUnits?: string; referenceTimeBasis?: string;
};
type ModelUse = {
  modelId: string; enabled: boolean; relevanceWeight: number; normalization: Normalization;
  structures?: ('equity' | 'option')[]; timeframes?: string[]; horizons?: number[];
};
const defaults = (modelId: string): ModelUse => ({
  modelId, enabled: true, relevanceWeight: 1, normalization: { method: 'native', pointsPerUnit: 1, quantile: 'p50' },
});

function CountChart({ series }: { series: NonNullable<TradeCountResult['series']> }) {
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!container.current || series.length < 2) return;
    const chart = createChart(container.current, {
      autoSize: true, height: 130,
      layout: { background: { color: '#101c22' }, textColor: '#d0dfe2' },
      timeScale: { timeVisible: true, secondsVisible: false },
    });
    chart.addSeries(LineSeries, { color: '#75ced1', lineWidth: 2 }).setData(series.map(point => {
      const time = Math.floor(Date.parse(point.cutoff) / 1000) as UTCTimestamp;
      return point.count == null ? { time } : { time, value: point.count };
    }));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [series]);
  return series.length >= 2 ? <div aria-label="Trade Count by completed cutoff" ref={container}/> : null;
}

export function TradeCountReadback({ result }: { result: TradeCountResult }) {
  return <div aria-label="Trade Count evidence">
    <p><strong>Trade Count {result.count ?? 'Unavailable'}</strong>
      {result.countChange != null && <> · Change {result.countChange}</>}
      {' · '}{result.contributors.length} contributing · <time dateTime={result.cutoff}>{result.cutoff}</time></p>
    {result.series && <CountChart series={result.series}/>}
    {result.contributors.map(row => <details key={row.modelId}>
      <summary>{row.modelId} · {row.basePoints} × {row.relevanceWeight} = {row.weightedContribution}</summary>
      <p><code>{row.forecastId}</code> · {row.nativeUnits} · {row.nativeTimeBasis}</p>
      <pre>{JSON.stringify({ nativeOutput: row.nativeOutput, reference: row.referenceMeasurement,
        formula: row.normalizationFormula, formulaInputs: row.formulaInputs,
        normalizedValue: row.normalizedValue, version: row.normalizationVersion }, null, 2)}</pre>
    </details>)}
    {result.unavailableModels.length > 0 && <details><summary>Unavailable or excluded models</summary>
      <ul>{result.unavailableModels.map(row => <li key={row.modelId}>{row.modelId} · {row.applicability} · {row.reason}</li>)}</ul>
    </details>}
    <details><summary>Configuration version</summary><code>{result.configurationVersion}</code></details>
  </div>;
}

type PanelProps = {
  scope: string; models: { id: string; family: string }[]; symbol: string;
  timeframe: string; horizon: number; cutoff?: string; historical: boolean;
};

export function TradeCountPanel({ scope, models, symbol, timeframe, horizon, cutoff, historical }: PanelProps) {
  const [open, setOpen] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [uses, setUses] = useState<ModelUse[]>([]);
  const [version, setVersion] = useState('');
  const [includeHistory, setIncludeHistory] = useState(false);
  const [chosen, setChosen] = useState('');
  const [side, setSide] = useState<'long' | 'short'>('long');
  const [structure, setStructure] = useState<'equity' | 'option'>('equity');
  const [instrument, setInstrument] = useState('');
  const [debit, setDebit] = useState('');
  const [expiry, setExpiry] = useState('');
  const [legs, setLegs] = useState<{ right: 'call' | 'put'; strike: string; quantity: string }[]>([
    { right: 'call', strike: '', quantity: '1' },
  ]);
  const [objective, setObjective] = useState<'direction' | 'movement' | 'breakout' | 'relative'>('direction');
  const [strategy, setStrategy] = useState('');
  const [benchmark, setBenchmark] = useState('SPY');
  const [stop, setStop] = useState('');
  const [target, setTarget] = useState('');
  const [result, setResult] = useState<TradeCountResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const model = uses.find(use => use.modelId === chosen);

  useEffect(() => {
    if (!open || loaded) return;
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await applicationFetch('/api/trading/trade-count/configuration?' + scope,
          { signal: controller.signal });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Trade Count configuration unavailable.');
        if (!controller.signal.aborted) {
          setUses(data.configuration.models);
          setVersion(data.configurationVersion);
          setLoaded(true);
        }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : String(failure));
      }
    })();
    return () => controller.abort();
  }, [open, loaded, scope]);

  useEffect(() => { setResult(null); }, [
    uses, symbol, timeframe, horizon, cutoff, historical, side, objective, strategy, benchmark, stop, target,
    structure, instrument, debit, expiry, legs, includeHistory,
  ]);

  function edit(use: ModelUse) {
    setUses(previous => previous.some(item => item.modelId === use.modelId)
      ? previous.map(item => item.modelId === use.modelId ? use : item) : [...previous, use]);
    setVersion('');
  }

  async function send(action: 'configuration' | 'preview') {
    if (busy || !loaded) return;
    setBusy(true);
    setError('');
    const identity = Object.fromEntries(new URLSearchParams(scope));
    const configuration = { models: uses };
    const draft = action === 'preview' ? {
      trade: { tradeId: `${symbol}:${side}:${strategy}`.slice(0, 120),
        instrument: structure === 'option' ? instrument : symbol, symbol,
        side, timeframe, horizon, strategy, structure, objective,
        ...(structure === 'option' ? { netDebit: Number(debit), expiryCutoff: expiry,
          legs: legs.map(leg=>({ right: leg.right, strike: Number(leg.strike), quantity: Number(leg.quantity) })) } : {}),
        benchmark: objective === 'relative' ? benchmark : null,
        stop: stop ? Number(stop) : null, target: target ? Number(target) : null },
      cutoff, historical: historical || includeHistory,
    } : {};
    try {
      const response = await applicationFetch('/api/trading/trade-count/' + action, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...identity, configuration, ...draft }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.error === 'string' ? data.error : 'Trade Count request failed.');
      if (action === 'preview') setResult(data);
      else setVersion(data.configurationVersion);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }

  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Trade Count{result && ` · ${result.count ?? 'Unavailable'}`}</summary>
    {open && <>
      {error && <p role="alert">{error}</p>}
      <fieldset disabled={busy || !loaded}>
        <legend>Trade</legend>
        <label>Strategy <input value={strategy} maxLength={100} onChange={e=>setStrategy(e.target.value)}/></label>
        <label>Side <select value={side} onChange={e=>setSide(e.target.value as typeof side)}>
          <option value="long">Long</option><option value="short">Short</option></select></label>
        <label>Structure <select value={structure} onChange={e=>setStructure(e.target.value as typeof structure)}>
          <option value="equity">Equity</option><option value="option">Options</option></select></label>
        <label>Objective <select value={objective} onChange={e=>setObjective(e.target.value as typeof objective)}>
          <option value="direction">Direction</option><option value="movement">Movement</option>
          <option value="breakout">Breakout</option><option value="relative">Relative</option></select></label>
        {objective === 'relative' && <label>Benchmark <input value={benchmark} onChange={e=>setBenchmark(e.target.value.toUpperCase())}/></label>}
        <label>Stop <input type="number" min="0.01" step="any" value={stop} onChange={e=>setStop(e.target.value)}/></label>
        <label>Target <input type="number" min="0.01" step="any" value={target} onChange={e=>setTarget(e.target.value)}/></label>
        {structure === 'option' && <>
          <label>Option instrument <input value={instrument} onChange={e=>setInstrument(e.target.value)}/></label>
          <label>Net premium paid per payoff unit <input type="number" step="any" value={debit} onChange={e=>setDebit(e.target.value)}/></label>
          <label>Expiry cutoff with timezone <input value={expiry} onChange={e=>setExpiry(e.target.value)}/></label>
          {legs.map((leg, index) => <fieldset key={index}>
            <legend>Leg {index + 1}</legend>
            <label>Right <select value={leg.right} onChange={e=>setLegs(current=>current.map((item,i)=>
              i===index ? {...item, right:e.target.value as typeof leg.right} : item))}>
              <option value="call">Call</option><option value="put">Put</option></select></label>
            <label>Strike <input type="number" min="0.01" step="any" value={leg.strike} onChange={e=>setLegs(current=>
              current.map((item,i)=>i===index?{...item,strike:e.target.value}:item))}/></label>
            <label>Contract quantity (+ long, − short) <input type="number" step="1" value={leg.quantity} onChange={e=>setLegs(current=>
              current.map((item,i)=>i===index?{...item,quantity:e.target.value}:item))}/></label>
            {legs.length>1 && <button type="button" onClick={()=>setLegs(current=>current.filter((_,i)=>i!==index))}>Remove leg</button>}
          </fieldset>)}
          {legs.length<4 && <button type="button" onClick={()=>setLegs(current=>[...current,{right:'put',strike:'',quantity:'1'}])}>Add leg</button>}
        </>}
      </fieldset>
      <fieldset disabled={busy || !loaded}>
        <legend>Model normalization</legend>
        <select aria-label="Count model" value={chosen} onChange={e=>setChosen(e.target.value)}>
          <option value="">Choose a model</option>{models.map(item=>
            <option key={item.id} value={item.id}>{item.id}</option>)}</select>
        {chosen && <label><input type="checkbox" checked={model?.enabled ?? false}
          onChange={e=>edit({ ...(model || defaults(chosen)), enabled: e.target.checked })}/> Include</label>}
        {model && <>
          <label>Formula <select value={model.normalization.method} onChange={e=>edit({ ...model,
            normalization: { ...model.normalization, method: e.target.value as Normalization['method'] } })}>
            <option value="native">Native measurement</option><option value="difference">Measurement − reference</option>
            <option value="relative_difference">Relative difference</option><option value="log2_ratio">Log₂ ratio</option></select></label>
          {model.modelId.endsWith('.ohlc') && <label>Measurement <select value={model.normalization.measurement || 'default'}
            onChange={e=>edit({...model, normalization:{...model.normalization,
              measurement:e.target.value as Normalization['measurement']}})}>
            <option value="default">Terminal close</option><option value="path_first_hit">Sampled stop or target first hit</option>
          </select></label>}
          {model.modelId.endsWith('.quantiles') && <label>Terminal percentile <select value={model.normalization.quantile}
            onChange={e=>edit({...model,normalization:{...model.normalization,quantile:e.target.value as Normalization['quantile']}})}>
            <option value="p10">P10</option><option value="p50">P50</option><option value="p90">P90</option>
          </select></label>}
          <label>Points per unit <input type="number" min="0.001" step="any" value={model.normalization.pointsPerUnit}
            onChange={e=>edit({...model, normalization:{...model.normalization, pointsPerUnit:Number(e.target.value)}})}/></label>
          <label>Relevance weight <input type="number" min="0" step="any" value={model.relevanceWeight}
            onChange={e=>edit({...model, relevanceWeight:Number(e.target.value)})}/></label>
          <label><input type="checkbox" checked={model.timeframes?.includes(timeframe) ?? false}
            onChange={e=>edit({...model, timeframes:e.target.checked?[timeframe]:[]})}/> This timeframe only</label>
          <label><input type="checkbox" checked={model.horizons?.includes(horizon) ?? false}
            onChange={e=>edit({...model, horizons:e.target.checked?[horizon]:[]})}/> This horizon only</label>
          <label><input type="checkbox" checked={model.structures?.includes(structure) ?? false}
            onChange={e=>edit({...model, structures:e.target.checked?[structure]:[]})}/> This structure only</label>
          <details><summary>Reference override</summary>
            <label>Value <input type="number" step="any" value={model.normalization.referenceValue ?? ''}
              onChange={e=>edit({...model,normalization:{...model.normalization,
                referenceValue:e.target.value === '' ? null : Number(e.target.value)}})}/></label>
            <label>Units <input value={model.normalization.referenceUnits || ''}
              onChange={e=>edit({...model,normalization:{...model.normalization,referenceUnits:e.target.value}})}/></label>
            <label>Time basis <input value={model.normalization.referenceTimeBasis || ''}
              onChange={e=>edit({...model,normalization:{...model.normalization,referenceTimeBasis:e.target.value}})}/></label>
          </details>
        </>}
        <button type="button" onClick={()=>void send('configuration')}>Save configuration</button>
        <label><input type="checkbox" checked={historical || includeHistory} disabled={historical}
          onChange={e=>setIncludeHistory(e.target.checked)}/> Include archived cutoffs</label>
        <button type="button" disabled={!symbol || !cutoff || !strategy.trim() || !uses.some(use=>use.enabled)
          || (structure === 'option' && (!instrument || !expiry || !debit || legs.some(leg=>!leg.strike || !Number(leg.quantity))))}
          onClick={()=>void send('preview')}>Preview from saved forecasts</button>
      </fieldset>
      {version && <details><summary>Configuration version</summary><code>{version}</code></details>}
      {result && <TradeCountReadback result={result}/>}
    </>}
  </details>;
}
