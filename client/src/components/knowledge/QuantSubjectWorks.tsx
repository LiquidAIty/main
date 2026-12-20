// Entity: AgentGraph
// Relationship: Opens an exact backtest Work and its other subject and confirms each research preference through the Project owner.
// Entity: Automated Trading Bots
// Relationship: Displays comparable ticker and bot rankings, repeated evaluations, and historical strategy settings.
// Entity: CodeGraph
// Relationship: Opens deduplicated current implementation and test references through the existing Project source reader.

import { useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { RecordSubject } from './WorkerRecordInspector';

type Result = {
  id: string; study: string; solution: string; ticker: string; bot: string; botName: string;
  first: string; last: string; timeframe: string; completed: string; submitted: string; phase: string;
  engine?: string; version?: string; author: string; revision: string; receipt?: string; feed?: string;
  metrics: Record<string, number | null>; reason?: string; eligible: boolean; selected: boolean;
  configuration: unknown; other: RecordSubject; files: string[]; tests: string[];
};
type Cohort = { first: string; last: string; frame: string; engine?: string; phase: string; capital?: number;
  fee?: number; feed?: string; sessions?: number; category?: string };
type View = {
  projectId: string; subject: RecordSubject; total: number; byBot: boolean;
  cohorts: Record<string, Cohort>; cohort: string; studies: Record<string, string>; families: string[];
  metrics: Record<string, string>; metric: string; count: number; population: number;
  profitable: number; eligible: number; measured: number;
  selected: Record<string, { workId: string; name: string; subject: RecordSubject }>;
  groups: { key: string; value: number | null; works: Result[] }[];
  codes: { path: string; bots: string[] }[];
};

function amount(value: number | undefined | null, metric: string) {
  if (value == null || !Number.isFinite(value)) return 'Unavailable';
  if (['drawdown', 'net_return', 'capital_return'].includes(metric)) {
    return value.toLocaleString('en-US', { style: 'percent', maximumFractionDigits: 2 });
  }
  const money = ['pnl','realized','unrealized','gross_wins','gross_losses','worst_loss','peak_commitment',
    'avg_commitment','avg_active_capital','fees','pnl_per_1000'].includes(metric);
  return value.toLocaleString('en-US', { ...(money ? { style: 'currency', currency: 'USD' } : {}),
    maximumFractionDigits: money ? 2 : 4 });
}

export default function QuantSubjectWorks({ projectId, subject, through, resolveSubject, readFile }: {
  projectId: string; subject: RecordSubject; through: number | null;
  resolveSubject?: (member: RecordSubject) => { title: string; open: () => void } | undefined;
  readFile?: (path: string) => Promise<{ content: string; truncated: boolean } | null>;
}) {
  const [view, setView] = useState<View>();
  const [filter, setFilter] = useState({ cohort: '', study: '', family: '', top: '10', metric: 'realized' });
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState<string>();
  const [source, setSource] = useState<{ path: string; text: string }>();
  const [failure, setFailure] = useState('');
  const [pending, setPending] = useState(true);
  useEffect(() => {
    const abort = new AbortController();
    const query = new URLSearchParams({ projectId, view: 'backtests', authority: subject.authority, entityId: subject.id });
    for (const [key, value] of Object.entries(filter)) if (value) query.set(key, value);
    if (through != null && Number.isFinite(through)) query.set('through', new Date(through).toISOString());
    setPending(true);
    setFailure('');
    void applicationFetch('/api/thinkgraph/card-work?' + query, { signal: abort.signal, cache: 'no-store' })
      .then(async response => {
        if (!response.ok) throw Error();
        const next: View = await response.json();
        if (next.projectId !== projectId || next.subject?.authority !== subject.authority ||
            next.subject.id !== subject.id || (next.total && !Array.isArray(next.groups))) throw Error();
        if (!abort.signal.aborted) setView(next);
      }).catch(() => { if (!abort.signal.aborted) setFailure('Backtest Works are unavailable.'); })
      .finally(() => { if (!abort.signal.aborted) setPending(false); });
    return () => abort.abort();
  }, [projectId, subject.authority, subject.id, through, filter, version]);

  async function select(workId: string, selected: boolean) {
    setPending(true);
    try {
      const response = await applicationFetch('/api/thinkgraph/research-selection', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ projectId, workId, selected }),
      });
      if (!response.ok) throw Error();
      const saved = await response.json();
      if (saved.projectId !== projectId || saved.workId !== workId || saved.selected !== selected) throw Error();
      setSource(undefined);
      setVersion(current => current + 1);
    } catch {
      setFailure('Selection could not be confirmed. Reload to check its saved state.');
      setPending(false);
    }
  }

  function openSource(path: string) {
    if (!readFile) return;
    setSource({ path, text: 'Opening source…' });
    void readFile(path).catch(() => null).then(result => setSource(current => current?.path !== path ? current : {
      path, text: result ? result.content + (result.truncated ? '\n[Source excerpt]' : '') : 'Project source unavailable.',
    }));
  }

  if (failure) return <p role="status">{failure} <button onClick={() => setVersion(n => n + 1)}>Reload</button></p>;
  if (!view) return <small role="status">Reading backtests…</small>;
  if (!view.total) return <small>No backtests in this time range.</small>;
  const winners = Object.values(view.selected);
  const item = view.groups.flatMap(group => group.works).find(work => work.id === open);
  const other = view.byBot ? 'Ticker' : 'Bot';
  const change = (values: Partial<typeof filter>) => {
    setOpen(undefined);
    setFilter(current => ({ ...current, cohort: view.cohort, metric: view.metric, ...values }));
  };
  const member = (ref: RecordSubject, name: string) => {
    const link = resolveSubject?.(ref);
    return link ? <button type="button" onClick={link.open}>{name}</button> : name;
  };
  const metricLabel: Record<string, string> = { ...view.metrics, trades: 'Closed trades', fees: 'Fees',
    gross_wins: 'Gross gains', unrealized: 'Unrealized P&L', avg_commitment: 'Average commitment',
    net_return: 'Net return', winning_trades: 'Winning trades', losing_trades: 'Losing trades' };
  return <section aria-label="Quant backtests" aria-busy={pending} className="quant-subject">
    <style>{`
      .quant-subject {font-size:12px;font-variant-numeric:tabular-nums;min-width:0}
      .quant-subject select {color:inherit;background:#24282c;border:1px solid #ffffff30;border-radius:5px;
        padding:4px;min-width:0;width:100%}
      .quant-subject fieldset {border:0;padding:0;display:grid;gap:6px;grid-template-columns:repeat(2,minmax(0,1fr));margin:8px 0}
      .quant-subject label {min-width:0}
      .quant-subject table {width:100%;border-collapse:collapse}
      .quant-subject td,.quant-subject th {padding:4px;text-align:left;border-bottom:1px solid #ffffff19}
      .quant-subject tr[data-highlight] {background:rgba(93,190,180,.12)}
      .quant-subject td:nth-child(3) {text-align:right;white-space:nowrap}
      .quant-subject pre {white-space:pre-wrap;overflow-wrap:anywhere;max-height:300px;overflow:auto}
      .quant-subject button {overflow-wrap:anywhere;text-align:left}
    `}</style>
    <h5>Quant · {view.total} backtests · {winners.length} selected</h5>
    {item ? <article>
      <button type="button" onClick={() => setOpen(undefined)}>Back to ranking</button>
      <h5>{item.ticker} · {item.botName}</h5>
      <p>Completed · {item.first} – {item.last} · {item.timeframe} · {item.phase}</p>
      {member(item.other, 'Open ' + (view.byBot ? item.ticker : item.botName))}
      <dl>{Object.entries(metricLabel).map(([key, label]) => <div key={key}>
        <dt>{label}</dt><dd>{amount(item.metrics[key], key)}</dd>
      </div>)}</dl>
      <p>{item.reason || 'No qualification recorded.'}</p>
      <details><summary>Recorded configuration</summary><pre>{JSON.stringify(item.configuration, null, 2)}</pre></details>
      <details><summary>Work and source details</summary>
        <p>Engine {item.engine || 'unrecorded'} {item.version} · Feed {item.feed || 'unrecorded'}</p>
        <pre>{Object.entries({ Work:item.id, Study:item.study, Solution:item.solution, Bot:item.bot,
          Quant:item.author, Revision:item.revision, Receipt:item.receipt, Completed:item.completed })
          .map(([k,v]) => k + ' · ' + (v || 'Unavailable')).join('\n')}</pre>
      </details>
    </article> : <>
      <fieldset disabled={pending}>
        <label style={{gridColumn:'1 / -1'}}>Comparable period<select value={view.cohort}
          onChange={e => change({cohort:e.target.value, study:'', family:''})}>
          {Object.entries(view.cohorts).map(([key,c]) => <option key={key} value={key}>
            {c.first} – {c.last} · {c.frame} · {c.sessions ?? '?'} sessions · {c.engine || 'Unknown engine'} · {c.phase} · {c.category} · {c.feed} · {c.capital ?? '?'} · {c.fee ?? '?'} bp
          </option>)}
        </select></label>
        <label>Study<select value={filter.study} onChange={e=>change({study:e.target.value})}>
          <option value="">Comparable studies</option>
          {Object.entries(view.studies).map(([key,date],i)=><option key={key} value={key}>Study {i+1} · {new Date(date).toLocaleString()}</option>)}
        </select></label>
        <label>Family<select value={filter.family} onChange={e=>change({family:e.target.value})}>
          <option value="">All families</option>
          {view.families.map(f=><option key={f}>{f}</option>)}
        </select></label>
        <label>Rank by<select value={view.metric} onChange={e=>change({metric:e.target.value})}>
          {Object.entries(view.metrics).map(([key,label])=><option key={key} value={key}>{label}</option>)}
        </select></label>
        <label>Candidates<select value={filter.top} onChange={e=>change({top:e.target.value})}>
          <option value="winner">Winner</option><option value="5">Top 5%</option><option value="10">Top 10%</option>
          <option value="25">Top 25%</option><option value="all">All</option><option value="custom">Custom selection</option>
        </select></label>
      </fieldset>
      <p>{view.count} of {view.population} · {view.profitable} profitable · {view.eligible} eligible for research</p>
      {!view.eligible && <p>No qualifying historical result in this group.</p>}
      <table aria-label="Historical ranking"><thead><tr><th>Pick</th><th>{other}</th>
        <th>{view.metrics[view.metric] || 'Result'}</th><th>Work</th></tr></thead>
        <tbody>{view.groups.map(group => {
          const w = group.works[0], label = view.byBot ? w.ticker : w.botName;
          const firstEligible = view.groups.find(g=>g.works[0].eligible);
          return <tr key={group.key} data-highlight={group === firstEligible || undefined}>
            <td><input type="checkbox" aria-label={'Select ' + label} checked={w.selected}
              disabled={pending || through != null} onChange={e=>void select(w.id,e.target.checked)}/></td>
            <td>{member(w.other,label)}</td><td>{amount(group.value,view.metric)}</td>
            <td>{group.works.length === 1 ? <button onClick={()=>setOpen(w.id)}>Open</button> :
              <details><summary>{group.works.length} runs</summary>{group.works.map((r,i)=>
                <button key={r.id} onClick={()=>setOpen(r.id)}>{i ? 'Repeat' : 'Ranked'} · {new Date(r.submitted).toLocaleDateString()} · {amount(r.metrics[view.metric], view.metric)}</button>)}</details>}</td>
          </tr>;
        })}</tbody>
      </table>
      <small>Research only. Saved study choices take priority, then the newest submission. Ties follow the recorded identifier. Percentiles round up.</small>
    </>}
    {winners.length > 0 && <details><summary>Selected {view.byBot ? 'tickers' : 'bots'} · {winners.length}</summary>
      {winners.map(w=><div key={w.workId}>{member(w.subject,w.name)} <button disabled={pending || through != null}
        onClick={()=>void select(w.workId,false)}>Deselect</button></div>)}</details>}
    <h5>Codes · {view.codes.length}</h5>
    {!view.byBot && !winners.length && <small>Select a bot to inspect its current source.</small>}
    {view.codes.map(file => <details key={file.path}><summary>{file.path.split('/').at(-1)}</summary>
      <p>{file.bots.join(', ')}</p><button type="button" disabled={!readFile} onClick={()=>openSource(file.path)}>Open current source</button>
      {source?.path === file.path && <pre>{source.text}</pre>}
    </details>)}
  </section>;
}
