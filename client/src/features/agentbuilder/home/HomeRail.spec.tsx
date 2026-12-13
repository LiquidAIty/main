// @vitest-environment jsdom
/**
 * Entity: Creative Canvas
 * Relationship: Verifies that the Home rail control opens the separate creative workspace.
 */
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import AgentBuilderRail from '../core/AgentBuilderRail';

it('opens Home without invoking the Agent Canvas action', () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement('div');
  document.body.appendChild(host);
  const root = createRoot(host);
  const home = vi.fn();
  const agents = vi.fn();
  act(() => root.render(<AgentBuilderRail colors={{ panel: '#000', border: '#111', primary: '#0af', text: '#ccc' }}
    workspaceView="canvas" visibleRailItems={{ showKnowledge: false, showWorldview: false, showTrading: false }}
    moonOrb={null} onShowHomeWorkspace={home} onShowCanvasWorkspace={agents} onOpenAddAgent={agents}
    onShowWorldviewWorkspace={() => {}} onShowKnowledgeWorkspace={() => {}} onShowTradingWorkspace={() => {}}
    onOpenNavigationDrawer={() => {}} />));
  act(() => (host.querySelector('[aria-label="Project Home"]') as HTMLButtonElement).click());
  expect(home).toHaveBeenCalledOnce();
  expect(agents).not.toHaveBeenCalled();
  act(() => root.unmount());
  host.remove();
});
