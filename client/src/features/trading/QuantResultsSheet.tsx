/**
 * Entity: Trading
 * Relationship: Displays sortable, resizable Optimizer columns and links each saved simulation to its chart selection.
 */
import {useRef, useState, type RefObject} from 'react';

export type Point = { id:string; bot:string; mode:string } & Record<string,string|number|boolean|null>;
const labels:Record<string,string>={ticker:'Ticker',bot:'Strategy',mode:'Configuration'};
const widths:Record<string,number>={ticker:78,bot:192,mode:160,pnl:122,drawdown:144,dollar_drawdown:142,peak_commitment:198,trades:100};
const bars=['pnl','drawdown','dollar_drawdown'];
const text=(r:Point,k:string)=>k==='bot'?String(r.botLabel??r.bot.replace('/long','').replaceAll('_',' ')):
  k==='mode'?(r.strategyFamily&&r.strategyFamily!==r.policyLabel?r.strategyFamily+' · ':'')+String(r.policyLabel??r.mode.replaceAll('_',' ')):String(r.ticker??'');

export function QuantResultsSheet({sheet,rows,metrics,metricName,displayValue,priority,selectionFirst,onSort,onOpen}:{
  sheet:RefObject<HTMLDivElement|null>;rows:Point[];metrics:string[];
  metricName:(key:string)=>string;displayValue:(key:string,value:unknown)=>string;
  priority:(row:Point)=>number;selectionFirst:boolean;onSort:()=>void;onOpen:(id:string)=>void;
}){
  const [sort,setSort]=useState({key:'pnl',ascending:false});
  const [sizes,resize]=useState<Record<string,number>>({});
  const drag=useRef<{key:string;x:number;start:number}|null>(null);
  const columns=['ticker','bot',...metrics.filter(k=>bars.includes(k)),'mode',...metrics.filter(k=>!bars.includes(k))];
  const size=(key:string)=>sizes[key]??widths[key]??148;
  const maximum=Object.fromEntries(bars.map(key=>[key,rows.reduce((v,r)=>Math.max(v,Number.isFinite(r[key])?Math.abs(Number(r[key])):0),0)]));
  const ordered=[...rows].sort((a,b)=>{
    if(selectionFirst&&priority(a)!==priority(b))return priority(b)-priority(a);
    const {key,ascending}=sort;
    const direction=ascending?1:-1;
    if(labels[key])return direction*text(a,key).localeCompare(text(b,key),undefined,{numeric:true})||a.id.localeCompare(b.id);
    const l=a[key],r=b[key];
    if(Number.isFinite(l)&&Number.isFinite(r))return direction*(Number(l)-Number(r))||a.id.localeCompare(b.id);
    return Number(Number.isFinite(r))-Number(Number.isFinite(l))||a.id.localeCompare(b.id);
  });
  function changeWidth(key:string,value:number){
    resize(prev=>({...prev,[key]:Math.max(64,Math.min(520,Math.round(value)))}));
  }
  return <div ref={sheet} tabIndex={0} role="region" aria-label="Scrollable results" className="options-table-wrap lab-results">
    <table className="options-table" aria-label="Configurations" style={{width:columns.reduce((sum,k)=>sum+size(k),0)}}>
      <colgroup>{columns.map(k=><col key={k} style={{width:size(k)}}/>)}</colgroup>
      <thead><tr>{columns.map(key=>{
        const label=labels[key]??metricName(key);
        return <th key={key} scope="col" style={key==='bot'?{left:size('ticker')}:undefined} data-text={!!labels[key]} aria-sort={sort.key===key?(sort.ascending?'ascending':'descending'):'none'}>
          <button type="button" title={label} onClick={()=>{
            onSort();
            setSort({key,ascending:sort.key===key?!sort.ascending:!!labels[key]});
            if(sheet.current)sheet.current.scrollTop=0;
          }}>{label}</button>
          <span className="lab-column-edge" role="separator" tabIndex={0} aria-label={'Resize '+label} aria-orientation="vertical"
            aria-valuenow={size(key)} aria-valuemin={64} aria-valuemax={520}
            onPointerDown={e=>{e.preventDefault();drag.current={key,x:e.clientX,start:size(key)};e.currentTarget.setPointerCapture(e.pointerId);}}
            onPointerMove={e=>{const d=drag.current;if(d?.key===key)changeWidth(key,d.start+e.clientX-d.x);}}
            onLostPointerCapture={()=>{drag.current=null;}}
            onDoubleClick={()=>changeWidth(key,widths[key]??148)}
            onKeyDown={e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();changeWidth(key,size(key)+(e.key==='ArrowRight'?10:-10));}}}/>
        </th>;
      })}</tr></thead>
      <tbody>{ordered.map(r=><tr key={r.id} data-receipt={r.id} aria-selected={priority(r)>0}
        onClick={e=>{const s=window.getSelection();if(!s||s.isCollapsed||!e.currentTarget.contains(s.anchorNode))onOpen(r.id);}}>
        {columns.map(k=>{
          const value=labels[k]?text(r,k):displayValue(k,r[k]);
          const amount=Number(r[k]);
          return <td key={k} title={value} style={k==='bot'?{left:size('ticker')}:undefined} data-text={!!labels[k]}>
            {maximum[k]>0&&Number.isFinite(amount)&&amount!==0&&<i aria-hidden="true" className="lab-value-bar"
              data-tone={k!=='pnl'?'risk':amount<0?'loss':'profit'} style={{width:100*Math.abs(amount)/maximum[k]+'%'}}/>}
            {k==='bot'?<button type="button">{value}</button>:<span>{value}</span>}
          </td>;
        })}
      </tr>)}</tbody>
    </table>
  </div>;
}
