// Entity: Saved Cards
// Relationship: Exposes existing Bot Chat admissions, held queues and receipt-checked recovery in the selected Card's Inspector.
// Entity: Agent Messaging
// Relationship: Separates the sender's outstanding local teammate deliveries from human messages and delegated worker counts.

import { useEffect, useRef, useState } from 'react';
import { hermesGateway } from './hermesHost';
import type { HermesRuntimeSnapshot } from './hermesRuntimeClient';
import { actOnPrompt, queueSummary, queueView, type QueueView } from './sessionQueue';
import { historyMessages, openBotChat, type HermesChatMessage } from './useHermesMainChat';
import { deliveryLabel, type Waits } from './useTeammateWaits';
import { graphDrawerButtonStyle, graphDrawerSectionStyle } from '../../components/graph/graphVisualTokens';

type Chat = { queue: QueueView | null; refresh: () => Promise<void>; messages: HermesChatMessage[] };

function shortTime(seconds?: number) {
  return seconds ? new Date(seconds * 1000).toLocaleString(undefined, {
    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
  }) : '';
}

export default function CardQueueInspector({ profile, name, main, runtime, waits }: {
  profile: string; name: string; main?: Chat; runtime?: HermesRuntimeSnapshot; waits?: Waits;
}) {
  const [attached, setAttached] = useState<QueueView | null>(null);
  const [lastReply, setLastReply] = useState<HermesChatMessage>();
  const [review, setReview] = useState('');
  const [acting, setActing] = useState(false);
  const [note, setNote] = useState('');
  const [loading, setLoading] = useState(!main);
  const [stale, setStale] = useState(false);
  const [revision, setRevision] = useState(0);
  const submitting = useRef(false);
  const queue = main ? main.queue : attached;
  const unavailable = stale || runtime?.stale || loading;
  const latest = main ? main.messages.filter(m => m.role === 'assistant' && m.status === 'complete' && !m.notice).at(-1) : lastReply;
  useEffect(() => {
    if (main) return;
    let current = true;
    let dispose: (() => void) | undefined;
    setLoading(true);
    void hermesGateway(profile).then(async client => {
      if (!current) return;
      // Inspect only an existing canonical Bot Chat. Never create a conversation to check it.
      const opened = await openBotChat(client, profile, false, false, () => current);
      if (!opened) {
        if (current) { setAttached(null); setStale(false); setLastReply(undefined); }
        return;
      }
      const session = opened.session_id;
      const detach = () => {
        if (opened.subscription_id && client.connectionState === 'open') {
          void client.request('session.detach', { session_id: session, subscription_id: opened.subscription_id }).catch(() => undefined);
        }
      };
      if (!current) { detach(); return; }
      const snapshot = queueView(session, opened);
      setAttached(snapshot);
      setStale(!snapshot);
      setLastReply(historyMessages(opened.messages, name).filter(m => m.role === 'assistant' && m.status === 'complete').at(-1));
      const info = client.on('session.info', event => {
        if (event.session_id !== session) return;
        const view = queueView(session, event.payload);
        if (current && view) { setAttached(view); setStale(false); }
      });
      const ended = client.on('message.complete', event => {
        if (!current || event.session_id !== session || event.payload?.status !== 'complete') return;
        setRevision(old => old + 1);
      });
      let reconnecting = false;
      const connection = client.onState(state => {
        if (state === 'closed' || state === 'error') { reconnecting = true; setStale(true); }
        if (state === 'open' && reconnecting && current) setRevision(old => old + 1);
      });
      dispose = () => { info(); ended(); connection(); detach(); };
    }).catch(() => { if (current) setStale(true); }).finally(() => { if (current) setLoading(false); });
    return () => { current = false; dispose?.(); };
  }, [profile, name, Boolean(main), revision]);

  const refresh = async () => {
    if (main) {
      setLoading(true);
      try { await main.refresh(); setStale(false); }
      catch { setStale(true); }
      finally { setLoading(false); }
    } else setRevision(old => old + 1);
  };
  const act = async (row?: QueueView['pending'][number]) => {
    if (!queue || unavailable || submitting.current) return;
    submitting.current = true;
    setActing(true);
    setReview('');
    setNote('');
    try {
      const client = await hermesGateway(profile);
      if (row) {
        const result = await actOnPrompt(client, queue, row);
        if (result.admission_id !== row.admission_id || result.ref.session_id !== queue.session_id) {
          throw new Error('Unconfirmed receipt');
        }
        setNote(result.status !== 'terminal' ? 'Request received. Checking the result…'
          : result.outcome === 'interrupted' ? 'Marked interrupted. The original was not resent.'
          : result.outcome === 'completed' ? 'Hermes recovered a completed turn.' : 'Request closed.');
      } else if (queue.queue_held) {
        await client.request('prompt.resume_queue', { session_id: queue.session_id });
        setNote('Queue released.');
      }
      await refresh();
    } catch {
      setNote('Could not confirm the change. Check the queue before trying again.');
      setStale(true);
    } finally { submitting.current = false; setActing(false); }
  };
  const button = graphDrawerButtonStyle({ fontSize: 12, padding: '6px 9px' });
  const blocked = queue?.pending.some(row => row.status === 'unknown');
  const status = loading ? 'Checking queue…' : unavailable ? 'Connection lost · last known state'
    : queueSummary(queue) || (queue?.running ? 'Running' : queue ? 'No waiting messages' : 'No attached conversation');
  return <section aria-label={name + ' queue'} style={{ display:'grid', gap:12, fontSize:13, lineHeight:1.5 }}>
    <div style={{ display:'flex', justifyContent:'space-between', alignItems:'center', gap:8 }}>
      <strong role="status">{status}</strong>
      <button type="button" disabled={acting || loading} style={button} onClick={() => void refresh()}>Refresh</button>
    </div>
    {note && <div role="status">{note}</div>}
    {queue?.pending.map((row, index) => {
      const lost = row.status === 'unknown';
      const canAct = !row.automation && row.display_kind !== 'hidden' && !row.steering && !row.detached_hold
        && (lost ? Number.isSafeInteger(row.execution_generation) : row.status === 'queued');
      return <div key={row.admission_id} style={graphDrawerSectionStyle({padding:12,display:'grid',gap:7,overflowWrap:'anywhere'})}>
        <strong>{index+1} · {lost ? 'Interrupted · outcome unknown' : row.detached_hold ? 'Checking detached worker'
          : row.status === 'queued' ? 'Queued' : row.steering ? 'Steering' : 'Started'}</strong>
        <div>{row.automation || row.display_kind === 'hidden' ? 'Background activity' : row.text?.slice(0,240) || 'Message'}</div>
        {canAct && (review === row.admission_id ? <>
          <span>{lost ? 'Check for side effects first. Close this attempt and let waiting messages proceed without resending it?'
            : 'Cancel this message? If it has just started, Hermes will interrupt it.'}</span>
          <div><button type="button" style={button} disabled={acting || unavailable} onClick={() => void act(row)}>
            {lost ? 'Continue without replay' : 'Confirm cancellation'}</button>{' '}
            <button type="button" style={button} onClick={() => setReview('')}>Back</button></div>
        </> : <button type="button" style={button} disabled={acting || unavailable}
          onClick={() => setReview(row.admission_id)}>{lost ? 'Review interrupted turn' : 'Cancel message'}</button>)}
      </div>;
    })}
    {queue?.queue_held && !blocked && <button type="button" style={button} disabled={acting || unavailable}
      onClick={() => void act()}>Resume waiting messages</button>}
    {waits && (waits.rows.length > 0 || waits.stale) && <div style={graphDrawerSectionStyle({padding:12})}>
      <strong>Teammates {waits.stale ? '· last known state' : ''}</strong>
      {waits.rows.map(row => <div key={row.delivery_id} style={{marginTop:8}}>
        {name} → {row.title} · {deliveryLabel(row)}
        <div style={{opacity:.75}}>Updated {shortTime(row.since)}</div>
      </div>)}
    </div>}
    {runtime?.activeSubagentCount != null && runtime.activeSubagentCount > 0 && <div>Active delegated workers · {runtime.activeSubagentCount}</div>}
    {latest && <div style={graphDrawerSectionStyle({padding:12,overflowWrap:'anywhere'})}>
      <strong>Last visible answer {shortTime(latest.timestamp)}</strong>
      <div>{latest.text.slice(0,300)}{latest.text.length > 300 ? '…' : ''}</div>
    </div>}
  </section>;
}
