// @vitest-environment jsdom
// Entity: Project Knowledge Graph
// Relationship: Verifies opt-in Code loading and forwards exact visual edge selection to the shared 2D renderer.

import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { JoinedKnowledgeGraphSurface } from './KnowledgeAuthorityGraphSurface';
import { emptyCodeGraphProjection } from './codeGraphProjection';
import type { GraphProjectionV1 } from './knowledgeGraphProjection';

vi.mock('../../vendor/engraphis/vendor/d3.min.js', () => ({}));
vi.mock('../../vendor/engraphis/vendor/force-graph.min.js', () => ({}));
vi.mock('../../vendor/engraphis/engraphis-graph.js', () => ({}));

const thinkgraph: GraphProjectionV1 = { schemaVersion: 'thinkgraph.engraphis.v1', authority: 'engraphis',
  projectId: 'project', nodes: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }],
  edges: [{ id: 'edge', source: 'a', target: 'b', predicate: 'SUPPORTS' }] };
const knowgraph: GraphProjectionV1 = { schemaVersion: 'knowgraph.projection.v1', authority: 'knowgraph',
  projectId: 'project', nodes: [], edges: [] };
const codeGraph = { projection: emptyCodeGraphProjection('project'), status: 'idle' as const,
  error: null, warning: null, freshness: 'unverified' };

function mountGraph() {
  const renderer = {
    setCollapse: vi.fn(), setPreset: vi.fn(() => ({})), setSettings: vi.fn(), setStyle: vi.fn(),
    setThemeColors: vi.fn(), setData: vi.fn(), setHighlight: vi.fn(), setKnowledgePresentation: vi.fn(),
    nodeWeights: vi.fn(() => ({})), resume: vi.fn(), destroy: vi.fn(),
  };
  const create = vi.fn((_host, _options: Parameters<typeof window.EngraphisGraph.create>[1]) => renderer);
  vi.stubGlobal('EngraphisGraph', { create });
  return { renderer, create };
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('makes Code opt-in and never enables it after a failed projection load', async () => {
  mountGraph();
  const open = vi.fn<() => Promise<GraphProjectionV1 | null>>()
    .mockResolvedValueOnce(null).mockResolvedValueOnce(codeGraph.projection);
  const configure = vi.fn(async () => {});
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} codeGraph={codeGraph}
    onOpenCodeGraph={open} onConfigureCodeCategories={configure} />);
  fireEvent.click(screen.getByRole('button', { name: 'Open graph settings' }));
  const toggle = screen.getByRole('switch', { name: 'Code layer' });
  expect(toggle.getAttribute('aria-checked')).toBe('false');
  expect(toggle.textContent).toContain('Not loaded');
  await act(async () => { fireEvent.click(toggle); });
  expect(open).toHaveBeenCalledTimes(1);
  expect(configure).not.toHaveBeenCalled();
  fireEvent.click(toggle);
  await waitFor(() => expect(configure).toHaveBeenCalledWith({ visible: true }));
});

it('hands 2D selection the exact displayed edge and clears it on background click', () => {
  const { create, renderer } = mountGraph();
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} />);
  const [, events] = create.mock.calls[0];
  expect(screen.getByRole('region', { name: '2D graph viewport' }).tabIndex).toBe(0);
  act(() => events.onLinkClick({ id: 'thinkgraph:edge' }));
  expect(renderer.setHighlight).toHaveBeenLastCalledWith(null, 'thinkgraph:edge');
  expect(screen.getByTestId('thinkgraph-edge-inspector').getAttribute('data-provider-id')).toBe('edge');
  expect(screen.getByRole('complementary', { name: 'Graph Inspector' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Graph settings' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Close drawer' }));
  expect(screen.getByRole('button', { name: 'Graph Inspector' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Open graph settings' })).toBeNull();
  act(() => events.onNodeClick({ id: 'thinkgraph:a' }));
  expect(screen.getByRole('complementary', { name: 'A' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Graph settings' })).toBeNull();
  act(() => events.onBackgroundClick());
  expect(renderer.setHighlight).toHaveBeenLastCalledWith(null, null);
  fireEvent.click(screen.getByRole('button', { name: 'Open graph settings' }));
  expect(screen.getByRole('combobox', { name: 'Layout' })).toBeTruthy();
});
