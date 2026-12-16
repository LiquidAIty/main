/**
 * Entity: Agent Builder
 * Relationship: This file owns continuous Agent Builder pane resizing, pointer capture, surface-specific minimums, and collision geometry.
 * Entity: Main Chat
 * Relationship: Tracks Main's reading width and preserves the fully expanded endpoint across workspace resizes.
 * Entity: Card Topology
 * Relationship: Holds the Card canvas at its minimum working width when Main covers it.
 * Entity: Project Knowledge Graph
 * Relationship: Applies the same resize and overlap boundary to the Project graph and its controls.
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';

const CHAT_MIN_WIDTH = 280;
export const SPLITTER_WIDTH = 10;
const DEFAULT_CHAT_WIDTH = 420;
export const CANVAS_INSPECTOR_WIDTH = 344;

export const COMPANION_MIN_WIDTHS = Object.freeze({
  home: 320,
  canvas: 520,
  // The original CodeGraph tab strip ends at 400.84375 CSS pixels.
  knowledge: 401,
  trading: 520,
  quant: 520,
  // The responsive Analyst view can reflow to a single event and a 270px picker.
  analyst: 300,
  worldview: 720,
});

export function companionMinimumWidth(workspaceView: string): number {
  return COMPANION_MIN_WIDTHS[
    workspaceView as keyof typeof COMPANION_MIN_WIDTHS
  ] ?? COMPANION_MIN_WIDTHS.canvas;
}

export function resolveHybridWorkspaceGeometry({
  workspaceWidth,
  mainWidth,
  companionMinWidth,
  splitterWidth = mainWidth > 0 ? SPLITTER_WIDTH : 0,
}: {
  workspaceWidth: number;
  mainWidth: number;
  companionMinWidth: number;
  splitterWidth?: number;
}) {
  const boundedWorkspaceWidth = Math.max(0, Number(workspaceWidth) || 0);
  const boundedSplitterWidth = Math.max(0, Number(splitterWidth) || 0);
  const boundedMainWidth = Math.max(0, Number(mainWidth) || 0);
  // A closed Main must reveal everything even on a screen narrower than the floor.
  const boundedCompanionMinWidth = Math.min(boundedWorkspaceWidth, Math.max(0, Number(companionMinWidth) || 0));
  const companionVisibleWidth = Math.max(
    0,
    boundedWorkspaceWidth - boundedMainWidth - boundedSplitterWidth,
  );
  // Keep the real renderer at its safe surface width even while its adjacent
  // pane is clipped narrower. Resizing a force/canvas renderer down to the
  // collision sliver can clear its viewport and leave it blank when expanded.
  const companionViewportWidth = Math.max(
    boundedCompanionMinWidth,
    companionVisibleWidth,
  );
  const companionOverlayWidth = companionViewportWidth - companionVisibleWidth;
  return {
    companionOverlayWidth,
    companionContentMinWidth: boundedCompanionMinWidth,
    companionViewportWidth,
    companionVisibleWidth,
  };
}

type UseAgentBuilderWorkspaceLayoutArgs<T extends string> = {
  workspaceView: T;
};

type ResizeSession = {
  kind: 'standard' | 'worldview';
  pointerId: number;
  pointerTarget: HTMLDivElement;
  startX: number;
  startWidth: number;
  pendingWidth: number;
};

function clamp(value: number, minimum: number, maximum: number) {
  return Math.min(maximum, Math.max(minimum, value));
}

function releaseCapturedPointer(session: ResizeSession) {
  const target = session.pointerTarget;
  try {
    if (
      typeof target.releasePointerCapture === 'function'
      && (typeof target.hasPointerCapture !== 'function'
        || target.hasPointerCapture(session.pointerId))
    ) {
      target.releasePointerCapture(session.pointerId);
    }
  } catch {
    // The browser may already have released capture during blur or pointercancel.
  }
}

export default function useAgentBuilderWorkspaceLayout<T extends string>({
  workspaceView,
}: UseAgentBuilderWorkspaceLayoutArgs<T>) {
  const [standardChatPanelWidth, setStandardChatPanelWidth] = useState<number | null>(null);
  const [worldviewChatPanelWidth, setWorldviewChatPanelWidth] = useState<number | null>(null);
  const lastReadingWidth = useRef({standard: DEFAULT_CHAT_WIDTH, worldview: DEFAULT_CHAT_WIDTH});
  const [workspaceWidth, setWorkspaceWidth] = useState(0);
  const [splitterActive, setSplitterActive] = useState(false);
  const [splitterDragging, setSplitterDragging] = useState(false);
  const workspaceShellRef = useRef<HTMLDivElement | null>(null);
  const resizeSessionRef = useRef<ResizeSession | null>(null);
  const resizeFrameRef = useRef<number | null>(null);
  // Fit the initial split to the available space. After a drag, honor the
  // user's width, including intentional overlap. Never shrink a closed wall's tab.
  const preferred = workspaceView === 'worldview' ? worldviewChatPanelWidth : standardChatPanelWidth;
  const available = workspaceWidth > 0 ? Math.max(0, workspaceWidth - SPLITTER_WIDTH) : Infinity;
  const floor = companionMinimumWidth(workspaceView);
  // The knowledge canvas already spans the whole shell behind Main. Other
  // applications must stop shrinking at their own usable width.
  const companionMinWidth = workspaceView === 'knowledge'
    ? Math.min(floor, Math.max(320, available - CHAT_MIN_WIDTH)) : floor;
  const initialWidth = clamp(available - companionMinWidth, CHAT_MIN_WIDTH, DEFAULT_CHAT_WIDTH);
  const chatPanelWidth = Math.min(preferred ?? initialWidth, available);

  const clampChatWidth = useCallback((nextWidth: number) => {
    if (nextWidth === 0) return 0;
    const shellWidth = workspaceShellRef.current?.clientWidth ?? 0;
    if (shellWidth <= 0) return Math.max(CHAT_MIN_WIDTH, nextWidth);
    const maximum = Math.max(0, shellWidth - SPLITTER_WIDTH);
    const minimum = Math.min(CHAT_MIN_WIDTH, maximum);
    // The full extent is relative to the live workspace. No separate mode
    // flag is needed and dragging back starts at the actual rendered width.
    return maximum>0 && nextWidth>=maximum ? Infinity : clamp(nextWidth, minimum, maximum);
  }, []);

  const setWidthForKind = useCallback((kind: 'standard' | 'worldview', width: number) => {
    if (kind === 'worldview') {
      setWorldviewChatPanelWidth(width);
    } else {
      setStandardChatPanelWidth(width);
    }
  }, []);
  const toggleChat = useCallback(() => {
    const kind = workspaceView === 'worldview' ? 'worldview' : 'standard';
    if (chatPanelWidth) lastReadingWidth.current[kind] = chatPanelWidth;
    setWidthForKind(kind, chatPanelWidth ? 0 : clampChatWidth(lastReadingWidth.current[kind]));
  }, [workspaceView, chatPanelWidth, clampChatWidth, setWidthForKind]);

  const finishResize = useCallback(
    (mode: 'commit' | 'cancel') => {
      const session = resizeSessionRef.current;
      if (!session) return;
      resizeSessionRef.current = null;
      releaseCapturedPointer(session);
      setSplitterDragging(false);
      setSplitterActive(false);
      if (resizeFrameRef.current !== null) {
        window.cancelAnimationFrame(resizeFrameRef.current);
        resizeFrameRef.current = null;
      }
      setWidthForKind(
        session.kind,
        mode === 'cancel' ? clampChatWidth(session.startWidth) : session.pendingWidth,
      );
    },
    [clampChatWidth, setWidthForKind],
  );

  useEffect(() => {
    const handlePointerMove = (event: globalThis.PointerEvent) => {
      const session = resizeSessionRef.current;
      if (!session || event.pointerId !== session.pointerId) return;
      const delta = event.clientX - session.startX;
      const requested = session.startWidth + delta;
      const retract = session.startWidth > 0 ? requested < 120 && delta < -24 : delta < 20;
      if (retract && session.startWidth) lastReadingWidth.current[session.kind] = session.startWidth;
      session.pendingWidth = retract ? 0 : clampChatWidth(requested);
      if (resizeFrameRef.current !== null) return;
      resizeFrameRef.current = window.requestAnimationFrame(() => {
        resizeFrameRef.current = null;
        const activeSession = resizeSessionRef.current;
        if (activeSession) {
          setWidthForKind(activeSession.kind, activeSession.pendingWidth);
        }
      });
    };
    const handlePointerUp = (event: globalThis.PointerEvent) => {
      if (event.pointerId === resizeSessionRef.current?.pointerId) finishResize('commit');
    };
    const handlePointerCancel = (event: globalThis.PointerEvent) => {
      if (event.pointerId === resizeSessionRef.current?.pointerId) finishResize('cancel');
    };
    const handleWindowBlur = () => finishResize('commit');
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || !resizeSessionRef.current) return;
      event.preventDefault();
      finishResize('cancel');
    };
    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', handlePointerUp);
    window.addEventListener('pointercancel', handlePointerCancel);
    window.addEventListener('blur', handleWindowBlur);
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerup', handlePointerUp);
      window.removeEventListener('pointercancel', handlePointerCancel);
      window.removeEventListener('blur', handleWindowBlur);
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [clampChatWidth, finishResize, setWidthForKind]);

  useEffect(
    () => () => {
      const session = resizeSessionRef.current;
      if (session) releaseCapturedPointer(session);
      if (resizeFrameRef.current !== null) {
        window.cancelAnimationFrame(resizeFrameRef.current);
      }
    },
    [],
  );

  useLayoutEffect(() => {
    const syncWidth = () => {
      setWorkspaceWidth(workspaceShellRef.current?.clientWidth ?? 0);
    };
    syncWidth();
    const shell = workspaceShellRef.current;
    const observer = shell && typeof ResizeObserver === 'function'
      ? new ResizeObserver(syncWidth)
      : null;
    if (shell && observer) observer.observe(shell);
    window.addEventListener('resize', syncWidth);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', syncWidth);
    };
  }, [workspaceView]);

  const handleSplitterPointerDown = useCallback(
    (event: ReactPointerEvent<HTMLDivElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      const pointerId = event.pointerId;
      const pointerTarget = event.currentTarget;
      try {
        pointerTarget.setPointerCapture?.(pointerId);
      } catch {
        // Window listeners still guarantee release if capture is unavailable.
      }
      setSplitterActive(true);
      resizeSessionRef.current = {
        kind: workspaceView === 'worldview' ? 'worldview' : 'standard',
        pointerId,
        pointerTarget,
        startX: event.clientX,
        startWidth: chatPanelWidth,
        pendingWidth: chatPanelWidth,
      };
      setSplitterDragging(true);
    },
    [chatPanelWidth, workspaceView],
  );

  const geometry = useMemo(
    () => resolveHybridWorkspaceGeometry({
      workspaceWidth,
      mainWidth: chatPanelWidth,
      companionMinWidth,
    }),
    [chatPanelWidth, companionMinWidth, workspaceWidth],
  );

  return {
    chatMinWidth: CHAT_MIN_WIDTH,
    toggleChat,
    chatPanelWidth,
    companionMinWidth,
    ...geometry,
    handleSplitterPointerDown,
    onSplitterPointerEnter: () => setSplitterActive(true),
    onSplitterPointerLeave: () => {
      if (!splitterDragging) setSplitterActive(false);
    },
    splitterActive,
    workspaceShellRef,
  };
}
