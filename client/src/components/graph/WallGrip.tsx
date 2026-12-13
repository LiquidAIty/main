/**
 * Entity: Application Shell
 * Relationship: Restores a fully docked wall on either side by pointer pull, click or keyboard.
 */
import { useRef, type PointerEvent } from 'react';
import { GRAPH_THEME, WALL_GRIP } from './graphVisualTokens';

export function wallTransition(open: boolean, immediate: boolean) {
  return immediate || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    ? 'none' : `transform 230ms var(--film-settle, ease-out), opacity 160ms ease-out, visibility 0s ${open ? '0ms' : '230ms'}`;
}

export function WallGrip({ side, label, onToggle, onPull, zIndex, caption, pull = 0 }: {
  side: 'left' | 'right';
  label: string;
  onToggle: () => void;
  onPull: (distance: number) => void;
  zIndex: number;
  caption?: string | null;
  pull?: number;
}) {
  const start = useRef<number | null>(null);
  const atLeft = side === 'left';
  const direction = atLeft ? 1 : -1;
  const cancel = () => { start.current = null; onPull(0); };
  const distance = (event: PointerEvent<HTMLButtonElement>) => event.clientX - (start.current ?? event.clientX);
  const radius = 10;
  return (
    <button type="button" aria-label={label} aria-expanded={false} data-wall-grip={side}
      title={`Pull ${atLeft ? 'right' : 'left'} to open`}
      onPointerDown={event => {
        if (event.button !== 0 || !event.isPrimary) return;
        event.stopPropagation();
        start.current = event.clientX;
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={event => {
        if (start.current !== null && event.isPrimary)
          onPull(direction * Math.max(0, direction * distance(event)));
      }}
      onPointerUp={event => {
        if (start.current === null || !event.isPrimary) return;
        const delta = distance(event) * direction;
        cancel();
        if (delta > 28 || Math.abs(delta) < 8) onToggle();
      }}
      onPointerCancel={cancel} onLostPointerCapture={cancel}
      onClick={event => { if (event.detail === 0) onToggle(); }}
      style={{
        position: 'absolute', zIndex, top: '50%', transform: `translate(${pull}px,-50%)`,
        transition: wallTransition(false, pull !== 0), [side]: 0,
        borderRadius: atLeft ? `0 ${radius}px ${radius}px 0` : `${radius}px 0 0 ${radius}px`,
        width: caption ? 28 : 18, height: caption ? 96 : 48,
        padding: 0, display: 'grid', placeItems: 'center', cursor: 'grab',
        touchAction: 'none', userSelect: 'none', pointerEvents: 'auto', overflow: 'hidden',
        border: WALL_GRIP.edge,
        background: WALL_GRIP.glass,
        color: GRAPH_THEME.drawer.inputMuted, opacity: 1,
        backdropFilter: WALL_GRIP.filter,
        WebkitBackdropFilter: WALL_GRIP.filter,
      }}>
      {caption
        ? <span style={{ writingMode: 'vertical-rl', textOrientation: 'mixed', transform: 'rotate(180deg)',
            fontSize: 10, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase',
            color: 'rgba(190,255,250,.92)', whiteSpace: 'nowrap' }}>{caption}</span>
        : <span aria-hidden="true" style={{ width: 4, height: 22, borderRadius: 4, background: WALL_GRIP.aqua }} />}
    </button>
  );
}
