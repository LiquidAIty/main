// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies depth-view presentation updates reuse the renderer and the canonical scene.
 */

import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import KnowledgeGraphDepthView from './KnowledgeGraphDepthView';
import { createKnowledgeGraphWebGL } from './knowledgeGraphWebGL';

vi.mock('./knowledgeGraphWebGL', () => ({ createKnowledgeGraphWebGL: vi.fn(() => ({
  setScene: vi.fn(), setActive: vi.fn(), setKnowledgePresentation: vi.fn(), updateFocus: vi.fn(), destroy: vi.fn(),
})) }));

const props = { scene: { nodes: [], links: [] }, active: true, selectedId: null, selectedEdgeId: null, labels: true,
  presentation: { nodeOpacity: new Map<string, number>(), linkOpacity: new Map<string, number>() },
  onNode: () => {}, onEdge: () => {}, onClear: () => {} };

it('applies the range as presentation and keeps the renderer across view switches', () => {
  const { rerender } = render(<KnowledgeGraphDepthView {...props} />);
  const view = vi.mocked(createKnowledgeGraphWebGL).mock.results[0].value;
  const appearance = { ...props.presentation, nodeOpacity: new Map([['edge-endpoint', 0.24]]) };
  rerender(<KnowledgeGraphDepthView {...props} active={false} presentation={appearance} />);
  rerender(<KnowledgeGraphDepthView {...props} presentation={appearance} />);
  expect(createKnowledgeGraphWebGL).toHaveBeenCalledTimes(1);
  expect(view.setScene).toHaveBeenCalledTimes(1);
  expect(view.setKnowledgePresentation).toHaveBeenLastCalledWith(appearance);
});

it('reports WebGL initialization failure', () => {
  vi.mocked(createKnowledgeGraphWebGL).mockImplementationOnce(() => { throw new Error('WebGL unavailable'); });
  render(<KnowledgeGraphDepthView {...props} />);
  expect(screen.getByRole('alert').textContent).toContain('Use 2D to continue');
});
