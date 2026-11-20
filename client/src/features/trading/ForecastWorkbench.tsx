/**
 * Entity: Trading
 * Relationship: Runs selected forecast components, presents current and historical views, and saves independently selectable and visible layers in named browser setups.
 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { ForecastCandles, forecastDefaults, observedPriceReadout, type Forecast, type ForecastBar } from './KronosForecastPanel';
import { forecastPalette, layerColor } from './ForecastLayers';
import { ForecastModelRow } from './ForecastModelRow';
import type { ChartContext } from './ChartIndicators';
import type { ForecastBandPoint } from './ForecastBands';

type Model = {id:string; family:string; group:string; use:string; task:string; inputs?:string; policy?:string; unavailableReason?:string};
type Bot = {id:string;name:string;rules:string;symbols:string};
type Simulation = {cutoff:string;actual:ForecastBar[];history:ForecastBar[];capital:number;baseline:{endingValue:number};
  conditioned?:{endingValue:number};entryPermitted?:boolean};
export type ComponentResult = {component:string; family:string; use:string; task:string; phase:string; status:string; reason?:string;
  cutoff:string; origin:ForecastBar; targets:string[]; actual:ForecastBar[]; history:ForecastBar[]; seconds:number;
  native?:{label:string; value:unknown; detail:Record<string,unknown>; candles?:Forecast; lines:{timestamp:string;value:number}[][]; bands:ForecastBandPoint[][]; levels:number[]};
  normalized?:{direction?:'BUY'|'SELL'|'NO_TRADE';predictedReturn?:number;variance?:number;regimeProbabilities?:number[]};
  metrics?:{label:string;value:number|null};forecastId?:string};
type Setup = {symbol:string; timeframe:string; horizon:number; models:string[]; visible:string[]; bot?:string; second?:string;
  colors?:Record<string,string>; chartShare?:number};
type Props = {projectId:string;deckId:string;cardId:string;symbol:string;timeframe:string;marketControls?:React.ReactNode;marketPending?:boolean;
  restoreMarket?:(symbol:string,frame:string)=>void};
type State = {status:'queued'|'running'|'complete'|'unavailable'|'error'; result?:ComponentResult; message?:string};
const initial = ['kronos-small.ohlc','bolt.sequence','garch.variance'];
const defaults: Record<string,number> = {'1Hour':12,'2Hour':12,'4Hour':18,'1Day':12,'1Week':5};
const empty:ForecastBar[]=[];
const slot = (id:string,offset:number)=>id+'@'+offset;
const offsets=[0,1,2,3];
const change = (list:string[],id:string) => list.includes(id)?list.filter(v=>v!==id):[...list,id];
const clampShare = (value:number) => Math.min(0.9, Math.max(0.3, value));
const setupColors = (colors?: Record<string,string>) => Object.fromEntries(
  Object.entries(colors || {}).filter(([,color]) => forecastPalette.some(([,value]) => value === color)),
);
async function request(url:string, init?:RequestInit) {
  const response=await applicationFetch(url,{credentials:'include',...init});
  const value=await response.json();
  if(!response.ok) throw new Error(typeof value.detail==='string'?value.detail:value.error || 'Market request failed');
  return value;
}
function readSetups(key:string):Record<string,Setup> {
  try {
    const saved=JSON.parse(localStorage.getItem(key)||'{}');
    return Object.fromEntries(Object.entries(saved).filter(([,v])=>{
      const s=v as Setup;
      return s && typeof s.symbol==='string' && defaults[s.timeframe] && Number.isInteger(s.horizon) && s.horizon>=1 && s.horizon<=64
        && Array.isArray(s.models) && Array.isArray(s.visible);
    })) as Record<string,Setup>;
  } catch {return {};}
}

export default function ForecastWorkbench({projectId,deckId,cardId,symbol,timeframe,marketControls,marketPending,restoreMarket}:Props) {
  const scope=new URLSearchParams({projectId,deckId,cardId}).toString();
  const key='trading.forecast.setups.'+scope;
  const [models,setModels]=useState<Model[]>([]);
  const [selected,setSelected]=useState<string[]>(initial),[visible,setVisible]=useState<string[]>(initial);
  const [focused,setFocused]=useState<string|null>(null), [colors,setColors]=useState<Record<string,string>>({});
  const [chartExpanded,setChartExpanded]=useState(false);
  const [chartShare,setChartShare]=useState(0.75);
  const split=useRef<HTMLDivElement>(null), searchBox=useRef<HTMLInputElement>(null);
  const [drawer,setDrawer]=useState<''|'setups'|'bot'>(''),[search,setSearch]=useState('');
  const [bots,setBots]=useState<Bot[]>([]),[bot,setBot]=useState(''),[second,setSecond]=useState('');
  const [simulations,setSimulations]=useState<Record<number,{status:string;data?:Simulation}>>({});
  const [saved,setSaved]=useState(()=>readSetups(key)),[name,setName]=useState('');
  const [horizon,setHorizon]=useState(String(defaults[timeframe]||5));
  const [view,setView]=useState(0),[results,setResults]=useState<Record<string,State>>({});
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[runKey,setRunKey]=useState('');
  const [observed,setObserved]=useState<ForecastBar[]>(empty),[context,setContext]=useState<ChartContext|null>(null);
  const epoch=useRef(0),pending=useRef<AbortController|null>(null),restoring=useRef(false),priorFrame=useRef(timeframe);
  const list=useMemo(()=>models.filter(m=>selected.includes(m.id)),[models,selected]);
  const scene=useMemo(()=>list.map(m=>results[slot(m.id,view)]?.result).filter((r):r is ComponentResult=>r?.status==='complete'),[list,results,view]);
  const activeFocus=scene.some(result=>result.component===focused)?focused:null;
  const layers=useMemo(()=>scene.filter(r=>activeFocus?r.component===activeFocus:visible.includes(r.component)),[scene,visible,activeFocus]);
  const current=scene[0], primaryResult=layers.find(r=>r.native?.candles);
  const primary=primaryResult?.native?.candles;
  const paletteModels=useMemo(()=>models.filter(m=>(m.family+' '+m.use+' '+m.group).toLowerCase().includes(search.trim().toLowerCase()))
    .sort((a,b)=>Number(initial.includes(b.id))-Number(initial.includes(a.id))),[models,search]);
  const simulation=simulations[view]?.data;
  const end=current?.cutoff || simulation?.cutoff || observed.at(-1)?.availableAfter;
  function clearRun() {
    epoch.current++;pending.current?.abort();pending.current=null;
    setFocused(null);
    setResults({});setSimulations({});setBusy(false);setRunKey('');setView(0);
  }
  useEffect(()=>{
    const ac=new AbortController();
    request('/api/trading/forecast/models?'+scope,{signal:ac.signal}).then(body=>{if(!ac.signal.aborted){setModels(body.models||[]);setBots(body.bots||[]);}})
      .catch(e=>{if(!ac.signal.aborted)setError(e.message);});
    return ()=>ac.abort();
  },[scope]);
  useEffect(()=>{
    clearRun();setError('');setObserved(empty);
    if(priorFrame.current!==timeframe && !restoring.current)setHorizon(String(defaults[timeframe]||5));
    restoring.current=false;priorFrame.current=timeframe;
    const ac=new AbortController();
    if(symbol&&defaults[timeframe]) request('/api/trading/forecast/history?'+scope+'&'+new URLSearchParams({symbol,timeframe}),{signal:ac.signal})
      .then(v=>{if(!ac.signal.aborted){setObserved(v.history||empty);if(v.status!=='available')setError(v.diagnostics||v.status);}})
      .catch(e=>{if(!ac.signal.aborted)setError(e.message);});
    return ()=>{ac.abort();pending.current?.abort();epoch.current++;};
  },[scope,symbol,timeframe]);
  useEffect(()=>{
    const ac=new AbortController();setContext(null);
    if(end) {
      const pref=forecastDefaults(timeframe);
      const params=new URLSearchParams({symbol,timeframe,end,context:'true',currentWindow:pref.currentWindow,higherWindow:pref.higherWindow,profileWindow:pref.profileWindow});
      request('/api/trading/forecast/history?'+scope+'&'+params,{signal:ac.signal}).then(v=>{if(!ac.signal.aborted)setContext(v.chartContext);})
        .catch(e=>{if(!ac.signal.aborted)setError(e.message);});
    }
    return ()=>ac.abort();
  },[scope,symbol,timeframe,end]);
  const run=async()=>{
    if(busy || (!list.length&&!bot))return;
    clearRun();
    const revision=epoch.current, ac=new AbortController();pending.current=ac;setBusy(true);setError('');
    const jobs=offsets.flatMap(offset=>list.map(m=>({id:m.id,offset})));
    setResults(Object.fromEntries(jobs.map(j=>[slot(j.id,j.offset),{status:'queued'}])));
    try {
      const market=await request('/api/trading/forecast/history?'+scope+'&'+new URLSearchParams({symbol,timeframe}),{signal:ac.signal});
      if(epoch.current!==revision)return;
      const cutoff=market.history?.at(-1)?.availableAfter;
      if(!cutoff)throw new Error(market.diagnostics || 'No completed market bar at this cutoff.');
      setObserved(market.history);setRunKey(cutoff);
      const started=new Set<number>(),simulationJobs:Promise<void>[]=[];
      async function simulate(offset:number) {
        if(!bot || !offset || started.has(offset)) return;
        started.add(offset);
        const update=(status:string,data?:Simulation)=>{if(epoch.current===revision)setSimulations(old=>({...old,[offset]:{status,data}}));};
        update('Running');
        try {
          const data=await request('/api/trading/forecast/bot-backtest',{method:'POST',signal:ac.signal,headers:{'Content-Type':'application/json'},
            body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,end:cutoff,horizon:Number(horizon),offset,bot,
              capital:10000,feeBps:0,slippage:0,secondSymbol:second||null})});
          update('Complete',data);
        }catch(e){update(String(e));}
      }
      for(const i of offsets.slice(1))simulationJobs.push(simulate(i));
      const work=async(queue:typeof jobs)=>{
        while(queue.length && epoch.current===revision) {
          const job=queue.shift()!, k=slot(job.id,job.offset);
          setResults(old=>({...old,[k]:{status:'running'}}));
          try {
            const r:ComponentResult=await request('/api/trading/forecast',{method:'POST',signal:ac.signal,headers:{'Content-Type':'application/json'},
              body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,component:job.id,horizon:Number(horizon),end:cutoff,
                operation:job.offset?'backtest':'current',offset:job.offset||1})});
            if(epoch.current!==revision)return;
            const status=r.status==='complete'?'complete':r.status==='unavailable'?'unavailable':'error';
            setResults(old=>({...old,[k]:{status,result:r,message:r.reason}}));
          }catch(e){if(epoch.current===revision)setResults(old=>({...old,[k]:{status:'error',message:String(e)}}));}
        }
      };
      const now=jobs.filter(j=>!j.offset),past=jobs.filter(j=>j.offset);
      await Promise.all([work(now),work(now),work(past),work(past)]);
      await Promise.all(simulationJobs);
    }catch(e){if(epoch.current===revision){setError(String(e));setResults({});}}
    finally{if(epoch.current===revision)setBusy(false);}
  };
  const toggleModel=(id:string)=>{
    if(focused===id)setFocused(null);
    setSelected(previous=>change(previous,id));
  };
  const toggleVisible=(id:string)=>{
    const shown=activeFocus?activeFocus===id:visible.includes(id);
    setFocused(null);
    setVisible(previous=>shown?previous.filter(v=>v!==id):previous.includes(id)?previous:[...previous,id]);
  };
  const apply=(setup:Setup)=>{
    clearRun();restoring.current=setup.timeframe!==timeframe;
    setSelected(setup.models);setVisible(setup.visible);setHorizon(String(setup.horizon));restoreMarket?.(setup.symbol,setup.timeframe);
    setColors(setupColors(setup.colors));setChartShare(Number.isFinite(setup.chartShare)?clampShare(setup.chartShare!):0.75);
    setBot(setup.bot||'');setSecond(setup.second||'');
    setDrawer('');
  };
  const save=()=>{
    const next={...saved,[name.trim()]:{symbol,timeframe,horizon:Number(horizon),models:selected,visible,colors,chartShare,bot,second}};
    try{localStorage.setItem(key,JSON.stringify(next));setSaved(next);setDrawer('');}catch{setError('Setup could not be saved in this browser.');}
  };
  const validH=Number.isInteger(Number(horizon))&&Number(horizon)>=1&&Number(horizon)<=64;
  const history=current?.history||simulation?.history||observed,actual=current?.actual||simulation?.actual||empty;
  const resize=(clientY:number)=>{
    const bounds=split.current?.getBoundingClientRect();
    if(bounds?.height)setChartShare(clampShare((clientY-bounds.top)/bounds.height));
  };
  return <div className={'kronos-panel'+(chartExpanded?' wb-chart-expanded':'')}>
    <div className="forecast-topbar" role="group" aria-label="Forecast workbench controls">
      {marketControls||<span>{symbol} · {timeframe}</span>}
      <label className="wb-horizon">Horizon <input aria-label="Forecast horizon" type="number" min="1" max="64" value={horizon}
        onChange={e=>{clearRun();setHorizon(e.target.value);}} /></label>
      <button onClick={()=>{
        setChartExpanded(false);
        requestAnimationFrame(()=>searchBox.current?.focus());
      }}>Models · {selected.length}</button>
      <button aria-expanded={drawer==='bot'} onClick={()=>setDrawer(drawer==='bot'?'':'bot')}>Bot{bot?' · 1':''}</button>
      <button aria-expanded={drawer==='setups'} onClick={()=>setDrawer(drawer==='setups'?'':'setups')}>Setups</button>
      <button className="forecast-run" disabled={busy||marketPending||!validH||(!list.length&&!bot)||!defaults[timeframe]} onClick={()=>void run()}>{busy?'Running…':'Run'}</button>
    </div>
    {error&&<div className="forecast-error" role="alert">{error}</div>}
    <div className="wb-split" ref={split} style={{ '--wb-chart-weight': `${chartShare}fr`, '--wb-result-weight': `${1-chartShare}fr` } as React.CSSProperties}>
    <ForecastCandles symbol={symbol} timeframe={timeframe} forecast={primary} history={history} actual={actual} overlays={layers}
      colors={colors} primaryColor={primaryResult&&layerColor(primaryResult.component,colors)}
      runKey={[runKey,view,current?.cutoff||simulation?.cutoff||'loading'].join('/')} targets={current?.targets} origin={current?.origin} context={context}
      observedPrice={observedPriceReadout(primary?.history||[],history,actual,'iex')?.description}
      profileMessage={context?.profile.status==='available'?'':context?.profile.reason||'Loading volume profile…'} loadingHistory={!history.length}/>
    {!chartExpanded&&<div className="wb-divider" role="separator" aria-orientation="horizontal" aria-label="Resize chart and model palette"
      aria-valuemin={30} aria-valuemax={90} aria-valuenow={Math.round(chartShare*100)} tabIndex={0}
      onPointerDown={event=>{
        if(event.button!==0)return;
        event.currentTarget.setPointerCapture(event.pointerId);
        resize(event.clientY);
      }}
      onPointerMove={event=>{if(event.currentTarget.hasPointerCapture(event.pointerId))resize(event.clientY);}}
      onKeyDown={event=>{
        const delta=event.key==='ArrowDown'?0.04:event.key==='ArrowUp'?-0.04:0;
        if(delta){event.preventDefault();setChartShare(previous=>clampShare(previous+delta));}
      }}><span /></div>}
    <div className="wb-results">
      <div className="wb-panel-handle">
        <button aria-expanded={!chartExpanded} aria-controls="forecast-model-results" onClick={()=>setChartExpanded(!chartExpanded)}>
          {chartExpanded?'▴ Show model results':'▾ Expand chart'}</button>
        <span>{layers.length} on chart · {list.length} selected</span>
      </div>
      <div id="forecast-model-results" hidden={chartExpanded}>
      <header><strong>Forecast models</strong><input aria-label="Find a model" ref={searchBox} placeholder="Find a model"
        value={search} onChange={event=>setSearch(event.target.value)}/>
        <select aria-label="Forecast view" value={view} onChange={e=>setView(Number(e.target.value))}><option value={0}>Current</option>
          {offsets.slice(1).map(n=>{const r=list.map(m=>results[slot(m.id,n)]?.result).find(v=>v?.status==='complete');
            const stamp=r?.cutoff||simulations[n]?.data?.cutoff;
            return <option key={n} value={n} disabled={!stamp}>Backtest · {stamp?.slice(0,16).replace('T',' ')||n+' window'+(n===1?'':'s')+' back'}</option>;})}</select>
      </header>
      {bot&&<div className="wb-bot"><strong>{bots.find(b=>b.id===bot)?.name}</strong>
        {offsets.slice(1).map(i=>{const s=simulations[i];return <div key={i}>Window {i} · {s?.status||'Waiting'}
          {s?.data&&<span> · Bot alone {((s.data.baseline.endingValue/s.data.capital-1)*100).toFixed(2)}%
            {s.data.conditioned&&` · With forecast ${((s.data.conditioned.endingValue/s.data.capital-1)*100).toFixed(2)}%`}</span>}</div>;})}</div>}
      {paletteModels.map(m=>{
        const state=results[slot(m.id,0)],past=offsets.slice(1).map(i=>results[slot(m.id,i)]);
        const done=past.filter(s=>s?.status==='complete').length,failed=past.filter(s=>s?.status==='error'||s?.status==='unavailable');
        const inspected=results[slot(m.id,view)], r=inspected?.result;
        return <ForecastModelRow key={m.id} name={m.family} use={m.use} task={m.task} color={layerColor(m.id,colors)}
          result={r} status={state|| (m.unavailableReason?{status:'unavailable',message:m.unavailableReason}:undefined)}
          complete={done} windows={offsets.length-1} failed={failed.length} started={!!state}
          selected={selected.includes(m.id)} shown={activeFocus?activeFocus===m.id:visible.includes(m.id)}
          focused={activeFocus===m.id} canFocus={selected.includes(m.id)&&r?.status==='complete'&&!!r.native}
          onSelect={()=>toggleModel(m.id)} onShow={()=>toggleVisible(m.id)}
          onFocus={()=>setFocused(previous=>previous===m.id?null:m.id)}
          onColor={color=>setColors(previous=>({...previous,[m.id]:color}))}
          settings={<dl className="wb-profile">
            <dt>Output</dt><dd>{m.use}</dd><dt>Horizon</dt><dd>{horizon} bars · shared run setting</dd>
            {m.inputs&&<><dt>Inputs</dt><dd>{m.inputs}</dd></>}
            {m.policy&&<><dt>Profile</dt><dd>{m.policy} · fixed</dd></>}
            {m.unavailableReason&&<><dt>Availability</dt><dd>{m.unavailableReason}</dd></>}
          </dl>}>
            {view!==0&&state?.result?.native&&<p>Current forecast · {state.result.native.label}</p>}
            <div>{r?.native?.label || inspected?.message || m.unavailableReason || 'Awaiting forecast.'}
              {r?.normalized?.predictedReturn!==undefined&&r.actual.length>0&&r.origin.close&&r.actual.at(-1)?.close!=null&&
                <p>Predicted {(r.normalized.predictedReturn*100).toFixed(2)}% · realized {((r.actual.at(-1)!.close!/r.origin.close-1)*100).toFixed(2)}%</p>}
              {r?.task==='direction'&&Array.isArray(r.native?.value)&&r.native.value.length===3&&
                <p>{r.native.value.map((value,index)=>['Sell','No trade','Buy'][index]+' '+(value*100).toFixed(1)+'%').join(' · ')}</p>}
              {r?.metrics&&<p>{r.metrics.label} {r.metrics.value?.toPrecision(4)??'—'}</p>}
              {r?.origin&&<p>{r.cutoff} · {r.targets.length} bars · {r.seconds}s</p>}
              {r?.task==='variance'&&<p>Per-bar volatility · band centered on last observed close.</p>}
              {failed.length>0&&<p>{failed[0]?.message}</p>}
              {r?.native?.detail&&Object.keys(r.native.detail).length>0&&
                <details><summary>Native details</summary><pre>{JSON.stringify(r.native.detail,null,2)}</pre></details>}
            </div>
        </ForecastModelRow>;
      })}
      {!paletteModels.length&&models.length>0&&<p>No matching models.</p>}
      </div>
    </div>
    </div>
    {drawer&&<aside className="forecast-detail forecast-detail-compact" aria-label={drawer==='bot'?'Bot library':'Saved setups'}>
      <header><strong>{drawer==='bot'?'Bot library':'Setups'}</strong><button aria-label="Close drawer" onClick={()=>setDrawer('')}>×</button></header>
      {drawer==='bot'?<><label>Historical strategy <select aria-label="Historical strategy" value={bot} onChange={e=>{clearRun();setBot(e.target.value);}}>
        <option value="">Forecasts only</option>{bots.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
        {bot&&<><p>{bots.find(b=>b.id===bot)?.rules}</p><p>Daily · $10,000 simulated · zero fees and slippage.</p></>}
        {bot==='momentum_rotation'&&<label>Second ticker<input value={second} onChange={e=>{clearRun();setSecond(e.target.value.toUpperCase());}}/></label>}
        </>:
        <><p>US equities · saved in this browser</p>{Object.entries(saved).map(([n,s])=><button key={n} onClick={()=>{setName(n);apply(s);}}>{n} · {s.symbol} · {s.timeframe}</button>)}
          <label>Setup name<input value={name} onChange={e=>setName(e.target.value)}/></label>
          <button disabled={!name.trim()||!validH} onClick={save}>Save setup</button></>}
    </aside>}
  </div>;
}
