// Entity: Saved Cards
// Relationship: Tests native admission identity, interrupted-turn recovery, cancellation and separation from agent messages.
import { describe, expect, it, vi } from 'vitest';
import { actOnPrompt, queueSummary, queueView } from './sessionQueue';
import { visibleDeliveries } from './useTeammateWaits';

const lost = { admission_id: 'old', ref: { profile_id:'profile', session_id:'session' }, execution_generation:7,
  status:'unknown' as const, sequence:11, outcome:null, input_id:'input', text:'Question', authority_epoch:2 };
const queued = { ...lost, admission_id:'next', status:'queued' as const, execution_generation:null, sequence:12 };
const snapshot = {execution_generation:7, running:false, queue_held:false, pending:[lost,queued]};
const view = queueView('session', snapshot)!;
describe('Native queue', () => {
  it('rejects foreign snapshots and describes a paused predecessor ahead of waiting work', () => {
    expect(queueView('other',snapshot)).toBeNull();
    expect(queueSummary(view)).toBe('Interrupted turn needs review · 1 queued');
    expect(queueSummary({...view,pending:[queued],queue_held:true})).toBe('Queue paused · 1 queued');
  });
  it('checks the exact receipt before releasing only the lost attempt',async () => {
    const request=vi.fn().mockResolvedValueOnce(lost).mockResolvedValueOnce({...lost,status:'terminal'});
    await actOnPrompt({request} as never,view,lost);
    expect(request.mock.calls).toEqual([
      ['prompt.receipt',{session_id:'session',admission_id:'old'}],
      ['prompt.resolve_unknown',{session_id:'session',admission_id:'old',execution_generation:7}],
    ]);
  });
  it.each([{execution_generation:8},{status:'started'},{authority_epoch:3},{admission_id:'other'},{ref:{profile_id:'wrong',session_id:'session'}}])(
    'refuses a changed admission %o',async (change) => {
      const request=vi.fn().mockResolvedValue({...lost,...change});
      await expect(actOnPrompt({request} as never,view,lost)).rejects.toThrow();
      expect(request).toHaveBeenCalledOnce();
    });
  it('does not let a queue row stand in for a background task or an unrelated operator choice',async () => {
    const request=vi.fn();
    for(const row of [{...lost,automation:true},{...lost,display_kind:'hidden' as const}]) {
      await expect(actOnPrompt({request} as never,{...view,pending:[row]},row)).rejects.toThrow();
    }
    expect(request).not.toHaveBeenCalled();
  });
  it('withdraws the exact queued item and never re-submits',async () => {
    const request=vi.fn().mockResolvedValue(queued);
    await actOnPrompt({request} as never,view,queued);
    expect(request.mock.calls.map(([op])=>op)).toEqual(['prompt.receipt','prompt.cancel']);
  });
  it('filters native delivery information to the actual sender and enabled targets', () => {
    const sender={id:'a',profile:'a',targets:[{cardId:'b',profile:'b',title:'Research'}]};
    const row={delivery_id:'d',target:'b',target_handle:'b',state:'working' as const,since:5,preview:'private task'};
    expect(visibleDeliveries(sender,{sender:'a',deliveries:[row,{...row,target:'c'}]})).toEqual([
      expect.objectContaining({title:'Research',state:'working'})]);
    expect(visibleDeliveries(sender,{sender:'a',deliveries:[row]})[0]).not.toHaveProperty('preview');
    expect(()=>visibleDeliveries(sender,{sender:'c',deliveries:[row]})).toThrow();
  });
});
