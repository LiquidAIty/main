/**
 * Entity: Trading
 * Relationship: Builds a research draft from exact listed contracts or a saved proposal, and presents scoped quotes and scenarios.
 */
import { useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { Idea } from './OptionsIdeas';
import type { PortfolioPlan, PlanLeg, PlanOptions, SavePortfolioPlan } from './PortfolioPlans';
import OptionPayoff, { OptionHeatmap, OptionRiskComparison, optionMoney as money, payoffAt,
  type ModeledCell, type Scenarios } from './OptionPayoff';

type Right = 'call' | 'put';
type Style = 'american' | 'european';
type Leg = { right: Right; side: 'buy' | 'sell'; quantity: number; contract?: string; strike?: number };
type Contract = {
  contract: string; right: Right; expiry: string; strike: number; multiplier: number; style?: Style | null;
  rootSymbol?: string; deliverables?: { symbol?: string; amount?: string | number; type?: string; settlement_type?: string }[] | null;
  openInterest?: number; observedOn?: string; optionVolume?: number; optionVolumeBar?: string;
  bid?: number; ask?: number; bidSize?: number; askSize?: number; latestQuoteAt?: string;
  bidExchange?: string; askExchange?: string; impliedVolatility?: number; quoteProof?: string;
};
type Chain = {
  status: 'available' | 'unavailable'; reason?: string; underlyingPrice?: number; underlyingAsOf?: string;
  underlyingFeed?: string; provider?: string; quoteFeed?: string; expirations: string[]; expiry?: string;
  contracts: Contract[]; limited?: boolean;
};
type Props = {
  active: boolean; projectId: string; deckId: string; cardId: string; symbol: string; symbolDraft: string;
  onSymbolDraft: (value: string) => void; onLoadSymbol: () => void; expiry?: string; onExpiry: (value: string) => void;
  role?: 'designer' | 'quant' | 'trader'; portfolioValue?: number | null;
  portfolioCardId?: string; optionsBuyingPower?: number | null;
  count?: { signedCount: number; cutoff: string };
  plan?: PortfolioPlan;
  initialIdea?: Idea;
  onSavePlan?: SavePortfolioPlan;
  onReturnToPortfolio?: () => void;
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

function selectLegs(template: Template, rows: Contract[], spot?: number): Leg[] {
  const { right, vertical } = templates[template];
  const usable = rows.filter(row => row.right === right && row.ask != null && row.bid != null);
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
  role = 'trader', portfolioValue, portfolioCardId, optionsBuyingPower, count, plan, initialIdea, onSavePlan, onReturnToPortfolio,
}: Props) {
  const planTerms = plan?.draft.options;
  const saved = initialIdea;
  const [template, setTemplate] = useState<Template>(planTerms?.strategy ??
    (saved?.contract && saved.side === 'long' ? saved.contract.right : saved?.contract ? 'custom' : 'call'));
  const [draft, setDraft] = useState<Leg[] | undefined>(planTerms?.legs ??
    (saved?.contract ? [{ right: saved.contract.right, side: saved.side === 'long' ? 'buy' : 'sell',
      quantity: saved.quantity, strike: saved.contract.strike }] : undefined));
  const [hedge, setHedge] = useState<Leg | undefined>(planTerms?.hedge ?? undefined);
  const [quoteBasis, setQuoteBasis] = useState<'market' | 'mid' | 'saved'>(planTerms?.quoteBasis ?? (saved?.quote ? 'saved' : 'market'));
  const [fees, setFees] = useState(String(planTerms?.feesPerContract ?? (saved ? (saved.roundTripCost ?? 0) / saved.quantity : 0)));
  const [rate, setRate] = useState(planTerms?.ratePct ?? '');
  const [dividend, setDividend] = useState(planTerms?.dividendPct ?? '');
  const [asOf, setAsOf] = useState(planTerms?.valuationDate ?? (saved?.quote ? localDate(saved.quote.observed_at) : ''));
  const [iv, setIv] = useState<Record<number, string>>(planTerms?.ivPct ?? {});
  const [focusLeg, setFocusLeg] = useState(0);
  const [sort, setSort] = useState<'strike' | 'interest'>('strike');
  const [right, setRight] = useState<'all' | Right>('all');
  const [requestVersion, refresh] = useState(0);
  const [readback, setReadback] = useState<{ request: string; chain?: Chain; error?: boolean }>();
  const [scenario, setScenario] = useState<{ key: string; value?: Scenarios; error?: string }>();
  const [useFrozen, setUseFrozen] = useState(!!planTerms?.quoteSnapshot);
  const [frozen, setFrozen] = useState<{ chain?: Chain; reference?: string; error?: string }>();
  const [saveStatus, setSaveStatus] = useState('');
  const [saving, setSaving] = useState(false);
  const [probePrice, setProbePrice] = useState<number>();
  const [modeledCell, setModeledCell] = useState<{ key: string; cell: ModeledCell }>();

  const params = new URLSearchParams({ projectId, deckId, cardId, symbol, ...(expiry ? { expiry } : {}) }).toString();
  const request = params + ':' + requestVersion;
  const current = readback?.request === request ? readback : undefined;
  const chain = useFrozen ? frozen?.chain : current?.chain;
  const contracts = chain?.contracts || [];
  const selectedExpiry = expiry || chain?.expiry || '';
  // Contract expiry is the listed calendar date. A saved midnight UTC value
  // still refers to that expiry, even though its New York display date differs.
  const expiryDate = saved?.contract?.expiration.slice(0, 10) || '';
  const legs = draft ?? selectLegs(template, contracts, chain?.underlyingPrice);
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
    if (!term || !quote || !multiplier || quote.ask == null || quote.bid == null || !Number.isInteger(leg.quantity) || leg.quantity <= 0) {
      return null;
    }
    const premium = quoteBasis === 'mid' ? (quote.ask + quote.bid) / 2 : leg.side === 'buy' ? quote.ask : quote.bid;
    const volatility = number(iv[index] ?? '');
    return { right: leg.right, side: leg.side, quantity: leg.quantity, strike: term.strike, multiplier, premium,
      ...(row && !frozen ? { contract: row.contract } : {}),
      style: term.style ?? null, volatility: volatility == null ? (frozen ? null : row?.impliedVolatility ?? null) : volatility / 100 };
  });
  const invalidShape = templates[template].vertical && (
    legs[0].side !== 'buy' || legs[1].side !== 'sell' || legs[0].right !== templates[template].right ||
    legs[0].right !== legs[1].right || legs[0].quantity !== legs[1].quantity ||
    (priced[0] && priced[1] && (priced[0].multiplier !== priced[1].multiplier ||
      (template === 'bull' ? priced[0].strike >= priced[1].strike : priced[0].strike <= priced[1].strike)))
  );
  const invalidInputs = feeValue == null || feeValue < 0 || Object.values(iv).some(v => v.trim() && (!(Number(v) > 0) || Number(v) > 500)) ||
    (rate.trim() && (Number(rate) < -50 || Number(rate) > 100)) ||
    (dividend.trim() && (Number(dividend) < 0 || Number(dividend) > 100));
  const invalid = !selectedExpiry ? '' : invalidShape ? 'A debit spread requires matched long and short legs, equal quantities and correctly ordered strikes.'
    : invalidInputs ? 'Check fees, IV, rate and dividend assumptions.'
    : priced.some(leg => !leg) ? 'Select every leg with a valid quantity, a quoted contract and verified share deliverable.'
    : templates[template].vertical && priced[0]!.premium <= priced[1]!.premium
      ? 'The selected quotes do not price this as a debit spread.' : '';
  const proofs = matched.map(row => row?.quoteProof);
  const quoteRequest = quoteBasis !== 'saved' && proofs.every(Boolean)
    ? { underlying: symbol, quoteBasis, quoteProofs: proofs } : {};
  const key = !selectedExpiry || invalid || !symbol ? '' : JSON.stringify({
    projectId, deckId, cardId, portfolioCardId, legs: priced.slice(0, legs.length), hedge: hedge ? priced.at(-1) : null,
    expiry: selectedExpiry, spot: chain?.underlyingPrice ?? null, feesPerContract: feeValue,
    asOf: asOf || null, rate: number(rate) == null ? null : Number(rate) / 100,
    dividendYield: number(dividend) == null ? null : Number(dividend) / 100,
    ...quoteRequest,
  });
  const result = scenario?.key === key ? scenario : undefined;
  const valuation = result?.value;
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
    if (!active || !symbol || current || useFrozen) return;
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
  }, [active, current, params, request, symbol, useFrozen]);

  useEffect(() => {
    if (!active || !useFrozen || !planTerms?.quoteSnapshot) return;
    const controller = new AbortController();
    void applicationFetch('/api/trading/options/review', {
      method: 'POST', credentials: 'include', signal: controller.signal, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId, deckId, cardId, quoteSnapshot: planTerms.quoteSnapshot }),
    }).then(async response => {
      if (!response.ok) throw new Error('The saved quote snapshot could not be opened.');
      const review: { symbol: string; expiry: string; spot: number; underlyingAsOf?: string; reference: string;
        legs: (Contract & { deliverableShares: number; settlement?: string; provider?: string; quoteFeed?: string })[] } = await response.json();
      if (controller.signal.aborted) return;
      const unique = new Map(review.legs.map(row => [row.contract, { ...row, rootSymbol: review.symbol,
        deliverables: [{ symbol: review.symbol, amount: row.deliverableShares, type: 'equity', settlement_type: row.settlement }] }]));
      setFrozen({ reference: review.reference, chain: {
        status: 'available', expiry: review.expiry, expirations: [review.expiry], underlyingPrice: review.spot,
        underlyingAsOf: review.underlyingAsOf, provider: review.legs[0]?.provider, quoteFeed: review.legs[0]?.quoteFeed,
        contracts: [...unique.values()],
      } });
    }).catch(() => {
      if (!controller.signal.aborted) setFrozen({ error: 'The saved quote snapshot could not be opened. Refresh explicitly to use a different observation.' });
    });
    return () => controller.abort();
  }, [active, cardId, deckId, planTerms?.quoteSnapshot, projectId, useFrozen]);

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
    if (quoteBasis === 'saved' && index === 0 && (row.strike !== saved?.contract?.strike || row.right !== saved?.contract?.right)) setQuoteBasis('market');
    updateLeg(index, { contract: row.contract, strike: row.strike, right: row.right });
  }

  const planLegs = allLegs.map((leg, index): PlanLeg | null => {
    const contract = matched[index];
    if (!contract || !Number.isInteger(leg.quantity) || leg.quantity <= 0) return null;
    return { contract: contract.contract, right: leg.right, side: leg.side, quantity: leg.quantity, strike: contract.strike };
  });
  const planReady = !!selectedExpiry && !invalidInputs && !invalidShape && planLegs.every(Boolean) && (!key || !!result);
  async function saveToPortfolio() {
    if (!plan || !onSavePlan || !planReady || saving) return;
    setSaving(true);
    setSaveStatus('');
    const options: PlanOptions = {
      strategy: template, expiry: selectedExpiry, legs: planLegs.slice(0, legs.length) as PlanLeg[],
      hedge: hedge ? planLegs.at(-1)! : null, quoteBasis: quoteBasis === 'saved' ? 'market' : quoteBasis,
      feesPerContract: feeValue!, valuationDate: asOf, ratePct: rate, dividendPct: dividend, ivPct: iv,
      quoteSnapshot: result?.value?.reviewCode ?? null,
    };
    try {
      await onSavePlan({ ...plan, draft: { ...plan.draft, options } });
      onReturnToPortfolio?.();
    } catch (error) {
      setSaveStatus(error instanceof Error ? error.message : 'Could not save the Portfolio plan.');
    } finally {
      setSaving(false);
    }
  }

  return <section className="options-workbench" aria-label="Options strategy workbench" hidden={!active}>
    <div className="options-workspace-scroll">
    <header className="options-overview">
      <div><h2>{symbol ? symbol + ' options' : 'Options'}</h2>
        <p>{language}{plan ? ' · Portfolio plan' : ''}</p>
        {chain?.underlyingPrice != null && <p>Underlying close <strong>{money(chain.underlyingPrice)}</strong>
          <time dateTime={chain.underlyingAsOf}>{timestamp(chain.underlyingAsOf)}</time> · {chain.underlyingFeed?.toUpperCase() || 'Feed unavailable'}</p>}
        {count && chain?.underlyingAsOf && Date.parse(count.cutoff) === Date.parse(chain.underlyingAsOf) &&
          <p>Qualified Count <strong>{count.signedCount}</strong><time dateTime={count.cutoff}>{timestamp(count.cutoff)}</time></p>}
        {saved && <p>Designer idea · <strong>{saved.instrument}</strong></p>}
        {plan && <p>Portfolio · <strong>{plan.draft.title}</strong> · Revision {plan.revision}</p>}
        {useFrozen && frozen?.reference && <p>Frozen quote {frozen.reference}</p>}
      </div>
      <button type="button" disabled={!symbol || (!current && !useFrozen)} onClick={() => {
        setUseFrozen(false); refresh(version => version + 1);
      }}>{useFrozen ? 'Load updated chain' : 'Refresh chain'}</button>
    </header>
    {useFrozen && frozen?.error && <p role="alert" className="options-status">{frozen.error}</p>}
    <form className="options-controls" onSubmit={event => { event.preventDefault(); onLoadSymbol(); }}>
      <label>Ticker<input aria-label="Options ticker" value={symbolDraft} maxLength={32} required
        onChange={event => onSymbolDraft(event.target.value.toUpperCase())} /></label><button type="submit">Load</button>
      <label>Strategy<select value={template} onChange={event => {
        const value = event.target.value as Template;
        setTemplate(value); setDraft(undefined); setQuoteBasis('market'); setIv({}); setFocusLeg(0);
      }}>{Object.entries(templates).map(([value, data]) => <option key={value} value={value}>{data.label}</option>)}</select></label>
      <label>Expiration<select value={selectedExpiry} disabled={!chain?.expirations.length} onChange={event => {
        const next = event.target.value;
        if (draft) setDraft(draft.map(leg => ({ ...leg, contract: undefined })));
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
            disabled={templates[template].vertical && index < legs.length || index === legs.length}
            onChange={event => { updateLeg(index, { side: event.target.value as Leg['side'] }); setTemplate('custom'); }}>
            <option value="buy">Buy</option><option value="sell">Sell</option>
          </select></label>
          <label>Type<select aria-label={name + ' type'} value={leg.right}
            disabled={templates[template].vertical && index < legs.length}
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
              if (templates[template].vertical && index < legs.length) setDraft(legs.map(item => ({ ...item, quantity })));
              else updateLeg(index, { quantity });
            }} /></label>
          {row && <span className="options-leg-quote">Bid / ask {money(row.bid)} / {money(row.ask)}
            {(row.bidSize != null || row.askSize != null) && ' · Size ' + (row.bidSize ?? '—') + ' / ' + (row.askSize ?? '—')}
            {row.bid != null && row.ask != null && ' · spread ' + money(row.ask - row.bid)}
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
      <button type="button" onClick={() => {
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
      {valuation ? <OptionRiskComparison data={valuation} spot={chain?.underlyingPrice}
        allocation={plan?.draft.budgetUsd ?? saved?.strategyAllocationUsd ?? 2500}
        portfolio={portfolioValue != null && portfolioValue > 0 ? portfolioValue : undefined}
        rationale={plan?.assessment?.reason || plan?.draft.reason} relatedPlans={plan?.sizingImpact?.relatedPlans} />
        : <p className="options-status">WAIT / cash · No priced comparison.</p>}
    </section>
    {plan && <section className="options-plan-actions" aria-label="Portfolio plan actions">
      <p className="options-status">Scenario values are modeled. Paper orders are managed from the saved Portfolio plan.</p>
      {onReturnToPortfolio && <button type="button" onClick={onReturnToPortfolio}>Return to Portfolio</button>}
      {saveStatus && <p role="alert">{saveStatus}</p>}
    </section>}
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
      {plan?.quotePreflight && useFrozen && <small className="options-quote-freshness" title={plan.quotePreflight.reason}>
        Quote · {plan.quotePreflight.status}
      </small>}
      {onSavePlan && plan && <button type="button" disabled={!planReady || saving} onClick={() => void saveToPortfolio()}>
        Apply to Portfolio draft
      </button>}
    </section>
  </section>;
}
