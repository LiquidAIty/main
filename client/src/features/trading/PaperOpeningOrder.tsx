/**
 * Entity: Trading
 * Relationship: Displays the broker execution and retained forecast validation for the selected trade.
 */
import { useEffect, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { QualifiedForwardChart } from './ForecastWorkbench';
import { optionMoney } from './OptionPayoff';
import type { TradeCountResult } from './TradeCountPanel';

type Scope = {projectId:string;cardId:string;deckId:string};
type CountMode = 'with_count' | 'without_count';
type Receipt = {mode:'paper';orderId?:string;clientOrderId:string;status:string;symbol?:string;quantity?:number;
  limitPrice?:string;stopPrice?:string|null;filledQuantity?:number;filledAt?:string|null;averageFillPrice?:string|null;legs?:Receipt[]};

type ExecutionRead = {
  lifecycleStatus?: string;
  legacyExitLevels?: { stopPrice?: number; takeProfitPrice?: number };
  entry: Receipt | null;
  additions?: Receipt[];
  closes: Receipt[];
  openQuantity?: number;
  realizedPnlBeforeFeesUsd?: number | null;
  paperBot?: { action: string | null } | null;
  operationalForecasts?: Array<{ forecastId: string; component: string; timeframe: string; horizon: number;
    cutoff: string; normalized?: { predictedReturn?: number; outcome?: string; direction?: string; variance?: number } }>;
  forecastEvidence?: Array<{ timeframe: string | null; horizon: number | null; cutoff: string | null; count: number | null;
    votes: Array<{ component: string; configurationId: string; vote: -1 | 0 | 1 }>;
    sizeEvidence: Array<{ component: string; configurationId: string; use: string; value: number | number[]; units: string }>;
    unavailableModels: string[]; supporting: number; opposing: number; neutral: number;
    hasVotingEvidence?: boolean; management?: string }>;
  adaptiveForecasts?: { countMode: CountMode; members: Array<{ configurationId: string; component: string; state: string; qualified: boolean;
    vote: number | null; validationStatus?: string; native?: { label?: string; value?: unknown } }>;
    validations: Array<{ forecastId: string; component: string; status: string; through?: string; recordedAt?: string;
      originalVote?: number | null; reason?: string; outcomes: Array<{use:string;status:string;measurement?:{
        score?:number;actual?:unknown;prediction?:unknown}}>}>;
    countHistory: Array<{ recordedAt: string; evidence: Array<{count:number;participating:number}>}>;
    validationUnavailable?: string; refreshUnavailable?: string };
  qualifiedForwardChart?: QualifiedForwardChart | null;
  executedPlan?: {
    thesis?: string; entryConditions?: string; exitConditions?: string; invalidation?: string;
    allocationUsd?: number; tradeCount?: TradeCountResult;
  };
};

export function PaperExecutionOrder({ scope, executionId, onDismiss, onFocusForecasts, liveForecastReview=false, onForecastSnapshot }: {
  scope: Scope; executionId: string; onDismiss: () => void; onFocusForecasts?: (chart: QualifiedForwardChart|null)=>void;
  liveForecastReview?: boolean; onForecastSnapshot?: (chart: QualifiedForwardChart|null)=>void;
}) {
  const [execution, setExecution] = useState<ExecutionRead>();
  const [version, setVersion] = useState(0);
  const [error, setError] = useState('');
  const [savingPreference, setSavingPreference] = useState(false);
  const [preferenceError, setPreferenceError] = useState('');
  const snapshot = useRef(onForecastSnapshot);
  snapshot.current = onForecastSnapshot;
  const query = new URLSearchParams(scope).toString();
  const path = '/api/trading/paper-orders/executions';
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
        setExecution(body);setError('');
        if(liveForecastReview){
          const chart=body.qualifiedForwardChart;
          const group=chart&&body.forecastEvidence?.find(row=>row.timeframe===chart.timeframe&&row.horizon===chart.targets.length);
          snapshot.current?.(chart?{...chart,count:group?.count,supporting:group?.supporting,
            opposing:group?.opposing,neutral:group?.neutral}:null);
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
  const canEditPreference = ['PENDING','PARTIAL_FILL','FILLED'].includes(execution?.lifecycleStatus??'');
  const savePreference = async(changes: {countMode:CountMode}|{configurationId:string;enabled:boolean}) => {
    setSavingPreference(true);setPreferenceError('');
    try {
      const response = await applicationFetch(path+'/forecast-preference',{
        method:'POST',credentials:'include',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...scope,executionId,...changes}),
      });
      if(!response.ok){
        const body = await response.json();
        throw new Error(body.error||'Forecast preference could not be saved.');
      }
      setVersion(value=>value+1);
    }catch(reason){
      setPreferenceError(reason instanceof Error ? reason.message : String(reason));
    }finally{
      setSavingPreference(false);
    }
  };
  const voteLabel = (value: number) => value > 0 ? '+' + value : value.toString();
  return <section className="trading-plan" aria-label={liveForecastReview?'Review Trade':'Paper execution'}>
    <header><strong>{execution?.entry?.symbol ?? 'Paper order'}</strong>
      <button type="button" onClick={onDismiss}>Dismiss</button></header>
    {execution && <p>{execution.lifecycleStatus?.replaceAll('_', ' ')} · {execution.openQuantity ?? 0} open
      {execution.realizedPnlBeforeFeesUsd != null && <> · {optionMoney(execution.realizedPnlBeforeFeesUsd)} realized before fees</>}</p>}
    {receipts.map(order => <p key={order.orderId ?? order.clientOrderId}>{order.status.replaceAll('_', ' ')} · {order.filledQuantity ?? 0} filled
      {order.limitPrice && <> · {optionMoney(Number(order.limitPrice))} limit</>}
      {order.stopPrice && <> · {optionMoney(Number(order.stopPrice))} stop</>}</p>)}
    {legacyLevels && Object.keys(legacyLevels).length > 0 && <p>
      Legacy exit intent unconfirmed
      {legacyLevels.stopPrice != null && <> · {optionMoney(legacyLevels.stopPrice)} stop level</>}
      {legacyLevels.takeProfitPrice != null && <> · {optionMoney(legacyLevels.takeProfitPrice)} target level</>}
    </p>}
    {execution?.paperBot && <p>Strategy {execution.paperBot.action}</p>}
    {!execution?.forecastEvidence?.length&&plan?.tradeCount?.count != null && <p>Archived Trade Count {plan.tradeCount.count}</p>}
    {(forwardChart||execution?.adaptiveForecasts)&&onFocusForecasts&&!liveForecastReview&&<button type="button" onClick={()=>{
      const group=forwardChart&&execution?.forecastEvidence?.find(row=>row.timeframe===forwardChart.timeframe&&row.horizon===forwardChart.targets.length);
      onFocusForecasts(forwardChart?{...forwardChart,count:group?.count,supporting:group?.supporting,
                       opposing:group?.opposing,neutral:group?.neutral}:null);
    }}>Review Trade</button>}
    {execution?.forecastEvidence?.map(group => <section key={group.timeframe + '/' + group.horizon} aria-label="Qualified forecast evidence">
      <p><strong>Count {group.count == null ? 'unavailable' : voteLabel(group.count)}</strong>{group.horizon!=null&&' · '+group.horizon+' × '+group.timeframe}
        {group.hasVotingEvidence===false&&' · No qualified models voting'}{group.management&&' · '+group.management}</p>
      {group.votes.map(vote => <p key={vote.configurationId}>{vote.component} · {voteLabel(vote.vote)}</p>)}
      {group.sizeEvidence.map(item => <p key={item.configurationId + item.use}>
        Size · {item.component} · {(Array.isArray(item.value) ? item.value : [item.value])
          .map(value => value.toLocaleString(undefined,{maximumSignificantDigits:4})).join(', ')} {item.units}
      </p>)}
      {group.unavailableModels.length > 0 && <p>Unavailable · {group.unavailableModels.join(', ')}</p>}
    </section>)}
    {liveForecastReview&&execution?.adaptiveForecasts&&<details>
      <summary>Model selection and validation history</summary>
      <label>Paper management <select value={execution.adaptiveForecasts.countMode}
        disabled={!canEditPreference||savingPreference}
        onChange={event=>void savePreference({countMode:event.currentTarget.value==='without_count'?'without_count':'with_count'})}>
        <option value="with_count">With Count</option>
        <option value="without_count">Without Count</option>
      </select></label>
      {preferenceError&&<p role="alert">{preferenceError}</p>}
      {execution.adaptiveForecasts.members.map(model=><p key={model.configurationId}>
        <label><input type="checkbox" checked={model.qualified&&!['INVALIDATED','DISABLED'].includes(model.state)}
          disabled={!canEditPreference||savingPreference||!model.qualified||model.state==='INVALIDATED'}
          onChange={event=>void savePreference({configurationId:model.configurationId,enabled:event.currentTarget.checked})}/>
          {model.component}</label> · {model.state.replaceAll('_',' ').toLowerCase()}
        {model.vote!=null&&' · '+voteLabel(model.vote)}
        {model.validationStatus&&' · '+model.validationStatus.replaceAll('_',' ').toLowerCase()}
        {model.native?.label&&' · '+model.native.label}
      </p>)}
      {execution.adaptiveForecasts.validations.map(validation=><details key={validation.forecastId+'/'+(validation.recordedAt??validation.through??validation.status)}>
        <summary>{validation.component} · {validation.through??validation.status}</summary>
        {validation.originalVote!=null&&<p>Original vote {voteLabel(validation.originalVote)}</p>}
        {validation.reason&&<p>{validation.reason}</p>}
        {validation.outcomes.map(outcome=><p key={outcome.use}>{outcome.use} · {outcome.status}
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
