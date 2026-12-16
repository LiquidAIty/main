// @vitest-environment jsdom

/**
 * Entity: Agent Builder
 * Relationship: This file verifies continuous pointer resizing, surface minimums, collision thresholds, cancellation, and independent workspace widths.
 * Entity: Main Chat
 * Relationship: This file verifies Main's width follows exact drag input and preserves the last committed width across companion changes.
 * Entity: Card Topology
 * Relationship: Verifies the Card canvas keeps its viewport floor through overlap and retraction.
 * Entity: Project Knowledge Graph
 * Relationship: Verifies the Project graph and its controls share a stable width as Main covers them.
 */

import { act, renderHook } from '@testing-library/react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import { describe, expect, it, vi } from 'vitest';
import useAgentBuilderWorkspaceLayout, {
  companionMinimumWidth,
  resolveHybridWorkspaceGeometry,
} from './useAgentBuilderWorkspaceLayout';

function attachShell(
  layout: ReturnType<typeof useAgentBuilderWorkspaceLayout<string>>,
  width: number,
) {
  const shell = document.createElement('div');
  Object.defineProperty(shell, 'clientWidth', { configurable: true, value: width });
  layout.workspaceShellRef.current = shell;
  window.dispatchEvent(new Event('resize'));
  return shell;
}

function pointerEvent(type: string, clientX: number, pointerId = 7) {
  const event = new MouseEvent(type, { bubbles: true, clientX });
  Object.defineProperty(event, 'pointerId', { configurable: true, value: pointerId });
  return event;
}

function beginDrag(
  layout: ReturnType<typeof useAgentBuilderWorkspaceLayout<string>>,
  clientX: number,
) {
  const target = document.createElement('div');
  target.setPointerCapture = vi.fn();
  target.hasPointerCapture = vi.fn(() => true);
  target.releasePointerCapture = vi.fn();
  layout.handleSplitterPointerDown({
    button: 0,
    clientX,
    pointerId: 7,
    currentTarget: target,
    preventDefault: vi.fn(),
    stopPropagation: vi.fn(),
  } as unknown as ReactPointerEvent<HTMLDivElement>);
  return target;
}

describe('useAgentBuilderWorkspaceLayout shared hybrid geometry', () => {
  it('tracks the maximum through window changes and pulls back without compressing Quant',()=>{
    const {result}=renderHook(()=>useAgentBuilderWorkspaceLayout({workspaceView:'quant'}));
    act(()=>{attachShell(result.current,665)});
    expect(result.current.companionViewportWidth).toBe(520);
    act(()=>{beginDrag(result.current,result.current.chatPanelWidth)});
    act(()=>{window.dispatchEvent(pointerEvent('pointermove',655));window.dispatchEvent(pointerEvent('pointerup',655))});
    expect(result.current.companionVisibleWidth).toBe(0);
    act(()=>{attachShell(result.current,1200)});
    expect(result.current.chatPanelWidth).toBe(1190);
    expect(result.current.companionVisibleWidth).toBe(0);
    act(()=>{beginDrag(result.current,1190)});
    act(()=>{window.dispatchEvent(pointerEvent('pointermove',970));window.dispatchEvent(pointerEvent('pointerup',970))});
    expect(result.current.chatPanelWidth).toBe(970);
    expect(result.current.companionVisibleWidth).toBe(220);
    expect(result.current.companionViewportWidth).toBe(520);
  });

  it('keeps Main open on Home and restores its reading width after an explicit retraction', () => {
    const {result}=renderHook(()=>useAgentBuilderWorkspaceLayout({workspaceView:'home'}));
    act(()=>{attachShell(result.current,920);beginDrag(result.current,420)});
    act(()=>{window.dispatchEvent(pointerEvent('pointermove',352));window.dispatchEvent(pointerEvent('pointerup',352))});
    expect(result.current.chatPanelWidth).toBe(352);
    act(()=>{beginDrag(result.current,352)});
    act(()=>{window.dispatchEvent(pointerEvent('pointermove',32));window.dispatchEvent(pointerEvent('pointerup',32))});
    expect(result.current.chatPanelWidth).toBe(0);
    expect(result.current.companionVisibleWidth).toBe(920);
    act(()=>result.current.toggleChat());
    expect(result.current.chatPanelWidth).toBe(352);
  });

  it('resizes the companion until its minimum and then converts the remainder to overlap', () => {
    expect(resolveHybridWorkspaceGeometry({
      workspaceWidth: 1200,
      mainWidth: 420,
      companionMinWidth: 520,
    })).toEqual({
      companionVisibleWidth: 770,
      companionViewportWidth: 770,
      companionOverlayWidth: 0,
      companionContentMinWidth: 520,
    });
    expect(resolveHybridWorkspaceGeometry({
      workspaceWidth: 1000,
      mainWidth: 600,
      companionMinWidth: 520,
    })).toEqual({
      companionVisibleWidth: 390,
      companionViewportWidth: 520,
      companionOverlayWidth: 130,
      companionContentMinWidth: 520,
    });
  });

  it.each([
    ['home',320], ['canvas',520], ['knowledge',401], ['quant',520], ['trading',520],
    ['analyst',300], ['hedger',520], ['designer',520], ['nrgsim',520], ['worldview',720],
  ] as const)('resizes, covers and reveals the same %s width in both directions', (workspaceView, floor) => {
    expect(companionMinimumWidth(workspaceView)).toBe(floor);
    const { result, unmount } = renderHook(() => useAgentBuilderWorkspaceLayout({ workspaceView }));
    act(() => { attachShell(result.current, 1300); });
    const edge = 1300 - 10 - floor;
    for (const requested of [edge - 1, edge, edge + 1, edge + 204, 1290, edge + 204, edge, edge - 1]) {
      act(() => { beginDrag(result.current, result.current.chatPanelWidth); });
      act(() => {
        window.dispatchEvent(pointerEvent('pointermove', requested));
        window.dispatchEvent(pointerEvent('pointerup', requested));
      });
      const { chatPanelWidth, companionVisibleWidth, companionViewportWidth, companionOverlayWidth } = result.current;
      expect(chatPanelWidth).toBe(requested);
      expect(companionVisibleWidth).toBe(1290 - requested);
      expect(companionViewportWidth).toBe(Math.max(floor, 1290 - requested));
      expect(companionOverlayWidth).toBe(Math.max(0, requested - edge));
      expect(chatPanelWidth + 10 - companionOverlayWidth + companionViewportWidth).toBe(1300);
    }
    unmount();
  });

  it('scales the live Project graph through the CodeGraph tab edge and then covers it', () => {
    for (const visible of [402, 401, 400]) {
      expect(resolveHybridWorkspaceGeometry({
        workspaceWidth: 1000, mainWidth: 990 - visible, companionMinWidth: companionMinimumWidth('knowledge'),
      })).toEqual({
        companionVisibleWidth: visible, companionViewportWidth: Math.max(401,visible),
        companionOverlayWidth: Math.max(0,401 - visible), companionContentMinWidth: 401,
      });
    }
  });

  it('leaves no gutter or unreachable content on a screen narrower than the normal floor', () => {
    expect(resolveHybridWorkspaceGeometry({ workspaceWidth: 390, mainWidth: 0, companionMinWidth: 520 }))
      .toEqual({ companionVisibleWidth:390, companionViewportWidth:390, companionOverlayWidth:0, companionContentMinWidth:390 });
  });

  it('tracks exact continuous drag widths without switching workspace or snapping', () => {
    const { result } = renderHook(() => useAgentBuilderWorkspaceLayout({
      workspaceView: 'canvas',
    }));
    act(() => {
      attachShell(result.current, 1000);
      beginDrag(result.current, 420);
    });
    act(() => {
      window.dispatchEvent(pointerEvent('pointermove', 600));
      window.dispatchEvent(pointerEvent('pointerup', 600));
    });

    expect(result.current.chatPanelWidth).toBe(600);
    expect(result.current.companionVisibleWidth).toBe(390);
    expect(result.current.companionViewportWidth).toBe(520);
    expect(result.current.companionOverlayWidth).toBe(130);
    expect(result.current.companionContentMinWidth).toBe(520);
  });

  it('fits the initial split to the narrow Preview and only covers a companion on deliberate expansion', () => {
    const {result}=renderHook(()=>useAgentBuilderWorkspaceLayout({workspaceView:'knowledge'}));
    act(()=>{attachShell(result.current,665)});
    expect(result.current.chatPanelWidth).toBe(280);
    expect(result.current.companionViewportWidth).toBe(375);
    expect(result.current.companionOverlayWidth).toBe(0);
    act(()=>{beginDrag(result.current,280)});
    act(()=>{window.dispatchEvent(pointerEvent('pointermove',330));window.dispatchEvent(pointerEvent('pointerup',330))});
    expect(result.current.companionViewportWidth).toBe(375);
    expect(result.current.companionOverlayWidth).toBe(50);
    act(()=>{attachShell(result.current,1300)});
    expect(result.current.chatPanelWidth).toBe(330);
    expect(result.current.companionOverlayWidth).toBe(0);
  });

  it('allows Main to cover WorldView while its 720px viewport stays mounted', () => {
    const { result } = renderHook(() => useAgentBuilderWorkspaceLayout({
      workspaceView: 'worldview',
    }));
    act(() => {
      attachShell(result.current, 1000);
      beginDrag(result.current, 420);
    });
    act(() => {
      window.dispatchEvent(pointerEvent('pointermove', 1400));
      window.dispatchEvent(pointerEvent('pointerup', 1400));
    });

    expect(result.current.chatPanelWidth).toBe(990);
    expect(result.current.companionVisibleWidth).toBe(0);
    expect(result.current.companionViewportWidth).toBe(720);
    expect(result.current.companionOverlayWidth).toBe(720);
    expect(result.current.companionContentMinWidth).toBe(720);
  });

  it('captures and releases the pointer, commits on blur, and cancels on Escape', () => {
    const { result } = renderHook(() => useAgentBuilderWorkspaceLayout({
      workspaceView: 'knowledge',
    }));
    let target: HTMLDivElement;
    act(() => {
      attachShell(result.current, 1100);
      target = beginDrag(result.current, 420);
    });
    expect(target!.setPointerCapture).toHaveBeenCalledWith(7);
    act(() => {
      window.dispatchEvent(pointerEvent('pointermove', 500));
      window.dispatchEvent(new Event('blur'));
    });
    expect(result.current.chatPanelWidth).toBe(500);
    expect(target!.releasePointerCapture).toHaveBeenCalledWith(7);

    act(() => { target = beginDrag(result.current, 500); });
    act(() => {
      window.dispatchEvent(pointerEvent('pointermove', 760));
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    });
    expect(result.current.chatPanelWidth).toBe(500);
    expect(target!.releasePointerCapture).toHaveBeenCalledWith(7);
  });

  it('preserves intentional standard and WorldView widths independently', () => {
    const { result, rerender } = renderHook<
      ReturnType<typeof useAgentBuilderWorkspaceLayout<string>>,
      { workspaceView: 'canvas' | 'worldview' }
    >(
      ({ workspaceView }: { workspaceView: 'canvas' | 'worldview' }) => (
        useAgentBuilderWorkspaceLayout<string>({ workspaceView })
      ),
      { initialProps: { workspaceView: 'worldview' } },
    );
    act(() => {
      attachShell(result.current, 1200);
      beginDrag(result.current, 420);
    });
    act(() => {
      window.dispatchEvent(pointerEvent('pointermove', 700));
      window.dispatchEvent(pointerEvent('pointerup', 700));
    });
    expect(result.current.chatPanelWidth).toBe(700);

    rerender({ workspaceView: 'canvas' });
    expect(result.current.chatPanelWidth).toBe(420);
    rerender({ workspaceView: 'worldview' });
    expect(result.current.chatPanelWidth).toBe(700);
  });
});
