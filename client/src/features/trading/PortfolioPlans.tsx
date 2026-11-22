/**
 * Entity: Trading
 * Relationship: Displays saved paper sleeves and edits their Portfolio trade plans without authorizing entries.
 */
import { useState } from 'react';
import { optionMoney } from './OptionPayoff';

export type PlanLeg = { contract: string; right: 'call' | 'put'; side: 'buy' | 'sell'; quantity: number; strike: number };
export type PlanOptions = {
  strategy: 'call' | 'put' | 'bull' | 'bear' | 'custom';
  expiry: string; legs: PlanLeg[]; hedge: PlanLeg | null; quoteBasis: 'market' | 'mid';
  feesPerContract: number; valuationDate: string; ratePct: string; dividendPct: string;
  ivPct: Record<string, string>; quoteSnapshot: string | null;
};
export type PortfolioDraft = {
  title: string; symbol: string; thesis: string; sourceRefs: string[]; budgetUsd: number; sleeveId: string | null;
  watch: string[]; status: 'watch' | 'draft' | 'WAIT' | 'OPEN'; reason: string; options: PlanOptions | null;
};
export type PortfolioPlan = {
  planId: string; revision: number; kind: 'sleeve' | 'plan';
  draft: PortfolioDraft & { modeledRiskUsd?: number | null }; assessmentId: string | null; updatedAt?: string;
  assessment?: { outcome: string; reason: string; rank?: number; quantity?: number; exposureUsd?: number };
  quotePreflight?: { status: string; reason: string };
};
export type StoredPortfolioPlan = Pick<PortfolioPlan, 'planId' | 'revision' | 'kind'> & { draft: PortfolioDraft };
export type SavePortfolioPlan = (record: Pick<PortfolioPlan, 'planId' | 'revision' | 'kind'> & { draft: PortfolioDraft }) => Promise<PortfolioPlan>;

const blank = (): PortfolioDraft => ({
  title: '', symbol: '', thesis: '', budgetUsd: 2500, sleeveId: null, options: null,
  watch: [], sourceRefs: [], status: 'draft', reason: '',
});
const split = (value: string) => value.split(',').map(item => item.trim()).filter(Boolean);

export default function PortfolioPlans({ records, availableCash, onSave, onOpen, onWatch, error }: {
  records: PortfolioPlan[]; availableCash?: number | null; onSave?: SavePortfolioPlan;
  onOpen: (plan: PortfolioPlan) => void; onWatch?: (symbol: string) => void; error?: string;
}) {
  const [editing, setEditing] = useState<Parameters<SavePortfolioPlan>[0]>();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState('');
  const sleeves = records.filter(record => record.kind === 'sleeve');
  const plans = records.filter(record => record.kind === 'plan')
    .sort((left, right) => (left.assessment?.rank ?? 101) - (right.assessment?.rank ?? 101));
  const change = (patch: Partial<PortfolioDraft>) => setEditing(item => item && ({ ...item, draft: { ...item.draft, ...patch } }));
  const create = (kind: PortfolioPlan['kind'], draft = blank()) => {
    setFailure('');
    setEditing({ planId: crypto.randomUUID(), revision: 0, kind, draft });
  };
  const save = async () => {
    if (!editing || !onSave || pending) return;
    setPending(true);
    setFailure('');
    try {
      await onSave(editing);
      setEditing(undefined);
    } catch (e) {
      setFailure(e instanceof Error ? e.message : 'Could not save the Portfolio record.');
    } finally {
      setPending(false);
    }
  };

  return <section className="portfolio-plans" aria-label="Portfolio plans">
    <header><h3>Portfolio plans</h3>{onSave && <div>
      <button type="button" onClick={() => create('plan')}>New plan</button>
      <button type="button" onClick={() => create('sleeve', { ...blank(), title: 'Space', budgetUsd: 10000,
        status: 'OPEN' })}>Add space sleeve</button>
    </div>}</header>
    {error && <p role="alert">{error}</p>}
    {editing && <form className="portfolio-plan-form" onSubmit={event => { event.preventDefault(); void save(); }}>
      <label>Name<input required value={editing.draft.title} onChange={event => change({ title: event.target.value })} /></label>
      <label>{editing.kind === 'sleeve' ? 'Capacity $' : 'Sizing target $'}<input type="number" min="0" step=".01" required
        value={editing.draft.budgetUsd} onChange={event => change({ budgetUsd: Number(event.target.value) })} /></label>
      {editing.kind === 'plan' ? <>
        <label>Symbol<input required value={editing.draft.symbol} readOnly={!!editing.draft.options}
          onChange={event => change({ symbol: event.target.value.toUpperCase() })} /></label>
        <label>Sleeve<select value={editing.draft.sleeveId || ''} onChange={event => change({ sleeveId: event.target.value || null })}>
          <option value="">No sleeve</option>{sleeves.map(sleeve => <option key={sleeve.planId} value={sleeve.planId}>{sleeve.draft.title}</option>)}
        </select></label>
        <label className="portfolio-plan-wide">Thesis<textarea value={editing.draft.thesis} onChange={event => change({ thesis: event.target.value })} /></label>
      </> : <label>Watch list<input value={editing.draft.watch.join(', ')} onChange={event => change({ watch: event.target.value.split(',').map(s => s.trimStart().toUpperCase()) })} /></label>}
      <label>Status<select value={editing.draft.status} onChange={event => change({ status: event.target.value as PortfolioDraft['status'] })}>
        {editing.kind === 'sleeve' ? <option value="OPEN">OPEN</option> : <>
          <option value="draft">Draft</option><option value="watch">Watch</option></>}
        <option value="WAIT">WAIT</option>
      </select></label>
      <label>Reason<input value={editing.draft.reason} onChange={event => change({ reason: event.target.value })} /></label>
      <label className="portfolio-plan-wide">Evidence references<input defaultValue={editing.draft.sourceRefs.join(', ')}
        key={editing.planId} onChange={event => change({ sourceRefs: split(event.target.value) })} /></label>
      <div className="portfolio-plan-wide"><button type="submit" disabled={pending}>Save {editing.kind}</button>
        <button type="button" disabled={pending} onClick={() => setEditing(undefined)}>Cancel</button></div>
      {failure && <p role="alert" className="portfolio-plan-wide">{failure}</p>}
    </form>}
    {sleeves.map(record => <article className="portfolio-plan-row" key={record.planId}>
      <div><strong>{record.draft.title} sleeve</strong><small>{record.draft.status.toUpperCase()} · {record.draft.reason}</small></div>
      <div><small>Capacity {optionMoney(record.draft.budgetUsd)}</small>
        <small>Cash ceiling {optionMoney(availableCash == null ? undefined : Math.min(availableCash, record.draft.budgetUsd))}</small></div>
      <div>{record.draft.watch.map(symbol => <button type="button" key={symbol} disabled={!onWatch}
        onClick={() => onWatch?.(symbol)}>{symbol}</button>)}</div>
      {onSave && <button type="button" onClick={() => { setFailure(''); setEditing(record); }}>Edit sleeve</button>}
    </article>)}
    {plans.map(record => <article className="portfolio-plan-row" key={record.planId}>
      <div><strong>{record.assessment?.rank ? '#' + record.assessment.rank + ' · ' : ''}{record.draft.symbol} · {record.draft.title}</strong>
        <small>{record.assessment?.outcome.replaceAll('_', ' ') || (record.draft.status === 'WAIT' ? 'WAIT' :
          record.draft.options?.quoteSnapshot ? 'Priced research' : record.draft.status === 'watch' ? 'Watch' : 'Draft')} · Revision {record.revision}</small></div>
      <div><small>Sizing target {optionMoney(record.draft.budgetUsd)}</small>
        <small>Modeled max loss {optionMoney(record.draft.modeledRiskUsd)}</small>
        {record.quotePreflight && <small title={record.quotePreflight.reason}>Quote · {record.quotePreflight.status}</small>}
        {record.assessment?.quantity != null && <small>Quant size {record.assessment.quantity} · {optionMoney(record.assessment.exposureUsd)}</small>}</div>
      <button type="button" onClick={() => onOpen(record)}>Open in Options</button>
      {onSave && <button type="button" onClick={() => { setFailure(''); setEditing(record); }}>Edit plan</button>}
      {(record.draft.thesis || record.draft.reason || record.draft.sourceRefs.length > 0 || record.assessment) &&
        <details className="portfolio-plan-wide"><summary>Plan evidence</summary>
          {record.draft.thesis && <p>{record.draft.thesis}</p>}
          {record.draft.reason && <p>{record.draft.reason}</p>}
          {record.assessment?.reason && <p>{record.assessment.reason}</p>}
          {record.quotePreflight && <p>{record.quotePreflight.reason}</p>}
          {record.draft.sourceRefs.map((ref, index) => <p key={index}>{ref}</p>)}
          <small>Plan {record.planId}{record.assessmentId ? ' · Quant ' + record.assessmentId : ' · Quant review pending'}</small>
        </details>}
    </article>)}
    {!records.length && !editing && !error && <p className="options-status">No saved sleeves or trade plans.</p>}
  </section>;
}
