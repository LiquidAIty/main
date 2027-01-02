/**
 * Entity: Application Shell
 * Relationship: Restores a fully docked wall or Inspector from either side or a horizontal top edge by pointer pull, click or keyboard.
 */
import { useRef, type PointerEvent } from 'react';

export function wallTransition(open: boolean, immediate: boolean) {
  return immediate || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    ? 'none' : `transform var(--app-motion-panel, 230ms) var(--app-motion-settle, ease-out), opacity var(--app-motion-fast, 140ms) ease-out, visibility 0s ${open ? '0ms' : 'var(--app-motion-panel, 230ms)'}`;
}

export function WallGrip({ side, label, onToggle, onPull, zIndex, caption, pull = 0, placement = 'side', inline = false, disabled = false }: {
  side: 'left' | 'right';
  label: string;
  inline?: boolean;
  disabled?: boolean;
  onToggle: () => void;
  onPull: (distance: number) => void;
  zIndex: number;
  caption?: string | null;
  pull?: number;
  placement?: 'side' | 'top';
}) {
  const start = useRef<number | null>(null);
  const pointerHandled = useRef(false);
  const atLeft = side === 'left';
  const direction = atLeft ? 1 : -1;
  const cancel = () => { start.current = null; onPull(0); };
  const distance = (event: PointerEvent<HTMLButtonElement>) => event.clientX - (start.current ?? event.clientX);
  const radius = 10;
  const atTop = placement === 'top';
  return (
    <button type="button" aria-label={label} disabled={disabled} aria-expanded={inline ? undefined : false} data-wall-grip={side}
      title={'Pull ' + (atLeft ? 'right' : 'left') + ' to ' + (inline ? label.toLowerCase() : 'open')}
      onPointerDown={event => {
        if (event.button !== 0 || !event.isPrimary) return;
        event.stopPropagation();
        pointerHandled.current = false;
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
        pointerHandled.current = true;
        if (delta >= (inline && atLeft ? 12 : 28) || Math.abs(delta) < 8) onToggle();
      }}
      onPointerCancel={cancel} onLostPointerCapture={cancel}
      onClick={event => {
        if (event.detail && pointerHandled.current) {
          pointerHandled.current = false;
          return;
        }
        onToggle();
      }}
      style={{
        position: 'absolute', zIndex, top: atTop ? 0 : '50%',
        ...(atTop ? { left: '50%' } : { [side]: 0 }),
        transform: atTop ? `translate(-50%, 0) translateX(${pull}px)` : `translate(${pull}px,-50%)`,
        transition: wallTransition(false, pull !== 0),
        borderRadius: atTop ? `0 0 ${radius}px ${radius}px` : atLeft ? `0 ${radius}px ${radius}px 0` : `${radius}px 0 0 ${radius}px`,
        width: atTop ? 52 : caption ? 28 : 18, height: atTop ? 22 : caption ? 96 : 48,
        padding: 0, display: 'grid', placeItems: 'center', cursor: 'grab',
        touchAction: 'none', userSelect: 'none', pointerEvents: 'auto', overflow: 'hidden',
        border: '1px solid rgb(var(--ds-pulltab-rgb, 184 137 255) / calc(var(--ds-pulltab-fill, .32) + .22))',
        background: 'linear-gradient(145deg, rgb(var(--ds-pulltab-rgb, 184 137 255) / var(--ds-pulltab-fill, .32)), rgb(9 7 15 / .82) 68%)',
        color: 'var(--app-text-muted, #a7b0ba)', opacity: 1,
        backdropFilter: 'blur(var(--ds-pulltab-blur, 16px)) saturate(112%)',
        WebkitBackdropFilter: 'blur(var(--ds-pulltab-blur, 16px)) saturate(112%)',
        boxShadow: 'inset 0 1px rgb(255 255 255 / .12), 0 0 var(--ds-edge-bloom, 12px) rgb(var(--ds-pulltab-rgb, 184 137 255) / calc(var(--ds-pulltab-fill, .32) * .55))',
        ...(inline && { position: 'relative', inset: 'auto', transform: 'translateX(' + pull + 'px)', height: 26, width: 'auto', display: 'inline-flex', alignItems: 'center',
          flexDirection: atLeft ? 'row-reverse' : 'row', color: 'var(--app-accent-bright, #a2e4e3)', background: 'transparent', border: 0, boxShadow: 'none', padding: '2px 5px', gap: 7, whiteSpace: 'nowrap' }),
      }}>
      {inline && <span>{label}</span>}
      {caption
        ? <span style={{ writingMode: 'vertical-rl', textOrientation: 'mixed', transform: 'rotate(180deg)',
            fontSize: 10, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase',
            color: 'rgb(var(--ds-pulltab-rgb, 184 137 255) / .96)', whiteSpace: 'nowrap' }}>{caption}</span>
        : <span aria-hidden="true" style={{ width: atTop ? 22 : 4, height: atTop ? 4 : 22, borderRadius: 4, background: 'rgb(var(--ds-pulltab-rgb, 184 137 255) / .96)' }} />}
    </button>
  );
}
