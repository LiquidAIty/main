// Entity: Saved Cards
// Relationship: Projects the attached Hermes queue and verifies each native prompt receipt immediately before an operator action.
// Entity: Main Chat
// Relationship: Distinguishes unresolved earlier attempts from held, queued and executing human messages.

import type {
  CanonicalPendingAdmission, CanonicalSnapshot, PromptReceiptResult,
} from '../../../../HermesLatest/apps/shared/src/gateway-contract.generated';
import type { hermesGateway } from './hermesHost';

export type QueueView = Pick<CanonicalSnapshot, 'session_id' | 'pending' | 'queue_held' | 'running' | 'execution_generation'>;
type Gateway = Awaited<ReturnType<typeof hermesGateway>>;

export function queueView(session: string, frame: unknown): QueueView | null {
  const data = frame as Partial<CanonicalSnapshot> | undefined;
  if (!session || !data || (data.session_id && data.session_id !== session)
    || !Array.isArray(data.pending) || typeof data.running !== 'boolean'
    || !Number.isSafeInteger(data.execution_generation)) return null;
  if (data.pending.some(r => !r || r.ref?.session_id !== session || !r.admission_id
    || !Number.isSafeInteger(r.sequence) || !['unknown', 'started', 'queued', 'terminal'].includes(r.status))) return null;
  return {
    session_id: session, running: data.running, execution_generation: data.execution_generation!,
    queue_held: data.queue_held === true, pending: data.pending.filter(row => row.status !== 'terminal'),
  };
}

export function queueSummary(view: QueueView | null | undefined) {
  if (!view) return '';
  const count = view.pending.filter(p => p.status === 'queued').length;
  const queued = count ? count + ' queued' : '';
  const blocked = view.pending.some(p => p.status === 'unknown') ? 'Interrupted turn needs review'
    : view.pending.some(p => p.detached_hold) ? 'Checking previous worker'
    : view.queue_held ? 'Queue paused' : '';
  return [blocked, queued].filter(Boolean).join(' · ');
}

export async function actOnPrompt(gateway: Gateway, view: QueueView, row: CanonicalPendingAdmission) {
  const id = row.admission_id;
  if (!view.pending.includes(row) || row.ref.session_id !== view.session_id || !id
    || !['unknown', 'queued'].includes(row.status) || row.automation || row.display_kind === 'hidden'
    || row.steering || row.detached_hold) throw new Error('This item needs a fresh queue check.');
  const params = { session_id: view.session_id, admission_id: id };
  const receipt = await gateway.request<PromptReceiptResult>('prompt.receipt', params);
  if (receipt.admission_id !== id || receipt.ref?.session_id !== view.session_id
    || receipt.ref.profile_id !== row.ref.profile_id || receipt.sequence !== row.sequence
    || receipt.execution_generation !== row.execution_generation || receipt.status !== row.status
    || receipt.authority_epoch !== row.authority_epoch) {
    throw new Error('This turn changed. Check its current state before acting.');
  }
  if (row.status === 'unknown') {
    if (!Number.isSafeInteger(receipt.execution_generation)) throw new Error('Missing execution identity.');
    return gateway.request<PromptReceiptResult>('prompt.resolve_unknown',
      { ...params, execution_generation: receipt.execution_generation });
  }
  // Native cancel also interrupts a queued item if it starts during the request.
  return gateway.request<PromptReceiptResult>('prompt.cancel', params);
}
