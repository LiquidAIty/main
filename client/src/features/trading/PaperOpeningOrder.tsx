/**
 * Entity: Trading
 * Relationship: Sends and reads one explicitly entered opening-auction paper order over the authenticated Trading route.
 */
import React, { useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';

type Scope = {projectId:string;cardId:string;deckId:string};
type Receipt = {mode:'paper';orderId?:string;clientOrderId:string;status:string;symbol?:string;quantity?:number;
  limitPrice?:string;filledQuantity?:number;filledAt?:string|null};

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
