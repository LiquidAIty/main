/**
 * Entity: Trading
 * Relationship: Shares selected backtests between Parametric and Optimizer and opens an exact ticker, bot and study in the existing solution explorer.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import type { EquityPoint } from './tradingState';
import { applicationFetch } from '../../lib/applicationApi';
import { QuantStudyControls, submitWithReceipt, type Definition } from './QuantStudyControls';
import { CandidateTools, periodLabels, QuantResultsSheet, useCandidates, type Point } from './QuantResultsSheet';
import { QuantSurface } from './QuantSurface';
import { useStudyPalette } from './QuantPalette';
import { studyTitle, throughDate, useNativeTrials, usePlayback } from './useNativeTrials';
import RightGlassDrawer from '../../components/graph/RightGlassDrawer';
import type { SavedStudyChoice } from './SavedBotResults';
import type { SavedReplaySelection } from './QuantBacktests';
import './quantOptimization.css';


type Eligibility = {status:string;reason:string;eligibleForValidation:boolean;originalNetProfit:number|null;incrementalNetProfit:number|null};
type Impact = {P0:number;PL:number|null;PLBasis:string;PTReason:string;originalFeasible:boolean;
  actualCount:{id:string;PA:number;addedLotProfit:number|null}[];
  observed:{distinctPositions:number;heldDecisionBars:number;pricedAddBars:number;pricedExitBars:number}};
type Design = {ticker:string; bot:string; countMode?:string;forecastModel?:string;parameters:Record<string,string[]>; objectives:Record<string,string>;
  limits:Record<string,[number|null,number|null]>;profitRetention?:number|null;pilotOnly?:boolean};
type Detail = {simulation:Point; configuration:Record<string,string>; strategy:{engine:string;settings:unknown};equity?:EquityPoint[];policy?:unknown;startingCapital?:number;
  statistics?:{sr_annual:number|null;dsr_all:number|null;trials:number;valid_trials:number;reason?:string}|null;
  neighborhood?:{trainingNeighbors:number;medianTrainingPnl:number|null;worstTrainingDrawdown:number|null};
  baseline:{id:string;pnl:number;drawdown:number;exposure:number;peak_commitment?:number}|null;validation:string;referenceModels:Record<string,string[]>;
  eligibility?:Eligibility;savedCandidate?:{qualification?:string;status:string};impact?:Impact;
  exitCountStudy?:{native:{eligible:boolean;pnl:number|null};
    summary:{held:number;valid:number;evaluated:number;signals:number;fills:number}|null;
    definition:{calibration:{through:string;probabilityCutoff:number|null};reversal:string;quantile:string;volatility:string};
    fills:{session:string;cutoff:string;score:number|null;votes:Record<string,boolean|null>;
      reversal:{probability?:number};quantile:{lower?:number;upper?:number};
      riskDistance:number|null;orderId:string|null;fillIds:number[]}[]};
  months:{month:string;pnl:number;equity:number}[];
  fills:{order_id:string;session:string;side:string;quantity:number;price:number;fee:number}[]};
type Results = {period:string[]; markets:string[]; bots:string[]; parameters:string[]; metrics:Record<string,string>;
  botLabels?:Record<string,string>;parameterLabels?:Record<string,string>;
  accountBasis?:string;combinedMarkets?:boolean;
  coverage?:{originals?:number;profit16?:number};hasValidation?:boolean;
  archivedDemo?:boolean;marketStudies?:Record<string,string>;references?:Record<string,number>;
  research?:{rosterComparison:Record<string,number>;reverse:Record<string,number>;exits:Record<string,number>};
  studiedProfile?:{title:string;directional:string[];volatility:string[];referencePnl:number;policy:Record<string,unknown>;recipes:Record<string,unknown>;
    capitalPerAccount:number;accounts?:{ticker:string;bot:string;netProfit:number;endingEquity:number}[]};
  pilot?:{ticker:string;budget:number;newEvaluations:number;cells:Record<string,{opening_allocation:number;agreement_multiplier:number;kronos:string;receipt:string|null}[]>};
  search?:{phase?:string;currentGeneration?:number;seconds?:number;algorithmId?:string;algorithmVersion?:number;
    trainingStopReason?:string;stopReason?:string};studyStatus?:string;expected?:number;settled?:number;reused?:number;failures?:string[];failure?:string;
  configurations:Record<string,Record<string,string|number|boolean|null>>;rows:Point[];frontier:string[];detail:Detail|null;
  feasibleIds?:string[];eligibleIds?:string[];eligibility?:Record<string,Eligibility>;outcomeCounts?:Record<string,number>;
  generations:{train_end:string;generation:number;evaluated:number;pareto:number;bestPnl:number|null;frontierChanged?:boolean;population?:string[]}[]};
const initial:Design = {ticker:'',bot:'',parameters:{},objectives:{peak_commitment:'min',pnl:'max'},limits:{}};
const baseNames:Record<string,string>={entry:'Entry',pyramid:'Pyramiding',exit:'Exit',volatilityPyramid:'Volatility sizing',kronos:'Kronos',
  pyramid_strength:'Pyramid strength',opening_allocation:'Opening allocation',agreement_multiplier:'GARCH agreement multiplier',
  entryLength:'Entry lookback',exitLength:'Exit lookback',allocation:'Allocation',stopMultiple:'ATR stop multiplier'};
const pct = new Intl.NumberFormat(undefined,{style:'percent',maximumFractionDigits:2});
const num = new Intl.NumberFormat(undefined,{maximumFractionDigits:2});
const tickMoney=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',notation:'compact',maximumFractionDigits:2});
const exactMoney=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'});
const monetary=new Set(['cumulative_capital','period_net','avg_active_capital','pnl_per_1000','gross_wins','minimum_cash','worst_loss','pnl','original_pnl','count_improvement','realized_pnl','unrealized_pnl','peak_commitment','avg_commitment','peak_funding','exposure','fees','dollar_drawdown','median_trade','mean_trade','gross_losses']);
const defaultColumns=['pnl','count_improvement','realized_pnl','unrealized_pnl','peak_commitment','dollar_drawdown','drawdown','peak_efficiency','trades'];
const percentages = new Set(['drawdown','win_rate','capital_return','net_return','commitment_return','peak_efficiency','positive_months','turnover']);
const finite = (value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value);
const elapsedDays=new Intl.NumberFormat('en-US',{maximumFractionDigits:5});
function format(key:string,val:unknown) {
  if(!finite(val)) return '—';
  if(key==='invested_days')return elapsedDays.format(val);
  return (percentages.has(key)?pct:num).format(val);
}

function ticks(low:number|null,high:number|null):number[] {
  if(low===null||high===null)return [];
  if(low===high)return [low];
  const rough=(high-low)/5;
  const power=10**Math.floor(Math.log10(rough));
  const step=power*([1,2,2.5,5,10].find(n=>n*power>=rough)??10);
  const values:number[]=[];
  for(let i=Math.ceil(low/step);i<=Math.floor(high/step);i++)values.push(i===0?0:i*step);
  return values;
}

export function bubbleRadius(value:unknown,maximum:number|null) {
  return finite(value)&&value>0&&maximum!==null&&maximum>0?21*Math.sqrt(value/maximum):null;
}

function metricColor(value:number,low:number,high:number) {
  const t=high===low?.5:Math.min(1,Math.max(0,(value-low)/(high-low)));
  const stops=[[54,111,174],[58,171,184],[154,174,138],[241,174,78]];
  const step=Math.min(2,Math.floor(3*t)),mix=3*t-step;
  return 'rgb('+stops[step].map((v,i)=>Math.round(v+(stops[step+1][i]-v)*mix)).join(',')+')';
}

function ConvergencePlot({generations,selected,onSelect}:{generations:Results['generations'];selected:number|null;onSelect:(generation:number)=>void}) {
  const points=generations.flatMap(g=>finite(g.bestPnl)?[{...g,bestPnl:g.bestPnl}]:[]);
  if(!points.length)return <figure className="lab-analysis-graph"><p>No measured generations in this view.</p></figure>;
  const low=Math.min(...points.map(g=>g.bestPnl)),high=Math.max(...points.map(g=>g.bestPnl));
  const end=Math.max(...points.map(g=>g.generation));
  const x=(generation:number)=>75+(end===1?.5:(generation-1)/(end-1))*590;
  const y=(pnl:number)=>235-(high===low?.5:(pnl-low)/(high-low))*195;
  return <figure className="lab-analysis-graph"><div className="lab-axis-layout"><svg viewBox="0 0 720 295" aria-label="Best net P&L by generation">
    <text x="75" y="22">Best net P&amp;L ($)</text><line x1="75" x2="75" y1="25" y2="245"/><line x1="75" x2="678" y1="245" y2="245"/>
    {ticks(low,high).map(value=><text key={value} x="66" y={y(value)+4} textAnchor="end">{tickMoney.format(value)}</text>)}
    {points.map(g=><g key={g.generation} role="button" tabIndex={0} aria-pressed={selected===g.generation}
      aria-label={'Generation '+g.generation+' · '+g.evaluated+' evaluated · '+tickMoney.format(g.bestPnl)} onClick={()=>onSelect(g.generation)}
      onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();onSelect(g.generation);}}}>
      <circle cx={x(g.generation)} cy={y(g.bestPnl)} r={selected===g.generation?10:7} fill={metricColor(g.bestPnl,low,high)} />
      <text x={x(g.generation)} y="264" textAnchor="middle">{g.generation}</text></g>)}
    <text x="375" y="285" textAnchor="middle">Generation</text></svg></div></figure>;
}

export function axisFrontier(rows:Point[], x:string, y:string, dx:'min'|'max',dy:'min'|'max'):Set<string> {
  const order=(a:number,b:number,d:'min'|'max')=>d==='min'?a-b:b-a;
  const points=rows.flatMap(row=>{
    const a=row[x],b=row[y];
    return finite(a)&&finite(b)?[{id:row.id,a,b}]:[];
  }).sort((l,r)=>order(l.a,r.a,dx)||order(l.b,r.b,dy));
  const ids=new Set<string>();
  let best:number|undefined;
  for(let i=0;i<points.length;){
    const {a,b}=points[i];
    const improves=best===undefined||order(b,best,dy)<0;
    if(improves) best=b;
    // Every exact tie at the best Y for this X is equivalent.
    do { if(improves&&points[i].b===b) ids.add(points[i].id); i++; }
    while(i<points.length&&points[i].a===a);
  }
  return ids;
}
function readSaved(key:string):Record<string,Design> {
  try { return JSON.parse(localStorage.getItem(key) || '{}') ?? {}; } catch { return {}; }
}
function exportSolution(data:unknown) {
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  const link=document.createElement('a'); link.href=url; link.download='quant-solution.json'; link.click();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
}

export function QuantOptimization({projectId,deckId,cardId,initialStudy,renderEquity,parametric,active=true,researchDraft,onOpenCandles,onSolutionChange,selectedReplayId,candleBacktestsSlot}:{projectId:string;deckId:string;cardId:string;initialStudy?:SavedStudyChoice;renderEquity?:(points:EquityPoint[])=>ReactNode;parametric?:boolean;
  onOpenCandles?:(selection:SavedReplaySelection)=>void;
  onSolutionChange?:(selection:SavedReplaySelection)=>void;
  selectedReplayId?:string;
  candleBacktestsSlot?:HTMLDivElement|null;
  active?:boolean;researchDraft?:{ticker:string;bot:string;settings:Record<string,number>}}) {
  const storage=JSON.stringify(['quant-designs',projectId,deckId,cardId]);
  const [mappingOpen,setMappingOpen]=useState(false);
  const [link]=useState(()=>new URLSearchParams(window.location.search));
  const [linkStatus,setLinkStatus]=useState('');
  const [saved,setSaved]=useState(()=>readSaved(storage));
  const [name,setName]=useState('');
  const [design,setDesign]=useState<Design>(()=>initialStudy?{ticker:initialStudy.definition.ticker,bot:initialStudy.definition.bot+'/long',
    parameters:{},objectives:initialStudy.definition.objectives,limits:initialStudy.definition.limits}:{
    ...initial,ticker:link.get('market')||initial.ticker,bot:link.get('strategy')||'',countMode:link.get('policy')||'',forecastModel:link.get('forecastModel')||''});
  const [solution,select]=useState(link.get('receipt')||'');
  const [studyId,setStudyId]=useState(initialStudy?.id??link.get('quantStudy')??'');
  const [annualProfile,setAnnualProfile]=useState<'profit16'|'comparison'>(link.get('archive')==='comparison'?'comparison':'profit16');
  const [displayPopulation,setDisplayPopulation]=useState(()=>link.get('population')??(parametric===undefined?'profitable':'upper'));
  const [rank,setRank]=useState({key:'pnl',ascending:false});
  const population=parametric!==undefined?'all':displayPopulation==='failed'||displayPopulation==='all'?displayPopulation:'profitable';
  const capitalFront=displayPopulation==='capital';
  const paretoOnly=!parametric&&(displayPopulation==='pareto'||capitalFront);
  const [strategyMode,setStrategyMode]=useState('all');
  const [studySlot,setStudySlot]=useState<HTMLDivElement|null>(null);
  const [candleReplayError,setCandleReplayError]=useState('');
  const [copyState,setCopyState]=useState('');
  const filterPanel=useRef<HTMLDetailsElement>(null);
  const [cohort,setCohort]=useState<"training"|"validation"|null>(link.get('cohort')==='training'?'training':link.get('cohort')==='validation'?'validation':null);
  const [generation,setGeneration]=useState(link.get('generation')||'');
  const [savedSolution,setSavedSolution]=useState('');
  const [loaded,setLoaded]=useState<{scope:string;response:Results}>();
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(true);
  const [refresh,setRefresh]=useState(0);
  const [dimensions,setAxes]=useState([link.get('xMetric')||(paretoOnly&&!capitalFront?'drawdown':'peak_commitment'),link.get('yMetric')||'pnl',link.get('colorMetric')||'peak_efficiency',link.get('sizeMetric')||'drawdown']);
  const [colorBy,setColorBy]=useState(link.get('colorMetric')||'peak_efficiency');
  const [view,setView]=useState('Bubble chart');
  const surface=!!parametric;
  const [annual,setAnnual]=useState(surface || (parametric===false && !initialStudy &&
    !!link.get('quantStudy') && !link.get('receipt') && !link.get('market')));
  const nativeMode=surface||annual;
  useEffect(()=>{if(surface)setAnnual(true);},[surface]);
  const native=useNativeTrials({projectId,deckId,cardId},nativeMode&&active);
  const [markets,setMarkets]=useState<string[]>([]);
  const [bots,setBots]=useState<string[]>([]);
  const [category,setCategory]=useState('');
  const [timeframe,setTimeframe]=useState('');
  const [retainedDetail,setNativeDetail]=useState<Detail|null>(null);
  const detailCache=useRef(new Map<string,Detail>());
  const nativeResult=useMemo<Results|undefined>(()=>{
    const group=native.bundle;
    if(!group)return;
    const date=group.studies[0].definition;
    const trials=native.data.filter(r=>(!markets.length||markets.includes(String(r.ticker)))&&(!bots.length||bots.includes(r.bot))&&
      (!category||r.category===category)&&(!timeframe||r.timeframe===timeframe));
    return {period:[date.first,date.last],markets:Array.from(new Set(group.studies.map(s=>s.definition.ticker))).sort(),
      bots:Array.from(new Set(native.data.map(r=>r.bot))).sort(),rows:trials,parameters:[],metrics:native.metrics,frontier:[],
      configurations:{},detail:null,generations:[],parameterLabels:native.parameterLabels,
      studyStatus:group.studies.find(s=>['running','stopping'].includes(s.status))?.status??group.studies[0].status};
  },[native.bundle,native.data,native.parameterLabels,markets,bots,category,timeframe,native.metrics]);
  const [parallelAxes,setParallelAxes]=useState(['peak_commitment','drawdown','peak_efficiency','pnl']);
  const [plot,setPlot]=useState<SVGSVGElement|null>(null);
  const [plotWidth,setPlotWidth]=useState(720);
  const [hovered,setHovered]=useState<{id:string;x:number;y:number;count:number}>();
  const [controls,setControls]=useState<'chart'|'study'|null>(null);
  const [share,setShare]=useState<number>();
  const split=useRef<HTMLDivElement>(null);
  const previousShare=useRef<number|undefined>(undefined);
  const [inspecting,inspect]=useState(!!solution);
  const scrollArea=useRef<HTMLDivElement>(null);
  const previousScroll=useRef(0);
  const [mapping,setMapping]=useState<number|null>(null);
  const [availableHeight,setAvailableHeight]=useState(0);
  const [selectionFirst,setSelectionFirst]=useState(true);
  const [additionalColumns,setAdditionalColumns]=useState<string[]>([]);
  const [panelOpen,setPanelOpen]=useState(false);
  useEffect(()=>{if(researchDraft){setAnnual(false);setPanelOpen(true);}},[researchDraft]);
  const pull=useRef<{y:number;height:number;moved:boolean;pointer:number}|null>(null);
  useEffect(()=>{
    if(!split.current||typeof ResizeObserver==='undefined')return;
    const resize=new ResizeObserver(entries=>{
      for(const {target,contentRect} of entries){
        if(target===plot&&contentRect.width>0)setPlotWidth(Math.round(contentRect.width));
        if(target===split.current)setAvailableHeight(Math.round(contentRect.height));
      }
    });
    if(plot)resize.observe(plot);
    resize.observe(split.current);
    return ()=>resize.disconnect();
  },[plot,!!loaded,!!nativeResult,nativeMode]);
  const room=Math.max(1,(availableHeight||604)-20);
  const height=Math.round(room*(share??(surface?1:.58)));
  const sheetOnly=height===0,chartOnly=height===room;
  const plotHeight=Math.max(174,height-2);
  function moveDivider(px:number,released=false){
    if(!sheetOnly&&!chartOnly&&!pull.current)previousShare.current=share;
    setShare(px<=0||released&&px<Math.min(72,room*.19)?0:px>=room||released&&room-px<Math.min(60,room*.19)?1:px/room);
    setHovered(undefined);
  }
  function restoreSplit(){
    setShare(sheetOnly||chartOnly?(previousShare.current??(surface?.62:undefined)):undefined);
  }
  const left=64,right=plotWidth-36,top=44,bottom=plotHeight-55;
  const [histogram,setHistogram]=useState('pyramid');
  const [overlap,setOverlap]=useState<string[]>([]);
  const sheet=useRef<HTMLDivElement>(null);
  const analysisSheetSlot=useRef<HTMLDivElement>(null);
  const [sheetHost]=useState(()=>{
    const element=document.createElement('div');
    element.style.display='contents';
    return element;
  });
  const [selectedGroup,setSelectedGroup]=useState<string[]>([]);
  function bringSelectionToTop(){
    setSelectionFirst(true);
    if(sheet.current){
      sheet.current.scrollTop=0;
      sheet.current.scrollLeft=0;
      const area=scrollArea.current;
      if(area&&!sheetOnly){
        const below=sheet.current.getBoundingClientRect().top+100-area.getBoundingClientRect().bottom;
        if(below>0)area.scrollTop+=below;
      }
    }
  }
  function chooseRow(id:string,ids:string[]=[]){
    if(surface)setMappingOpen(false);
    select(id);setSelectedGroup([]);setOverlap(ids);setHovered(undefined);inspect(!!id);
    bringSelectionToTop();
  }
  function openCandleSheetRow(id:string,openInspector=false){
    const row=result?.rows.find(item=>item.id===id);
    if(!row||typeof row.ticker!=='string'||row.timeframe==='5Min'||
      !(typeof row.studyId==='string'||/^[^/]+\/[^/]+\/long\/[^/]+$/.test(id))){
      setCandleReplayError('This result has no supported saved candle replay.');
      return;
    }
    setCandleReplayError('');
    chooseRow(id);
    if(!openInspector)inspect(false);
    onOpenCandles?.({receiptId:id,resultId:row.studyId?id:id.replace('/long/','/'),runId:String(row.studyId??'annual-study'),
      symbol:row.ticker,bot:row.bot.split('/')[0],inspect:openInspector,date:'latest',sessions:[]});
  }
  function highlightRow(id:string){
    inspect(false);
    select('');
    setOverlap([]);
    setSelectedGroup([id]);
    setSelectionFirst(false);
    setHovered(undefined);
    if(sheetOnly&&!surface)restoreSplit();
    if(!surface&&view!=='Parallel coordinates')setView('Bubble chart');
  }
  function toggleSheet(){
    if(!sheetOnly)previousScroll.current=scrollArea.current?.scrollTop??0;
    if(sheetOnly)restoreSplit();
    else moveDivider(0);
    setHovered(undefined);setMapping(null);
    if(!sheetOnly)inspect(false);
    requestAnimationFrame(()=>{if(scrollArea.current)scrollArea.current.scrollTop=sheetOnly?previousScroll.current:0;});
  }
  function chooseGroup(ids:string[]){
    select(ids.length===1?ids[0]:'');setOverlap([]);setSelectedGroup(ids);
    bringSelectionToTop();
  }
  async function copyChartLink(){
    const url=new URL(window.location.href);
    for(const [key,value] of Object.entries({workspace:'quant',quantView:surface?'parametric':'optimization',quantStudy:studyId,archive:annualProfile,
      market:design.ticker,strategy:design.bot,policy:design.countMode,forecastModel:design.forecastModel,population:surface?'':displayPopulation,cohort,
      receipt:solution,generation,xMetric:dimensions[0],yMetric:dimensions[1],sizeMetric:dimensions[3],colorMetric:colorBy})){
      if(value)url.searchParams.set(key,value);else url.searchParams.delete(key);
    }
    window.history.replaceState(window.history.state,'',url);
    try{await navigator.clipboard.writeText(url.href);setLinkStatus('Link copied');}
    catch{setLinkStatus('View link in address bar');}
  }
  const requestScope=JSON.stringify([projectId,deckId,cardId,studyId,annualProfile,population,design,cohort]);
  useEffect(()=>{setSelectedGroup([]);},[requestScope]);
  const overview=nativeMode?nativeResult:loaded?.response;
  const result=useMemo(()=>overview?{...overview,detail:retainedDetail}:undefined,[overview,retainedDetail]);
  const hasResults=!!result;
  useLayoutEffect(()=>{
    const parent=candleBacktestsSlot??analysisSheetSlot.current;
    if(parent)parent.append(sheetHost);
    return ()=>sheetHost.remove();
  },[candleBacktestsSlot,hasResults,sheetHost]);
  const names:Record<string,string>={...baseNames,...result?.parameterLabels};
  const nativeOrigin=nativeMode&&solution?native.data.find(r=>r.id===solution):undefined;
  const detailStudy=String(nativeOrigin?.studyId??studyId);
  const detailTicker=String(nativeOrigin?.ticker??design.ticker);
  const detailKey=JSON.stringify([requestScope,nativeMode,detailStudy,detailTicker,solution]);
  const selectedDetail=result?.detail?.simulation;
  useEffect(()=>{
    if(!onSolutionChange||!solution||!selectedDetail||selectedDetail.id!==solution||
      selectedDetail.timeframe==='5Min'||typeof selectedDetail.ticker!=='string')return;
    onSolutionChange({resultId:selectedDetail.studyId?selectedDetail.id:selectedDetail.id.replace('/long/','/'),
      runId:String(selectedDetail.studyId??'annual-study'),symbol:String(selectedDetail.ticker),
      bot:String(selectedDetail.bot??'').split('/')[0],inspect:true,date:'latest',sessions:[]});
  },[solution,selectedDetail?.id,selectedDetail?.studyId,selectedDetail?.ticker,selectedDetail?.bot,
    selectedDetail?.timeframe,onSolutionChange]);
  useEffect(()=>{
    if(!active||!selectedReplayId||selectedReplayId===solution)return;
    if(!result?.rows?.some(row=>row.id===selectedReplayId))return;
    select(selectedReplayId);inspect(true);
  },[active,selectedReplayId,result?.rows,solution]);
  function changeNative(){
    select('');inspect(false);setNativeDetail(null);setOverlap([]);setSelectedGroup([]);setError('');
  }
  const bubble=!surface&&view==='Bubble chart';
  const axes=bubble?dimensions.map((key,i)=>i===2?colorBy:key):parallelAxes;
  const change=(delta:Partial<Design>)=>{select('');setOverlap([]);setSelectedGroup([]);setDesign({...design,...delta});};
  useEffect(()=>{
    if(!active||nativeMode){setBusy(false);return;}
    const controller=new AbortController(); setBusy(true);setError('');
    (async()=>{
      try {
        const response=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',
          headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,...design,
            annualProfile,population,cohort,studyId:studyId||null}),signal:controller.signal});
        const payload=await response.json();
        if(!response.ok)throw new Error(payload.error||'Could not read the optimization study.');
        if(!controller.signal.aborted)setLoaded({scope:requestScope,response:payload});
      }catch(e){if(!controller.signal.aborted)setError(e instanceof Error?e.message:'Study unavailable.');}
      finally{if(!controller.signal.aborted)setBusy(false);}
    })();
    return ()=>controller.abort();
  },[projectId,deckId,cardId,design,refresh,studyId,cohort,requestScope,annualProfile,population,nativeMode,active]);
  const [detailBusy,setDetailBusy]=useState(false);
  useEffect(()=>{
    if(!solution||(nativeMode&&!detailStudy))return;
    const cached=detailCache.current.get(detailKey);
    if(cached){setNativeDetail(cached);setDetailBusy(false);return;}
    const controller=new AbortController();
    setDetailBusy(true);setError('');
    void applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',signal:controller.signal,
      headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,...(nativeMode?{}:design),
        annualProfile,population:nativeMode?'all':population,cohort:nativeMode?'training':cohort,studyId:detailStudy||null,
        ticker:detailTicker,solution,detailOnly:true})}).then(async response=>{
      const payload=await response.json();
      if(!response.ok||payload.detail?.simulation?.id!==solution)throw new Error(payload.error||'Saved simulation details unavailable.');
      if(controller.signal.aborted)return;
      const detail=payload.detail as Detail;
      if(!detail.simulation.studyId){
        if(detailCache.current.size>=12)detailCache.current.delete(detailCache.current.keys().next().value!);
        detailCache.current.set(detailKey,detail);
      }
      setNativeDetail(detail);
    }).catch(cause=>{if(!controller.signal.aborted)setError(cause instanceof Error?cause.message:'Saved simulation unavailable.');})
      .finally(()=>{if(!controller.signal.aborted)setDetailBusy(false);});
    return ()=>controller.abort();
  },[projectId,deckId,cardId,solution,detailKey,detailStudy,detailTicker,design,annualProfile,population,cohort,nativeMode]);
  useEffect(()=>{
    if(!active||nativeMode||!studyId||!['running','stopping'].includes(result?.studyStatus??'')||busy||error||inspecting&&solution)return;
    const timer=window.setTimeout(()=>setRefresh(v=>v+1),4000);
    return ()=>window.clearTimeout(timer);
  },[nativeMode,studyId,result,busy,error,inspecting,solution,active]);
  const chartMetrics=useMemo<Record<string,string>>(()=>({...result?.metrics,pnl:'Net P&L ($)',dollar_drawdown:'Max drawdown ($)',
    gross_losses:'Gross losses ($)',loss_adjusted_efficiency:'Loss-adjusted efficiency',profit_factor:'Profit factor',
    original_pnl:'Matched original P&L ($)',count_improvement:'Count P&L change ($)',
    drawdown:'Max drawdown (%)',mean_trade:'Average trade P&L ($)',trades:'Closed trades',peak_commitment:'Maximum capital committed ($)',
    peak_efficiency:'Capital efficiency'}),[result?.metrics]);
  const generationsAvailable=Array.from(new Set(result?.rows.map(row=>row.generation).filter(finite)??[])).sort((a,b)=>a-b);
  const activeGeneration=generation!==''&&generationsAvailable.includes(Number(generation))?Number(generation):null;
  const contextRows=useMemo<Point[]>(()=>nativeMode?result?.rows??[]:result?.rows.filter(row=>row.comparisonFilterPass!==false&&
    (!markets.length||markets.includes(String(row.ticker)))&&(!bots.length||bots.includes(row.bot))&&
    (!category||row.category===category)&&(!timeframe||row.timeframe===timeframe)&&
    (activeGeneration==null||row.generation===activeGeneration)&&
    (strategyMode==='all'||(strategyMode==='count')===(row.strategyFamily==='Count-enhanced bot'))).map(row=>({...row,
    ...Object.fromEntries(Object.entries(result.configurations[row.id]??result.configurations[row.mode]??{})
      .filter(([,value])=>finite(value)).map(([key,value])=>['param:'+key,value])),
    peak_efficiency:finite(row.pnl)&&finite(row.peak_commitment)&&row.peak_commitment>0?row.pnl/row.peak_commitment:null,
    original_pnl:result.eligibility?.[row.id]?.originalNetProfit??null,
    count_improvement:result.eligibility?.[row.id]?.incrementalNetProfit??null,
  }))??[],[nativeMode,result,activeGeneration,strategyMode,markets,bots,category,timeframe]);
  const eligible=useMemo(()=>{
    if(!result?.feasibleIds) return contextRows;
    const ids=new Set(result.feasibleIds);
    return contextRows.filter(row=>ids.has(row.id));
  },[contextRows,result?.feasibleIds]);
  const playback=usePlayback(native.bundle?.id??'',surface?native.calendar:[],()=>{
    if(solution)setSelectedGroup([solution]);
    select('');inspect(false);setNativeDetail(null);setOverlap([]);setError('');
  });
  const asOf=useMemo(()=>throughDate(eligible,native.accounts,playback.through),[eligible,native.accounts,playback.through]);
  const studyScope=JSON.stringify([projectId,deckId,cardId,nativeMode?native.bundle?.id:studyId||annualProfile]);
  const studyPalette=useStudyPalette(surface?studyScope:undefined);
  const candidates=useCandidates(studyScope,asOf,percentages,surface?native.timeline:undefined,playback,nativeMode?native.data:eligible,!!candleBacktestsSlot);
  const previousSurface=useRef(surface);
  useEffect(()=>{
    if(surface!==previousSurface.current){
      if(!surface && candidates.selected.size<candidates.total)setDisplayPopulation('all');
      previousSurface.current=surface;
    }
  },[surface,candidates.selected.size,candidates.total]);
  const comparison=useMemo(()=>!surface?eligible.filter(row=>candidates.selected.has(row.id)):eligible,
    [surface,eligible,candidates.selected]);
  const selectedMarkets=useMemo(()=>[...new Set(candidates.included.map(r=>String(r.ticker)))].sort(),[candidates.included]);
  const rows=useMemo(()=>{
    if(surface)return candidates.visible;
    if(displayPopulation==='all')return comparison;
    if(displayPopulation==='failed')return comparison.filter(r=>finite(r.pnl)&&r.pnl<=0);
    const winners=comparison.filter(r=>finite(r.pnl)&&r.pnl>0);
    if(displayPopulation==='upper'){
      const ranked=winners.filter(r=>finite(r[rank.key])).sort((a,b)=>
        (Number(a[rank.key])-Number(b[rank.key]))*(rank.ascending?1:-1)||a.id.localeCompare(b.id));
      return ranked.slice(0,Math.ceil(ranked.length/2));
    }
    if(!paretoOnly)return winners;
    const front=axisFrontier(winners,capitalFront?'peak_commitment':'drawdown','pnl','min','max');
    return winners.filter(row=>front.has(row.id));
  },[candidates.visible,comparison,surface,displayPopulation,rank,paretoOnly,capitalFront]);
  const measuredParameters=[...new Set(rows.flatMap(row=>Object.keys(row).filter(key=>key.startsWith('param:'))))];
  const measuredMetrics=[...Object.keys(chartMetrics).filter(k=>rows.some(row=>finite(row[k]))),...measuredParameters];
  const measuredBots=[...new Set(rows.map(row=>row.bot))].sort();
  const measuredModes=[...new Set(rows.map(row=>row.mode))].sort();
  const markerScale=Math.min(1.5,Math.max(.85,plotWidth/720));
  const missingAxisCount=bubble?rows.filter(row=>!finite(row[axes[0]])||!finite(row[axes[1]])).length:0;
  const settingsFor=(r:Point)=>result?.configurations[r.id]??result?.configurations[r.mode]??{};
  const observedParameters=(result?.parameters??[]).filter(key=>rows.some(row=>settingsFor(row)[key]!=null));
  const axisLevels=axes.map(axis=>axis.startsWith('param:')&&!measuredParameters.includes(axis)?
    [...new Set(rows.map(row=>settingsFor(row)[axis.slice(6)]).filter(v=>v!=null).map(String))].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})):null);
  function axisValue(row:Point,i:number){
    const levels=axisLevels[i];
    if(!levels)return row[axes[i]];
    const value=settingsFor(row)[axes[i].slice(6)];
    return value==null?null:levels.indexOf(String(value));
  }
  const domains=axes.map((_,i)=>{
    const values=rows.map(row=>axisValue(row,i)).filter(finite);
    return values.length?[Math.min(...values),Math.max(...values)]:[null,null];
  });
  function scale(row:Point,index:number){
    const v=axisValue(row,index), [lo,hi]=domains[index];
    if(!finite(v)||lo===null||hi===null)return null;
    return hi===lo?0.5:(v-lo)/(hi-lo);
  }
  const binKey=observedParameters.includes(histogram)?histogram:observedParameters[0];
  const bins=new Map<string,string[]>();
  for(const row of rows){
    const value=settingsFor(row)[binKey];
    if(value==null)continue;
    const key=String(value);
    if(!bins.has(key))bins.set(key,[]);
    bins.get(key)!.push(row.id);
  }
  const largestBin=Math.max(1,...Array.from(bins.values(),v=>v.length));
  const pinned=new Set(selectedGroup);
  const highlighted=solution||(selectedGroup.length===1?selectedGroup[0]:'');
  const priority=(r:Point)=>r.id===solution?2:pinned.has(r.id)?1:0;
  const studyColumns=playback.through?['cumulative_capital','realized_pnl','gross_losses','peak_commitment','trades','gross_wins','fees','peak_efficiency']:
surface?(candleBacktestsSlot?['pnl','drawdown','peak_commitment','peak_efficiency','trades']:[...Object.keys(native.metrics),...native.parameters].filter(k=>k!=='profit_factor'&&native.data.some(row=>finite(row[k])))):[];
  if(candidates.hasDates)studyColumns.unshift(...Object.keys(periodLabels));
  const tableColumns=surface?studyColumns:nativeMode?['pnl','peak_commitment','profit_factor','drawdown','gross_losses','trades','fees','loss_adjusted_efficiency']:measuredMetrics.filter(k=>defaultColumns.includes(k)||additionalColumns.includes(k))
    .sort((a,b)=>([...defaultColumns,...additionalColumns].indexOf(a)-[...defaultColumns,...additionalColumns].indexOf(b)));
  const categoriesBy:Record<string,string>={bot:'Base strategy',mode:'Count policy',ticker:'Market'};
  const categorical=colorBy in categoriesBy;
  const categories=categorical?[...new Set(contextRows.map(row=>String(row[colorBy])))].sort():[];
  const categoryColor=(value:string)=>'hsl('+[...value].reduce((hash,char)=>(hash*33+char.codePointAt(0)!)%360,0)+' 48% 61%)';
  const groups=new Map<string,Point[]>();
  if(bubble) for(const row of rows) {
    if(!finite(row[axes[0]])||!finite(row[axes[1]])) continue;
    const key=JSON.stringify([row[axes[0]],row[axes[1]]]);
    groups.set(key,[...(groups.get(key)??[]),row]);
  }
  const metricName=(key:string)=> {
    const label=key.startsWith('param:')?(names[key.slice(6)]??key.slice(6).replaceAll('_',' ')):
      key==='capital_return'?'Net P&L / cumulative purchases':chartMetrics[key]??key;
    return percentages.has(key)&&!label.includes('%')?label+' (%)':label;
  };

  const pointName=(point:Point)=>(point.ticker?point.ticker+' · ':'')+(point.botLabel??point.bot.replace('/long','').replaceAll('_',' '))+' · '+(point.policyLabel??point.mode.replaceAll('_',' '));
  const primaryStats=['pnl','peak_commitment','dollar_drawdown','gross_losses','mean_trade','trades'];
  const hoverPoint=bubble&&hovered&&rows.find(r=>r.id===hovered.id);
  const selectedPoint=result?.rows.find(r=>r.id===solution);
  const displayValue=(key:string,value:unknown)=>monetary.has(key)&&finite(value)
    ?exactMoney.format(value):format(key,value);
  function toggleParameter(key:string,value:string) {
    const selected=design.parameters[key]??[];
    change({parameters:{...design.parameters,[key]:selected.includes(value)?selected.filter(v=>v!==value):[...selected,value]}});
  }
  const fields=['X','Y','Color','Area'];
  const primaryMetrics=[
    ['dollar_drawdown','drawdown','peak_commitment','pnl','peak_efficiency'],
    ['pnl','net_return','peak_efficiency','dollar_drawdown','drawdown'],
    ['peak_efficiency','win_rate','drawdown','dollar_drawdown','mode'],
    ['drawdown','dollar_drawdown','peak_efficiency','win_rate','exposure'],
  ];
  const optionsFor=(i:number)=>[...(i===2&&bubble?Object.keys(categoriesBy).filter(k=>rows.some(r=>r[k]!=null)):[]),
    ...measuredMetrics.filter(k=>i!==3||!bubble||rows.some(r=>finite(r[k])&&Number(r[k])>0))];
  const fieldName=(key:string)=>key.startsWith('param:')?(names[key.slice(6)]??key.slice(6).replaceAll('_',' ')):categoriesBy[key]??metricName(key);
  function openMapping(i:number){
    setControls('chart');setMapping(current=>current===i?null:i);setPanelOpen(false);
    requestAnimationFrame(()=>scrollArea.current?.querySelector<HTMLButtonElement>('.lab-legends button[aria-expanded=true][data-metric]')?.focus());
  }
  function mapField(i:number,key:string){
    if(bubble&&i===2)setColorBy(key);
    else if(bubble)setAxes(dimensions.map((value,j)=>j===i?key:value));
    else setParallelAxes(parallelAxes.map((value,j)=>j===i?key:value));
    setMapping(null);setOverlap([]);
  }
  function axisControl(i:number){
    if(!bubble)return <select aria-label={'Axis '+(i+1)} value={axes[i]} onChange={e=>mapField(i,e.target.value)}>
      {[...new Set([...optionsFor(i),...observedParameters.map(key=>'param:'+key)])].map(key=><option key={key} value={key}>{fieldName(key)}</option>)}</select>;
    const options=mapping===i?optionsFor(i):[];
    const other=options.filter(key=>!primaryMetrics[i].includes(key));
    return <div key={i} className="lab-mapping" onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))setMapping(null);}}
      onKeyDown={e=>{if(e.key==='Escape'){setMapping(null);e.currentTarget.querySelector('button')?.focus();}}}>
      <span>{['X','Y','Color','Size'][i]}</span>
      <button type="button" aria-label={fields[i]} data-metric={axes[i]} title={fieldName(axes[i])}
        aria-expanded={mapping===i} onClick={()=>openMapping(i)}>{axes[i]==='peak_commitment'?'Max capital ($)':fieldName(axes[i])}</button>
      {mapping===i&&<div className="lab-mapping-menu" role="group" aria-label={fields[i]+' metrics'}>
        {primaryMetrics[i].filter(key=>options.includes(key)).map(key=>
          <button key={key} type="button" data-metric={key} aria-pressed={axes[i]===key}
            onClick={()=>mapField(i,key)}>{fieldName(key)}</button>)}
        {other.length>0&&<select aria-label={'More '+fields[i]+' metrics'} value="" onChange={e=>mapField(i,e.target.value)}>
          <option value="" disabled>More…</option>
          {other.map(key=><option key={key} value={key}>{fieldName(key)}</option>)}
        </select>}
      </div>}
    </div>;
  }
  function toggleControls(which:'chart'|'study'){
    setControls(current=>current===which?null:which);setMapping(null);setPanelOpen(false);
    if(scrollArea.current)scrollArea.current.scrollTop=0;
  }
  const periodStudies=native.bundle?.matrix?native.catalog.filter(b=>b.matrix&&
    b.studies[0].definition.first===result?.period[0]&&b.studies[0].definition.last===result?.period[1]):[];
  const filterRows=nativeMode?native.data:result?.rows??[];
  const frames=[...new Set(filterRows.map(r=>r.timeframe).filter(Boolean))];
  function openOptimizer(){
    const target=comparison.find(row=>row.id===solution || (selectedGroup.length===1 && row.id===selectedGroup[0]))
      ??(comparison.length===1?comparison[0]:undefined);
    changeNative();
    setAnnual(false);
    if(target?.studyId){
      setStudyId(String(target.studyId));setCohort('training');setGeneration('');setStrategyMode('all');
      setDesign({...initial,ticker:String(target.ticker),bot:target.bot});
      setDisplayPopulation('all');select(target.id);inspect(true);
    }else if(studyId && native.catalog.some(b=>b.matrix && b.id===studyId)){
      setStudyId('');
    }
  }
  const studyControl=nativeMode&&<select aria-label="Saved study" value={native.choice} onChange={e=>{
          changeNative();setMarkets([]);setBots([]);setCategory('');setTimeframe('');native.choose(e.target.value);
        }}>{native.catalog.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}</select>;
  const tableFilters=result&&<>
        <>
          <select aria-label="Ticker" value={markets[0]??''} onChange={e=>{changeNative();setBots([]);setMarkets(e.target.value?[e.target.value]:[]);}}>
            <option value="">{selectedMarkets.length===1?selectedMarkets[0]+' only':'All selected tickers'}</option>
            {result.markets.map(t=><option key={t} value={t}>{t}</option>)}
          </select>
          <select aria-label="Bot" value={bots[0]??''} onChange={e=>{changeNative();setBots(e.target.value?[e.target.value]:[]);}}>
            <option value="">All selected bots</option>
            {result.bots.map(b=><option key={b} value={b}>{studyTitle(b.replace('/long','').replaceAll('_',' '))}</option>)}
          </select>
        </>
        {!candleBacktestsSlot&&<select aria-label="Strategy category" value={category} onChange={e=>{changeNative();setCategory(e.target.value);}}>
          <option value="">All categories</option>{[...new Set(filterRows.map(r=>r.category).filter(Boolean))].sort().map(v=><option key={String(v)}>{String(v)}</option>)}</select>}
        {periodStudies.length>1?<select aria-label="Timeframe" value={native.bundle?.id} onChange={e=>{
          const next=periodStudies.find(b=>b.id===e.target.value);
          if(!next)return;
          changeNative();setBots([]);setCategory('');setTimeframe('');
          setMarkets(old=>old.filter(t=>next.studies.some(s=>s.definition.ticker===t)));
          native.choose(next.id);
        }}>{periodStudies.map(b=><option key={b.id} value={b.id}>{b.id.startsWith('compare-')?'Compare studies':b.sessionData?'5 min · Day trading':'Daily · Swing'}</option>)}</select>:
        <select aria-label="Timeframe" value={timeframe} onChange={e=>{changeNative();setTimeframe(e.target.value);}}>
          <option value="">{frames.length===1?String(frames[0]):'All timeframes'}</option>
          {frames.length>1&&frames.map(v=><option key={String(v)}>{String(v)}</option>)}</select>}
  </>;
  async function copyAndBacktest(){
    const row=result?.rows.find(item=>item.id===solution);
    const sourceId=row?.studyId;
    if(typeof sourceId!=='string'){
      setCopyState('');
      setCandleReplayError('Select a saved backtest row first.');
      return;
    }
    setCopyState('Copying…');setCandleReplayError('');
    try{
      const response=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,action:'catalog'})});
      const payload=await response.json() as {error?:string;studies?:{id:string;definition:Definition}[]};
      if(!response.ok)throw new Error(payload.error||'Could not read saved studies.');
      const source=payload.studies?.find(item=>item.id===sourceId);
      if(!source)throw new Error('This backtest has no saved study to copy.');
      const definition:Definition={...source.definition,name:`${source.definition.name.slice(0,95)} copy`,parentStudyId:source.id};
      await submitWithReceipt({projectId,deckId,cardId},crypto.randomUUID(),definition,new Set());
      setCopyState('Copied to a new study and started the backtest.');
      native.refresh();
    }catch(error){
      setCopyState(error instanceof Error?error.message:'Could not copy the study.');
    }
  }
  return <section className={'quant-optimization'+(surface?' lab-native':'')} aria-label={surface?'Quant parametric studies':'Quant optimization laboratory'}>
    <div ref={scrollArea} className={'quant-backtests lab-scroll'+(sheetOnly&&result?' lab-sheet-only':chartOnly?' lab-chart-only':'')+(!controls&&result?' lab-compact':'')}
      data-controls={result?controls??'none':'study'}>
    {!nativeMode&&<header className="lab-heading lab-study-header"><div ref={setStudySlot} className="lab-study-select"/>{result&&<label>Market <select value={design.ticker==='*'&&result.combinedMarkets?'*':result.markets.includes(design.ticker)?design.ticker:result.markets[0]} onChange={e=>{
          const ticker=e.target.value;
          if(result.marketStudies?.[ticker]) setStudyId(result.marketStudies[ticker]);
          setOverlap([]);
          change({ticker,bot:'',parameters:{},countMode:'',forecastModel:'',pilotOnly:false});
        }}>
          {(!studyId||result.combinedMarkets)&&<option value="*">All markets</option>}{result.markets.map(s=><option key={s}>{s}</option>)}</select></label>}</header>}
    {error&&<p role="alert">{error}</p>}
    {nativeMode&&native.error&&<p role="alert">{native.error} <button onClick={native.refresh}>Retry</button></p>}
    {(!result||busy&&!nativeMode)&&!error&&!native.error&&<p className="quant-backtests-status" role="status">Reading saved studies…</p>}
    {!result&&!error&&!native.error&&<div className="lab-loading-layout" aria-hidden="true"><div className="lab-loading-chart"/>
      <table className="options-table"><thead><tr><th>Symbol</th><th>Bot</th><th>Configuration</th><th>Net P&amp;L</th><th>Drawdown</th></tr></thead></table>
    </div>}
    {result&&<>
      {nativeMode&&!surface&&<div className="native-filters">
        {studyControl}{tableFilters}
        <button type="button" onClick={openOptimizer}>Optimizer studies</button>
        {native.pending&&native.data.length===0&&<small role="status">Loading saved results…</small>}
      </div>}
      {!surface&&<div className="forecast-topbar quant-backtests-toolbar lab-research-controls">
        {generationsAvailable.length>1&&<label>Generation <select value={activeGeneration??''} onChange={e=>{
          setGeneration(e.target.value);select('');setSelectedGroup([]);setOverlap([]);
        }}><option value="">All generations</option>{generationsAvailable.map(value=><option key={value} value={value}>{value}</option>)}</select></label>}
        {!nativeMode&&<label>Strategy <select value={design.bot} onChange={e=>change({bot:e.target.value})}><option value="">All strategies</option>
          {measuredBots.map(s=><option key={s} value={s}>{result.botLabels?.[s]??s.replace('/long','').replaceAll('_',' ')}</option>)}</select></label>}
        {!surface&&<label>Population <select aria-label="Show" value={displayPopulation} onChange={e=>{
          const capital=e.target.value==='capital';
          select('');setOverlap([]);setSelectedGroup([]);setDisplayPopulation(e.target.value);
          if(capital||e.target.value==='pareto')setAxes(current=>[capital?'peak_commitment':'drawdown','pnl',current[2],current[3]]);
        }}>
          <option value="upper">Top half of winners · {metricName(rank.key)} {rank.ascending?'↑':'↓'}</option>
          <option value="capital">Profit vs capital · Pareto</option>
          <option value="pareto">Profit vs drawdown · Pareto</option>
          <option value="profitable">Profitable</option><option value="failed">Zero or losing</option><option value="all">All evaluated</option></select></label>}
        {result.rows.some(row=>row.strategyFamily==='Count-enhanced bot')&&<label>Policy <select value={strategyMode} onChange={e=>{setStrategyMode(e.target.value);chooseGroup([]);}}>
          <option value="all">All</option><option value="original">Originals</option><option value="count">Count</option></select></label>}
        <span>{result.period.join(' – ')} · {result.accountBasis??'Daily'}</span>
        <div className="lab-actions"><button onClick={()=>void copyChartLink()}>Copy chart link</button>{linkStatus&&<small role="status">{linkStatus}</small>}
        <button onClick={()=>setRefresh(n=>n+1)} disabled={busy}>Refresh results</button></div>
        <button onClick={()=>{setPanelOpen(true);setMapping(null);requestAnimationFrame(()=>{if(filterPanel.current){filterPanel.current.open=true;filterPanel.current.scrollIntoView({block:'nearest'});}})}}>Filters</button>
      </div>}
      {result.hasValidation&&<div className="forecast-topbar"><button onClick={()=>{setCohort('training');select('');}}>Training population</button><button onClick={()=>{setCohort('validation');select('');}}>Frozen validation</button></div>}
      {result.coverage?.originals!=null&&<small className="lab-coverage">{result.coverage.originals} original bot–market runs · {result.coverage.profit16} completed Count comparisons</small>}



      {missingAxisCount>0&&<p role="status">{missingAxisCount} configurations lack a value for these axes.</p>}
      <div className="lab-analysis-tabs" role="group" aria-label="Analysis views">{surface?<>{studyControl}
        {!!playback.calendar.length&&<select aria-label="Landscape" value={playback.view}
          onChange={e=>playback.setView(e.target.value as typeof playback.view)}>
          <option value="performance">Combined cumulative P&amp;L</option>
          <option value="historical">Cumulative P&amp;L</option>
          <option value="session">Session P&amp;L</option>
        </select>}</>:['Bubble chart','Parallel coordinates',...(result.parameters.length?['Parameter histogram']:[]),...(result.generations.length?['Convergence']:[])].map(s=>
        <button type="button" key={s} aria-pressed={view===s} onClick={()=>{setView(s);setHovered(undefined);if(sheetOnly)toggleSheet();}}>{s==='Bubble chart'?(paretoOnly?'Pareto (':'Results (')+rows.length+')':s==='Parameter histogram'?'Parameter distributions':s}</button>)}
        {!surface&&<div className="lab-sheet-controls">
          {!sheetOnly&&<button type="button" aria-expanded={controls==='study'} onClick={()=>toggleControls('study')}>Study &amp; filters</button>}
          {!sheetOnly&&(bubble||view==='Parallel coordinates')&&<button type="button" aria-expanded={controls==='chart'} onClick={()=>toggleControls('chart')}>{controls==='chart'?'Hide settings':'Show settings'}</button>}
          <button type="button" aria-pressed={sheetOnly} onClick={chartOnly?restoreSplit:toggleSheet}>{sheetOnly?'Restore chart':chartOnly?'Show table':'Expand table'}</button>
        </div>}
      </div>
      {bubble&&<div className="lab-legends">{[0,1,3,2].map(axisControl)}</div>}
      <div className="lab-split" ref={split} style={{gridTemplateRows:height+'px 20px minmax(0,1fr)'}}>
      {surface?<QuantSurface key={studyScope} paletteState={studyPalette} rows={candidates.included} playback={playback} fields={native.parameters} metrics={Object.keys(native.metrics).filter(k=>k!=='profit_factor')}
        settingsOpen={mappingOpen} openSettings={()=>{inspect(false);setMappingOpen(true);}} closeSettings={()=>setMappingOpen(false)}
        loaded={native.data.length} expected={native.expected} loadedRows={native.data} pending={native.pending}
        focusBot={candidates.included.length===1?candidates.included[0].bot:''}
        accounts={native.accounts} timeline={native.timeline} period={result.period} dates={candidates.dates}
        executionStatus={result.studyStatus}
        label={k=>native.metrics[k]??fieldName(k)} format={displayValue} selected={highlighted} live={['running','stopping'].includes(result.studyStatus??'')}
        onSelect={id=>{
          chooseRow(id);
          if(!chartOnly){candidates.switchTab('backtests');bringSelectionToTop();}
        }}/>
        :view==='Parameter histogram'?<figure className="lab-analysis-graph"><div className="lab-axis-layout lab-distribution" aria-label="Parameter distribution">
        {Array.from(bins,([value,ids])=><button type="button" key={value} className="lab-bin" data-bin={value}
          aria-pressed={ids.length===pinned.size&&ids.every(id=>pinned.has(id))}
          onClick={()=>chooseGroup(ids.length===pinned.size&&ids.every(id=>pinned.has(id))?[]:ids)}>
          <span>{value.replaceAll('_',' ')}</span><i style={{width:100*ids.length/largestBin+'%',background:metricColor(ids.length,0,largestBin)}}/><b>{ids.length}</b>
        </button>)}
        {!bins.size&&<p>No measured parameter values in this population.</p>}</div>
        <figcaption className="lab-view-controls"><label>Parameter <select value={binKey??''} onChange={e=>{setHistogram(e.target.value);setSelectedGroup([])}}>
        {observedParameters.map(p=><option key={p} value={p}>{names[p]||p.replaceAll('_',' ')}</option>)}</select></label></figcaption></figure>
        :view==='Convergence'?<ConvergencePlot generations={result.generations} selected={activeGeneration} onSelect={value=>{setGeneration(String(value));select('');setSelectedGroup([]);}}/>
        : <figure className={bubble?'lab-bubble':'lab-analysis-graph'}><div className="lab-axis-layout">
          <svg ref={setPlot} viewBox={`0 0 ${plotWidth} ${plotHeight}`} aria-label={view+' of feasible simulations'}>
          {bubble&&<g className="lab-axis-titles">{[1,0].map(i=><text key={i} role="button" tabIndex={0}
            aria-label={'Change '+fields[i]+' axis metric'} aria-expanded={mapping===i} onClick={()=>openMapping(i)}
            onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();openMapping(i);}}}
            x={i===1?left:(left+right)/2} y={i===1?22:plotHeight-7} textAnchor={i===1?'start':'middle'}>{metricName(axes[i])}</text>)}</g>}
          {(view==='Bubble chart'?[0,1]:[0,1,2,3]).map(i=>view==='Bubble chart'?<g key={i}>
            <line x1={left} x2={i?left:right} y1={bottom} y2={i?top:bottom}/>
            {ticks(domains[i][0],domains[i][1]).map(v=>{
              const [lo,hi]=domains[i];if(lo===null||hi===null)return null;
              const t=hi===lo?.5:(v-lo)/(hi-lo);
              const x=left+(right-left)*t,y=bottom-(bottom-top)*t;
              return <g key={t}>
                <text textAnchor={i?'end':'middle'} x={i?left-9:x} y={i?y+5:bottom+23}>{monetary.has(axes[i])?tickMoney.format(v):format(axes[i],v)}</text></g>;})}
          </g>:
            <g key={i}><line x1={left+i*(right-left)/3} x2={left+i*(right-left)/3} y1={top} y2={bottom}/>
              <text x={left+i*(right-left)/3} y={top-11} textAnchor={i===0?'start':i===3?'end':'middle'}>{axisLevels[i]?.at(-1)??displayValue(axes[i],domains[i][1])}</text>
              <text x={left+i*(right-left)/3} y={bottom+20} textAnchor={i===0?'start':i===3?'end':'middle'}>{axisLevels[i]?.[0]??displayValue(axes[i],domains[i][0])}</text></g>)}
          {bubble?[...groups.entries()].sort((a,b)=>Number(a[1].some(r=>r.id===highlighted))-Number(b[1].some(r=>r.id===highlighted))).map(([key,group])=>{
            const row=group.find(r=>r.id===highlighted)??group[0];
            const x=scale(row,0)!,y=scale(row,1)!,[minColor,maxColor]=domains[2],maxArea=domains[3][1];
            const title=pointName(row)+' · '+group.length+' '+(group.length===1?'configuration':'configurations')+' · '+metricName(axes[0])+' '+format(axes[0],row[axes[0]])+
              ' · '+metricName(axes[1])+' '+format(axes[1],row[axes[1]])+' · Area '+metricName(axes[3])+' '+format(axes[3],row[axes[3]])+
              (colorBy==='none'?'':' · Color '+(categorical?String(row[colorBy]).replaceAll('_',' '):metricName(colorBy)+' '+format(colorBy,row[colorBy])));
            const cx=left+(right-left)*x,cy=bottom-(bottom-top)*y;
            const reveal=(target:EventTarget)=>setHovered({id:(target as Element).getAttribute('data-configuration')||row.id,
              x:cx/plotWidth,y:cy/plotHeight,count:group.length});
            return <g key={key} role="button" tabIndex={0} aria-label={title} aria-haspopup="dialog"
              onMouseOver={e=>reveal(e.target)} onMouseLeave={()=>setHovered(undefined)}
              onFocus={e=>reveal(e.currentTarget)} onBlur={()=>setHovered(undefined)}
              onClick={e=>chooseRow((e.target as Element).getAttribute('data-configuration')||row.id,group.map(r=>r.id))}
              onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();chooseRow(row.id,group.map(r=>r.id));}}}>
              <circle cx={cx} cy={cy} r={10} fill="transparent" aria-hidden="true"/>
              {[...group].sort((a,b)=>(bubbleRadius(b[axes[3]],maxArea)??0)-(bubbleRadius(a[axes[3]],maxArea)??0)).map(point=>{
                const size=point[axes[3]],color=point[colorBy],radius=bubbleRadius(size,maxArea);
                const fill=categorical?categoryColor(String(color)):colorBy==='none'?'#78a1a7':
                  finite(color)&&minColor!==null&&maxColor!==null?metricColor(color,minColor,maxColor):'#6f7f84';
                const stroke=point.id===highlighted?'white':fill;
                const opacity=point.id===highlighted?1:.82;
                return radius!==null?<circle key={point.id} cx={cx} cy={cy} r={radius*markerScale} fill={fill} stroke={stroke} opacity={opacity}
                  data-configuration={point.id} data-area={finite(size)?size:undefined} />:
                  <circle key={point.id} cx={cx} cy={cy} r={3} fill="none" stroke={stroke} strokeDasharray={size===0?undefined:'2 2'} opacity={opacity}
                    data-configuration={point.id} />;
              })}
              {row.id===highlighted&&<circle data-highlight={row.id} cx={cx} cy={cy} pointerEvents="none"
                r={(bubbleRadius(row[axes[3]],maxArea)??4)*markerScale+5} fill="none" stroke="#ffdc89" strokeWidth={2.5}/>}
            </g>;
          }):[...rows].sort((a,b)=>priority(a)-priority(b)).map(row=>{
            const s=axes.map((_,i)=>scale(row,i));if(s.some(v=>v===null))return null;
            const title=row.bot.replaceAll('_',' ')+' · '+metricName(axes[1])+' '+format(axes[1],row[axes[1]]);
            return <polyline key={row.id} role="button" tabIndex={0} aria-label={title} data-configuration={row.id}
              points={s.map((v,i)=>(left+i*(right-left)/3)+','+(bottom-(bottom-top)*v!)).join(' ')} fill="none"
              stroke={row.id===highlighted?'#ffdc89':metricColor(s[1]!,0,1)} strokeWidth={priority(row)?3:2}
              opacity={priority(row)?1:.55} onClick={()=>chooseRow(row.id)}
              onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();chooseRow(row.id);}}}/>;
          })}
        </svg>
        {hovered&&hoverPoint&&<div role="tooltip" className="lab-hover-readout"
          style={{left:'clamp(5px, calc('+hovered.x*100+'% - 115px), max(5px, 100% - 235px))',
            ...(hovered.y>.5?{bottom:'calc('+(1-hovered.y)*100+'% + 15px)'}:{top:'calc('+hovered.y*100+'% + 15px)'})}}>
          <strong>{pointName(hoverPoint)}</strong>
          <span>Net P&amp;L {displayValue('pnl',hoverPoint.pnl)} · Drawdown {format('drawdown',hoverPoint.drawdown)}</span>
          {[...new Set(axes.slice(0,2))].filter(key=>key!=='pnl'&&key!=='drawdown').map(key=>
            <span key={key}>{metricName(key)} {displayValue(key,hoverPoint[key])}</span>)}
          {hovered.count>1&&<span>{hovered.count} configurations at this point</span>}
        </div>}
        </div>
        {bubble&&!groups.size&&<figcaption>No configurations have values on both axes.</figcaption>}
        {bubble&&<aside className="lab-chart-keys" aria-label="Chart legends">
        {bubble&&categorical&&<details className="lab-categories" open><summary>{categoriesBy[colorBy]} color legend · {categories.length}</summary>
          <div className="lab-color-key">{categories.map(value=><span key={value}>
            <span aria-hidden="true" style={{color:categoryColor(value)}}>● </span>{value.replaceAll('_',' ')}
          </span>)}</div></details>}
        {bubble&&!categorical&&colorBy!=='none'&&<div className="lab-numeric-key"><span className="lab-key-heading">{fieldName(colorBy)}</span>
          <span>{format(colorBy,domains[2][0])}</span>
          <span className="lab-color-ramp" aria-hidden="true" style={{background:domains[2][0]===domains[2][1]?metricColor(.5,0,1):
            'linear-gradient(90deg,'+[0,1/3,2/3,1].map(v=>metricColor(v,0,1)).join(',')+')'}}/>
          <span>{format(colorBy,domains[2][1])}</span>
          {colorBy==='drawdown'&&<span>Lower to higher drawdown</span>}{rows.some(row=>!finite(row[colorBy]))&&<span>Gray · unavailable</span>}
        </div>}
        <div className="lab-size-key"><span className="lab-key-heading">{metricName(axes[3])}</span>
        {domains[3][1]!==null&&domains[3][1]>0&&<>
          <div className="lab-sizes">{[.25,.625,1].map(fraction=>{
            const diameter=2*bubbleRadius(fraction,1)!*markerScale;
            const value=domains[3][1]!*fraction;
            return <span key={fraction} title={displayValue(axes[3],value)}><i style={{width:diameter,height:diameter}} aria-hidden="true"/>
              {monetary.has(axes[3])?tickMoney.format(value):format(axes[3],value)}</span>;
          })}</div>
        {rows.some(row=>row[axes[3]]===0)&&<span>Open · zero</span>}{rows.some(row=>!finite(row[axes[3]])||Number(row[axes[3]])<0)&&<span>Dashed · unavailable or negative</span>}</>}</div>
        </aside>}
        </figure>}
      <div className="wb-divider lab-pull-handle" role="separator" tabIndex={0}
        aria-label="Resize chart and results" aria-orientation="horizontal" aria-valuemin={0} aria-valuemax={room} aria-valuenow={height}
        title="Drag to resize or dock either side. Click to restore the split."
        onPointerDown={e=>{
          if(e.button!==0||pull.current)return;
          e.preventDefault();
          if(!sheetOnly&&!chartOnly)previousShare.current=share;
          pull.current={y:e.clientY,height,moved:false,pointer:e.pointerId};
          e.currentTarget.setPointerCapture?.(e.pointerId);
        }}
        onPointerMove={e=>{
          const start=pull.current;
          if(!start||start.pointer!==e.pointerId)return;
          const delta=e.clientY-start.y;
          if(Math.abs(delta)>3)start.moved=true;
          if(!start.moved)return;
          // Move the handle independently, then refit the large chart once on release.
          const y=Math.max(-start.height,Math.min(room-start.height,delta));
          e.currentTarget.style.transform='translateY('+y+'px)';
          e.currentTarget.dataset.dragging='true';
        }}
        onPointerUp={e=>{
          const start=pull.current;
          if(!start||start.pointer!==e.pointerId)return;
          e.currentTarget.style.transform='';
          delete e.currentTarget.dataset.dragging;
          if(start.moved||Math.abs(e.clientY-start.y)>3)moveDivider(start.height+e.clientY-start.y,true);
          else restoreSplit();
          pull.current=null;
        }}
        onLostPointerCapture={e=>{
          e.currentTarget.style.transform='';delete e.currentTarget.dataset.dragging;pull.current=null;
        }}
        onPointerCancel={e=>{
          e.currentTarget.style.transform='';delete e.currentTarget.dataset.dragging;pull.current=null;
        }}
        onKeyDown={e=>{
          if(e.key==='Enter'||e.key===' '||e.key==='Home'){e.preventDefault();restoreSplit();}
          if(e.key==='ArrowUp'||e.key==='ArrowDown'){
            e.preventDefault();moveDivider(e.ctrlKey?(e.key==='ArrowUp'?0:room):height+(e.key==='ArrowUp'?-16:16));
          }
        }}><span/></div>
      <div ref={analysisSheetSlot} style={{display:'contents'}}/>
      {createPortal(<div className={surface?'research-sheet':undefined} style={surface?undefined:{display:'contents'}}>
        <div className="native-filters sheet-filters" role="group" aria-label="Filter and select backtests">
          {candleBacktestsSlot&&<>{studyControl}
            <button type="button" disabled={!solution||copyState==='Copying…'} onClick={()=>void copyAndBacktest()}>
              {copyState==='Copying…'?'Copying…':'Copy & backtest'}</button>
            {copyState&&copyState!=='Copying…'&&<small role="status">{copyState}</small>}</>}
          <CandidateTools state={candidates}>{tableFilters}</CandidateTools>
          {!native.bundle?.matrix&&<small>{result.period[0]} – {native.bundle?.studies[0].definition.evolution?.validationStart?
            'before '+native.bundle.studies[0].definition.evolution.validationStart:result.period[1]}</small>}
        {surface&&(native.bundle?.sessionData||native.bundle?.studies[0].definition.timeframe==='5Min')&&
          <small title="Five-minute studies exclude incomplete sessions. Coverage varies by ticker.">Complete sessions only · coverage varies</small>}
        </div>
      {candleBacktestsSlot&&candleReplayError&&<p role="alert">{candleReplayError}</p>}
      <QuantResultsSheet key={studyScope} paletteSettings={studyPalette.settings} sheet={sheet} rows={candidates.visible} candidates={candidates} metrics={tableColumns} metricName={k=>periodLabels[k]??(nativeMode?native.metrics[k]:undefined)??metricName(k)} displayValue={displayValue}
        priority={priority} selectionFirst={selectionFirst} onSort={(key,ascending)=>{
          setSelectionFirst(false);
          if(!['ticker','bot','mode'].includes(key))setRank({key,ascending});
        }} onSelect={candleBacktestsSlot?id=>openCandleSheetRow(id,false):playback.through?highlightRow:id=>{
          chooseRow(id);inspect(false);
        }} onOpen={candleBacktestsSlot?id=>openCandleSheetRow(id,true):chooseRow}
          onHighlight={candleBacktestsSlot?id=>openCandleSheetRow(id,false):highlightRow}/>
      </div>,sheetHost)}
      </div>
      {!surface&&view==='Parallel coordinates'&&<div className="lab-view-controls lab-parallel-controls">{axes.map((_,i)=><label key={i}>Axis {i+1} {axisControl(i)}</label>)}</div>}
      {!nativeMode&&<div className="lab-advanced" hidden={!panelOpen}><details ref={filterPanel} open><summary>Filters and constraints</summary>
        <details><summary>Spreadsheet columns</summary><div className="lab-metric-choices">
          {measuredMetrics.filter(key=>!defaultColumns.includes(key)).map(key=><label key={key}><input type="checkbox"
            checked={additionalColumns.includes(key)} onChange={e=>setAdditionalColumns(current=>e.target.checked?[...current,key]:current.filter(k=>k!==key))}/>{metricName(key)}</label>)}
        </div></details>
        {!studyId&&<label>Count configuration <select value={design.countMode??''} onChange={e=>change({countMode:e.target.value})}><option value="">All configurations</option>{measuredModes.map(k=><option key={k} value={k}>{k==='base'?'Original bot':k.replaceAll('_',' ')}</option>)}</select></label>}
        {!!result.studiedProfile&&!studyId&&<label>Forecast model <select value={design.forecastModel??''} onChange={e=>change({forecastModel:e.target.value})}>
          <option value="">Any model</option>{[...result.studiedProfile.directional,...result.studiedProfile.volatility].map(id=><option key={id}>{id}</option>)}</select></label>}
        <div className="lab-parameters">{result.parameters.map(key=><fieldset key={key}><legend>{names[key]||key}</legend>
          {[...new Set(Object.values(result.configurations).map(c=>String(c[key]??'unspecified')))].map(v=><label key={v}>
            <input type="checkbox" checked={design.parameters[key]?.includes(v)??false} onChange={()=>toggleParameter(key,v)}/>{v.replaceAll('_',' ')}</label>)}</fieldset>)}</div>
        <div className="options-table-wrap"><table className="options-table"><thead><tr><th>Metric</th><th>Objective</th><th>Minimum</th><th>Maximum</th></tr></thead>
          <tbody>{Object.entries(result.metrics).map(([key,label])=><tr key={key}><th>{label}</th><td><select aria-label={label+' objective'}
            value={design.objectives[key]??''} onChange={e=>{const objectives={...design.objectives};if(e.target.value)objectives[key]=e.target.value;else delete objectives[key];change({objectives});}}>
            <option value="" disabled={!!design.objectives[key]&&Object.keys(design.objectives).length===1}>Display only</option>
            {['max','min'].map(s=><option key={s} value={s}>{s==='max'?'Maximize':'Minimize'}</option>)}</select></td>
            {[0,1].map(i=><td key={i}><input type="number" step="any" aria-label={label+(i?' maximum':' minimum')}
              value={design.limits[key]?.[i]??''} onChange={e=>{const bounds:[number|null,number|null]=[...(design.limits[key]??[null,null])];
                bounds[i]=e.target.value===''?null:Number(e.target.value);change({limits:{...design.limits,[key]:bounds}});}}/></td>)}</tr>)}</tbody></table></div>
        <small>Enter return and drawdown bounds as fractions (0.10 = 10%).</small>
        <div className="forecast-topbar quant-backtests-toolbar"><label>Design name <input value={name} onChange={e=>setName(e.target.value)}/></label>
          <button disabled={!name.trim()||busy} onClick={()=>{const next={...saved,[name.trim()]:design};try{localStorage.setItem(storage,JSON.stringify(next));setSaved(next);}catch{setError('This browser could not save the design.');}}}>Save in this browser</button>
          {Object.keys(saved).length>0&&<label>Reopen design <select value="" onChange={e=>{if(saved[e.target.value]){setName(e.target.value);setDesign(saved[e.target.value]);select('');}}}>
            <option value="">Choose saved design</option>{Object.keys(saved).map(k=><option key={k}>{k}</option>)}</select></label>}
        </div>
      </details>
      {result.references&&Object.keys(result.references).length>0&&<label className="lab-retention">Minimum reference profit retained (%) <input aria-label="Minimum reference profit retained (%)" type="number" step="1" min="0" max="100" placeholder="Any"
        value={design.profitRetention==null?'':Math.round(design.profitRetention*10000)/100}
        onChange={e=>{if(e.target.validity.valid)change({profitRetention:e.target.value===''?null:Number(e.target.value)/100});}}/>
        <button type="button" onClick={()=>change({profitRetention:.95})}>95%</button></label>}
      {result.studyStatus&&<p role="status">{result.studyStatus} · {result.settled}/{result.expected} settled · {result.reused} reused
        {result.search?.phase&&' · '+result.search.phase}{result.search?.currentGeneration&&' · generation '+result.search.currentGeneration}{result.search?.seconds!=null&&' · '+Math.round(result.search.seconds)+' seconds'}{result.search?.stopReason&&' · '+result.search.stopReason.replaceAll('_',' ')}{result.failure&&' · '+result.failure}{result.failures?.map((msg,i)=><span key={i}> · {msg}</span>)}</p>}
      {result.studiedProfile?.accounts&&<details><summary>Reference accounts ({result.studiedProfile.accounts.length}) · {displayValue('pnl',result.studiedProfile.referencePnl)} combined net P&amp;L</summary>
        <table className="options-table"><thead><tr><th>Market</th><th>Strategy</th><th>Starting capital</th><th>Net profit</th><th>Final equity</th></tr></thead>
          <tbody>{result.studiedProfile.accounts.map(a=><tr key={a.ticker+a.bot}><td>{a.ticker}</td><td>{a.bot.replaceAll('_',' ')}</td>
            <td>${num.format(result.studiedProfile!.capitalPerAccount)}</td><td>${num.format(a.netProfit)}</td><td>${num.format(a.endingEquity)}</td></tr>)}</tbody>
          <tfoot><tr><th colSpan={2}>Combined</th><td>${num.format(result.studiedProfile.accounts.length*result.studiedProfile.capitalPerAccount)}</td>
            <td>${num.format(result.studiedProfile.referencePnl)}</td><td>${num.format(result.studiedProfile.accounts.reduce((sum,a)=>sum+a.endingEquity,0))}</td></tr></tfoot></table>
      </details>}
      <label>Inspect solution <select value={solution} onChange={e=>chooseRow(e.target.value)}><option value="">Select a simulation</option>
        {result.rows.map(row=><option key={row.id} value={row.id}>{pointName(row)}</option>)}</select></label>
      {result.eligibility&&<details><summary>Screening and excluded results</summary>
        {Object.entries(result.eligibility).map(([id,review])=><p key={id}>
          {result.rows.some(r=>r.id===id)?<button onClick={()=>chooseRow(id)}>{id.slice(0,8)}</button>:id.slice(0,8)}
          {' · '}{review.reason}</p>)}
      </details>}
      </div>}
      {solution&&<RightGlassDrawer title="Simulation" isOpen={inspecting} storageKey="quant.simulation.inspector"
        defaultWidth={360} minWidth={260} maxWidth={600} top={8} bottom={8} collapsedLabel={null}
        onOpen={surface?undefined:()=>inspect(true)} onClose={()=>inspect(false)}>
        <div className="lab-solution" key={solution}>
        {overlap.length>1&&<label>{overlap.length} configurations at this point <select value={solution} onChange={e=>chooseRow(e.target.value,overlap)}>
          {overlap.map((id,index)=>{
            const row=contextRows.find(r=>r.id===id);
            return row?<option key={id} value={id}>{index+1}. {pointName(row)}</option>:null;
          })}
        </select></label>}
        {result.detail?.simulation.id!==solution&&<>
          {selectedPoint&&<><h3>{pointName(selectedPoint)}</h3>
            <p>Net P&amp;L {displayValue('pnl',selectedPoint.pnl)} · Drawdown {format('drawdown',selectedPoint.drawdown)}</p></>}
          <p role="status">{error||(detailBusy?'Reading saved simulation…':'No further details returned for this simulation.')}</p>
        </>}
      {result.detail&&<section className="lab-inspector"><div className="lab-heading"><h3>{pointName(result.detail.simulation)}</h3>
        {onOpenCandles&&result.detail.simulation.id===solution&&(typeof result.detail.simulation.studyId==='string'||
          /^[^/]+\/[^/]+\/long\/base$/.test(solution))&&
          result.detail.simulation.timeframe!=='5Min'&&typeof result.detail.simulation.ticker==='string'&&<button type="button" onClick={()=>{
            const selected=result.detail!.simulation;
            onOpenCandles({resultId:selected.studyId?selected.id:selected.id.replace('/long/','/'),
              runId:String(selected.studyId??'annual-study'),symbol:String(selected.ticker),
              bot:selected.bot.split('/')[0],inspect:true,date:'latest',sessions:[]});
          }}>Open Candles</button>}
        {result.detail.simulation.id===solution&&typeof result.detail.simulation.studyId==='string'&&!result.archivedDemo&&result.detail.eligibility?.eligibleForValidation&&<button onClick={async()=>{
          try{
            const r=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',
              headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,action:'save_solution',studyId:result.detail?.simulation.studyId,solution})});
            if(!r.ok)throw new Error((await r.json()).error||'Could not save configuration.');
            setSavedSolution(studyId+solution);
          }catch(e){setError(e instanceof Error?e.message:'Could not save configuration.');}
        }}>{savedSolution===studyId+solution||result.detail.savedCandidate?.status==='selected_for_validation'?'Saved for validation':'Save candidate for validation'}</button>}
        <button disabled={result.detail.simulation.id!==solution} onClick={()=>exportSolution({design,period:result.period,...result.detail})}>Export solution</button></div>
        {result.detail.simulation.accounting&&<p>{result.detail.simulation.accounting} {result.detail.simulation.engineVersion}
          {' · '}{result.detail.simulation.signalSource}</p>}
        <dl className="lab-stats">{primaryStats.map(k=><div key={k}><dt>{metricName(k).replace(' ($)','')}</dt>
          <dd>{displayValue(k,result.detail!.simulation[k])}</dd></div>)}</dl>
        {renderEquity&&!!result.detail.equity?.length&&<details><summary>Equity and drawdown</summary>{renderEquity(result.detail.equity)}</details>}
        {result.detail.eligibility&&<p>{result.detail.eligibility.reason}
          {result.detail.eligibility.incrementalNetProfit!=null&&' · Change in net P&L $'+num.format(result.detail.eligibility.incrementalNetProfit)}</p>}
        {result.detail.exitCountStudy&&<details><summary>Exit Count evidence</summary>
          <p>Original Count-off P&amp;L ${format('pnl',result.detail.exitCountStudy.native.pnl)}</p>
          <p>Reversal calibrated through {result.detail.exitCountStudy.definition.calibration.through} · probability cutoff {
            format('net_return',result.detail.exitCountStudy.definition.calibration.probabilityCutoff)}</p>
          {result.detail.exitCountStudy.summary&&<p>{result.detail.exitCountStudy.summary.valid} valid holding decisions of {
            result.detail.exitCountStudy.summary.held} · {result.detail.exitCountStudy.summary.signals} signals · {
            result.detail.exitCountStudy.summary.fills} filled exits</p>}
          <p>{result.detail.exitCountStudy.definition.quantile}</p>
          <p>{result.detail.exitCountStudy.definition.volatility}</p>
          {result.detail.exitCountStudy.fills.map(fill=><p key={fill.orderId??fill.session}>
            {fill.session} · {Object.entries(fill.votes).filter(([,yes])=>yes).map(([vote])=>vote).join(' + ')}
            {' · '}score {fill.score} · reversal probability {format('net_return',fill.reversal.probability)}
            {' · '}close quantiles ${format('pnl',fill.quantile.lower)} / ${format('pnl',fill.quantile.upper)}
            {' · '}risk distance ${format('pnl',fill.riskDistance)} · order {fill.orderId}
          </p>)}
        </details>}
        {result.detail.savedCandidate?.status==='research_candidate'&&<p>Saved research evidence. The receipt does not record a selection reason.</p>}
        {!nativeMode&&result.detail.impact&&<details><summary>Count opportunity and account impact</summary>
          <p>{result.detail.impact.observed.distinctPositions} original positions · {result.detail.impact.observed.heldDecisionBars} resolved holding decisions
            {' · '}{result.detail.impact.observed.pricedAddBars} priced additions · {result.detail.impact.observed.pricedExitBars} priced exits</p>
          <p>Original net P&amp;L $ {format('pnl',result.detail.impact.P0)}
            {' · '}Best feasible saved result $ {format('pnl',result.detail.impact.PL)}</p>
          {result.detail.impact.actualCount.filter(row=>row.id===solution).map(row=><p key={row.id}>Actual Count net P&amp;L $ {format('pnl',row.PA)}
            {' · '}Added-lot net P&amp;L $ {format('pnl',row.addedLotProfit)}</p>)}
          <p>{result.detail.impact.PLBasis}{!result.detail.impact.originalFeasible&&' The original is a reference outside the declared feasible set.'}</p>
          <p>All-correct-target diagnostic · {result.detail.impact.PTReason}</p>
        </details>}
        {result.detail.statistics&&<p>Annualized Sharpe {format('sharpe',result.detail.statistics.sr_annual)} · Deflated Sharpe probability {format('net_return',result.detail.statistics.dsr_all)}
          {' · '}{result.detail.statistics.valid_trials} estimable of {result.detail.statistics.trials} trials {result.detail.statistics.reason}</p>}
        {result.detail.neighborhood&&<p>{result.detail.neighborhood.trainingNeighbors} measured single-parameter training neighbors
          {result.detail.neighborhood.trainingNeighbors>0&&' · Median training P&L $'+format('pnl',result.detail.neighborhood.medianTrainingPnl)+' · Worst drawdown '+format('drawdown',result.detail.neighborhood.worstTrainingDrawdown)}</p>}
        {result.detail.baseline&&<p>{result.detail.exitCountStudy?'Matched raw-pyramiding control':'Original bot'} P&amp;L ${format('pnl',result.detail.baseline.pnl)} · Difference ${format('pnl',Number(result.detail.simulation.pnl)-result.detail.baseline.pnl)}</p>}
        <details><summary>Performance details</summary><dl className="lab-stats lab-stats-detail">{Object.keys(result.metrics).filter(k=>!primaryStats.includes(k)).map(k=>
          <div key={k}><dt>{metricName(k)}</dt><dd>{displayValue(k,result.detail!.simulation[k])}</dd></div>)}</dl></details>
        <details><summary>{nativeMode?'Strategy configuration':'Strategy and forecast settings'}</summary>
          <dl className="lab-stats lab-stats-detail">{Object.entries(names).filter(([key,label])=>result.detail!.configuration[key]!=null&&
            (!nativeMode||['entryLength','exitLength','allocation','stopMultiple'].includes(key))).map(([key,label])=>
            <div key={key}><dt>{label}</dt><dd>{String(result.detail!.configuration[key]).replaceAll('_',' ')}</dd></div>)}</dl>
          <details><summary>Technical details</summary><pre>{JSON.stringify(nativeMode?{id:solution,startingCapital:result.detail.startingCapital,
            bot:result.detail.strategy.engine,parameters:result.detail.strategy.settings}:
            {id:solution,startingCapital:result.detail.startingCapital,configuration:result.detail.configuration,policy:result.detail.policy,strategy:result.detail.strategy,referenceModels:result.detail.referenceModels},null,2)}</pre></details>
          <p>{result.detail.validation}</p></details>
        <details><summary>Monthly equity</summary>{result.detail.months.map(m=><p key={m.month}>{m.month} · Equity ${num.format(m.equity)} · Net P&L ${num.format(m.pnl)}</p>)}</details>
        <details><summary>Simulated fills ({result.detail.fills.length})</summary>{result.detail.fills.map(f=><p key={f.order_id+f.session}>{f.session} · {f.side} {f.quantity} @ ${num.format(f.price)} · Fee ${num.format(f.fee)}</p>)}</details>
      </section>}
        </div>
      </RightGlassDrawer>}
    </>}
    {!nativeMode&&<div className="lab-advanced-run" hidden={!panelOpen}><QuantStudyControls draft={researchDraft} chartAxes={dimensions.slice(0,2)} studySlot={studySlot} scope={{projectId,deckId,cardId}} selected={studyId} annualProfile={annualProfile}
      reference={{ticker:design.ticker==='*'?String(result?.detail?.simulation.ticker||result?.markets[0]||''):design.ticker||result?.markets[0]||'',bot:result?.detail?.simulation.bot||design.bot,
        settings:result?.archivedDemo&&result.detail&&!result.detail.simulation.original?result.detail.configuration:undefined}} onOpen={(id,d,across,profile)=>{
      if(profile)setAnnualProfile(profile);
      setStudyId(id);setCohort(null);setGeneration('');setStrategyMode('all');select('');setSelectedGroup([]);setError('');setOverlap([]);setView('Bubble chart');
      setDisplayPopulation('upper');setRank({key:'pnl',ascending:false});
      const goals=d&&!across?d.objectives:initial.objectives;
      const metrics=Object.keys(goals);
      const x=metrics.find(k=>goals[k]==='min')??metrics[0],y=metrics.find(k=>k!==x)??'pnl';
      setAxes([x,y,'peak_efficiency','drawdown']);
      setDesign(d?{ticker:d.ticker,bot:across||d.evolution||d.screenBots?.length?'':d.bot+'/long',parameters:{},objectives:goals,limits:d.limits}:{...initial,ticker:design.ticker});
    }}/></div>}
    </div>
  </section>;
}
