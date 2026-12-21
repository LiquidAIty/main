/**
 * Entity: Creative Canvas
 * Relationship: Resolves the original Project Book for read-only charts and timed presentations and preserves navigation to the Screener.
 */
import { useEffect, useState } from 'react';
import { PriceSparkline, readScreen, type Basket, type BookSelection, type ScreenPage } from '../../trading/AnalystPicks';

export type BookReader = {
  projectId:string; deckId:string; cardId:string;
  open:(target:BookSelection)=>void;
};

export async function readBook(reader: BookReader, bookId: string | null, signal: AbortSignal) {
  const scope = new URLSearchParams({projectId:reader.projectId, deckId:reader.deckId,
    cardId:reader.cardId,kind:'hedger_fundamental_screen'}).toString();
  const id = bookId ?? (await readScreen<ScreenPage>(scope+'&limit=1',signal)).forecasts[0]?.forecastId;
  if (!id || signal.aborted) return null;
  const book = await readScreen<Basket>(scope+'&forecastId='+encodeURIComponent(id),signal);
  return book.candidateBookId === id ? book : null;
}

export function BookChart({reader, bookId, symbol, interactive}: {
  reader:BookReader; bookId:string|null; symbol:string; interactive:boolean;
}) {
  const [result, setResult] = useState<Basket|null>();
  const { projectId, deckId, cardId } = reader;
  useEffect(()=>{
    const controller = new AbortController();
    const { signal } = controller;
    setResult(undefined);
    void readBook(reader,bookId,signal).then(book=>{ if (!signal.aborted) setResult(book); })
      .catch(()=>{ if (!signal.aborted) setResult(null); });
    return ()=>controller.abort();
  },[projectId,deckId,cardId,bookId]);
  const pick=result?.candidates.find(candidate=>candidate.symbol===symbol);
  const bars=pick?.history;
  const last=bars?.at(-1);
  const id=result?.candidateBookId;
  return <div aria-label={symbol+' Candidate Book chart'} style={{
    containerType:'size', width:'100%',height:'100%',overflow:'hidden',
    background:'linear-gradient(130deg,rgba(21,39,42,.98),rgba(10,16,21,.97))',color:'#ecece4',
    boxShadow:'inset 0 0 0 1px #ffffff1c',borderRadius:'3% / 7%', textAlign:'left',
  }}>
    <div style={{display:'grid',gridTemplateRows:'auto 1fr auto',gap:'3cqh',padding:'6cqh 4cqw',height:'100%',
      boxSizing:'border-box',font:'500 min(3.3cqw,8cqh)/1.2 system-ui'}}>
      <div style={{display:'flex',alignItems:'baseline',gap:'2cqw'}}>
        <strong style={{fontSize:'1.35em'}}>{symbol}</strong>
        <span style={{fontSize:'.82em',color:'#9dc5c7'}}>{bookId?'Saved Book':'Latest Book'}</span>
        {last && <span style={{marginLeft:'auto'}}>{last.close.toLocaleString('en-US',{maximumFractionDigits:4})}</span>}
      </div>
      {bars && bars.length >= 2 && last && id ? <>
        <div style={{minHeight:0}}><PriceSparkline bars={bars} expanded /></div>
        <div style={{display:'flex',justifyContent:'space-between',alignItems:'center',fontSize:'.77em',color:'#c3d3d4'}}>
          <span>{bars.length} closes · {last.timestamp.slice(0,10)}</span>
          {interactive && <button type="button" className="nodrag nopan" aria-label={'Open '+symbol+' in the original Book'}
            style={{font:'inherit',color:'#a6e1de',background:'none',border:0,padding:0,cursor:'pointer',pointerEvents:'auto'}}
            onPointerDown={e=>e.stopPropagation()} onClick={e=>{e.stopPropagation();reader.open({bookId:id,symbol})}}>
            Open Book ↗</button>}
        </div>
      </> : <span>{result===undefined?'Reading Book…':'Price history unavailable in this Book.'}</span>}
    </div>
  </div>;
}
