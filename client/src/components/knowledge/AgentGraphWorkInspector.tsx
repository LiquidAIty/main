/**
 * Entity: AgentGraph
 * Relationship: Resolves retained originals through the existing Project-scoped reader and opens them from the shared Inspector.
 */

import { useEffect, useState, type ReactNode } from 'react';
import { applicationFetch } from '../../lib/applicationApi';

type WorkRun = { id: string; author: string; cardId?: string };
type WorkSubject = { id: string; title: string };
type QuoteReview = { reference: string; symbol: string; expiry: string; underlyingAsOf?: string; basis?: string;
  assumptions?: { asOf?: string };
  legs: Array<{ contract: string; side: string; quantity: number; bid?: number; ask?: number;
    premium?: number; retrievedAt?: string }> };
type Work = {
  id: string; title: string; author: string; content: string; assignment?: string;
  cardId?: string; rootTaskId?: string; sources?: string[]; quoteReview?: QuoteReview;
};
type CardWork = {
  retainedRuns?: WorkRun[];
  works: Array<{ record_id: string; record_kind: string; content: string; source_references: string[];
    details?: { title?: string }; team_report?: { root_id: string }; quote_review?: QuoteReview; original_unavailable?: boolean }>;
  reports: Array<{ run_id: string; final_result: string; team_report?: { root_id: string } }>;
};

function workTitle(content: string, title?: string, assignment?: string): string {
  const candidates = [title, ...content.split('\n').filter(line => /^\s*#{1,6}\s/.test(line)).slice(0, 2),
    ...content.split('\n').slice(0, 4), assignment?.split('\n').find(line => line.trim())];
  const first = candidates.map(value => typeof value === 'string' ? value.trim().replace(/^#+\s+/, '').replace(/\*\*/g, '').trim() : '')
    .find(value => value && /[a-z]{3}/i.test(value) && !/^https?:\/\//i.test(value));
  const text = first || content.trim();
  return text.length > 100 ? text.slice(0, 97).replace(/\s+\S*$/, '') + '...' : text;
}

function reviewTime(review: QuoteReview): string {
  const time = review.legs[0]?.retrievedAt || review.assumptions?.asOf || review.underlyingAsOf;
  if (!time) return review.expiry;
  const date = new Date(time);
  return Number.isNaN(date.getTime()) ? time : date.toLocaleString(undefined, {
    dateStyle: 'medium', timeStyle: 'medium',
  });
}

function uniqueWorks(works: Work[]): Work[] {
  const unique = new Map<string, Work>();
  for (const work of works) {
    const body = work.content.trim();
    if (!body) continue;
    const key = JSON.stringify([work.cardId || work.author, work.quoteReview?.reference ?? body]);
    const previous = unique.get(key);
    if (!previous) unique.set(key, work);
    else unique.set(key, { ...previous, assignment: previous.assignment || work.assignment,
      rootTaskId: previous.rootTaskId || work.rootTaskId, sources: previous.sources?.length ? previous.sources : work.sources });
  }
  return [...unique.values()];
}

export default function AgentGraphWorkInspector({ projectId, cardId, author, runs = [], subjectsByRun,
  renderText, onSubject, onTeamReport }: {
  projectId: string;
  cardId?: string;
  author?: string;
  runs?: WorkRun[];
  subjectsByRun?: ReadonlyMap<string, readonly WorkSubject[]>;
  renderText: (text: string) => ReactNode;
  onSubject?: (id: string) => void;
  onTeamReport?: (rootId: string) => void;
}) {
  const [published, setPublished] = useState<Work[]>([]);
  const [originals, setOriginals] = useState<Work[]>([]);
  const [active, setActive] = useState<Work | null>(null);
  const [loading, setLoading] = useState(true);
  const [unavailable, setUnavailable] = useState(0);
  const [portfolioFailed, setPortfolioFailed] = useState(false);
  const runKey = JSON.stringify(runs);
  useEffect(() => {
    const controller = new AbortController();
    const request = async (query: URLSearchParams) => {
      const response = await applicationFetch(`/api/thinkgraph/card-work?${query}`, { signal: controller.signal });
      if (!response.ok) throw new Error('Work unavailable.');
      return response.json();
    };
    setPublished([]); setOriginals([]); setActive(null); setLoading(true); setUnavailable(0); setPortfolioFailed(false);
    void (async () => {
      const references = new Map((JSON.parse(runKey) as WorkRun[]).map(run => [run.id, run]));
      if (cardId) {
        try {
          const result: CardWork & { projectId: string; cardId: string } = await request(new URLSearchParams({ projectId, cardId }));
          if (result.projectId !== projectId || result.cardId !== cardId
            || !Array.isArray(result.works) || !Array.isArray(result.reports)) throw new Error('Invalid Work scope.');
          if (controller.signal.aborted) return;
          for (const run of result.retainedRuns ?? []) if (!references.has(run.id)) references.set(run.id, { ...run, cardId });
          setPublished([
            ...result.works.flatMap(work => typeof work.content === 'string' && work.content.trim()
              && !work.original_unavailable && (work.record_kind !== 'option_quote_review' || work.quote_review) ? [{
              id: work.record_id,
              title: work.quote_review
                ? `${workTitle(work.content, work.details?.title)} · ${reviewTime(work.quote_review)}`
                : workTitle(work.content, work.details?.title),
              author: author || '', cardId,
              content: work.content, rootTaskId: work.team_report?.root_id, sources: work.source_references, quoteReview: work.quote_review,
            }] : []),
            ...result.reports.flatMap(report => typeof report.final_result === 'string' && report.final_result.trim() ? [{
              id: report.run_id, title: workTitle(report.final_result), author: author || '', cardId,
              content: report.final_result, rootTaskId: report.team_report?.root_id,
            }] : []),
          ]);
          setUnavailable(result.works.filter(work => work.original_unavailable
            || (work.record_kind === 'option_quote_review' && !work.quote_review)).length);
        } catch {
          if (controller.signal.aborted) return;
          setPortfolioFailed(true);
        }
      }
      const pending = [...references.values()];
      for (let index = 0; index < pending.length && !controller.signal.aborted; index += 4) {
        const batch = await Promise.allSettled(pending.slice(index, index + 4).map(async (run): Promise<Work> => {
          const work = await request(new URLSearchParams({ projectId, runId: run.id }));
          if (work.projectId !== projectId || work.runId !== run.id || (run.cardId && work.cardId !== run.cardId)
            || !['result', 'report'].includes(work.resultKind) || typeof work.content !== 'string' || !work.content.trim()) {
            throw new Error('Original Work unavailable.');
          }
          return { id: run.id, title: workTitle(work.content, work.title, work.assignment), author: run.author, cardId: work.cardId || run.cardId,
            content: work.content, assignment: work.assignment,
            rootTaskId: work.rootTaskId !== work.taskId ? work.rootTaskId : undefined };
        }));
        if (controller.signal.aborted) return;
        setOriginals(current => [...current, ...batch.flatMap(result => result.status === 'fulfilled' ? [result.value] : [])]);
        setUnavailable(current => current + batch.filter(result => result.status === 'rejected').length);
      }
      if (!controller.signal.aborted) setLoading(false);
    })();
    return () => controller.abort();
  }, [author, cardId, projectId, runKey]);

  const works = uniqueWorks([...originals, ...published]);
  return <section aria-label="Works">
    {active ? <>
      <button type="button" onClick={() => setActive(null)}>Back to Works</button>
      <h4>{active.title}</h4>
      {active.author ? <p>Produced by {active.author}</p> : null}
      {subjectsByRun?.get(active.id)?.length ? <ul aria-label="Subject Entities">{subjectsByRun.get(active.id)!.map(subject =>
        <li key={subject.id}><button type="button" onClick={() => onSubject?.(subject.id)}>{subject.title}</button></li>)}</ul> : null}
      <div className="magnetic-task-instructions">{renderText(active.content)}</div>
      {active.quoteReview ? <section aria-label="Retained quote review">
        <h5>Retained quotes</h5>
        <p>{renderText(active.quoteReview.symbol)} · Expiry {active.quoteReview.expiry}
          {active.quoteReview.basis ? ` · ${active.quoteReview.basis}` : ''}</p>
        <ul>{active.quoteReview.legs.map((leg, index) => <li key={`${index}:${leg.contract}`}>
          <strong>{leg.contract}</strong> · {leg.side} × {leg.quantity}
          {leg.bid != null ? ` · Bid ${leg.bid}` : ''}{leg.ask != null ? ` · Ask ${leg.ask}` : ''}
          {leg.premium != null ? ` · Reviewed premium ${leg.premium}` : ''}
        </li>)}</ul>
      </section> : null}
      {active.assignment ? <section aria-label="Original assignment"><h5>Original assignment</h5>
        <div className="magnetic-task-instructions">{renderText(active.assignment)}</div></section> : null}
      {active.sources?.length ? <ul aria-label="Sources">{active.sources.map((source, i) =>
        <li key={i}>{renderText(source)}</li>)}</ul> : null}
      {active.rootTaskId && onTeamReport ? <button type="button" onClick={() => onTeamReport(active.rootTaskId!)}>Open team report</button> : null}
    </> : <>
      <h4>Works</h4>
      {works.length ? <ul className="graph-work-list">{works.map(work => <li key={work.id}>
        <button type="button" onClick={() => setActive(work)}>{work.title}</button>
      </li>)}</ul> : null}
      {loading ? <p role="status">Checking retained results...</p> : null}
      {portfolioFailed ? <p role="status">Published Works are unavailable.</p> : null}
      {!loading && unavailable > 0 ? <p role="status">{unavailable} historical {unavailable === 1 ? 'reference has' : 'references have'} no verified original available.</p> : null}
      {!loading && !works.length && !unavailable && !portfolioFailed ? <p>No published Works.</p> : null}
    </>}
  </section>;
}
