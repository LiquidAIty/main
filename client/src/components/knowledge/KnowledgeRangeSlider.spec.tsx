// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: Checks acquisition ticks, independent range handles and the depth distribution of distinct and simultaneous signals.
 */

import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import KnowledgeRangeSlider from './KnowledgeRangeSlider';
import { buildGalaxyKnowledgeRange, buildKnowledgeRange, galaxyBuoyancy, galaxyDepthOpacity, galaxyDepthPresentation, galaxyRangePresentation, graphEvidenceWasAvailable, knowledgePresentation, workingKnowledgePresentation } from './knowledgeRange';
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
  expect([...container.querySelectorAll<HTMLElement>('.knowledge-range-ticks i')].map(mark => mark.style.top)).toEqual(['100%', '50%']);
  const start = screen.getByRole('slider', { name: 'Knowledge range start' }) as HTMLInputElement;
  const end = screen.getByRole('slider', { name: 'Knowledge range end' }) as HTMLInputElement;
  expect(start.getAttribute('aria-orientation')).toBe('vertical');
  expect(end.getAttribute('aria-orientation')).toBe('vertical');
  fireEvent.change(start, { target: { value: '1' } });
  expect(start.value).toBe('1'); expect(end.value).toBe('2');
  fireEvent.change(end, { target: { value: '1' } });
  expect(end.value).toBe('1');
  expect(container.querySelector<HTMLElement>('.knowledge-range-band')?.style.top).toBe('50%');
});

it('uses the latest genuine signal for chronological depth without letting importance override age', () => {
  const day = 86_400_000;
  const ancient = late - 90 * day;
  const old = { id: 'old', label: 'Old', visual_jev_weight: 0.99, properties: { supportingRecords: [
    { id: 'old', authority: 'thinkgraph', acquiredAt: ancient },
  ] } };
  const current = { id: 'current', label: 'Current', properties: { supportingRecords: [
    { id: 'new', authority: 'knowgraph', acquiredAt: late },
  ] } };
  const depth = galaxyBuoyancy([old, current], new Set(), late);
  expect(depth.get(old.id)?.z).toBeLessThan(-70);
  expect(depth.get(current.id)?.z).toBe(0);
  const refreshed = galaxyBuoyancy([{ ...old, updatedAt: new Date(late).toISOString() }, current], new Set(), late);
  expect(refreshed.get(old.id)?.z).toBe(0);
  const ingested = galaxyBuoyancy([{ ...old, ingestedAt: new Date(late).toISOString() }, current], new Set(), late);
  expect(ingested.get(old.id)?.z).toBe(0);
  const mentioned = galaxyBuoyancy([{ ...old, lastMentionedAt: new Date(late).toISOString() }, current], new Set(), late);
  expect(mentioned.get(old.id)?.z).toBe(0);
  const future = galaxyBuoyancy([{ ...old, updatedAt: new Date(late + day).toISOString() }, current], new Set(), late);
  expect(future.get(old.id)?.z).toBe(0);
});

it('spreads clustered timestamps below the newest surface and uses joined provider times', () => {
  const older = late - 20 * 86_400_000;
  const clustered = Array.from({length: 60}, (_, index) => ({
    id: String(index), label: String(index), updatedAt: new Date(older + index * 60_000).toISOString(),
  }));
  const nodes = [...clustered, { id: 'new', label: 'New', authority: 'joined',
    properties: { memberSignalTimes: [older, late] } },
    { ...clustered[8], id: 'tie' }, { id: 'missing', label: 'No date' }];
  const placements = galaxyBuoyancy(nodes, new Set(), late + 60_000);
  const z = (id: string) => placements.get(id)!.z;
  expect(z('new')).toBe(0);
  expect(z('tie')).toBe(z('8'));
  expect(z('missing')).toBe(z('0'));
  expect(z('59') - z('0')).toBeGreaterThan(30);
  expect([...placements.values()].every(node => node.z <= 0)).toBe(true);
  expect(galaxyBuoyancy([...nodes].reverse(), new Set(), late + 60_000)).toEqual(placements);
});

it('preserves every eligible Entity and relationship at any depth and keeps the historical cutoff', () => {
  const nodes = Array.from({ length: 400 }, (_, i) => ({ id: String(i), label: String(i) }));
  const range = { nodeOpacity: new Map(nodes.map(n => [n.id, n.id === '0' ? 0 : 1])),
    linkOpacity: new Map([['past', 1], ['future', 0]]) };
  const result = galaxyDepthPresentation(range, galaxyBuoyancy(nodes, new Set(), late), new Set(['1']));
  expect([...result.nodeOpacity.values()].filter(value => value > 0)).toHaveLength(399);
  expect(result.nodeOpacity.get('0')).toBe(0);
  expect(result.linkOpacity).toEqual(range.linkOpacity);
  expect(result.depth?.get('1')).toBe(0);
  expect(result.depth?.get('2')).toBe(-96);
});

it('keeps every historical depth readable without promoting old important knowledge to the top', () => {
  const nodes = [{ id: 'a', label: 'A', visual_jev_weight: 0.8, updatedAt: new Date(early).toISOString() },
    { id: 'b', label: 'B', updatedAt: new Date(late).toISOString() }, { id: 'c', label: 'C' }];
  const range = { nodeOpacity: new Map([['a', 1], ['b', 1], ['c', 1]]), linkOpacity: new Map() };
  const result = galaxyDepthPresentation(range, galaxyBuoyancy(nodes, new Set(), late), null);
  expect(result.depth?.get('a')).toBeLessThan(0);
  expect(result.nodeOpacity.get('a')).toBe(1);
  expect(result.depth?.get('b')).toBe(0);
  expect(result.nodeOpacity.get('b')).toBe(1);
  expect(result.depth?.get('c')).toBe(-96);
  expect(galaxyDepthOpacity(result.depth!.get('c')!)).toBeCloseTo(0.58);
  expect(galaxyDepthOpacity(-20)).toBeGreaterThan(galaxyDepthOpacity(-80));
});

it('builds the acquisition rail without chat or dates inferred from incident relationships', () => {
  const model = buildGalaxyKnowledgeRange({
    ...projection,
    nodes: [{ id: 'dated', label: 'Dated', createdAt: new Date(early).toISOString() }, { id: 'undated', label: 'Undated' }],
    edges: [{ id: 'link', source: 'dated', target: 'undated', predicate: 'RELATED_TO', properties: { acquiredAt: late } }],
  });
  expect(model.ticks.map(({ time }) => time)).toEqual([early]);
  expect(model.chronologyByEntity.has('undated')).toBe(false);
  expect(galaxyRangePresentation(model, { start: early, end: early }).nodeOpacity.get('undated')).toBe(0);
  expect(galaxyRangePresentation(model, { start: -Infinity, end: Infinity }).nodeOpacity.get('undated')).toBe(1);
});

it.each([50, 100, 200, 500])('applies a %i-Entity 2D budget without changing range eligibility', limit => {
  const nodes = Array.from({ length: 510 }, (_, i) => ({ id: String(i), label: String(i),
    visual_jev_weight: i === 506 ? 0.93 : 1 - i / 510 }));
  const graph: GraphProjectionV1 = { schemaVersion: 'graph.projection.v1', projectId: 'project', nodes,
    edges: [{ id: 'real', source: '509', target: '508', predicate: 'RELATES' }] };
  const range = knowledgePresentation(buildKnowledgeRange(graph), { start: -Infinity, end: Infinity });
  const view = workingKnowledgePresentation(graph, range, limit, Infinity, new Set(['507']),
    new Map([['509', 0.8]]), new Set(['506']));
  expect(view.eligible).toBe(510);
  expect(view.visible).toBe(limit + 1);
  expect(view.presentation.nodeOpacity.get('506')).toBe(1);
  expect(view.presentation.nodeOpacity.get('507')).toBe(1);
  expect(view.presentation.nodeOpacity.get('508')).toBe(1);
  expect([...view.presentation.attention.nodes]).toEqual([['509', 0.8]]);
  expect(view.presentation.attention).not.toHaveProperty('links');
  expect(view.presentation.linkOpacity.get('real')).toBe(range.linkOpacity.get('real'));
  expect([...range.nodeOpacity.values()].filter(Boolean)).toHaveLength(510);
});

it('dims older entities, hides future additions, and restores the full graph at the full range', () => {
  const range = model();
  const history = knowledgePresentation(range, { start: early, end: early });
  expect(history.nodeOpacity.get('a')).toBe(0.24);
  expect(history.nodeOpacity.get('b')).toBe(0);
  expect(history.nodeOpacity.get('c')).toBe(0);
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
