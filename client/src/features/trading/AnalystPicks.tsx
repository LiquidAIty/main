/**
 * Entity: Trading
 * Relationship: Runs the saved Analyst's bounded Jev stock scan and shows its actual price and forecast evidence beside Portfolio plans.
 */
import { useEffect, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { optionMoney } from './OptionPayoff';
import type { PortfolioPlan } from './PortfolioPlans';

export type CandidatePick = {
  symbol:string; status:string; reason?:string; cutoff:string; forecastId?:string;
  marketData?:{feed:string};
  normalized?:{outcome?:string; probabilities?:Record<string,number>};
  history?:{timestamp:string;close:number}[]; evidenceRefs?:string[];
  sector?:string; cik?:string; peerCount?:number;
  native?:{verdict?:{probabilities?:Record<string,number>};attractiveness?:{score:number};
    sufficiency?:{choice:string};horizonDriver?:{choice:string}};
};
type Basket = {benchmark:string; timeframe:string;horizon:number;cutoff:string|null;candidates:CandidatePick[];
  objective?:string; forecastId?:string; shortlist?:string[]; peerCount?:number};

function PriceSparkline({ bars }: { bars: {timestamp:string;close:number}[] }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const surface = canvas.current;
    const context = surface?.getContext('2d');
    if (!surface || !context || bars.length < 2) return;
    const low = Math.min(...bars.map(bar=>bar.close)), high = Math.max(...bars.map(bar=>bar.close));
    context.clearRect(0,0,surface.width,surface.height);
    context.strokeStyle = bars.at(-1)!.close >= bars[0].close ? '#79d0bd' : '#e3919a';
    context.lineWidth = 2;
    context.beginPath();
    bars.forEach((bar,index) => {
      const x = 2 + index * (surface.width - 4) / (bars.length - 1);
      const y = high === low ? surface.height / 2 : 2 + (high - bar.close) * (surface.height - 4) / (high - low);
      if (index) context.lineTo(x,y);
      else context.moveTo(x,y);
    });
    context.stroke();
  },[bars]);
  return bars.length>=2?<canvas ref={canvas} width="110" height="32" role="img" aria-label={bars.length+' observed closes'} />:
    <span>Price history unavailable</span>;
}

export function AnalystPicks({projectId,deckId,cardId,plans,onPlan}: {
  projectId:string; deckId:string; cardId?:string; plans:PortfolioPlan[];
  onPlan?:(pick:CandidatePick,basket:Basket)=>Promise<void>;
}) {
  const watch = plans.find(plan=>plan.kind==='sleeve'&&plan.draft.status==='OPEN')?.draft.watch ?? [];
  const [symbols,setSymbols]=useState<string>();
  const [benchmark,setBenchmark]=useState('SPY');
  const [timeframe,setTimeframe]=useState('1Day');
  const [horizon,setHorizon]=useState('5');
  const [basket,setBasket]=useState<Basket>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [showInputs,setShowInputs]=useState(false);
  const [selected,setSelected]=useState<string>();
  const planFor = (symbol:string) => {
    const matches=plans.filter(plan=>plan.kind==='plan'&&plan.draft.symbol===symbol);
    return matches.length===1?matches[0]:undefined;
  };
  const candidates=(symbols??watch.join(', ')).split(/[\s,]+/).filter(Boolean).map(ticker=>ticker.toUpperCase());
  const scan=async(fundamentals=false)=>{
    if (!cardId || busy) return;
    setBusy(true);setError('');
    try {
      const evidenceRefs=Object.fromEntries(candidates.map(ticker=>[ticker,(planFor(ticker)?.draft.sourceRefs??[]).slice(0,12)]));
      const response=await applicationFetch('/api/trading/forecast',{method:'POST',credentials:'include',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({projectId,deckId,cardId,symbol:benchmark,benchmark,timeframe:fundamentals?'1Day':timeframe,
          horizon:fundamentals?undefined:Number(horizon),candidates,component:fundamentals?'jev.fundamental':'jev.relative',
          operation:'current',evidenceRefs:fundamentals?undefined:evidenceRefs})});
      const data=await response.json();
      if (!response.ok || !Array.isArray(data.candidates)) throw new Error(data.error||data.detail||'Scan unavailable.');
      setBasket(data);
      setShowInputs(false);
      setSelected(undefined);
    }catch(failure){setError(failure instanceof Error?failure.message:'Scan unavailable.');}
    finally {setBusy(false);}
  };
  return <section className="portfolio-plans" aria-label="Analyst Picks">
    <header><h3>Analyst Picks</h3>{cardId&&<button type="button" aria-expanded={showInputs}
      onClick={()=>setShowInputs(!showInputs)}>{showInputs?'Hide scan setup':'Scan setup'}</button>}</header>
    {cardId&&showInputs&&<form className="portfolio-plan-form" onSubmit={event=>{event.preventDefault();void scan();}}>
      <label>Candidate symbols<input value={symbols??watch.join(', ')} onChange={event=>setSymbols(event.target.value)}
        maxLength={100} required /></label>
      <label>Benchmark<input value={benchmark} onChange={event=>setBenchmark(event.target.value.toUpperCase())} maxLength={12} required /></label>
      <label>Timeframe<select value={timeframe} onChange={event=>setTimeframe(event.target.value)}>
        {['1Hour','2Hour','4Hour','1Day','1Week'].map(frame=><option key={frame}>{frame}</option>)}
      </select></label>
      <label>Horizon in bars<input type="number" min="1" max="64" value={horizon} onChange={event=>setHorizon(event.target.value)} required /></label>
      <div>
        <button type="submit" disabled={busy||candidates.length<2||candidates.length>8}>{busy?'Reading Jev…':'Scan relative returns'}</button>
        <button type="button" disabled={busy||!benchmark||candidates.length<2||candidates.length>8}
          onClick={()=>void scan(true)}>Screen fundamentals</button>
      </div>
    </form>}
    {!cardId&&<p>Analyst forecasting is unavailable without its saved model grant.</p>}
    {error&&<p role="alert">{error}</p>}
    {basket&&<>
      <p>{basket.benchmark} · {basket.timeframe} · {basket.objective ?? (basket.horizon+' bars')} · {basket.cutoff??'Common cutoff unavailable'}</p>
      {basket.shortlist&&<p>{basket.shortlist.length?'Shortlist · '+basket.shortlist.join(', '):'No candidates selected'}
        {' · '+(basket.peerCount??0)+' comparable issuers'}</p>}
      {basket.candidates.map(pick=>{
        const bars=pick.history?.filter(bar=>Number.isFinite(bar.close)&&bar.close>0)??[];
        const last=bars.at(-1),first=bars[0],plan=planFor(pick.symbol);
        return <article key={pick.symbol} className="portfolio-plan-row">
          <div><strong>{pick.symbol}</strong>{pick.sector&&<small>{pick.sector}</small>}{plan&&<small>{plan.draft.title}</small>}
            <small>{pick.normalized?.outcome?.replaceAll('_',' ') || (pick.status==='error'?'ERROR':'NEEDS DATA')}</small></div>
          <div><PriceSparkline bars={bars} />{last&&first&&<small>{optionMoney(last.close)} · {((last.close/first.close-1)*100).toFixed(1)}%
            {' · '}{pick.marketData?.feed?.toUpperCase()} {first.timestamp.slice(0,10)}–{last.timestamp.slice(0,10)}</small>}</div>
          {onPlan&&pick.forecastId&&<button type="button" onClick={()=>void onPlan(pick,basket)
            .catch(failure=>setError(failure.message))}>Open Portfolio plan</button>}
          <button type="button" aria-expanded={selected===pick.symbol}
            onClick={()=>setSelected(selected===pick.symbol?undefined:pick.symbol)}>Evidence</button>
          {selected===pick.symbol&&<section className="portfolio-plan-wide" aria-label={pick.symbol+' forecast evidence'}>
            {pick.reason&&<p>{pick.reason}</p>}
            {pick.cik&&<p>CIK {pick.cik} · {pick.peerCount} peers</p>}
            {pick.native?.attractiveness&&<p>Attractiveness {pick.native.attractiveness.score.toFixed(2)}
              {pick.native.sufficiency&&' · '+pick.native.sufficiency.choice+' evidence'}</p>}
            {pick.native?.horizonDriver&&<p>Review catalyst · {pick.native.horizonDriver.choice}</p>}
            {plan?.draft.thesis&&<p>{plan.draft.thesis}</p>}
            {pick.normalized?.probabilities&&<p>{Object.entries(pick.normalized.probabilities).map(([label,value])=>
              label+' '+(value*100).toFixed(1)+'%').join(' · ')}</p>}
            {pick.forecastId&&<p>Forecast <code>{pick.forecastId}</code></p>}
            {basket.forecastId&&<p>Screen receipt <code>{basket.forecastId}</code></p>}
            {(pick.evidenceRefs??[]).map(ref=><p key={ref}>{ref}</p>)}
          </section>}
        </article>;
      })}
    </>}
  </section>;
}
