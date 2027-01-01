/**
 * Entity: AgentGraph
 * Relationship: Reopens Project-scoped originals, published Hermes skill references, Quant backtest Works and verified reports on the Entity and Card Inspector.
 */

import { useEffect, useState, type ReactNode } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { graphEvidenceWasAvailable } from './knowledgeRange';
import { WorkerRecordInspector, type RecordSubject } from './WorkerRecordInspector';
import QuantSubjectWorks from './QuantSubjectWorks';

type WorkRun = { id: string; author: string; cardId?: string; finding?: boolean };
type WorkSubject = { id: string; title: string };
type WorkPart = { anchor: string; title: string };
type QuoteReview = { reference: string; symbol: string; expiry: string; underlyingAsOf?: string; basis?: string;
  assumptions?: { asOf?: string };
  legs: Array<{ contract: string; side: string; quantity: number; bid?: number; ask?: number;
    premium?: number; retrievedAt?: string }> };
export type Work = {
  id: string; title: string; author: string; content: string; assignment?: string;
  cardId?: string; rootTaskId?: string; sources?: string[]; quoteReview?: QuoteReview; acquiredAt?: string;
  parts?: WorkPart[]; verification?: string; referenceOnly?: boolean; ownerSubject?: RecordSubject;
};
type CardWork = {
  nextPage?: number | null;
  retainedRuns?: WorkRun[];
  works: Array<{ record_id: string; record_kind: string; content: string; source_references: string[]; created_at?: string;
    details?: { title?: string }; team_report?: { root_id: string }; quote_review?: QuoteReview; original_unavailable?: boolean }>;
  reports: Array<{ run_id: string }>;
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

function wikiWorkLink(projectId: string, workId: string, anchor: string): string | undefined {
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  if (!uuid.test(projectId) || !uuid.test(workId) || !/^[A-Za-z][A-Za-z0-9_-]{0,127}$/.test(anchor)) return;
  const configured = import.meta.env.VITE_PROJECT_WIKI_ORIGIN;
  const local = window.location.hostname === '127.0.0.1' || window.location.hostname === 'localhost';
  if (!configured && !local) return;
  try {
    const base = new URL(configured || 'http://127.0.0.1:8081');
    if (base.protocol !== 'https:' && !(local && base.protocol === 'http:' && base.hostname === '127.0.0.1')) return;
    if (base.username || base.password) return;
    const href = new URL('/wiki/index.php', base);
    href.searchParams.set('title', `Project/${projectId}/Works/${workId}`);
    href.hash = anchor;
    return href.href;
  } catch {
    return;
  }
}

function uniqueWorks(works: Work[]): Work[] {
  const unique = new Map<string, Work>();
  for (const work of works) {
    const body = work.content.trim();
    if (!body && !work.referenceOnly) continue;
    const key = JSON.stringify([work.cardId || work.author, work.id]);
    const previous = unique.get(key);
    if (!previous) unique.set(key, work);
    else unique.set(key, { ...previous, assignment: previous.assignment || work.assignment,
      rootTaskId: previous.rootTaskId || work.rootTaskId, sources: previous.sources?.length ? previous.sources : work.sources });
  }
  return [...unique.values()];
}

export default function AgentGraphWorkInspector({ projectId, cardId, author, runs = [], subjectsByRun, focusedWork,
  renderText, onSubject, onTeamReport, contributorAction, through = null, subject, resolveSubject, cardName, files, readFile,
  showLearnedSkills = true }: {
  projectId: string;
  focusedWork?: Work;
  cardId?: string;
  author?: string;
  runs?: WorkRun[];
  subjectsByRun?: ReadonlyMap<string, readonly WorkSubject[]>;
  renderText: (text: string) => ReactNode;
  onSubject?: (id: string) => void;
  onTeamReport?: (rootId: string) => void;
  contributorAction?: (cardId: string) => (() => void) | undefined;
  through?: number | null;
  subject?: RecordSubject;
  resolveSubject?: (member: RecordSubject) => { title: string; open: () => void } | undefined;
  cardName?: (id: string) => string | undefined;
  files?: { path: string; authors: string[] }[];
  showLearnedSkills?: boolean;
  readFile?: (path: string) => Promise<{ content: string; truncated: boolean } | null>;
}) {
  const [published, setPublished] = useState<Work[]>([]);
  const [subjectWorks, setSubjectWorks] = useState<Work[]>([]);
  const [backtests, setBacktests] = useState(0);
  const [subjectOffset, setSubjectOffset] = useState(0);
  const [subjectNext, setSubjectNext] = useState<number | null>(null);
  const [subjectStatus, setSubjectStatus] = useState<'loading' | 'ready' | 'error'>('ready');
  const [originals, setOriginals] = useState<Work[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [wikiPart, setWikiPart] = useState<{ workId: string; anchor: string } | null>(null);
  const [query, setQuery] = useState('');
  const [source, setSource] = useState<{ path: string; content: string } | null>(null);
  const [domainPage, setDomainPage] = useState<number | null>(null);
  const [domainNext, setDomainNext] = useState<number | null>(null);
  type Domain = { id: string; cardId: string; title: string; kind: string; acquiredAt: string };
  const [domain, setDomain] = useState<Domain[]>([]);
  const [detail, setDetail] = useState<Domain | null>(null);
  const [domainText, setDomainText] = useState('');
  const [domainError, setDomainError] = useState('');
  const domainAuthority = subject?.authority, domainEntity = subject?.id;
  useEffect(() => {
    if (!domainAuthority || !domainEntity || cardId) return;
    const abort = new AbortController();
    const params = new URLSearchParams({ projectId, view: 'subject-publications', authority: domainAuthority,
      entityId: domainEntity, offset: String(subjectOffset) });
    setSubjectStatus('loading');
    void applicationFetch(`/api/thinkgraph/card-work?${params}`, { signal: abort.signal }).then(async response => {
      if (!response.ok) throw Error();
      const data = await response.json();
      if (data.projectId !== projectId || data.subject?.authority !== domainAuthority || data.subject?.id !== domainEntity
        || !Array.isArray(data.works)) throw Error();
      if (abort.signal.aborted) return;
      if (!subjectOffset) setBacktests(data.backtestCount || 0);
      const page: Work[] = data.works.flatMap((work: {
        project_id: string; record_id: string; card_id: string; author: string; title?: string;
        content?: string; created_at: string; source_references?: string[]; parts?: WorkPart[]; verification?: string;
        referenceOnly?: boolean; ownerSubject?: RecordSubject; team_report?: { root_id: string };
      }) => work?.project_id === projectId && typeof work.record_id === 'string'
        && (typeof work.content === 'string' || (work.referenceOnly === true && typeof work.title === 'string'))
        ? [{ id: work.record_id, cardId: work.card_id, author: work.author, title: workTitle(work.content || '', work.title),
          content: work.referenceOnly ? '' : work.content || '', acquiredAt: work.created_at,
          sources: work.referenceOnly ? undefined : work.source_references, parts: work.parts, rootTaskId: work.team_report?.root_id,
          verification: work.verification, referenceOnly: work.referenceOnly, ownerSubject: work.ownerSubject }] : []);
      setSubjectWorks(previous => subjectOffset ? [...previous, ...page] : page);
      setSubjectNext(typeof data.nextOffset === 'number' && data.nextOffset > subjectOffset ? data.nextOffset : null);
      setSubjectStatus('ready');
    }).catch(() => { if (!abort.signal.aborted) setSubjectStatus('error'); });
    return () => abort.abort();
  }, [projectId, cardId, domainAuthority, domainEntity, subjectOffset]);
  useEffect(() => {
    if (domainPage === null) return;
    const abort = new AbortController();
    const params = new URLSearchParams({ projectId, view: 'domain' });
    if (detail) { params.set('cardId', detail.cardId); params.set('recordId', detail.id); }
    else if (cardId) params.set('cardId', cardId);
    else if (domainAuthority && domainEntity) { params.set('authority', domainAuthority); params.set('entityId', domainEntity); }
    else return;
    if (!detail) params.set('offset', String(domainPage));
    setDomainError(''); setDomainText('');
    void applicationFetch(`/api/thinkgraph/card-work?${params}`, { signal: abort.signal }).then(async response => {
      if (!response.ok) throw Error();
      const data = await response.json();
      if (abort.signal.aborted) return;
      if (data.projectId !== projectId) throw Error();
      if (detail) {
        if (data.recordId !== detail.id || data.cardId !== detail.cardId || data.kind !== detail.kind || !data.original) throw Error();
        setDomainText(JSON.stringify(data.original, null, 2));
      } else {
        if (!Array.isArray(data.records)) throw Error();
        setDomain(current => [...new Map([...(domainPage ? current : []), ...data.records].map(row => [row.id, row])).values()]);
        setDomainNext(data.nextOffset ?? null);
      }
    }).catch(() => { if (!abort.signal.aborted) setDomainError('Domain records unavailable.'); });
    return () => abort.abort();
  }, [projectId, cardId, domainAuthority, domainEntity, domainPage, detail]);
  const [loading, setLoading] = useState(true);
  const [unavailable, setUnavailable] = useState(0);
  const [portfolioFailed, setPortfolioFailed] = useState(false);
  const [page, setPage] = useState(0);
  const [nextPage, setNextPage] = useState<number | null>(null);
  const runKey = JSON.stringify(runs);
  useEffect(() => {
    const controller = new AbortController();
    const request = async (query: URLSearchParams) => {
      const response = await applicationFetch(`/api/thinkgraph/card-work?${query}`, { signal: controller.signal });
      if (!response.ok) throw new Error('Work unavailable.');
      return response.json();
    };
    if (!page) { setPublished([]); setOriginals([]); setActiveId(null); setQuery(''); setUnavailable(0); }
    setLoading(true); setPortfolioFailed(false);
    void (async () => {
      const references = new Map((page ? [] : JSON.parse(runKey) as WorkRun[]).map(run => [run.id, run]));
      if (cardId) {
        try {
          const result: CardWork & { projectId: string; cardId: string } = await request(new URLSearchParams({ projectId, cardId, ...(page ? { page: String(page) } : {}) }));
          if (result.projectId !== projectId || result.cardId !== cardId
            || !Array.isArray(result.works) || !Array.isArray(result.reports)) throw new Error('Invalid Work scope.');
          if (controller.signal.aborted) return;
          for (const run of result.retainedRuns ?? []) if (!references.has(run.id)) references.set(run.id, { ...run, cardId });
          for (const { run_id: id } of result.reports) if (!references.has(id)) references.set(id, { id, cardId, author: author || '' });
          setNextPage(result.nextPage ?? null);
          setPublished(current => [...current,
            ...result.works.flatMap(work => typeof work.content === 'string' && work.content.trim()
              && !work.original_unavailable && (work.record_kind !== 'option_quote_review' || work.quote_review) ? [{
              id: work.record_id,
              title: work.quote_review
                ? `${workTitle(work.content, work.details?.title)} · ${reviewTime(work.quote_review)}`
                : workTitle(work.content, work.details?.title),
              author: author || '', cardId, acquiredAt: work.created_at,
              content: work.content, rootTaskId: work.team_report?.root_id, sources: work.source_references, quoteReview: work.quote_review,
            }] : []),
          ]);
          setUnavailable(current => current + result.works.filter(work => work.original_unavailable
            || (work.record_kind === 'option_quote_review' && !work.quote_review)).length);
        } catch {
          if (controller.signal.aborted) return;
          setPortfolioFailed(true);
        }
      }
      const pending = [...references.values()];
      for (let index = 0; index < pending.length && !controller.signal.aborted; index += 4) {
        const batch = await Promise.allSettled(pending.slice(index, index + 4).map(async (run): Promise<Work> => {
          if (run.finding && run.cardId) {
            const { finding, projectId: owner } = await request(new URLSearchParams({ projectId, view: 'finding', cardId: run.cardId, recordId: run.id }));
            if (owner !== projectId || finding?.card_id !== run.cardId || finding.record_id !== run.id ||
                typeof finding.content !== 'string' || !finding.content.trim()) throw Error('Original finding unavailable.');
            return { id: run.id, cardId: run.cardId, author: run.author, title: workTitle(finding.content, finding.details?.title),
              acquiredAt: finding.created_at, content: finding.content, sources: finding.source_references };
          }
          const work = await request(new URLSearchParams({ projectId, runId: run.id }));
          if (work.projectId !== projectId || work.runId !== run.id || (run.cardId && work.cardId !== run.cardId)
            || !['result', 'report'].includes(work.resultKind) || typeof work.content !== 'string' || !work.content.trim()) {
            throw new Error('Original Work unavailable.');
          }
          return { id: run.id, title: workTitle(work.content, work.title, work.assignment), author: run.author, cardId: work.cardId || run.cardId,
            content: work.content, assignment: work.assignment, acquiredAt: work.finishedAt,
            rootTaskId: work.rootTaskId !== work.taskId ? work.rootTaskId : undefined };
        }));
        if (controller.signal.aborted) return;
        setOriginals(current => [...current, ...batch.flatMap(result => result.status === 'fulfilled' ? [result.value] : [])]);
        setUnavailable(current => current + batch.filter(result => result.status === 'rejected').length);
      }
      if (!controller.signal.aborted) setLoading(false);
    })();
    return () => controller.abort();
  }, [author, cardId, projectId, runKey, page]);

  const works = uniqueWorks([...subjectWorks, ...originals, ...published].filter(work => graphEvidenceWasAvailable(work, through)));
  const skillWorks = new Map<string, Work>();
  if (subject && showLearnedSkills) {
    for (const work of works) {
      if (work.cardId !== 'card_assist_xvhztm') continue;
      for (const source of work.sources ?? []) {
        const name = /^hermes-skill:agent-xvhztm\/([a-z0-9][a-z0-9._-]{0,63})$/.exec(source)?.[1];
        if (name && !skillWorks.has(name)) skillWorks.set(name, work);
      }
    }
  }
  const active = focusedWork || works.find(work => work.id === activeId);
  const owningEntity = active?.referenceOnly && active.ownerSubject ? resolveSubject?.(active.ownerSubject) : undefined;
  const wikiParts = active?.parts && (active.parts.length ? active.parts : [{ anchor: 'work', title: 'Original contribution' }]);
  const wikiSection = active && wikiPart?.workId === active.id ? wikiWorkLink(projectId, active.id, wikiPart.anchor) : undefined;
  const openContributor = active?.cardId ? contributorAction?.(active.cardId) : undefined;
  const terms = query.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  const filtered = terms.length ? works.filter(work => {
    const text = [work.title, work.author, work.assignment, work.content].join(' ').toLocaleLowerCase();
    return terms.every(term => text.includes(term));
  }) : works;
  return <section aria-label="Works">
    {active ? <>
      {!focusedWork && <button type="button" onClick={() => setActiveId(null)}>Back to Works</button>}
      <h4>{active.title}</h4>
      {active.author ? <p>Produced by {active.author}</p> : null}
      {owningEntity ? <button type="button" onClick={owningEntity.open}>Open Work at {owningEntity.title}</button> : null}
      {active.verification === 'attributed_publication_not_independent_verification' ? <small>Attributed publication</small> : null}
      {openContributor ? <button type="button" onClick={openContributor}>Open contributor in 3D</button> : null}
      {subjectsByRun?.get(active.id)?.length ? <ul aria-label="Subject Entities">{subjectsByRun.get(active.id)!.map(subject =>
        <li key={subject.id}><button type="button" onClick={() => onSubject?.(subject.id)}>{subject.title}</button></li>)}</ul> : null}
      {wikiParts?.length ? <ul aria-label="Wiki sections">{wikiParts.map(part => {
        const link = wikiWorkLink(projectId, active.id, part.anchor);
        return link ? <li key={part.anchor}><button type="button" onClick={() => setWikiPart({ workId: active.id, anchor: part.anchor })}>
          {part.title}</button></li> : null;
      })}</ul> : null}
      {wikiSection ? <>
        <iframe title="Work in MediaWiki" src={wikiSection} loading="lazy"
          style={{ width: '100%', minHeight: 320, border: 0 }} />
        <a href={wikiSection} target="_blank" rel="noreferrer">Open in MediaWiki</a>
        <button type="button" onClick={() => setWikiPart(null)}>{active.referenceOnly ? 'Close section' : 'Show original Work'}</button>
      </> : active.referenceOnly ? null : <div className="magnetic-task-instructions">{renderText(active.content)}</div>}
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
      {active.sources?.length ? <section aria-label="Source references"><h5>Source references</h5>
        <ul>{active.sources.map((source, i) => <li key={i}>{/^https?:\/\//i.test(source)
          ? <a href={source} target="_blank" rel="noreferrer">{source}</a> : renderText(source)}</li>)}</ul>
      </section> : null}
      {active.rootTaskId && onTeamReport ? <button type="button" onClick={() => onTeamReport(active.rootTaskId!)}>Open Magnetic report</button> : null}
    </> : <>
      <h4>Works</h4>
      {skillWorks.size > 0 && <section aria-label="Learned skills">
        <h5>Learned skills</h5>
        <ul className="graph-work-list">{[...skillWorks].map(([name, work]) => <li key={name}>
          <button type="button" onClick={() => setActiveId(work.id)}>{name}</button>
        </li>)}</ul>
      </section>}
      {subject && backtests > 0 && <QuantSubjectWorks key={JSON.stringify([projectId, subject, through])}
        {...{projectId, subject, through, resolveSubject, readFile}} />}
      {files?.length && readFile ? <ul aria-label="Implementation references">{files.map(file => <li key={file.path}>
        <button type="button" onClick={() => {
          setSource({ path:file.path, content:'Opening source…' });
          void readFile(file.path).then(result => setSource(current => current?.path === file.path
            ? { path:file.path, content: result ? result.content + (result.truncated ? '\n[Source excerpt]' : '') : 'Source unavailable.' } : current))
            .catch(() => setSource(current => current?.path === file.path ? { path:file.path, content:'Source unavailable.' } : current));
        }}>{file.path}</button> {file.authors.map(id => cardName?.(id) || id).join(', ')}
      </li>)}</ul> : null}
      {source && <details open><summary>Current source · {source.path}</summary><pre>{source.content}</pre></details>}
      {(cardId || subject) && <details onToggle={event => { if (event.currentTarget.open && domainPage === null) setDomainPage(0); }}>
        <summary>Domain results</summary>
        {detail ? <><button type="button" onClick={() => setDetail(null)}>Back to domain results</button>
          <h5>{detail.title}</h5>{domainText && <pre style={{ whiteSpace: 'pre-wrap' }}>{domainText}</pre>}</> :
          <><ul>{domain.filter(row => graphEvidenceWasAvailable(row, through)).map(row => <li key={row.id}>
            <button type="button" onClick={() => setDetail(row)}>{row.title}</button> · {new Date(row.acquiredAt).toLocaleDateString()}
          </li>)}</ul>{domainNext !== null && <button type="button" onClick={() => setDomainPage(domainNext)}>Older domain results</button>}</>}
        {domainError && <p role="status">{domainError}</p>}
      </details>}
      {(subject || cardId) && <WorkerRecordInspector key={JSON.stringify([projectId, cardId, subject, through])}
        {...{ projectId, cardId, subject, through, resolveSubject, cardName, openCard: contributorAction }} />}
      {works.length > 1 ? <label className="graph-work-search">Search retained Works
        <input type="search" value={query} onChange={event => setQuery(event.target.value)} />
      </label> : null}
      {filtered.length ? <ul className="graph-work-list">{filtered.map(work => <li key={work.id}>
        <button type="button" onClick={() => setActiveId(work.id)}>{work.title}</button>
        {work.referenceOnly ? <small>Section reference</small> : null}
        {!cardId && work.author ? <small>{work.author}</small> : null}
      </li>)}</ul> : null}
      {!loading && works.length > 0 && !filtered.length ? <p role="status">No retained Works match your search.</p> : null}
      {loading ? <p role="status">Checking retained results...</p> : null}
      {subjectStatus === 'error' ? <p role="status">Entity publications unavailable.</p> : null}
      {subjectNext !== null && <button type="button" disabled={subjectStatus === 'loading'} onClick={() => setSubjectOffset(subjectNext)}>Older Entity Works</button>}
      {nextPage !== null && <button type="button" disabled={loading} onClick={() => setPage(nextPage)}>Older reports and publications</button>}
      {portfolioFailed ? <p role="status">Published Works are unavailable.</p> : null}
      {!loading && unavailable > 0 ? <p role="status">{unavailable} historical {unavailable === 1 ? 'reference has' : 'references have'} no verified original available.</p> : null}
      {!loading && subjectStatus === 'ready' && !works.length && !backtests && !unavailable && !portfolioFailed ? <p>No published Works.</p> : null}
    </>}
  </section>;
}
