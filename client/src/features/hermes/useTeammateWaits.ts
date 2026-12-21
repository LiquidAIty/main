// Entity: Agent Messaging
// Relationship: Shares the native outgoing delivery view across the mounted Project's authorized senders and their visible teammates.

import { useEffect, useState } from 'react';
import type { BotDeliveryListResult, BotDeliveryRow } from '../../../../HermesLatest/apps/shared/src/gateway-contract.generated';
import { hermesProfileClient } from './hermesHost';

export type Sender = { id: string; profile: string; targets: { cardId: string; profile: string; title: string }[] };
export type TeammateWait = Omit<BotDeliveryRow, 'preview' | 'error'> & { cardId: string; title: string };
export type Waits = { rows: TeammateWait[]; stale: boolean };

export function visibleDeliveries(sender: Sender, response: BotDeliveryListResult): TeammateWait[] {
  if (sender.profile !== response.sender || !Array.isArray(response.deliveries)) throw new Error('Unexpected delivery owner');
  return response.deliveries.flatMap(row => {
    const target = sender.targets.find(item => item.profile === row.target);
    if (!target || !row.delivery_id) return [];
    return [{ cardId: target.cardId, title: target.title, target: row.target, target_handle: row.target_handle,
      delivery_id: row.delivery_id, state: row.state, since: row.since, waiting_on: row.waiting_on, reason: row.reason }];
  });
}

export function deliveryLabel(row: TeammateWait) {
  switch (row.state) {
    case 'failed': return row.reason === 'unknown_outcome' ? 'Outcome unknown · review before retrying' : 'Delivery failed';
    case 'working': return 'Working';
    case 'waiting_on_you': return row.waiting_on === 'approval' ? 'Needs approval' : 'Needs an answer';
    case 'claimed': return 'Received · awaiting confirmation';
    case 'queued': return 'Queued';
    default: return 'Status unavailable';
  }
}

// A single coalescing refresh for the workspace. No idle scan loop. A settled row
// disappearing from this list never constitutes a successful final answer.
export default function useTeammateWaits(senders: Sender[]) {
  const key = JSON.stringify(senders);
  const [view, setView] = useState<{key: string; data: Record<string, Waits>}>({ key, data: {} });
  useEffect(() => {
    const owners: Sender[] = JSON.parse(key);
    const dirty = new Set<Sender>();
    const clients = new Map<string, ReturnType<typeof hermesProfileClient>>();
    const listeners: (() => void)[] = [];
    let timer: ReturnType<typeof setTimeout> | undefined;
    let busy = false;
    let disposed = false;
    let failures = 0;
    const update = (id: string, rows?: TeammateWait[]) => {
      if (disposed) return;
      setView(old => {
        const data = old.key === key ? old.data : {};
        return {key, data: {...data, [id]: {rows: rows ?? data[id]?.rows ?? [], stale: rows === undefined}}};
      });
    };
    const schedule = (owner: Sender, delay = 240) => {
      if (disposed) return;
      dirty.add(owner);
      if (busy) return;
      if (timer) clearTimeout(timer);
      timer = setTimeout(refresh, delay);
    };
    const refresh = async () => {
      if (disposed) return;
      busy = true;
      const batch = [...dirty];
      dirty.clear();
      let failed = false;
      for (const owner of batch) {
        if (disposed) return;
        const client = clients.get(owner.id);
        if (!client) continue;
        if (client.connectionState !== 'open') { update(owner.id); continue; }
        try {
          const result = await client.request<BotDeliveryListResult>('bot_delivery.list', { profile: owner.profile }, 12_000);
          if (disposed) return;
          if (client.connectionState !== 'open') { update(owner.id); continue; }
          const rows = visibleDeliveries(owner, result);
          update(owner.id, rows);
          if (rows.some(row => row.state !== 'failed')) dirty.add(owner);
        } catch {
          update(owner.id);
          failed = true;
          if (failures < 3) dirty.add(owner);
        }
      }
      busy = false;
      failures = failed ? failures + 1 : 0;
      if (!disposed && dirty.size) timer = setTimeout(refresh, Math.min(30_000, 6000 * 2 ** failures));
    };
    for (const owner of owners) {
      let client: ReturnType<typeof hermesProfileClient>;
      try { client = hermesProfileClient(owner.profile); } catch { update(owner.id); continue; }
      clients.set(owner.id, client);
      listeners.push(client.onState(state => {
        if (state === 'open') schedule(owner);
        if (state === 'error' || state === 'closed') update(owner.id);
      }));
      listeners.push(client.on('tool.complete', event => {
        if (event.payload?.name === 'message_agent') schedule(owner);
      }));
      listeners.push(client.on('message.complete', () => schedule(owner)));
    }
    return () => {
      disposed = true;
      if (timer) clearTimeout(timer);
      listeners.forEach(remove => remove());
    };
  }, [key]);
  return view.key === key ? view.data : {};
}
