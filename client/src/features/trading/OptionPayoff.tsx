/**
 * Entity: Trading
 * Relationship: Displays the calculated dollar payoff and interactive price-by-date scenarios for the active Options draft.
 */
import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import type { Forecast } from './KronosForecastPanel';

type Bounds = { netPremium: number; entryCost: number; maxLoss: number | null; maxProfit: number | null; breakevens: number[] };
type Point = { price: number; idea: number; combined: number | null };
type RiskTier = { name: string; lowPercent: number; highPercent: number | null; lowRiskUsd: number | null; highRiskUsd: number | null };
export type OptionsSizing = {
  percent: number; equityUsd: number | null; capacityUsd: number | null; optionsBuyingPowerUsd: number | null;
  netPremiumCostBasisUsd: number | null; brokerCollateralUsedUsd: number | null; riskTiers: RiskTier[];
};
export type OptionSizingImpact = {
  grossUnderlyingNotionalUsd: number | null; deltaEquivalentShares: number | null;
  underlying: string; expiryMonth: string; greeks: Record<string, number | null>; brokerCollateralUsd: number | null;
  riskTiers: Array<RiskTier & { lowContracts: number | null; highContracts: number | null }>;
  quantityScenarios: Array<{ quantity: number; netPremiumUsd: number; maxLossUsd: number | null }>;
  aboveOptionsGuide: boolean | null; aboveConcentratedRiskReference: boolean | null;
  relatedPlans?: Array<{ planId: string; title: string; symbol: string; sharedUnderlying: boolean; sharedSleeve: boolean }>;
};
export type Scenarios = {
  frontExpiry?:boolean;
  condor?: {putWidth:number;callWidth:number;multiplier:number;maxLoss:number;maxProfit:number}|null;
  rangeEvidence?: {completePaths:number;containment:number;terminalMean:number;expectedBreach:number;
    coveredWeight:number;independentSessions:number;touches:{strike:number;fraction:number}[];
    distribution:{p10:number;p90:number;unweighted:number[];empirical:number[]|null;persistence:number;realizedMove:number|null}}|null;
  idea: Bounds; combined: Bounds | null; curve: Point[];
  heatmap: { dates: string[]; rows: { price: number; values: number[] }[] } | null;
  heatmapReason?: string;
  sizingImpact?: OptionSizingImpact;
  forecastExpiry?: { model:string;lead:number;samples:number;completeRangeSamples:number;validTerminalSamples:number;
    terminalCloses?:number[];paths?:{date:string;close:number}[][];chart:Forecast|null;targets:string[];
    sampledLows:number[];sampledHighs:number[];
    positivePayoffs:number;touches:{right:'call'|'put';strike:number;observed:number;unknown:number}[] };
};
const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
export const optionMoney = (value?: number | null) => value == null ? '—' : usd.format(Math.abs(value) < .005 ? 0 : value);
const fraction = (value: number, total: number) => (value / total * 100).toFixed(2) + '%';

export function payoffAt(curve: Point[], price: number, field: 'idea' | 'combined') {
  const next = curve.findIndex(point => point.price >= price);
  const i = next<0?curve.length-1:Math.max(1,next);
  const left = curve[i - 1], right = curve[i];
  if (left[field] == null || right[field] == null) return null;
  return left[field] + (right[field] - left[field]) * (price - left.price) / (right.price - left.price);
}

type Handle = {strike:number; right:'call'|'put';side:'buy'|'sell';quantity:number};
export type Comparison={name:string;data:Scenarios;color:string;visible:boolean};
export default function OptionPayoff({data,spot,handles,price,onPrice,onStrike,focus,onFocus,selected,comparisons,onPin}:{
  data:Scenarios;spot?:number;handles:Handle[];price:number;onPrice:(value:number)=>void;
  focus:number;onFocus:(index:number)=>void;onStrike:(index:number,strike:number)=>void;
  selected?:ModeledCell;comparisons:Comparison[];
  onPin?:()=>void;
}){
  const svg=useRef<SVGSVGElement>(null);
  const [w,setWidth]=useState(760);
  const [windowRange,zoom]=useState<[number,number]>();
  const [preview,setPreview]=useState<number>();
  const action=useRef<{leg:number;anchor:number;low:number;high:number;moved:boolean}|undefined>(undefined);
  const clip=useId().replaceAll(':','');
  useEffect(()=>{
    if(!svg.current||typeof ResizeObserver==='undefined')return;
    const resize=new ResizeObserver(([entry])=>{if(entry.contentRect.width)setWidth(Math.max(345,Math.round(entry.contentRect.width)));});
    resize.observe(svg.current);return ()=>resize.disconnect();
  },[]);
  const risk=data.combined??data.idea, paths=data.forecastExpiry?.terminalCloses??[];
  const active=comparisons.filter(c=>c.visible);
  const keys=[...handles.map(h=>h.strike),...risk.breakevens,...(spot?[spot]:[]),
    ...active.flatMap(c=>[...(c.data.combined??c.data.idea).breakevens,...c.data.curve.slice(1,-1).map(p=>p.price)])];
  const a=Math.min(...keys),b=Math.max(...keys),pad=Math.max((b-a)*.27,(spot??a)*(handles.length>1?.0015:.008),.1);
  const [low,high]=windowRange??[Math.max(0,a-pad),b+pad];
  const height=248,left=w<510?58:74,right=w-16,top=45,bottom=height-26;
  const x=(p:number)=>left+(p-low)/(high-low)*(right-left);
  const coords=(e:React.PointerEvent)=>low+((e.clientX-svg.current!.getBoundingClientRect().left)*w/svg.current!.getBoundingClientRect().width-left)/(right-left)*(high-low);
  const field=(v:Scenarios)=>v.combined?'combined':'idea';
  const points=(v:Scenarios)=>[low,...v.curve.map(p=>p.price).filter(p=>p>low&&p<high),high].map(p=>[p,payoffAt(v.curve,p,field(v))!]);
  const main=points(data),others=active.map(c=>({...c,points:points(c.data)}));
  const col=selected?data.heatmap?.dates.indexOf(selected.date)??-1:-1;
  const early=col<0?[]:data.heatmap!.rows.filter(r=>r.price>=low&&r.price<=high).map(r=>[r.price,r.values[col]]);
  const values=[0,...[...main,...others.flatMap(c=>c.points),...early].map(p=>p[1])];
  const min=Math.min(...values),max=Math.max(...values),span=Math.max(.01,max-min);
  const y=(v:number)=>top+(max+span*.08-v)/(span*1.16)*(bottom-top);
  const line=(seq:number[][])=>seq.map(([p,v],i)=>(i?'L':'M')+x(p)+','+y(v)).join(' ');
  const fill=line(main)+' L'+right+','+y(0)+' H'+left+' Z';
  const probe=Math.min(high,Math.max(low,preview??price));
  const short=(n:number)=>Math.abs(n)>=10000?new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',notation:'compact',maximumFractionDigits:1}).format(n):optionMoney(n);
  const ticks=w<540?4:6;
  // Keep the handles apart even when distant forecast points compress all four strikes.
  const markerCenters=new Map<number,number>();
  const ordered=handles.map((h,i)=>({i,pos:x(h.strike)})).filter(r=>r.pos>=left&&r.pos<=right).sort((a,b)=>a.pos-b.pos);
  for(const parity of [0,1]){
    const lane=ordered.filter((_,i)=>i%2===parity);
    let last=left-70;
    lane.forEach(({i,pos},index)=>{
      last=Math.min(right-33-(lane.length-index-1)*69,Math.max(left+10,pos,last+69));
      markerCenters.set(i,last);
    });
  }
  const resize=(factor:number)=>{const center=(high+low)/2,half=(high-low)*factor/2;if(half>.01)zoom([Math.max(0,center-half),center+half]);};
  return <section className="studio-plot" aria-label="Strategy payoff">
    <div className="studio-tools"><b>{data.frontExpiry?'Front expiry estimate':'Expiration P/L'}</b>
      <output>{short(probe)} · {optionMoney(payoffAt(data.curve,probe,field(data)))}</output>
      <span className="studio-metrics-inline" aria-label="Strategy metrics">
        <span>{risk.entryCost<0?'Credit ':'Debit '}{optionMoney(Math.abs(risk.entryCost))}</span>
        {risk.netPremium!==risk.entryCost&&<span>Net {optionMoney(risk.netPremium)}</span>}
        <span>Max loss {risk.maxLoss==null?(data.frontExpiry?'Modeled':'Unbounded'):optionMoney(risk.maxLoss)}</span>
        <span>Max gain {risk.maxProfit==null?(data.frontExpiry?'Modeled':'Unbounded'):optionMoney(risk.maxProfit)}</span>
        <span>Breakeven {risk.breakevens.map(optionMoney).join(' / ')||'—'}</span>
      </span>
      {onPin&&<button aria-label="Pin current curve" title="Pin current curve" onClick={onPin}>Pin</button>}
      {early.length>0&&<span className="studio-date">{selected?.date}</span>}
      <div className="studio-spacer"/><button aria-label="Fit strategy" title="Fit strategy" onClick={()=>zoom(undefined)}>
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M2.25 5.25V2.25h3M8.75 2.25h3v3M11.75 8.75v3h-3M5.25 11.75h-3v-3" fill="none" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" /></svg></button>
      {!!paths.length&&<button onClick={()=>zoom([Math.max(0,Math.min(a,...paths)-pad),Math.max(b,...paths)+pad])}>Fit forecast</button>}
      <button aria-label="Zoom out" onClick={()=>resize(1.3)}>−</button><button aria-label="Zoom in" onClick={()=>resize(.74)}>+</button></div>
    <svg ref={svg} viewBox={'0 0 '+w+' '+height} aria-label="Expiration P/L by underlying price"
      onPointerDown={e=>{if(e.button!==0)return;const id=(e.target as Element).closest('[data-leg]')?.getAttribute('data-leg');
        const leg=id==null?-1:Number(id);if(leg>=0)onFocus(leg);action.current={leg,anchor:coords(e),low,high,moved:false};e.currentTarget.setPointerCapture(e.pointerId);}}
      onPointerLeave={()=>{if(!action.current)setPreview(undefined);}}
      onPointerMove={e=>{const p=coords(e),drag=action.current;
        if(!drag){setPreview(p);return;}
        if(!drag.moved&&Math.abs(p-drag.anchor)<(high-low)*.003)return;
        drag.moved=true;
        if(drag.leg>=0)setPreview(Math.max(0,p));
        else{const l=Math.max(0,low+drag.anchor-p);zoom([l,l+drag.high-drag.low]);}
      }}
      onPointerCancel={()=>{action.current=undefined;setPreview(undefined);}}
      onPointerUp={e=>{const drag=action.current;action.current=undefined;const p=coords(e);
        if(drag?.moved&&drag.leg>=0)onStrike(drag.leg,p);
        else if(!drag?.moved&&drag?.leg===-1)onPrice(Math.max(low,Math.min(high,p)));
        setPreview(undefined);}}>
      <defs><clipPath id={clip+'up'}><rect x={left} y={top} width={right-left} height={y(0)-top}/></clipPath>
        <clipPath id={clip+'down'}><rect x={left} y={y(0)} width={right-left} height={bottom-y(0)}/></clipPath></defs>
      {Array.from({length:ticks+1},(_,i)=>{const p=low+i*(high-low)/ticks;return <g key={i}>
        <line x1={x(p)} x2={x(p)} y1={top} y2={bottom} stroke="#20343e"/>
        <text x={x(p)} y={height-7} textAnchor={i===ticks?'end':i?'middle':'start'}>{short(p)}</text></g>})}
      {[...new Set([min,0,max])].filter(v=>!v||Math.abs(y(v)-y(0))>14).map(v=><g key={v}>
        <line x1={left} x2={right} y1={y(v)} y2={y(v)} stroke={v?'#29404a':'#82999e'} strokeDasharray={v?'3 5':undefined}/>
        <text x={left-6} y={y(v)+4} textAnchor="end">{short(v)}</text></g>)}
      {['#43e0b1','#f47d81'].map((color,i)=><g key={color} clipPath={'url(#'+clip+(i?'down':'up')+')'}>
        <path d={fill} fill={color} opacity=".16"/><path d={line(main)} fill="none" stroke={color} strokeWidth="2.6" strokeLinejoin="round"/></g>)}
      {data.combined&&<path d={line(points({...data,combined:null}))} stroke="#bbcbd4" fill="none" strokeDasharray="3 4"/>}
      {others.map((c,i)=><path key={i} d={line(c.points)} fill="none" stroke={c.color} strokeWidth="1.8"/>)}
      {!!early.length&&<path d={line(early)} stroke="#ffc35a" fill="none" strokeWidth="1.8"/>}
      {spot!=null&&spot>=low&&spot<=high&&<line x1={x(spot)} x2={x(spot)} y1={top} y2={bottom} stroke="#eee" strokeDasharray="2 4"><title>Underlying {optionMoney(spot)}</title></line>}
      {paths.filter(p=>p>=low&&p<=high).map((p,i)=><line key={i} x1={x(p)} x2={x(p)} y1={bottom-14} y2={bottom} stroke="#83b9ff" strokeWidth="3" opacity=".27"><title>Kronos close {optionMoney(p)}</title></line>)}
      {risk.breakevens.filter(p=>p>=low&&p<=high).map(p=><circle key={p} cx={x(p)} cy={y(0)} r="3.5" stroke="#ddd" fill="#0b1823"><title>Breakeven {optionMoney(p)}</title></circle>)}
      <line x1={x(probe)} x2={x(probe)} y1={top} y2={bottom} stroke="#90c9da" opacity=".45"/>
      <circle cx={x(probe)} cy={y(payoffAt(data.curve,probe,field(data))!)} r="3" fill="white"/>
      {handles.map((h,i)=>{
        const pos=x(h.strike);if(pos<left||pos>right)return null;
        const tint=h.side==='buy'?'#66d8bd':'#fd9292';
        const tab=markerCenters.get(i)!,ty=ordered.findIndex(v=>v.i===i)%2?32:11;
        return <g key={i} data-leg={i} tabIndex={0} role="button"
          aria-label={'Leg '+(i+1)+' '+h.side+' '+h.right+' '+h.strike}
          onKeyDown={e=>{if(e.key==='Enter')onFocus(i);if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();onStrike(i,e.key==='ArrowLeft'?-Infinity:Infinity);}}}>
          <path d={'M'+tab+' '+(ty+8)+' L'+pos+' '+top+' V'+bottom} fill="none" stroke={tint} opacity={focus===i?.82:.4} strokeDasharray="4 3"/>
          <line x1={pos} x2={pos} y1={ty+8} y2={bottom} stroke="transparent" strokeWidth={10}/>
          <rect x={tab-31} y={ty-9} width="62" height="18" rx="4" fill="#0c2029" stroke={tint} strokeOpacity={focus===i?1:.46}/>
          <text x={tab} y={ty+3.5} textAnchor="middle" style={{fill:tint}}>{h.side==='buy'?'+':'−'}{h.quantity}{h.right==='put'?'P':'C'} {h.strike}</text>
          <title>Drag to change the listed strike · {h.side} {h.quantity} {h.right} at {optionMoney(h.strike)}</title>
        </g>})}
    </svg>
  </section>;
}

export function OptionRiskComparison({ data, spot, allocation, portfolio, rationale, relatedPlans }: {
  data: Scenarios; spot?: number; allocation?: number; portfolio?: number; rationale?: string;
  relatedPlans?: OptionSizingImpact['relatedPlans'];
}) {
  const rows: [string, Bounds | null][] = [['Current strategy', data.idea]];
  if (data.combined) rows.push(['Current strategy + hedge', data.combined]);
  const entry = (data.combined ?? data.idea).entryCost;
  const shares = spot && entry > 0 ? Math.floor(entry / spot) : 0;
  if (spot && shares > 0) rows.push(['Underlying · ' + shares + ' shares', {
    netPremium: 0, entryCost: shares * spot, maxLoss: shares * spot, maxProfit: null, breakevens: [spot],
  }]);
  return <>
    <div className="options-table-wrap options-risk">
      <table className="options-table" aria-label="Strategy risk comparison"><thead><tr><th>Alternative</th><th>Net premium</th><th>Entry with costs</th>
        <th>Max loss</th><th>Max profit</th><th>Breakeven</th></tr></thead><tbody>
        {rows.map(([name, result]) => <tr key={name}><th scope="row">{name}</th>
          <td>{optionMoney(result ? result.netPremium : 0)}</td><td>{optionMoney(result ? result.entryCost : 0)}</td>
          <td>{result && result.maxLoss == null ? data.frontExpiry?'Modeled only':'Unbounded' : optionMoney(result?.maxLoss ?? 0)}
            {result?.maxLoss != null && !!allocation && <small>{fraction(result.maxLoss, allocation)} of target</small>}
            {result?.maxLoss != null && portfolio && <small>{fraction(result.maxLoss, portfolio)} of portfolio</small>}</td>
          <td>{result && result.maxProfit == null ? data.frontExpiry?'Modeled only':'Unbounded' : optionMoney(result?.maxProfit ?? 0)}</td>
          <td>{result?.breakevens.map(optionMoney).join(' / ') || '—'}</td></tr>)}
      </tbody></table>
    </div>
    {shares > 0 && <p className="options-status">Underlying uses whole shares within the modeled entry cost at the observed close. Share fees and cash yield are excluded.</p>}
    {data.sizingImpact && <OptionSizingDetails impact={data.sizingImpact} rationale={rationale} relatedPlans={relatedPlans} />}
  </>;
}

function OptionSizingDetails({ impact, rationale, relatedPlans }: {
  impact: OptionSizingImpact; rationale?: string; relatedPlans?: OptionSizingImpact['relatedPlans'];
}) {
  return <>
    {(impact.aboveOptionsGuide || impact.aboveConcentratedRiskReference) && <p role="status">
      {impact.aboveOptionsGuide ? 'Net debit exceeds the options guideline.' : 'Modeled loss is above the concentrated-risk reference.'}
      {' '}{rationale || 'Review how it concentrates the portfolio before submitting.'}
    </p>}
    <details><summary>Size and exposure</summary>
      <dl className="trading-plan-terms">
        <div><dt>Underlying and expiry</dt><dd>{impact.underlying} · {impact.expiryMonth}</dd></div>
        <div><dt>Gross underlying notional</dt><dd>{optionMoney(impact.grossUnderlyingNotionalUsd)}</dd></div>
        <div><dt>Delta-equivalent shares</dt><dd>{impact.deltaEquivalentShares ?? 'Unavailable'}</dd></div>
        <div><dt>Broker collateral used</dt><dd>{optionMoney(impact.brokerCollateralUsd)}</dd></div>
        {Object.entries(impact.greeks).filter(([, value]) => value != null).map(([greek, value]) =>
          <div key={greek}><dt>{greek}</dt><dd>{value}</dd></div>)}
      </dl>
      {!!relatedPlans?.length && <div><strong>Shared exposures to review</strong><ul>
        {relatedPlans.map(plan => <li key={plan.planId}>{plan.title} · {plan.sharedUnderlying ? 'Same underlying' : 'Same sleeve'}</li>)}
      </ul></div>}
      <div className="options-table-wrap"><table className="options-table">
        <thead><tr><th>Strategy units</th><th>Net premium</th><th>Modeled max loss</th></tr></thead>
        <tbody>{impact.quantityScenarios.map(row => <tr key={row.quantity}>
          <th scope="row">{row.quantity}</th><td>{optionMoney(row.netPremiumUsd)}</td><td>{row.maxLossUsd == null ? 'Unbounded' : optionMoney(row.maxLossUsd)}</td>
        </tr>)}</tbody>
      </table></div>
      <p className="options-status">Size examples use this package’s modeled expiry loss. Assignment, exercise and slippage can change actual losses and funding.</p>
      <div className="options-table-wrap"><table className="options-table">
        <thead><tr><th>Risk reference</th><th>Whole strategy units</th></tr></thead>
        <tbody>{impact.riskTiers.map(row => <tr key={row.name}><th scope="row">{row.name}</th><td>
          {row.lowContracts == null ? '—' : row.highContracts == null ? `Above ${row.lowContracts}` : `${row.lowContracts}–${row.highContracts}`}
        </td></tr>)}</tbody>
      </table></div>
    </details>
  </>;
}

export type ModeledCell = { date: string; price: number; pnl: number };
export function OptionHeatmap({data,selected,onSelect,spot,ivLabel,tabs,meta}:{
  data?:Scenarios;selected?:ModeledCell;onSelect:(cell:ModeledCell)=>void;spot?:number;ivLabel:string;tabs?:ReactNode;meta?:ReactNode;
}){
  const [expiryOnly,setExpiryOnly]=useState(false);
  const [returns,showReturns]=useState(false);
  const [hover,hoverCell]=useState<ModeledCell>();
  const map=data?.heatmap;
  if(!map||!data)return <div className="studio-note">{data?.heatmapReason||'Waiting for a complete quote and volatility inputs.'}</div>;
  const risk=data.combined??data.idea;
  const atRisk=risk.maxLoss;
  const dates=map.dates.map((date,index)=>({date,index}));
  const shown=expiryOnly?dates.slice(-1):dates;
  const largest=Math.max(.01,...map.rows.flatMap(r=>r.values.map(Math.abs)));
  const end=dates.at(-1)!.date;
  const detail=hover??selected;
  const paths=data.forecastExpiry?.paths??[];
  const closest=(value:number)=>map.rows.reduce((best,row)=>Math.abs(row.price-value)<Math.abs(best.price-value)?row:best).price;
  const spotRow=spot&&closest(spot);
  const timeLabel=(date:string)=>date.includes('T')?date.slice(11,16)+' ET':date.slice(5);
  const description=(date:string,p:number,v:number)=>timeLabel(date)+' · '+optionMoney(p)+' · '+
    (date.includes('T')?Math.round((Date.parse(end)-Date.parse(date))/60000)+' min':Math.round((Date.parse(end)-Date.parse(date))/86400000)+'d')+
    ' left · Value '+optionMoney(v+risk.entryCost)+' · P/L '+optionMoney(v)+' · '+ivLabel;
  const forecast=dates.map(({date})=>paths.flatMap(path=>path.filter(point=>point.date===date&&point.close>=map.rows.at(-1)!.price&&point.close<=map.rows[0].price).map(point=>closest(point.close))));
  return <section className="studio-matrix" aria-label="Price by date">
    <div className="studio-tools studio-sheetbar">{tabs??<b>Price × date</b>}
      <button aria-pressed={!returns} onClick={()=>showReturns(false)}>$</button>
      <button title="Return on maximum risk" aria-pressed={returns} disabled={!atRisk} onClick={()=>showReturns(true)}>% risk</button>
      <label><input type="checkbox" checked={expiryOnly} onChange={e=>setExpiryOnly(e.target.checked)}/> Expiry only</label>
      <output>{detail?description(detail.date,detail.price,detail.pnl):'Theoretical · '+ivLabel}</output>
      {meta&&<><div className="studio-spacer"/>{meta}</>}</div>
    <div className="studio-matrix-scroll"><table aria-label="Modeled price by date P/L" onMouseLeave={()=>hoverCell(undefined)}><thead><tr><th>Price</th>
      {shown.map(({date})=><th key={date} data-active={selected?.date===date}>{timeLabel(date)}</th>)}</tr></thead>
      <tbody>{map.rows.map((row,i)=><tr key={row.price} data-spot={row.price===spotRow}>
        <th scope="row" title={row.price===spotRow?'Nearest to underlying close':''}>{optionMoney(row.price)}</th>
        {shown.map(({date,index})=>{
          const pnl=row.values[index],cell={date,price:row.price,pnl};
          const intensity=Math.sqrt(Math.abs(pnl)/largest);
          const density=forecast[index].filter(p=>p===row.price).length;
          return <td key={date} data-cross={i>0&&(pnl<0)!==(map.rows[i-1].values[index]<0)}
              style={{backgroundColor:'rgba('+(pnl<0?'209,70,85':'16,169,137')+','+(.04+.54*intensity)+')'}}>
            <button type="button" title={description(date,row.price,pnl)} aria-pressed={selected?.date===date&&selected.price===row.price}
              onMouseEnter={()=>hoverCell(cell)} onFocus={()=>hoverCell(cell)} onBlur={()=>hoverCell(undefined)} onClick={()=>onSelect(cell)}>
              {density>0&&<i style={{opacity:Math.min(1,.3+density/Math.max(1,paths.length))}}/>}
              {returns&&atRisk?(100*pnl/atRisk).toFixed(1)+'%':Math.abs(pnl)<1?optionMoney(pnl):Math.round(pnl).toLocaleString('en-US')}
            </button></td>})}
      </tr>)}</tbody></table></div>
  </section>;
}
