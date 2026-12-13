// Entity: Trading
// Relationship: Presents Quant's same-scenario risk distributions and source coverage without authorizing a trade.
import { useEffect, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';

type Proposal = {
  proposalId: string; cardId: string; author: string; symbol: string; type: string; side: string;
  analystForecastId?: string | null; quoteObservedAt?: string | null; informationCutoff?: string | null;
  costRecorded?: boolean;
};
type Series = {
  id: string; label: string; exposureUsd?: number; reason?: string; bins?: number[]; samples?: number;
  expectedPnlUsd?: number; downside5Usd?: number; tailMeanUsd?: number; historicalLossFraction?: number;
};
type Slice = { sessions: number; date: string; edges: number[]; series: Series[] };
type Risk = { model: string; dataCutoff: string; firstSession: string; portfolioObservedAt: string;
  sources: { symbol: string; source: string; feed: string; retrievedAt: string }[];
  horizons: Slice[]; assumptions: string[]; probabilityCalibrated: boolean };
type Scope = { projectId: string; deckId: string; cardId: string; portfolioCardId: string };
type RiskDiagnostic = { operation: string; reference: Record<string, unknown>; reason: string; correctiveAction: string };

class RiskRequestError extends Error {
  constructor(readonly diagnostic: RiskDiagnostic) {
    super(diagnostic.reason);
  }
}

const COLORS = ['#c7d1d5', '#78cec2', '#e1b773', '#a4a6e0'];
const usd = (value?: number) => value == null ? '—' : new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', maximumFractionDigits: 0,
}).format(value);
const percent = (value?: number) => value == null ? '—' : (value * 100).toFixed(1) + '%';

async function read<T>(path: string, init: RequestInit): Promise<T> {
  const response = await applicationFetch('/api/trading/portfolio/' + path, { ...init, credentials: 'include' });
  const data = await response.json();
  if (data?.status === 'ERROR' && typeof data.operation === 'string' && typeof data.reason === 'string'
    && typeof data.correctiveAction === 'string' && data.reference && typeof data.reference === 'object') {
    throw new RiskRequestError(data);
  }
  if (!response.ok) throw new Error(data.detail || data.error || 'Risk data unavailable.');
  return data;
}

function Distribution({ slice }: { slice: Slice }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const element = canvas.current;
    const ctx = element?.getContext('2d');
    if (!element || !ctx) return;
    const draw = () => {
      const width = element.clientWidth;
      if (!width) return;
      const height = 211, scale = window.devicePixelRatio || 1;
      element.width = width * scale;
      element.height = height * scale;
      ctx.scale(scale, scale);
      const left = 44, right = width - 42, top = 12, bottom = height - 32;
      const [low, high] = [slice.edges[0], slice.edges.at(-1)!];
      const maximum = Math.max(...slice.series.flatMap(row => (row.bins ?? []).map(count => count / row.samples!)));
      const x = (value: number) => left + (value - low) / (high - low) * (right - left);
      const y = (share: number) => bottom - share / maximum * (bottom - top);
      ctx.font = '11px system-ui';
      ctx.fillStyle = '#a4b2bf';
      ctx.strokeStyle = '#394755';
      ctx.fillText(percent(maximum), 2, top + 3);
      ctx.fillText('0%', 13, bottom + 3);
      ctx.beginPath();
      ctx.moveTo(left, top);
      ctx.lineTo(left, bottom);
      ctx.lineTo(right, bottom);
      ctx.stroke();
      ctx.beginPath();
      ctx.setLineDash([4, 4]);
      ctx.moveTo(x(0), top);
      ctx.lineTo(x(0), bottom);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.textAlign = 'center';
      ctx.fillText(usd(low), left, bottom + 18);
      ctx.fillText(usd(high), right, bottom + 18);
      if (x(0) - left > 42 && right - x(0) > 42) ctx.fillText('$0', x(0), bottom + 18);
      slice.series.forEach((row, index) => {
        if (!row.bins) return;
        ctx.strokeStyle = COLORS[index % COLORS.length];
        ctx.lineWidth = index === 0 ? 1.5 : 2;
        ctx.beginPath();
        ctx.moveTo(left, bottom);
        row.bins.forEach((count, i) => {
          const level = y(count / row.samples!);
          ctx.lineTo(x(slice.edges[i]), level);
          ctx.lineTo(x(slice.edges[i + 1]), level);
        });
        ctx.lineTo(right, bottom);
        ctx.stroke();
      });
    };
    draw();
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(draw) : null;
    observer?.observe(element);
    return () => observer?.disconnect();
  }, [slice]);
  return <canvas ref={canvas} role="img" aria-label="Modeled P&L by share of historical scenarios"
    style={{ width: '100%', height: 211, display: 'block' }} />;
}

function quoteAge(row: Proposal) {
  const quote = Date.parse(row.quoteObservedAt ?? '');
  const interval = Date.parse(row.informationCutoff ?? '') - quote;
  if (!Number.isFinite(quote)) return 'Quote time unavailable';
  if (!Number.isFinite(interval)) return 'Saved quote · cutoff unavailable';
  if (!interval) return 'Saved quote at cutoff';
  const minutes = Math.abs(interval) / 60000;
  const age = minutes < 1 ? '<1m' : minutes < 60 ? Math.floor(minutes) + 'm'
    : Math.floor(minutes / 60) + 'h' + (minutes % 60 >= 1 ? ' ' + Math.floor(minutes % 60) + 'm' : '');
  return 'Saved quote · ' + age + (interval > 0 ? ' before cutoff' : ' after cutoff');
}

export default function PortfolioRisk({ projectId, deckId, cardId, portfolioCardId }: Scope) {
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [primary, setPrimary] = useState('');
  const [alternative, setAlternative] = useState('');
  const [result, setResult] = useState<Risk>();
  const [proposalState, setProposalState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [readRevision, setReadRevision] = useState(0);
  const [horizon, setHorizon] = useState(5);
  const [busy, setBusy] = useState(false);
  const locked = busy || proposalState !== 'ready';
  const [error, setError] = useState<RiskDiagnostic>();
  const running = useRef<AbortController | null>(null);
  useEffect(() => {
    const signal = new AbortController();
    setProposals([]);
    setPrimary('');
    setAlternative('');
    setProposalState('loading');
    setResult(undefined);
    setBusy(false);
    setError(undefined);
    const query = new URLSearchParams({ projectId, deckId, cardId });
    read<{ proposals: Proposal[] }>('risk-proposals?' + query, { signal: signal.signal })
      .then(value => {
        if (signal.signal.aborted) return;
        if (!Array.isArray(value.proposals)) throw new Error('No proposal list returned.');
        setProposals(value.proposals);
        setProposalState('ready');
        setPrimary(value.proposals.find(row => /^designer$/i.test(row.author))?.proposalId || '');
        setAlternative(value.proposals.find(row => /^hedger$/i.test(row.author))?.proposalId || '');
      })
      .catch(() => { if (!signal.signal.aborted) setProposalState('failed'); });
    return () => { signal.abort(); running.current?.abort(); };
  }, [projectId, deckId, cardId, portfolioCardId, readRevision]);
  async function run() {
    if (locked) return;
    running.current?.abort();
    const request = new AbortController();
    running.current = request;
    setBusy(true);
    setError(undefined);
    const proposalIds = [primary, alternative].filter(Boolean);
    try {
      const data = await read<Risk>('risk', { method: 'POST', signal: request.signal,
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
          projectId, deckId, cardId, portfolioCardId, proposalIds,
        }) });
      if (!request.signal.aborted) setResult(data);
    } catch (error) {
      if (!request.signal.aborted) setError(error instanceof RiskRequestError ? error.diagnostic : {
        operation: 'portfolio.risk_distribution', reference: { portfolioCardId, proposalIds },
        reason: error instanceof Error ? error.message : 'Risk data unavailable.',
        correctiveAction: 'Retry the selected comparison.',
      });
    } finally {
      if (!request.signal.aborted) setBusy(false);
    }
  }
  const slice = result?.horizons.find(row => row.sessions === horizon);
  const first = proposals.find(row => row.proposalId === primary);
  const other = proposals.find(row => row.proposalId === alternative);
  const selected = [first, other].filter((row): row is Proposal => !!row);
  const primaryAuthor = first?.cardId;
  const alternativeAuthor = other?.cardId;
  const differences = first && other ? [
    first.symbol !== other.symbol && 'Different tickers',
    first.analystForecastId && other.analystForecastId && first.analystForecastId !== other.analystForecastId && 'Different Books',
    first.informationCutoff && other.informationCutoff &&
      Date.parse(first.informationCutoff) !== Date.parse(other.informationCutoff) && 'Different cutoffs',
  ].filter(Boolean) : [];
  return <section className="portfolio-allocation" aria-label="Portfolio risk" style={{ padding: 14 }}>
    <header><strong>Portfolio risk</strong></header>
    <form className="options-controls" onSubmit={event => { event.preventDefault(); void run(); }}>
      <label>Primary proposal<select value={primary} disabled={locked}
        onChange={event => { setPrimary(event.target.value); setResult(undefined); }}>
        <option value="">Current holdings only</option>
        {proposals.filter(row => row.cardId !== alternativeAuthor).map(row =>
          <option key={row.proposalId} value={row.proposalId}>{row.symbol} · {row.author} · {row.type} {row.side}</option>)}
      </select></label>
      <label>Alternative<select value={alternative} disabled={locked}
        onChange={event => { setAlternative(event.target.value); setResult(undefined); }}>
        <option value="">No alternative</option>
        {proposals.filter(row => row.cardId !== primaryAuthor).map(row =>
          <option key={row.proposalId} value={row.proposalId}>{row.symbol} · {row.author} · {row.type} {row.side}</option>)}
      </select></label>
      <button type="submit" disabled={locked}>{busy ? 'Comparing…' : 'Compare risk'}</button>
    </form>
    {proposalState === 'failed' && <div role="alert">
      <p>Quant couldn’t load the saved proposals. No comparison ran.</p>
      <button type="button" onClick={() => setReadRevision(value => value + 1)}>Retry proposals</button>
    </div>}
    {differences.length > 0 && <p className="options-status" role="status">{differences.join(' · ')}</p>}
    {selected.map(row => <details key={row.proposalId} className="options-status">
      <summary>{row.author} · {row.symbol} · {quoteAge(row)}{!row.costRecorded && ' · Costs unknown'}</summary>
      <div>Analyst Book · {row.analystForecastId || 'No reference recorded'}</div>
      <div>Proposal · {row.proposalId}</div>
      <div>Information cutoff · {row.informationCutoff || 'Unavailable'}</div>
      <div>Quote observed · {row.quoteObservedAt || 'Unavailable'}</div>
    </details>)}
    {error && <div role="alert">
      <p><strong>ERROR</strong> · {error.operation}</p>
      <p>{error.reason}</p>
      <p>{error.correctiveAction}</p>
      <details><summary>Request details</summary><small>{Object.entries(error.reference).filter(([, value]) => value != null).map(([key, value]) =>
        `${key} ${typeof value === 'string' ? value : JSON.stringify(value)}`).join(' · ')}</small></details>
    </div>}
    {slice && result && <>
      <div role="group" aria-label="Scenario horizon" className="portfolio-exposure-controls">
        {result.horizons.map(row => <button key={row.sessions} type="button"
          aria-pressed={row.sessions === horizon} onClick={() => setHorizon(row.sessions)}>{row.sessions} sessions</button>)}
        <span>{slice.date} · {slice.series[0]?.samples} historical scenarios</span>
      </div>
      <Distribution slice={slice} />
      <div className="allocation-table-wrap"><table>
        <thead><tr><th>Portfolio</th><th>Mean P&amp;L</th><th>Loss frequency</th><th>5th percentile</th>
          <th>Worst 5% mean</th><th>Exposure</th></tr></thead>
        <tbody>{slice.series.map((row, i) => <tr key={row.id}>
          <th scope="row"><span aria-hidden="true" style={{ color: COLORS[i % COLORS.length] }}>● </span>{row.label}</th>
          {row.reason ? <td colSpan={5}>{row.reason}</td> : <>
            <td>{usd(row.expectedPnlUsd)}</td><td>{percent(row.historicalLossFraction)}</td>
            <td>{usd(row.downside5Usd)}</td><td>{usd(row.tailMeanUsd)}</td><td>{usd(row.exposureUsd)}</td>
          </>}
        </tr>)}</tbody>
      </table></div>
      <details><summary>Scenario assumptions and sources</summary>
        <p>Bars · {result.firstSession} through {new Date(result.dataCutoff).toLocaleString()}</p>
        <p>Portfolio observed · {new Date(result.portfolioObservedAt).toLocaleString()}</p>
        <ul>{result.assumptions.map(value => <li key={value}>{value}</li>)}</ul>
        <p>{result.sources.map(source => `${source.symbol} · ${source.source} ${source.feed}`).join(' / ')}</p>
      </details>
    </>}
  </section>;
}
