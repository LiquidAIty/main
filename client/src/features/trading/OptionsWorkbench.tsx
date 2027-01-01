/**
 * Entity: Trading
 * Relationship: Edits actual option contracts and keeps quotes, forecast evidence, comparisons and Portfolio drafts tied to the selected legs.
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import RightGlassDrawer from '../../components/graph/RightGlassDrawer';
import { TradingPullTab } from './TradingPullTab';
import { applicationFetch } from '../../lib/applicationApi';
import { ContractGrid, StrategyLibrary } from './OptionLibrary';
import './optionsStudio.css';
import type { Comparison } from './OptionPayoff';
import type { Idea } from './OptionsIdeas';
import OptionPayoff, { OptionHeatmap, OptionRiskComparison, optionMoney as money,
  type ModeledCell, type Scenarios } from './OptionPayoff';
import { ForecastCandles } from './KronosForecastPanel';

type Right = 'call' | 'put';
type Style = 'american' | 'european';
type Leg = { right: Right; side: 'buy' | 'sell'; quantity: number; contract?: string; strike?: number; expiry?:string };
export type Contract = {
  delta?:number;gamma?:number;theta?:number;vega?:number;last?:number;
  contract: string; right: Right; expiry: string; strike: number; multiplier: number; style?: Style | null;
  rootSymbol?: string; deliverables?: { symbol?: string; amount?: string | number; type?: string; settlement_type?: string }[] | null;
  openInterest?: number; observedOn?: string; optionVolume?: number; optionVolumeBar?: string;
  bid?: number; ask?: number; bidSize?: number; askSize?: number; latestQuoteAt?: string;
  bidExchange?: string; askExchange?: string; impliedVolatility?: number;
};
export type Strategy={id:string;family:string;label:string;legs:Leg[];reason?:string;diagram?:number[][];maximumContracts?:number;
  conditions?:string[];capture?:number;assessment?:{samples:number;aligned:number};
  stockLeg?:{symbol:string;quantity:number;entryPrice:number}};
type Plan={id:string;revision:number;runId:string;title:string;template:string;legs:Leg[];expiry:string;fees:string;iv:Record<number,string>;
  rate:string;dividend:string;asOf:string;basis:'market'|'mid';quoteRows:Contract[];forecastId?:string;spot:number;shock?:number;hedge?:Leg};
type Alternative={id:string;label:string;legs:Leg[];profit:number;loss:number;cost:number;spread:number;expiry:string;count?:number};
type Chain = {
  status: 'available' | 'unavailable'; reason?: string; underlyingPrice?: number; underlyingAsOf?: string;
  underlyingFeed?: string; provider?: string; quoteFeed?: string; expirations: string[]; expiry?: string;
  contracts: Contract[]; limited?: boolean;
  strategies?: Strategy[];
  forecasts?:{id:string;label:string;targets:string[];cutoff:string;count?:number;fitness?:number}[];
  plans?:Plan[];
  marketStatus?:string;
  longContracts?:Contract[];
  underlyingIndicators?:{timestamp:string;macd:number|null;macdSignal:number|null;vwap:number|null;
    vwapAnchorTimestamp:string|null;signal:number|null;rsi:number|null};
  forecastIndicators?:{timestamp:string;rsi:number[];lower:number[];upper:number[];middle:number[];
    macd?:number[];macdSignal?:number[];vwap?:number[]}[];
  confidenceCount?:{cutoff:string;timeframe:string;availableAfter?:string;directionalCount:number;
    kronosImmediateContribution?:number;kronosFutureContribution?:number;fitness:{model:string;fit?:number}[]};
  holdings?:{status:string; brokerShares?:number|null; reservedShares?:number|null; coverEligibleShares?:number|null;
    discretionarySellableShares?:number|null; minimumCoreShares?:number|null; cashCollateralUsd?:number|null;
    availableCashUsd?:number|null; observedAt?:string|null; reason?:string};
  optionPositions?:{assignmentId:string;strategy:string;expiry:string|null;openQuantity?:number|null;status:string}[];
};
type Props = {
  active: boolean; projectId: string; deckId: string; cardId: string; symbol: string; symbolDraft: string;
  onSymbolDraft: (value: string) => void; onLoadSymbol: () => void; expiry?: string; onExpiry: (value: string) => void;
  role?: 'designer' | 'quant' | 'trader'; portfolioValue?: number | null;
  portfolioCardId?: string; optionsBuyingPower?: number | null;
  initialIdea?: Idea;
  initialDraftId?:string;
  forecastEvidence?: {id:string;targets:string[]};
  onForecastEvidence?:(id:string)=>void;
  onOpenQuantOptions?: () => void;
};
const templates = {
  call: { label: 'Long call', right: 'call', vertical: false },
  put: { label: 'Long put', right: 'put', vertical: false },
  bull: { label: 'Bull-call debit spread', right: 'call', vertical: true },
  bear: { label: 'Bear-put debit spread', right: 'put', vertical: true },
  custom: { label: 'Custom', right: 'call', vertical: false },
} as const;
type Template = keyof typeof templates;
const timestamp = (date?: string) => date ? new Date(date).toLocaleString() : '—';
const number = (value: string) => value.trim() === '' ? null : Number(value);
const localDate = (date: string) => new Intl.DateTimeFormat('en-CA', {
  timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
}).format(new Date(date));

function hasUsableQuote(quote: { bid?: number | null; ask?: number | null } | undefined): quote is { bid: number; ask: number } {
  return typeof quote?.bid === 'number' && Number.isFinite(quote.bid) && quote.bid >= 0
    && typeof quote.ask === 'number' && Number.isFinite(quote.ask) && quote.ask > 0 && quote.ask >= quote.bid;
}

function selectLegs(template: Template, rows: Contract[], spot?: number): Leg[] {
  const { right, vertical } = templates[template];
  const usable = rows.filter(row => row.right === right && hasUsableQuote(row));
  const anchor = usable.reduce<Contract | undefined>((closest, row) => !closest ||
    Math.abs(row.strike - (spot ?? row.strike)) < Math.abs(closest.strike - (spot ?? closest.strike)) ? row : closest, undefined);
  const other = anchor && usable
    .filter(row => right === 'call' ? row.strike > anchor.strike : row.strike < anchor.strike)
    .sort((a, b) => Math.abs(a.strike - anchor.strike) - Math.abs(b.strike - anchor.strike))[0];
  const buy: Leg = { right, side: 'buy', quantity: 1, contract: anchor?.contract, strike: anchor?.strike };
  return vertical ? [buy, { right, side: 'sell', quantity: 1, contract: other?.contract, strike: other?.strike }] : [buy];
}

function shareDeliverable(row: Contract, symbol: string) {
  if (!Array.isArray(row.deliverables) || row.deliverables.length !== 1) return null;
  const item = row.deliverables[0];
  if (item.type !== 'equity' || item.symbol !== symbol || Number(item.amount) !== row.multiplier) return null;
  return row.multiplier;
}

export default function OptionsWorkbench({
  active, projectId, deckId, cardId, symbol, symbolDraft, onSymbolDraft, onLoadSymbol, expiry, onExpiry,
  role = 'trader', portfolioValue, portfolioCardId, optionsBuyingPower, initialIdea, initialDraftId, forecastEvidence, onForecastEvidence, onOpenQuantOptions,
}: Props) {
  const saved = initialIdea;
  const [demo,setDemo]=useState(()=>role==='quant'&&!saved&&new URLSearchParams(window.location.search).get('optionsDemo')==='reversion');
  const [demoStudies,setDemoStudies]=useState<{id:string;name:string;definition:{first:string;last:string}}[]>([]);
  const [demoStatus,setDemoStatus]=useState('');
  const demoUrl=new URL(window.location.href);
  demoUrl.searchParams.set('quantView','options');demoUrl.searchParams.set('symbol','QQQ');demoUrl.searchParams.set('optionsDemo','reversion');
  useEffect(()=>{
    if(!active||!demo||role!=='quant')return;
    const controller=new AbortController();
    setDemoStatus('Reading studies…');
    applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',signal:controller.signal,
      headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,action:'catalog'})})
      .then(async response=>{
        if(!response.ok)throw Error();
        const body=await response.json();
        const rows=body.studies.filter((v:{definition?:{bot:string;ticker:string}})=>v.definition?.bot==='bollinger_rsi_reversion'&&v.definition.ticker===symbol);
        if(!controller.signal.aborted){setDemoStudies(rows);setDemoStatus(rows.length?'':'No saved underlying study for '+symbol);}
      }).catch(()=>{if(!controller.signal.aborted)setDemoStatus('Studies unavailable');});
    return ()=>controller.abort();
  },[active,demo,projectId,deckId,cardId,role,symbol]);
  const [template, setTemplate] = useState<string>(demo?'reversion_credit':saved?.contract && saved.side === 'long' ? saved.contract.right : saved?.contract ? 'custom' : 'call');
  const [draft, setDraft] = useState<Leg[] | undefined>(saved?.contract ? [{ right: saved.contract.right, side: saved.side === 'long' ? 'buy' : 'sell',
      quantity: saved.quantity, strike: saved.contract.strike }] : undefined);
  const [hedge, setHedge] = useState<Leg>();
  const [quoteBasis, setQuoteBasis] = useState<'market' | 'mid' | 'saved'>(saved?.quote ? 'saved' : 'market');
  const [fees, setFees] = useState(String(saved ? (saved.roundTripCost ?? 0) / saved.quantity : 0));
  const [rate, setRate] = useState('0');
  const [dividend, setDividend] = useState('0');
  const [asOf, setAsOf] = useState(saved?.quote ? localDate(saved.quote.observed_at) : localDate(new Date().toISOString()));
  const [iv, setIv] = useState<Record<number, string>>({});
  const [focusLeg, setFocusLeg] = useState(0);
  const [panel,open]=useState<'Library'|'Risk'|'Forecast'|'Compare'|'Save'|'Evaluate'|null>(null);
  const [lastPanel,setLastPanel]=useState<Exclude<typeof panel,null>>('Library');
  const scroller=useRef<HTMLElement>(null);
  const [scrollWindow,setScrollWindow]=useState({top:0,room:0});
  const [saveOpen,setSaveOpen]=useState(false);
  const [lowerView,setLowerView]=useState<'price'|'chain'>('chain');
  const [group,link]=useState('Single');
  const [shock,setShock]=useState(0);
  const [back,setBack]=useState<Chain>();
  const [later,setLater]=useState('');
  const [chainError,setChainError]=useState('');
  const [overlay,showForecast]=useState(!!forecastEvidence?.id);
  const [comparisons,compare]=useState<Comparison[]>([]);
  const [plan,setPlan]=useState<Plan>();
  const [frozen,setFrozen]=useState(false);
  const [title,rename]=useState('');
  const [notice,setNotice]=useState('');
  const [saving,setSaving]=useState(false);
  const [extraPlans,saveLocal]=useState<Plan[]>([]);
  const [budget,setBudget]=useState('5000');
  const [minInterest,setInterest]=useState('0');
  const [maxLots,setLots]=useState('1');
  const [front,setFront]=useState<{symbol:string;rows:Alternative[];evaluated:number;key:string}>();
  const [family,setFamily]=useState('credit-condor');
  type Edit={template:string;legs:Leg[];hedge?:Leg;iv:Record<number,string>;expiry:string;later:string;basis:typeof quoteBasis};
  const [past,undo]=useState<Edit[]>([]);
  const [future,redo]=useState<Edit[]>([]);
  const [requestVersion, refresh] = useState(0);
  const [readback, setReadback] = useState<{ request: string; chain?: Chain; error?: boolean }>();
  const [scenario, setScenario] = useState<{ key: string; value?: Scenarios; error?: string }>();
  const [probePrice, setProbePrice] = useState<number>();
  const [modeledCell, setModeledCell] = useState<{ key: string; cell: ModeledCell }>();

  const [research,configure]=useState<Record<string,string>>({});
  const params = new URLSearchParams({ projectId, deckId, cardId, symbol,...research, ...(expiry ? { expiry } : {}),
    ...(role==='quant' && overlay && forecastEvidence?.id ? {forecastId:forecastEvidence.id} : {}) }).toString();
  const request = params + ':' + requestVersion;
  const current = readback?.request === request ? readback : undefined;
  const chain = current?.chain;
  const contracts = chain?.contracts || [];
  const selectedExpiry = expiry || chain?.expiry || '';
  // Contract expiry is the listed calendar date. A saved midnight UTC value
  // still refers to that expiry, even though its New York display date differs.
  const expiryDate = saved?.contract?.expiration.slice(0, 10) || '';
  const spot=frozen?plan?.spot:chain?.underlyingPrice;
  const allRows=frozen?plan?.quoteRows??[]:[...contracts,...(chain?.longContracts??[]),...(back?.expiry===later&&!chain?.longContracts?.length?back.contracts:[])];
  const library = chain?.strategies ?? [];
  const strategy = library.find(row => row.id === template);
  const builtIn = Object.hasOwn(templates, template) ? template as Template : undefined;
  const vertical = builtIn && templates[builtIn].vertical;
  const legs = draft ?? (builtIn ? selectLegs(builtIn, contracts, chain?.underlyingPrice) : strategy?.legs ?? []);
  const allLegs = hedge ? [...legs, hedge] : legs;
  const matched = allLegs.map(leg => allRows.find(row => row.expiry === (leg.expiry||selectedExpiry) && row.right === leg.right &&
    (leg.contract ? row.contract === leg.contract : row.strike === leg.strike && row.rootSymbol === symbol)));

  const feeValue = number(fees);
  const priced = allLegs.map((leg, index) => {
    const row = matched[index];
    const frozen = quoteBasis === 'saved' && index === 0 && saved?.contract && saved.quote &&
      selectedExpiry === expiryDate && leg.right === saved.contract.right && leg.strike === saved.contract.strike;
    const term = frozen ? saved!.contract! : row;
    const quote = frozen ? saved!.quote! : row;
    const multiplier = frozen ? saved!.contract!.multiplier : row && shareDeliverable(row, symbol);
    if (!term || !hasUsableQuote(quote) || !multiplier || !Number.isInteger(leg.quantity) || leg.quantity <= 0) {
      return null;
    }
    const premium = quoteBasis === 'mid' ? (quote.ask + quote.bid) / 2 : leg.side === 'buy' ? quote.ask : quote.bid;
    const volatility = number(iv[index] ?? '');
    const sigma=volatility==null?(frozen?null:row?.impliedVolatility):volatility/100;
    return { ...(leg.expiry&&leg.expiry!==selectedExpiry?{expiry:leg.expiry}:{}),right: leg.right, side: leg.side, quantity: leg.quantity, strike: term.strike, multiplier, premium,
      ...(row && !frozen ? { contract: row.contract } : {}),
      style: term.style ?? null, volatility:sigma!=null?Math.max(.001,sigma+shock/100):null };
  });
  const invalidShape = builtIn && vertical && (legs.length!==2||
    legs[0].side !== 'buy' || legs[1].side !== 'sell' || legs[0].right !== templates[builtIn].right ||
    legs[0].right !== legs[1].right || legs[0].quantity !== legs[1].quantity ||
    (priced[0] && priced[1] && (priced[0].multiplier !== priced[1].multiplier ||
      (template === 'bull' ? priced[0].strike >= priced[1].strike : priced[0].strike <= priced[1].strike)))
  );
  const invalidInputs = feeValue == null || feeValue < 0 || Object.values(iv).some(v => v.trim() && (!(Number(v) > 0) || Number(v) > 500)) ||
    (rate.trim() && (Number(rate) < -50 || Number(rate) > 100)) ||
    (dividend.trim() && (Number(dividend) < 0 || Number(dividend) > 100));
  const invalid = !selectedExpiry ? '' : !legs.length ? strategy?.reason || 'Select a strategy available for this chain.'
    : new Set(matched.filter(Boolean).map(c=>c!.contract)).size<matched.filter(Boolean).length?'A contract appears twice. Combine its quantities or choose another strike.'
    : invalidShape ? 'A debit spread requires matched long and short legs, equal quantities and correctly ordered strikes.'
    : invalidInputs ? 'Check fees, IV, rate and dividend assumptions.'
    : priced.some(leg => !leg) ? 'Select every leg with a valid quantity, a quoted contract and verified share deliverable.'
    : vertical && priced[0]!.premium <= priced[1]!.premium
      ? 'The selected quotes do not price this as a debit spread.' : '';
  const selectedForecast=chain?.forecasts?.find(f=>f.id===forecastEvidence?.id);
  const targets=selectedForecast?.targets??forecastEvidence?.targets;
  const forecastCoversExpiry=!targets?.length||targets.some(stamp=>stamp.slice(0,10)===selectedExpiry);
  const key = !selectedExpiry || invalid || !symbol ? '' : JSON.stringify({
    projectId, deckId, cardId, portfolioCardId, legs: priced.slice(0, legs.length), hedge: hedge ? priced.at(-1) : null,
    expiry: selectedExpiry, spot:spot??null, feesPerContract: feeValue,
    asOf: asOf || null, rate: number(rate) == null ? null : Number(rate) / 100,
    dividendYield: number(dividend) == null ? null : Number(dividend) / 100,
    ...(strategy?.stockLeg ? {underlying:symbol,stockStrategy:strategy.id.startsWith('target_')?'covered-call':strategy.id} : {}),
    ...(role==='quant'&&overlay&&forecastCoversExpiry&&forecastEvidence?.id
      ?{underlying:symbol,forecastId:forecastEvidence.id}:{}),
  });
  const result = scenario?.key === key ? scenario : undefined;
  const valuation = result?.value;
  const range = valuation?.rangeEvidence;
  const expiryProjection=valuation?.forecastExpiry;
  const curve = valuation?.curve;
  const selectedPrice = curve ? Math.min(curve.at(-1)!.price, Math.max(curve[0].price,
    probePrice ?? chain?.underlyingPrice ?? priced.find(leg => leg)?.strike ?? curve[0].price)) : undefined;
  const selectedCell = modeledCell?.key === key ? modeledCell.cell : undefined;
  const risk = valuation?.combined ?? valuation?.idea;
  useEffect(() => {
    if (!active || !symbol || current) return;
    const controller = new AbortController();
    void applicationFetch('/api/trading/options/chain?' + params, { credentials: 'include', signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('chain');
        const body: Chain = await response.json();
        if (!controller.signal.aborted) setReadback({ request, chain: body });
      }).catch(() => {
        if (!controller.signal.aborted) setReadback({ request, error: true });
      });
    return () => controller.abort();
  }, [active, current, params, request, symbol]);

  useEffect(() => {
    if (!active || !key || result) return;
    const controller = new AbortController();
    const id = setTimeout(() => {
      void applicationFetch('/api/trading/options/scenarios', {
        method: 'POST', credentials: 'include', signal: controller.signal,
        headers: { 'Content-Type': 'application/json' }, body: key,
      }).then(async response => {
        const body = await response.json();
        if (!response.ok) throw new Error(typeof body.error === 'string' ? body.error : 'Check the scenario inputs.');
        if (!controller.signal.aborted) setScenario({ key, value: body });
      }).catch(error => {
        if (!controller.signal.aborted) setScenario({ key, error: error instanceof Error ? error.message : 'Scenario unavailable.' });
      });
    }, 140);
    return () => { clearTimeout(id); controller.abort(); };
  }, [active, key, result]);

  const laterDates=chain?.expirations.filter(d=>d>selectedExpiry)??[];
  useEffect(()=>{
    if(!later||!active||later<=selectedExpiry||later===research.longExpiry)return;
    const abort=new AbortController();
    const query=new URLSearchParams({projectId,deckId,cardId,symbol,expiry:later});
    setChainError('');setBack(undefined);
    applicationFetch('/api/trading/options/chain?'+query,{credentials:'include',signal:abort.signal})
      .then(async r=>{if(!r.ok)throw Error();return r.json();})
      .then(v=>{if(!abort.signal.aborted)setBack(v);})
      .catch(()=>{if(!abort.signal.aborted)setChainError('Later chain unavailable.');});
    return ()=>abort.abort();
  },[later,active,selectedExpiry,symbol,deckId,projectId,cardId,requestVersion]);

  const available=(r:Contract)=>hasUsableQuote(r)&&shareDeliverable(r,symbol)&&r.rootSymbol===symbol;
  const match=(leg:Leg,target:number,onlyNext=false)=>{
    const rows=allRows.filter(c=>available(c)&&c.right===leg.right&&c.expiry===(leg.expiry??selectedExpiry));
    const strike=leg.strike??target;
    const candidates=onlyNext?rows.filter(c=>target===Infinity?c.strike>strike:c.strike<strike):rows;
    const aim=onlyNext?strike:target;
    return candidates.sort((a,b)=>Math.abs(a.strike-aim)-Math.abs(b.strike-aim))[0];
  };
  const contractLeg=(c:Contract,side:Leg['side'],quantity=1):Leg=>({
    right:c.right,side,quantity,strike:c.strike,contract:c.contract,expiry:c.expiry});
  const snapshot=():Edit=>({template,legs,hedge,iv,expiry:selectedExpiry,later,basis:quoteBasis});
  function remember(){
    undo(old=>[...old.slice(-29),snapshot()]);redo([]);setNotice('');setModeledCell(undefined);setProbePrice(undefined);
  }
  function recall(entry:Edit){
    setTemplate(entry.template);setDraft(entry.legs);setHedge(entry.hedge);setIv(entry.iv);setQuoteBasis(entry.basis);
    if(entry.expiry!==selectedExpiry)onExpiry(entry.expiry);
    setLater(entry.later);setFocusLeg(0);setFrozen(false);
  }
  function apply(next:Leg[],index:number,keep=false){
    if(!next.length||next.length>4+(hedge?1:0))return;
    remember();setFrozen(false);
    if(!keep&&!strategy?.stockLeg)setTemplate('custom');
    if(quoteBasis==='saved')setQuoteBasis('market');
    setDraft(hedge?next.slice(0,-1):next);setHedge(hedge?next.at(-1):undefined);
    setFocusLeg(Math.min(next.length-1,index));setIv({});
  }
  function updateLeg(index:number,patch:Partial<Leg>){
    apply(allLegs.map((item,j)=>index===j?{...item,...patch}:item),index);
  }
  function selectContract(i:number,row:Contract,side=allLegs[i].side){
    updateLeg(i,contractLeg(row,side,allLegs[i].quantity));
  }
  function moveStrike(i:number,target:number){
    const leg=allLegs[i],row=match(leg,target,!Number.isFinite(target));
    if(!row||row.contract===leg.contract)return;
    const ks=allLegs.map((l,j)=>matched[j]?.strike??l.strike!);
    const min=Math.min(...ks),max=Math.max(...ks),delta=row.strike-ks[i];
    const targets=ks.map((k,j)=>{
      if(group==='All')return k+delta;
      if(group==='Centers'&&ks[i]!==min&&ks[i]!==max)return k!==min&&k!==max?k+delta:k;
      if(group==='Wings'&&(ks[i]===min||ks[i]===max)&&k!==ks[i]&&(k===min||k===max))return k-delta;
      return j===i?row.strike:k;
    });
    const quotes=allLegs.map((l,j)=>match(l,targets[j]));
    if(quotes.some((c,j)=>!c||Math.abs(c.strike-targets[j])>.00001||Math.sign(targets[j]-targets[i])!==Math.sign(ks[j]-ks[i])&&ks[j]!==ks[i]&&lSame(j))
      ||new Set(quotes.map(c=>c!.contract)).size!==quotes.length){
      setNotice('No compatible strikes at that spacing.');return;
    }
    function lSame(j:number){return allLegs[j].right===leg.right&&quotes[j]?.expiry===row?.expiry;}
    apply(quotes.map((c,j)=>contractLeg(c!,allLegs[j].side,allLegs[j].quantity)),i,true);
  }
  const activeName=strategy?.label??(builtIn?templates[builtIn].label:template);
  const history=[...extraPlans,...chain?.plans??[]].filter((v,i,a)=>a.findIndex(x=>x.runId===v.runId)===i);
  const planContent={template,expiry:selectedExpiry,legs:legs.map((l,i)=>matched[i]?contractLeg(matched[i]!,l.side,l.quantity):l),
    ...(hedge?{hedge}:{}),fees,asOf,rate,dividend,iv,basis:quoteBasis,spot,forecastId:overlay?forecastEvidence?.id:undefined,
    quoteRows:matched,shock};
  async function action(kind:'save'|'evaluate'):Promise<boolean>{
    if(!key||!valuation||saving)return false;
    setSaving(true);setNotice('');
    try{
      const extra=kind==='save'?{saveDraft:{...planContent,title:title.trim()||symbol+' · '+activeName,id:plan?.id,expected:plan?.revision??0}}:
        {screen:{families:family.split(','),budget:Number(budget),minInterest:Number(minInterest),maxLots:Number(maxLots)}};
      const r=await applicationFetch('/api/trading/options/scenarios',{method:'POST',credentials:'include',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({...JSON.parse(key),underlying:symbol,...extra})});
      const value=await r.json();
      if(!r.ok)throw Error(value.error||'Unavailable for this draft.');
      if(kind==='save'){
        if(!value.saved)throw Error('No saved revision was returned.');
        setPlan(value.saved);saveLocal(old=>[value.saved,...old]);setNotice('Saved revision '+value.saved.revision);
      }else{
        if(!value.front)throw Error('No evaluation was returned.');
        setFront({key,symbol,rows:value.front,evaluated:value.evaluated});
      }
      return true;
    }catch(e){setNotice(e instanceof Error?e.message:'Unavailable.');return false;}
    finally{setSaving(false);}
  }
  function loadPlan(v:Plan){
    undo([]);redo([]);setPlan(v);rename(v.title);setTemplate(v.template);setDraft(v.legs);setHedge(v.hedge);setFrozen(true);
    setAsOf(v.asOf);setFees(v.fees);setRate(v.rate);setDividend(v.dividend);setIv(v.iv);setShock(v.shock??0);
    setQuoteBasis(v.basis);setFocusLeg(0);setLater(v.legs.find(l=>l.expiry&&l.expiry!==v.expiry)?.expiry??'');
    if(v.expiry!==selectedExpiry)onExpiry(v.expiry);
    if(v.forecastId)onForecastEvidence?.(v.forecastId);showForecast(!!v.forecastId);open(null);setNotice('');
  }
  const [restored,setRestored]=useState('');
  useEffect(()=>{
    const v=chain?.plans?.find(item=>item.runId===initialDraftId);
    if(v&&restored!==v.runId){setRestored(v.runId);loadPlan(v);}
  },[chain,initialDraftId,restored]);
  const ivLabel='IV shift '+(shock>0?'+':'')+shock+' pts · rate '+rate+'% · yield '+dividend+'%';
  const nextExpiry=laterDates[0];
  const libraryRows=library.filter(s=>!['calendar','diagonal'].includes(s.id));
  const candidates=libraryRows.length?libraryRows:Object.entries(templates).filter(([k])=>k!=='custom').map(([id,t])=>({
    id,label:t.label,family:t.right==='put'?'Bearish':'Bullish',legs:selectLegs(id as Template,contracts,spot)}));
  const closePanel=()=>open(null);
  function choose(s:Strategy){
    remember();setTemplate(s.id);setDraft(s.legs);setHedge(undefined);setIv({});setFocusLeg(0);setQuoteBasis('market');setFrozen(false);
    if(s.legs.some(l=>l.expiry&&l.expiry!==selectedExpiry))setLater(s.legs.find(l=>l.expiry!==selectedExpiry)?.expiry??'');
    closePanel();
  }
  const ivChange=(n:number)=>setShock(Math.max(-50,Math.min(50,n)));
  const selected=allLegs[focusLeg]?focusLeg:0;
  const row=matched[selected],leg=allLegs[selected];
  const name=selected===legs.length?'Hedge':'Leg '+(selected+1);
  const chosen=matched.map(c=>c?.contract);
  const sizes=legs.map(l=>l.quantity);
  const gcd=(a:number,b:number):number=>b?gcd(b,a%b):a;
  const lots=sizes.every(Number.isInteger)?sizes.reduce(gcd,0)||1:1;
  const remaining=selectedExpiry?Math.round((Date.parse(selectedExpiry)-Date.parse(localDate(new Date().toISOString())))/86400000):null;
  const toggle=(next:typeof panel)=>{if(next)setLastPanel(next);open(panel===next?null:next);};
  function measureScroll(){
    const element=scroller.current;
    if(!element)return;
    const top=element.scrollTop,room=Math.max(0,element.scrollHeight-element.clientHeight);
    setScrollWindow(current=>current.top===top&&current.room===room?current:{top,room});
  }
  useLayoutEffect(measureScroll);
  function scrollWorkbook(size:number){
    const element=scroller.current;
    if(!element)return;
    element.scrollTop=Math.max(0,Math.min(scrollWindow.room,size));
  }
  function toggleWorkbookScroll(){
    const element=scroller.current;
    if(!element)return;
    element.scrollTop=element.scrollTop>24?0:element.scrollHeight;
  }
  const comparisonName=activeName||'Custom';
  function pinCurrent(){
    if(!valuation)return;
    if(comparisons.length>=4){open('Compare');return;}
    compare(items=>[...items,{name:comparisonName+' · '+selectedExpiry,data:valuation,
      color:['#b699ef','#f1ba61','#86bcff','#f29acb'][items.length],visible:true}]);
    open('Compare');
  }
  async function saveNow(){if(await action('save'))setSaveOpen(false);}
  function evaluateNow(){
    if(role==='quant'){void action('evaluate').then(ok=>{if(ok)open('Evaluate');});return;}
    onOpenQuantOptions?.();
  }
  const readout=matched.map(c=>c?.latestQuoteAt??'').filter(Boolean).sort()[0];
  const fpoints=(chain?.forecastIndicators??[]).filter(p=>p.timestamp.slice(0,10)<=selectedExpiry);
  const observed=chain?.underlyingIndicators;
  const pathPrices=fpoints.flatMap(p=>[p.upper[2],p.lower[0],...(p.vwap??[])]);
  const high=Math.max(...pathPrices),low=Math.min(...pathPrices);
  const momentum=fpoints.flatMap(p=>[...(p.macd??[]),...(p.macdSignal??[])]);
  const momentumScale=Math.max(.000001,...momentum.map(Math.abs));
  function projectedLine(key:'macd'|'macdSignal'|'vwap',color:string){
    let connected=false;
    const d=fpoints.map((point,index)=>{
      const value=point[key]?.[1];
      if(value==null||!Number.isFinite(value)){connected=false;return '';}
      const x=5+240*index/Math.max(1,fpoints.length-1);
      const y=key==='vwap'?80-74*(value-low)/(high-low||1):42-37*value/momentumScale;
      const command=connected?'L':'M';
      connected=true;
      return command+x+' '+y;
    }).join(' ');
    return <path d={d} stroke={color} strokeWidth="1.5" fill="none"/>;
  }
  const shortest=chain?.expirations.filter(d=>Date.parse(d)>Date.now()).sort((a,b)=>
    Math.abs(Date.parse(a)-Date.now()-30*86400000)-Math.abs(Date.parse(b)-Date.now()-30*86400000))[0];
  useEffect(()=>{
    if(active&&demo&&!expiry&&shortest)onExpiry(shortest);
  },[active,demo,expiry,shortest,onExpiry]);
  const lowerTabs=<><button aria-pressed={lowerView==='price'} onClick={()=>setLowerView('price')}>Price × date</button>
    <button aria-pressed={lowerView==='chain'} onClick={()=>setLowerView('chain')}>Chain</button></>;
  const quoteMeta=<span className="studio-sheet-meta"
    title={`${chain?.provider??'—'} · ${chain?.quoteFeed??'No quote'} · ${timestamp(readout)}${chain?.limited?' · nearest 100':''}`}>
    {chain?.quoteFeed??'No quote'} · {timestamp(readout)}</span>;
  return <section className="options-workbench studio" aria-label="Options strategy workbench" hidden={!active}>
    <header className="studio-header">
      <div className="studio-tools studio-mainbar">
        <form onSubmit={e=>{e.preventDefault();onLoadSymbol();}}><input aria-label="Options ticker" value={symbolDraft} placeholder="Ticker" maxLength={32}
          onChange={e=>onSymbolDraft(e.target.value.toUpperCase())}/></form>
        <button aria-label="Refresh chain" title={'Refresh chain · '+timestamp(readout)} onClick={()=>refresh(v=>v+1)}>↻</button>
        <span className="studio-quote-indicator" title={`${frozen||quoteBasis==='saved'?'Saved':chain?.marketStatus??'Last close'} · ${chain?.quoteFeed??'No quote'} · ${timestamp(readout)}`}>
          {(frozen||quoteBasis==='saved'?'Saved':chain?.marketStatus??'Last close').split(' · ')[0]} · {chain?.quoteFeed??'No quote'}</span>
        <select aria-label="Expiration" title={selectedExpiry?selectedExpiry+(remaining!==null?' · '+remaining+'d':''):'Expiration'} value={selectedExpiry} disabled={!chain?.expirations.length} onChange={e=>{
          remember();setDraft(undefined);setHedge(undefined);setLater('');setFocusLeg(0);setIv({});setFrozen(false);setQuoteBasis('market');
          if(!strategy)setTemplate('call');onExpiry(e.target.value);
        }}>
          {(!selectedExpiry||!chain?.expirations.includes(selectedExpiry))&&<option value={selectedExpiry}>{selectedExpiry?selectedExpiry.slice(5):'Expiry'}</option>}
          {chain?.expirations.map(d=><option key={d}>{d.slice(5)} · {Math.max(0,Math.round((Date.parse(d)-Date.parse(localDate(new Date().toISOString())))/86400000))}d</option>)}
        </select>
        <label>×<input aria-label="Strategy quantity" type="number" min="1" max="10000" value={lots}
          onChange={e=>{const n=Number(e.target.value);if(Number.isInteger(n)&&n>0&&n<=10000)apply(allLegs.map(l=>({...l,quantity:l.quantity*n/lots})),0,true);}}/></label>
        <div className="studio-spacer"/>
        {role==='quant'&&!saved&&<a style={{color:'#7adcdc'}} href={demoUrl.href}>QQQ Reversion</a>}
        {(['Library','Risk','Forecast'] as const).map(p=>
          <button key={p} aria-label={p==='Library'?'Strategies':undefined} aria-pressed={panel===p} onClick={()=>toggle(p)}>
            {p==='Library'?<>Strategies <small>{activeName}</small></>:p}{p==='Forecast'&&overlay?' •':''}</button>)}
        <div className="studio-spacer"/>
        <button aria-label="Save strategy" title="Save strategy" disabled={!valuation||saving||quoteBasis==='saved'}
          onClick={()=>{if(!title.trim())rename(symbol+' · '+activeName);setSaveOpen(value=>!value);}}>
          <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2zM17 21v-8H7v8M7 3v5h8" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round"/></svg></button>
        <button title={role==='quant'?'Evaluate strikes':'Open in Quant'} disabled={role==='quant'?!valuation||saving:!onOpenQuantOptions}
          onClick={evaluateNow}>Evaluate</button>
        <span className="studio-undo-actions">
        <button title="Undo" aria-label="Undo" disabled={!past.length} onClick={()=>{redo(f=>[...f,snapshot()]);recall(past.at(-1)!);undo(p=>p.slice(0,-1));}}>↶</button>
        <button title="Redo" aria-label="Redo" disabled={!future.length} onClick={()=>{undo(p=>[...p,snapshot()]);recall(future.at(-1)!);redo(f=>f.slice(0,-1));}}>↷</button>
        </span>
      </div>
      {saveOpen&&<form className="studio-tools studio-save" onSubmit={e=>{e.preventDefault();void saveNow();}}>
        <input aria-label="Strategy name" value={title} placeholder={symbol+' · '+comparisonName} maxLength={90}
          onChange={e=>rename(e.target.value)}/>
        <button disabled={!valuation||saving||quoteBasis==='saved'}>Save</button>
        {plan&&<button type="button" onClick={()=>{setPlan(undefined);setFrozen(false);rename(plan.title+' copy');}}>Duplicate</button>}
        {!!history.length&&<details><summary>Saved</summary>
          {history.map(v=><button type="button" key={v.runId} onClick={()=>loadPlan(v)}>{v.title} · r{v.revision}</button>)}
        </details>}
      </form>}
      {demo&&<div className="studio-tools">
        {['reversion_credit','count_reversion','count_reversion_harvest'].map((id,i)=><button key={id} aria-pressed={template===id}
          onClick={()=>{setTemplate(id);setDraft(undefined);setHedge(undefined);setFocusLeg(0);setFrozen(false);}}>{['Original','Count','Count + Harvest'][i]}</button>)}
        <span>Underlying tests</span>{demoStatus}
        {demoStudies.map(s=>{
          const link=new URL(window.location.href);
          link.searchParams.set('quantView','optimization');link.searchParams.set('population','all');link.searchParams.set('quantStudy',s.id);
          link.searchParams.delete('strategy');link.searchParams.delete('receipt');link.searchParams.delete('market');
          return <a key={s.id} style={{color:'#7adcdc'}} href={link.href} title={s.definition.first+' to '+s.definition.last}>{s.name.replace('QQQ Reversion ','')}</a>;
        })}
        <button aria-label="Close comparison" onClick={()=>setDemo(false)}>×</button>
      </div>}
    </header>
    {(notice||chainError||current?.error||chain?.reason)&&<div role="status" className="studio-note">{notice||chainError||chain?.reason||'Chain unavailable.'}
      {notice&&<button aria-label="Dismiss" onClick={()=>setNotice('')}>×</button>}</div>}
    <div className="studio-space">
      <main ref={scroller} className="studio-canvas" onScroll={measureScroll}>
        {strategy?.conditions&&<div className="studio-note">{strategy.conditions.join(' · ')||'Setup met · research only'}
          {strategy.capture&&' · Premium capture '+strategy.capture*100+'%'}
          {!!strategy.assessment?.samples&&' · '+strategy.assessment.aligned+'/'+strategy.assessment.samples+' paths aligned'}</div>}
        {valuation&&selectedPrice!=null?<OptionPayoff data={valuation} price={selectedPrice} spot={spot}
          handles={allLegs.map((l,i)=>({...l,strike:priced[i]!.strike}))} selected={selectedCell}
          comparisons={comparisons} onPin={pinCurrent} focus={selected} onFocus={setFocusLeg} onStrike={moveStrike} onPrice={p=>{setProbePrice(p);setModeledCell(undefined);}}/>
          :<div className="studio-placeholder" role={chain&&invalid||result?.error?'alert':'status'}>{!current?'Reading option chain…':result?.error||invalid||(key?'Pricing strategy…':'Select a listed expiration.')}</div>}
        <div className="studio-tools studio-editbar" aria-label="Strategy legs">
          {allLegs.length>1&&allLegs.map((l,i)=><button key={i} className="studio-leg-chip" data-side={l.side} aria-pressed={selected===i} onClick={()=>setFocusLeg(i)}>
            <b>{l.side.toUpperCase()} {l.quantity} {l.right.toUpperCase()} {matched[i]?.strike??l.strike??'—'}</b>
            <small>{(l.expiry||selectedExpiry).slice(5)} · {money(priced[i]?.premium)} {i===legs.length?'hedge':''}</small>
          </button>)}
          {strategy?.stockLeg&&<span>{strategy.stockLeg.quantity*lots} shares · {money(strategy.stockLeg.entryPrice)}</span>}
          {leg&&<>
          <select aria-label={name+' side'} value={leg.side} onChange={e=>updateLeg(selected,{side:e.target.value as Leg['side']})}>
            <option value="buy">Buy</option><option value="sell">Sell</option></select>
          <select aria-label={name+' type'} value={leg.right} onChange={e=>{const target=match({...leg,right:e.target.value as Right},leg.strike??spot??0);
            if(target)selectContract(selected,target);else updateLeg(selected,{right:e.target.value as Right,contract:undefined});}}>
            <option value="call">Call</option><option value="put">Put</option></select>
          <select className="studio-contract" title={row?.contract} aria-label={name+' contract'} value={row?.contract??''} onChange={e=>{
            const c=allRows.find(r=>r.contract===e.target.value);if(c)selectContract(selected,c);}}>
            <option value="" disabled>Contract</option>
            {allRows.filter(r=>r.right===leg.right).map(c=><option key={c.contract} value={c.contract} title={c.contract}
              aria-label={c.strike+' · '+c.contract}>{c.strike}</option>)}
          </select>
          <label>×<input type="number" min="1" step="1" aria-label={name+' quantity'} value={leg.quantity||''} onChange={e=>updateLeg(selected,{quantity:Number(e.target.value)})}/></label>
          <span title={timestamp(row?.latestQuoteAt)}>{money(row?.bid)} / {money(row?.ask)}</span>
          </>}
          <button className="studio-leg-remove" aria-label="Remove leg" title="Remove selected leg" disabled={allLegs.length===1||!!strategy?.stockLeg} onClick={()=>{
            remember();if(selected===legs.length)setHedge(undefined);else setDraft(legs.filter((_,i)=>i!==selected));
            setTemplate('custom');setFocusLeg(0);setIv({});setFrozen(false);
          }}>−</button>
          <button className="studio-leg-add" aria-label="Add leg" disabled={!!hedge||legs.length>=4||!!strategy?.stockLeg} onClick={()=>{const c=contracts.filter(r=>available(r)&&!chosen.includes(r.contract))
            .sort((a,b)=>Math.abs(a.strike-(spot??0))-Math.abs(b.strike-(spot??0)))[0];if(c)apply([...legs,contractLeg(c,'buy')],legs.length);}}>＋</button>
          {leg&&<><div className="studio-spacer"/>
            <label>Drag<select aria-label="Move linked strikes" value={group} onChange={e=>link(e.target.value)}>{['Single','All','Centers','Wings'].map(s=><option key={s}>{s}</option>)}</select></label>
            <label>IV<input type="range" min="-25" max="25" step="1" aria-label="Volatility shift" value={shock} onChange={e=>ivChange(Number(e.target.value))}/>{shock>0?'+':''}{shock} pts</label></>}
        </div>
        {row&&(!hasUsableQuote(row)||!shareDeliverable(row,symbol))&&<p role="alert">{!shareDeliverable(row,symbol)?'share deliverable unverified':'quote unavailable for pricing'}</p>}
        <TradingPullTab label="Scroll payoff and lower Options workspace"
          hint="Drag to scroll between payoff and the lower workbook section. Click to jump to the other section."
          size={scrollWindow.top} room={scrollWindow.room} grab
          onResize={size=>scrollWorkbook(size)} onRestore={toggleWorkbookScroll}/>
        {lowerView==='price'?<>
          {valuation?<OptionHeatmap key={key} data={valuation} selected={selectedCell} spot={spot} ivLabel={ivLabel} tabs={lowerTabs} meta={quoteMeta}
            onSelect={cell=>{setModeledCell({key,cell});setProbePrice(cell.price);}}/>:
            <div className="studio-tools studio-sheetbar" role="group" aria-label="Options lower workspace">{lowerTabs}</div>}
          {valuation&&<OptionRiskComparison data={valuation} spot={spot} allocation={saved?.strategyAllocationUsd??0} portfolio={portfolioValue??undefined}/>}
        </>:<>
          <div className="studio-lower-chain">
          <ContractGrid rows={contracts} chosen={chosen} spot={spot} leading={lowerTabs} meta={quoteMeta} pick={(c,side,append)=>{
            if(!append&&leg)selectContract(selected,c,side);
            else if(legs.length<4&&!hedge&&!strategy?.stockLeg)apply([...legs,contractLeg(c,side)],legs.length);
            else setNotice('This draft cannot add another leg.');
          }}/>
          </div>
        </>}
      </main>
      <RightGlassDrawer isOpen={active&&panel!==null} title={panel==='Library'?'Strategies':panel??'Strategies'}
        onOpen={()=>open(lastPanel)} onClose={closePanel} collapsedLabel={null}
        openAriaLabel="Open Options inspector" storageKey={'liquidaity.options.inspector.'+role}
        defaultWidth={420} minWidth={300} maxWidth={680} compact top={42} right={5} bottom={5}
        dataTestId="options-context-inspector">
        {panel&&<div className={'studio-panel studio-inspector-panel studio-'+panel} aria-label={panel}>
        {panel==='Library'&&<>
          <details><summary>Target Harvest &amp; Reversion</summary>
          <form className="studio-tools" onSubmit={e=>{
            e.preventDefault();const values=Object.fromEntries([...new FormData(e.currentTarget)].filter(([,v])=>!!v)) as Record<string,string>;
            configure({...values,fees});if(shortest)onExpiry(shortest);setDraft(undefined);setHedge(undefined);setTemplate('call');setFocusLeg(0);
          }}>
            <label>Approved sale target $<input name="saleTarget" type="number" min=".01" step=".01" defaultValue={research.saleTarget}/></label>
            <label>Long expiry<input type="date" name="longExpiry" defaultValue={research.longExpiry}/></label>
            {symbol!=='QQQ'&&<label>Wing $<input name="wingWidth" type="number" min=".01" step=".01" defaultValue={research.wingWidth}/></label>}
            <label>Max loss per spread $<input name="maxRisk" type="number" min="1" defaultValue={research.maxRisk}/></label>
            <button>Find 30-day contracts</button>
          </form></details>
          <StrategyLibrary items={candidates} selected={template} choose={choose}/>
          <button onClick={()=>{remember();setTemplate('custom');setDraft(legs);closePanel();}}>Custom multi-leg</button>
          {nextExpiry&&<details><summary>Calendar &amp; diagonal</summary>
            <select aria-label="Later expiry" value={later} onChange={e=>setLater(e.target.value)}>
              <option value="">Select second expiry</option>{laterDates.map(d=><option key={d}>{d}</option>)}</select>
            {later&&back?.expiry===later&&['Calendar','Diagonal','Double calendar','Double diagonal'].map(kind=>{
              const pair=(right:Right)=>{
                const sorted=contracts.filter(c=>c.right===right&&available(c)&&spot&&(right==='call'?c.strike>=spot:c.strike<=spot))
                  .sort((a,b)=>Math.abs(a.strike-spot!)-Math.abs(b.strike-spot!));
                const far=back.contracts.filter(c=>c.right===right&&available(c));
                for(const n of sorted){
                  const b=far.filter(c=>kind.toLowerCase().includes('diagonal')?(right==='call'?c.strike<n.strike:c.strike>n.strike):c.strike===n.strike)
                    .sort((a,b)=>Math.abs(a.strike-n.strike)-Math.abs(b.strike-n.strike))[0];
                  if(b)return [contractLeg(n,'sell'),contractLeg(b,'buy')];
                }
                return [];
              };
              const parts=kind.startsWith('Double')?[...pair('put'),...pair('call')]:pair('call');
              return <button key={kind} disabled={parts.length!==(kind.startsWith('Double')?4:2)}
                onClick={()=>choose({id:'custom',family:'Volatility',label:kind,legs:parts})}>{kind}</button>;
            })}
          </details>}
          {history.map(v=><button key={v.runId} onClick={()=>loadPlan(v)}>{v.title} · r{v.revision}</button>)}
        </>}
        {panel==='Risk'&&<>
          <p>Analysis only · Buying power {money(optionsBuyingPower)} · Broker margin unverified.</p>
          {strategy?.reason&&<p>{strategy.reason}</p>}
          {valuation?.frontExpiry&&<p>Front expiration closes the remaining contracts at model values. Assignment, exercise and subsequent stock exposure are separate risks.</p>}
          <div className="studio-tools">
      <label>Premium basis<select value={quoteBasis} onChange={event => setQuoteBasis(event.target.value as typeof quoteBasis)}>
        <option value="market">Latest ask to buy / bid to sell</option><option value="mid">Latest midpoint scenario</option>
        {saved?.quote && selectedExpiry === expiryDate && <option value="saved">Original saved quote</option>}
      </select></label>
          <button disabled={!legs.length||!!strategy?.stockLeg} onClick={()=>{
            remember();setFocusLeg(0);setHedge(hedge?undefined:selectLegs(legs[0].right==='call'?'put':'call',contracts,spot)[0]);
          }}>{hedge?'Remove hedge':'Add same-expiry hedge'}</button></div>
    {chain?.holdings?.status==='available' && <dl className="options-controls" aria-label="Portfolio coverage">
      <div><dt>Shares held</dt><dd>{chain.holdings.brokerShares}</dd></div>
      <div><dt>Available for coverage</dt><dd>{chain.holdings.coverEligibleShares}</dd></div>
      <div><dt>Available to sell</dt><dd>{chain.holdings.discretionarySellableShares}</dd></div>
      <div><dt>Options collateral</dt><dd>{money(chain.holdings.cashCollateralUsd)}</dd></div>
      <div><dt>Available cash</dt><dd>{money(chain.holdings.availableCashUsd)}</dd></div>
    </dl>}
    {strategy && <p className="options-status">{strategy.label} · indicative research scenario · broker collateral unverified</p>}
    {strategy?.stockLeg && <p>{strategy.stockLeg.quantity * (legs[0]?.quantity || 1)} {symbol} shares at recorded basis {money(strategy.stockLeg.entryPrice)}
      {' · '}{strategy.maximumContracts} eligible {strategy.maximumContracts===1?'contract':'contracts'}</p>}
    {!!chain?.optionPositions?.length && <details><summary>Options assignments</summary>
      {chain.optionPositions.map(row=><p key={row.assignmentId}>{row.strategy.replaceAll('_',' ')} · {row.expiry??'Pending expiry'}
        {' · '}{row.openQuantity??0} open · {row.status}</p>)}
    </details>}
    {valuation?.condor && <p className="options-status">
      Put / call wings {money(valuation.condor.putWidth)} / {money(valuation.condor.callWidth)}
      {' · '}{valuation.condor.multiplier}× · expiration risk {money(valuation.condor.maxLoss)}
      {' · '}early assignment can leave a stock position
    </p>}
    {library.some(row=>row.reason) && <details><summary>Strategy data requirements</summary>
      {library.filter(row=>row.reason).map(row=><p key={row.id}>{row.label} — {row.reason}</p>)}
    </details>}
    {saved?.quote && <p className="options-status">Saved indicative bid / ask {money(saved.quote.bid)} / {money(saved.quote.ask)}
      {' · '}{timestamp(saved.quote.observed_at)} · historical{saved.roundTripCost == null && ' · saved fees unknown'}</p>}
          <h4>Quote details</h4>
          {matched.map((c,i)=>c&&<p key={i}><b>{c.contract}</b> {timestamp(c.latestQuoteAt)} · {c.style} · ×{c.multiplier}
            <br/>{money(c.bid)} × {c.bidSize??'—'} {c.bidExchange} / {money(c.ask)} × {c.askSize??'—'} {c.askExchange} · OI {c.openInterest??'—'} · Vol {c.optionVolume??'—'}
            <br/>Δ {c.delta??'—'} Γ {c.gamma??'—'} Θ {c.theta??'—'} Vega {c.vega??'—'}</p>)}
          {legs.some(l=>l.side==='sell')&&<p>Short legs can be assigned early and require additional shares or cash.</p>}
          <h4>Assumptions</h4>
      <p>American or European binomial model with constant IV, rate and dividend yield through exit. Scenarios use theoretical marks and the stated round-trip fees.</p>
      <div className="options-controls">
        <label>Round-trip fees / contract<input aria-label="Round-trip fees per contract" type="number" min="0" step=".01" value={fees}
          onChange={event => setFees(event.target.value)} /></label>
        <label>Valuation date<input type="date" value={asOf} onChange={event => setAsOf(event.target.value)} /></label>
        <label>Annual rate %<input type="number" step=".1" value={rate} onChange={event => setRate(event.target.value)} /></label>
        <label>Annual dividend yield %<input type="number" step=".1" value={dividend} onChange={event => setDividend(event.target.value)} /></label>
        {allLegs.map((_, index) => <label key={index}>{index === legs.length ? 'Hedge' : 'Leg ' + (index + 1)} IV %
          <input type="number" step=".1" min=".1" value={iv[index] ?? ''}
            placeholder={quoteBasis === 'saved' && index === 0 ? 'Required' : matched[index]?.impliedVolatility == null
              ? 'Required' : (matched[index].impliedVolatility! * 100).toFixed(1)}
            onChange={event => setIv({ ...iv, [index]: event.target.value })} />
        </label>)}
      </div>
        </>}
        {panel==='Forecast'&&<>
          {observed&&<section aria-label="Underlying stock indicators">
            <h4>{symbol} · {observed.timestamp.slice(0,10)}</h4>
            <p>Bollinger / RSI · {observed.signal==null?'Unavailable':observed.signal>0?'Lower-band extreme':observed.signal<0?'Upper-band extreme':'Neutral'} · RSI {observed.rsi?.toFixed(1)??'—'}</p>
            <p>MACD {observed.macd?.toFixed(3)??'—'} · Signal {observed.macdSignal?.toFixed(3)??'—'}</p>
            <p>Swing VWAP {observed.vwap==null?'—':money(observed.vwap)} {observed.vwapAnchorTimestamp&&'· anchored '+observed.vwapAnchorTimestamp.slice(0,10)}</p>
          </section>}
          {fpoints.length>0&&<><h4>Projected Bollinger Bands</h4>
            <svg viewBox="0 0 250 86">{(['upper','middle','lower'] as const).map(name=>
              <polyline key={name} points={fpoints.map((p,i)=>[5+240*i/Math.max(1,fpoints.length-1),80-74*(p[name][1]-low)/(high-low||1)].join(',')).join(' ')}
                fill="none" stroke={name==='middle'?'#ffbd72':'#73cde2'} strokeDasharray="4 2"/>)}
              {projectedLine('vwap','#c4a0ff')}</svg>
            {fpoints.some(p=>p.vwap)&&<small style={{color:'#c4a0ff'}}>Swing VWAP · median by lead</small>}
            {momentum.length>0&&<><h4><span style={{color:'#76e0c0'}}>MACD</span> / <span style={{color:'#ffbd72'}}>signal</span> · median by lead</h4>
              <svg viewBox="0 0 250 86" aria-label="Projected MACD and signal">
                <path d="M5 42H245" stroke="#456067"/>{projectedLine('macd','#76e0c0')}{projectedLine('macdSignal','#ffbd72')}
              </svg></>}
            <h4>Forecast RSI · median by lead</h4><svg viewBox="0 0 250 100">
              {[30,70].map(level=><g key={level}><text x="0" y={100-level} fill="#bfd9dd" fontSize="10">{level}</text><path d={'M18 '+(100-level)+'H250'} stroke="#456067"/></g>)}
              <polyline points={fpoints.map((p,i)=>[18+230*i/Math.max(1,fpoints.length-1),100-p.rsi[1]].join(',')).join(' ')} fill="none" stroke="#76e0c0"/></svg></>}
          {chain?.confidenceCount?<section>
            <h4>Confidence Count · {chain.confidenceCount.directionalCount.toFixed(2)}</h4>
            <p>{timestamp(chain.confidenceCount.cutoff)} · {chain.confidenceCount.timeframe} · {chain.confidenceCount.availableAfter&&Date.parse(chain.confidenceCount.availableAfter)>Date.now()?'Open horizon':'Historical'}</p>
            <p>Kronos immediate {chain.confidenceCount.kronosImmediateContribution?.toFixed(2)??'—'} · Later {chain.confidenceCount.kronosFutureContribution?.toFixed(2)??'—'}</p>
            {chain.confidenceCount.fitness.map(v=><p key={v.model}>{v.model} · fit {v.fit?.toFixed(3)??'—'}</p>)}
          </section>:<p>No saved Confidence Count for this ticker assignment.</p>}
          {overlay&&selectedForecast&&<p>Saved forecast · {timestamp(selectedForecast.cutoff)} {forecastCoversExpiry?'':'· expiry outside coverage'}</p>}
          <button disabled={role!=='quant'} aria-pressed={overlay} onClick={()=>showForecast(!overlay)}>Kronos overlay</button>
          {(chain?.forecasts??[]).map(f=><button key={f.id} aria-pressed={forecastEvidence?.id===f.id}
            onClick={()=>{onForecastEvidence?.(f.id);showForecast(true);}}>{f.label} · {f.cutoff.slice(0,10)} → {f.targets.at(-1)?.slice(0,10)}</button>)}
          {!forecastEvidence?.id&&<p>Choose a saved Kronos forecast with the same underlying and expiration in Quant.</p>}
        {role==='quant'&&<label>Saved Kronos forecast ID
          <input key={forecastEvidence?.id??symbol} maxLength={36} defaultValue={forecastEvidence?.id??''}
            onBlur={event=>{const id=event.target.value.trim();if(id!==(forecastEvidence?.id??''))onForecastEvidence?.(id);}}/>
        </label>}
    {expiryProjection?.chart&&<ForecastCandles symbol={symbol} timeframe="1Day" forecast={expiryProjection.chart}
      targets={expiryProjection.targets} referenceLevels={[
        ...expiryProjection.touches.map(({right,strike})=>({price:strike,title:`${right==='call'?'Call':'Put'} strike`,color:'#d9a351'})),
        ...((valuation?.combined??valuation?.idea)?.breakevens??[]).map(price=>({price,title:'Break-even',color:'#73c8cb'})),
      ]}/>}
      {range && <details open><summary>Weighted expiry scenarios · {range.completePaths} complete paths</summary>
        <p>{(100*range.containment).toFixed(1)}% inside short strikes · average expiry {money(range.terminalMean)}
          {' · '}mean maximum breach {money(range.expectedBreach)} per share</p>
        <p>{range.touches.map(touch=>money(touch.strike)+' touched '+(touch.fraction*100).toFixed(1)+'%').join(' · ')}</p>
        <p>Scenario frequencies · {(100*range.coveredWeight).toFixed(1)}% complete origin weight · {range.independentSessions} resolved sessions</p>
        <p>10–90% range · weighted {money(range.distribution.p10)}–{money(range.distribution.p90)}
          {' · '}equal origins {range.distribution.unweighted.map(money).join('–')}
          {range.distribution.empirical && ' · historical '+range.distribution.empirical.map(money).join('–')}</p>
        <p>Persistence {money(range.distribution.persistence)} · realized volatility move ±{money(range.distribution.realizedMove)}</p>
      </details>}
      {selectedExpiry&&!forecastCoversExpiry&&<p>Choose an expiry covered by the forecast, through {forecastEvidence?.targets.at(-1)?.slice(0,10)}.</p>}
      {valuation?.forecastExpiry&&<div aria-label="Forecast expiry scenarios">
        <p>{valuation.forecastExpiry.model} · {valuation.forecastExpiry.completeRangeSamples}/{valuation.forecastExpiry.samples} complete ranges · {valuation.forecastExpiry.positivePayoffs}/{valuation.forecastExpiry.validTerminalSamples} positive modeled expiry payoffs</p>
        {valuation.forecastExpiry.completeRangeSamples>0&&<p>Sampled underlying range {money(Math.min(...valuation.forecastExpiry.sampledLows))} to {money(Math.max(...valuation.forecastExpiry.sampledHighs))}</p>}
        {valuation.forecastExpiry.touches.map(touch=><p key={touch.right+touch.strike}>
          {touch.right} {money(touch.strike)} · {touch.observed}/{valuation.forecastExpiry!.samples} observed touches
          {touch.unknown>0&&` · ${touch.unknown} unresolved paths`}
        </p>)}
      </div>}

        </>}
        {panel==='Compare'&&<>
          {comparisons.map((item,i)=>{const q=item.data.combined??item.data.idea;return <div key={i}>
            <label style={{color:item.color}}><input type="checkbox" checked={item.visible} onChange={()=>compare(items=>items.map((v,j)=>i===j?{...v,visible:!v.visible}:v))}/>{item.name}</label>
            <p>Net cost {money(q.entryCost)} · Loss {item.data.frontExpiry?'Modeled':q.maxLoss===null?'Unbounded':money(q.maxLoss)}
              · Gain {item.data.frontExpiry?'Modeled':q.maxProfit===null?'Unbounded':money(q.maxProfit)}</p>
          </div>})}
          {!!comparisons.length&&<button onClick={()=>compare([])}>Clear comparison</button>}
        </>}
        {panel==='Evaluate'&&role==='quant'&&<>
            <div className="studio-tools">
              <select aria-label="Strategy family" value={family} onChange={e=>setFamily(e.target.value)}>
                <option value="credit-condor">Iron condor</option><option value="broken-fly">Broken wing</option>
                <option value="credit-condor,broken-fly">Both families</option><option value="count-condor">CountCondor</option></select>
              <label>Max loss $<input type="number" min="1" value={budget} onChange={e=>setBudget(e.target.value)}/></label>
              <label>Min OI<input type="number" min="0" value={minInterest} onChange={e=>setInterest(e.target.value)}/></label>
              <label>Max lots<input type="number" min="1" max="10" value={maxLots} onChange={e=>setLots(e.target.value)}/></label>
              <button disabled={!valuation||saving} onClick={()=>void action('evaluate')}>Evaluate strikes</button>
            </div>
            {front&&front.key===key&&<><h4>Pareto · {front.rows.length} of {front.evaluated}</h4>
              <p>Max loss → · Max gain ↑ · Size by spread cost</p>
              <svg viewBox="0 0 282 156" aria-label="Options Pareto front">
                <path d="M14 6 V140 H275" stroke="#486471" fill="none"/>
                {front.rows.map(v=><circle key={v.id} role="button" tabIndex={0} aria-label={v.label+' '+money(v.profit)}
                  onClick={()=>choose({id:'custom',family:'Quant',label:v.label,legs:v.legs})}
                  onKeyDown={e=>{if(e.key==='Enter')choose({id:'custom',family:'Quant',label:v.label,legs:v.legs});}}
                  cx={16+246*v.loss/Math.max(...front.rows.map(r=>r.loss),1)} cy={136-122*v.profit/Math.max(...front.rows.map(r=>r.profit),1)}
                  r={3+7*Math.sqrt(v.spread/Math.max(1,...front.rows.map(r=>r.spread)))} fill={v.cost<0?'#4bd2b4':'#b599eb'} opacity=".8">
                  <title>{v.label} · gain {money(v.profit)} · loss {money(v.loss)} · spread {money(v.spread)}</title></circle>)}
              </svg>
              <p>Aqua credit · Violet debit. Limits at expiry, no historical fills.</p>
              {front.rows.map(v=><button key={v.id} onClick={()=>choose({id:'custom',family:'Quant',label:v.label,legs:v.legs})}>
                {v.label} · +{money(v.profit)} / −{money(v.loss)}</button>)}</>}
        </>}
        </div>}
      </RightGlassDrawer>
    </div>
  </section>;
}

export function PortfolioOptionDrafts({projectId,deckId,cardId,symbol,onOpen}:{
  projectId:string;deckId:string;cardId:string;symbol:string;onOpen:(ticker:string,expiry:string,id:string)=>void;
}){
  const [rows,setRows]=useState<(Pick<Plan,'runId'|'title'|'revision'|'expiry'>&{symbol:string})[]>([]);
  const [error,setError]=useState(false);
  const [show,setShow]=useState(false);
  useEffect(()=>{
    if(!show)return;
    const ctrl=new AbortController();
    setError(false);setRows([]);
    applicationFetch('/api/trading/options/ideas?'+new URLSearchParams({projectId,deckId,cardId,symbol}),
      {credentials:'include',signal:ctrl.signal}).then(async r=>{
        if(!r.ok)throw Error();
        const body=await r.json();if(!ctrl.signal.aborted)setRows(body.drafts??[]);
      }).catch(()=>{if(!ctrl.signal.aborted)setError(true);});
    return ()=>ctrl.abort();
  },[projectId,deckId,cardId,symbol,show]);
  return <details className="portfolio-plans" onToggle={e=>setShow(e.currentTarget.open)}>
    <summary>Options drafts</summary>
    {error?<p>Options drafts unavailable.</p>:rows.map(r=><button key={r.runId}
      onClick={()=>onOpen(r.symbol,r.expiry,r.runId)}>{r.title} · r{r.revision} · Analysis only</button>)}
  </details>;
}
