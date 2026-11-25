/**
 * Entity: AgentGraph
 * Relationship: Opens original Works and observed results from either their saved Card or verified subject in the shared Inspector.
 */

import { useEffect, useState, type ReactNode } from 'react';
import { applicationFetch } from '../../lib/applicationApi';

type TeamReport = { task_id: string; root_id: string };
type OriginalRunWork = { runId: string; content: string; assignment?: string; resultKind: string; rootTaskId?: string };
type CardWork = {
  retainedRuns?: Array<{ id: string; author: string }>;
  works: Array<{ record_id: string; record_kind: string; content: string; source_references: string[]; team_report?: TeamReport }>;
  reports: Array<{ run_id: string; final_result: string; finished_at: string; provider: string | null;
    provider_model_id: string | null; provider_input_tokens: number | null; provider_output_tokens: number | null;
    provider_cached_tokens: number | null; provider_reasoning_tokens: number | null;
    total_cost_usd: number | null; cost_status: string | null; team_report?: TeamReport }>;
};

export default function AgentGraphWorkInspector({ projectId, cardId, runs = [], renderText, onTeamReport }: {
  projectId: string;
  cardId?: string;
  runs?: Array<{ id: string; author: string }>;
  renderText: (text: string) => ReactNode;
  onTeamReport?: (rootId: string) => void;
}) {
  const [data, setData] = useState<CardWork | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [originals, setOriginals] = useState<Record<string, OriginalRunWork | 'loading' | 'unavailable'>>({});
  useEffect(() => {
    if (!cardId) return;
    const controller = new AbortController();
    const query = new URLSearchParams({ projectId, cardId });
    void (async () => {
      try {
        const response = await applicationFetch(`/api/thinkgraph/card-work?${query}`, { signal: controller.signal });
        if (!response.ok) throw new Error('Card work unavailable.');
        const result = await response.json();
        if (result.projectId !== projectId || result.cardId !== cardId
          || !Array.isArray(result.works) || !Array.isArray(result.reports)) throw new Error('Card work scope is invalid.');
        if (!controller.signal.aborted) setData(result);
      } catch {
        if (!controller.signal.aborted) setUnavailable(true);
      }
    })();
    return () => controller.abort();
  }, [cardId, projectId]);

  const openOriginal = async (runId: string) => {
    setOriginals(current => ({ ...current, [runId]: 'loading' }));
    try {
      const query = new URLSearchParams({ projectId, runId });
      const response = await applicationFetch(`/api/thinkgraph/card-work?${query}`);
      const work = await response.json();
      if (!response.ok || work.projectId !== projectId || work.runId !== runId || typeof work.content !== 'string') {
        throw new Error('Original work unavailable.');
      }
      setOriginals(current => ({ ...current, [runId]: work }));
    } catch {
      setOriginals(current => ({ ...current, [runId]: 'unavailable' }));
    }
  };
  const allRuns = [...new Map([...runs, ...(data?.retainedRuns || [])].map(run => [run.id, run])).values()];
  return <>
    <section aria-label="Works">
      <h4>Works</h4>
      {cardId && unavailable ? <p role="status">Card work is unavailable.</p> : null}
      {cardId && !unavailable && !data ? <p role="status">Loading Card work…</p> : null}
      {data?.works.map(work => <details key={work.record_id}>
        <summary>{work.record_kind.replaceAll('_', ' ')}</summary>
        <div className="magnetic-task-instructions">{renderText(work.content)}</div>
        {work.source_references.length > 0 ? <ul>{work.source_references.map((reference, i) =>
          <li key={`${i}:${reference}`}>{renderText(reference)}</li>)}</ul> : null}
        {work.team_report && onTeamReport ? <button type="button"
          onClick={() => onTeamReport(work.team_report!.root_id)}>Open team report</button> : null}
      </details>)}
      {allRuns.map(run => {
        const work = originals[run.id];
        return <div key={run.id}>
          {!work || work === 'unavailable' ? <button type="button" onClick={() => { void openOriginal(run.id); }}>
            {work === 'unavailable' ? 'Retry original Work' : `Open original Work · ${run.author}`}
          </button> : work === 'loading' ? <p role="status">Opening the retained result…</p> : <details open>
            <summary>{work.resultKind === 'summary' ? 'Retained task summary' : 'Original retained result'} · {run.author}</summary>
            {work.assignment ? <p>{renderText(work.assignment)}</p> : null}
            <div className="magnetic-task-instructions">{renderText(work.content)}</div>
            {work.rootTaskId && onTeamReport ? <button type="button"
              onClick={() => onTeamReport(work.rootTaskId!)}>Open team report</button> : null}
          </details>}
        </div>;
      })}
      {data && !data.works.length && !data.reports.length && !allRuns.length ? <p>No published Works.</p> : null}
    </section>
    {data?.reports.length ? <section aria-label="Completed task reports">
      <h4>Completed task reports</h4>
      {data.reports.map(report => <details key={report.run_id}>
        <summary>{new Date(report.finished_at).toLocaleString()}</summary>
        <div className="magnetic-task-instructions">{renderText(report.final_result)}</div>
        {(report.provider || report.provider_model_id) ? <p>{[report.provider, report.provider_model_id].filter(Boolean).join(' · ')}</p> : null}
        {report.provider_input_tokens != null ? <p>
          {report.provider_input_tokens.toLocaleString()} input · {report.provider_output_tokens?.toLocaleString() ?? '—'} output
          {report.provider_cached_tokens != null ? ` · ${report.provider_cached_tokens.toLocaleString()} cache reads` : ''}
          {report.provider_reasoning_tokens != null ? ` · ${report.provider_reasoning_tokens.toLocaleString()} reasoning` : ''}
        </p> : null}
        <p>{report.total_cost_usd == null ? 'Cost unavailable' : `$${report.total_cost_usd} USD · ${report.cost_status || 'source unspecified'}`}</p>
        {report.team_report && onTeamReport && report.team_report.task_id !== report.team_report.root_id
          ? <button type="button" onClick={() => onTeamReport(report.team_report!.root_id)}>Open team report</button> : null}
      </details>)}
    </section> : null}
  </>;
}
