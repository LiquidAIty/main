/**
 * Entity: Trading
 * Relationship: Shows saved option proposals, their Quant expiry scenarios and cited Project passages in the shared Options view.
 */
import { useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';

export type Idea = {
  proposalId: string;
  instrument: string;
  thesis: string;
  side: string;
  quantity: number;
  quote?: { bid: number; ask: number; observed_at: string; source_reference?: string } | null;
  contract?: { strike: number; expiration: string; right: 'call' | 'put'; multiplier: number;
    style: 'american' | 'european'; settlement: 'physical' | 'cash'; source_reference?: string } | null;
  roundTripCost?: number | null;
  entryConditions: string;
  grossMaximumLoss?: number | null;
  strategyAllocationUsd?: number;
  paperCapUsd?: number;
  scenarios: { underlyingPrice: number; grossPnl: number | null }[];
  assessment?: { id: string; recommendation: string; uncertainty: string };
  source?: { passageId: string; title?: string; url?: string; text?: string };
};

type Props = { active: boolean; projectId: string; deckId: string; cardId: string; symbol: string; refresh: number;
  selectedIdea?: Idea; onOpen: (idea: Idea) => void };
const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const money = (amount: number) => dollars.format(Math.abs(amount) < .005 ? 0 : amount);

export default function OptionsIdeas({ active, projectId, deckId, cardId, symbol, refresh, selectedIdea, onOpen }: Props) {
  const query = new URLSearchParams({ projectId, deckId, cardId, symbol }).toString();
  const key = `${query}:${refresh}`;
  const [result, setResult] = useState<{ key: string; ideas?: Idea[]; error?: boolean }>();
  const current = result?.key === key ? result : undefined;
  useEffect(() => {
    if (!active || !symbol || current) return;
    const controller = new AbortController();
    void applicationFetch('/api/trading/options/ideas?' + query, { credentials: 'include', signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('options_ideas_unavailable');
        const body: { ideas: Idea[] } = await response.json();
        if (!controller.signal.aborted) setResult({ key, ideas: body.ideas });
      }).catch(() => {
        if (!controller.signal.aborted) setResult({ key, error: true });
      });
    return () => controller.abort();
  }, [active, current, key, query, symbol]);
  if (!active || !symbol || !current) return null;
  if (current.error) return <p className="options-status" role="status">Saved option ideas unavailable.</p>;
  if (!current.ideas?.length) return null;

  return <section aria-label="Saved option ideas" className="options-ideas">
    <h3>Saved ideas</h3>
    {current.ideas.map(idea => {
      const url = idea.source?.url;
      const link = url && /^https?:\/\//i.test(url) ? url : undefined;
      return <details key={idea.proposalId} className="options-contract">
        <summary>{idea.instrument} · {idea.side === 'long' ? 'Long' : 'Short'} {idea.contract?.right ?? 'option'}</summary>
        {idea.contract && <button type="button" onClick={() => onOpen(idea)}
          aria-pressed={selectedIdea?.proposalId === idea.proposalId}>Open in picker</button>}
        <p>{idea.thesis}</p>
        <dl>
          <div><dt>Designer proposal</dt><dd>{idea.proposalId}</dd></div>
          {idea.assessment && <div><dt>Quant assessment</dt><dd>{idea.assessment.id}</dd></div>}
          {idea.quote && <div><dt>Saved bid / ask</dt><dd>{money(idea.quote.bid)} / {money(idea.quote.ask)}</dd>
            <dd><time dateTime={idea.quote.observed_at}>{new Date(idea.quote.observed_at).toLocaleString()}</time></dd></div>}
          {idea.grossMaximumLoss != null && <div><dt>Maximum loss before fees</dt><dd>{money(idea.grossMaximumLoss)}</dd></div>}
          {idea.strategyAllocationUsd != null && <div><dt>Research allocation per strategy</dt><dd>{money(idea.strategyAllocationUsd)}</dd></div>}
          {idea.paperCapUsd != null && <div><dt>Overall paper cap</dt><dd>{money(idea.paperCapUsd)}</dd></div>}
        </dl>
        {idea.scenarios.length > 0 && <table className="options-table" aria-label="Quant expiry scenarios">
          <caption>Quant expiry scenarios</caption>
          <thead><tr><th scope="col">Underlying at expiry</th><th scope="col">P/L before fees</th></tr></thead>
          <tbody>{idea.scenarios.map(row => <tr key={row.underlyingPrice}>
            <th scope="row">{money(row.underlyingPrice)}</th><td>{row.grossPnl == null ? '—' : money(row.grossPnl)}</td>
          </tr>)}</tbody>
        </table>}
        {idea.assessment && <p><strong>{idea.assessment.recommendation}</strong> · {idea.assessment.uncertainty}</p>}
        {idea.source && <details className="options-passage">
          <summary>Project source passage</summary>
          {link && <a href={link} target="_blank" rel="noopener noreferrer">{idea.source.title || 'Open source document'}</a>}
          <p className="options-status">{idea.source.passageId}</p>
          {idea.source.text ? <blockquote>{idea.source.text}</blockquote> : <p>Passage text unavailable.</p>}
        </details>}
      </details>;
    })}
  </section>;
}
