/**
 * Entity: Trading
 * Relationship: Presents listed options research strategies, CountCondor drafts, saved proposals, quotes and expiry scenarios.
 */
import { useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { Idea } from './OptionsIdeas';
import OptionPayoff, { OptionHeatmap, OptionRiskComparison, optionMoney as money, payoffAt,
  type ModeledCell, type Scenarios } from './OptionPayoff';
import { ForecastCandles } from './KronosForecastPanel';

type Right = 'call' | 'put';
type Style = 'american' | 'european';
type Leg = { right: Right; side: 'buy' | 'sell'; quantity: number; contract?: string; strike?: number };
type Contract = {
  contract: string; right: Right; expiry: string; strike: number; multiplier: number; style?: Style | null;
  rootSymbol?: string; deliverables?: { symbol?: string; amount?: string | number; type?: string; settlement_type?: string }[] | null;
  openInterest?: number; observedOn?: string; optionVolume?: number; optionVolumeBar?: string;
  bid?: number; ask?: number; bidSize?: number; askSize?: number; latestQuoteAt?: string;
  bidExchange?: string; askExchange?: string; impliedVolatility?: number;
};
type Chain = {
  status: 'available' | 'unavailable'; reason?: string; underlyingPrice?: number; underlyingAsOf?: string;
  underlyingFeed?: string; provider?: string; quoteFeed?: string; expirations: string[]; expiry?: string;
  contracts: Contract[]; limited?: boolean;
  strategies?: {id:string; family:string; label:string; legs:Leg[]; reason?:string; spreads?:number[];
    maximumContracts?:number; reservedSharesPerContract?:number; collateralPerContractUsd?:number;
    stockLeg?:{symbol:string;quantity:number;entryPrice:number}}[];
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
  forecastEvidence?: {id:string;targets:string[]};
  onForecastEvidence?:(id:string)=>void;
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
  role = 'trader', portfolioValue, portfolioCardId, optionsBuyingPower, initialIdea, forecastEvidence, onForecastEvidence,
}: Props) {
  const saved = initialIdea;
  const [template, setTemplate] = useState<string>(saved?.contract && saved.side === 'long' ? saved.contract.right : saved?.contract ? 'custom' : 'call');
  const [draft, setDraft] = useState<Leg[] | undefined>(saved?.contract ? [{ right: saved.contract.right, side: saved.side === 'long' ? 'buy' : 'sell',
      quantity: saved.quantity, strike: saved.contract.strike }] : undefined);
  const [hedge, setHedge] = useState<Leg>();
  const [quoteBasis, setQuoteBasis] = useState<'market' | 'mid' | 'saved'>(saved?.quote ? 'saved' : 'market');
  const [fees, setFees] = useState(String(saved ? (saved.roundTripCost ?? 0) / saved.quantity : 0));
  const [rate, setRate] = useState('');
  const [dividend, setDividend] = useState('');
  const [asOf, setAsOf] = useState(saved?.quote ? localDate(saved.quote.observed_at) : '');
  const [iv, setIv] = useState<Record<number, string>>({});
  const [focusLeg, setFocusLeg] = useState(0);
  const [sort, setSort] = useState<'strike' | 'interest'>('strike');
  const [right, setRight] = useState<'all' | Right>('all');
  const [requestVersion, refresh] = useState(0);
  const [readback, setReadback] = useState<{ request: string; chain?: Chain; error?: boolean }>();
  const [scenario, setScenario] = useState<{ key: string; value?: Scenarios; error?: string }>();
  const [probePrice, setProbePrice] = useState<number>();
  const [modeledCell, setModeledCell] = useState<{ key: string; cell: ModeledCell }>();

  const params = new URLSearchParams({ projectId, deckId, cardId, symbol, ...(expiry ? { expiry } : {}),
    ...(role==='quant' && forecastEvidence?.id ? {forecastId:forecastEvidence.id} : {}) }).toString();
  const request = params + ':' + requestVersion;
  const current = readback?.request === request ? readback : undefined;
  const chain = current?.chain;
  const contracts = chain?.contracts || [];
  const selectedExpiry = expiry || chain?.expiry || '';
  // Contract expiry is the listed calendar date. A saved midnight UTC value
  // still refers to that expiry, even though its New York display date differs.
  const expiryDate = saved?.contract?.expiration.slice(0, 10) || '';
  const library = chain?.strategies ?? [];
  const strategy = library.find(row => row.id === template);
  const builtIn = Object.hasOwn(templates, template) ? template as Template : undefined;
  const vertical = builtIn && templates[builtIn].vertical;
  const legs = draft ?? (builtIn ? selectLegs(builtIn, contracts, chain?.underlyingPrice) : strategy?.legs ?? []);
  const allLegs = hedge ? [...legs, hedge] : legs;
  const matched = allLegs.map(leg => contracts.find(row => row.expiry === selectedExpiry && row.right === leg.right &&
    (leg.contract ? row.contract === leg.contract : row.strike === leg.strike && row.rootSymbol === symbol)));
  const language = role === 'designer' ? 'Design research' : role === 'quant' ? 'Quant research' : 'Paper research';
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
    return { right: leg.right, side: leg.side, quantity: leg.quantity, strike: term.strike, multiplier, premium,
      ...(row && !frozen ? { contract: row.contract } : {}),
      style: term.style ?? null, volatility: volatility == null ? (frozen ? null : row?.impliedVolatility ?? null) : volatility / 100 };
  });
  const invalidShape = builtIn && vertical && (
    legs[0].side !== 'buy' || legs[1].side !== 'sell' || legs[0].right !== templates[builtIn].right ||
    legs[0].right !== legs[1].right || legs[0].quantity !== legs[1].quantity ||
    (priced[0] && priced[1] && (priced[0].multiplier !== priced[1].multiplier ||
      (template === 'bull' ? priced[0].strike >= priced[1].strike : priced[0].strike <= priced[1].strike)))
  );
  const invalidInputs = feeValue == null || feeValue < 0 || Object.values(iv).some(v => v.trim() && (!(Number(v) > 0) || Number(v) > 500)) ||
    (rate.trim() && (Number(rate) < -50 || Number(rate) > 100)) ||
    (dividend.trim() && (Number(dividend) < 0 || Number(dividend) > 100));
  const invalid = !selectedExpiry ? '' : !legs.length ? strategy?.reason || 'Select a strategy available for this chain.'
    : invalidShape ? 'A debit spread requires matched long and short legs, equal quantities and correctly ordered strikes.'
    : invalidInputs ? 'Check fees, IV, rate and dividend assumptions.'
    : priced.some(leg => !leg) ? 'Select every leg with a valid quantity, a quoted contract and verified share deliverable.'
    : vertical && priced[0]!.premium <= priced[1]!.premium
      ? 'The selected quotes do not price this as a debit spread.' : '';
  const forecastCoversExpiry=!forecastEvidence?.targets.length||forecastEvidence.targets.some(stamp=>stamp.slice(0,10)===selectedExpiry);
  const key = !selectedExpiry || invalid || !symbol ? '' : JSON.stringify({
    projectId, deckId, cardId, portfolioCardId, legs: priced.slice(0, legs.length), hedge: hedge ? priced.at(-1) : null,
    expiry: selectedExpiry, spot: chain?.underlyingPrice ?? null, feesPerContract: feeValue,
    asOf: asOf || null, rate: number(rate) == null ? null : Number(rate) / 100,
    dividendYield: number(dividend) == null ? null : Number(dividend) / 100,
    ...(strategy?.stockLeg ? {underlying:symbol,stockStrategy:strategy.id} : {}),
    ...(role==='quant'&&forecastCoversExpiry&&forecastEvidence?.id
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
  const scenarioPnl = selectedCell?.pnl ?? (curve && selectedPrice != null ?
    payoffAt(curve, selectedPrice, valuation?.combined ? 'combined' : 'idea') : null);
  const visibleContracts = contracts.filter(row => right === 'all' || row.right === right);
  if (sort === 'interest') visibleContracts.sort((a, b) => (b.openInterest ?? -1) - (a.openInterest ?? -1) || a.strike - b.strike);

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

  function updateLeg(index: number, patch: Partial<Leg>) {
    const choice = allLegs[index];
    if (!choice) return;
    if (index === legs.length) setHedge({ ...choice, ...patch });
    else setDraft(legs.map((leg, i) => index === i ? { ...leg, ...patch } : leg));
  }

  function selectContract(index: number, row: Contract) {
    if (strategy) setTemplate('custom');
    if (quoteBasis === 'saved' && index === 0 && (row.strike !== saved?.contract?.strike || row.right !== saved?.contract?.right)) setQuoteBasis('market');
    updateLeg(index, { contract: row.contract, strike: row.strike, right: row.right });
  }

  return <section className="options-workbench" aria-label="Options strategy workbench" hidden={!active}>
    <div className="options-workspace-scroll">
    <header className="options-overview">
      <div><h2>{symbol ? symbol + ' options' : 'Options'}</h2>
        <p>{language}</p>
        {chain?.underlyingPrice != null && <p>Underlying close <strong>{money(chain.underlyingPrice)}</strong>
          <time dateTime={chain.underlyingAsOf}>{timestamp(chain.underlyingAsOf)}</time> · {chain.underlyingFeed?.toUpperCase() || 'Feed unavailable'}</p>}


        {saved && <p>Designer idea · <strong>{saved.instrument}</strong></p>}
      </div>
      <button type="button" disabled={!symbol || !current} onClick={() => refresh(version => version + 1)}>Refresh chain</button>
    </header>
    {expiryProjection?.chart&&<ForecastCandles symbol={symbol} timeframe="1Day" forecast={expiryProjection.chart}
      targets={expiryProjection.targets} referenceLevels={[
        ...expiryProjection.touches.map(({right,strike})=>({price:strike,title:`${right==='call'?'Call':'Put'} strike`,color:'#d9a351'})),
        ...((valuation?.combined??valuation?.idea)?.breakevens??[]).map(price=>({price,title:'Break-even',color:'#73c8cb'})),
      ]}/>}
    <form className="options-controls" onSubmit={event => { event.preventDefault(); onLoadSymbol(); }}>
      <label>Ticker<input aria-label="Options ticker" value={symbolDraft} maxLength={32} required
        onChange={event => onSymbolDraft(event.target.value.toUpperCase())} /></label><button type="submit">Load</button>
      <label>Strategy<select value={template} onChange={event => {
        setTemplate(event.target.value); setDraft(undefined); setHedge(undefined); setQuoteBasis('market'); setIv({}); setFocusLeg(0);
      }}>{Object.entries(templates).map(([value, data]) => <option key={value} value={value}>{data.label}</option>)}
        {[...new Set(library.map(row=>row.family))].map(family=><optgroup key={family} label={family}>
          {library.filter(row=>row.family===family).map(row=><option key={row.id} value={row.id} disabled={!row.legs.length}
            title={row.reason}>{row.label}{row.reason?' · unavailable':''}</option>)}
        </optgroup>)}
      </select></label>
      <label>Expiration<select value={selectedExpiry} disabled={!chain?.expirations.length} onChange={event => {
        const next = event.target.value;
        if (strategy) setDraft(undefined);
        else if (draft) setDraft(draft.map(leg => ({ ...leg, contract: undefined })));
        if (hedge) setHedge({ ...hedge, contract: undefined });
        if (next !== expiryDate) setQuoteBasis('market');
        setIv({}); onExpiry(next);
      }}>
        {(!selectedExpiry || !chain?.expirations.includes(selectedExpiry)) && <option value={selectedExpiry}>{selectedExpiry || 'Select expiration'}</option>}
        {chain?.expirations.map(date => <option key={date} value={date}>{date}</option>)}
      </select></label>
      <label>Premium basis<select value={quoteBasis} onChange={event => setQuoteBasis(event.target.value as typeof quoteBasis)}>
        <option value="market">Latest ask to buy / bid to sell</option><option value="mid">Latest midpoint scenario</option>
        {saved?.quote && selectedExpiry === expiryDate && <option value="saved">Original saved quote</option>}
      </select></label>
    </form>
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
    {valuation && selectedPrice != null ? <OptionPayoff data={valuation} spot={chain?.underlyingPrice}
      strikes={priced.flatMap(leg => leg ? [leg.strike] : [])} price={selectedPrice}
      onPrice={price => { setProbePrice(price); setModeledCell(undefined); }} />
      : <p className="options-status" role={result?.error ? 'alert' : 'status'}>
        {result?.error || invalid || (key ? 'Calculating strategy payoff…' : 'Choose an expiration to calculate payoff.')}
      </p>}
    <div className="options-dashboard" aria-label="Options dashboard">
    <section className="options-dashboard-section" aria-label="Strategy builder">
    <h3>Strategy builder</h3>
    <div className="options-legs">
      {allLegs.map((leg, index) => {
        const name = index === legs.length ? 'Hedge' : 'Leg ' + (index + 1);
        const row = matched[index];
        return <fieldset key={name}><legend>{name}</legend>
          <label>Side<select aria-label={name + ' side'} value={leg.side}
            disabled={!!strategy || vertical && index < legs.length || index === legs.length}
            onChange={event => { updateLeg(index, { side: event.target.value as Leg['side'] }); setTemplate('custom'); }}>
            <option value="buy">Buy</option><option value="sell">Sell</option>
          </select></label>
          <label>Type<select aria-label={name + ' type'} value={leg.right}
            disabled={!!strategy || vertical && index < legs.length}
            onChange={event => {
              updateLeg(index, { right: event.target.value as Right, strike: undefined, contract: undefined });
              if (index === 0) { setTemplate('custom'); setQuoteBasis('market'); }
            }}><option value="call">Call</option><option value="put">Put</option></select></label>
          <label>Contract<select aria-label={name + ' contract'} value={row?.contract ?? ''} onChange={event => {
            const item = contracts.find(value => value.contract === event.target.value);
            if (item) selectContract(index, item);
          }}>
            <option value="" disabled>{leg.strike ? money(leg.strike) + ' · ' + leg.right + ' · saved or awaiting chain' : 'Choose contract'}</option>
            {contracts.filter(item => item.right === leg.right).map(item =>
              <option key={item.contract} value={item.contract}>{money(item.strike)} · {item.contract}</option>)}
          </select></label>
          <label>Qty<input aria-label={name + ' quantity'} type="number" min="1" step="1" value={leg.quantity || ''}
            onChange={event => {
              const quantity = Number(event.target.value);
              if (strategy) setDraft(strategy.legs.map(item => ({...item, quantity: item.quantity * quantity / strategy.legs[index].quantity})));
              else if (vertical && index < legs.length) setDraft(legs.map(item => ({ ...item, quantity })));
              else updateLeg(index, { quantity });
            }} /></label>
          {row && <span className="options-leg-quote">Bid / ask {money(row.bid)} / {money(row.ask)}
            {(row.bidSize != null || row.askSize != null) && ' · Size ' + (row.bidSize ?? '—') + ' / ' + (row.askSize ?? '—')}
            {hasUsableQuote(row) ? ' · spread ' + money(row.ask - row.bid) : ' · quote unavailable for pricing'}
            {' · '}{row.multiplier}×{shareDeliverable(row, symbol) ? ' · ' + row.multiplier + ' ' + symbol + ' shares' : ' · share deliverable unverified'}
          </span>}
          {row && <details><summary>Quote and contract details</summary>
            <p>{chain?.provider} · {chain?.quoteFeed || 'Feed unavailable'} · {timestamp(row.latestQuoteAt)}
              {' · '}bid venue {row.bidExchange || '—'} · ask venue {row.askExchange || '—'}</p>
            <p>Open interest {row.openInterest ?? '—'} ({row.observedOn || 'date unknown'}) · Volume {row.optionVolume ?? '—'} ({timestamp(row.optionVolumeBar)})</p>
            <p>{row.style || 'Exercise style unknown'} · {shareDeliverable(row, symbol)
              ? 'Physical share delivery · ' + (row.deliverables?.[0].settlement_type || 'Settlement timing unavailable')
              : 'Deliverable requires verification.'}
              {leg.side === 'sell' && ' Early assignment can leave a stock position and require additional capital.'}</p>
          </details>}
        </fieldset>;
      })}
      <button type="button" disabled={!legs.length || !!strategy} onClick={() => {
        if (hedge) { setHedge(undefined); setFocusLeg(0); }
        else setHedge(selectLegs(legs[0].right === 'call' ? 'put' : 'call', contracts, chain?.underlyingPrice)[0]);
      }}>{hedge ? 'Remove hedge' : 'Add same-expiry hedge'}</button>
    </div>
    </section>
    <section className="options-dashboard-section" aria-label="Price by date">
    <h3>Price × date P/L</h3>
    <details className="options-assumptions"><summary>Valuation assumptions</summary>
      <p>American or European binomial model with constant IV, rate and dividend yield through exit. Scenarios use theoretical marks and the stated round-trip fees.</p>
      <div className="options-controls">
        {role==='quant'&&<label>Saved Kronos forecast ID
          <input key={forecastEvidence?.id??symbol} maxLength={36} defaultValue={forecastEvidence?.id??''}
            onBlur={event=>{const id=event.target.value.trim();if(id!==(forecastEvidence?.id??''))onForecastEvidence?.(id);}}/>
        </label>}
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
    </details>
    <OptionHeatmap data={valuation} selected={selectedCell} onSelect={cell => setModeledCell({ key, cell })} />
    </section>
    <section className="options-dashboard-section" aria-label="Options chain">
    <details className="options-chain"><summary>Listed option chain {contracts.length ? ' · ' + contracts.length + ' contracts' : ''}</summary>
      <p className="options-status" role={current?.error ? 'alert' : 'status'}>
        {!symbol ? 'Choose an underlying.' : !current ? 'Loading listed contracts…'
          : current.error ? 'The options chain could not be loaded for this expiration.'
          : chain?.reason || (chain?.provider || 'Provider unavailable') + ' · ' + (chain?.quoteFeed || 'Feed unavailable') +
            (chain?.limited ? ' · limited to 100 near the underlying' : '')}
      </p>
      {contracts.length > 0 && <>
        <div className="options-controls">
          <label>Assign to<select value={focusLeg} onChange={event => setFocusLeg(Number(event.target.value))}>
            {allLegs.map((_, index) => <option key={index} value={index}>{index === legs.length ? 'Hedge' : 'Leg ' + (index + 1)}</option>)}
          </select></label>
          <label>Type<select value={right} onChange={event => setRight(event.target.value as typeof right)}>
            <option value="all">Calls and puts</option><option value="call">Calls</option><option value="put">Puts</option></select></label>
          <label>Sort<select value={sort} onChange={event => setSort(event.target.value as typeof sort)}>
            <option value="strike">Strike</option><option value="interest">Open interest</option></select></label>
        </div>
        <div className="options-table-wrap"><table className="options-table">
          <thead><tr><th scope="col">Strike</th><th scope="col">Type</th><th scope="col">Bid</th><th scope="col">Ask</th>
            <th scope="col">Open interest</th><th scope="col">IV</th></tr></thead>
          <tbody>{visibleContracts.map(row => <tr key={row.contract} data-selected={matched.some(item => item?.contract === row.contract)}>
            <th scope="row"><button type="button" aria-label={'Select ' + row.contract}
              disabled={row.right !== allLegs[focusLeg]?.right}
              onClick={() => selectContract(focusLeg, row)}>{money(row.strike)}</button></th>
            <td>{row.right === 'call' ? 'Call' : 'Put'}</td><td>{money(row.bid)}</td><td>{money(row.ask)}</td>
            <td>{row.openInterest ?? '—'}</td><td>{row.impliedVolatility ? (row.impliedVolatility * 100).toFixed(1) + '%' : '—'}</td>
          </tr>)}</tbody>
        </table></div>
      </>}
    </details>
    </section>
    <section className="options-dashboard-section" aria-label="Position alternatives">
      <h3>Position alternatives</h3>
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
      {valuation ? <OptionRiskComparison data={valuation} spot={chain?.underlyingPrice}
        allocation={saved?.strategyAllocationUsd ?? 0}
        portfolio={portfolioValue != null && portfolioValue > 0 ? portfolioValue : undefined}
        />
        : <p className="options-status">No priced comparison.</p>}
    </section>
    </div>
    </div>
    <section className="options-risk-footer" aria-label="Pinned risk summary">
      <dl>
        <div><dt>{risk && risk.entryCost < 0 ? 'Net credit' : 'Net cost'}</dt><dd>{risk ? money(Math.abs(risk.entryCost)) : '—'}</dd></div>
        <div><dt>Max loss</dt><dd>{risk?.maxLoss === null ? 'Unbounded' : money(risk?.maxLoss)}</dd></div>
        <div><dt>Max gain</dt><dd>{risk?.maxProfit === null ? 'Unbounded' : money(risk?.maxProfit)}</dd></div>
        <div><dt>Breakeven</dt><dd>{risk?.breakevens.map(money).join(' / ') || '—'}</dd></div>
        {optionsBuyingPower != null && <div><dt>Account options buying power</dt><dd>{money(optionsBuyingPower)}</dd></div>}
        <div><dt>{selectedCell ? 'Modeled P/L' : 'Expiry P/L'}{valuation?.combined ? ' · Hedged' : ''}</dt>
          <dd>{money(scenarioPnl)}<small>{selectedCell ? selectedCell.date + ' · ' + money(selectedCell.price) :
            selectedPrice != null ? 'At ' + money(selectedPrice) : ''}</small></dd></div>
      </dl>

    </section>
  </section>;
}
