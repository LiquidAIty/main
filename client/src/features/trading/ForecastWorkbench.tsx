/**
 * Entity: Trading
 * Relationship: Separates next-run model selection from visible current, historical and qualified forecasts and presents the bot and indicator controls.
 */
import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import RightGlassDrawer from '../../components/graph/RightGlassDrawer';
import { IndicatorInspector, IndicatorSheet, useIndicatorSheet } from './IndicatorSheet';
import { ForecastCandles, forecastDefaults, observedPriceReadout, type Forecast, type ForecastBar } from './KronosForecastPanel';
import { detailLayerShown, forecastPalette, layerColor, type ForecastDetailLayer, type ForecastDisplay } from './ForecastLayers';
import { ForecastModelRow } from './ForecastModelRow';
import { TradingBotPanel, BotForecastControls, botRunParameters, botTemplate, defaultBotDisplay, type Bot, type BotDisplay, type BotStrategy,
  type IndicatorDefinition, type SimulationState } from './TradingBotPanel';
import { inspectForecastCandle } from './ForecastMiniVisual';
import type { ChartContext, MarketEvidence, SupercandleEvidence } from './ChartIndicators';
import type { ForecastBandPoint } from './ForecastBands';
import type { CountGroup, CountReview } from './CountEvidence';
import { QuantBacktests, type AssignedBotReview, type SavedReplaySelection } from './QuantBacktests';
import type { BotReplay, Simulation } from './TradingBotPanel';

type Model = {id:string; family:string; group:string; use:string; task:string; inputs?:string; policy?:string;
  unavailableReason?:string; archiveOnly?:boolean; countRole?:'candle'|'single_candle'|'other'};
export type ComponentResult = {component:string; family:string; use:string; task:string; phase:string; status:string; reason?:string;
  cutoff:string; origin:ForecastBar; targets:string[]; actual:ForecastBar[]; history:ForecastBar[]; seconds:number;
  native?:{label:string; value:unknown; detail:Record<string,unknown>; candles?:Forecast; lines:{timestamp:string;value:number}[][]; bands:ForecastBandPoint[][]; levels:number[]};
  normalized?:{direction?:'BUY'|'SELL'|'NO_TRADE';predictedReturn?:number;variance?:number;regimeProbabilities?:number[];
    outcome?:string;probabilities?:Record<string,number>};
  metrics?:{label:string;value:number|null};forecastId?:string;
  questionOutcome?:{label:string|null;firstHitBar?:number|null}};
export type QualifiedForwardChart = { symbol: string; timeframe: string; history: ForecastBar[]; origin: ForecastBar;
  targets: string[]; cutoff: string; overlays: ComponentResult[]; meanPathCount: number;
  count?: number | null; supporting?: number; opposing?: number; neutral?: number;
  countEvidence?: CountGroup; countReview?: CountReview; supercandle?: SupercandleEvidence | null };
type SavedCandle = { symbol:string; timeframe:string; feed?:string; date:string; cutoff:string; title:string; resultId:string; modelRoster?:string[]|null;
  origin:ForecastBar; history:ForecastBar[]; actual:ForecastBar[]; overlays:ComponentResult[]; context:ChartContext;
  coverage:{component:string;status:string;reason?:string}[]; countEvidence:CountGroup|null;
  simulation:BotReplay|null; capital:number|null; parameters?:Record<string,unknown>|null; supercandle?: SupercandleEvidence | null };
type JevInputs = {benchmark:string; lower:string; upper:string};
type Setup = {symbol:string; timeframe:string; horizon:number; models:string[]; visible:string[]; bot?:string; second?:string;
  colors?:Record<string,string>; chartShare?:number; display?:ForecastDisplay; botSettings?:Record<string,string>;
  botDisplay?:BotDisplay; modelReplays?:boolean; botStrategy?:BotStrategy;
  jevInputs?:JevInputs;
  priceLevels?:'custom'|'evidence'|'both'; showTape?:boolean;showGamma?:boolean};
type Props = {projectId:string;deckId:string;cardId:string;setupCardId?:string;backtestEnabled?:boolean;quantChartFirst?:boolean;symbol:string;timeframe:string;marketControls?:React.ReactNode;marketPending?:boolean;
  restoreMarket?:(symbol:string,frame:string)=>void; qualifiedForward?: QualifiedForwardChart; clearQualifiedForward?:()=>void;
  onUseOptionsForecast?:(forecastId:string,targets:string[])=>void;
  savedReplay?:SavedReplaySelection; onShowForecasts?:()=>void; onReviewCandles?:(selection:SavedReplaySelection)=>void;
  assignedBot?:AssignedBotReview; onBackToBots?:()=>void};
type State = {status:'queued'|'running'|'complete'|'unavailable'|'error'; result?:ComponentResult; message?:string};
type SavedRun = {workbenchRunId:string;status:string;unresolvedSlots?:string[]};
const initial = ['kronos-mini.ohlc','chronos2.sequence','garch.variance'];
const defaults: Record<string,number> = {'1Hour':12,'2Hour':12,'4Hour':18,'1Day':12,'1Week':5};
const empty:ForecastBar[]=[];
const slot = (id:string,offset:number)=>id+'@'+offset;
const backtestOffsets=[1,2,3];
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

export default function ForecastWorkbench({projectId,deckId,cardId,setupCardId=cardId,backtestEnabled=true,quantChartFirst=false,symbol,timeframe,marketControls,marketPending,restoreMarket,onUseOptionsForecast,
  qualifiedForward,clearQualifiedForward,savedReplay,onShowForecasts,onReviewCandles,assignedBot,onBackToBots}:Props) {
  const scope=new URLSearchParams({projectId,deckId,cardId}).toString();
  const key='trading.forecast.setups.'+new URLSearchParams({projectId,deckId,cardId:setupCardId});
  const [models,setModels]=useState<Model[]>([]);
  const [modelSort,setModelSort]=useState<{key:'family'|'use'|'selected'|'coverage';asc:boolean}>();
  const [ensemble,setEnsemble]=useState<string[]>([]);
  const [catalogStatus,setCatalogStatus]=useState('loading');
  const [catalogRefresh,setCatalogRefresh]=useState(0);
  const [selected,setSelected]=useState<string[]>(initial),[visible,setVisible]=useState<string[]>(quantChartFirst?['kronos-mini.ohlc']:initial);
  const initialized=useRef('');
  const [focused,setFocused]=useState<string|null>(null), [colors,setColors]=useState<Record<string,string>>({});
  const [display,setDisplay]=useState<ForecastDisplay>({});
  const [jevInputs,setJevInputs]=useState<JevInputs>(defaultJevInputs);
  const [priceLevels,setPriceLevels]=useState<NonNullable<Setup['priceLevels']>>('custom');
  const [showGamma,setShowGamma]=useState(false);
  const [showTape,setShowTape]=useState(false);
  const [marketEvidence,setMarketEvidence]=useState<MarketEvidence|null>(null);
  const [chartExpanded,setChartExpanded]=useState(false);
  const [inspectionTime,setInspectionTime]=useState<number|null>(null);
  const [chartShare,setChartShare]=useState(quantChartFirst?1:defaultChartShare);
  const [draggedChartHeight,setDraggedChartHeight]=useState<number>();
  const chartDrag=useRef<{pointerY:number;dividerTop:number;moved:boolean}|null>(null);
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
  const [replayRead,setReplayRead]=useState<{key:string;data?:SavedCandle;error?:string}>();
  const [lastReplay,setLastReplay]=useState<{scope:string;key:string;data:SavedCandle}>();
  const [simulations,setSimulations]=useState<Record<number,SimulationState>>({});
  const [saved,setSaved]=useState(()=>readSetups(key)),[name,setName]=useState('');
  const [horizon,setHorizon]=useState(String(defaults[timeframe]||5));
  const [view,setView]=useState(0),[results,setResults]=useState<Record<string,State>>({});
  const [includeForecast,setIncludeForecast]=useState(true),[includeBacktest,setIncludeBacktest]=useState(!quantChartFirst);
  const [countOpen,setCountOpen]=useState(false);
  const [chartTable,setChartTable]=useState<'models'|'backtests'|'bots'|'indicators'>(() => {
    const params = new URLSearchParams(window.location.search);
    return quantChartFirst && params.get('projectId') === projectId && params.get('backtest') ? 'backtests' : 'models';
  });
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const [runReceipt,setRunReceipt]=useState<SavedRun|null>(null);
  const [runRetention,setRunRetention]=useState('');
  const [observed,setObserved]=useState<ForecastBar[]>(empty),[context,setContext]=useState<ChartContext|null>(null);
  const [historyPending,setHistoryPending]=useState(false),[profilePending,setProfilePending]=useState(false);
  const epoch=useRef(0),pending=useRef<AbortController|null>(null),restoring=useRef(false),priorFrame=useRef(timeframe);
  const list=useMemo(()=>models.filter(m=>selected.includes(m.id)),[models,selected]);
  const reviewing=!!savedReplay&&savedReplay.symbol===symbol&&timeframe==='1Day';
  const replayDay=savedReplay?.date??'';
  const replayPosition=savedReplay?.sessions.indexOf(replayDay)??-1;
  const stepReplay=(direction:number)=>{
    const date=savedReplay?.sessions[replayPosition+direction];
    if(date&&savedReplay&&onReviewCandles)onReviewCandles({...savedReplay,date,previewHistory:undefined});
  };
  const replayQuery=reviewing?new URLSearchParams({runId:savedReplay.runId??'annual-study',results:savedReplay.resultId,replayDate:replayDay}).toString():'';
  const replayPending=reviewing&&replayRead?.key!==replayQuery;
  const previousReplay=lastReplay?.scope===scope?lastReplay:undefined;
  const replay=reviewing?(replayRead?.key===replayQuery?replayRead.data??previousReplay?.data:previousReplay?.data):undefined;
  const [reviewSelection,setReviewSelection]=useState<{key:string;ids:string[]}>();
  const checked=reviewing?(reviewSelection?.key===replayQuery?reviewSelection.ids:replay?.modelRoster??[]):selected;
  const replayProblem=replayRead?.key===replayQuery?replayRead?.error:undefined;
  const replaySimulation=useMemo<Simulation|undefined>(()=>replay?.simulation&&replay.capital!=null?{
    cutoff:replay.cutoff,origin:replay.origin,actual:[...replay.history,...replay.actual],history:replay.history,
    capital:replay.capital,baseline:replay.simulation,
  }:undefined,[replay]);
  useEffect(()=>{
    if(!replayQuery)return;
    const ac=new AbortController();
    request('/api/trading/forecast/backtests?'+scope+'&'+replayQuery,{signal:ac.signal})
      .then(value=>{if(!ac.signal.aborted){
        if(!value.replay)throw new Error('Saved candles are unavailable for this result.');
        setReplayRead({key:replayQuery,data:value.replay});setLastReplay({scope,key:replayQuery,data:value.replay});
      }})
      .catch(cause=>{if(!ac.signal.aborted)setReplayRead({key:replayQuery,error:cause.message});});
    return ()=>ac.abort();
  },[scope,replayQuery]);
  const activeBot=bots.find(item=>item.id===bot);
  const directions=list.filter(model=>['direction','return','sequence','ohlc'].includes(model.task))
    .map(model=>({id:model.id,name:model.family+' · '+model.use}));
  const viewResults=useMemo(()=>models.map(m=>results[slot(m.id,view)]?.result)
    .filter((r):r is ComponentResult=>r?.status==='complete'),[models,results,view]);
  const simulation=simulations[view]?.data;
  const botChart=useMemo(()=>{
    const paired=simulation?.conditioned;
    return compareBot&&simulation&&paired?{...simulation,baseline:paired}:simulation;
  },
    [simulation,compareBot]);
  const viewCutoff=simulation?.cutoff||viewResults[0]?.cutoff;
  const tradeChart=!reviewing&&qualifiedForward?.symbol===symbol && qualifiedForward.timeframe===timeframe ? qualifiedForward : undefined;
  const scene=useMemo(()=>reviewing?(replay?.overlays??[]):tradeChart?.overlays??viewResults.filter(result=>result.cutoff===viewCutoff ||
    Date.parse(result.cutoff)===Date.parse(viewCutoff||'')),[reviewing,replay,tradeChart,viewResults,viewCutoff]);
  const current=scene[0];
  const activeFocus=scene.some(result=>result.component===focused)?focused:null;
  const layers=useMemo(()=>scene.filter(r=>r.native && (activeFocus?r.component===activeFocus:visible.includes(r.component))),[scene,visible,activeFocus]);
  const shownModels=useMemo(()=>new Set(layers.map(r=>r.component)),[layers]);
  const inspector=useMemo(()=>inspectionTime===null?[]:layers.flatMap(result=>{
    const value=inspectForecastCandle(result,inspectionTime);
    return value?[{id:result.component,name:result.family,value}]:[];
  }),[layers,inspectionTime]);
  const paletteModels=useMemo(()=>{
    const rows=models.filter(m=>(m.family+' '+m.use+' '+m.group).toLowerCase().includes(search.trim().toLowerCase()));
    const priority=reviewing?replay?.modelRoster??[]:ensemble.length?ensemble:initial;
    if(!quantChartFirst||!modelSort)return rows.sort((a,b)=>Number(priority.includes(b.id))-Number(priority.includes(a.id)));
    const value=(m:Model)=>modelSort.key==='selected'?Number(checked.includes(m.id)):modelSort.key==='coverage'?
      (reviewing?replay?.coverage.find(item=>item.component===m.id)?.status:results[slot(m.id,view)]?.status)??'':m[modelSort.key];
    return rows.sort((a,b)=>String(value(a)).localeCompare(String(value(b)))*(modelSort.asc?1:-1));
  },[models,search,quantChartFirst,modelSort,checked,ensemble,reviewing,replay,results,view]);
  const end=viewCutoff || (view===0?observed.at(-1)?.availableAfter:undefined);
  const indicatorCutoff=observed.at(-1)?.availableAfter;
  const runForecast=(!backtestEnabled||includeForecast)&&list.length>0;
  const botRequested=backtestEnabled&&includeBacktest&&!!bot;
  const secondTicker=second.trim().toUpperCase();
  const entryForecast=bot==='frogtrader'||(bot==='channel_20_10'&&botSettings.paperLimits==='true')?null:botStrategy.forecast;
  const botIssue=!botRequested?'':!activeBot?'Selected bot is unavailable.'
    :timeframe!=='1Day'?'The selected bot requires the daily timeframe.'
    :((activeBot.secondTicker||bot==='momentum_rotation')&&(!secondTicker||secondTicker===symbol.trim().toUpperCase()))?'Choose a different second ticker.'
    :(entryForecast?.kind==='direction_agrees'&&!directions.some(model=>model.id===entryForecast.component))?'Select the bot’s entry forecast.':'';
  const runBot=botRequested&&!botIssue;
  const runModelBacktest=backtestEnabled&&includeBacktest&&list.length>0&&(!bot||modelReplays);
  const runBacktest=runBot||runModelBacktest;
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
    setCatalogStatus('loading');
    request('/api/trading/forecast/models?'+scope,{signal:ac.signal}).then(body=>{
      if(!ac.signal.aborted){
        setEnsemble(body.studyEnsemble||[]);setModels(body.models||[]);setBots(body.bots||[]);
        if(quantChartFirst&&initialized.current!==scope&&body.studyEnsemble?.length){
          initialized.current=scope;
          setSelected(body.studyEnsemble);
        }
        setIndicators(body.indicators||[]);setExamples(body.shippedBotExamples||[]);
        setCatalogStatus('ready');
      }
    })
      .catch(e=>{if(!ac.signal.aborted)setCatalogStatus(e.message||'Forecast catalog unavailable.');});
    return ()=>ac.abort();
  },[scope,catalogRefresh]);
  useLayoutEffect(()=>{
    if (reviewing||assignedBot) return;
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
  },[scope,symbol,timeframe,reviewing,assignedBot]);
  useLayoutEffect(()=>{
    if(reviewing||assignedBot)return;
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
  },[scope,symbol,timeframe,end,reviewing,assignedBot]);
  useEffect(()=>{
    if(reviewing||assignedBot)return;
    const ac=new AbortController();
    setMarketEvidence(null);
    if(end&&((priceLevels!=='custom'&&(view===0||showTape))||(showGamma&&view===0))) {
      const params=new URLSearchParams({symbol,timeframe,end,options:String(view===0),tape:String(showTape)});
      request('/api/trading/forecast/market-evidence?'+scope+'&'+params,{signal:ac.signal})
        .then(value=>{if(!ac.signal.aborted)setMarketEvidence(value);})
        .catch(error=>{if(!ac.signal.aborted)setMarketEvidence({cutoff:end,options:{status:'unavailable',levels:[],reason:String(error)}});});
    }
    return ()=>ac.abort();
  },[end,scope,symbol,timeframe,view,priceLevels,showTape,showGamma,reviewing,assignedBot]);
  const captureSetup=():Setup=>({symbol,timeframe,horizon:Number(horizon),models:selected,visible,colors,chartShare,display,
    bot,second,botSettings,botDisplay,modelReplays,botStrategy,priceLevels,showTape,showGamma,jevInputs});
  const run=async(quick?:string[])=>{
    const current=!!quick||runForecast, historical=!quick&&runModelBacktest, simulateBot=!quick&&runBot;
    const ids=quick??list.map(m=>m.id), leads=quick?1:Number(horizon);
    if(quick){setSelected(quick);setVisible(quick);setHorizon("1");setIncludeForecast(true);setIncludeBacktest(false);setSimulations({});}
    if(pending.current || (!current&&!runBacktest))return;
    const revision=++epoch.current, ac=new AbortController();
    const isCurrent=()=>epoch.current===revision&&!ac.signal.aborted;
    pending.current=ac;setBusy(true);setError('');
    setRunReceipt(null);setRunRetention('');
    setFocused(null);setInspectionTime(null);setView(current?0:backtestOffsets[0]);
    const jobs=ids.flatMap(id=>[...(current?[0]:[]),...(historical?backtestOffsets:[])]
      .map(offset=>({id,offset})));
    const modelKeys=jobs.map(job=>slot(job.id,job.offset));
    const frogOverlay=simulateBot&&!!activeBot?.composable&&!activeBot.secondTicker&&bot!=='frogtrader'
      &&botSettings.paperLimits!=='true'&&botSettings.frogOverlay==='true';
    const simulationOffsets=simulateBot?(frogOverlay?backtestOffsets.slice(0,1):backtestOffsets):[];
    const botInputs=simulateBot?{...botRunParameters(activeBot,botSettings,botStrategy),
      secondSymbol:second||null,forecastComponents:list.map(model=>model.id),...(frogOverlay?{frogOverlay:true}:{})}:null;
    setResults(previous=>({
      ...(quick?{}:Object.fromEntries(Object.entries(previous).filter(([key])=>key.endsWith('@0')?!current:!runBacktest))),
      ...Object.fromEntries(modelKeys.map(key=>[key,{status:'queued'} as State])),
    }));
    if(simulateBot){setSimulations(Object.fromEntries(simulationOffsets.map(offset=>[offset,{status:'queued'}])));setCompareBot(false);}
    try {
      const market=await request('/api/trading/forecast/history?'+scope+'&'+new URLSearchParams({symbol,timeframe}),{signal:ac.signal});
      if(!isCurrent())return;
      const cutoff=market.history?.at(-1)?.availableAfter;
      if(!cutoff)throw new Error(market.diagnostics || 'No completed market bar at this cutoff.');
      setObserved(market.history);
      let runId:string|undefined;
      try{
        const receipt:SavedRun=await request('/api/trading/forecast/workbench-runs',{method:'POST',signal:ac.signal,
          headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,
            horizon:leads,end:cutoff,current:jobs.filter(job=>job.offset===0).map(job=>job.id),
            historical:historical?ids:[],bot:simulateBot?bot:null,botInputs,setup:quick?{...captureSetup(),models:ids,visible:ids,horizon:leads,bot:undefined}:captureSetup()})});
        if(!isCurrent())return;
        runId=receipt.workbenchRunId;
      }catch{if(isCurrent())setRunRetention('Run history unavailable. Results can still be inspected here.');}
      if(!isCurrent())return;
      async function simulate(offset:number) {
        const update=(state:SimulationState)=>{if(isCurrent())setSimulations(old=>isCurrent()?{...old,[offset]:state}:old);};
        update({status:'running'});
        try {
          const data=await request('/api/trading/forecast/bot-backtest',{method:'POST',signal:ac.signal,headers:{'Content-Type':'application/json'},
            body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,end:cutoff,horizon:leads,offset,bot,
              ...botInputs,workbenchRunId:runId})});
          if(isCurrent()&&data.runRetention==='unconfirmed')setRunRetention('Some run results could not be retained.');
          if(isCurrent()&&frogOverlay&&data.conditioned){
            setCompareBot(true);
            setView(offset);
          }
          update({status:'complete',data});
        }catch(e){update({status:'error',message:String(e)});}
      }
      const work=async(queue:typeof jobs)=>{
        while(queue.length && isCurrent()) {
          const job=queue.shift()!, k=slot(job.id,job.offset);
          setResults(old=>isCurrent()?{...old,[k]:{status:'running'}}:old);
          try {
            const r:ComponentResult=await request('/api/trading/forecast',{method:'POST',signal:ac.signal,headers:{'Content-Type':'application/json'},
              body:JSON.stringify({projectId,deckId,cardId,symbol,timeframe,component:job.id,horizon:leads,end:cutoff,
                operation:job.offset?'backtest':'current',offset:job.offset||1,workbenchRunId:runId,
                ...(quick&&job.id==='kronos-mini.ohlc'?{countPathHorizon:7}:{}),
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
    if(reviewing) {
      const ids=change(checked,id);
      setReviewSelection({key:replayQuery,ids});
      setSelected(ids);
      return;
    }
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
    setDraggedChartHeight(undefined);
    setDisplay(setup.display||{});
    setJevInputs(setup.jevInputs||defaultJevInputs);
    setPriceLevels(setup.priceLevels||'custom');
    setShowTape(setup.showTape===true);
    setShowGamma(setup.showGamma===true);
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
  const history=reviewing?(replay?.history??(replayDay===savedReplay?.date?savedReplay?.previewHistory:undefined)??empty):current?.history||simulation?.history||(view===0?observed:empty);
  const actual=reviewing?(replay?.actual??empty):current?.actual||simulation?.actual||empty;
  const loadingHistory=view===0?historyPending:[...models.map(model=>results[slot(model.id,view)]),simulations[view]]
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
    if(!bounds?.height)return;
    if(quantChartFirst){
      const room=bounds.height-(split.current?.querySelector('.wb-divider')?.clientHeight??0);
      if(room>0)setChartShare(Math.max(0,Math.min(1,(clientY-bounds.top)/room)));
      return;
    }
    const room=Math.max(140,window.innerHeight-bounds.top-32);
    const height=Math.min(room,Math.max(140,clientY-bounds.top));
    setDraggedChartHeight(height);
    setChartShare(clampShare(height/bounds.height));
  };
  const toggleChartTable=()=>setChartShare(share=>share===1?defaultChartShare:1);
  const evidenceSummary=runRetention ? <p role="status">{runRetention}</p>
    : runReceipt && runReceipt.status!=='completed' ? <p role="status">Saved run is {runReceipt.status}.</p> : null;
  const countGroup=replay?.countEvidence??tradeChart?.countEvidence??(compareBot?simulation?.countEvidence:undefined);
  const chartControls = <>
    {!reviewing&&<div className="forecast-topbar" role="group" aria-label="Forecast workbench controls">
      {!quantChartFirst&&(marketControls||<span>{symbol} · {timeframe}</span>)}
      {!quantChartFirst&&<details><summary>Forecast next candle</summary>
        {(['kronos-mini.ohlc','bolt.sequence','chronos2.sequence'] as const).map(id=><button key={id} disabled={busy||marketPending||!symbol||!defaults[timeframe]||!models.some(m=>m.id===id&&!m.unavailableReason)}
          onClick={()=>void run([id])}>{models.find(m=>m.id===id)?.family??id}</button>)}
        {ensemble.length>0&&<button disabled={busy||marketPending||!symbol||!defaults[timeframe]} onClick={()=>void run(ensemble)}>Profit 16 and volatility ({ensemble.length})</button>}
      </details>}
      <label className="wb-horizon">Horizon <input aria-label="Forecast horizon" type="number" min="1" max="64" value={horizon}
        onChange={e=>{clearRun();setHorizon(e.target.value);}} /></label>
      <div className="wb-run-controls" role="group" aria-label="Run operations">
        {backtestEnabled&&<>
        <label><input type="checkbox" checked={includeForecast} disabled={busy}
          onChange={event=>setIncludeForecast(event.target.checked)}/>Forecast</label>
        <label><input type="checkbox" checked={includeBacktest} disabled={busy}
          onChange={event=>setIncludeBacktest(event.target.checked)}/>Backtest</label></>}
        <button className="forecast-run" disabled={busy||marketPending||!validH||!!botIssue||(!runForecast&&!runBacktest)||!defaults[timeframe]}
          title={botIssue||undefined}
          onClick={()=>{if(tradeChart)clearQualifiedForward?.();void run();}}>{busy?'Running…':'Run'}</button>
      </div>
    </div>}
    {!reviewing&&error&&<div className="forecast-error" role="alert">{error}</div>}
    {catalogStatus!=='ready'&&catalogStatus!=='loading'&&<div className="forecast-error" role="alert">{catalogStatus}
      <button onClick={()=>setCatalogRefresh(n=>n+1)}>Retry model catalog</button></div>}
    {tradeChart&&<div className="forecast-topbar">
      <button type="button" onClick={clearQualifiedForward}>Show Workbench forecasts</button>
    </div>}
  </>;
  const replayForecast = replay?.overlays.find(row => row.component === 'kronos-mini.ohlc')?.native?.candles?.chart;
  const replayTimes = useMemo(() => {
    const outcome=replay?.actual[0]?.timestamp;
    if (outcome && replayForecast?.steps.length && Date.parse(replayForecast.steps[0].timestamp)===Date.parse(outcome)) {
      return replayForecast.steps.map(step=>step.timestamp);
    }
    return replay?.actual.map(bar=>bar.timestamp);
  },[replay,replayForecast]);
  const chartHistory=assignedBot?.history??tradeChart?.history??history;
  const projection=scene.find(r=>r.component.startsWith('kronos-')&&shownModels.has(r.component)
    &&display[r.component]?.candles!==false&&r.native?.candles?.samplePaths?.length)?.native?.candles;
  const replayIsCurrent=!!replay&&replayRead?.key===replayQuery&&!!replayRead.data;
  const parameters=assignedBot?.parameters??(replay?.parameters||(replayIsCurrent?savedReplay?.parameters:undefined));
  const strategy=(assignedBot?.parameters.strategy as Record<string,unknown>|undefined)??parameters;
  const chartSymbol=assignedBot?.instrument??replay?.symbol??symbol;
  const chartTimeframe=assignedBot?.timeframe??replay?.timeframe??timeframe;
  const sheet=useIndicatorSheet(scope,chartHistory,!!quantChartFirst||!!assignedBot,chartTable==='indicators',
    assignedBot?undefined:projection,strategy,assignedBot?.strategy??(replayIsCurrent?savedReplay?.bot:undefined));
  const graph = <ForecastCandles symbol={chartSymbol} timeframe={chartTimeframe} history={chartHistory} actual={assignedBot||tradeChart?empty:actual}
      plots={sheet.plots} chartType={sheet.style} displayCandles={sheet.display} macdSignals={sheet.macdSignals}
      overlays={assignedBot?undefined:scene}
      colors={tradeChart?{...Object.fromEntries(tradeChart.overlays.filter(row=>row.task==='variance')
        .map(row=>[row.component,'#9a76df'])),'qualified-forecast-mean':'#efae61',...colors}:colors}
      shownModels={shownModels} display={display} onInspectTime={setInspectionTime}
      countCandles={quantChartFirst||assignedBot?undefined:countGroup?.candles} plainPriceChart={quantChartFirst||!!assignedBot}
      runKey={assignedBot?.id??(reviewing?(replayIsCurrent?replayQuery:previousReplay?.key):tradeChart?.cutoff??[view,viewCutoff||countGroup?.cutoff||'observed'].join('/'))}
      targets={assignedBot?undefined:reviewing?replayTimes:tradeChart?.targets??countGroup?.candles?.map(candle=>candle.target)??targets}
      origin={assignedBot?undefined:reviewing?replay?.origin:tradeChart?.origin??(current?.origin||simulation?.origin||(view===0?observed.at(-1):undefined))}
      context={assignedBot?undefined:reviewing?replay?.context:displayedContext}
      supercandle={quantChartFirst?(reviewing?replay?.supercandle:tradeChart?.supercandle):undefined}
      originLabel={reviewing?'Saved forecast cutoff':tradeChart?'Forward forecast':view===0?'Now':'Replay cutoff'}
      assignment={assignedBot} simulation={assignedBot?undefined:reviewing?replaySimulation:tradeChart?undefined:botChart}
      botDisplay={assignedBot?{...defaultBotDisplay,signals:true}:botDisplay}
      observedPrice={observedPriceReadout([],assignedBot?.history??history,assignedBot?empty:actual,assignedBot?.feed??'iex')?.description}
      profileMessage={quantChartFirst||assignedBot?'':profileMessage}
      loadingHistory={assignedBot?false:reviewing?!replay&&!replayProblem:loadingHistory} priceLevels={priceLevels}
      showGamma={showGamma&&view===0&&!reviewing&&!tradeChart&&!assignedBot}/>;
  const parameterDetails=parameters&&Object.keys(parameters).length>0&&<details>
    <summary>Strategy parameters</summary><pre>{JSON.stringify(parameters,null,2)}</pre>
  </details>;
  if(assignedBot)return <div className="kronos-panel wb-quant-full">
    <IndicatorInspector sheet={sheet}/>
    <div className="forecast-topbar" role="group" aria-label="Assigned bot candle view">
      <button type="button" onClick={onBackToBots}>Back to Bots</button>
      <strong>{chartSymbol} · {chartTimeframe} · {assignedBot.bot.replaceAll('_',' ')}</strong>
      {assignedBot.history.length>0&&<span>Saved candles through {assignedBot.history.at(-1)?.timestamp.slice(0,10)}</span>}
    </div>
    {!assignedBot.history.length&&<p role="status">No saved {chartTimeframe} candles for this assignment.</p>}
    <div className="wb-split" style={{'--wb-chart-weight':'1fr','--wb-result-weight':'0fr'} as React.CSSProperties}>{graph}</div>
    <div className="forecast-topbar quant-backtests-toolbar">
      {parameterDetails}
      <details><summary>Executed fills ({assignedBot.fills.length})</summary><ul>{assignedBot.fills.map(fill=><li key={fill.orderId}>
        {new Date(fill.timestamp).toLocaleString()} · {fill.symbol} · {fill.side} {fill.quantity} @ {fill.price}</li>)}</ul></details>
      {assignedBot.signal&&<span>{assignedBot.signal.phase} signal {assignedBot.signal.triggered?'triggered':'pending'}</span>}
      {!assignedBot.signal&&assignedBot.lastDecision&&<span>{assignedBot.lastDecision.replaceAll('_',' ')}</span>}
    </div>
  </div>;
  return <div className={'kronos-panel'+(quantChartFirst?' wb-quant-full':'')+(chartExpanded?' wb-chart-expanded':'')}>
    {quantChartFirst && <IndicatorInspector sheet={sheet} memory={(reviewing?replay?.context:displayedContext)?.liquidity?.marketMemory}
      gamma={view===0&&!reviewing&&!tradeChart?{enabled:showGamma,toggle:setShowGamma,options:displayedContext?.marketEvidence?.options}:undefined}/>}
    {reviewing&&<div className="forecast-topbar" role="group" aria-label="Saved candle review">
      <strong>{chartSymbol} · {chartTimeframe}</strong>
      <button type="button" aria-label="Previous session" disabled={replayPosition<=0} onClick={()=>stepReplay(-1)}>←</button>
      <span role={replayProblem?'alert':'status'}>{replayProblem|| (replayPending?'Reading saved candle…':replay?.cutoff?'Forecast cutoff '+replay.cutoff:'Reading saved candle…')}</span>
      <button type="button" aria-label="Next session" disabled={replayPosition<0||replayPosition>=savedReplay.sessions.length-1}
        onClick={()=>stepReplay(1)}>→</button>
      <button type="button" onClick={onShowForecasts}>Exit review</button>
      {parameterDetails}
    </div>}
    {!quantChartFirst ? chartControls : !reviewing&&<div className="forecast-topbar">{marketControls||<strong>{symbol} · {timeframe}</strong>}</div>}
    <div className="wb-split" ref={split} style={{ '--wb-chart-weight': `${chartShare}fr`, '--wb-result-weight': `${1-chartShare}fr`,
      ...(draggedChartHeight==null?{}:{'--wb-chart-height':`${draggedChartHeight}px`}) } as React.CSSProperties}>
    {graph}
    {!chartExpanded&&<div className="wb-divider" role="separator" aria-orientation="horizontal" aria-label="Resize chart and model palette"
      aria-valuemin={quantChartFirst?0:30} aria-valuemax={quantChartFirst?100:90}
      aria-valuenow={Math.round(chartShare*100)} tabIndex={0}
      title={quantChartFirst?'Click to show or hide models and backtests. Drag to resize.':'Drag to resize'}
      onPointerDown={event=>{
        if(event.button!==0)return;
        event.currentTarget.setPointerCapture(event.pointerId);
        if(quantChartFirst){
          chartDrag.current={pointerY:event.clientY,dividerTop:event.currentTarget.getBoundingClientRect().top,moved:false};
          return;
        }
        resize(event.clientY);
      }}
      onPointerMove={event=>{
        if(!event.currentTarget.hasPointerCapture(event.pointerId))return;
        const drag=chartDrag.current;
        if(!quantChartFirst){resize(event.clientY);return;}
        if(!drag||(!drag.moved&&event.clientY===drag.pointerY))return;
        drag.moved=true;
        resize(drag.dividerTop+event.clientY-drag.pointerY);
      }}
      onPointerUp={()=>{
        const drag=chartDrag.current;
        chartDrag.current=null;
        if(quantChartFirst&&drag&&!drag.moved)toggleChartTable();
      }}
      onLostPointerCapture={()=>{chartDrag.current=null;}}
      onPointerCancel={()=>{chartDrag.current=null;}}
      onKeyDown={event=>{
        if(quantChartFirst&&(event.key==='Enter'||event.key===' ')){
          event.preventDefault();toggleChartTable();return;
        }
        const delta=event.key==='ArrowDown'?0.04:event.key==='ArrowUp'?-0.04:0;
        if(!delta)return;
        event.preventDefault();
        if(quantChartFirst){
          setChartShare(previous=>Math.max(0,Math.min(1,previous+delta)));
        }else{
          setDraggedChartHeight(undefined);setChartShare(previous=>clampShare(previous+delta));
        }
      }}><span /></div>}
    <div className="wb-results" inert={quantChartFirst&&chartShare===1}>
      {quantChartFirst&&<div className="wb-panel-handle">
        <div className="wb-panel-tabs" role="tablist" aria-label="Load into chart">
          <button id="wb-model-tab" type="button" role="tab" aria-selected={chartTable==='models'}
            aria-controls="forecast-model-results" onClick={()=>setChartTable('models')}>Forecast Models</button>
          <button id="wb-bots-tab" type="button" role="tab" aria-selected={chartTable==='bots'}
            aria-controls="saved-chart-results" onClick={()=>setChartTable('bots')}>Bots</button>
          <button id="wb-indicators-tab" type="button" role="tab" aria-selected={chartTable==='indicators'}
            aria-controls="chart-readings" onClick={()=>setChartTable('indicators')}>Indicators</button>
          <button id="wb-backtests-tab" type="button" role="tab" aria-selected={chartTable==='backtests'}
            aria-controls="saved-chart-results" onClick={()=>setChartTable('backtests')}>Backtests</button>
        </div>
      </div>}
      {quantChartFirst&&chartTable==='indicators'&&<div id="chart-readings" className="wb-panel-content"
        role="tabpanel" aria-labelledby="wb-indicators-tab"><IndicatorSheet sheet={sheet}/></div>}
      {quantChartFirst&&(chartTable==='bots'||chartTable==='backtests')&&<div id="saved-chart-results" className="wb-panel-content"
        role="tabpanel" aria-labelledby={chartTable==='bots'?'wb-bots-tab':'wb-backtests-tab'}>
        <QuantBacktests projectId={projectId} deckId={deckId} cardId={cardId}
          tableMode={chartTable} selectedReplayId={savedReplay?.resultId} onReviewCandles={onReviewCandles?selection=>{
            setFocused(null);setModelSort(undefined);setReviewSelection(undefined);
            setVisible(['kronos-mini.ohlc']);onReviewCandles(selection);setChartTable('models');
          }:undefined}/>
      </div>}
      {!quantChartFirst&&!reviewing&&evidenceSummary}
      {!quantChartFirst&&<div className="wb-panel-handle">
        <div className="wb-panel-tabs" role="tablist" aria-label="Workbench panels">
          <button id="wb-model-tab" type="button" role="tab" aria-selected={panel==='models'} aria-controls="forecast-model-results"
            onClick={()=>openPanel('models')}>Forecast Models <small>{catalogStatus==='loading'?'Loading…':catalogStatus==='ready'?list.length+'/'+models.length:'Unavailable'}</small></button>
          {backtestEnabled&&<button id="wb-bot-tab" type="button" role="tab" aria-selected={panel==='bots'} aria-controls="trading-bot-results"
            onClick={()=>openPanel('bots')}>Trading Bots{bot&&<small>1 selected</small>}</button>}
        </div>
        <button type="button" className="wb-expand" aria-label={chartExpanded?'Show model results':'Expand chart'}
          title={chartExpanded?'Show results':'Expand chart'} aria-expanded={!chartExpanded}
          aria-controls={panel==='models'?'forecast-model-results':'trading-bot-results'}
          onClick={()=>setChartExpanded(!chartExpanded)}>{chartExpanded?'▴':'▾'}</button>
        <button type="button" aria-expanded={setupsOpen} onClick={()=>setSetupsOpen(!setupsOpen)}>Setups</button>
        {!reviewing&&<div className="wb-run-status">
          <span role="status" aria-label="Forecast run status"><strong>Forecast</strong> · {forecastStatus}</span>
          {backtestEnabled&&<span role="status" aria-label="Backtest run status"><strong>Backtest</strong> · {backtestStatus}
            {botIssue&&' · '+botIssue}</span>}
        </div>}
      </div>}
      {(!quantChartFirst||(chartTable==='models'&&!reviewing&&(Object.keys(simulations).length>0||backtestOffsets.some(n=>models.some(m=>results[slot(m.id,n)])))))&&<div className="wb-view-row" hidden={chartExpanded}>
        <span>{layers.length} on chart · {list.length} models selected</span>
        {backtestEnabled&&!reviewing&&<label className="wb-chart-view">Chart view <select aria-label="Forecast view" value={view} onChange={e=>{
          setInspectionTime(null);setView(Number(e.target.value));
        }}><option value={0}>Current</option>
          {backtestOffsets.map(n=>{const r=models.map(m=>results[slot(m.id,n)]?.result).find(v=>v?.status==='complete');
            const stamp=simulations[n]?.data?.cutoff||r?.cutoff;
            return <option key={n} value={n} disabled={!stamp&&view!==n}>Backtest · {stamp?.slice(0,16).replace('T',' ')||n+' window'+(n===1?'':'s')+' back'}</option>;})}</select></label>}
      </div>}
      <div id="forecast-model-results" className="wb-panel-content" role="tabpanel" aria-labelledby="wb-model-tab"
        ref={modelList} tabIndex={0} hidden={quantChartFirst?chartTable!=='models':chartExpanded||panel!=='models'}>
      {quantChartFirst&&<>
        {chartControls}
        <details onToggle={e=>setCountOpen(e.currentTarget.open)}>
          <summary>Count and forecast settings</summary>
          {ensemble.length>0&&<div className="wb-view-row">
            <button type="button" disabled={busy} onClick={()=>{setSelected(ensemble);if(reviewing)setReviewSelection({key:replayQuery,ids:ensemble});}}>Count defaults ({ensemble.length})</button>
            <span>{checked.length} selected · {layers.length} visible</span>
          </div>}
          {bot&&<BotForecastControls bots={bots} bot={bot} settings={botSettings} disabled={busy} timeframe={timeframe}
            modelReplays={modelReplays} strategy={botStrategy} directions={directions}
            onSetting={(key,value)=>{clearBacktest();setBotSettings(prev=>({...prev,[key]:value}));}}
            onModelReplays={value=>{clearBacktest();setModelReplays(value);}}
            onStrategy={value=>{clearBacktest();setBotStrategy(value);}}/>}
          {countOpen&&onReviewCandles&&<QuantBacktests projectId={projectId} deckId={deckId} cardId={cardId}
            tableMode="count" activeSymbol={symbol} onReviewCandles={onReviewCandles}/>}
        </details>
      </>}
      {!quantChartFirst&&<header><input aria-label="Find a model" ref={searchBox} placeholder="Find a model"
        value={search} onChange={event=>setSearch(event.target.value)}/>
        <button type="button" title="Show all selected models on the chart"
          disabled={!list.length} onClick={()=>{setFocused(null);setVisible(previous=>[...new Set([...previous,...selected])]);}}>Show selected</button>
      </header>}
      {!quantChartFirst&&list.some(model=>model.id==='jev.relative'||model.id==='jev.barrier')&&<details>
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
      {!reviewing&&viewResults.length>scene.length&&<p>Some results use a different cutoff from this chart.</p>}
      {!quantChartFirst&&inspector.length>0&&<div className="wb-candle-inspector" aria-label="Forecast candle inspector">
        <time dateTime={new Date(inspectionTime!).toISOString()}>{new Date(inspectionTime!).toISOString().slice(0,10)}</time>
        {inspector.map(item=><span key={item.id}>
          <strong style={{color:layerColor(item.id,colors)}}>{item.name}</strong> {item.value}
        </span>)}
      </div>}
      {quantChartFirst&&reviewing&&replay&&<small>{replay.title} · {replay.modelRoster==null?'Model roster unavailable':
        replay.modelRoster.length?replay.modelRoster.length+' recorded models':'Original rules · no forecast models'}</small>}
      {quantChartFirst&&<div className="wb-model-sort" role="group" aria-label="Sort forecast models">
        {([['selected','Selected'],['family','Model'],['use','Use'],['coverage','Status']] as const).map(([key,label])=>
          <button key={key} type="button" onClick={()=>setModelSort({key,asc:modelSort?.key===key?!modelSort.asc:key!=='selected'})}
            aria-pressed={modelSort?.key===key}>{label}{modelSort?.key===key?(modelSort.asc?' ▴':' ▾'):''}</button>)}</div>}
      {paletteModels.map(m=>{
        const offsets=backtestOffsets, state=results[slot(m.id,0)],past=offsets.map(i=>results[slot(m.id,i)]);
        const done=past.filter(s=>s?.status==='complete').length,failed=past.filter(s=>s?.status==='error'||s?.status==='unavailable');
        const savedModel=replay?.coverage.find(row=>row.component===m.id);
        const r=scene.find(row=>row.component===m.id);
        const inspected:State|undefined=reviewing||tradeChart?(r?{status:'complete',result:r}:savedModel?{
          status:r?'complete':savedModel.status==='pending'?'queued':'unavailable',result:r,message:savedModel.reason,
        }:undefined):results[slot(m.id,view)];
        const detailLayers=displayLayers(m,r);
        const optionForecastId=timeframe==='1Day'&&r?.phase==='current'&&r.native?.candles?.samplePaths?.length?r.forecastId:undefined;
        return <ForecastModelRow key={m.id} name={m.family} use={m.use} task={m.task} color={layerColor(m.id,colors)}
          result={r} status={(reviewing||tradeChart?inspected:state)|| (m.unavailableReason?{status:'unavailable',message:m.unavailableReason}:undefined)}
          inspectedStatus={inspected} historical={reviewing||view!==0}
          complete={done} windows={backtestEnabled?offsets.length:0} failed={failed.length} backtestStarted={past.some(Boolean)}
          selected={checked.includes(m.id)} shown={shownModels.has(m.id)}
          focused={activeFocus===m.id} canFocus={scene.some(result=>result.component===m.id)&&!!r?.native}
          onSelect={()=>toggleModel(m.id)} onShow={()=>toggleVisible(m.id)}
          onFocus={()=>setFocused(previous=>previous===m.id?null:m.id)}
          onColor={color=>setColors(previous=>({...previous,[m.id]:color}))}
          settings={<>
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
            {m.countRole==='single_candle'&&<><dt>Count alignment</dt><dd>Requires a forecast issued for one candle.</dd></>}
            {m.unavailableReason&&<><dt>Availability</dt><dd>{m.unavailableReason}</dd></>}
            {m.archiveOnly&&<><dt>Use</dt><dd>Alternative checkpoint for independent forecasting</dd></>}
          </dl></>}>
            {view!==0&&state?.result?.native&&<p>Current forecast · {state.result.native.label}</p>}
            <div>{r?.native?.label || inspected?.message || m.unavailableReason || 'Awaiting forecast.'}
              {onUseOptionsForecast&&optionForecastId&&r&&
                <button type="button" onClick={()=>onUseOptionsForecast(optionForecastId,r.targets)}>Use in Options</button>}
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
                <details><summary>Model details</summary><pre>{JSON.stringify(r.native.detail,null,2)}</pre></details>}
            </div>
        </ForecastModelRow>;
      })}
      {!paletteModels.length&&models.length>0&&<p>No matching models.</p>}
      </div>
      {backtestEnabled&&<div id="trading-bot-results" className="wb-panel-content" aria-labelledby="wb-bot-tab"
        hidden={quantChartFirst?chartTable!=='bots'||reviewing:chartExpanded||panel!=='bots'}>
        <TradingBotPanel separateForecast={quantChartFirst} bots={bots} bot={bot} second={second} settings={botSettings} disabled={busy} timeframe={timeframe}
          modelReplays={modelReplays} display={botDisplay} run={simulations[view]} compare={compareBot} onCompare={setCompareBot}
          catalog={indicators} examples={examples} directions={directions} strategy={botStrategy}
          onStrategy={value=>{clearBacktest();setBotStrategy(value);}}
          onBot={id=>{clearBacktest();setBot(id);if(quantChartFirst)setIncludeBacktest(!!id);setBotStrategy(botTemplate(bots.find(item=>item.id===id)?.template));}}
          onSecond={value=>{clearBacktest();setSecond(value);}}
          onSetting={(field,value)=>{clearBacktest();setBotSettings(previous=>({...previous,[field]:value}));}}
          onModelReplays={show=>{clearBacktest();setModelReplays(show);}}
          onLayer={(layer,show)=>setBotDisplay(previous=>({...previous,[layer]:show}))}
          onIndicator={(label,visible)=>setBotDisplay(previous=>({...previous,indicators:{...previous.indicators,[label]:visible}}))}/>
      </div>}
    </div>
    </div>
    {!quantChartFirst&&<RightGlassDrawer title="Saved setups" isOpen={setupsOpen} onClose={()=>setSetupsOpen(false)}
      storageKey="forecast.setups.inspector" compact defaultWidth={440} minWidth={260}>
      <div style={{fontSize:12}}>
        <p>US equities · saved in this browser</p>{Object.entries(saved).map(([n,s])=><button key={n} onClick={()=>{setName(n);apply(s);}}>{n} · {s.symbol} · {s.timeframe}</button>)}
          <label>Setup name<input value={name} onChange={e=>setName(e.target.value)}/></label>
          <button disabled={!name.trim()||!validH} onClick={save}>Save setup</button>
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
      </div>
    </RightGlassDrawer>}
  </div>;
}
