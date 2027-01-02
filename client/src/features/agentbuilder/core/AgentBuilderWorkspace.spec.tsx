// @vitest-environment jsdom

/**
 * Entity: Agent Builder
 * Relationship: Verifies the shared shell retains one rail and workspace across Joomla positions, resizing, clipping and underlay changes.
 * Entity: Main Chat
 * Relationship: Verifies Main keeps its mounted conversation and glass material with a full-height divider and docked-only restore tab.
 * Entity: Card Topology
 * Relationship: This file verifies the Card canvas remains mounted while its true adjacent pane shrinks or overlaps only at the defined floor.
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies the knowledge workspace retains its own minimum width and collision edge inside the shared shell.
 */

import React, { act } from 'react';
import RightGlassDrawer from '../../../components/graph/RightGlassDrawer';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import AgentBuilderWorkspace from './AgentBuilderWorkspace';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement | null = null;
let root: Root | null = null;

afterEach(() => {
  if (root) {
    act(() => root?.unmount());
    root = null;
  }
  container?.remove();
  container = null;
});

function renderWorkspace(overrides: Partial<React.ComponentProps<typeof AgentBuilderWorkspace>> = {}) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  let props: React.ComponentProps<typeof AgentBuilderWorkspace> = {
    rail: <div data-testid="rail" />,
    workspaceShellRef: { current: null },
    workspaceView: 'worldview',
    surfaceName: 'WorldView',
    chatPanelWidth: 420,
    chatMinWidth: 280,
    chat: <div data-testid="main-chat" />,
    splitterActive: false,
    onSplitterPointerEnter: vi.fn(),
    onSplitterPointerLeave: vi.fn(),
    onSplitterPointerDown: vi.fn(),
    companionMinWidth: 720,
    companionContentMinWidth: 720,
    companionOverlayWidth: 150,
    companionViewportWidth: 720,
    companionVisibleWidth: 570,
    canvas: <div data-testid="canvas" />,
    companion: <div data-testid="worldview" />,
    drawer: <div data-testid="drawer" />,
    ...overrides,
  };
  const commit = () => act(() => root?.render(<AgentBuilderWorkspace {...props} />));
  commit();
  return {
    host: container,
    get props() { return props; },
    rerender(next: Partial<React.ComponentProps<typeof AgentBuilderWorkspace>>) {
      props = { ...props, ...next };
      commit();
    },
  };
}

describe('AgentBuilderWorkspace shared hybrid companion layout', () => {
  it.each(['home','canvas','knowledge','quant','trading','analyst','hedger','designer','worldview'])(
    'makes Main opaque only at the endpoint and preserves %s beneath it', workspaceView => {
      const content=<div data-testid="preserved"><input defaultValue="selected"/></div>;
      const view=renderWorkspace({workspaceView,canvas:content,companion:content,
        chatPanelWidth:989,companionVisibleWidth:1,companionOverlayWidth:719});
      const main=view.host.querySelector<HTMLElement>('[data-testid="workspace-large-region"]')!;
      const clip=view.host.querySelector<HTMLElement>('[data-testid="workspace-companion-clip"]')!;
      const page=view.host.querySelector<HTMLElement>('[data-testid="preserved"]')!;
      const input=page.querySelector('input')!;
      const handle=view.host.querySelector<HTMLElement>('[role="separator"]')!;
      const glass=main.style.backdropFilter;
      expect(glass).toContain('--main-filter');
      input.value='IRDM';
      page.scrollTop=73;
      view.rerender({chatPanelWidth:990,companionVisibleWidth:0,companionOverlayWidth:720});
      expect(main.dataset.chatOnly).toBe('true');
      expect(main.style.backgroundColor).toBe('rgb(31, 31, 31)');
      expect(main.style.backdropFilter).toBe('none');
      expect(clip.hasAttribute('inert')).toBe(true);
      expect(handle.isConnected && handle.tabIndex===0).toBe(true);
      view.rerender({chatPanelWidth:750,companionVisibleWidth:240,companionOverlayWidth:480});
      expect(main.dataset.chatOnly).toBeUndefined();
      expect(main.style.backdropFilter).toBe(glass);
      expect(clip.hasAttribute('inert')).toBe(false);
      expect(view.host.querySelector('[data-testid="preserved"]')).toBe(page);
      expect(page.scrollTop).toBe(73);
      expect(input.value).toBe('IRDM');
    });

  it('keeps Main square with a full-height divider and mirrors the Inspector grip only when closed', () => {
    const toggle = vi.fn();
    const panel = (open: boolean) => <RightGlassDrawer isOpen={open} title="Inspector" collapsedLabel={null}
      onClose={toggle} onOpen={toggle} dataTestId="paired-drawer"><div>Inspector body</div></RightGlassDrawer>;
    const { host, rerender } = renderWorkspace({ drawer: panel(true), onToggleChat: toggle });
    const left = host.querySelector<HTMLElement>('[data-testid="workspace-large-region"]')!;
    const right = host.querySelector<HTMLElement>('[data-testid="paired-drawer"]')!;
    for (const prop of ['fontFamily', 'lineHeight'] as const)
      expect(left.style[prop]).toBe(right.style[prop]);
    expect(left.style.boxShadow).not.toBe(right.style.boxShadow);
    expect(left.style.backdropFilter).not.toBe(right.style.backdropFilter);
    expect(parseFloat(left.style.borderRadius)).toBe(0);
    expect(right.style.borderRadius).not.toBe(left.style.borderRadius);
    const chat = host.querySelector('[data-testid="main-chat"]');
    for (const open of [true, false]) {
      if (!open) rerender({ drawer: panel(false), chatPanelWidth: 0 });
      const main = host.querySelector<HTMLButtonElement>('[data-wall-grip="left"]')!;
      const inspector = host.querySelector<HTMLButtonElement>('[data-wall-grip="right"]')!;
      expect(host.querySelector('[data-testid="main-chat"]')).toBe(chat);
      if (open) {
        expect(main).toBeNull();
        expect(inspector).toBeNull();
        const edge = host.querySelector<HTMLElement>('[role="separator"][aria-label="Resize chat panel"]')!;
        expect(edge.style.height).toBe('100%');
        expect(edge.style.cursor).toBe('col-resize');
        act(() => {
          edge.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
          right.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape',bubbles:true}));
        });
        continue;
      }
      expect(main.style.width).toBe('18px');
      expect(main.style.height).toBe('48px');
      expect(main.style.left).toBe('0px');
      expect(inspector.style.right).toBe('0px');
      for (const prop of ['width', 'height', 'background', 'opacity', 'top', 'backdropFilter'] as const)
        expect(main.style[prop]).toBe(inspector.style[prop]);
      expect(main.firstElementChild?.getAttribute('style')).toBe(inspector.firstElementChild?.getAttribute('style'));
      act(() => { main.click(); inspector.click(); });
    }
    expect(toggle).toHaveBeenCalledTimes(4);
  });

  it('mounts the same project rail in a Joomla position without duplicating the workspace', () => {
    const position = document.createElement('div');
    position.id = 'project-rail';
    document.body.appendChild(position);
    try {
      const { host, rerender } = renderWorkspace();
      const main = host.querySelector('[data-testid="main-chat"]');
      expect(main).not.toBeNull();
      expect(host.querySelector('[data-testid="rail"]')).toBeNull();
      expect(position.querySelectorAll('[data-testid="rail"]')).toHaveLength(1);
      document.body.appendChild(position);
      rerender({ workspaceView:'knowledge' });
      expect(host.querySelector('[data-testid="main-chat"]')).toBe(main);
      expect(document.querySelectorAll('[data-testid="rail"]')).toHaveLength(1);
    } finally {
      position.remove();
    }
  });
  it('keeps WorldView mounted at its minimum while continuously sized Main covers it', () => {
    const { host } = renderWorkspace({
      chatPanelWidth: 990,
      companionVisibleWidth: 0,
      companionViewportWidth: 720,
      companionOverlayWidth: 720,
    });
    const main = host.querySelector('[data-testid="workspace-large-region"]') as HTMLElement;
    const worldview = host.querySelector('[data-testid="worldview"]');
    const clip = host.querySelector('[data-testid="workspace-companion-clip"]') as HTMLElement;
    const content = host.querySelector('[data-testid="workspace-companion-content"]') as HTMLElement;

    expect(worldview).not.toBeNull();
    expect(main.dataset.mainOverCompanion).toBe('true');
    expect(main.style.width).toBe('990px');
    expect(main.style.zIndex).toBe('2');
    expect(clip.dataset.companionVisibleViewport).toBe('true');
    expect(clip.dataset.companionVisibleWidth).toBe('0');
    expect(content.style.width).toBe('720px');
    expect(content.style.left).toBe('-720px');
    expect(content.style.right).toBe('');
  });

  it('uses only the existing unlabeled pointer-captured drag boundary', () => {
    const onPointerDown = vi.fn();
    const { host } = renderWorkspace({ onSplitterPointerDown: onPointerDown });
    const handle = host.querySelector('[data-testid="workspace-chat-resize-handle"]') as HTMLDivElement;

    expect(handle.textContent).toBe('');
    expect(handle.style.touchAction).toBe('none');
    expect(handle.hasAttribute('data-divider-glass')).toBe(true);
    expect(handle.style.position).toBe('absolute');
    expect(handle.style.left).toBe('420px');
    expect(handle.querySelector('span')?.style.height).toBe('30px');
    expect(handle.parentElement?.querySelector('[style*="background-image"]')).toBeNull();
    act(() => handle.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true })));
    expect(onPointerDown).toHaveBeenCalledOnce();
  });

  it('keeps the full Quant view under the glass during overlap and preserves the same controls', () => {
    const view = renderWorkspace({ workspaceView:'quant', companionMinWidth:520, companionContentMinWidth:520,
      companionOverlayWidth:0, companionViewportWidth:520, companionVisibleWidth:520,
      companion:<input aria-label="Selection" defaultValue="IRDM" /> });
    const field = view.host.querySelector('input')!;
    field.value='FSLR';
    for (const overlap of [1,204,520,204,0]) {
      view.rerender({chatPanelWidth:470+overlap,companionOverlayWidth:overlap,companionVisibleWidth:520-overlap});
      const content=view.host.querySelector<HTMLElement>('[data-testid="workspace-companion-content"]')!;
      expect(content.style.paddingInlineStart).toBe('');
      expect(content.style.width).toBe('520px');
      expect(content.style.left).toBe(`${-overlap}px`);
      expect(view.host.querySelector('input')).toBe(field);
      expect(field.value).toBe('FSLR');
    }
  });

  it('keeps one Canvas instance mounted while its true adjacent pane shrinks', () => {
    let mounts = 0;
    let unmounts = 0;
    function CanvasProbe() {
      React.useEffect(() => {
        mounts += 1;
        return () => { unmounts += 1; };
      }, []);
      return <div data-testid="canvas-probe" />;
    }
    const view = renderWorkspace({
      workspaceView: 'canvas',
      companion: null,
      canvas: <CanvasProbe />,
      companionMinWidth: 520,
      companionContentMinWidth: 520,
      companionVisibleWidth: 770,
      companionViewportWidth: 770,
      companionOverlayWidth: 0,
    });
    const initialContent = view.host.querySelector(
      '[data-testid="workspace-companion-content"]',
    ) as HTMLElement;
    expect(initialContent.style.width).toBe('770px');
    expect(initialContent.style.left).toBe('0px');
    expect(mounts).toBe(1);

    view.rerender({
      chatPanelWidth: 800,
      companionVisibleWidth: 390,
      companionViewportWidth: 520,
      companionOverlayWidth: 0,
    });
    const content = view.host.querySelector(
      '[data-testid="workspace-companion-content"]',
    ) as HTMLElement;
    expect(content.style.width).toBe('520px');
    expect(content.style.minWidth).toBe('520px');
    expect(content.style.left).toBe('0px');
    expect(view.host.querySelector('[data-testid="canvas-probe"]')).not.toBeNull();
    expect(mounts).toBe(1);
    expect(unmounts).toBe(0);
  });

  it('allows Canvas underplane overlap only at the extreme collision floor', () => {
    const { host } = renderWorkspace({
      workspaceView: 'canvas',
      companionMinWidth: 520,
      companionContentMinWidth: 520,
      companionVisibleWidth: 50,
      companionViewportWidth: 520,
      companionOverlayWidth: 46,
    });
    const main = host.querySelector('[data-testid="workspace-large-region"]') as HTMLElement;
    const content = host.querySelector('[data-testid="workspace-companion-content"]') as HTMLElement;
    expect(main.dataset.mainOverCompanion).toBe('true');
    expect(content.style.width).toBe('520px');
    expect(content.style.minWidth).toBe('520px');
    expect(content.style.left).toBe('-46px');
  });

  it('keeps the content edge available for the full knowledge canvas across the collision boundary', () => {
    const view = renderWorkspace({
      workspaceView: 'knowledge',
      chatPanelWidth: 400,
      companionMinWidth: 520,
      companionContentMinWidth: 520,
      companionVisibleWidth: 401,
      companionViewportWidth: 520,
      companionOverlayWidth: 0,
    });
    let content = view.host.querySelector(
      '[data-testid="workspace-companion-content"]',
    ) as HTMLElement;
    expect(content.style.left).toBe('0px');
    expect(parseFloat(content.style.getPropertyValue('--main-edge'))).toBeGreaterThan(400);
    const initialEdge=content.style.getPropertyValue('--main-edge');

    view.rerender({
      companionVisibleWidth: 350,
      companionOverlayWidth: 51,
    });
    content = view.host.querySelector(
      '[data-testid="workspace-companion-content"]',
    ) as HTMLElement;
    expect(content.style.left).toBe('-51px');
    expect(content.style.getPropertyValue('--main-edge')).toBe(initialEdge);
    view.rerender({chatPanelWidth:0, companionOverlayWidth:0});
    expect(content.style.getPropertyValue('--main-edge')).toBe('0px');
  });

  it.each([
    ['canvas', 520],
    ['knowledge', 520],
    ['trading', 520],
    ['worldview', 720],
  ])('renders the %s companion with its surface-specific floor', (workspaceView, minimum) => {
    const { host } = renderWorkspace({
      workspaceView,
      companionMinWidth: minimum,
      companionContentMinWidth: minimum,
      companionViewportWidth: minimum,
      companionVisibleWidth: 300,
      companionOverlayWidth: minimum - 300,
    });
    const clip = host.querySelector('[data-testid="workspace-companion-clip"]') as HTMLElement;
    const content = host.querySelector('[data-testid="workspace-companion-content"]') as HTMLElement;
    expect(clip.dataset.companionMinWidth).toBe(String(minimum));
    expect(content.style.minWidth).toBe(`${minimum}px`);
  });
});
