/**
 * Entity: Trading
 * Relationship: Presents shared market and options views, retained paper portfolio and decision evidence, the Trader's selected Markdown journal, and bounded interventions for the selected Trading Card.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import './tradingui.css';
import type { AgentCardInstance } from '../types/agentgraph';
import { applicationFetch } from '../lib/applicationApi';
import { resolveInstrument } from '../features/trading/instrument';
import KronosForecastPanel from '../features/trading/KronosForecastPanel';
import PortfolioAllocationPanel, { OptionsSizingGuide } from '../features/trading/PortfolioAllocationPanel';
import PortfolioExposureMap from '../features/trading/PortfolioExposureMap';
import PortfolioRisk from '../features/trading/PortfolioRisk';
import { AnalystPicks, type CandidatePick } from '../features/trading/AnalystPicks';
import OptionsWorkbench from '../features/trading/OptionsWorkbench';
import type { OptionsSizing } from '../features/trading/OptionPayoff';
import OptionsIdeas, { type Idea } from '../features/trading/OptionsIdeas';
import PortfolioPlans, { type PortfolioPlan, type SavePortfolioPlan } from '../features/trading/PortfolioPlans';
import type { CountResult } from '../features/trading/DirectionalCountPanel';
import PaperOpeningOrder, { PaperJournalReceipt, PaperPlanOrder } from '../features/trading/PaperOpeningOrder';
import MarkdownJournal from '../features/trading/MarkdownJournal';
import {
  readTradingConfiguration, reconcileTradingState,
  type TradeJob, type TradeDecision, type TradingState, type TradingSettings, type TradingConfiguration,
} from '../features/trading/tradingState';

const DARK = { bg: '#0a0f1a', panel: '#111827', edge: '#1f2937', ink: '#e5e7eb' };
const GREEN = '#34d399';
const RED = '#fb7185';
const MUTED = '#94a3b8';
const CHART_INTERVALS = { '1Hour': '60', '2Hour': '120', '4Hour': '240', '1Day': 'D', '1Week': 'W' } as const;
type ChartTimeframe = keyof typeof CHART_INTERVALS;
function TVChart({ symbol, timeframe, compact = false, locked = false }: { symbol: string; timeframe: ChartTimeframe | TradingSettings['defaultTimeframe']; compact?: boolean; locked?: boolean }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [navigation, setNavigation] = useState<'loading' | 'navigated' | 'failed'>('loading');
  const [attempt, setAttempt] = useState({ key: 0, retries: 0 });
  // This is the same hosted chart that tv.js creates. Mount it directly so
  // Trading does not require third-party script execution in the app document.
  const url = new URL('https://www.tradingview.com/widgetembed/');
  url.searchParams.set('hideideas', '1');
  url.searchParams.set('overrides', '{}');
  url.searchParams.set('enabled_features', '[]');
  url.searchParams.set('disabled_features', JSON.stringify(locked ? ['header_resolutions', 'show_interval_dialog_on_key_press'] : []));
  url.hash = encodeURIComponent(JSON.stringify({
    symbol, interval: timeframe === '1Min' ? '1' : timeframe === '5Min' ? '5' : timeframe === '15Min' ? '15' : CHART_INTERVALS[timeframe], style: '1',
    timezone: 'Etc/UTC', theme: 'dark',
    hide_top_toolbar: compact ? '1' : '0', hide_legend: compact ? '1' : '0',
    allow_symbol_change: compact || locked ? '0' : '1',
  }));
  const src = url.href;
  const stillBlank = () => {
    try { return !frame.current?.contentWindow || frame.current.contentWindow.location.href === 'about:blank'; }
    catch (error) {
      // Leaving our inherited about:blank document makes location cross-origin.
      // This proves navigation only, not that TradingView painted market data.
      return !(error instanceof DOMException && error.name === 'SecurityError');
    }
  };
  useEffect(() => {
    setNavigation('loading');
    const timer = window.setTimeout(() => {
      if (!stillBlank()) { setNavigation('navigated'); return; }
      if (attempt.retries === 0) setAttempt(value => ({ key: value.key + 1, retries: 1 }));
      else setNavigation('failed');
    }, 8000);
    return () => window.clearTimeout(timer);
  }, [src, attempt.key, attempt.retries]);
  return <div className="trading-tv-chart">
    <div className="trading-chart-status">
      <span role={navigation === 'failed' ? 'alert' : 'status'}>{navigation === 'failed' ? 'TradingView did not open. Reload the chart to try again.' : navigation === 'loading' ? (attempt.retries ? 'Retrying blank chart…' : 'Opening TradingView…') : 'TradingView · market data'}</span>
      <button type="button" onClick={() => setAttempt(value => ({ key: value.key + 1, retries: 0 }))}>Reload chart</button>
    </div>
    <iframe ref={frame} key={`${src}:${attempt.key}`} title={`${symbol} chart`} src={src} data-testid="trading-candles"
      allowFullScreen onLoad={() => { if (!stillBlank()) setNavigation('navigated'); }}
      onError={() => setNavigation('failed')} />
  </div>;
}

function LazyTradeChart({ symbol, timeframe }: { symbol: string; timeframe: TradingSettings['defaultTimeframe'] }) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const element = ref.current;
    if (!element || typeof IntersectionObserver === 'undefined') return;
    const observer = new IntersectionObserver(entries => setVisible(entries.some(entry => entry.isIntersecting)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return <div ref={ref} style={{ height: '100%' }}>{visible ? <TVChart symbol={symbol} timeframe={timeframe} compact /> : null}</div>;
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

function DecisionEvidence({ decision }: { decision: TradeDecision }) {
  return <article className="border-t py-2 mt-2" style={{ borderColor: DARK.edge }}>
    <time style={{ color: MUTED, fontSize: 11 }}>{new Date(decision.createdAt).toLocaleString()}</time>
    <div><strong>{decision.action}</strong> · {decision.subject}{decision.kind === 'research' ? ' · Research decision' : ''}</div>
    <p>{decision.rationale}</p>
    {decision.missingTerms.length > 0 && <p>Unresolved: {decision.missingTerms.join(' · ')}</p>}
    <details><summary>Evidence and provenance</summary>
      <p>Reported confidence: {(decision.confidence * 100).toFixed(0)}% · {decision.sourceExecution.profile}</p>
      <pre className="whitespace-pre-wrap break-all">{JSON.stringify({ evidence: decision.evidence,
        producerCardId: decision.producerCardId, cardRevisionId: decision.cardRevisionId,
        execution: decision.sourceExecution }, null, 2)}</pre>
    </details>
  </article>;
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
  analystCardId?: string;
  onPersistPortfolio?: (configuration: TradingConfiguration) => Promise<void>;
  onSaveConfiguration?: (configuration: TradingConfiguration) => void;
};

export default function TradingUI({ symbol, projectId, deckId = 'deck_builder', card, forecastCard, workspace = 'trading',
  portfolioCardId, analystCardId, onPersistPortfolio, onSaveConfiguration }: TradingUIProps) {
  const [view, setView] = useState<'ticker' | 'portfolio' | 'journal' | 'forecast' | 'options'>('portfolio');
  const [quantView, setQuantView] = useState<'candles' | 'options' | 'risk'>('candles');
  const quantOptions = quantView === 'options';
  const [optionExpiry, setOptionExpiry] = useState<{ market: string; expiry: string }>();
  const [optionCount, setOptionCount] = useState<CountResult | null>(null);
  const [chartOpen, setChartOpen] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [history, setHistory] = useState(false);
  const [state, setState] = useState<TradingState | null>(null);
  const [stateError, setStateError] = useState(false);
  const [readRevision, setReadRevision] = useState(0);
  const [paperTicket, setPaperTicket] = useState(false);
  const [paperPlan, setPaperPlan] = useState<{ scope: string; plan: PortfolioPlan }>();
  const cardId = card?.id || 'card_trading_workbench';
  const [portfolioRecords, setPortfolioRecords] = useState<{ scope: string; plans: PortfolioPlan[]; optionsSizing?: OptionsSizing; error?: string }>();
  const [openedPlan, setOpenedPlan] = useState<{ scope: string; plan: PortfolioPlan }>();
  const [savedIdea, setSavedIdea] = useState<{ scope: string; idea: Idea }>();
  const [evidenceSymbol, setEvidenceSymbol] = useState('');
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [pickedPlan, setPickedPlan] = useState<string>();
  const portfolioOwner = portfolioCardId || (workspace === 'designer' ? '' : cardId);
  const portfolioScope = projectId + ':' + deckId + ':' + portfolioOwner;
  const activePlan = openedPlan?.scope === portfolioScope ? openedPlan.plan : undefined;
  const evidenceIdea = savedIdea?.scope === portfolioScope ? savedIdea.idea : undefined;
  const portfolioReader = workspace === 'quant' ? forecastCard?.id : workspace === 'designer' ? card?.id : undefined;
  const planReadActive = !!projectId && !!portfolioOwner && workspace === 'quant' && quantOptions;
  const records = portfolioRecords?.scope === portfolioScope ? portfolioRecords.plans : [];
  const optionsSizing = portfolioRecords?.scope === portfolioScope ? portfolioRecords.optionsSizing : undefined;
  const settings = readTradingConfiguration(card?.runtimeOptions?.configuration).trading;
  const timeframe = settings.defaultTimeframe;
  const initialChartTimeframe = timeframe === '1Min' || timeframe === '5Min' || timeframe === '15Min' ? '' : timeframe;
  const initialSymbol = (symbol || new URLSearchParams(window.location.search).get('symbol') || '').trim().toUpperCase();
  const [market, setMarket] = useState<{ symbol: string; timeframe: ChartTimeframe | '' }>({ symbol: initialSymbol, timeframe: initialChartTimeframe });
  const [symbolDraft, setSymbolDraft] = useState(initialSymbol);
  useEffect(() => { setMarket({ symbol: initialSymbol, timeframe: initialChartTimeframe }); setSymbolDraft(initialSymbol); }, [initialSymbol, initialChartTimeframe, projectId, deckId, cardId]);
  const showingChart = view === 'ticker' || (view === 'portfolio' && chartOpen);
  const isOptionsOpen = workspace === 'designer' || (workspace === 'quant' ? quantOptions : view === 'options');
  const query = useMemo(() => {
    if (!projectId || workspace !== 'trading') return null;
    const params = new URLSearchParams({ projectId, deckId, cardId, timeframe });
    if (selectedJobId) params.set('selectedJobId', selectedJobId);
    return params.toString();
  }, [projectId, deckId, cardId, timeframe, selectedJobId, workspace]);
  const acceptSnapshot = useCallback((incoming: TradingState) => {
    if (incoming?.cardId !== cardId) throw new Error('trading_snapshot_card_identity_mismatch');
    setState(current => reconcileTradingState(current, incoming));
    setPortfolioRecords({ scope: portfolioScope, plans: incoming.portfolioPlans ?? [], optionsSizing: incoming.optionsSizing });
    setStateError(false);
  }, [cardId, portfolioScope]);
  useEffect(() => { setState(null); setSelectedJobId(null); setChartOpen(false); setOptionCount(null); }, [projectId, deckId, cardId, forecastCard?.id]);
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
  useEffect(() => {
    if (!planReadActive || !projectId) return;
    const ctrl = new AbortController();
    const params = new URLSearchParams({ projectId, deckId, cardId: portfolioOwner });
    if (portfolioReader) params.set('readerCardId', portfolioReader);
    void applicationFetch('/api/trading/portfolio/plans?' + params, { credentials: 'include', signal: ctrl.signal })
      .then(async response => {
        if (!response.ok) throw new Error('Portfolio plans are unavailable.');
        const data = await response.json();
        if (!ctrl.signal.aborted) setPortfolioRecords({ scope: portfolioScope, plans: data.plans ?? [], optionsSizing: data.optionsSizing });
      }).catch(() => {
        if (!ctrl.signal.aborted) setPortfolioRecords({ scope: portfolioScope, plans: [], error: 'Portfolio plans are unavailable.' });
      });
    return () => ctrl.abort();
  }, [deckId, planReadActive, portfolioOwner, portfolioReader, portfolioScope, projectId, readRevision]);

  const savePlan: SavePortfolioPlan = async ({ planId, revision, kind, draft }) => {
    if (!onPersistPortfolio || portfolioOwner !== cardId) throw new Error('The owning Portfolio is unavailable.');
    const { title, symbol, thesis, sourceRefs, budgetUsd, sleeveId, watch, status, reason, options,
      stopPrice, takeProfitPrice, paperBotRunId, groups } = draft;
    const current = settings.portfolioPlans || [];
    const found = current.find(item => item.planId === planId);
    if ((found?.revision ?? 0) !== revision) throw new Error('This plan was edited elsewhere. Open its latest revision before saving.');
    const next = { planId, kind, revision: revision + 1,
      draft: { title, symbol, thesis, sourceRefs, budgetUsd, sleeveId, watch: watch.map(s => s.trim()).filter(Boolean),
        status, reason, options, groups, ...(kind === 'plan' && !options ? { stopPrice, takeProfitPrice, paperBotRunId } : {}) } };
    await onPersistPortfolio({
      schemaVersion: 'trading.card.v1',
      trading: { ...settings, portfolioPlans: [next, ...current.filter(item => item.planId !== planId)] },
    });
    const saved: PortfolioPlan = { ...next, assessmentId: null };
    setPortfolioRecords(prev => ({ scope: portfolioScope, optionsSizing: prev?.scope === portfolioScope ? prev.optionsSizing : undefined, plans: [saved,
      ...(prev?.scope === portfolioScope ? prev.plans : []).filter(plan => plan.planId !== saved.planId)] }));
    if (activePlan?.planId === saved.planId) setOpenedPlan({ scope: portfolioScope, plan: saved });
    return saved;
  };

  const jobs = state?.jobs || [];
  const showPickPlan = async (pick:CandidatePick, basket:{benchmark:string;timeframe:string;horizon:number}) => {
    if (!pick.forecastId || !pick.normalized?.outcome) return;
    const evidence = 'Forecast ' + pick.forecastId;
    const title = 'Jev relative to ' + basket.benchmark + ' · ' + basket.timeframe + ' · ' + basket.horizon + ' bars';
    const matches = records.filter(plan=>plan.kind==='plan'&&plan.draft.symbol===pick.symbol);
    const existing = matches.find(plan=>plan.draft.sourceRefs.includes(evidence) || plan.draft.title===title)
      ?? (matches.length===1 ? matches[0] : undefined);
    const target = existing ?? await savePlan({planId:crypto.randomUUID(),revision:0,kind:'plan',draft:{
      title, symbol:pick.symbol, thesis:'Jev ' + pick.normalized.outcome + ' at ' + pick.cutoff,
      reason:'Awaiting Designer’s primary structure and Hedger’s comparison.',sourceRefs:[evidence,...(pick.evidenceRefs??[])].slice(0,15),
      budgetUsd:0,sleeveId:null,watch:[],status:'draft',options:null,
    }});
    setPickedPlan(target.planId);
    requestAnimationFrame(()=>document.getElementById('portfolio-plan-'+target.planId)?.scrollIntoView({block:'nearest'}));
  };
  const selectedJob = jobs.find(job => job.jobId === selectedJobId) || null;
  const chartSymbol = selectedJob?.symbol || resolveInstrument(market.symbol)?.tradingViewSymbol || market.symbol;
  const chartTimeframe = selectedJob ? timeframe : market.timeframe;
  const applyForecastMarket = (nextTimeframe = market.timeframe) => {
    const nextSymbol = symbolDraft.trim().toUpperCase();
    if (!nextSymbol) { setSymbolDraft(market.symbol); return; }
    setSymbolDraft(nextSymbol);
    setMarket({ symbol: nextSymbol, timeframe: nextTimeframe });
  };
  const visibleJobs = jobs.filter(job => ['completed', 'fail_safe'].includes(job.state) === history);
  const border = { borderColor: DARK.edge, background: DARK.panel };
  const button: React.CSSProperties = { border: `1px solid ${DARK.edge}`, borderRadius: 8, background: '#0b1220', color: DARK.ink, padding: '6px 10px', cursor: 'pointer' };
  const openJob = (job: TradeJob) => { setSelectedJobId(job.jobId); setView('portfolio'); setChartOpen(true); };
  const showPortfolio = () => { setView('portfolio'); setChartOpen(false); setSelectedJobId(null); };
  const forecastSurface = projectId && forecastCard ? <KronosForecastPanel key={`${projectId}:${deckId}:${forecastCard.id}`}
    projectId={projectId} deckId={deckId} cardId={forecastCard.id} setupCardId={cardId}
    backtestEnabled={workspace === 'quant' && forecastCard.runtimeOptions?.tools?.includes('trading.backtest') === true}
    paperPosition={workspace==='trading'&&forecastCard.id===cardId&&state?.commands.paperOpeningBuy?.available===true}
    onCurrentCount={setOptionCount}
    symbol={market.symbol} timeframe={market.timeframe}
    marketPending={symbolDraft.trim().toUpperCase() !== market.symbol}
    restoreMarket={(ticker,frame)=>{setSymbolDraft(ticker);setMarket({symbol:ticker,timeframe:frame as ChartTimeframe});}}
    marketControls={<form className="forecast-market-controls" onSubmit={event => { event.preventDefault(); applyForecastMarket(); }}>
      <input aria-label="Trading ticker" title="Ticker — press Enter or leave the field to apply; this does not run a forecast."
        required maxLength={32} value={symbolDraft} onChange={event => setSymbolDraft(event.target.value.toUpperCase())} onBlur={() => applyForecastMarket()} />
      <select aria-label="Trading timeframe" title="Timeframe — duration of each candle. Changing it loads observed candles, not a new forecast."
        value={market.timeframe} onChange={event => applyForecastMarket(event.target.value as ChartTimeframe)}>
        {!market.timeframe && <option value="" disabled>Select timeframe</option>}
        {Object.keys(CHART_INTERVALS).map(value => <option key={value} value={value}>{{ '1Hour': '1H', '2Hour': '2H', '4Hour': '4H', '1Day': '1D', '1Week': '1W' }[value]}</option>)}
      </select>
    </form>} /> : <p>Select a Project with an enabled forecast Card.</p>;
  const optionsMarket = `${projectId}:${deckId}:${market.symbol}`;
  const openPlan = (plan: PortfolioPlan) => {
    const ticker = plan.draft.symbol;
    setSavedIdea(undefined);
    setOpenedPlan({ scope: portfolioScope, plan });
    setMarket({ symbol: ticker, timeframe: market.timeframe });
    setSymbolDraft(ticker);
    setOptionExpiry(plan.draft.options ? { market: `${projectId}:${deckId}:${ticker}`, expiry: plan.draft.options.expiry } : undefined);
    if (workspace === 'quant') setQuantView('options');
    else setView('options');
  };
  const openEvidenceIdea = (idea: Idea) => {
    const ticker = evidenceSymbol || market.symbol;
    setOpenedPlan(undefined);
    setSavedIdea({ scope: portfolioScope, idea });
    setMarket({ symbol: ticker, timeframe: market.timeframe });
    setSymbolDraft(ticker);
    setOptionExpiry(idea.contract ? { market: `${projectId}:${deckId}:${ticker}`, expiry: idea.contract.expiration.slice(0, 10) } : undefined);
    setView('options');
  };
  const optionsCard = workspace === 'designer' ? card : forecastCard;
  const optionsSurface = projectId && optionsCard ? <OptionsWorkbench
    key={optionsMarket + ':' + optionsCard.id + ':' + (activePlan?.planId || evidenceIdea?.proposalId || '') + ':' + (activePlan?.revision || '')}
    active={isOptionsOpen} projectId={projectId} deckId={deckId} cardId={optionsCard.id}
    role={workspace === 'trading' ? 'trader' : workspace}
    portfolioCardId={portfolioOwner || undefined} portfolioValue={optionsSizing?.equityUsd}
    optionsBuyingPower={optionsSizing?.optionsBuyingPowerUsd}
    count={workspace !== 'designer' && optionCount?.symbol === market.symbol && optionCount.timeframe === '1Day' &&
      optionCount.signedCount != null && optionCount.cutoff && optionCount.qualifiedVotes === optionCount.admittedVotes &&
      optionCount.qualifiedVotes > 0 ? { signedCount: optionCount.signedCount, cutoff: optionCount.cutoff } : undefined}
    symbol={market.symbol} symbolDraft={symbolDraft} onSymbolDraft={setSymbolDraft}
    onLoadSymbol={() => { setOpenedPlan(undefined); setSavedIdea(undefined); applyForecastMarket(); }}
    expiry={optionExpiry?.market === optionsMarket ? optionExpiry.expiry : undefined}
    onExpiry={expiry => setOptionExpiry({ market: optionsMarket, expiry })}
    plan={activePlan} initialIdea={evidenceIdea}
    onSavePlan={workspace === 'trading' && activePlan && onPersistPortfolio ? savePlan : undefined}
    onReturnToPortfolio={workspace === 'trading' ? () => setView('portfolio') : undefined} /> : null;
  if (workspace === 'designer') return <div data-testid="designer-options-workspace" className="trading-workspace flex h-full min-h-0 flex-col"
    style={{ background: DARK.bg, color: DARK.ink }}>{optionsSurface}</div>;
  if(workspace==='quant') return <div data-testid="quant-workspace" className="trading-workspace flex h-full min-h-0 flex-col"
    style={{ background: DARK.bg, color: DARK.ink }}>
    <header className="trading-toolbar">
      <nav aria-label="Quant views" role="tablist" className="trading-tabs">
        <button type="button" role="tab" aria-selected={quantView === 'candles'} onClick={() => setQuantView('candles')}>Candles</button>
        {optionsSurface && <button type="button" role="tab" aria-selected={quantOptions}
          onClick={() => setQuantView('options')}>Options</button>}
        <button type="button" role="tab" aria-selected={quantView === 'risk'} onClick={() => setQuantView('risk')}>Risk</button>
      </nav>
    </header>
    {quantOptions && <details className="quant-portfolio-plans"><summary>Open Portfolio plan</summary>
      <PortfolioPlans records={records} onOpen={openPlan} error={portfolioRecords?.error} />
    </details>}
    <div hidden={quantView !== 'candles'} className="trading-forecast-section">{forecastSurface}</div>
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
        <button type="button" role="tab" aria-selected={view === 'forecast'} onClick={() => setView('forecast')}>Forecast</button>
        {optionsSurface && <button type="button" role="tab" aria-selected={view === 'options'}
          onClick={() => setView('options')}>Options</button>}
      </nav>
      <div className="trading-toolbar-actions">
        {view === 'portfolio' && <button type="button" style={button} onClick={() => setReadRevision(value => value + 1)}>Refresh portfolio</button>}
        {showingChart ? <button type="button" style={button} aria-label={fullscreen ? 'Exit Fullscreen' : 'Fullscreen'} onClick={() => setFullscreen(value => !value)}>&#9974;</button> : null}
      </div>
    </header>
    {view !== 'forecast' && view !== 'options' && <div className="flex shrink-0 items-center gap-2 border-b px-2 py-1" style={border}>
      <button type="button" disabled={!state?.commands.paperOpeningBuy?.available}
        aria-expanded={paperTicket} onClick={()=>setPaperTicket(value=>!value)}
        style={{ ...button, color: GREEN, opacity: state?.commands.paperOpeningBuy?.available?1:.6, fontSize: 13 }}>Enter trade</button>
      <button type="button" disabled style={{ ...button, color: RED, opacity: .6, fontSize: 13 }}>Exit trade</button>
      {showingChart && view === 'portfolio' ? <button type="button" style={button} onClick={showPortfolio}>Back</button> : null}
      {showingChart && selectedJob ? <span>{selectedJob.symbol}</span> : null}
      {stateError ? <span role="alert" style={{ color: RED, fontSize: 12 }}>Connection unavailable</span> : null}
    </div>}
    {view!=='forecast'&&view!=='options'&&paperTicket&&projectId&&state?.commands.paperOpeningBuy?.available&&
      <PaperOpeningOrder scope={{projectId,deckId,cardId}} symbol={market.symbol} onReceipt={()=>setReadRevision(value=>value+1)}/>}
    {view === 'ticker' && (!chartSymbol || !market.timeframe) ? <form className="trading-market-controls" onSubmit={event => { event.preventDefault(); if (symbolDraft.trim()) setMarket(value => ({ ...value, symbol: symbolDraft.trim().toUpperCase() })); }}>
      <label>Ticker<input aria-label="Trading ticker" required maxLength={32} value={symbolDraft} onChange={event => setSymbolDraft(event.target.value.toUpperCase())} /></label>
      <button type="submit">Load ticker</button>
      <label>Timeframe<select aria-label="Trading timeframe" value={market.timeframe} onChange={event => setMarket(value => ({ ...value, timeframe: event.target.value as ChartTimeframe }))}>
        {!market.timeframe && <option value="" disabled>Select timeframe</option>}{Object.keys(CHART_INTERVALS).map(value => <option key={value}>{value}</option>)}</select></label>
    </form> : null}
    <main hidden={view === 'options'} className={'trading-layout min-h-0 flex-1' + (showingChart ? ' trading-layout-chart' : '') + (view === 'forecast' ? ' trading-layout-forecast' : '')}>
      <section aria-label={showingChart ? 'Market chart' : view === 'portfolio' ? 'Portfolio' : view === 'forecast' ? 'Forecast' : 'Journal'} className={'trading-content relative min-h-0 flex-1 ' + (view === 'forecast' ? 'trading-forecast-content' : 'overflow-auto')}>
        <div hidden={!showingChart} className="trading-main-chart">
          {chartSymbol && chartTimeframe ? <TVChart key={`${chartSymbol}:${chartTimeframe}`} symbol={chartSymbol} timeframe={chartTimeframe} locked={!!selectedJob} /> : <p>Choose a ticker and supported timeframe to open its chart.</p>}
        </div>
        {view === 'forecast' && <div className="trading-forecast-section">
          {forecastSurface}
        </div>}
        {!showingChart && view === 'portfolio' ? <div className="grid gap-3 p-3" data-testid="trading-portfolio">
          <div className="portfolio-overview">
            {state?.allocation && <PortfolioAllocationPanel overview allocation={state.allocation} positions={state.positions}
              onSave={onSaveConfiguration ? policy => onSaveConfiguration({
                schemaVersion: 'trading.card.v1', trading: { ...settings, allocationPolicy: policy },
              }) : undefined} />}
            {state && !state.allocation && <dl aria-label="Broker capital" className="trading-plan-terms">
              {([['Equity', state.portfolio.portfolioValueUsd], ['Cash balance', state.portfolio.cashUsd],
                ['Buying power', state.portfolio.buyingPowerUsd]] as const).map(([label, value]) =>
                <div key={label}><dt>{label}</dt><dd>{money(value)}</dd></div>)}
            </dl>}
            <PortfolioExposureMap key={'exposure:'+portfolioScope} positions={state?.connection.status === 'available' ? state.positions : undefined}
              orders={state?.workingOrders} plans={records}
              cash={state?.portfolio.cashUsd} observedAt={state?.connection.fetchedAt} />
          </div>
          <section aria-label="Broker positions and orders">
            <h3>Broker positions</h3>
            {state?.positions.length ? state.positions.map(position => <div key={position.instrumentId || position.symbol}>
              {position.symbol} · {position.side} {position.quantity} · {money(position.marketValueUsd)} market value
            </div>) : <p className="options-status">{state?.connection.status === 'available' ? 'No open positions.' : 'Broker positions unavailable.'}</p>}
            <h3>Working orders</h3>
            {state?.workingOrders?.length ? state.workingOrders.map(order => <div key={order.orderId}>
              {order.symbol} · {order.side} {order.quantity ?? "—"}{order.limitPrice == null ? "" : " at " + money(order.limitPrice)} · {order.status} · {order.filledQuantity ?? "—"} filled
            </div>) : <p className="options-status">{state?.workingOrders ? 'No working orders.' : 'Working orders unavailable.'}</p>}
          </section>
          {projectId && <AnalystPicks key={'picks:'+portfolioScope} projectId={projectId} deckId={deckId} cardId={analystCardId}
            plans={records} onPlan={onPersistPortfolio ? showPickPlan : undefined} />}
          <PortfolioPlans records={records} availableCash={state?.allocation?.availableUnreservedCashUsd}
            onSave={projectId && portfolioOwner && onPersistPortfolio ? savePlan : undefined} onOpen={openPlan}
            onPaper={state?.commands.paperOpeningBuy?.available ? plan => setPaperPlan({ scope: portfolioScope, plan }) : undefined}
            onWatch={ticker => { setEvidenceSymbol(ticker); setEvidenceOpen(true); }}
            focusedPlanId={pickedPlan}
            error={portfolioRecords?.scope === portfolioScope ? portfolioRecords.error : undefined} />
          {projectId && paperPlan?.scope === portfolioScope && state?.commands.paperOpeningBuy?.available &&
            <PaperPlanOrder key={paperPlan.plan.planId + ':' + paperPlan.plan.revision} scope={{ projectId, deckId, cardId: portfolioOwner }}
              plan={paperPlan.plan} onReceipt={() => setReadRevision(value => value + 1)} onDismiss={() => setPaperPlan(undefined)} />}
          {optionsSizing && <OptionsSizingGuide guidance={optionsSizing} onSave={onSaveConfiguration ? optionsSizingPercent => {
            onSaveConfiguration({ schemaVersion: 'trading.card.v1', trading: { ...settings, optionsSizingPercent } });
          } : undefined} />}
          {projectId && optionsCard && <details open={evidenceOpen} onToggle={event => setEvidenceOpen(event.currentTarget.open)}><summary>Saved proposal evidence</summary>
            <form className="options-controls" onSubmit={event => {
              event.preventDefault();
              setEvidenceSymbol(String(new FormData(event.currentTarget).get('evidenceSymbol') || '').trim().toUpperCase());
            }}>
              <label>Evidence ticker<input name="evidenceSymbol" defaultValue={evidenceSymbol || market.symbol} maxLength={32} /></label>
              <button type="submit">Find proposals</button>
            </form>
            <OptionsIdeas active={view === 'portfolio' && evidenceOpen} projectId={projectId} deckId={deckId} cardId={optionsCard.id}
              symbol={evidenceSymbol || market.symbol} refresh={readRevision} onOpen={openEvidenceIdea} />
          </details>}
          <div className="flex gap-2">
            <button type="button" style={button} aria-pressed={!history} onClick={() => setHistory(false)}>Open</button>
            <button type="button" style={button} aria-pressed={history} onClick={() => setHistory(true)}>Closed</button>
          </div>
          <div aria-label="Trades" data-testid="active-trade-job-grid" className="trading-chart-grid">
            {visibleJobs.map(job => <article key={job.jobId} className="rounded-lg border overflow-hidden" style={border}>
              <button type="button" data-testid={'trade-job-' + job.jobId} className="w-full text-left" style={button} onClick={() => openJob(job)}>
                <strong>{job.symbol}</strong> · {job.action} {money(job.market.currentPrice)}
              </button>
              <div className="trading-tile-chart">
                <LazyTradeChart symbol={job.symbol} timeframe={timeframe} />
                <button type="button" className="trading-chart-open" aria-label={'Open ' + job.symbol + ' chart'} onClick={() => openJob(job)} />
              </div>
              <div className="flex justify-between px-3 py-2 text-xs"><span>{job.position?.side} {job.position?.quantity}</span><span>{money(job.position?.unrealizedPnlUsd ?? job.realizedPnlUsd)}</span></div>
            </article>)}
          </div>
          <div className="grid grid-cols-2 gap-2">
            {([
              ['P/L', state?.portfolio.dailyPnlUsd],
              ['Daily equity change', state?.portfolio.dailyEquityChangeUsd],
              ['Unrealized', state?.portfolio.totalUnrealizedPnlUsd], ['Drawdown', state?.portfolio.maxDrawdownUsd],
            ] as const).filter(([, value]) => value != null).map(([label, value]) => <div key={label} className="rounded-xl border p-3" style={border}><span style={{ color: MUTED }}>{label}</span><div>{money(value)}</div></div>)}
          </div>
          {state?.portfolio.equityCurve.length ? <div className="rounded-xl border p-3" style={border}><span>Equity</span><EquityChart points={state.portfolio.equityCurve} /></div> : null}
          {card ? <dl className="trading-plan-terms">
            <div><dt>Budget</dt><dd>{money(settings.paperBudgetUsd)}</dd></div>
            <div><dt>Risk/reward</dt><dd>{settings.minimumRiskReward}</dd></div>
          </dl> : null}
          {!!state?.researchDecisions.length && <details><summary>Archived research decisions</summary>
            {state.researchDecisions.map(decision => <DecisionEvidence key={decision.decisionId} decision={decision} />)}
          </details>}
          {!!jobs.length && <details><summary>Trade plans and evidence</summary>{jobs.map(job => <article key={job.jobId} className="trading-plan">
            <button type="button" style={button} onClick={() => openJob(job)}>{job.symbol}</button>
            <PlanTerms job={job} />
            {job.decisions.map(decision => <DecisionEvidence key={decision.decisionId} decision={decision} />)}
            {job.events.filter(event => event.kind !== 'decision').map(event => <div key={event.eventId} className="border-t py-2 mt-2" style={{ borderColor: DARK.edge }}>
              <time style={{ color: MUTED, fontSize: 11 }}>{event.createdAt ? new Date(event.createdAt).toLocaleString() : ''}</time>
              <div>{event.action}</div><p>{event.summary}</p>
            </div>)}
            {job.fills.map(fill => <div key={fill.fillId} className="py-2">{fill.side} {fill.quantity} @ {money(fill.price)}</div>)}
          </article>)}</details>}
        </div> : view === 'journal' ? card?.runtime.kind === 'hermes' ? <>
        {projectId && portfolioOwner && state?.commands.paperOpeningBuy?.available && <PaperJournalReceipt
          key={portfolioScope} scope={{ projectId, deckId, cardId: portfolioOwner }} plans={records} />}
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
    {optionsSurface}
  </div>;
}
