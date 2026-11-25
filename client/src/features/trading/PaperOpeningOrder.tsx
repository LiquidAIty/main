/**
 * Entity: Trading
 * Relationship: Displays the selected broker execution and its recorded terms in the Portfolio.
 */
import { useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { optionMoney } from './OptionPayoff';
import type { TradeCountResult } from './TradeCountPanel';

type Scope = {projectId:string;cardId:string;deckId:string};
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
  tradeCount?: TradeCountResult | null;
  operationalForecasts?: Array<{ forecastId: string; component: string; timeframe: string; horizon: number;
    cutoff: string; normalized?: { predictedReturn?: number; outcome?: string; direction?: string; variance?: number } }>;
  executedPlan?: {
    thesis?: string; entryConditions?: string; exitConditions?: string; invalidation?: string;
    allocationUsd?: number; tradeCount?: TradeCountResult;
  };
};

export function PaperExecutionOrder({ scope, executionId, onDismiss }: {
  scope: Scope; executionId: string; onDismiss: () => void;
}) {
  const [execution, setExecution] = useState<ExecutionRead>();
  const [version, setVersion] = useState(0);
  const [error, setError] = useState('');
  const query = new URLSearchParams(scope).toString();
  const path = '/api/trading/paper-orders/executions';
  useEffect(() => {
    const controller = new AbortController();
    void applicationFetch(path + '/' + encodeURIComponent(executionId) + '?' + query,
      { credentials: 'include', signal: controller.signal }).then(async response => {
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || 'Broker receipt unavailable.');
      if (!controller.signal.aborted) {
        setExecution(body);
        setError('');
      }
    }).catch(reason => {
      if (!controller.signal.aborted) setError(reason.message);
    });
    return () => controller.abort();
  }, [executionId, query, version]);
  const receipts = execution?.entry ? [execution.entry, ...(execution.additions ?? []), ...execution.closes] : [];
  const plan = execution?.executedPlan;
  const count = execution?.tradeCount ?? plan?.tradeCount;
  const legacyLevels = execution?.legacyExitLevels;
  return <section className="trading-plan" aria-label="Paper execution">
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
    {count?.count != null && <p>Trade Count {count.count}</p>}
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
