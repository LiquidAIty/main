// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies depth-view presentation updates reuse the renderer and the canonical scene.
 */

import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import KnowledgeGraphDepthView from './KnowledgeGraphDepthView';
import { createKnowledgeGraphWebGL } from './knowledgeGraphWebGL';

vi.mock('./knowledgeGraphWebGL', () => ({ createKnowledgeGraphWebGL: vi.fn(() => ({
  setScene: vi.fn(), orient: vi.fn(), zoom: vi.fn(), fit: vi.fn(),
  setKnowledgePresentation: vi.fn(), updateFocus: vi.fn(), destroy: vi.fn(),
})) }));

const props = { scene: { nodes: [], links: [] }, selectedId: null, selectedEdgeId: null, labels: true,
  presentation: { nodeOpacity: new Map<string, number>(), linkOpacity: new Map<string, number>() },
  onSelectNode: () => {}, onNode: () => {}, onEdge: () => {}, onClear: () => {} };

it('applies the range as presentation and keeps the renderer across camera shortcuts', () => {
  const { rerender } = render(<KnowledgeGraphDepthView {...props} />);
  const view = vi.mocked(createKnowledgeGraphWebGL).mock.results[0].value;
  const appearance = { ...props.presentation, nodeOpacity: new Map([['edge-endpoint', 0.24]]) };
  const side = screen.getByRole('button', { name: 'Side' });
  const top = screen.getByRole('button', { name: 'Top' });
  expect([top.textContent, side.textContent]).toEqual(['T', 'S']);
  const compass = screen.getByRole('group', { name: 'Graph navigation controls' });
  expect([...compass.querySelectorAll('button')].map(button => button.dataset.position))
    .toEqual(['north', 'west', 'center', 'east', 'south']);
  fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
  fireEvent.click(screen.getByRole('button', { name: 'Zoom out' }));
  fireEvent.click(screen.getByRole('button', { name: 'Fit view' }));
  expect(view.zoom.mock.calls).toEqual([[1 / 1.18], [1.18]]);
  expect(view.fit).toHaveBeenCalledTimes(1);
  fireEvent.click(side);
  fireEvent.click(top);
  expect(view.orient.mock.calls).toEqual([['side'], ['top']]);
  rerender(<KnowledgeGraphDepthView {...props} presentation={appearance} />);
  rerender(<KnowledgeGraphDepthView {...props} presentation={appearance} />);
  expect(createKnowledgeGraphWebGL).toHaveBeenCalledTimes(1);
  expect(view.setScene).toHaveBeenCalledTimes(1);
  expect(view.setKnowledgePresentation).toHaveBeenLastCalledWith(appearance);
});

it('reports WebGL initialization failure', () => {
  vi.mocked(createKnowledgeGraphWebGL).mockImplementationOnce(() => { throw new Error('WebGL unavailable'); });
  render(<KnowledgeGraphDepthView {...props} />);
  expect(screen.getByRole('alert').textContent).toContain('needs WebGL');
});
