/**
 * Entity: Trading
 * Relationship: Presents Trader assignments and the paper portfolio alongside shared Candle View, market, options and Quant research surfaces.
 * Entity: Portfolio
 * Relationship: Presents positions, working orders and broker exposure and opens saved Portfolio analysis drafts in the shared Options editor.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import './tradingui.css';
import type { AgentCardInstance } from '../types/agentgraph';
import { applicationFetch } from '../lib/applicationApi';
import KronosForecastPanel, { ForecastCandles, type ForecastBar } from '../features/trading/KronosForecastPanel';
import type { QualifiedForwardChart } from '../features/trading/ForecastWorkbench';
import { QuantBacktests, type AssignedBot, type AssignedBotReview, type SavedReplaySelection } from '../features/trading/QuantBacktests';
import { QuantOptimization } from '../features/trading/QuantOptimization';
import { readTickerResults, type SavedStudyChoice } from '../features/trading/SavedBotResults';
import PortfolioAllocationPanel from '../features/trading/PortfolioAllocationPanel';
import PortfolioExposureMap from '../features/trading/PortfolioExposureMap';
import PortfolioRisk from '../features/trading/PortfolioRisk';
import OptionsWorkbench, {PortfolioOptionDrafts} from '../features/trading/OptionsWorkbench';
import TickerPortfolio from '../features/trading/TickerPortfolio';
import OptionsIdeas, { type Idea } from '../features/trading/OptionsIdeas';
import { PaperExecutionOrder } from '../features/trading/PaperOpeningOrder';
import MarkdownJournal from '../features/trading/MarkdownJournal';
import {
  readTradingConfiguration, reconcileTradingState,
  type TradeJob, type TradingState, type TradingSettings, type TradingConfiguration,
} from '../features/trading/tradingState';

const DARK = { bg: '#0a0f1a', panel: '#111827', edge: '#1f2937', ink: '#e5e7eb' };
const GREEN = '#34d399';
const RED = '#fb7185';
const MUTED = '#94a3b8';
const CHART_INTERVALS = { '1Hour': '60', '2Hour': '120', '4Hour': '240', '1Day': 'D', '1Week': 'W' } as const;
type ChartTimeframe = keyof typeof CHART_INTERVALS;
type NativeChartScope = {projectId:string; deckId:string; cardId:string};
type MarketCandles = {key:string; symbol:string; timeframe:string; history:ForecastBar[]; feed?:string};
const noCandles:ForecastBar[]=[];

function NativeMarketChart({scope,symbol,timeframe,active,job}:{
  scope?:NativeChartScope;symbol:string;timeframe:string;active:boolean;job?:TradeJob|null;
}) {
  const requestKey=scope&&symbol&&timeframe?new URLSearchParams({...scope,symbol,timeframe}).toString():'';
  const [chart,setChart]=useState<MarketCandles>();
  const [problem,setProblem]=useState('');
  const [pending,setPending]=useState(false);
  const [refreshKey,setRefreshKey]=useState('');
  const [refreshRevision,refresh]=useState(0);
  const settledRefresh=useRef(0);
  const jobHistory=job?.market.timeframe===timeframe?job.market.bars:noCandles;
  useEffect(()=>{
    const manual=refreshKey===requestKey&&refreshRevision>settledRefresh.current;
    if(!active||!requestKey||!manual&&(jobHistory.length>0||chart?.key===requestKey))return;
    const controller=new AbortController();
    setPending(true);setProblem('');
    const query=new URLSearchParams(requestKey);
    if(!manual)query.set('saved','true');
    void applicationFetch('/api/trading/forecast/history?'+query,{credentials:'include',signal:controller.signal})
      .then(async response=>{
        const data=await response.json();
        if(!response.ok||data.status!=='available'||!data.history?.length)
          throw new Error(data.diagnostics||data.error||'Candles are unavailable for this market.');
        if(!controller.signal.aborted)setChart({key:requestKey,symbol,timeframe,history:data.history,feed:data.feed});
      }).catch(error=>{if(!controller.signal.aborted)setProblem(error instanceof Error?error.message:'Candles unavailable.');})
      .finally(()=>{if(!controller.signal.aborted){if(manual)settledRefresh.current=refreshRevision;setPending(false);}});
    return ()=>controller.abort();
  },[active,requestKey,symbol,timeframe,jobHistory.length,chart?.key,refreshKey,refreshRevision]);
  const displayed=chart?.key===requestKey?chart:jobHistory.length?{key:requestKey,symbol,timeframe,history:jobHistory,feed:job?.market.feed}:chart;
  return <div className="trading-native-chart" data-testid="trading-candles">
    <div className="trading-chart-status">
      <strong>{displayed?.symbol??symbol} · {displayed?.timeframe??timeframe}</strong>
      {pending&&<span role="status">Reading {symbol} candles…</span>}
      {!pending&&problem&&<span role="status">{problem}</span>}
      {!scope&&<span>Connect a forecast-enabled Card to refresh market candles.</span>}
      <button type="button" disabled={!requestKey||pending} onClick={()=>{setRefreshKey(requestKey);refresh(value=>value+1);}}>Refresh market candles</button>
    </div>
    {displayed?.history.length?<ForecastCandles symbol={displayed.symbol} timeframe={displayed.timeframe}
      history={displayed.history} runKey={displayed.key} observedPrice={displayed.feed?.toUpperCase()} plainPriceChart/>:
      <p className="quant-backtests-status">{pending?'Reading saved candles…':'Choose a market or refresh to read candles.'}</p>}
  </div>;
}

function LazyTradeChart({job}:{job:TradeJob}) {
  const ref=useRef<HTMLDivElement>(null);
  const [visible,setVisible]=useState(false);
  useEffect(()=>{
    const element=ref.current;
    if(!element||typeof IntersectionObserver==='undefined')return;
    const observer=new IntersectionObserver(entries=>setVisible(entries.some(entry=>entry.isIntersecting)));
    observer.observe(element);
    return ()=>observer.disconnect();
  },[]);
  return <div ref={ref} className="trading-native-chart">{visible&&job.market.bars.length>0&&<ForecastCandles
    symbol={job.symbol} timeframe={job.market.timeframe} history={job.market.bars} plainPriceChart/>}</div>;
}

function money(value: number | null | undefined) {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString(undefined, { style: 'currency', currency: 'USD' }) : null;
}

function PlanTerms({ job }: { job: TradeJob }) {
  return <dl className="trading-plan-terms">
    <div><dt>Budget</dt><dd>{money(job.budgetCeilingUsd)}</dd></div>
    <div><dt>Maximum loss</dt><dd>{money(job.maxLossUsd)}</dd></div>
    {job.plan.expectedRiskReward != null ? <div><dt>Risk/reward</dt><dd>{job.plan.expectedRiskReward}</dd></div> : null}
    {([['Entry', job.plan.entryConditions], ['Stop', job.plan.stopConditions], ['Target', job.plan.exitConditions], ['Invalidation', job.plan.invalidationConditions]] as const)
      .filter(([, values]) => values?.length).map(([label, values]) => <div key={label}><dt>{label}</dt><dd>{values!.join(' · ')}</dd></div>)}
    {job.plan.horizon ? <div><dt>Horizon</dt><dd>{job.plan.horizon}</dd></div> : null}
    {job.plan.expiresAt ? <div><dt>Expires</dt><dd>{new Date(job.plan.expiresAt).toLocaleString()}</dd></div> : null}
  </dl>;
}

function EquityChart({ points }: { points: TradingState['portfolio']['equityCurve'] }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !points.length) return;
    const draw = () => {
      const width = canvas.clientWidth;
      if (!width) return;
      const ratio = window.devicePixelRatio || 1;
      canvas.width = width * ratio;
      canvas.height = 200 * ratio;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.scale(ratio, ratio);
      const times = points.map(point => Date.parse(point.timestamp));
      const start = Math.min(...times);
      const duration = Math.max(1, Math.max(...times) - start);
      const line = (field: 'valueUsd' | 'drawdownUsd', top: number, size: number, color: string) => {
        const values = points.map(point => point[field]);
        const low = Math.min(...values);
        const high = Math.max(...values);
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        points.forEach((point, index) => {
          const x = 8 + (times[index] - start) / duration * (width - 16);
          const y = top + (high - point[field]) / Math.max(1, high - low) * size;
          if (index) ctx.lineTo(x, y); else ctx.moveTo(x, y);
        });
        ctx.stroke();
      };
      line('valueUsd', 8, 120, GREEN);
      line('drawdownUsd', 152, 40, RED);
    };
    draw();
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(draw) : null;
    observer?.observe(canvas);
    return () => observer?.disconnect();
  }, [points]);
  return <canvas ref={ref} aria-label="Equity and drawdown" style={{ width: '100%', height: 200 }} />;
}

type TradingUIProps = {
  symbol?: string; projectId?: string | null; deckId?: string;
  card?: AgentCardInstance | null;
  forecastCard?: AgentCardInstance | null;
  workspace?: 'quant' | 'trading' | 'designer';
  portfolioCardId?: string;
  onSaveConfiguration?: (configuration: TradingConfiguration) => void;
};

export default function TradingUI({ symbol, projectId, deckId = 'deck_builder', card, forecastCard, workspace = 'trading',
  portfolioCardId, onSaveConfiguration }: TradingUIProps) {
  const viewKey=`liquid.lastView:${projectId}:${workspace}:${portfolioCardId??card?.id??''}`;
  const [view, setView] = useState<'ticker' | 'portfolio' | 'journal' | 'forecast' | 'options'>(() => {
    try {
      const saved=localStorage.getItem(viewKey);
      return ['ticker','portfolio','journal','forecast','options'].includes(saved??'')?
        saved as 'ticker'|'portfolio'|'journal'|'forecast'|'options':'portfolio';
    } catch { return 'portfolio'; }
  });
  const [automation, setAutomation] = useState<{running:boolean;available:boolean;assignments:AssignedBot[]}|null>(null);
  const [automationBusy, setAutomationBusy] = useState(false);
  const [automationError, setAutomationError] = useState('');
  const [automationReading, setAutomationReading] = useState(true);
  const [assignmentReview,setAssignmentReview] = useState<AssignedBotReview>();
  const [showAssignedCandles,setShowAssignedCandles] = useState(false);
  const [portfolioBotTicker,setPortfolioBotTicker]=useState<string>();
  const [assignmentLoading,setAssignmentLoading] = useState(false);
  const [assignmentError,setAssignmentError] = useState('');
  const [automationRevision,setAutomationRevision] = useState(0);
  const assignmentRequest=useRef<AbortController|null>(null);
  const [selectedStudy,setSelectedStudy]=useState<SavedStudyChoice>();
  const [homeError,setHomeError]=useState('');
  const [quantView, setQuantView] = useState<'candles' | 'parametric' | 'optimization' | 'options' | 'risk'>(() => {
    const selected = new URLSearchParams(window.location.search).get('quantView');
    if(selected === 'optimization'||selected==='parametric'||selected==='options')return selected;
    try {
      const saved=localStorage.getItem(`liquid.lastQuantView:${projectId}`);
      return saved==='parametric'||saved==='optimization'||saved==='options'||saved==='risk'?saved:'candles';
    } catch { return 'candles'; }
  });
  const quantOptions = quantView === 'options';
  const [researchDraft,setResearchDraft]=useState<{ticker:string;bot:string;settings:Record<string,number>}>();
  const [visitedResearch,setVisitedResearch]=useState(quantView==='parametric'||quantView==='optimization');
  const [candleBacktestsSlot,setCandleBacktestsSlot]=useState<HTMLDivElement|null>(null);
  const mountCandleBacktests=useCallback((element:HTMLDivElement|null)=>{
    setCandleBacktestsSlot(element);
    if(element)setVisitedResearch(true);
  },[]);
  const [optionExpiry, setOptionExpiry] = useState<{ market: string; expiry: string }>();
  const [optionDraft,setOptionDraft]=useState<{market:string;runId:string}>();
  const [optionForecast,setOptionForecast] = useState<{scope:string;id:string;targets:string[]}>();
  const [savedIdea, setSavedIdea] = useState<{ scope: string; idea: Idea }>();
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [evidenceSymbol, setEvidenceSymbol] = useState('');
  const [chartOpen, setChartOpen] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [state, setState] = useState<TradingState | null>(null);
  const [stateError, setStateError] = useState(false);
  const [readRevision, setReadRevision] = useState(0);
  const [executionId, setExecutionId] = useState<string>();
  const [qualifiedForward,setQualifiedForward] = useState<QualifiedForwardChart>();
  const [savedReplay,setSavedReplay] = useState<SavedReplaySelection>();
  const [reviewOpen,setReviewOpen] = useState(false);
  const cardId = card?.id ?? portfolioCardId ?? '';
  useEffect(()=>{try{localStorage.setItem(viewKey,view);}catch{}},[viewKey,view]);
  useEffect(()=>{try{localStorage.setItem(`liquid.lastQuantView:${projectId}`,quantView);}catch{}},[projectId,quantView]);
  useEffect(() => {
    if (workspace !== 'trading' || (view !== 'portfolio' && view !== 'ticker') || !projectId || !cardId) return;
    const controller = new AbortController();
    const params = new URLSearchParams({projectId, deckId, cardId});
    setAutomationReading(true);
    setAutomationError('');
    void applicationFetch('/api/trading/automation?' + params, {credentials:'include',signal:controller.signal})
      .then(async response => {
        const body = await response.json();
        if (!response.ok || !Array.isArray(body.assignments)) throw new Error(body.error || 'Bot assignments are unavailable.');
        if (!controller.signal.aborted) setAutomation(body);
      }).catch(error => { if (!controller.signal.aborted) setAutomationError(String(error.message || error)); })
      .finally(()=>{if(!controller.signal.aborted)setAutomationReading(false);});
    return () => controller.abort();
  }, [view, projectId, deckId, cardId, workspace, automationRevision]);
  useEffect(()=>()=>assignmentRequest.current?.abort(),[view,projectId,deckId,cardId]);
  async function changeAutomation(running:boolean, assignmentIds?:string[]) {
    setAutomationBusy(true);
    setAutomationError('');
    try {
      const response = await applicationFetch('/api/trading/automation', {
        method:'POST', credentials:'include', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({projectId,deckId,cardId,running,assignmentIds}),
      });
      const body = await response.json();
      if (!response.ok || !Array.isArray(body.assignments)) throw new Error(body.error || 'Automation control unavailable.');
      setAutomation(body);
    } catch (error) {
      setAutomationError(error instanceof Error ? error.message : 'Automation control unavailable.');
    } finally { setAutomationBusy(false); }
  }
  const portfolioOwner = portfolioCardId || (workspace === 'designer' ? '' : cardId);
  const portfolioScope = projectId + ':' + deckId + ':' + portfolioOwner;
  const optionsSizing = state?.optionsSizing;
  const savedOptionsTarget = (card?.runtimeOptions?.configuration as { trading?: Partial<TradingSettings> } | undefined)
    ?.trading?.optionsSizingPercent;
  const settings = readTradingConfiguration(card?.runtimeOptions?.configuration).trading;
  const timeframe = settings.defaultTimeframe;
  const lastMarketKey=`liquid.lastMarket:${projectId}:${workspace}:${portfolioCardId??card?.id??''}`;
  const initialChartTimeframe = workspace==='quant'&&new URLSearchParams(window.location.search).get('optionsDemo')==='reversion'?'1Day':
    timeframe === '1Min' || timeframe === '5Min' || timeframe === '15Min' ? '' : timeframe;
  const explicitSymbol = (symbol || new URLSearchParams(window.location.search).get('symbol') || '').trim().toUpperCase();
  const lastMarket = (()=>{
    if(explicitSymbol||window.location.search.includes('optionsDemo='))return null;
    try {
      const saved=JSON.parse(localStorage.getItem(lastMarketKey)||'null') as {symbol?:unknown;timeframe?:unknown}|null;
      return saved&&typeof saved.symbol==='string'&&saved.symbol&&
        (saved.timeframe==='5Min'||(typeof saved.timeframe==='string'&&Object.hasOwn(CHART_INTERVALS,saved.timeframe)))?
        {symbol:saved.symbol,timeframe:saved.timeframe as ChartTimeframe|'5Min'}:null;
    } catch { return null; }
  })();
  const initialSymbol = explicitSymbol||lastMarket?.symbol||'';
  const initialMarketTimeframe = lastMarket?.timeframe??initialChartTimeframe;
  const [market, setMarket] = useState<{ symbol: string; timeframe: ChartTimeframe | '5Min' | '' }>({ symbol: initialSymbol, timeframe: initialMarketTimeframe });
  const [symbolDraft, setSymbolDraft] = useState(initialSymbol);
  const [marketRead,setMarketRead]=useState<{projectId:string|null|undefined;symbol:string;timeframe:string;revision:number}>();
  useEffect(() => { setMarket({ symbol: initialSymbol, timeframe: initialMarketTimeframe }); setSymbolDraft(initialSymbol); }, [initialSymbol, initialMarketTimeframe, projectId, deckId, cardId]);
  useEffect(() => { if(market.symbol&&market.timeframe)try{localStorage.setItem(lastMarketKey,JSON.stringify(market));}catch{}; },[lastMarketKey,market]);
  const showingChart = view === 'ticker' || (view === 'portfolio' && chartOpen);
  const isOptionsOpen = workspace === 'designer' || (workspace === 'quant' ? quantOptions : view === 'options');
  const query = useMemo(() => {
    if (!projectId || !cardId || workspace !== 'trading') return null;
    const params = new URLSearchParams({ projectId, deckId, cardId, timeframe });
    if (selectedJobId) params.set('selectedJobId', selectedJobId);
    return params.toString();
  }, [projectId, deckId, cardId, timeframe, selectedJobId, workspace]);
  const acceptSnapshot = useCallback((incoming: TradingState) => {
    if (incoming?.cardId !== cardId) throw new Error('trading_snapshot_card_identity_mismatch');
    setState(current => reconcileTradingState(current, incoming));
    setStateError(false);
  }, [cardId]);
  useEffect(() => { setState(null); setSelectedJobId(null); setExecutionId(undefined); setQualifiedForward(undefined); setSavedReplay(undefined); setChartOpen(false); setAutomation(null); setAssignmentReview(undefined); }, [projectId, deckId, cardId, forecastCard?.id]);
  const forecastCardId=forecastCard?.id;
  const isTraderMarketView=workspace==='trading'&&(view==='ticker'||view==='options'||view==='forecast');
  const marketEdited=useRef(false);
  const [savedMarkets,setSavedMarkets]=useState<string[]>([]);
  useEffect(()=>{
    const reader=workspace==='quant'?forecastCardId:forecastCardId??cardId;
    if((workspace!=='quant'&&!isTraderMarketView)||!projectId||!reader)return;
    const controller=new AbortController();
    setHomeError('');
    readTickerResults({projectId,deckId,cardId:reader},'','',controller.signal,true).then(data=>{
      if(controller.signal.aborted)return;
      setSavedMarkets(data.markets??[]);
      if(marketEdited.current||initialSymbol||!data.ticker)return;
      setMarket(current=>current.symbol?current:{symbol:data.ticker,timeframe:'1Day'});
      setSymbolDraft(current=>current||data.ticker);
    }).catch(e=>{if(!controller.signal.aborted)setHomeError(String(e.message));});
    return ()=>controller.abort();
  },[workspace,initialSymbol,projectId,deckId,forecastCardId,cardId,isTraderMarketView]);
  useEffect(() => {
    if (!query) return;
    const controller = new AbortController();
    void applicationFetch('/api/trading/state?' + query, { credentials: 'include', signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('trading_state_unavailable');
        const body = await response.json();
        if (!controller.signal.aborted) acceptSnapshot(body as TradingState);
      }).catch(() => { if (!controller.signal.aborted) setStateError(true); });
    return () => controller.abort();
  }, [acceptSnapshot, query, readRevision, card?._cardRevisionId]);
  const jobs = state?.jobs || [];
  const selectedJob = jobs.find(job => job.jobId === selectedJobId) || null;
  const chartSymbol = selectedJob?.symbol || market.symbol;
  const chartTimeframe = selectedJob?.market.timeframe || market.timeframe;
  const tickerChoices=[...new Set([...savedMarkets,...(state?.positions??[]).map(position=>position.symbol),...jobs.map(job=>job.symbol)])].sort();
  const applyForecastMarket = (nextTimeframe = market.timeframe) => {
    const nextSymbol = symbolDraft.trim().toUpperCase();
    if (!nextSymbol) { setSymbolDraft(market.symbol); return; }
    marketEdited.current=true;
    if(nextSymbol!==market.symbol||nextTimeframe!==market.timeframe)setSavedReplay(undefined);
    if(nextSymbol!==market.symbol||nextTimeframe!==market.timeframe)setAssignmentReview(undefined);
    setSymbolDraft(nextSymbol);
    const frame=nextTimeframe||'1Day';
    setMarket({ symbol: nextSymbol, timeframe:frame });
    setMarketRead(previous=>({projectId,symbol:nextSymbol,timeframe:frame,revision:(previous?.revision??0)+1}));
  };
  const visibleJobs = jobs.filter(job => !['completed', 'fail_safe'].includes(job.state));
  const managed=state?.managedExecutions;
  const reviewExecutionId=executionId??managed?.find(item=>item.symbols.includes(market.symbol))?.executionId??
    (managed?.length===1?managed[0].executionId:undefined);
  const border = { borderColor: DARK.edge, background: DARK.panel };
  const button: React.CSSProperties = { border: `1px solid ${DARK.edge}`, borderRadius: 8, background: '#0b1220', color: DARK.ink, padding: '6px 10px', cursor: 'pointer' };
  const openJob = (job: TradeJob) => { setSelectedJobId(job.jobId); setView('portfolio'); setChartOpen(true); };
  const showPortfolio = () => { setView('portfolio'); setChartOpen(false); setSelectedJobId(null); };
  const optionsMarket = `${projectId}:${deckId}:${market.symbol}`;
  const optionsCard = workspace === 'quant' ? forecastCard : card;
  const optionsScope = `${optionsMarket}:${optionsCard?.id}`;
  const reviewingAssignment = workspace==='trading'&&(view==='portfolio'||view==='ticker')&&showAssignedCandles&&assignmentReview?.instrument===market.symbol
    &&assignmentReview.timeframe===market.timeframe?assignmentReview:undefined;
  const openAssignment=async(assignment:AssignedBot)=>{
    if(!projectId||!cardId)return;
    assignmentRequest.current?.abort();
    const controller=new AbortController();
    assignmentRequest.current=controller;
    setAssignmentError('');
    setAssignmentLoading(true);
    try {
      const params=new URLSearchParams({projectId,deckId,cardId,assignmentId:assignment.id});
      const response=await applicationFetch('/api/trading/automation?'+params,{credentials:'include',signal:controller.signal});
      const detail=await response.json() as AssignedBotReview;
      if(!response.ok||detail.id!==assignment.id)throw new Error(detail.error||'The assigned bot could not be opened.');
      if(controller.signal.aborted)return;
      marketEdited.current=true;
      setQualifiedForward(undefined);
      setReviewOpen(false);
      setAssignmentReview(detail);
      if(view==='portfolio')setPortfolioBotTicker(detail.instrument);
      setSymbolDraft(detail.instrument);
      setMarket({symbol:detail.instrument,timeframe:detail.timeframe});
      setShowAssignedCandles(true);
    } catch(error) {
      if(!controller.signal.aborted)setAssignmentError(error instanceof Error?error.message:'The assigned bot could not be opened.');
    } finally {
      if(!controller.signal.aborted)setAssignmentLoading(false);
    }
  };
  function openQuantCandles(selection:SavedReplaySelection){
    marketEdited.current=true;
    setSavedReplay(selection);
    setSymbolDraft(selection.symbol);
    setMarket({symbol:selection.symbol,timeframe:selection.timeframe??'1Day'});
    if(workspace==='quant')setQuantView('candles');
  }
  const shareQuantSelection=useCallback((selection:SavedReplaySelection)=>{
    setSavedReplay(previous=>previous?.resultId===selection.resultId&&previous.runId===selection.runId?previous:selection);
    marketEdited.current=true;
    setSymbolDraft(selection.symbol);
    setMarket({symbol:selection.symbol,timeframe:selection.timeframe??'1Day'});
  },[]);
  const candleCard=forecastCard;
  const forecastSurface = projectId && candleCard ? <KronosForecastPanel key={`${projectId}:${deckId}:${candleCard.id}`}
    projectId={projectId} deckId={deckId} cardId={candleCard.id} setupCardId={cardId}
    quantChartFirst={workspace === 'quant'}
    active={workspace!=='quant'||quantView==='candles'}
    backtestEnabled={workspace==='quant' && candleCard.runtimeOptions?.tools?.includes('trading.backtest') === true}
    symbol={market.symbol}
    timeframe={market.timeframe || '1Day'}
    qualifiedForward={qualifiedForward} clearQualifiedForward={()=>setQualifiedForward(undefined)}
    savedReplay={workspace==='quant'?savedReplay:undefined}
    assignedBot={reviewingAssignment} onBackToBots={()=>setShowAssignedCandles(false)}
    onOptimizeBot={workspace==='quant'?draft=>{setResearchDraft(draft);setVisitedResearch(true);setQuantView('optimization');}:undefined}
    onShowForecasts={()=>setSavedReplay(undefined)}
    onReviewCandles={workspace==='quant'?openQuantCandles:undefined}
    backtestsSlot={workspace==='quant'?mountCandleBacktests:undefined}
    onUseOptionsForecast={workspace==='quant'?(id,targets)=>{setOptionForecast({scope:optionsScope,id,targets});setQuantView('options');}:undefined}
    marketPending={symbolDraft.trim().toUpperCase() !== market.symbol}
    marketReadRevision={marketRead?.projectId===projectId&&marketRead?.symbol===market.symbol&&
      marketRead?.timeframe===market.timeframe?marketRead?.revision:undefined}
    restoreMarket={(ticker,frame)=>{setSymbolDraft(ticker);setMarket({symbol:ticker,timeframe:frame as ChartTimeframe});}}
    marketControls={selectedJob?<strong>{chartSymbol} · {chartTimeframe}</strong>:<form className="forecast-market-controls" onSubmit={event => { event.preventDefault(); applyForecastMarket(); }}>
       <input aria-label="Trading ticker"
        list="candles-market-tickers" placeholder="Ticker" required maxLength={32} value={symbolDraft}
        onChange={event=>{const value=event.target.value.trim().toUpperCase();setSymbolDraft(value);
          if(tickerChoices.includes(value)){
            const frame=market.timeframe||'1Day';marketEdited.current=true;setSavedReplay(undefined);setMarket({symbol:value,timeframe:frame});
            setMarketRead(previous=>({projectId,symbol:value,timeframe:frame,revision:(previous?.revision??0)+1}));
          }}}/>
       <datalist id="candles-market-tickers">{tickerChoices.map(value=><option key={value} value={value}/>)}</datalist>
       <select aria-label="Trading timeframe"
        value={market.timeframe} onChange={event => applyForecastMarket(event.target.value as ChartTimeframe)}>
        {!market.timeframe && <option value="" disabled>Select timeframe</option>}
        {market.timeframe==='5Min'&&<option value="5Min">5m</option>}
        {Object.keys(CHART_INTERVALS).map(value => <option key={value} value={value}>{{ '1Hour': '1H', '2Hour': '2H', '4Hour': '4H', '1Day': '1D', '1Week': '1W' }[value]}</option>)}
      </select>
      <button type="submit">Load ticker</button>
    </form>} /> : <p>Select a Project with an enabled forecast Card.</p>;
  const assignmentSheet=(ticker?:string)=>projectId&&card&&
    <section aria-label="Assigned bots" className="trading-content trader-bots-sheet min-h-0 flex-1">
      {(automationError||assignmentError)&&<p role="alert">{automationError||assignmentError}</p>}
      {assignmentLoading&&<p role="status">Reading assigned bot…</p>}
      <QuantBacktests key={portfolioScope+':'+card.id} projectId={projectId} deckId={deckId} cardId={card.id}
        tableMode="bots" assignments={{rows:(automation?.assignments??[]).filter(row=>!ticker||row.instrument===ticker),loading:automationReading,
          busy:automationBusy||automationReading,masterRunning:automation?.running??false,available:automation?.available&&!automationError,
          activeId:assignmentReview?.id,open:row=>void openAssignment(row),
          master:running=>void changeAutomation(running),refresh:()=>setAutomationRevision(revision=>revision+1),
          change:(running,ids)=>void changeAutomation(running,ids),pnl:row=>{
            const account=state?.paperAccounts?.core;
            if(row.accountMode==='paper'&&row.accountEnding&&row.accountEnding===account?.accountEnding&&
              row.openQuantity&&row.averageEntryPrice!=null&&row.direction&&row.sleeve!=='options'){
              const position=state?.positions.find(position=>position.symbol===row.instrument&&position.assetClass==='us_equity');
              if(position?.currentPrice!=null)return (position.currentPrice-row.averageEntryPrice)*row.openQuantity*(row.direction==='Short'?-1:1);
            }
            return row.realizedPnlUsd??null;
          }}}/>
    </section>;
  const evidenceIdea = savedIdea?.scope === portfolioScope ? savedIdea.idea : undefined;
  const openEvidenceIdea = (idea: Idea) => {
    setOptionDraft(undefined);
    const ticker = evidenceSymbol || market.symbol;
    setSavedIdea({ scope: portfolioScope, idea });
    setMarket({ symbol: ticker, timeframe: market.timeframe });
    setSymbolDraft(ticker);
    setOptionExpiry(idea.contract ? { market: `${projectId}:${deckId}:${ticker}`, expiry: idea.contract.expiration.slice(0, 10) } : undefined);
    setView('options');
  };
  const optionsSurface = projectId && optionsCard ? <OptionsWorkbench
    key={optionsMarket + ':' + optionsCard.id + ':' + (evidenceIdea?.proposalId || '')}
    active={isOptionsOpen} projectId={projectId} deckId={deckId} cardId={optionsCard.id}
    initialDraftId={optionDraft?.market===optionsMarket?optionDraft.runId:undefined}
    role={workspace === 'trading' ? 'trader' : workspace}
    portfolioCardId={portfolioOwner || undefined} portfolioValue={optionsSizing?.equityUsd}
    optionsBuyingPower={optionsSizing?.optionsBuyingPowerUsd}
    symbol={market.symbol} symbolDraft={symbolDraft} onSymbolDraft={setSymbolDraft}
    onLoadSymbol={() => { setSavedIdea(undefined); setOptionDraft(undefined); applyForecastMarket(); }}
    expiry={optionExpiry?.market === optionsMarket ? optionExpiry.expiry : undefined}
    onExpiry={expiry => setOptionExpiry({ market: optionsMarket, expiry })}
    initialIdea={evidenceIdea}
    forecastEvidence={optionForecast?.scope===optionsScope?optionForecast:undefined}
    onForecastEvidence={id=>setOptionForecast({scope:optionsScope,id,targets:[]})}
    /> : null;
  if (workspace === 'designer') return <div data-testid="designer-options-workspace" className="trading-workspace flex h-full min-h-0 flex-col"
    style={{ background: DARK.bg, color: DARK.ink }}>
    {market.symbol ? optionsSurface : <section className="options-workbench" aria-label="Designer options">
      <header className="options-heading"><h2>Designer</h2></header>
      <form className="options-controls" onSubmit={event=>{event.preventDefault();applyForecastMarket();}}>
        <label>Underlying <input aria-label="Options ticker" value={symbolDraft} maxLength={32} required
          onChange={event=>setSymbolDraft(event.target.value.toUpperCase())}/></label>
        <button type="submit">Open options chain</button>
      </form>
    </section>}
  </div>;
  if(workspace==='quant') return <div data-testid="quant-workspace" className="trading-workspace flex h-full min-h-0 flex-col"
    style={{ background: DARK.bg, color: DARK.ink }}>
    <header className="trading-toolbar">
      <nav aria-label="Quant views" role="tablist" className="trading-tabs">
        <button type="button" role="tab" aria-selected={quantView === 'candles'} onClick={() => setQuantView('candles')}>Candles</button>
        <button type="button" role="tab" aria-selected={quantView === 'parametric'} onClick={() => {setVisitedResearch(true);setQuantView('parametric');}}>Parametric</button>
        <button type="button" role="tab" aria-selected={quantView === 'optimization'} onClick={() => {setVisitedResearch(true);setQuantView('optimization');}}>Optimization</button>
        {optionsSurface && <button type="button" role="tab" aria-selected={quantOptions}
          onClick={() => setQuantView('options')}>Options</button>}
        <button type="button" role="tab" aria-selected={quantView === 'risk'} onClick={() => setQuantView('risk')}>Risk</button>
      </nav>
    </header>
    <div hidden={quantView !== 'candles'} className="trading-forecast-section">{forecastSurface}</div>
    {homeError&&quantView==='candles'&&!market.symbol&&<p role="status">{homeError}</p>}
    {(visitedResearch||candleBacktestsSlot)&&projectId&&forecastCard&&<div className="trading-forecast-section" hidden={quantView!=='optimization'&&quantView!=='parametric'}>
      <QuantOptimization parametric={quantView==='parametric'||quantView==='candles'&&!!candleBacktestsSlot}
        active={quantView==='optimization'||quantView==='parametric'||quantView==='candles'&&!!candleBacktestsSlot} researchDraft={researchDraft}
        candleBacktestsSlot={quantView==='candles'?candleBacktestsSlot:null}
        onOpenCandles={openQuantCandles} onSolutionChange={shareQuantSelection}
        selectedReplayId={savedReplay?.receiptId??(savedReplay?.runId==='annual-study'&&/^[^/]+\/[^/]+\/[^/]+$/.test(savedReplay.resultId)
          ?savedReplay.resultId.replace(/\/([^/]+)$/,'/long/$1'):savedReplay?.resultId)}
        key={JSON.stringify([projectId,deckId,forecastCard.id])} initialStudy={selectedStudy} projectId={projectId} deckId={deckId}
        cardId={forecastCard.id} renderEquity={points=><EquityChart points={points}/>}/>
    </div>}
    {quantView === 'risk' && projectId && forecastCard && portfolioOwner && <div className="overflow-auto">
      <PortfolioRisk key={portfolioScope + ':' + forecastCard.id} projectId={projectId} deckId={deckId}
        cardId={forecastCard.id} portfolioCardId={portfolioOwner} />
    </div>}
    {optionsSurface}
  </div>;
  return <div data-testid="trading-agent-workspace" className="trading-workspace flex h-full min-h-0 flex-col"
    style={{ background: DARK.bg, color: DARK.ink, height: '100%', overflow: 'hidden', containerType: 'inline-size', containerName: 'trading' }}>
    <header className="trading-toolbar" style={border}>
      <nav aria-label="Trading" role="tablist" className="trading-tabs">
        <button type="button" role="tab" aria-selected={view === 'ticker'} onClick={() => { setView('ticker'); setSelectedJobId(null); }}>Add trade</button>
        <button type="button" role="tab" aria-selected={view === 'portfolio'} onClick={showPortfolio}>Portfolio</button>
        <button type="button" role="tab" aria-selected={view === 'journal'} onClick={() => setView('journal')}>Journal</button>
        {(forecastCard||card) && <button type="button" role="tab" aria-selected={view === 'forecast'} onClick={() => setView('forecast')}>Forecast</button>}
        {optionsSurface && <button type="button" role="tab" aria-selected={view === 'options'}
          onClick={() => setView('options')}>Options</button>}
      </nav>
      <div className="trading-toolbar-actions">
        {view === 'portfolio' && <button type="button" style={button} onClick={() => setReadRevision(value => value + 1)}>Refresh portfolio</button>}
        {showingChart ? <button type="button" style={button} aria-label={fullscreen ? 'Exit Fullscreen' : 'Fullscreen'} onClick={() => setFullscreen(value => !value)}>&#9974;</button> : null}
      </div>
    </header>
    {view !== 'forecast' && view !== 'options' && ((stateError && view !== 'portfolio') || (showingChart && view === 'portfolio')) && <div className="flex shrink-0 items-center gap-2 border-b px-2 py-1" style={border}>
      {showingChart && view === 'portfolio' ? <button type="button" style={button} onClick={showPortfolio}>Back</button> : null}
      {showingChart && selectedJob ? <span>{selectedJob.symbol}</span> : null}
      {stateError ? <span role="alert" style={{ color: RED, fontSize: 12 }}>Connection unavailable</span> : null}
    </div>}
    {view === 'ticker' ? <form className="trading-market-controls" onSubmit={event => { event.preventDefault(); applyForecastMarket(); }}>
      <label>Ticker<input aria-label="Trading ticker" list="trading-market-tickers" required maxLength={32} value={symbolDraft}
        onChange={event => setSymbolDraft(event.target.value.toUpperCase())} />
        <datalist id="trading-market-tickers">{tickerChoices.map(value=><option key={value} value={value}/>)}</datalist></label>
      <button type="submit">Load ticker</button>
      <label>Timeframe<select aria-label="Trading timeframe" value={market.timeframe} onChange={event => setMarket(value => ({ ...value, timeframe: event.target.value as ChartTimeframe }))}>
        {!market.timeframe && <option value="" disabled>Select timeframe</option>}{Object.keys(CHART_INTERVALS).map(value => <option key={value}>{value}</option>)}</select></label>
    </form> : null}
    <main hidden={view === 'options'} className={'trading-layout min-h-0 flex-1' + (showingChart ? ' trading-layout-chart' : '') + (view === 'forecast' ? ' trading-layout-forecast' : '')}>
      <section aria-label={showingChart ? 'Market chart' : view === 'portfolio' ? 'Portfolio' : view === 'forecast' ? 'Forecast' : 'Journal'} className={'trading-content relative min-h-0 flex-1 ' + (view === 'forecast' ? 'trading-forecast-content' : 'overflow-auto')}>
        <div hidden={!showingChart} className={'trading-main-chart'+(view==='ticker'?' trading-main-chart-with-assignments':'')}>
          {view==='ticker'&&reviewingAssignment&&forecastSurface?forecastSurface:chartSymbol && chartTimeframe ? <NativeMarketChart symbol={chartSymbol} timeframe={chartTimeframe} active={showingChart} job={selectedJob}
            scope={projectId&&(forecastCard?.id||cardId)?{projectId,deckId,cardId:forecastCard?.id||cardId}:undefined}/> : <p>Choose a ticker and supported timeframe to open its chart.</p>}
        </div>
        {view==='ticker'&&chartSymbol&&assignmentSheet(chartSymbol)}
        {view === 'forecast' && <div className="trading-forecast-section">
          {!reviewingAssignment&&(managed?.length??0)>1&&<label>Paper position <select value={reviewExecutionId??''} onChange={e=>{
            setExecutionId(e.target.value||undefined);setQualifiedForward(undefined);setReviewOpen(!!e.target.value);
          }}><option value="">Choose a position</option>{managed?.filter(item=>item.executionId).map(item=>
            <option key={item.executionId} value={item.executionId}>{item.symbols.join(', ')} · {item.executionId!.slice(0,8)}</option>)}</select></label>}
          {!reviewingAssignment&&workspace==='trading'&&projectId&&reviewExecutionId&&<details open={reviewOpen}
            onToggle={event=>setReviewOpen(event.currentTarget.open)}>
            <summary>Review Trade</summary>
            {reviewOpen&&<PaperExecutionOrder key={reviewExecutionId}
              scope={{projectId,deckId,cardId:portfolioOwner}} executionId={reviewExecutionId} liveForecastReview
              onForecastSnapshot={chart=>{if(reviewOpen)setQualifiedForward(chart??undefined);}}
              onDismiss={()=>{setReviewOpen(false);setQualifiedForward(undefined);}}/>}
          </details>}
          {forecastCard?forecastSurface:qualifiedForward&&reviewOpen?<ForecastCandles symbol={qualifiedForward.symbol}
            timeframe={qualifiedForward.timeframe} history={qualifiedForward.history} origin={qualifiedForward.origin}
            targets={qualifiedForward.targets} overlays={qualifiedForward.overlays} originLabel="Pinned forward forecast"
            shownModels={new Set(qualifiedForward.overlays.map(row=>row.component))} runKey={qualifiedForward.cutoff}/>:<div className="quant-backtests">
            <p>{reviewExecutionId?'Open Review Trade to inspect the forecasts pinned to this position.':managed?.length?'Choose a paper position to review its retained evidence.':'No managed paper execution is available for review.'}</p>
            <button onClick={()=>setView('portfolio')}>View assigned bots</button>
          </div>}
        </div>}
        {!showingChart && view === 'portfolio' ? <div className="grid gap-3 p-3" data-testid="trading-portfolio">
          {(!state||stateError) && <div role={stateError?'alert':'status'} className="flex items-center justify-between gap-3 rounded-lg border px-3 py-2" style={border}>
            <span>{stateError ? (state ? 'Broker refresh failed. Showing the prior snapshot.' : 'Broker snapshot unavailable.') : 'Reading broker snapshot…'}</span>
            {stateError && <button type="button" style={button} onClick={()=>{setStateError(false);setReadRevision(value=>value+1);}}>Retry broker read</button>}
          </div>}
          {state && <small className="options-status">
            {stateError ? 'Previous paper snapshot' : 'Paper snapshot'} · {Number.isFinite(Date.parse(state.observedAt))
              ? <time dateTime={state.observedAt} title={state.observedAt}>{new Date(state.observedAt).toLocaleString()}</time>
              : 'Time unrecorded'}
          </small>}
          {state && <div className="portfolio-overview">
            <PortfolioExposureMap positions={state?.connection.status === 'available' ? state.positions : undefined}
              orders={state?.workingOrders} selectedSymbol={portfolioBotTicker} onSelectSymbol={ticker=>{
                setPortfolioBotTicker(current=>current===ticker?undefined:ticker);
                if(ticker!==assignmentReview?.instrument)setShowAssignedCandles(false);
              }}/>
            {state && <dl aria-label="Broker capital" className="portfolio-capital">
              {([['Equity', state.portfolio.portfolioValueUsd], ['Cash balance', state.portfolio.cashUsd],
                ['Buying power', state.portfolio.buyingPowerUsd], ['Pending entries', state.allocation?.reservedCapitalUsd]] as const)
                .filter(([, value]) => value != null).map(([label, value]) =>
                  <div key={label}><dt>{label}</dt><dd>{money(value)}</dd></div>)}
            </dl>}
          </div>}
          {reviewingAssignment&&<div className="trading-assignment-chart">{forecastSurface}</div>}
          {portfolioBotTicker&&<div className="trading-chart-status"><strong>{portfolioBotTicker} assignments</strong>
            <button type="button" onClick={()=>setPortfolioBotTicker(undefined)}>Show all assignments</button></div>}
          {assignmentSheet(portfolioBotTicker)}
          <section aria-label="Broker positions and orders">
            {projectId&&optionsCard&&market.symbol&&<PortfolioOptionDrafts projectId={projectId} deckId={deckId} cardId={optionsCard.id}
              symbol={market.symbol} onOpen={(ticker,expiry,runId)=>{
                const scope=projectId+':'+deckId+':'+ticker;
                setSavedIdea(undefined);setSymbolDraft(ticker);setMarket({symbol:ticker,timeframe:market.timeframe});
                setOptionExpiry({market:scope,expiry});setOptionDraft({market:scope,runId});setView('options');
              }}/>}
            {projectId&&portfolioOwner&&<TickerPortfolio projectId={projectId} deckId={deckId} cardId={portfolioOwner}
              accounts={state?.paperAccounts} settings={card?.id===portfolioOwner&&card.runtimeOptions?.configuration?settings:undefined}
              refresh={readRevision}/>}
            <h3>Broker positions</h3>
            {state?.positions.length ? <div className="options-table-wrap"><table className="options-table" aria-label="Broker positions">
              <thead><tr><th>Symbol</th><th>Side</th><th>Quantity</th><th>Market value</th><th>Evidence</th></tr></thead>
              <tbody>{state.positions.map(position=>{
                const execution=state.managedExecutions?.find(item=>item.executionId&&item.symbols.includes(position.symbol));
                return <tr key={position.instrumentId||position.symbol}>
                  <th scope="row">{position.symbol}</th><td>{position.side}</td><td>{position.quantity}</td><td>{money(position.marketValueUsd)}</td>
                  <td>{execution ? <button type="button" aria-label={`Open ${position.symbol} execution`} onClick={()=>setExecutionId(execution.executionId)}>Open</button> : '—'}</td>
                </tr>;
              })}</tbody>
            </table></div> : state&&<p className="options-status">{state.connection.status==='available'?'No open positions.':'Broker positions unavailable.'}</p>}
            <h3>Working orders</h3>
            {state?.workingOrders?.length ? <div className="options-table-wrap"><table className="options-table" aria-label="Working orders">
              <thead><tr><th>Symbol</th><th>Side</th><th>Quantity</th><th>Limit</th><th>Filled</th><th>Status</th><th>Evidence</th></tr></thead>
              <tbody>{state.workingOrders.map(order=><tr key={order.orderId}>
                <th scope="row">{order.symbol}</th><td>{order.side}</td><td>{order.quantity??'—'}</td>
                <td>{money(order.limitPrice)}</td><td>{order.filledQuantity??'—'}</td><td>{order.status}</td>
                <td>{order.executionId ? <button type="button" aria-label={`Open ${order.symbol} order`} onClick={()=>setExecutionId(order.executionId)}>Open</button> : '—'}</td>
              </tr>)}</tbody>
            </table></div> : state&&<p className="options-status">{state.connection.status==='available'&&state.workingOrders?'No working orders.':'Working orders unavailable.'}</p>}
          </section>
          {projectId && executionId && <PaperExecutionOrder key={executionId}
            scope={{ projectId, deckId, cardId: portfolioOwner }} executionId={executionId}
            onFocusForecasts={chart=>{
              setQualifiedForward(chart??undefined);
              if(chart){setSymbolDraft(chart.symbol);setMarket({symbol:chart.symbol,timeframe:chart.timeframe as ChartTimeframe});}
              setReviewOpen(true);setView('forecast');
            }}
            onDismiss={() => setExecutionId(undefined)} />}
          <div aria-label="Trades" data-testid="active-trade-job-grid" className="trading-chart-grid">
            {visibleJobs.map(job => <article key={job.jobId} className="rounded-lg border overflow-hidden" style={border}>
              <button type="button" data-testid={'trade-job-' + job.jobId} className="w-full text-left" style={button} onClick={() => openJob(job)}>
                <strong>{job.symbol}</strong> · {job.action} {money(job.market.currentPrice)}
              </button>
              <div className="trading-tile-chart">
                <LazyTradeChart job={job} />
                <button type="button" className="trading-chart-open" aria-label={'Open ' + job.symbol + ' chart'} onClick={() => openJob(job)} />
              </div>
              <div className="flex justify-between px-3 py-2 text-xs"><span>{job.position?.side} {job.position?.quantity}</span><span>{money(job.position?.unrealizedPnlUsd ?? job.realizedPnlUsd)}</span></div>
            </article>)}
          </div>
          <div className="grid grid-cols-2 gap-2">
            {([
              ['P/L', state?.portfolio.dailyPnlUsd],
              ['Paper realized before fees', state?.portfolio.paperRealizedBeforeFeesUsd],
              ['Daily equity change', state?.portfolio.dailyEquityChangeUsd],
              ['Unrealized', state?.portfolio.totalUnrealizedPnlUsd], ['Drawdown', state?.portfolio.maxDrawdownUsd],
            ] as const).filter(([, value]) => value != null).map(([label, value]) => <div key={label} className="rounded-xl border p-3" style={border}><span style={{ color: MUTED }}>{label}</span><div>{money(value)}</div></div>)}
          </div>
          {state?.portfolio.equityCurve.length ? <div className="rounded-xl border p-3" style={border}><span>Equity</span><EquityChart points={state.portfolio.equityCurve} /></div> : null}
          <PortfolioAllocationPanel allocation={state?.allocation}
            sizing={typeof savedOptionsTarget === 'number' ? optionsSizing : undefined} />
        </div> : view === 'journal' ? card?.runtime.kind === 'hermes' ? <>
        <MarkdownJournal
          key={`${projectId}:${deckId}:${card.id}:${card.runtime.profile}`}
          profile={card.runtime.profile} path={settings.journalPath}
          onSelectPath={onSaveConfiguration ? journalPath => onSaveConfiguration({
            schemaVersion: 'trading.card.v1', trading: { ...settings, journalPath },
          }) : undefined}
        /></> : <p>Open a saved Trader Card to read its journal.</p> : null}
      </section>
      {!fullscreen && showingChart && selectedJob ? <aside aria-label="Trading controls" className="trading-controls min-h-0 overflow-y-auto border-t p-2" style={border}>
        <div data-testid="selected-trade-job" className="grid gap-2">
          {selectedJob.position ? <div className="trading-plan"><strong>{selectedJob.symbol}</strong><div>{selectedJob.position.quantity} {selectedJob.position.side}</div>{money(selectedJob.position.currentPrice)} {money(selectedJob.position.unrealizedPnlUsd)}</div> : null}
          <PlanTerms job={selectedJob} />
          {selectedJob.decisions.map(decision => <article key={decision.decisionId}><strong>{decision.action}</strong><p>{decision.rationale}</p></article>)}
          {selectedJob.orders.map(order => <div key={order.orderId}>{order.side} {order.quantity} {order.symbol} · {order.status}</div>)}
          {selectedJob.fills.map(fill => <div key={fill.fillId}>{fill.side} {fill.quantity} @ {money(fill.price)}</div>)}
        </div>
      </aside> : null}
    </main>
    {view === 'options' && projectId && optionsCard && <details onToggle={event => setEvidenceOpen(event.currentTarget.open)}>
      <summary>Saved proposal evidence</summary>
      <form className="options-controls" onSubmit={event => {
        event.preventDefault();
        setEvidenceSymbol(String(new FormData(event.currentTarget).get('evidenceSymbol') || '').trim().toUpperCase());
      }}>
        <label>Evidence ticker<input name="evidenceSymbol" defaultValue={evidenceSymbol || market.symbol} maxLength={32} /></label>
        <button type="submit">Find proposals</button>
      </form>
      <OptionsIdeas active={evidenceOpen} projectId={projectId} deckId={deckId} cardId={optionsCard.id}
        symbol={evidenceSymbol || market.symbol} refresh={readRevision} onOpen={openEvidenceIdea} />
    </details>}
    {optionsSurface}
  </div>;
}
