// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies depth-view presentation updates reuse the renderer and the canonical scene.
 */

import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import KnowledgeGraphDepthView from './KnowledgeGraphDepthView';
import { createKnowledgeGraphWebGL } from './knowledgeGraphWebGL';

vi.mock('./knowledgeGraphWebGL', () => ({ createKnowledgeGraphWebGL: vi.fn(() => ({
  setScene: vi.fn(), setActivityHomes: vi.fn(), setActive: vi.fn(), setKnowledgePresentation: vi.fn(), updateFocus: vi.fn(), destroy: vi.fn(),
  orient: vi.fn(), zoom: vi.fn(), fit: vi.fn(),
})) }));

const props = { scene: { nodes: [], links: [] }, active: true, selectedId: null, selectedEdgeId: null, labels: true,
  presentation: { nodeOpacity: new Map<string, number>(), linkOpacity: new Map<string, number>() },
  onNode: () => {}, onEdge: () => {}, onClear: () => {} };

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it('applies the range as presentation and keeps the renderer across view switches', () => {
  const { rerender } = render(<KnowledgeGraphDepthView {...props} />);
  const view = vi.mocked(createKnowledgeGraphWebGL).mock.results[0].value;
  const appearance = { ...props.presentation, nodeOpacity: new Map([['edge-endpoint', 0.24]]) };
  rerender(<KnowledgeGraphDepthView {...props} active={false} presentation={appearance} />);
  const homes = [{ id: 'worker', label: 'Worker', anchor: { x: 60, y: 8, radius: 7 } }];
  rerender(<KnowledgeGraphDepthView {...props} presentation={appearance} activityHomes={homes} />);
  expect(createKnowledgeGraphWebGL).toHaveBeenCalledTimes(1);
  expect(view.setScene).toHaveBeenCalledTimes(1);
  expect(view.setActivityHomes).toHaveBeenLastCalledWith(homes);
  expect(view.fit).not.toHaveBeenCalled();
  expect(view.setKnowledgePresentation).toHaveBeenLastCalledWith(appearance);
});

it('reports WebGL initialization failure', () => {
  vi.mocked(createKnowledgeGraphWebGL).mockImplementationOnce(() => { throw new Error('WebGL unavailable'); });
  render(<KnowledgeGraphDepthView {...props} />);
  expect(screen.getByRole('alert').textContent).toContain('Use 2D to continue');
});

it('balances Top and Side with both zoom actions and Fit on one compass beside the range', () => {
  render(<KnowledgeGraphDepthView {...props} range={<input type="range" aria-label="Knowledge range start" />} />);
  const renderer = vi.mocked(createKnowledgeGraphWebGL).mock.results[0].value;
  const compass = screen.getByRole('group', { name: 'Graph navigation controls' });
  expect(compass.querySelector('svg')).toBeNull();
  expect(screen.getByRole('slider', { name: 'Knowledge range start' })).toBeTruthy();
  fireEvent.click(within(compass).getByRole('button', { name: 'Top' }));
  expect(within(compass).queryByRole('button', { name: 'Front' })).toBeNull();
  expect(within(compass).getAllByRole('button').map(button => button.dataset.position))
    .toEqual(['north', 'west', 'center', 'east', 'south']);
  fireEvent.click(within(compass).getByRole('button', { name: 'Side' }));
  fireEvent.click(within(compass).getByRole('button', { name: 'Zoom in' }));
  fireEvent.click(within(compass).getByRole('button', { name: 'Fit view' }));
  expect(renderer.orient).toHaveBeenNthCalledWith(1, 'top');
  expect(renderer.orient).toHaveBeenNthCalledWith(2, 'side');
  fireEvent.click(within(compass).getByRole('button', { name: 'Zoom out' }));
  expect(renderer.zoom).toHaveBeenLastCalledWith(1.18);
  expect(renderer.zoom).toHaveBeenCalledWith(1 / 1.18);
  expect(renderer.fit).toHaveBeenCalledOnce();
  expect(renderer.setScene).toHaveBeenCalledOnce();
});
