/**
 * Entity: Trading
 * Relationship: Displays ticker mandates, assigned lots, observed orders, position value changes, allocation and closed results in Portfolio.
 */
import {useEffect,useState} from 'react';
import {applicationFetch} from '../../lib/applicationApi';
import type {TradingSettings,TradingState} from './tradingState';

type Assignment = {assignmentId:string;strategy:string;sleeve:string;status:string;openQuantity?:number|null;
  oneShare?:boolean;quantity?:number;filledQuantity?:number;entryOrder?:{status:string};exitOrders?:{status:string}[];
  lastDecision?:string;nextOpen?:string;
  budgetUsd?:number|null;reservedShares?:number|null;reservedCashUsd?:number|null;error?:string;
  riskAdmission?:{reason?:string;permittedLossUsd?:number|null;plannedStressLossUsd?:number|null;
    requestedStressLossUsd?:number|null;gapBeyondStop?:string}};
type Mandate = {tickerId:string;symbol:string;status:string;thesis:string;direction:string;assignments:Assignment[];
  tradingPerformance?:{netProfit?:number|null;grossPnlBeforeFeesUsd?:number|null};
  assignmentCount?:number;
  holdings:{status:string;brokerShares?:number|null;coverEligibleShares?:number|null;discretionarySellableShares?:number|null;
    brokerUnrealizedUsd?:number|null;accountCommittedUsd?:number|null;
    designatedCoreShares?:number|null;availableCashUsd?:number|null;cashCollateralUsd?:number|null}};
const money=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:2});
const usd=(value?:number|null)=>value==null?'—':money.format(value);
const label=(value:string)=>value.replaceAll('_',' ');

export default function TickerPortfolio({projectId,deckId,cardId,accounts,settings,refresh}:{
  projectId:string;deckId:string;cardId:string;accounts?:TradingState['paperAccounts'];settings?:TradingSettings;refresh:number;
}) {
  const [symbol,select]=useState('');
  const [tickers,setTickers]=useState<Mandate[]>();
  const [active,setActive]=useState<Mandate>();
  const [error,setError]=useState('');
  useEffect(()=>{
    const controller=new AbortController();
    const params=new URLSearchParams({projectId,deckId,cardId});
    setError(''); setTickers(undefined); setActive(undefined);
    async function read(){
      const response=await applicationFetch('/api/trading/tickers?'+params,{credentials:'include',signal:controller.signal});
      const body=await response.json();
      if(!response.ok)throw new Error(body.error||'Ticker portfolio unavailable.');
      const list:Mandate[]=body.tickers;
      if(controller.signal.aborted)return;
      setTickers(list);
      const selected=list.find(row=>row.symbol===symbol)??list[0];
      if(!selected)return;
      params.set('symbol',selected.symbol);
      const detail=await applicationFetch('/api/trading/tickers?'+params,{credentials:'include',signal:controller.signal});
      const item=await detail.json();
      if(!detail.ok)throw new Error(item.error||'Ticker holdings unavailable.');
      if(!controller.signal.aborted)setActive(item);
    }
    void read().catch(cause=>{if(!controller.signal.aborted)setError(String(cause.message||cause));});
    return ()=>controller.abort();
  },[projectId,deckId,cardId,symbol,refresh]);
  const scalpCeiling=settings?.strategyParameters.scalp_budget;
  return <section aria-label="Ticker portfolio">
    {settings&&<dl className="portfolio-capital" aria-label="Saved paper limits">
      <div><dt>Main paper ceiling</dt><dd>{usd(settings.paperBudgetUsd)}</dd></div>
      <div><dt>Scalp paper ceiling</dt><dd>{usd(typeof scalpCeiling==='number'?scalpCeiling:null)}</dd></div>
      <div><dt>Maximum planned loss per assignment</dt><dd>{settings.maxPlanLossPercent}% of its budget</dd></div>
    </dl>}
    {accounts&&<dl className="portfolio-capital" aria-label="Paper accounts">
      {([['Main · stock and options',accounts.core],['Short scalper',accounts.scalp]] as const).map(([name,account])=>
        <div key={name}><dt>{name}</dt><dd>{account.status==='available'?
          <>{usd(account.buyingPowerUsd)} buying power · ••••{account.accountEnding}</>:
          account.reason==='separate_paper_credentials_missing'?'Awaiting separate paper keys':'Account unavailable'}</dd></div>)}
    </dl>}
    <h3>Ticker investments</h3>
    {error?<p role="alert">{error}</p>:!tickers?<p role="status">Reading ticker plans…</p>:!tickers.length?
      <p className="options-status">No submitted ticker plans.</p>:<>
        <label>Ticker <select value={active?.symbol??(tickers.find(row=>row.symbol===symbol)?.symbol??tickers[0].symbol)}
          onChange={event=>select(event.target.value)}>
          {tickers.map(row=><option key={row.tickerId} value={row.symbol}>{row.symbol} · {label(row.status)}</option>)}
        </select></label>
        {active&&<>
          <p>{active.thesis}</p>
          <dl className="portfolio-capital">
            <div><dt>Shares held</dt><dd>{active.holdings.brokerShares??'—'}</dd></div>
            <div><dt>Protected stock</dt><dd>{active.holdings.designatedCoreShares??'—'}</dd></div>
            <div><dt>Available to sell</dt><dd>{active.holdings.discretionarySellableShares??'—'}</dd></div>
            <div><dt>Cash pledged for options</dt><dd>{usd(active.holdings.cashCollateralUsd)}</dd></div>
            <div><dt>Unreserved cash</dt><dd>{usd(active.holdings.availableCashUsd)}</dd></div>
            <div><dt>Account committed</dt><dd>{usd(active.holdings.accountCommittedUsd)}</dd></div>
            <div><dt>Position unrealized P&amp;L</dt><dd>{usd(active.holdings.brokerUnrealizedUsd)}</dd></div>
            <div><dt>Closed assignment P&amp;L before fees</dt><dd>{usd(active.tradingPerformance?.grossPnlBeforeFeesUsd)}</dd></div>
            <div><dt>Closed assignment net P&amp;L</dt><dd>{usd(active.tradingPerformance?.netProfit)}</dd></div>
          </dl>
          {!!active.assignments.length&&<div className="options-table-wrap"><table className="options-table">
            <thead><tr><th>Assignment</th><th>Status</th><th>Budget</th><th>Loss estimate / limit</th><th>Filled and open</th><th>Reserved shares</th></tr></thead>
            <tbody>{active.assignments.map(row=>{
              const risk=row.riskAdmission;
              const reason=row.error||risk?.reason||row.lastDecision;
              const order=row.exitOrders?.at(-1)??row.entryOrder;
              return <tr key={row.assignmentId}><th>{label(row.strategy)}</th>
                <td>{label(row.status)}{reason&&<small> · {label(reason)}</small>}
                  {order&&<small> · Order {label(order.status)}</small>}
                  {row.status==='waiting_for_entry'&&row.nextOpen&&<small> · {new Date(row.nextOpen).toLocaleString()}</small>}
                </td><td>{usd(row.budgetUsd)}</td>
                <td>{risk?.permittedLossUsd!=null?<>{usd(risk.plannedStressLossUsd??risk.requestedStressLossUsd)} / {usd(risk.permittedLossUsd)}
                  {risk.gapBeyondStop==='uncapped'&&<small> · gaps can exceed stop</small>}</>:'—'}</td>
                <td>{row.oneShare?'1 assigned · ':''}{row.filledQuantity??'—'} filled · {row.openQuantity??'—'} open</td>
                <td>{row.reservedShares??'—'}</td></tr>;
            })}</tbody>
          </table></div>}
        </>}
      </>}
  </section>;
}
