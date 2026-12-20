// Entity: Main Chat
// Relationship: Resolves typed assistant references within the Project and keeps long unverified identifiers inspectable without inventing links.
// Entity: AgentGraph
// Relationship: Shares bounded, authenticated Inspector reads between visible references within one mounted Project.
// Entity: Trading
// Relationship: Resolves study IDs, unique evidence references and backtests to named results through the Project catalogs.
// Entity: Creative Canvas
// Relationship: Links exact presentation covers and Wiki page keys to the owning Project canvas.

import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { Work } from '../knowledge/AgentGraphWorkInspector';
import type { CanonicalEntityFocusTarget, CanonicalEntityMatcher, CanonicalEntityTextSegment } from './canonicalEntityLinks';

type Entry = { id: string; title: string; kind: 'work' | 'task' | 'mission' | 'report' | 'file' | 'code' | 'entity' | 'think' | 'know' | 'relationship' | 'forecast' | 'study' | 'backtest' | 'publication' | 'wiki'; cardId?: string; work?: Work; href?: string };
type Result = Entry | 'Not found' | 'Access restricted' | 'Temporarily unavailable' | 'Unresolved';
type Scope = {
  hasMagnetic?: boolean;
  lookup: (id: string, kind: string) => Promise<Result>;
  open: (entry: Entry | null) => void;
  active: Entry | null;
  tasks: Entry[];
  setTasks: (tasks: Entry[]) => void;
  resolveEntity: (id: string) => CanonicalEntityTextSegment | null;
  focusEntity: (id: string) => boolean;
};
export const ReferenceContext = createContext<Scope | null>(null);

type Card = { cardId: string; title: string };
const recordPattern = /\b(?:[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}|t_[a-f\d]{8,32}|[a-f\d]{64}|[a-f\d]{40}|mem_[A-Z\d]{20,32})\b/gi;
const typed = /^(work|task|mission|report|forecast|backtest|study|evidence|file|code|entity|think|know|relationship|edge|wiki|publication|revision|function):(.+)$/i;
const ASYNC_LOOKUP_KINDS = new Set(['work', 'think', 'know', 'forecast', 'study', 'evidence', 'backtest', 'wiki', 'publication']);
const KNOWN_REFERENCE_KINDS = new Set([
  'work', 'task', 'mission', 'report', 'forecast', 'study', 'evidence', 'backtest', 'publication', 'wiki',
  'entity', 'think', 'know', 'relationship', 'edge', 'code', 'file', 'revision', 'function',
]);

export function projectRecordReader(projectId: string, cards: readonly Card[], signal: AbortSignal, quantCard?: string,
  workerCardIds: readonly string[] = []) {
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
      const exactCardRecord = params.view === 'record' && params.cardId && data.cardId === params.cardId;
      if ((data.projectId && data.projectId !== projectId) || (!data.projectId && !exactCardRecord)
        || (params.cardId && data.cardId !== params.cardId && params.view !== 'domain')) throw 403;
      return data;
    })();
    pages.set(query, pending);
    try { return await pending; } catch (error) { pages.delete(query); throw error; }
  }
  return async (id: string, kind: string): Promise<Result> => {
    try {
      if (kind === 'think' || kind === 'know') {
        const params = new URLSearchParams({ projectId,
          [kind === 'think' ? 'memoryId' : 'knowId']: id });
        const response = await applicationFetch(`/api/${kind}graph/record?${params}`, { signal, cache: 'no-store' });
        if (!response.ok) throw response.status;
        const data = await response.json();
        const exactThink = kind === 'think' && data.memory?.id === id && typeof data.ownerEntityId === 'string';
        const exactKnow = kind === 'know' && data.id === id && data.graphitiEpisodeId === id
          && typeof data.ownerEntityId === 'string';
        if (!exactThink && !exactKnow) return 'Unresolved';
        const title = kind === 'think' ? data.memory.title : data.title;
        return { id, title: typeof title === 'string' && title.trim() ? title : kind === 'think' ? 'Think' : 'Know', kind };
      }
      if (kind === 'study' || kind === 'backtest' || kind === 'evidence') {
        if (!quantCard || !cards.some(c => c.cardId === quantCard)) return 'Unresolved';
        if (kind === 'evidence' && !/^[a-f0-9]{64}$/i.test(id)) return 'Unresolved';
        const target = kind === 'backtest' ? 'backtest' : 'study';
        const data = await catalog(target);
        const rows = target === 'study' ? data.studies : data.runs;
        const matched = rows.filter((record: { id: string; evidenceReference?: string }) =>
          kind === 'evidence' ? record.evidenceReference === id : record.id === id);
        if (matched.length !== 1) return 'Unresolved';
        const title = target === 'study' ? matched[0].name : matched[0].title;
        const recordId = matched[0].id;
        if (typeof title !== 'string' || !title.trim() || typeof recordId !== 'string' || !recordId) return 'Unresolved';
        const query = new URLSearchParams({ projectId, workspace: 'quant' });
        if (target === 'study') { query.set('quantView', 'optimization'); query.set('quantStudy', recordId); }
        else query.set('backtest', recordId);
        return { id: recordId, title: kind === 'evidence' ? title + ' evidence' : title, kind: target, href: '/agentbuilder?' + query };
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
      if (kind !== 'forecast' && kind !== 'work') return 'Unresolved';
      const domain = kind === 'forecast';
      const counts = domain ? null : (await read({ view: 'counts' })).workCounts;
      if (!domain && (!counts || typeof counts !== 'object')) throw 502;
      const workerRoster = new Set(workerCardIds);
      const authors = cards.filter(c => domain || workerRoster.has(c.cardId) && Number(counts[c.cardId]) > 0);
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

export function ProjectReferences({ projectId, cards, showGraph, children, quantCard, magneticCardId, workerCardIds = [], entityMatcher, onEntityFocus }: {
  magneticCardId?: string | null;
  quantCard?: string;
  workerCardIds?: readonly string[];
  entityMatcher?: CanonicalEntityMatcher | null;
  onEntityFocus?: (target: CanonicalEntityFocusTarget) => void;
  projectId: string; cards: readonly Card[]; showGraph: () => void; children: ReactNode;
}) {
  const [tasks, setTasks] = useState<Entry[]>([]);
  const [active, setActive] = useState<Entry | null>(null);
  const roster = JSON.stringify(cards.map(({ cardId, title }) => ({ cardId, title })));
  const workerRoster = JSON.stringify(workerCardIds);
  const lookup = useMemo(() => {
    const controller = new AbortController();
    return { controller, read: projectRecordReader(projectId, JSON.parse(roster), controller.signal, quantCard, JSON.parse(workerRoster)), mounted: false };
  }, [projectId, roster, quantCard, workerRoster]);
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
    resolveEntity(id) {
      const segments = entityMatcher?.segmentMessage('assistant', id);
      return segments?.find(segment => segment.target && (segment.referenceId === id || segment.text !== id)) || null;
    },
    focusEntity(id) {
      const match = entityMatcher?.segmentMessage('assistant', id)
        .find(segment => segment.target && (segment.referenceId === id || segment.text !== id));
      if (!match?.target || !onEntityFocus) return false;
      onEntityFocus(match.target);
      return true;
    },
    open(entry) { setActive(entry); if (entry) showGraph(); } } : null}>{children}</ReferenceContext.Provider>;
}

function RecordLink({ id, kind, literal, displayLabel }: { id: string; kind: string; literal: string; displayLabel?: string }) {
  const scope = useContext(ReferenceContext);
  const lookup = scope?.lookup;
  const [result, setResult] = useState<Result | null>(null);
  const task = scope?.tasks.find(row => row.id === id && (kind === 'task' || kind === 'mission' || kind === 'report'));
  const focusKind = kind === 'entity' || kind === 'think' || kind === 'know';
  const graphKind = kind === 'edge' ? 'relationship' : kind;
  const canonicalReference = focusKind ? scope?.resolveEntity(id) : null;
  const fallbackText = displayLabel?.trim() || literal;
  useEffect(() => {
    setResult(null);
    if (!lookup || !ASYNC_LOOKUP_KINDS.has(kind) || !id || id.length > 256) return;
    let stopped = false;
    void lookup(id, kind).then(item => { if (!stopped) setResult(item); });
    return () => { stopped = true; };
  }, [lookup, id, kind]);
  if (!scope || !KNOWN_REFERENCE_KINDS.has(kind)) return <Identifier text={fallbackText} />;
  const entry: Entry | undefined = task || (result && typeof result !== 'string' ? result : undefined);
  if (!entry && !canonicalReference) return <Identifier text={fallbackText} />;
  const destination = entry || {
    id,
    title: canonicalReference!.text || displayLabel || fallbackText,
    kind: graphKind as Entry['kind'],
  };
  const label = entry?.title || canonicalReference?.text || displayLabel || fallbackText;
  if (entry?.href) return <a href={entry.href} target="_blank" rel="noreferrer">{displayLabel || entry.title}</a>;
  return <span className="project-reference"><button type="button" aria-label={label}
    onClick={() => {
      if (focusKind && scope.focusEntity(id)) return;
      scope.open(destination);
    }}>{label}</button></span>;
}

function Identifier({ text }: { text: string }) {
  return text.length >= 32 && text.match(recordPattern)?.[0] === text
    ? <span className="chat-identifier" title={text} tabIndex={0} aria-label="Unverified reference. Focus for identifier.">
        <span className="chat-key">{text}</span><span className="chat-key-label">Unverified reference</span>
      </span>
    : <span>{text}</span>;
}

export function inlineReferences(text: string, hint = '', code = false): ReactNode {
  if (code && text.match(recordPattern)?.[0] !== text) return <code>{text}</code>;
  const parts: ReactNode[] = [];
  let start = 0;
  for (const match of text.matchAll(recordPattern)) {
    const id = match[0], index = match.index ?? 0, before = text.slice(start, index);
    if (/(?:https?:\/\/\S*|[\w./-]+[\/=?])$/i.test(text.slice(0, index))) continue;
    const matchedKind = /\bstudies:\s*(?:[a-f\d-]{36},\s*)*$/i.test(text.slice(0, index)) ? 'study'
      : (hint + before).match(/\b(works?|tasks?|missions?|reports?|forecasts?|study|studies|evidence|backtests?|publications?|wikis?|entity|entities|thinks?|knows?|relationships?|edges?|codes?|revisions?)(?:\s+(?:id|reference))?[\s:#]*$/i)?.[1].toLowerCase()
      || (id.startsWith('t_') ? 'task' : '');
    const kindLabels: Record<string, string> = { works: 'work', tasks: 'task', missions: 'mission', reports: 'report',
      studies: 'study', backtests: 'backtest', publications: 'publication', wikis: 'wiki', entities: 'entity',
      thinks: 'think', knows: 'know', relationships: 'relationship', edges: 'edge', codes: 'code', revisions: 'revision' };
    const kind = kindLabels[matchedKind] || matchedKind;
    if (code && (!hint.trim() || id.startsWith('t_') || !kind || !KNOWN_REFERENCE_KINDS.has(kind))) {
      return <code><Identifier text={text} /></code>;
    }
    parts.push(before, kind && KNOWN_REFERENCE_KINDS.has(kind)
      ? <RecordLink key={id + index} id={id} kind={kind === 'edge' ? 'relationship' : kind} literal={id} />
      : <Identifier key={id + index} text={id} />);
    start = index + id.length;
  }
  return parts.length ? [...parts, text.slice(start)] : text;
}

export function typedReference(destination: string, displayLabel = '') {
  const match = typed.exec(destination);
  if (!match) return null;
  const kind = match[1].toLowerCase();
  if (!KNOWN_REFERENCE_KINDS.has(kind)) return displayLabel || destination;
  return <RecordLink kind={kind} id={match[2]} literal={destination} displayLabel={displayLabel} />;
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
