// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies one tick per message and independent range handles using acquisition metadata.
 */

import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import KnowledgeRangeSlider from './KnowledgeRangeSlider';
import { buildKnowledgeRange, discloseGalaxy, galaxyBuoyancy, galaxyDepthOpacity, galaxyDepthPresentation, galaxyDisclosure, graphEvidenceWasAvailable, knowledgePresentation } from './knowledgeRange';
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

it('uses recent evidence as a secondary buoyancy signal without pulling important older knowledge below the surface', () => {
  const day = 86_400_000;
  const ancient = late - 90 * day;
  const node = { id: 'entity', label: 'Entity', properties: { supportingRecords: [
    { id: 'old', authority: 'thinkgraph', acquiredAt: ancient },
  ] } };
  const z = (entity: typeof node & { visual_jev_weight?: number; lastMentionedAt?: string }) =>
    galaxyBuoyancy([entity], new Set(), late).get(node.id)!.z;
  expect(z(node)).toBeLessThan(-70);
  expect(z({ ...node, visual_jev_weight: 0.9 })).toBe(0);
  expect(z({ ...node, lastMentionedAt: new Date(late).toISOString() })).toBeGreaterThan(z(node));
  expect(z({ ...node, lastMentionedAt: new Date(late).toISOString() })).toBeLessThan(0);
});

it('reopens dormant Entities and their relevant edges without defeating the time range', () => {
  const nodes = Array.from({ length: 12 }, (_, index) => ({ id: `node-${index}`, label: `Node ${index}`, visual_jev_weight: 0.45 }));
  const buoyancy = galaxyBuoyancy(nodes, new Set(['node-11']), late);
  const disclosure = galaxyDisclosure(buoyancy, 4);
  expect(disclosure.has('node-11')).toBe(false);
  expect(nodes.length - disclosure.size).toBe(4);
  const dormant = [...disclosure].find(([, value]) => value === 0)![0];
  const edge = { id: 'relationship', source: 'node-11', target: dormant, predicate: 'RELATES' };
  const range = { nodeOpacity: new Map(), linkOpacity: new Map() };
  expect(discloseGalaxy(range, [edge], disclosure, null).linkOpacity.get(edge.id)).toBe(0);
  const revealed = discloseGalaxy(range, [edge], disclosure, new Set([dormant, 'node-11']));
  expect(revealed.nodeOpacity.get(dormant)).toBe(1);
  expect(revealed.linkOpacity.get(edge.id)).toBe(1);
  expect(discloseGalaxy({ ...range, nodeOpacity: new Map([[dormant, 0]]) }, [edge], disclosure,
    new Set([dormant])).nodeOpacity.get(dormant)).toBe(0);
  expect(galaxyDisclosure(buoyancy, 12).size).toBe(0);
  expect(buoyancy.get(dormant)?.z).toBe(0);
});

it('exposes a bounded submerged sample in 3D while respecting the acquisition window', () => {
  const nodes = Array.from({ length: 32 }, (_, index) => ({ id: String(index), label: String(index) }));
  const range = { nodeOpacity: new Map([['0', 0]]), linkOpacity: new Map() };
  const buoyancy = galaxyBuoyancy(nodes, new Set(), late);
  const revealed = new Set(['1']);
  const surface = discloseGalaxy(range, [], galaxyDisclosure(buoyancy), revealed);
  const depth = galaxyDepthPresentation(range, surface, [], buoyancy, revealed);
  expect(depth.nodeOpacity.get('0')).toBe(0);
  expect([...depth.nodeOpacity.values()].filter(value => value > 0)).toHaveLength(25);
  expect(depth.depth?.get('1')).toBe(0);
  expect(depth.depth?.get('2')).toBe(-96);
  expect(surface.nodeOpacity.get('1') ?? 1).toBe(1);
});

it('keeps surface knowledge fully visible in 3D and attenuates submerged knowledge', () => {
  const nodes = [{ id: 'a', label: 'A', visual_jev_weight: 0.8 }, { id: 'b', label: 'B', visual_jev_weight: 0.5 }, { id: 'c', label: 'C' }];
  const range = { nodeOpacity: new Map([['a', 1], ['b', 1], ['c', 1]]), linkOpacity: new Map() };
  const surface = { nodeOpacity: new Map([['a', 1], ['b', 0.54], ['c', 0]]), linkOpacity: new Map() };
  const result = galaxyDepthPresentation(range, surface, [], galaxyBuoyancy(nodes, new Set(), late), null);
  expect(result.depth?.get('a')).toBe(0);
  expect(result.nodeOpacity.get('a')).toBe(1);
  expect(result.depth?.get('b')).toBe(0);
  expect(result.nodeOpacity.get('b')).toBe(0.54);
  expect(result.depth?.get('c')).toBe(-96);
  expect(galaxyDepthOpacity(result.depth!.get('c')!)).toBeCloseTo(0.16);
  expect(galaxyDepthOpacity(-20)).toBeGreaterThan(galaxyDepthOpacity(-80));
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
