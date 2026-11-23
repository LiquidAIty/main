/**
 * Entity: Trading
 * Relationship: Sends and reads owner-entered paper orders for an opening auction or an exact Portfolio revision.
 */
import React, { useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { optionMoney } from './OptionPayoff';
import type { PortfolioPlan } from './PortfolioPlans';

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

type PlanRead = { entry: Receipt | null; closes: Receipt[]; openQuantity?: number; nextCloseRequestId?: string | null;
  managementStatus?: string; lifecycleStatus?: string;
  realizedPnlBeforeFeesUsd?: number | null; closedTradeId?: string;
  rollingJev?: {component:string;status:string;cutoff?:string;choice?:string;reason?:string;forecastId:string;
    qualification?:string;admitted:boolean;vote?:number;previous?:{cutoff:string;choice:string}}[];
  paperBot?: { action: string; signedCount?: number | null; cutoff?: string; reason?: string | null } | null };

const portfolioOrderPath = (scope: Scope, plan: PortfolioPlan) =>
  `/api/trading/paper-orders/portfolio/${encodeURIComponent(plan.planId)}/${plan.revision}?${new URLSearchParams(scope)}`;

export function PaperJournalReceipt({ scope, plans }: { scope: Scope; plans: PortfolioPlan[] }) {
  const [selection, setSelection] = useState('');
  const [result, setResult] = useState<{ label: string; receipt?: PlanRead; error?: string }>();
  const [pending, setPending] = useState(false);
  const plan = plans.find(item => item.planId === selection && item.kind === 'plan');
  const read = async () => {
    if (!plan || pending) return;
    setPending(true);
    try {
      const response = await applicationFetch(portfolioOrderPath(scope, plan), { credentials: 'include' });
      const body = await response.json();
      if (!response.ok || body.mode !== 'paper') throw new Error(body.error || 'Broker receipt unavailable.');
      setResult({ label: plan.draft.title, receipt: body });
    } catch (error) {
      setResult({ label: plan.draft.title, error: error instanceof Error ? error.message : 'Broker receipt unavailable.' });
    } finally { setPending(false); }
  };
  return <details className="trading-plan"><summary>Paper broker receipts</summary>
    <label>Portfolio plan <select value={selection} onChange={event => { setSelection(event.target.value); setResult(undefined); }} disabled={pending}>
      <option value="">Select a plan</option>
      {plans.filter(item => item.kind === 'plan').map(item => <option key={item.planId} value={item.planId}>
        {item.draft.title} · Revision {item.revision}
      </option>)}
    </select></label>
    <button type="button" disabled={!plan || pending} onClick={() => void read()}>Read receipts</button>
    {result?.error && <p role="alert">{result.error}</p>}
    {result?.receipt && <div role="status"><strong>{result.label}</strong>
      {result.receipt.entry ? <>
        <p>{result.receipt.lifecycleStatus && `${result.receipt.lifecycleStatus.replaceAll('_', ' ')} · `}{result.receipt.openQuantity} units open</p>
        {[result.receipt.entry, ...result.receipt.closes].map(order => <p key={order.orderId}>
          {order.status} · {order.filledQuantity} filled · {order.orderId}
        </p>)}
        {result.receipt.realizedPnlBeforeFeesUsd != null && <p>{optionMoney(result.receipt.realizedPnlBeforeFeesUsd)} realized before fees</p>}
        {result.receipt.closedTradeId && <p>Closed trade <code>{result.receipt.closedTradeId}</code></p>}
      </> : <p>No broker entry for this revision.</p>}
    </div>}
  </details>;
}

export function PaperPlanOrder({ scope, plan, onReceipt, onDismiss }: {
  scope: Scope; plan: PortfolioPlan; onReceipt: () => void; onDismiss: () => void;
}) {
  const options = plan.draft.options;
  const operands = options ? [...options.legs, ...(options.hedge ? [options.hedge] : [])] : [];
  const gcd = (a: number, b: number): number => b ? gcd(b, a % b) : a;
  const units = operands.reduce((count, leg) => gcd(count, leg.quantity), 0);
  const [quantity, setQuantity] = useState(String(units || plan.assessment?.quantity || ''));
  const [action, setAction] = useState<'open' | 'close'>('open');
  const [side, setSide] = useState<'buy' | 'sell'>('buy');
  const [limit, setLimit] = useState('');
  const [requestId, setRequestId] = useState(() => crypto.randomUUID());
  const [receipt, setReceipt] = useState<Receipt>();
  const [readback, setReadback] = useState<PlanRead>();
  const [pending, setPending] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [error, setError] = useState('');
  const staleEntry = action === 'open' && !!options && plan.quotePreflight?.status !== 'indicative';
  const endpoint = '/api/trading/paper-orders/portfolio';
  const submit = async (readOnly: boolean) => {
    if (pending) return;
    setPending(true);
    setError('');
    try {
      const path = readOnly ? portfolioOrderPath(scope, plan) : endpoint;
      const response = await applicationFetch(path, readOnly ? { credentials: 'include' } : { credentials: 'include', method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...scope, planId: plan.planId, revision: plan.revision,
          action, quantity: Number(quantity), limitPrice: limit, requestId: action === 'close' ? readback?.nextCloseRequestId : requestId,
          side: options ? null : side }) });
      const body = await response.json();
      if (!response.ok || body.mode !== 'paper') throw new Error(body.error || body.detail || 'Paper order unavailable.');
      if (readOnly) {
        setReadback(body);
        if ((action === 'open' && body.entry) || (action === 'close' && body.nextCloseRequestId !== readback?.nextCloseRequestId)) {
          setUncertain(false);
          setReceipt(undefined);
        }
      }
      else { setReceipt(body); setUncertain(false); }
      onReceipt();
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Paper order unavailable.';
      if (!readOnly) setUncertain(/unconfirmed|network|fetch|502|503/i.test(message));
      setError(message);
    } finally { setPending(false); }
  };
  return <form className="trading-market-controls" aria-label="Portfolio paper order" onSubmit={event => { event.preventDefault(); void submit(false); }}>
    <strong>{plan.draft.title} · Revision {plan.revision}</strong>
    <label>Action<select value={action} disabled={pending || uncertain} onChange={event => {
      setAction(event.target.value as 'open' | 'close'); setReceipt(undefined); setRequestId(crypto.randomUUID());
    }}><option value="open">Enter</option><option value="close">Close or reduce</option></select></label>
    {!options && <label>Side<select value={side} disabled={pending || uncertain}
      onChange={event => setSide(event.target.value as 'buy' | 'sell')}><option value="buy">Buy</option><option value="sell">Sell</option></select></label>}
    <label>{options ? 'Contracts / strategy units' : 'Shares'}<input required type="number" min="1" step="1" value={quantity}
      disabled={pending || uncertain || (!!options && action === 'open')} onChange={event => setQuantity(event.target.value)} /></label>
    <label>{operands.length > 1 ? 'Net limit (debit + / credit −)' : 'Limit price'}<input required type="number" step="any" value={limit}
      disabled={pending || uncertain} onChange={event => setLimit(event.target.value)} /></label>
    {options && <small>{operands.map(leg => leg.contract).join(' · ')}{action === 'open' && plan.quotePreflight ? ` · Quotes ${plan.quotePreflight.status}` : ''}</small>}
    {!options && action === 'open' && plan.draft.stopPrice != null && <small>
      Broker bracket · stop {optionMoney(plan.draft.stopPrice)} · take profit {optionMoney(plan.draft.takeProfitPrice)}
    </small>}
    {staleEntry && <small>Refresh the chain and save the same plan in Options to price an entry.</small>}
    <button type="submit" disabled={pending || !!receipt || (!uncertain && (staleEntry || (action === 'close' && !readback?.nextCloseRequestId)))}>
      {uncertain ? 'Retry same paper order' : action === 'open' ? 'Submit paper entry' : 'Submit paper close'}
    </button>
    <button type="button" disabled={pending} onClick={() => void submit(true)}>Read broker orders</button>
    <button type="button" disabled={pending} onClick={onDismiss}>Dismiss</button>
    {error && <p role="alert">{error}</p>}
    {receipt && <p role="status">{receipt.status.replaceAll('_', ' ')} · {receipt.filledQuantity ?? 0} filled · {receipt.orderId}</p>}
    {readback && <p role="status">{readback.entry ? `${readback.lifecycleStatus?.replaceAll('_', ' ') ?? readback.entry.status} · ${readback.entry.filledQuantity ?? 0} filled · ${readback.openQuantity ?? '—'} units open · ${readback.closes.length} closing orders${readback.realizedPnlBeforeFeesUsd != null ? ` · ${optionMoney(readback.realizedPnlBeforeFeesUsd)} realized before fees` : ''}` : 'No broker entry for this revision.'}</p>}
    {readback?.paperBot && <p role="status">RSI · {readback.paperBot.action.replaceAll('_', ' ')} · Count {readback.paperBot.signedCount ?? 'unavailable'}
      {readback.paperBot.cutoff && <> · {readback.paperBot.cutoff}</>}{readback.paperBot.reason && <> · {readback.paperBot.reason}</>}</p>}
    {!!readback?.rollingJev?.length && <details><summary>Position forecasts</summary>
      {readback.rollingJev.map(row=><p key={row.forecastId}>
        {row.component} · {row.status} · {row.choice?.replaceAll('_',' ') ?? 'Unavailable'} · {row.cutoff}
        {row.previous&&<> · Previously {row.previous.choice?.replaceAll('_',' ')} ({row.previous.cutoff})</>}
        {' · '}{row.qualification ?? 'Qualification unavailable'} · Count {row.admitted ? row.vote : 'excluded'}
        {row.reason&&<> · {row.reason}</>} · <code>{row.forecastId}</code>
      </p>)}
    </details>}
    {readback?.closedTradeId && <p>Closed trade <code>{readback.closedTradeId}</code></p>}
    {readback?.managementStatus === 'broker_position_mismatch' && <p role="alert">Broker holdings differ from the order fills. Check broker activity for an assignment, exercise, or other adjustment.</p>}
    {readback?.managementStatus === 'expiry_requires_broker_review' && <p role="alert">The contracts have passed expiry. Check broker exercise and settlement activity.</p>}
    {readback?.managementStatus === 'broker_protection_active' && <p role="status">The broker’s stop and take-profit orders manage this position. Clear the working protection at the broker before closing manually.</p>}
  </form>;
}
