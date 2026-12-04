// @vitest-environment jsdom
/**
 * Entity: Worker Records
 * Relationship: Checks Inspector continuation and exact original version reads under the selected Project.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { WorkerRecordInspector } from './WorkerRecordInspector';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('opens the chosen older version and follows the exact producing input', async () => {
  const subject = { authority: 'thinkgraph' as const, id: 'entity' };
  const seen: URLSearchParams[] = [];
  vi.stubGlobal('fetch', async (value: string) => {
    const params = new URL(value, 'https://example.test').searchParams;
    seen.push(params);
    if (params.get('view') === 'originals') {
      const first = params.get('offset') === '0';
      return Response.json({ projectId: 'p', subject, nextOffset: first ? 1 : null, records: [{
        recordId: 'r', ownerCardId: 'research', version: first ? 2 : 1, title: 'Water balance',
        recordedAt: '2025-03-01', subjects: [subject],
      }] });
    }
    const id = params.get('recordId');
    return Response.json({ projectId: 'p', cardId: params.get('cardId'), record: {
      record_id: id, card_id: params.get('cardId'), version: Number(params.get('version')),
      payload: { title: id === 'r' ? 'Original analysis' : 'Original measurement' }, updated_at: '2025-03-01',
      source_execution: { sessionId: 's', turnId: 't' }, ...(id === 'r' ? { source_card_id: 'measurement', source_record_id: 'm', source_version: 4 } : {}),
    } });
  });
  render(<WorkerRecordInspector projectId="p" subject={subject} through={null} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Older worker records' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Water balance · v1' }));
  await screen.findByRole('heading', { name: 'Original analysis' });
  fireEvent.click(screen.getByRole('button', { name: 'Open input version 4' }));
  await screen.findByRole('heading', { name: 'Original measurement' });
  expect(seen.filter(p => p.get('view') === 'record').map(p =>
    [p.get('projectId'), p.get('cardId'), p.get('recordId'), p.get('version')])).toEqual([
    ['p', 'research', 'r', '1'], ['p', 'measurement', 'm', '4'],
  ]);
});
