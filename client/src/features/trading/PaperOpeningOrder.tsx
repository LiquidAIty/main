/**
 * Entity: Trading
 * Relationship: Sends owner-entered paper orders and reads and manages retained broker executions.
 */
import { useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { optionMoney } from './OptionPayoff';

type Scope = {projectId:string;cardId:string;deckId:string};
type Receipt = {mode:'paper';orderId?:string;clientOrderId:string;status:string;symbol?:string;quantity?:number;
  limitPrice?:string;filledQuantity?:number;filledAt?:string|null;averageFillPrice?:string|null;legs?:Receipt[]};

export default function PaperOpeningOrder({scope, symbol, onReceipt}: {scope:Scope;symbol:string;onReceipt:()=>void}) {
  const [intent,setIntent] = useState(() => ({symbol,quantity:'1',limitPrice:'',requestId:crypto.randomUUID()}));
  const [attempted,setAttempted] = useState(false);
  const [pending,setPending] = useState(false);
  const [receipt,setReceipt] = useState<Receipt>();
  const [message,setMessage] = useState('');
  const send = async(readOnly:boolean) => {
    if (pending) return;
    setPending(true);
    setMessage('');
    if (!readOnly) setAttempted(true);
    try {
      const path = '/api/trading/paper-orders/opening';
      const response = await applicationFetch(readOnly?path+'/'+encodeURIComponent(intent.requestId)+'?'+new URLSearchParams(scope):path,
        readOnly?{credentials:'include'}:{credentials:'include',method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({...scope,...intent,quantity:Number(intent.quantity)})});
      const data = await response.json();
      if (!response.ok || data.mode!=='paper') throw new Error(data.error || data.detail || 'Paper order unavailable.');
      setReceipt(data);
      if(data.status!=='not_found')onReceipt();
    } catch(error) {
      setMessage(error instanceof Error?error.message:'Paper order unavailable.');
    } finally { setPending(false); }
  };
  return <form className="trading-market-controls" aria-label="Paper opening order" onSubmit={event=>{event.preventDefault();void send(false);}}>
    <label>Paper ticker<input required maxLength={15} value={intent.symbol} disabled={attempted}
      onChange={event=>setIntent({...intent,symbol:event.target.value.toUpperCase()})}/></label>
    <label>Shares<input required type="number" min="1" step="1" value={intent.quantity} disabled={attempted}
      onChange={event=>setIntent({...intent,quantity:event.target.value})}/></label>
    <label>Limit price<input required type="number" min="0.0001" step="any" value={intent.limitPrice} disabled={attempted}
      onChange={event=>setIntent({...intent,limitPrice:event.target.value})}/></label>
    <button type="submit" disabled={pending||!!receipt?.orderId}>{attempted?'Retry same paper buy':'Queue paper buy at open'}</button>
    {attempted&&<button type="button" disabled={pending} onClick={()=>void send(true)}>Read paper order</button>}
    {attempted&&<p>Request <code>{intent.requestId}</code></p>}
    {message&&<p role="alert">{message}</p>}
    {receipt&&<p role="status">{receipt.symbol||intent.symbol} · {receipt.status.replaceAll('_',' ')}
      {receipt.quantity!=null?` · ${receipt.quantity} shares · limit $${receipt.limitPrice} · ${receipt.filledQuantity} filled`:''}
      {receipt.orderId&&<> · Broker order <code>{receipt.orderId}</code></>}</p>}
  </form>;
}

type ExecutionRead = {
  lifecycleStatus?: string;
  entry: Receipt | null;
  additions?: Receipt[];
  closes: Receipt[];
  openQuantity?: number;
  nextCloseRequestId?: string | null;
  realizedPnlBeforeFeesUsd?: number | null;
  paperBot?: { action: string; signedCount?: number | null } | null;
  executedPlan?: {
    thesis: string; entryConditions: string; exitConditions: string; invalidation: string;
    allocationUsd: number; riskBudgetUsd: number; count?: { signedCount?: number | null; cutoff?: string };
    evidenceRefs?: string[];
  };
};

export function PaperExecutionOrder({ scope, executionId, onReceipt, onDismiss }: {
  scope: Scope; executionId: string; onReceipt: () => void; onDismiss: () => void;
}) {
  const [execution, setExecution] = useState<ExecutionRead>();
  const [quantity, setQuantity] = useState('');
  const [limitPrice, setLimitPrice] = useState('');
  const [version, setVersion] = useState(0);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState<{ quantity: number; limitPrice: string; requestId: string }>();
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
        setQuantity(previous => previous || String(body.openQuantity || ''));
      }
    }).catch(reason => {
      if (!controller.signal.aborted) setError(reason.message);
    });
    return () => controller.abort();
  }, [executionId, query, version]);
  async function close() {
    if (busy || (!attempt && !execution?.nextCloseRequestId)) return;
    const ticket = attempt ?? { quantity: Number(quantity), limitPrice, requestId: execution!.nextCloseRequestId! };
    setAttempt(ticket);
    setBusy(true);
    setError('');
    try {
      const response = await applicationFetch(path + '/close', {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...scope, executionId, ...ticket }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || 'Paper exit unavailable.');
      setAttempt(undefined);
      setVersion(value => value + 1);
      onReceipt();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Paper exit unavailable.');
    } finally {
      setBusy(false);
    }
  }
  const receipts = execution?.entry ? [execution.entry, ...(execution.additions ?? []), ...execution.closes] : [];
  const plan = execution?.executedPlan;
  return <section className="trading-plan" aria-label="Paper execution">
    <header><strong>{execution?.entry?.symbol ?? 'Paper order'}</strong>
      <button type="button" onClick={onDismiss}>Dismiss</button></header>
    {execution && <p>{execution.lifecycleStatus?.replaceAll('_', ' ')} · {execution.openQuantity ?? 0} open
      {execution.realizedPnlBeforeFeesUsd != null && <> · {optionMoney(execution.realizedPnlBeforeFeesUsd)} realized before fees</>}</p>}
    {receipts.map(order => <p key={order.orderId ?? order.clientOrderId}>{order.status.replaceAll('_', ' ')} · {order.filledQuantity ?? 0} filled
      {order.limitPrice && <> · {optionMoney(Number(order.limitPrice))} limit</>}</p>)}
    {execution?.paperBot && <p>Strategy {execution.paperBot.action} · Count {execution.paperBot.signedCount ?? 'unavailable'}</p>}
    {plan && <details><summary>Executed plan</summary>
      <p>{plan.thesis}</p>
      <dl className="trading-plan-terms">
        <div><dt>Allocation</dt><dd>{optionMoney(plan.allocationUsd)}</dd></div>
        <div><dt>Risk budget</dt><dd>{optionMoney(plan.riskBudgetUsd)}</dd></div>
        <div><dt>Entry</dt><dd>{plan.entryConditions}</dd></div>
        <div><dt>Exit</dt><dd>{plan.exitConditions}</dd></div>
        <div><dt>Invalidation</dt><dd>{plan.invalidation}</dd></div>
        {plan.count?.signedCount != null && <div><dt>Entry Count</dt><dd>{plan.count.signedCount} · {plan.count.cutoff}</dd></div>}
      </dl>
      {!!plan.evidenceRefs?.length && <ul>{plan.evidenceRefs.map(ref => <li key={ref}>{ref}</li>)}</ul>}
    </details>}
    <button type="button" disabled={busy} onClick={() => setVersion(value => value + 1)}>Refresh order</button>
    {(execution?.nextCloseRequestId || attempt) && <form className="trading-market-controls" onSubmit={event => {
      event.preventDefault();
      void close();
    }}>
      <label>Quantity<input type="number" min="1" step="1" required value={quantity} disabled={!!attempt}
        onChange={event => setQuantity(event.target.value)} /></label>
      <label>Limit price<input type="number" step="any" required value={limitPrice} disabled={!!attempt}
        onChange={event => setLimitPrice(event.target.value)} /></label>
      <button type="submit" disabled={busy}>{attempt ? 'Retry same close' : 'Submit paper close'}</button>
    </form>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
