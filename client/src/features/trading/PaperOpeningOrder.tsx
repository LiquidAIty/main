/**
 * Entity: Trading
 * Relationship: Reviews pinned forecast and broker evidence and submits an explicitly sized paper close against the selected execution's current broker receipt.
 */
import { useEffect, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { QualifiedForwardChart } from './ForecastWorkbench';
import { CountEvidence, type CountDiagnostics, type CountGroup, type CountReview } from './CountEvidence';
import { optionMoney } from './OptionPayoff';

type Scope = {projectId:string;cardId:string;deckId:string};
type Receipt = {mode:'paper';orderId?:string;clientOrderId:string;status:string;symbol?:string;quantity?:number;
  limitPrice?:string;timeInForce?:string;stopPrice?:string|null;filledQuantity?:number;filledAt?:string|null;averageFillPrice?:string|null;legs?:Receipt[]};

type ExecutionRead = {
  mode?: 'paper';
  assetClass?: 'equity' | 'option';
  nextCloseRequestId?: string|null;
  managementStatus?: string;
  observedProtection?:{observedAt:string;linkedStops:Receipt[];workingQuantity:number;withoutObservedWorkingStop:number};
  lifecycleStatus?: string;
  legacyExitLevels?: { stopPrice?: number; takeProfitPrice?: number };
  entry: Receipt | null;
  additions?: Receipt[];
  closes: Receipt[];
  openQuantity?: number;
  realizedPnlBeforeFeesUsd?: number | null;
  paperBot?: { action: string | null } | null;
  nativePyramidSizing?: CountGroup['openingSize'];
  operationalForecasts?: Array<{ forecastId: string; component: string; timeframe: string; horizon: number;
    cutoff: string; normalized?: { predictedReturn?: number; outcome?: string; direction?: string; variance?: number } }>;
  forecastEvidence?: Array<CountGroup & { scoringVersion?: string;
    votes: Array<{ component: string; configurationId: string; vote: -1 | 0 | 1; fitFactor: number; contribution: number }>;
    sizeEvidence: Array<{ component: string; configurationId: string; use: string; value: number | number[]; units: string }>;
    unavailableModels: string[]; supporting: number; opposing: number; neutral: number;
    hasVotingEvidence?: boolean; management?: string }>;
  adaptiveForecasts?: { members: Array<{ configurationId: string; component: string; state: string; fitFactor: number; resolved: number;
    vote: number | null; validationStatus?: string; native?: { label?: string; value?: unknown } }>;
    validations: Array<{ forecastId: string; component: string; status: string; through?: string; recordedAt?: string;
      originalVote?: number | null; reason?: string; outcomes: Array<{use:string;measurement?:{
        rawFit?:number;actual?:unknown;prediction?:unknown}}>}>;
    countHistory: Array<{ recordedAt: string; evidence: Array<{count:number;participating:number}>}>;
    countDiagnostics?: CountDiagnostics; tradingDecisions?: CountReview['management'];
    validationUnavailable?: string; refreshUnavailable?: string };
  qualifiedForwardChart?: QualifiedForwardChart | null;
  executedPlan?: {
    entryForecastEvidence?: CountGroup[]; quantity?: number; countEntrySizing?:CountGroup['openingSize'];
    thesis?: string; entryConditions?: string; exitConditions?: string; invalidation?: string;
    allocationUsd?: number; baseInvestmentUsd?:number; strategy?:string; strategyReplayRunId?:string;
    qualificationRunId?:string; qualificationCutoff?:string; countManagement?:CountGroup['countManagement'];
  };
};

function countReview(execution: ExecutionRead): CountReview {
  return {
    diagnostics: execution.adaptiveForecasts?.countDiagnostics,
    entry: execution.executedPlan?.entryForecastEvidence && { groups: execution.executedPlan.entryForecastEvidence,
      quantity: execution.entry?.quantity ?? execution.executedPlan.quantity,sizing:execution.executedPlan.countEntrySizing },
    management: execution.adaptiveForecasts?.tradingDecisions?.filter(event=>Array.isArray(event.forecastEvidence)),
  };
}

function reviewChart(execution: ExecutionRead): QualifiedForwardChart | null {
  const chart = execution.qualifiedForwardChart;
  if (!chart) return null;
  const group = execution.forecastEvidence?.find(row => row.timeframe === chart.timeframe &&
    row.horizon === chart.targets.length && row.cutoff && Date.parse(row.cutoff) === Date.parse(chart.cutoff));
  return { ...chart, count: group?.count, supporting: group?.supporting, opposing: group?.opposing, neutral: group?.neutral,
    countEvidence: group, countReview: countReview(execution) };
}

export function PaperExecutionOrder({ scope, executionId, onDismiss, onFocusForecasts, liveForecastReview=false, onForecastSnapshot }: {
  scope: Scope; executionId: string; onDismiss: () => void; onFocusForecasts?: (chart: QualifiedForwardChart|null)=>void;
  liveForecastReview?: boolean; onForecastSnapshot?: (chart: QualifiedForwardChart|null)=>void;
}) {
  const [execution, setExecution] = useState<ExecutionRead>();
  const [version, setVersion] = useState(0);
  const [error, setError] = useState('');
  const [selectedCountCandle, setSelectedCountCandle] = useState<number|null>(null);
  const [closeQty,setCloseQty]=useState('');
  const [closePrice,setClosePrice]=useState('');
  const [closeTiming,setCloseTiming]=useState<'day'|'opg'>('day');
  const [sending,setSending]=useState(false);
  const submitting=useRef(false);
  const [ack,setAck]=useState<{id:string;message:string}>();
  const [closeError,setCloseError]=useState('');
  const [receiptScope,setReceiptScope]=useState('');
  const snapshot = useRef(onForecastSnapshot);
  snapshot.current = onForecastSnapshot;
  const query = new URLSearchParams(scope).toString();
  const path = '/api/trading/paper-orders/executions';
  const scopeKey=query+'/'+executionId;
  useEffect(()=>{setCloseQty('');setClosePrice('');setCloseTiming('day');setAck(undefined);setCloseError('');},[scopeKey]);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>|undefined;
    let failures=0;
    const load=async()=>{
      try {
        const response=await applicationFetch(path+'/'+encodeURIComponent(executionId)+'?'+query,
          {credentials:'include',signal:controller.signal});
        const parsed=await response.json();
        if(!response.ok)throw new Error(parsed.error||'Broker receipt unavailable.');
        if(controller.signal.aborted)return;
        const body=parsed as ExecutionRead;
        failures=0;
        setExecution(body);setReceiptScope(query+'/'+executionId);setError('');
        if(liveForecastReview){
          snapshot.current?.(reviewChart(body));
          if(['PENDING','PARTIAL_FILL','FILLED'].includes(body.lifecycleStatus??''))timer=setTimeout(load,30_000);
        }
      }catch(reason){
        if(controller.signal.aborted)return;
        setError(reason instanceof Error?reason.message:String(reason));
        if(liveForecastReview&&++failures<3)timer=setTimeout(load,30_000);
      }
    };
    void load();
    return () => {controller.abort();clearTimeout(timer);};
  }, [executionId, query, version, liveForecastReview]);
  const receipts = execution?.entry ? [execution.entry, ...(execution.additions ?? []), ...execution.closes] : [];
  const plan = execution?.executedPlan;
  const legacyLevels = execution?.legacyExitLevels;
  const forwardChart = execution?.qualifiedForwardChart;
  const closeId=receiptScope===scopeKey&&execution?.mode==='paper'&&execution.entry?.mode==='paper'?execution.nextCloseRequestId:null;
  const qty=Number(closeQty);
  const validClose=!!closeId&&Number.isSafeInteger(qty)&&qty>0&&qty<=(execution?.openQuantity??0)&&
    /^\d+(\.\d+)?$/.test(closePrice)&&Number.isFinite(Number(closePrice))&&Number(closePrice)>0;
  async function closePosition(){
    if(!validClose||!closeId||submitting.current||ack?.id===closeId)return;
    submitting.current=true;setSending(true);setCloseError('');
    try{
      const response=await applicationFetch(path+'/close',{method:'POST',credentials:'include',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...scope,executionId,requestId:closeId,quantity:qty,limitPrice:closePrice,
          ...(execution?.assetClass==='equity'&&closeTiming==='opg'?{timeInForce:'opg'}:{})})});
      const order=await response.json();
      if(!response.ok)throw new Error(order.error||'The paper close could not be submitted.');
      setAck({id:closeId,message:'Paper close · '+String(order.status??'receipt returned').replaceAll('_',' ')});
      setCloseQty('');setClosePrice('');setVersion(v=>v+1);
    }catch(reason){
      setCloseError(reason instanceof Error?reason.message:'Paper close status unavailable.');
      setVersion(v=>v+1);
    }finally{submitting.current=false;setSending(false);}
  }
  const voteLabel = (value: number) => value > 0 ? '+' + Number(value.toFixed(3)) : Number(value.toFixed(3)).toString();
  return <section className="trading-plan" aria-label={liveForecastReview?'Review Trade':'Paper execution'}>
    <header className="paper-execution-heading"><strong>{execution?.entry?.symbol ?? 'Paper order'}</strong>
      <button type="button" onClick={onDismiss}>Dismiss</button></header>
    {execution && <p>Paper account · {execution.lifecycleStatus?.replaceAll('_', ' ')} · {execution.openQuantity==null?'Open quantity unavailable':execution.openQuantity+' open'}
      {execution.realizedPnlBeforeFeesUsd != null && <> · {optionMoney(execution.realizedPnlBeforeFeesUsd)} realized before fees</>}</p>}
    {liveForecastReview&&execution&&<p>{forwardChart?'Pinned forecast available for this execution.':
      'This execution has no retained forecast chart. Saved Count evidence appears below when available.'}</p>}
    {receipts.map(order => <p key={order.orderId ?? order.clientOrderId}>{order.status.replaceAll('_', ' ')} · {order.filledQuantity ?? 0} filled
      {order.limitPrice && <> · {optionMoney(Number(order.limitPrice))} limit</>}
      {order.timeInForce==='opg' && <> · Opening auction</>}
      {order.stopPrice && <> · {optionMoney(Number(order.stopPrice))} stop</>}</p>)}
    {legacyLevels && Object.keys(legacyLevels).length > 0 && <p>
      Legacy exit intent unconfirmed
      {legacyLevels.stopPrice != null && <> · {optionMoney(legacyLevels.stopPrice)} stop level</>}
      {legacyLevels.takeProfitPrice != null && <> · {optionMoney(legacyLevels.takeProfitPrice)} target level</>}
    </p>}
    {execution?.paperBot?.action && <p>Strategy signal {execution.paperBot.action}</p>}
    {execution?.nativePyramidSizing && <p>Strategy add multiplier {execution.nativePyramidSizing.multiplier}
      {' · '}{execution.nativePyramidSizing.quantity} shares
      {execution.nativePyramidSizing.requestedInvestmentUsd!=null&&<> · {optionMoney(execution.nativePyramidSizing.requestedInvestmentUsd)}</>}</p>}
    {execution && !forwardChart && (execution.adaptiveForecasts || plan?.entryForecastEvidence) &&
      <CountEvidence group={execution.forecastEvidence?.[0]} selected={selectedCountCandle} onSelect={setSelectedCountCandle}
        review={countReview(execution)} />}
    {execution&&(forwardChart||execution.adaptiveForecasts)&&onFocusForecasts&&!liveForecastReview&&
      <button type="button" onClick={()=>onFocusForecasts(reviewChart(execution))}>Review Trade</button>}
    {execution?.forecastEvidence?.map(group => <section key={group.timeframe + '/' + group.horizon} aria-label="Confidence Count evidence">
      <p><strong>Next-candle Confidence Count {group.count == null ? 'unavailable' : voteLabel(group.count)}</strong>{group.horizon!=null&&' · '+group.horizon+' × '+group.timeframe}
        {group.hasVotingEvidence===false&&' · No current forecast evidence'}{group.management&&' · '+group.management}</p>
      {!!group.candles?.length && <details>
        <summary>Count by forecast candle</summary>
        {group.candles.map(candle=><p key={candle.target}>
          <time dateTime={candle.availableAfter}>{new Date(candle.availableAfter).toLocaleString()}</time>
          {' · '}{candle.count == null ? 'Unavailable' : voteLabel(candle.count)}
        </p>)}
      </details>}
      {group.votes.map(vote => <p key={vote.configurationId}>{vote.component} · Vote {voteLabel(vote.vote)}
        {' · Fit '+(100*vote.fitFactor).toLocaleString(undefined,{maximumFractionDigits:1})+'%'} · {voteLabel(vote.contribution)}</p>)}
      {group.sizeEvidence.map(item => <p key={item.configurationId + item.use}>
        Size · {item.component} · {(Array.isArray(item.value) ? item.value : [item.value])
          .map(value => value.toLocaleString(undefined,{maximumSignificantDigits:4})).join(', ')} {item.units}
      </p>)}
      {group.unavailableModels.length > 0 && <p>Unavailable · {group.unavailableModels.join(', ')}</p>}
    </section>)}
    {execution&&<section aria-label="Paper management">
      <h4>Paper management</h4>
      {execution.observedProtection&&<div><p>Broker-linked stops · {execution.observedProtection.workingQuantity} shares covered · {execution.observedProtection.withoutObservedWorkingStop} shares without an observed working stop · {new Date(execution.observedProtection.observedAt).toLocaleString()}</p>
        {execution.observedProtection.linkedStops.map(s=><p key={s.orderId}>{s.status} · {s.quantity} shares{s.stopPrice&&' · Stop '+optionMoney(Number(s.stopPrice))}</p>)}</div>}
      {execution.managementStatus&&<p>{execution.managementStatus.replaceAll('_',' ')}</p>}
      {!closeId&&!execution.managementStatus&&<p>This receipt has no available closing order.</p>}
      {closeId&&<form onSubmit={e=>{e.preventDefault();void closePosition();}} className="trading-market-controls">
        <label>Quantity to close <input type="number" min="1" max={execution.openQuantity} step="1" required value={closeQty}
          disabled={sending} onChange={e=>setCloseQty(e.target.value)}/></label>
        <label>Limit price <input type="number" min="0" step="any" required value={closePrice} disabled={sending}
          onChange={e=>setClosePrice(e.target.value)}/></label>
        {execution?.assetClass==='equity'&&<label>Order timing <select value={closeTiming} disabled={sending}
          onChange={e=>setCloseTiming(e.target.value==='opg'?'opg':'day')}>
          <option value="day">Regular session</option>
          <option value="opg">Opening auction</option>
        </select></label>}
        <button type="submit" disabled={!validClose||sending||ack?.id===closeId}>Submit paper close</button>
      </form>}
      {ack&&<p role="status">{ack.message}</p>}
      {closeError&&<p role="alert">{closeError}</p>}
      {plan?.qualificationRunId&&<p>Forecast configuration pinned at entry. Quant configures the next trade.</p>}
    </section>}
    {liveForecastReview&&execution?.adaptiveForecasts&&<details>
      <summary>Model fit and validation history</summary>
      {execution.adaptiveForecasts.members.map(model=><p key={model.configurationId}>
        {model.component} · {model.state.replaceAll('_',' ').toLowerCase()}
        {Number.isFinite(model.fitFactor)?' · Fit '+(100*model.fitFactor).toLocaleString(undefined,{maximumFractionDigits:1})+'%':' · Fitness unavailable'}
        {Number.isFinite(model.resolved)&&' · '+model.resolved+' observations'}
        {model.vote!=null&&' · '+voteLabel(model.vote)}
        {model.validationStatus&&' · '+model.validationStatus.replaceAll('_',' ').toLowerCase()}
        {model.native?.label&&' · '+model.native.label}
      </p>)}
      {execution.adaptiveForecasts.validations.map(validation=><details key={validation.forecastId+'/'+(validation.recordedAt??validation.through??validation.status)}>
        <summary>{validation.component} · {validation.through??validation.status}</summary>
        {validation.originalVote!=null&&<p>Original vote {voteLabel(validation.originalVote)}</p>}
        {validation.reason&&<p>{validation.reason}</p>}
        {validation.outcomes.map(outcome=><p key={outcome.use}>{outcome.use}
          {outcome.measurement&&<> · Forecast {JSON.stringify(outcome.measurement.prediction)}
            {' · Actual '}{JSON.stringify(outcome.measurement.actual)}</>}</p>)}
      </details>)}
      {execution.adaptiveForecasts.countHistory.map(event=><p key={event.recordedAt}>
        <time dateTime={event.recordedAt}>{event.recordedAt}</time> · {event.evidence.map(g=>voteLabel(g.count)).join(', ')}
      </p>)}
      {execution.adaptiveForecasts.validationUnavailable&&<p>{execution.adaptiveForecasts.validationUnavailable}</p>}
      {execution.adaptiveForecasts.refreshUnavailable&&<p>{execution.adaptiveForecasts.refreshUnavailable}</p>}
    </details>}
    {execution?.operationalForecasts?.map(forecast => <p key={forecast.forecastId}>
      {forecast.component} · {forecast.horizon} × {forecast.timeframe} · <time dateTime={forecast.cutoff}>{forecast.cutoff}</time>
      {forecast.normalized?.outcome && <> · {forecast.normalized.outcome}</>}
      {forecast.normalized?.direction && <> · {forecast.normalized.direction}</>}
      {forecast.normalized?.predictedReturn != null && <> · {forecast.normalized.predictedReturn.toLocaleString(undefined,
        {style:'percent', maximumFractionDigits:2})}</>}
    </p>)}
    {plan && <div>
      {plan.thesis && <p>{plan.thesis}</p>}
      <dl className="trading-plan-terms">
        {plan.strategy&&<div><dt>Selected strategy</dt><dd>{plan.strategy==='frogtrader'?'FrogTrader':plan.strategy.replaceAll('_',' ')}</dd></div>}
        {plan.strategyReplayRunId&&<div><dt>Pinned strategy backtest</dt><dd>{plan.strategyReplayRunId}</dd></div>}
        {plan.qualificationRunId&&<div><dt>Qualification run</dt><dd>{plan.qualificationRunId}</dd></div>}
        {plan.qualificationCutoff&&<div><dt>Qualified as of</dt><dd><time dateTime={plan.qualificationCutoff}>{plan.qualificationCutoff}</time></dd></div>}
        {plan.countManagement&&<div><dt>Confidence Count</dt><dd>{[
          plan.countManagement.entry&&'Entry',plan.countManagement.exit&&'Exits',plan.countManagement.pyramid&&'Pyramiding',
        ].filter(Boolean).join(' · ')||'Off'}</dd></div>}
        {plan.baseInvestmentUsd!=null&&<div><dt>Original base investment</dt><dd>{optionMoney(plan.baseInvestmentUsd)}</dd></div>}
        {plan.allocationUsd != null && <div><dt>Allocation</dt><dd>{optionMoney(plan.allocationUsd)}</dd></div>}
        {plan.entryConditions && <div><dt>Entry</dt><dd>{plan.entryConditions}</dd></div>}
        {plan.exitConditions && <div><dt>Exit</dt><dd>{plan.exitConditions}</dd></div>}
        {plan.invalidation && <div><dt>Invalidation</dt><dd>{plan.invalidation}</dd></div>}
      </dl>
    </div>}
    <button type="button" onClick={() => setVersion(value => value + 1)}>Refresh order</button>
    {error && <p role="alert">{error}</p>}
  </section>;
}
