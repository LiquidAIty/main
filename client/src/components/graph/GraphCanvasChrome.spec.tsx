// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies the shared Project graph-paper substrate and compact zoom, fit, and navigation controls.
 * Entity: Card Topology
 * Relationship: This file verifies the same canvas controls remain reusable by the saved Card topology workspace.
 */

import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { GraphNavigationControls, GraphPaperBackground } from './GraphCanvasChrome';

describe('shared graph canvas chrome', () => {
  it('provides the same compact navigation controls and graph paper substrate', () => {
    const onZoomIn = vi.fn();
    const onZoomOut = vi.fn();
    const onFit = vi.fn();
    const onHome = vi.fn();
    const onBack = vi.fn();
    const onPrevious = vi.fn();
    const onNext = vi.fn();
    const { container } = render(<div style={{ position: 'relative' }}><GraphPaperBackground /><GraphNavigationControls onZoomIn={onZoomIn} onZoomOut={onZoomOut} onFit={onFit} onHome={onHome} onBack={onBack} onPrevious={onPrevious} onNext={onNext} /></div>);

    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    fireEvent.click(screen.getByRole('button', { name: 'Zoom out' }));
    fireEvent.click(screen.getByRole('button', { name: 'Fit view' }));
    fireEvent.click(screen.getByRole('button', { name: 'Home camera' }));
    fireEvent.click(screen.getByRole('button', { name: 'Back camera' }));
    fireEvent.click(screen.getByRole('button', { name: 'Previous presentation step' }));
    fireEvent.click(screen.getByRole('button', { name: 'Next presentation step' }));

    expect(onZoomIn).toHaveBeenCalledOnce();
    expect(onZoomOut).toHaveBeenCalledOnce();
    expect(onFit).toHaveBeenCalledOnce();
    expect(onHome).toHaveBeenCalledOnce();
    expect(onBack).toHaveBeenCalledOnce();
    expect(onPrevious).toHaveBeenCalledOnce();
    expect(onNext).toHaveBeenCalledOnce();
    expect(container.querySelector('[aria-hidden="true"]')).toBeTruthy();
  });
});
