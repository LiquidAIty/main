/**
 * Entity: Trading
 * Relationship: Runs the chosen forecast and backtest operations, displays results for one cutoff, and saves model-layer setups.
 */
import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { ForecastCandles, forecastDefaults, observedPriceReadout, type Forecast, type ForecastBar } from './KronosForecastPanel';
import { detailLayerShown, forecastPalette, layerColor, type ForecastDetailLayer, type ForecastDisplay } from './ForecastLayers';
import { ForecastModelRow } from './ForecastModelRow';
import { TradingBotPanel, botRunParameters, botTemplate, defaultBotDisplay, type Bot, type BotDisplay, type BotStrategy,
  type IndicatorDefinition, type SimulationState } from './TradingBotPanel';
import { inspectForecastCandle } from './ForecastMiniVisual';
import type { ChartContext, MarketEvidence } from './ChartIndicators';
import type { ForecastBandPoint } from './ForecastBands';
import { CountReadback, emptyCountSetup, type CountResult, type CountSetup } from './DirectionalCountPanel';

type Model = {id:string; family:string; group:string; use:string; task:string; inputs?:string; policy?:string; unavailableReason?:string;
  directionalAdapter?:string|null; directionalFamily?:string};
export type ComponentResult = {component:string; family:string; use:string; task:string; phase:string; status:string; reason?:string;
  cutoff:string; origin:ForecastBar; targets:string[]; actual:ForecastBar[]; history:ForecastBar[]; seconds:number;
  native?:{label:string; value:unknown; detail:Record<string,unknown>; candles?:Forecast; lines:{timestamp:string;value:number}[][]; bands:ForecastBandPoint[][]; levels:number[]};
  normalized?:{direction?:'BUY'|'SELL'|'NO_TRADE';predictedReturn?:number;variance?:number;regimeProbabilities?:number[];
    outcome?:string;probabilities?:Record<string,number>};
  metrics?:{label:string;value:number|null};forecastId?:string;
  questionOutcome?:{label:string|null;firstHitBar?:number|null}};
type JevInputs = {benchmark:string; lower:string; upper:string};
type Setup = {symbol:string; timeframe:string; horizon:number; models:string[]; visible:string[]; bot?:string; second?:string;
  colors?:Record<string,string>; chartShare?:number; display?:ForecastDisplay; botSettings?:Record<string,string>;
  botDisplay?:BotDisplay; modelReplays?:boolean; botStrategy?:BotStrategy; directionalCount?:CountSetup;
  qualifyForecasts?: boolean; qualificationWindows?:number; jevInputs?:JevInputs;
  priceLevels?:'custom'|'evidence'|'both'; showTape?:boolean};
type Props = {projectId:string;deckId:string;cardId:string;setupCardId?:string;backtestEnabled?:boolean;symbol:string;timeframe:string;marketControls?:React.ReactNode;marketPending?:boolean;
  paperPosition?: boolean;
  onCurrentCount?:(result:CountResult|null)=>void;
  restoreMarket?:(symbol:string,frame:string)=>void};
type State = {status:'queued'|'running'|'complete'|'unavailable'|'error'; result?:ComponentResult; message?:string};
type SavedRun = {workbenchRunId:string;status:string;unresolvedSlots?:string[];directionalCounts?:Record<string,CountResult>;
  forecastQualifications?:{component:string;status:string;coverage:number;score?:number;baselineScore?:number;
    heldOutCases?:number; metric?:string; calibrationWeight?:number; rawScore?:number; reason?:string}[]};
const initial = ['kronos-small.ohlc','bolt.sequence','garch.variance'];
const defaults: Record<string,number> = {'1Hour':12,'2Hour':12,'4Hour':18,'1Day':12,'1Week':5};
const empty:ForecastBar[]=[];
const slot = (id:string,offset:number)=>id+'@'+offset;
const backtestOffsets=[1,2,3];
const jevQualificationOffsets=Array.from({length:16},(_,index)=>index+1);
const defaultJevInputs={benchmark:'SPY',lower:'',upper:''};
const defaultChartShare=0.62;
const change = (list:string[],id:string) => list.includes(id)?list.filter(v=>v!==id):[...list,id];
const clampShare = (value:number) => Math.min(0.9, Math.max(0.3, value));
const setupColors = (colors?: Record<string,string>) => Object.fromEntries(
  Object.entries(colors || {}).filter(([,color]) => forecastPalette.some(([,value]) => value === color)),
);
const layerNames: Record<ForecastDetailLayer,string> = {
  candles:'Candles', mean:'Mean close', path:'Price path', uncertainty:'Uncertainty band', samples:'Sampled paths',
};
function runSummary(states: {status:State['status']}[],unrecorded=0) {
  if (!states.length && !unrecorded) return 'Not run';
  const complete=states.filter(state=>state.status==='complete').length;
  const unsuccessful=states.filter(state=>state.status==='error'||state.status==='unavailable').length;
  const running=complete+unsuccessful<states.length;
  return [running?'Running':null,`${complete}/${states.length+unrecorded} complete`,unrecorded?`${unrecorded} unrecorded`:null,
    unsuccessful?`${unsuccessful} unsuccessful`:null].filter(Boolean).join(' · ');
}
function displayLayers(model: Model, result?: ComponentResult): ForecastDetailLayer[] {
  const projection = result?.native?.candles?.chart;
  if(projection?.status==='available'){
    const available:ForecastDetailLayer[]=[];
    if(projection.candles?.length)available.push('candles');
    if(projection.steps.length)available.push('mean');
    if(projection.steps.length&&projection.steps.every(step=>Number.isFinite(step.p10)&&Number.isFinite(step.p90)&&step.p10<=step.p90))
      available.push('uncertainty');
    if(projection.trajectories.length)available.push('samples');
    return available;
  }
  if(model.task==='ohlc'&&!result?.native)return ['candles','mean','uncertainty','samples'];
  const available: ForecastDetailLayer[]=[];
  if(result?.native?.lines.length)available.push('path');
  if(model.task==='variance'||result?.native?.bands.length)available.push('uncertainty');
  return available;
}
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

export default function ForecastWorkbench({projectId,deckId,cardId,setupCardId=cardId,backtestEnabled=true,symbol,timeframe,marketControls,marketPending,restoreMarket,paperPosition=false,onCurrentCount}:Props) {
  const scope=new URLSearchParams({projectId,deckId,cardId}).toString();
  const key='trading.forecast.setups.'+new URLSearchParams({projectId,deckId,cardId:setupCardId});
  const [models,setModels]=useState<Model[]>([]);
  const [selected,setSelected]=useState<string[]>(initial),[visible,setVisible]=useState<string[]>(initial);
  const [focused,setFocused]=useState<string|null>(null), [colors,setColors]=useState<Record<string,string>>({});
  const [display,setDisplay]=useState<ForecastDisplay>({});
  const [directionalCount,setDirectionalCount]=useState<CountSetup>(emptyCountSetup);
  const [liveCount,setLiveCount]=useState<CountResult|null>(null);
  const [countRefresh,setCountRefresh]=useState(0);
  const [qualifyForecasts,setQualifyForecasts]=useState(false);
  const [jevInputs,setJevInputs]=useState<JevInputs>(defaultJevInputs);
  const [priceLevels,setPriceLevels]=useState<NonNullable<Setup['priceLevels']>>('custom');
  const [showTape,setShowTape]=useState(false);
  const [marketEvidence,setMarketEvidence]=useState<MarketEvidence|null>(null);
  const [countPreview,setCountPreview]=useState<Record<string,CountResult>|null>(null);
  const countRequest=useRef(0);
  const [countOpen,setCountOpen]=useState(false);
  const [evidenceId,setEvidenceId]=useState(''),[countMessage,setCountMessage]=useState('');
  const [externalCount,setExternalCount]=useState<Record<string,CountResult>|null>(null);
  const [chartExpanded,setChartExpanded]=useState(false);
  const [inspectionTime,setInspectionTime]=useState<number|null>(null);
  const [chartShare,setChartShare]=useState(defaultChartShare);
  const split=useRef<HTMLDivElement>(null), searchBox=useRef<HTMLInputElement>(null), modelList=useRef<HTMLDivElement>(null);
  const [setupsOpen,setSetupsOpen]=useState(false),[search,setSearch]=useState('');
  const [panel,setPanel]=useState<'models'|'bots'>('models');
  const [bots,setBots]=useState<Bot[]>([]),[bot,setBot]=useState(''),[second,setSecond]=useState('');
  const [indicators,setIndicators]=useState<IndicatorDefinition[]>([]),[examples,setExamples]=useState<string[]>([]);
  const [botSettings,setBotSettings]=useState<Record<string,string>>({});
  const [botDisplay,setBotDisplay]=useState<BotDisplay>(defaultBotDisplay);
  const [botStrategy,setBotStrategy]=useState<BotStrategy>(()=>botTemplate());
  const [compareBot,setCompareBot]=useState(false);
  const [modelReplays,setModelReplays]=useState(false);
  const [simulations,setSimulations]=useState<Record<number,SimulationState>>({});
  const [saved,setSaved]=useState(()=>readSetups(key)),[name,setName]=useState('');
  const [horizon,setHorizon]=useState(String(defaults[timeframe]||5));
  const [view,setView]=useState(0),[results,setResults]=useState<Record<string,State>>({});
  const [includeForecast,setIncludeForecast]=useState(true),[includeBacktest,setIncludeBacktest]=useState(true);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const [runReceipt,setRunReceipt]=useState<SavedRun|null>(null);
  const [runRetention,setRunRetention]=useState('');
  const [observed,setObserved]=useState<ForecastBar[]>(empty),[context,setContext]=useState<ChartContext|null>(null);
  const [historyPending,setHistoryPending]=useState(false),[profilePending,setProfilePending]=useState(false);
  const epoch=useRef(0),pending=useRef<AbortController|null>(null),restoring=useRef(false),priorFrame=useRef(timeframe);
  const list=useMemo(()=>models.filter(m=>selected.includes(m.id)),[models,selected]);
  const activeBot=bots.find(item=>item.id===bot);
  const directions=list.filter(model=>['direction','return','sequence','ohlc'].includes(model.task))
    .map(model=>({id:model.id,name:model.family+' · '+model.use}));
  const viewResults=useMemo(()=>list.map(m=>results[slot(m.id,view)]?.result)
    .filter((r):r is ComponentResult=>r?.status==='complete'),[list,results,view]);
  const simulation=simulations[view]?.data;
  const botChart=useMemo(()=>compareBot&&simulation?.conditioned?{...simulation,baseline:simulation.conditioned}:simulation,
    [simulation,compareBot]);
  const viewCutoff=simulation?.cutoff||viewResults[0]?.cutoff;
  const scene=useMemo(()=>viewResults.filter(result=>result.cutoff===viewCutoff ||
    Date.parse(result.cutoff)===Date.parse(viewCutoff||'')),[viewResults,viewCutoff]);
  const current=scene[0];
  const activeFocus=scene.some(result=>result.component===focused)?focused:null;
  const layers=useMemo(()=>scene.filter(r=>activeFocus?r.component===activeFocus:visible.includes(r.component)),[scene,visible,activeFocus]);
  const shownModels=useMemo(()=>new Set(layers.map(r=>r.component)),[layers]);
  const inspector=useMemo(()=>inspectionTime===null?[]:layers.flatMap(result=>{
    const value=inspectForecastCandle(result,inspectionTime);
    return value?[{id:result.component,name:result.family,value}]:[];
  }),[layers,inspectionTime]);
  const paletteModels=useMemo(()=>models.filter(m=>(m.family+' '+m.use+' '+m.group).toLowerCase().includes(search.trim().toLowerCase()))
    .sort((a,b)=>Number(initial.includes(b.id))-Number(initial.includes(a.id))),[models,search]);
  const end=viewCutoff || (view===0?observed.at(-1)?.availableAfter:undefined);
  const indicatorCutoff=observed.at(-1)?.availableAfter;
  const runForecast=(!backtestEnabled||includeForecast)&&list.length>0;
  const botRequested=backtestEnabled&&includeBacktest&&!!bot;
  const secondTicker=second.trim().toUpperCase();
  const entryForecast=botStrategy.forecast;
  const botIssue=!botRequested?'':!activeBot?'Selected bot is unavailable.'
    :timeframe!=='1Day'?'The selected bot requires the daily timeframe.'
    :((activeBot.secondTicker||bot==='momentum_rotation')&&(!secondTicker||secondTicker===symbol.trim().toUpperCase()))?'Choose a different second ticker.'
    :(entryForecast?.kind==='direction_agrees'&&!directions.some(model=>model.id===entryForecast.component))?'Select the bot’s entry forecast.'
    :((entryForecast?.kind==='signed_count'||botStrategy.positionCount)&&!directionalCount.enabled)
      ?'Enable Count in Forecast Models.'
    :(entryForecast?.kind==='signed_count'&&!entryForecast.onUnavailable)?'Choose a missing Count policy.':'';
  const runBot=botRequested&&!botIssue;
  const runModelBacktest=backtestEnabled&&includeBacktest&&list.length>0&&(!bot||modelReplays);
  const runBacktest=runBot||runModelBacktest;
  const qualifiesJev=qualifyForecasts&&runModelBacktest&&!runBot&&list.some(model=>model.id.startsWith('jev.'));
  const historicalOffsets=(component:string)=>qualifiesJev&&component.startsWith('jev.')?jevQualificationOffsets:backtestOffsets;
  useEffect(()=>{
    const ac=new AbortController();
    setLiveCount(null);
    onCurrentCount?.(null);
    if((!backtestEnabled||directionalCount.enabled||countOpen)&&indicatorCutoff&&symbol
      &&Number.isInteger(Number(horizon))&&Number(horizon)>=1&&Number(horizon)<=64){
      request('/api/trading/forecast/current-count',{method:'POST',headers:{'Content-Type':'application/json'},signal:ac.signal,
        body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,horizon:Number(horizon),cutoff:indicatorCutoff,setup:directionalCount,
          ...(paperPosition&&timeframe==='1Day'?{paperPosition:true}:{})})})
        .then(value=>{if(!ac.signal.aborted){setLiveCount(value);onCurrentCount?.(value);}})
        .catch(()=>{if(!ac.signal.aborted)setLiveCount(null);});
    }
    return ()=>ac.abort();
  },[projectId,deckId,cardId,symbol,timeframe,horizon,indicatorCutoff,directionalCount,results,backtestEnabled,countOpen,countRefresh,paperPosition,onCurrentCount]);
  const entries=Object.entries(results);
  const unrecorded=(runReceipt?.unresolvedSlots||[]).filter(key=>!results[key] &&
    !(key.startsWith('bot@') && simulations[Number(key.slice(4))]));
  const forecastStatus=runSummary(entries.filter(([key])=>key.endsWith('@0')).map(([,state])=>state),unrecorded.filter(key=>key.endsWith('@0')).length);
  const backtestStatus=runSummary([...entries.filter(([key])=>!key.endsWith('@0')).map(([,state])=>state),...Object.values(simulations)],unrecorded.filter(key=>!key.endsWith('@0')).length);
  function clearRun() {
    epoch.current++;pending.current?.abort();pending.current=null;
    setFocused(null);
    setInspectionTime(null);
    setResults({});setSimulations({});setBusy(false);setView(0);setCompareBot(false);setError('');
    setRunReceipt(null);setRunRetention('');
  }
  function clearBacktest() {
    if(pending.current){clearRun();return;}
    epoch.current++;
    setResults(previous=>Object.fromEntries(Object.entries(previous).filter(([key])=>key.endsWith('@0'))));
    setSimulations({});setCompareBot(false);setError('');setRunReceipt(null);
    if(view!==0){setView(0);setFocused(null);setInspectionTime(null);}
  }
  useEffect(()=>{
    const ac=new AbortController();
    request('/api/trading/forecast/models?'+scope,{signal:ac.signal}).then(body=>{
      if(!ac.signal.aborted){
        setModels(body.models||[]);setBots(body.bots||[]);
        setIndicators(body.indicators||[]);setExamples(body.shippedBotExamples||[]);
      }
    })
      .catch(e=>{if(!ac.signal.aborted)setError(e.message);});
    return ()=>ac.abort();
  },[scope]);
  useLayoutEffect(()=>{
    clearRun();setError('');setObserved(empty);
    if(priorFrame.current!==timeframe && !restoring.current)setHorizon(String(defaults[timeframe]||5));
    restoring.current=false;priorFrame.current=timeframe;
    const ac=new AbortController();
    const validMarket=!!symbol&&!!defaults[timeframe];
    setHistoryPending(validMarket);
    if(validMarket) request('/api/trading/forecast/history?'+scope+'&'+new URLSearchParams({symbol,timeframe}),{signal:ac.signal})
      .then(v=>{if(!ac.signal.aborted){setObserved(v.history||empty);if(v.status!=='available')setError(v.diagnostics||v.status);}})
      .catch(e=>{if(!ac.signal.aborted)setError(e.message);})
      .finally(()=>{if(!ac.signal.aborted)setHistoryPending(false);});
    return ()=>{ac.abort();pending.current?.abort();epoch.current++;};
  },[scope,symbol,timeframe]);
  useLayoutEffect(()=>{
    const ac=new AbortController();setContext(null);
    setProfilePending(!!end);
    if(end) {
      const pref=forecastDefaults(timeframe);
      const params=new URLSearchParams({symbol,timeframe,end,context:'true',currentWindow:pref.currentWindow,higherWindow:pref.higherWindow,profileWindow:pref.profileWindow});
      request('/api/trading/forecast/history?'+scope+'&'+params,{signal:ac.signal}).then(v=>{if(!ac.signal.aborted)setContext(v.chartContext);})
        .catch(e=>{if(!ac.signal.aborted)setError(e.message);})
        .finally(()=>{if(!ac.signal.aborted)setProfilePending(false);});
    }
    return ()=>ac.abort();
  },[scope,symbol,timeframe,end]);
  useEffect(()=>{
    const ac=new AbortController();
    setMarketEvidence(null);
    if(end&&priceLevels!=='custom'&&(view===0||showTape)) {
      const params=new URLSearchParams({symbol,timeframe,end,options:String(view===0),tape:String(showTape)});
      request('/api/trading/forecast/market-evidence?'+scope+'&'+params,{signal:ac.signal})
        .then(value=>{if(!ac.signal.aborted)setMarketEvidence(value);})
        .catch(error=>{if(!ac.signal.aborted)setMarketEvidence({cutoff:end,options:{status:'unavailable',levels:[],reason:String(error)}});});
    }
    return ()=>ac.abort();
  },[end,scope,symbol,timeframe,view,priceLevels,showTape]);
  const captureSetup=():Setup=>({symbol,timeframe,horizon:Number(horizon),models:selected,visible,colors,chartShare,display,
    bot,second,botSettings,botDisplay,modelReplays,botStrategy,directionalCount,priceLevels,showTape,
    qualifyForecasts:qualifyForecasts&&runModelBacktest&&!runBot,jevInputs,
    ...(qualifiesJev?{qualificationWindows:jevQualificationOffsets.length}:{})});
  const editCount=(next:CountSetup)=>{
    countRequest.current++;
    setDirectionalCount(next);setCountPreview(null);setCountMessage('');
  };
  const activeCountModels=directionalCount.selection==='selected'
    ?directionalCount.models.map(use=>use.component)
    :directionalCount.familyPolicy==='one-per-family'?Object.values(liveCount?.representatives||{})
      :liveCount?.votes.filter(row=>row.qualification?.status==='PASS').map(row=>row.component)||[];
  const readCount=async(preview:boolean)=>{
    const id=preview?runReceipt?.workbenchRunId:evidenceId.trim();
    if(!id)return;
    const token=++countRequest.current;
    setCountMessage('');
    if(!preview)setExternalCount(null);
    try{
      const path='/api/trading/forecast/workbench-runs/'+encodeURIComponent(id);
      if(preview) {
        const data=await request(path+'/count',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({projectId,deckId,cardId,setup:directionalCount})});
        if(token===countRequest.current)setCountPreview(data);
      } else {
        const saved:SavedRun=await request(path+'?'+scope+'&summary=true');
        if(token===countRequest.current)setExternalCount(saved.directionalCounts||{});
      }
    }catch(e){if(token===countRequest.current)setCountMessage(String(e));}
  };
  const run=async()=>{
    if(pending.current || (!runForecast&&!runBacktest))return;
    const revision=++epoch.current, ac=new AbortController();
    const isCurrent=()=>epoch.current===revision&&!ac.signal.aborted;
    pending.current=ac;setBusy(true);setError('');
    countRequest.current++;
    setRunReceipt(null);setRunRetention('');setCountPreview(null);setExternalCount(null);
    setFocused(null);setInspectionTime(null);setView(runForecast?0:backtestOffsets[0]);
    const jobs=list.flatMap(model=>[...(runForecast?[0]:[]),...(runModelBacktest?historicalOffsets(model.id):[])]
      .map(offset=>({id:model.id,offset})));
    const modelKeys=jobs.map(job=>slot(job.id,job.offset));
    const simulationOffsets=runBot?backtestOffsets:[];
    const strategy={...botStrategy,
      ...(entryForecast?.kind==='signed_count'?{forecast:{...entryForecast,setup:directionalCount}}:{}),
      ...(botStrategy.positionCount?{positionCount:{...botStrategy.positionCount,setup:directionalCount}}:{})};
    const botInputs=runBot?{...botRunParameters(activeBot,botSettings,strategy),
      secondSymbol:second||null,forecastComponents:list.map(model=>model.id)}:null;
    setResults(previous=>({
      ...Object.fromEntries(Object.entries(previous).filter(([key])=>key.endsWith('@0')?!runForecast:!runBacktest)),
      ...Object.fromEntries(modelKeys.map(key=>[key,{status:'queued'} as State])),
    }));
    if(runBot){setSimulations(Object.fromEntries(simulationOffsets.map(offset=>[offset,{status:'queued'}])));setCompareBot(false);}
    try {
      const market=await request('/api/trading/forecast/history?'+scope+'&'+new URLSearchParams({symbol,timeframe}),{signal:ac.signal});
      if(!isCurrent())return;
      const cutoff=market.history?.at(-1)?.availableAfter;
      if(!cutoff)throw new Error(market.diagnostics || 'No completed market bar at this cutoff.');
      setObserved(market.history);
      if(runForecast&&directionalCount.enabled){
        const count:CountResult|null=await request('/api/trading/forecast/current-count',{method:'POST',signal:ac.signal,
          headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,
            horizon:Number(horizon),cutoff,setup:directionalCount})}).catch(error=>{
              if(isCurrent())setCountMessage(`Count unavailable. ${error instanceof Error?error.message:String(error)}`);
              return null;
            });
        if(!isCurrent())return;
        const representatives=new Set(Object.values(count?.representatives||{}));
        for(const vote of count?.votes||[]){
          if(vote.qualification?.status!=='PASS'||vote.component.startsWith('jev.')||vote.admitted||
            (directionalCount.familyPolicy==='one-per-family'&&!representatives.has(vote.component))||
            (directionalCount.selection==='selected'&&!directionalCount.models.some(use=>use.component===vote.component))||
            jobs.some(job=>job.offset===0&&job.id===vote.component))continue;
          jobs.push({id:vote.component,offset:0});
        }
      }
      let runId:string|undefined;
      try{
        const receipt:SavedRun=await request('/api/trading/forecast/workbench-runs',{method:'POST',signal:ac.signal,
          headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,
            horizon:Number(horizon),end:cutoff,current:jobs.filter(job=>job.offset===0).map(job=>job.id),
            historical:runModelBacktest?list.map(model=>model.id):[],bot:runBot?bot:null,botInputs,setup:captureSetup()})});
        if(!isCurrent())return;
        runId=receipt.workbenchRunId;
      }catch{if(isCurrent())setRunRetention('Run history unavailable. Results can still be inspected here.');}
      if(!isCurrent())return;
      async function simulate(offset:number) {
        const update=(state:SimulationState)=>{if(isCurrent())setSimulations(old=>isCurrent()?{...old,[offset]:state}:old);};
        update({status:'running'});
        try {
          const data=await request('/api/trading/forecast/bot-backtest',{method:'POST',signal:ac.signal,headers:{'Content-Type':'application/json'},
            body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,end:cutoff,horizon:Number(horizon),offset,bot,
              ...botInputs,workbenchRunId:runId})});
          if(isCurrent()&&data.runRetention==='unconfirmed')setRunRetention('Some run results could not be retained.');
          update({status:'complete',data});
        }catch(e){update({status:'error',message:String(e)});}
      }
      const work=async(queue:typeof jobs)=>{
        while(queue.length && isCurrent()) {
          const job=queue.shift()!, k=slot(job.id,job.offset);
          setResults(old=>isCurrent()?{...old,[k]:{status:'running'}}:old);
          try {
            const r:ComponentResult=await request('/api/trading/forecast',{method:'POST',signal:ac.signal,headers:{'Content-Type':'application/json'},
              body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,component:job.id,horizon:Number(horizon),end:cutoff,
                operation:job.offset?'backtest':'current',offset:job.offset||1,workbenchRunId:runId,
                ...(job.id==='jev.relative'?{benchmark:jevInputs.benchmark}:{}),
                ...(job.id==='jev.barrier'&&(jevInputs.lower||jevInputs.upper)
                  ?{levels:{lower:Number(jevInputs.lower),upper:Number(jevInputs.upper)}}:{})})});
            if(!isCurrent())return;
            if((r as ComponentResult & {runRetention?:string}).runRetention==='unconfirmed')setRunRetention('Some run results could not be retained.');
            const status=r.status==='complete'?'complete':r.status==='unavailable'?'unavailable':'error';
            setResults(old=>isCurrent()?{...old,[k]:{status,result:r,message:r.reason}}:old);
          }catch(e){if(isCurrent())setResults(old=>isCurrent()?{...old,[k]:{status:'error',message:String(e)}}:old);}
        }
      };
      const now=jobs.filter(j=>!j.offset),past=jobs.filter(j=>j.offset);
      await Promise.all([work(now),work(now),work(past),work(past),...simulationOffsets.map(simulate)]);
      if(runId && isCurrent()){
        try{
          const saved=await request('/api/trading/forecast/workbench-runs/'+encodeURIComponent(runId)+'?'+scope+'&summary=true',{signal:ac.signal});
          if(isCurrent())setRunReceipt(saved);
        }catch{
          if(isCurrent())setRunRetention('Saved run status could not be confirmed.');
        }
      }
    }catch(e){
      if(!isCurrent())return;
      const message=String(e);
      setError(message);
      setResults(previous=>({...previous,...Object.fromEntries(modelKeys.map(key=>[key,{status:'error',message} as State]))}));
      if(simulationOffsets.length)setSimulations(Object.fromEntries(simulationOffsets.map(offset=>[offset,{status:'error',message}])));
    }finally{
      if(isCurrent()){pending.current=null;setBusy(false);}
    }
  };
  const toggleModel=(id:string)=>{
    clearRun();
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
    setColors(setupColors(setup.colors));setChartShare(Number.isFinite(setup.chartShare)?clampShare(setup.chartShare!):defaultChartShare);
    setDisplay(setup.display||{});
    editCount(setup.directionalCount||emptyCountSetup);
    setQualifyForecasts(setup.qualifyForecasts===true);
    setJevInputs(setup.jevInputs||defaultJevInputs);
    setPriceLevels(setup.priceLevels||'custom');
    setShowTape(setup.showTape===true);
    setBot(setup.bot||'');setSecond(setup.second||'');
    setBotSettings(setup.botSettings||{});setBotDisplay({...defaultBotDisplay,...setup.botDisplay});setModelReplays(setup.modelReplays===true);
    setBotStrategy(setup.botStrategy||botTemplate(bots.find(item=>item.id===setup.bot)?.template));
    setSetupsOpen(false);
  };
  const save=()=>{
    const next={...saved,[name.trim()]:captureSetup()};
    try{localStorage.setItem(key,JSON.stringify(next));setSaved(next);setSetupsOpen(false);}catch{setError('Setup could not be saved in this browser.');}
  };
  const validH=Number.isInteger(Number(horizon))&&Number(horizon)>=1&&Number(horizon)<=64;
  const history=current?.history||simulation?.history||(view===0?observed:empty),actual=current?.actual||simulation?.actual||empty;
  const loadingHistory=view===0?historyPending:[...list.map(model=>results[slot(model.id,view)]),simulations[view]]
    .some(state=>state?.status==='queued'||state?.status==='running');
  const profileMessage=context?.profile.status==='available'?'':context?.profile.reason
    ||(profilePending||(!end&&loadingHistory)?'Loading volume profile…':'Volume profile unavailable');
  const targets=useMemo(()=>current?.targets||simulation?.actual.map(bar=>bar.timestamp),[current,simulation]);
  const displayedContext=useMemo(()=>context&&marketEvidence&&Date.parse(marketEvidence.cutoff)===Date.parse(end||'')?
    {...context,marketEvidence}:context,[context,marketEvidence,end]);
  function openPanel(next:'models'|'bots') {
    setPanel(next);setChartExpanded(false);
    if(next==='models'){
      setSearch('');
      requestAnimationFrame(()=>{
        if(modelList.current)modelList.current.scrollTop=0;
        searchBox.current?.focus();
      });
    }
  }
  const resize=(clientY:number)=>{
    const bounds=split.current?.getBoundingClientRect();
    if(bounds?.height)setChartShare(clampShare((clientY-bounds.top)/bounds.height));
  };
  const evidenceSummary=runRetention ? <p role="status">{runRetention}</p>
    : runReceipt && runReceipt.status!=='completed' ? <p role="status">Saved run is {runReceipt.status}.</p> : null;
  return <div className={'kronos-panel'+(chartExpanded?' wb-chart-expanded':'')}>
    <div className="forecast-topbar" role="group" aria-label="Forecast workbench controls">
      {marketControls||<span>{symbol} · {timeframe}</span>}
      <label className="wb-horizon">Horizon <input aria-label="Forecast horizon" type="number" min="1" max="64" value={horizon}
        onChange={e=>{clearRun();setHorizon(e.target.value);}} /></label>
      <div className="wb-run-controls" role="group" aria-label="Run operations">
        {backtestEnabled&&<>
        <label><input type="checkbox" checked={includeForecast} disabled={busy}
          onChange={event=>setIncludeForecast(event.target.checked)}/>Forecast</label>
        <label><input type="checkbox" checked={includeBacktest} disabled={busy}
          onChange={event=>setIncludeBacktest(event.target.checked)}/>Backtest</label></>}
        <button className="forecast-run" disabled={busy||marketPending||!validH||(!runForecast&&!runBacktest)||!defaults[timeframe]}
          title={botIssue||undefined}
          onClick={()=>void run()}>{busy?'Running…':'Run'}</button>
      </div>
    </div>
    {error&&<div className="forecast-error" role="alert">{error}</div>}
    <div className="wb-split" ref={split} style={{ '--wb-chart-weight': `${chartShare}fr`, '--wb-result-weight': `${1-chartShare}fr` } as React.CSSProperties}>
    <ForecastCandles symbol={symbol} timeframe={timeframe} history={history} actual={actual} overlays={scene}
      colors={colors} shownModels={shownModels} display={display} onInspectTime={setInspectionTime}
      runKey={[view,viewCutoff||'observed'].join('/')} targets={targets}
      origin={current?.origin||simulation?.origin||(view===0?observed.at(-1):undefined)}
      context={displayedContext}
      originLabel={view===0?'Now':'Replay cutoff'} simulation={botChart} botDisplay={botDisplay}
      observedPrice={observedPriceReadout([],history,actual,'iex')?.description}
      profileMessage={profileMessage} loadingHistory={loadingHistory} priceLevels={priceLevels}/>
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
      {evidenceSummary}
      <div className="wb-panel-handle">
        <div className="wb-panel-tabs" role="tablist" aria-label="Workbench panels">
          <button id="wb-model-tab" type="button" role="tab" aria-selected={panel==='models'} aria-controls="forecast-model-results"
            onClick={()=>openPanel('models')}>Forecast Models <small>{list.length}/{models.length}</small></button>
          {backtestEnabled&&<button id="wb-bot-tab" type="button" role="tab" aria-selected={panel==='bots'} aria-controls="trading-bot-results"
            onClick={()=>openPanel('bots')}>Trading Bots{bot&&<small>1 selected</small>}</button>}
        </div>
        <button type="button" className="wb-expand" aria-label={chartExpanded?'Show model results':'Expand chart'}
          title={chartExpanded?'Show results':'Expand chart'} aria-expanded={!chartExpanded}
          aria-controls={panel==='models'?'forecast-model-results':'trading-bot-results'}
          onClick={()=>setChartExpanded(!chartExpanded)}>{chartExpanded?'▴':'▾'}</button>
        <button type="button" aria-expanded={setupsOpen} onClick={()=>setSetupsOpen(!setupsOpen)}>Setups</button>
        <div className="wb-run-status">
          <span role="status" aria-label="Forecast run status"><strong>Forecast</strong> · {forecastStatus}</span>
          {backtestEnabled&&<span role="status" aria-label="Backtest run status"><strong>Backtest</strong> · {backtestStatus}
            {botIssue&&' · '+botIssue}</span>}
        </div>
      </div>
      <div className="wb-view-row" hidden={chartExpanded}>
        <span>{layers.length} on chart · {list.length} models selected</span>
        {backtestEnabled&&<label className="wb-chart-view">Chart view <select aria-label="Forecast view" value={view} onChange={e=>{
          setInspectionTime(null);setView(Number(e.target.value));
        }}><option value={0}>Current</option>
          {(qualifiesJev?jevQualificationOffsets:backtestOffsets).map(n=>{const r=list.map(m=>results[slot(m.id,n)]?.result).find(v=>v?.status==='complete');
            const stamp=simulations[n]?.data?.cutoff||r?.cutoff;
            return <option key={n} value={n} disabled={!stamp&&view!==n}>Backtest · {stamp?.slice(0,16).replace('T',' ')||n+' window'+(n===1?'':'s')+' back'}</option>;})}</select></label>}
      </div>
      <div id="forecast-model-results" className="wb-panel-content" role="tabpanel" aria-labelledby="wb-model-tab"
        ref={modelList} hidden={chartExpanded||panel!=='models'}>
      <header><input aria-label="Find a model" ref={searchBox} placeholder="Find a model"
        value={search} onChange={event=>setSearch(event.target.value)}/>
        <button type="button" title="Show all selected models on the chart"
          disabled={!list.length} onClick={()=>{setFocused(null);setVisible(previous=>[...new Set([...previous,...selected])]);}}>Show selected</button>
      </header>
      {list.some(model=>model.id==='jev.relative'||model.id==='jev.barrier')&&<details>
        <summary>Jev question inputs</summary>
        {list.some(model=>model.id==='jev.relative')&&<label>Benchmark <input value={jevInputs.benchmark} maxLength={12}
          disabled={busy} onChange={event=>setJevInputs({...jevInputs,benchmark:event.target.value.toUpperCase()})}/></label>}
        {list.some(model=>model.id==='jev.barrier')&&<>
          <label>Lower price <input type="number" min="0.01" step="any" value={jevInputs.lower} placeholder="Volatility band"
            disabled={busy} onChange={event=>setJevInputs({...jevInputs,lower:event.target.value})}/></label>
          <label>Upper price <input type="number" min="0.01" step="any" value={jevInputs.upper} placeholder="Volatility band"
            disabled={busy} onChange={event=>setJevInputs({...jevInputs,upper:event.target.value})}/></label>
        </>}
      </details>}
      <details>
        <summary>Price levels</summary>
        <label>Chart levels <select value={priceLevels} onChange={event=>setPriceLevels(event.target.value as NonNullable<Setup['priceLevels']>)}>
          <option value="custom">Custom ranges</option><option value="evidence">Market evidence</option><option value="both">Both</option>
        </select></label>
        {priceLevels!=='custom'&&<p>{context?.priceEvidence?.method||context?.priceEvidence?.reason||'Volume profile evidence unavailable.'}</p>}
        {priceLevels!=='custom'&&<>
          {view===0&&<p>{marketEvidence?.options?.method||marketEvidence?.options?.reason||'Options open interest unavailable.'}</p>}
          {marketEvidence?.options?.levels.some(level=>level.grossGammaUsdPer1pct!=null)&&<p>{marketEvidence.options.gammaMethod}</p>}
          {marketEvidence?.options?.levels.map(level=><details key={level.label+level.price}>
            <summary>{level.label} · {level.price} · {level.openInterest} contracts</summary>
            {level.grossGammaUsdPer1pct!=null&&<p>Gross gamma ${Math.round(level.grossGammaUsdPer1pct).toLocaleString()} USD per 1% move ·
              {' '}{level.gammaCoverage} of {level.contributors?.length} contracts covered · Indicative</p>}
            {level.contributors?.map(row=><p key={row.contract}>{row.contract} · {row.openInterest} contracts ·
              {' '}reported {row.observedOn} · expires {row.expires} · multiplier {row.multiplier}
              {row.impliedVolatility!=null?` · Indicative IV ${(row.impliedVolatility*100).toFixed(1)}%`:''}
              {row.optionVolume!=null?` · Volume ${row.optionVolume} in bar ${row.optionVolumeBar}`:''}
              {row.latestQuoteAt?` · Quote ${row.latestQuoteAt}`:''}</p>)}
          </details>)}
          <label><input type="checkbox" checked={showTape} onChange={event=>setShowTape(event.target.checked)}/>
            {' '}Trade footprint for this completed candle</label>
          {showTape&&<><p>{marketEvidence?.tape?.method||marketEvidence?.tape?.reason||'Trade footprint unavailable.'}</p>
            {marketEvidence?.tape?.status==='available'&&<>
              <p>Inferred Delta {marketEvidence.tape.delta??'unavailable'} · {((marketEvidence.tape.classifiedShare||0)*100).toFixed(0)}% classified</p>
              <details><summary>Largest price rows ({marketEvidence.tape.priceCount} total)</summary>
                {marketEvidence.tape.footprint?.map(row=><p key={row.price}>{row.price} · {row.volume} traded ·
                  {' '}{row.buy} inferred buy · {row.sell} inferred sell · {row.unclassified} unclassified</p>)}
              </details>
            </>}
          </>}
          {view===0&&!marketEvidence?.options?.levels.some(level=>level.grossGammaUsdPer1pct!=null)&&<p>Gross gamma unavailable.</p>}
          <p>Historical depth unavailable.</p>
        </>}
      </details>
      <details onToggle={event=>setCountOpen(event.currentTarget.open)}>
        <summary>Directional Count · {liveCount?.signedCount==null?'Unavailable':
          liveCount.signedCount>0?`+${liveCount.signedCount} Buy`:
          liveCount.signedCount<0?`${liveCount.signedCount} Sell`:`0 ${liveCount.zeroKind==='balanced'?'Balanced':'Neutral'}`}</summary>
        {countOpen&&<>
        <button type="button" disabled={!indicatorCutoff} onClick={()=>setCountRefresh(n=>n+1)}>Refresh Count from forecasts</button>
        {backtestEnabled&&<>
          <label><input type="checkbox" checked={directionalCount.enabled} disabled={busy}
            onChange={event=>editCount({...directionalCount,enabled:event.target.checked})}/> Enable Count</label>
          {directionalCount.enabled&&<fieldset disabled={busy}>
            <label>Fixed neutral band (log return) <input type="number" min="0" step="0.001"
              placeholder="Adaptive" value={directionalCount.fixedLogReturnBand??''} onChange={event=>editCount({...directionalCount,
                fixedLogReturnBand:event.target.value===''?null:Number(event.target.value)})}/></label>
            <label>Model use <select value={directionalCount.selection||'all'} onChange={event=>editCount({...directionalCount,
              selection:event.target.value as CountSetup['selection']})}><option value="all">All qualified models</option>
              <option value="selected">Use selected models</option></select></label>
            <label>Family policy <select value={directionalCount.familyPolicy} onChange={event=>editCount({...directionalCount,
              familyPolicy:event.target.value as CountSetup['familyPolicy']})}><option value="all">All distinct forecasts</option>
              <option value="one-per-family">One per family</option></select></label>
            {directionalCount.familyPolicy==='one-per-family'&&[...new Set(directionalCount.models.map(use=>
              models.find(model=>model.id===use.component)?.directionalFamily).filter((v):v is string=>!!v))].map(family=>
              <label key={family}>{family} <select value={directionalCount.representatives[family]||''}
                onChange={event=>editCount({...directionalCount,representatives:{...directionalCount.representatives,[family]:event.target.value}})}>
                <option value="">Choose representative</option>{directionalCount.models.filter(use=>
                  models.find(model=>model.id===use.component)?.directionalFamily===family)
                  .map(use=><option key={use.component}>{use.component}</option>)}</select></label>)}
            <button type="button" disabled={!runReceipt} onClick={()=>void readCount(true)}>Recalculate from saved forecasts</button>
          </fieldset>}
        </>}
        {backtestEnabled&&<label><input type="checkbox" checked={qualifyForecasts} disabled={busy||!!bot}
          onChange={event=>{clearBacktest();setQualifyForecasts(event.target.checked);}}/> Record qualification on a model-only backtest</label>}
        {qualifiesJev&&<p>{jevQualificationOffsets.length} historical windows per selected Jev use.</p>}
        {backtestEnabled&&runReceipt?.forecastQualifications?.map(q=><p key={q.component}>
          {q.component} · {q.status} · {q.coverage} matched cases · {q.score?.toFixed(3)??'—'} vs {q.baselineScore?.toFixed(3)??'—'}
          {q.metric&&' · '+q.metric}{q.heldOutCases!=null&&' · '+q.heldOutCases+' held out'}
          {q.calibrationWeight!=null&&' · Model weight '+q.calibrationWeight.toFixed(2)}
          {q.reason&&' · '+q.reason}
        </p>)}
        <label>Workbench run ID <input value={evidenceId} onChange={event=>{countRequest.current++;setEvidenceId(event.target.value);setExternalCount(null);}}/></label>
        <button type="button" disabled={!evidenceId.trim()} onClick={()=>void readCount(false)}>Read saved Count</button>
        {countMessage&&<p role="status">{countMessage}</p>}
        <CountReadback result={(externalCount||countPreview)?.[String(view)]||(externalCount?Object.values(externalCount)[0]:undefined)
          ||(view===0?liveCount||undefined:runReceipt?.directionalCounts?.[String(view)])}/>
        </>}
      </details>
      {viewResults.length>scene.length&&<p>Some results use a different cutoff from this chart.</p>}
      {inspector.length>0&&<div className="wb-candle-inspector" aria-label="Forecast candle inspector">
        <time dateTime={new Date(inspectionTime!).toISOString()}>{new Date(inspectionTime!).toISOString().slice(0,10)}</time>
        {inspector.map(item=><span key={item.id}>
          <strong style={{color:layerColor(item.id,colors)}}>{item.name}</strong> {item.value}
        </span>)}
      </div>}
      {paletteModels.map(m=>{
        const offsets=historicalOffsets(m.id), state=results[slot(m.id,0)],past=offsets.map(i=>results[slot(m.id,i)]);
        const done=past.filter(s=>s?.status==='complete').length,failed=past.filter(s=>s?.status==='error'||s?.status==='unavailable');
        const inspected=results[slot(m.id,view)], r=inspected?.result;
        const detailLayers=displayLayers(m,r);
        return <ForecastModelRow key={m.id} name={m.family} use={m.use} task={m.task} color={layerColor(m.id,colors)}
          result={r} status={state|| (m.unavailableReason?{status:'unavailable',message:m.unavailableReason}:undefined)}
          inspectedStatus={inspected} historical={view!==0}
          complete={done} windows={backtestEnabled?offsets.length:0} failed={failed.length} backtestStarted={past.some(Boolean)}
          selected={selected.includes(m.id)} shown={activeFocus?activeFocus===m.id:visible.includes(m.id)}
          focused={activeFocus===m.id} canFocus={scene.some(result=>result.component===m.id)&&!!r?.native}
          onSelect={()=>toggleModel(m.id)} onShow={()=>toggleVisible(m.id)}
          onFocus={()=>setFocused(previous=>previous===m.id?null:m.id)}
          onColor={color=>setColors(previous=>({...previous,[m.id]:color}))}
          settings={<>
          {backtestEnabled&&directionalCount.enabled&&m.directionalAdapter&&<fieldset disabled={busy}>
            <label><input type="checkbox" checked={activeCountModels.includes(m.id)}
              onChange={event=>{
                const family=m.directionalFamily||m.id;
                const { [family]: representative, ...other }=directionalCount.representatives;
                const uses=activeCountModels.map(component=>directionalCount.models.find(use=>use.component===component)||{component});
                const chooseFamily=event.target.checked&&directionalCount.familyPolicy==='one-per-family';
                const models=event.target.checked?[...uses.filter(use=>!chooseFamily||
                  models.find(model=>model.id===use.component)?.directionalFamily!==family),{component:m.id}]:
                  uses.filter(use=>use.component!==m.id);
                editCount({...directionalCount,selection:'selected',models,representatives:chooseFamily?
                  {...other,[family]:m.id}:!event.target.checked&&representative===m.id?other:directionalCount.representatives});
              }}/> Include in Count</label>
          </fieldset>}
          {detailLayers.length>0&&<fieldset className="wb-layer-settings"><legend>Chart layers</legend>
            {detailLayers.map(key=><label key={key}>
              <input type="checkbox" checked={detailLayerShown(m.task,key,display[m.id])}
                aria-label={`${layerNames[key]} for ${m.family} ${m.use}`}
                onChange={event=>{
                  const checked=event.target.checked;
                  setDisplay(previous=>({...previous,[m.id]:{...previous[m.id],[key]:checked}}));
                }}/>
              {layerNames[key]}
            </label>)}
          </fieldset>}
          <dl className="wb-profile">
            <dt>Output</dt><dd>{m.use}</dd><dt>Horizon</dt><dd>{horizon} bars · shared run setting</dd>
            {m.inputs&&<><dt>Inputs</dt><dd>{m.inputs}</dd></>}
            {m.policy&&<><dt>Profile</dt><dd>{m.policy} · fixed</dd></>}
            {m.unavailableReason&&<><dt>Availability</dt><dd>{m.unavailableReason}</dd></>}
          </dl></>}>
            {view!==0&&state?.result?.native&&<p>Current forecast · {state.result.native.label}</p>}
            <div>{r?.native?.label || inspected?.message || m.unavailableReason || 'Awaiting forecast.'}
              {r?.normalized?.predictedReturn!==undefined&&r.actual.length>0&&r.origin.close&&r.actual.at(-1)?.close!=null&&
                <p>Predicted {(r.normalized.predictedReturn*100).toFixed(2)}% · realized {((r.actual.at(-1)!.close!/r.origin.close-1)*100).toFixed(2)}%</p>}
              {r?.task==='direction'&&Array.isArray(r.native?.value)&&r.native.value.length===3&&
                <p>{r.native.value.map((value,index)=>['Sell','No trade','Buy'][index]+' '+(value*100).toFixed(1)+'%').join(' · ')}</p>}
              {r?.metrics&&<p>{r.metrics.label} {r.metrics.value?.toPrecision(4)??'—'}</p>}
              {r?.normalized?.probabilities&&<p>{Object.entries(r.normalized.probabilities).map(([label,value])=>
                label.replaceAll('_',' ')+' '+(value*100).toFixed(1)+'%').join(' · ')}</p>}
              {r?.questionOutcome&&<p>Observed {r.questionOutcome.label?.replaceAll('_',' ')||'unresolved'}
                {r.questionOutcome.firstHitBar!=null&&' · Bar '+r.questionOutcome.firstHitBar}</p>}
              {r?.origin&&<p>{r.cutoff} · {r.targets?.length??0} bars · {r.seconds}s</p>}
              {r?.task==='variance'&&<p>Per-bar volatility · band centered on last observed close.</p>}
              {failed.length>0&&<p>{failed[0]?.message}</p>}
              {r?.native?.detail&&Object.keys(r.native.detail).length>0&&
                <details><summary>Native details</summary><pre>{JSON.stringify(r.native.detail,null,2)}</pre></details>}
            </div>
        </ForecastModelRow>;
      })}
      {!paletteModels.length&&models.length>0&&<p>No matching models.</p>}
      </div>
      {backtestEnabled&&<div id="trading-bot-results" className="wb-panel-content" role="tabpanel" aria-labelledby="wb-bot-tab"
        hidden={chartExpanded||panel!=='bots'}>
        <TradingBotPanel bots={bots} bot={bot} second={second} settings={botSettings} disabled={busy} timeframe={timeframe}
          modelReplays={modelReplays} display={botDisplay} run={simulations[view]} compare={compareBot} onCompare={setCompareBot}
          catalog={indicators} examples={examples} directions={directions} strategy={botStrategy}
          onStrategy={value=>{clearBacktest();setBotStrategy(value);}}
          onBot={id=>{clearBacktest();setBot(id);setBotStrategy(botTemplate(bots.find(item=>item.id===id)?.template));}}
          onSecond={value=>{clearBacktest();setSecond(value);}}
          onSetting={(field,value)=>{clearBacktest();setBotSettings(previous=>({...previous,[field]:value}));}}
          onModelReplays={show=>{clearBacktest();setModelReplays(show);}}
          onLayer={(layer,show)=>setBotDisplay(previous=>({...previous,[layer]:show}))}
          onIndicator={(label,visible)=>setBotDisplay(previous=>({...previous,indicators:{...previous.indicators,[label]:visible}}))}/>
      </div>}
    </div>
    </div>
    {setupsOpen&&<aside className="forecast-detail forecast-detail-compact" aria-label="Saved setups">
      <header><strong>Setups</strong><button aria-label="Close drawer" onClick={()=>setSetupsOpen(false)}>×</button></header>
        <p>US equities · saved in this browser</p>{Object.entries(saved).map(([n,s])=><button key={n} onClick={()=>{setName(n);apply(s);}}>{n} · {s.symbol} · {s.timeframe}</button>)}
          <label>Setup name<input value={name} onChange={e=>setName(e.target.value)}/></label>
          <button disabled={!name.trim()||!validH} onClick={save}>Save setup</button>
    </aside>}
  </div>;
}
