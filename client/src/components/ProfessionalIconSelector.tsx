/**
 * Entity: Saved Cards
 * Relationship: Renders the compact visual agent-glyph picker for Card configuration and reports one resolved selection, including No Icon.
 */

import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import {
  CALM_STATE_COLORS,
  GRAPH_THEME,
  SOLARPUNK_PALETTE,
} from './graph/graphVisualTokens';
import {
  NoIconGlyph,
  ProfessionalGlyph,
} from '../features/agentbuilder/core/AgentBuilderRail';
import {
  PROFESSIONAL_ICONS,
  type ProfessionalIcon,
} from '../features/agentbuilder/rail/railVisibility';

export type ProfessionalIconSelection = ProfessionalIcon | null;

const GRID_COLUMNS = 5;
const OPTIONS: Array<{ id: ProfessionalIconSelection; label: string }> = [
  { id: null, label: 'No Icon' },
  ...(Object.keys(PROFESSIONAL_ICONS) as ProfessionalIcon[]).map((id) => ({
    id,
    label: PROFESSIONAL_ICONS[id],
  })),
];

export default function ProfessionalIconSelector({
  value,
  onChange,
  ariaLabel = 'Agent icon',
}: {
  value: ProfessionalIconSelection;
  onChange: (value: ProfessionalIconSelection) => void;
  ariaLabel?: string;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const listboxId = useId();
  const selectedIndex = Math.max(0, OPTIONS.findIndex((option) => option.id === value));
  const selectedLabel = value ? PROFESSIONAL_ICONS[value] ?? 'No Icon' : 'No Icon';

  useEffect(() => {
    if (!open) return;
    optionRefs.current[selectedIndex]?.focus();
  }, [open, selectedIndex]);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: MouseEvent) => {
      if (rootRef.current?.contains(event.target as Node)) return;
      setOpen(false);
    };
    document.addEventListener('mousedown', handlePointerDown);
    return () => document.removeEventListener('mousedown', handlePointerDown);
  }, [open]);

  const select = (next: ProfessionalIconSelection) => {
    onChange(next);
    setOpen(false);
    triggerRef.current?.focus();
  };

  const handleOptionKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      setOpen(false);
      triggerRef.current?.focus();
      return;
    }
    if (event.key === 'Tab') {
      setOpen(false);
      return;
    }
    let next = index;
    if (event.key === 'ArrowRight') next = index + 1;
    else if (event.key === 'ArrowLeft') next = index - 1;
    else if (event.key === 'ArrowDown') next = index + GRID_COLUMNS;
    else if (event.key === 'ArrowUp') next = index - GRID_COLUMNS;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = OPTIONS.length - 1;
    else return;
    event.preventDefault();
    const clamped = Math.max(0, Math.min(OPTIONS.length - 1, next));
    optionRefs.current[clamped]?.focus();
  };

  return (
    <div ref={rootRef} style={{ position: 'relative', display: 'inline-flex' }}>
      <style>
        {`.professional-icon-trigger:focus-visible { outline: 2px solid ${SOLARPUNK_PALETTE.sun}; outline-offset: 2px; }
          .professional-icon-option:focus-visible { outline: 2px solid ${SOLARPUNK_PALETTE.sun}; outline-offset: 1px; }
          .professional-icon-option:hover { border-color: ${SOLARPUNK_PALETTE.sea}; }`}
      </style>
      <button
        ref={triggerRef}
        type="button"
        className="professional-icon-trigger"
        data-testid="agent-icon-selector-trigger"
        data-selected-icon={value ?? 'none'}
        aria-label={`${ariaLabel}: ${selectedLabel}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        title={selectedLabel}
        onClick={() => setOpen((current) => !current)}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            setOpen(true);
          } else if (event.key === 'Escape') {
            setOpen(false);
          }
        }}
        style={{
          width: 36,
          height: 36,
          display: 'grid',
          placeItems: 'center',
          padding: 0,
          borderRadius: 9,
          background: open || value ? GRAPH_THEME.accent.solarSoft : 'rgba(20,24,28,.52)',
          border: `1px solid ${open || value ? SOLARPUNK_PALETTE.sun : '#3A3A3A'}`,
          boxShadow: 'inset 0 1px 0 rgba(255,255,255,.08)',
          cursor: 'pointer',
        }}
      >
        {value
          ? <ProfessionalGlyph icon={value} size={20} state="selected" />
          : <NoIconGlyph size={20} state="inactive" />}
      </button>
      {open ? (
        <div
          id={listboxId}
          role="listbox"
          aria-label="Agent icons"
          style={{
            position: 'absolute',
            top: 'calc(100% + 6px)',
            left: 0,
            zIndex: 60,
            display: 'grid',
            gridTemplateColumns: `repeat(${GRID_COLUMNS}, 34px)`,
            gap: 6,
            padding: 8,
            borderRadius: 12,
            background: 'rgba(20,24,28,.96)',
            border: '1px solid #3A3A3A',
            boxShadow: '0 12px 30px rgba(0,0,0,.42)',
            backdropFilter: 'blur(14px) saturate(120%)',
          }}
        >
          {OPTIONS.map((option, index) => {
            const selected = option.id === value;
            return (
              <button
                key={option.id ?? 'none'}
                ref={(node) => { optionRefs.current[index] = node; }}
                type="button"
                role="option"
                className="professional-icon-option"
                data-icon-option={option.id ?? 'none'}
                data-icon-state={selected ? 'selected' : 'inactive'}
                aria-label={option.label}
                aria-selected={selected}
                title={option.label}
                tabIndex={selected ? 0 : -1}
                onClick={() => select(option.id)}
                onKeyDown={(event) => handleOptionKeyDown(event, index)}
                style={{
                  width: 34,
                  height: 34,
                  display: 'grid',
                  placeItems: 'center',
                  padding: 0,
                  borderRadius: 8,
                  border: `1px solid ${selected ? SOLARPUNK_PALETTE.sun : 'transparent'}`,
                  background: selected ? GRAPH_THEME.accent.solarSoft : 'transparent',
                  color: selected ? CALM_STATE_COLORS.selected : CALM_STATE_COLORS.inactive,
                  cursor: 'pointer',
                }}
              >
                {option.id
                  ? <ProfessionalGlyph icon={option.id} size={18} state={selected ? 'selected' : 'inactive'} />
                  : <NoIconGlyph size={18} state={selected ? 'selected' : 'inactive'} />}
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
