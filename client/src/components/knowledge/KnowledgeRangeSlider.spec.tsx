// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies one tick per message and independent range handles using acquisition metadata.
 */

import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import KnowledgeRangeSlider from './KnowledgeRangeSlider';
import { buildKnowledgeRange, graphEvidenceWasAvailable, knowledgePresentation } from './knowledgeRange';
import type { GraphProjectionV1 } from './knowledgeGraphProjection';
import { graphMessageMetadata } from '../../features/hermes/graphMessageMetadata';

const early = Date.parse('2026-11-20T12:00:00Z');
const late = Date.parse('2026-11-21T12:00:00Z');
afterEach(cleanup);
const projection: GraphProjectionV1 = { schemaVersion: 'graph.projection.v1', projectId: 'project', nodes: [
  { id: 'a', label: 'Old entity', properties: { supportingRecords: [
    { id: 'think1', authority: 'thinkgraph', acquiredAt: early - 1000 },
    { id: 'think2', authority: 'thinkgraph', acquiredAt: late, source: { sessionId: 'session', userHash: 'u', replyHash: 'r' } },
    { id: 'think2', authority: 'thinkgraph', acquiredAt: late, source: { sessionId: 'session', userHash: 'u', replyHash: 'r' } },
  ] } },
  { id: 'b', label: 'Later entity', properties: { supportingRecords: [{ id: 'know1', authority: 'knowgraph', acquiredAt: late }] } },
  { id: 'c', label: 'Unstamped entity', properties: { supportingRecordIds: ['legacy'] } },
], edges: [{ id: 'ab', source: 'a', target: 'b', predicate: 'RELATED_TO', properties: { acquiredAt: late } }] };

function model() {
  return buildKnowledgeRange(projection, { sessionId: 'session', pairs: [{ userHash: 'u', replyHash: 'r', messageId: 'reply' }],
    messages: [{ id: 'prompt', time: early, evidenceIds: [] }, { id: 'reply', time: late, evidenceIds: ['know1'] }] });
}

it('gives one combined tick to a message linked exactly to both kinds of evidence', () => {
  const range = model();
  expect(range.ticks.map(tick => [tick.id, tick.thinks, tick.knows])).toEqual([['prompt', 0, 0], ['reply', 1, 1]]);
  expect(range.unlinked).toEqual({ thinks: 2, knows: 0 });
  function Harness() {
    const [[start, end], setRange] = useState([0, 2]);
    return <KnowledgeRangeSlider ticks={range.ticks} start={start} end={end} onChange={(a, b) => setRange([a, b])} unlinked={range.unlinked} />;
  }
  const { container } = render(<Harness />);
  expect(container.querySelectorAll('.knowledge-range-ticks i')).toHaveLength(2);
  expect(container.querySelectorAll('[data-activity="both"]')).toHaveLength(1);
  const start = screen.getByRole('slider', { name: 'Knowledge range start' }) as HTMLInputElement;
  const end = screen.getByRole('slider', { name: 'Knowledge range end' }) as HTMLInputElement;
  fireEvent.change(start, { target: { value: '1' } });
  expect(start.value).toBe('1'); expect(end.value).toBe('2');
  fireEvent.change(end, { target: { value: '1' } });
  expect(end.value).toBe('1');
});

it('dims older entities, hides future additions, and restores the full graph at the full range', () => {
  const range = model();
  const history = knowledgePresentation(range, { start: early, end: early });
  expect(history.nodeOpacity.get('a')).toBe(0.24);
  expect(history.nodeOpacity.get('b')).toBe(0);
  expect(history.linkOpacity.get('ab')).toBe(0);
  expect(range.entities[0].events).toContain(early - 1000);
  expect(range.entities[0].supports).toHaveLength(2);
  expect(range.entities[2].supports).toEqual([expect.objectContaining({ id: 'legacy', acquiredAt: null })]);
  const additions = knowledgePresentation(range, { start: late, end: late });
  expect(additions.nodeOpacity.get('a')).toBe(1);
  expect(additions.linkOpacity.get('ab')).toBe(1);
  const full = knowledgePresentation(range, { start: -Infinity, end: Infinity });
  expect(full.nodeOpacity).toEqual(new Map([['a', 1], ['b', 1], ['c', 1]]));
  expect(full.linkOpacity).toEqual(new Map([['ab', 1]]));
  expect(graphEvidenceWasAvailable({ ingestedAt: late, validFrom: early - 10000 }, early)).toBe(false);
});

it('forwards message IDs and timestamps while retaining the bodies in the chat owner', async () => {
  const timeline = await graphMessageMetadata([
    { rowId: 6, timestamp: early / 1000, role: 'user', status: 'complete', text: 'Retained prompt' },
    { rowId: 7, timestamp: late / 1000, role: 'assistant', speaker: 'Main', status: 'complete', text: 'Retained reply' },
  ], 'session', 'Main');
  expect(timeline.messages.map(({ id, time }) => [id, time])).toEqual([['session:6', early], ['session:7', late]]);
  expect(JSON.stringify(timeline)).not.toContain('Retained');
});

it('aggregates large visual histories without reducing handle precision', () => {
  const ticks = Array.from({ length: 720 }, (_, index) => ({ id: String(index), time: early + index * 1000,
    thinks: index === 719 ? 1 : 0, knows: 0 }));
  const { container } = render(<KnowledgeRangeSlider ticks={ticks} start={2} end={714}
    onChange={() => {}} unlinked={{ thinks: 0, knows: 0 }} />);
  expect(container.querySelectorAll('.knowledge-range-ticks i')).toHaveLength(180);
  expect(screen.getByRole('slider', { name: 'Knowledge range end' }).getAttribute('max')).toBe('720');
  expect((screen.getByRole('slider', { name: 'Knowledge range end' }) as HTMLInputElement).value).toBe('714');
});
