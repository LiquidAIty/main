// Entity: Main Chat
// Relationship: Keeps exact native task references actionable from Main before the Project graph mounts and verifies their destination.
// Entity: AgentGraph
// Relationship: Shares bounded, authenticated Inspector reads between visible references within one mounted Project.
// Entity: Trading
// Relationship: Resolves saved Quant study and backtest titles through their existing Project catalogs.
// Entity: Creative Canvas
// Relationship: Links exact presentation covers and Wiki page keys to the owning Project canvas.

import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { Work } from '../knowledge/AgentGraphWorkInspector';

type Entry = { id: string; title: string; kind: 'work' | 'task' | 'mission' | 'file' | 'forecast' | 'study' | 'backtest' | 'publication' | 'wiki'; cardId?: string; work?: Work; href?: string };
type Result = Entry | 'Not found' | 'Access restricted' | 'Temporarily unavailable' | 'Unresolved';
type Scope = {
  hasMagnetic?: boolean;
  lookup: (id: string, kind: string) => Promise<Result>;
  open: (entry: Entry | null) => void;
  active: Entry | null;
  tasks: Entry[];
  setTasks: (tasks: Entry[]) => void;
};
export const ReferenceContext = createContext<Scope | null>(null);

type Card = { cardId: string; title: string };
const recordPattern = /\b(?:[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}|t_[a-f\d]{8,32}|[a-f\d]{64}|[a-f\d]{40}|mem_[A-Z\d]{20,32})\b/gi;
const typed = /^(work|task|mission|forecast|backtest|study|file|wiki|publication|revision|function):(.+)$/i;
const sourcePath = /^(?:[\w.-]+\/)+[\w.-]+\.(?:py|ts|tsx|js|mjs|rs|sql|md|json|css|php)$/i;

export function projectRecordReader(projectId: string, cards: readonly Card[], signal: AbortSignal, quantCard?: string) {
  const pages = new Map<string, Promise<any>>();
  async function catalog(kind: 'study' | 'backtest' | 'canvas') {
    const previous = pages.get(kind);
    if (previous) return previous;
    const scope = { projectId, deckId: 'deck_builder', cardId: quantCard || '' };
    const pending = (async () => {
      const response = kind === 'canvas'
        ? await applicationFetch('/api/projects/' + encodeURIComponent(projectId) + '/creative-canvas', { signal })
        : kind === 'backtest'
          ? await applicationFetch('/api/trading/forecast/backtests?' + new URLSearchParams(scope), { signal })
          : await applicationFetch('/api/trading/forecast/optimization', { method: 'POST', signal,
            headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...scope, action: 'catalog' }) });
      if (!response.ok) throw response.status;
      const data = await response.json();
      if (data.projectId && data.projectId !== projectId) throw 403;
      return data;
    })();
    pages.set(kind, pending);
    try { return await pending; } catch (error) { pages.delete(kind); throw error; }
  }
  async function read(params: Record<string,string>) {
    const query = new URLSearchParams({ projectId, ...params }).toString();
    const cached = pages.get(query);
    if (cached) return cached;
    const pending = (async () => {
      const response = await applicationFetch('/api/thinkgraph/card-work?' + query, { signal, cache: 'no-store' });
      if (!response.ok) throw response.status;
      const data = await response.json();
      if (data.projectId !== projectId || (params.cardId && data.cardId !== params.cardId && params.view !== 'domain')) throw 403;
      return data;
    })();
    pages.set(query, pending);
    try { return await pending; } catch (error) { pages.delete(query); throw error; }
  }
  return async (id: string, kind: string): Promise<Result> => {
    try {
      if (kind === 'study' || kind === 'backtest') {
        if (!quantCard || !cards.some(c => c.cardId === quantCard)) return 'Unresolved';
        const data = await catalog(kind);
        const rows = kind === 'study' ? data.studies : data.runs;
        const matched = rows.filter((record: { id: string }) => record.id === id);
        if (matched.length !== 1) return 'Unresolved';
        const title = kind === 'study' ? matched[0].name : matched[0].title;
        if (typeof title !== 'string' || !title.trim()) return 'Unresolved';
        const query = new URLSearchParams({ projectId, workspace: 'quant' });
        if (kind === 'study') { query.set('quantView', 'optimization'); query.set('quantStudy', id); }
        else query.set('backtest', id);
        return { id, title, kind, href: '/agentbuilder?' + query };
      }
      if (kind === 'publication' || kind === 'wiki') {
        const { layout } = await catalog('canvas');
        const page = kind === 'wiki' && layout.objects.find((o: {pageKey:string; type:string}) =>
          o.pageKey === id && o.type === 'text');
        const frame = layout.frames.find((f: {id:string; parentId:string|null; inPresentation?:boolean}) =>
          kind === 'wiki' ? page && f.id === page.frameId : !f.parentId && f.id === id && f.inPresentation !== false);
        if (!frame?.name?.trim()) return 'Unresolved';
        const query = new URLSearchParams({ projectId, workspace: 'home', [kind]: id });
        return { id, kind, title: frame.name, href: '/agentbuilder?' + query };
      }
      const domain = kind === 'forecast';
      const counts = domain ? null : (await read({ view: 'counts' })).workCounts;
      if (!domain && (!counts || typeof counts !== 'object')) throw 502;
      const authors = cards.filter(c => domain || Number(counts[c.cardId]) > 0);
      let more = authors.length > 24;
      // Reuse whole Inspector pages across repeated identifiers. Never follow IDs into other decks.
      for (let page = 0; page < 4; page++) {
        for (const { cardId, title: author } of authors.slice(0, 24)) {
          if (page && (domain || counts[cardId] <= page * 8)) continue;
          const data = await read(domain ? { cardId, view: 'domain' } : { cardId, page: String(page) });
          if (domain) {
            const row = data.records.find((v: any) => v.id === id && v.cardId === cardId && v.kind === 'forecast');
            if (row?.title) return { id, title: row.title, cardId, kind: 'forecast' };
            if (data.nextOffset != null) more = true;
            continue;
          }
          const row = data.works.find((v: any) => v.record_id === id);
          if (row) {
            if (row.project_id !== projectId || row.card_id !== cardId || row.deck_id !== 'deck_builder') throw 403;
            const title = row.details?.title;
            if (row.original_unavailable || typeof title !== 'string' || !title.trim() || !row.content) return 'Unresolved';
            return { kind: 'work', id, title, cardId, work: { id, title, cardId, author, content: row.content,
              acquiredAt: row.created_at, sources: row.source_references, verification: row.verification } };
          }
          if (data.nextPage != null && (page === 3 || counts[cardId] <= (page + 1) * 8)) more = true;
        }
      }
      return more || !kind ? 'Unresolved' : 'Not found';
    } catch (status) {
      return status === 401 || status === 403 ? 'Access restricted' : status === 404 ? 'Not found' : 'Temporarily unavailable';
    }
  };
}

export function ProjectReferences({ projectId, cards, showGraph, children, quantCard, magneticCardId }: {
  magneticCardId?: string | null;
  quantCard?: string;
  projectId: string; cards: readonly Card[]; showGraph: () => void; children: ReactNode;
}) {
  const [tasks, setTasks] = useState<Entry[]>([]);
  const [active, setActive] = useState<Entry | null>(null);
  const roster = JSON.stringify(cards.map(({ cardId, title }) => ({ cardId, title })));
  const lookup = useMemo(() => {
    const controller = new AbortController();
    return { controller, read: projectRecordReader(projectId, JSON.parse(roster), controller.signal, quantCard), mounted: false };
  }, [projectId, roster, quantCard]);
  useEffect(() => {
    lookup.mounted = true;
    setActive(null);
    return () => {
      lookup.mounted = false;
      queueMicrotask(() => { if (!lookup.mounted) lookup.controller.abort(); });
    };
  }, [lookup]);
  return <ReferenceContext.Provider value={projectId ? { tasks, setTasks, active, lookup: lookup.read,
    hasMagnetic: Boolean(magneticCardId && cards.some(card => card.cardId === magneticCardId)),
    open(entry) { setActive(entry); if (entry) showGraph(); } } : null}>{children}</ReferenceContext.Provider>;
}

function RecordLink({ id, kind, literal }: { id: string; kind: string; literal: string }) {
  const scope = useContext(ReferenceContext);
  const lookup = scope?.lookup;
  const [result, setResult] = useState<Result | null>(null);
  const [expanded, setExpanded] = useState(false);
  const task = scope?.tasks.find(row => row.id === id && (kind === 'task' || kind === 'mission'));
  const file = kind === 'file' && sourcePath.test(id) && !id.split('/').includes('..');
  useEffect(() => {
    setResult(null);
    if (!lookup || !['', 'work', 'forecast', 'study', 'backtest', 'wiki', 'publication'].includes(kind)
      || !id || id.length > 256 || (!kind && !/^[a-f\d-]{36}$/i.test(id))) return;
    let stopped = false;
    void lookup(id, kind).then(item => { if (!stopped) setResult(item); });
    return () => { stopped = true; };
  }, [lookup, id, kind]);
  if (!scope) return <>{literal}</>;
  if ((kind === 'task' || kind === 'mission') && !task) {
    if (!scope.hasMagnetic || !/^t_[a-f0-9]{8}$/.test(id)) return <code>{id}</code>;
    return <span className="project-reference"><button type="button" title="Open in Magnetic"
      onClick={() => scope.open({ id, title:id, kind:'mission' })}>{id}</button></span>;
  }
  const entry: Entry | undefined = task || (file ? { id, title: id.split('/').pop()!, kind: 'file' }
    : result && typeof result !== 'string' ? result : undefined);
  const label = entry?.title || [result || 'Unresolved', kind, 'reference'].filter(Boolean).join(' ');
  if (entry?.href) return <a href={entry.href} title={id} target="_blank" rel="noreferrer">{entry.title}</a>;
  return <span className="project-reference">
    <button type="button" title={id} style={{ color: file ? '#c7a8ef' : undefined }}
      aria-expanded={entry ? undefined : expanded}
      onClick={() => entry ? scope.open(entry) : setExpanded(!expanded)}>{label}</button>
    {expanded && <code>{id}</code>}
  </span>;
}

export function inlineReferences(text: string, hint = '', code = false): ReactNode {
  if (code && sourcePath.test(text)) return <RecordLink id={text} kind="file" literal={text} />;
  const parts: ReactNode[] = [];
  let start = 0;
  for (const match of text.matchAll(recordPattern)) {
    const id = match[0], before = text.slice(start, match.index);
    if (code && id !== text) continue;
    if (/(?:https?:\/\/\S*|[\w./-]+[\/=?])$/i.test(before)) continue;
    const kind = /\bstudies:\s*(?:[a-f\d-]{36},\s*)*$/i.test(text.slice(0, match.index)) ? 'study'
      : (hint + before).match(/\b(work|task|mission|forecast|study|backtest|publication|wiki|revision)(?:\s+id)?[\s:#]*$/i)?.[1].toLowerCase()
      || (id.startsWith('t_') ? 'task' : '');
    parts.push(before, <RecordLink key={id + match.index} id={id} kind={kind} literal={id} />);
    start = match.index! + id.length;
  }
  return parts.length ? [...parts, text.slice(start)] : code ? <code>{text}</code> : text;
}

export function typedReference(destination: string) {
  const match = typed.exec(destination);
  return match ? <RecordLink kind={match[1].toLowerCase()} id={match[2]} literal={destination} /> : null;
}

export function ForecastReference({ projectId, entry }: { projectId: string; entry: Entry }) {
  const [body, setBody] = useState('Opening forecast…');
  useEffect(() => {
    const ac = new AbortController();
    const query = new URLSearchParams({ projectId, view: 'domain', cardId: entry.cardId!, recordId: entry.id });
    void applicationFetch('/api/thinkgraph/card-work?' + query, { signal: ac.signal }).then(async response => {
      if (!response.ok) throw response.status;
      const row = await response.json();
      if (row.projectId !== projectId || row.cardId !== entry.cardId || row.recordId !== entry.id ||
        row.kind !== 'forecast' || !row.original) throw 403;
      if (!ac.signal.aborted) setBody(JSON.stringify(row.original, null, 2));
    }).catch(status => { if (!ac.signal.aborted) setBody(status === 403 ? 'Access restricted' :
      status === 404 ? 'Forecast not found' : 'Forecast temporarily unavailable'); });
    return () => ac.abort();
  }, [entry, projectId]);
  return <><h4>{entry.title}</h4><pre style={{ whiteSpace: 'pre-wrap' }}>{body}</pre></>;
}
