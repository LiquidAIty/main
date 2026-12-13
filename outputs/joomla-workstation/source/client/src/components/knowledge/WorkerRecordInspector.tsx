/**
 * Entity: Worker Records
 * Relationship: Lists scoped worker record references and opens their original PostgreSQL versions in the knowledge Inspector.
 */
import { useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { graphEvidenceWasAvailable } from './knowledgeRange';

export type RecordSubject = { authority: 'thinkgraph' | 'knowgraph'; id: string };
type Reference = { ownerCardId: string; recordId: string; version: number };
type Listed = Reference & { title: string; recordedAt: string; subjects: RecordSubject[] };
type Original = {
  card_id: string; record_id: string; version: number; record_type: string; updated_at: string;
  payload: Record<string, unknown>; source_execution: { turnId: string; sessionId: string };
  source_card_id?: string; source_record_id?: string; source_version?: number;
};

export function WorkerRecordInspector({ projectId, cardId, subject, through, resolveSubject, cardName, openCard }: {
  projectId: string; cardId?: string; subject?: RecordSubject; through: number | null;
  resolveSubject?: (subject: RecordSubject) => { title: string; open: () => void } | undefined;
  cardName?: (id: string) => string | undefined;
  openCard?: (id: string) => (() => void) | undefined;
}) {
  const [offset, setOffset] = useState(0);
  const [next, setNext] = useState<number | null>(null);
  const [rows, setRows] = useState<Listed[]>([]);
  const [selected, setSelected] = useState<Reference | null>(null);
  const [original, setOriginal] = useState<Original | null>(null);
  const [failure, setFailure] = useState('');
  const [loading, setLoading] = useState(true);
  const authority = subject?.authority;
  const entityId = subject?.id;
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setFailure('');
    const params = new URLSearchParams({ projectId, view: 'originals', offset: String(offset) });
    if (cardId) params.set('cardId', cardId);
    else if (entityId && authority) { params.set('entityId', entityId); params.set('authority', authority); }
    void applicationFetch(`/api/thinkgraph/card-work?${params}`, { signal: controller.signal }).then(async response => {
      if (!response.ok) throw Error();
      const page = await response.json();
      if (page.projectId !== projectId || (cardId ? page.cardId !== cardId
        : page.subject?.authority !== authority || page.subject?.id !== entityId) || !Array.isArray(page.records)) throw Error();
      if (controller.signal.aborted) return;
      setRows(previous => offset ? [...previous, ...page.records] : page.records);
      setNext(page.nextOffset);
    }).catch(() => { if (!controller.signal.aborted) setFailure('Worker record index unavailable.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [projectId, cardId, entityId, authority, offset]);
  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    setOriginal(null); setFailure('');
    const params = new URLSearchParams({ projectId, cardId: selected.ownerCardId, view: 'record',
      recordId: selected.recordId, version: String(selected.version) });
    void applicationFetch(`/api/thinkgraph/card-work?${params}`, { signal: controller.signal }).then(async response => {
      if (!response.ok) throw Error();
      const result = await response.json();
      const record: Original = result.record;
      if (result.projectId !== projectId || result.cardId !== selected.ownerCardId ||
        record.card_id !== selected.ownerCardId || record.record_id !== selected.recordId || record.version !== selected.version)
        throw Error();
      if (!controller.signal.aborted) setOriginal(record);
    }).catch(() => { if (!controller.signal.aborted) setFailure('This original version is unavailable.'); });
    return () => controller.abort();
  }, [projectId, selected]);
  const visible = rows.filter(row => graphEvidenceWasAvailable({ acquiredAt: row.recordedAt }, through));
  if (selected) {
    const author = openCard?.(selected.ownerCardId);
    const entry = visible.find(row => row.recordId === selected.recordId && row.ownerCardId === selected.ownerCardId && row.version === selected.version);
    return <section aria-label="Original worker record">
      <button type="button" onClick={() => { setSelected(null); setFailure(''); }}>Back to records</button>
      {failure ? <p role="status">{failure}</p> : !original ? <p role="status">Opening original version…</p> :
        <><h5>{typeof original.payload.title === 'string' ? original.payload.title : original.record_type}</h5>
          <p>{cardName?.(original.card_id) || original.card_id} · Version {original.version} · {new Date(original.updated_at).toLocaleString()}</p>
          {author && <button type="button" onClick={author}>Open contributor</button>}
          {entry?.subjects.map(member => {
            const target = resolveSubject?.(member);
            return target && <button type="button" key={member.authority + member.id} onClick={target.open}>{target.title}</button>;
          })}
          <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{JSON.stringify(original.payload, null, 2)}</pre>
          <details><summary>Original execution</summary><p>Session {original.source_execution.sessionId}</p><p>Turn {original.source_execution.turnId}</p></details>
          {original.source_card_id && original.source_record_id && original.source_version &&
            <button type="button" onClick={() => setSelected({ ownerCardId: original.source_card_id!,
              recordId: original.source_record_id!, version: original.source_version! })}>Open input version {original.source_version}</button>}
        </>}
    </section>;
  }
  return <>{visible.length > 0 && <ul aria-label="Saved worker records" className="graph-work-list">{visible.map(row =>
    <li key={[row.ownerCardId, row.recordId, row.version].join(':')}><button type="button" onClick={() => setSelected(row)}>
      {row.title} · v{row.version}</button>{!cardId && <small>{cardName?.(row.ownerCardId) || row.ownerCardId}</small>}</li>)}</ul>}
    {next !== null && <button type="button" disabled={loading} onClick={() => setOffset(next)}>Older worker records</button>}
    {failure && <p role="status">{failure}</p>}</>;
}
