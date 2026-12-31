/**
 * Entity: Trading
 * Relationship: Provides bounded dual-handle parameter ranges and exact numeric bounds for Quant study authoring.
 */
import { useEffect, useState } from 'react';
import type { ParameterField } from './TradingBotPanel';

type Props = {
  field: ParameterField;
  current: number;
  minimum: number;
  maximum: number;
  step: number;
  count: number;
  disabled: boolean;
  onRange: (minimum: number, maximum: number, step?: number) => void;
  onStep: (step: number) => void;
};

const percent = (value: number, low: number, high: number) =>
  Math.max(0, Math.min(100, high === low ? 0 : (value - low) / (high - low) * 100));

export function ParameterRangeSlider({ field, current, minimum, maximum, step, count, disabled, onRange, onStep }: Props) {
  const [lower, upper] = field.bounds;
  const [minText, setMinText] = useState(String(minimum));
  const [maxText, setMaxText] = useState(String(maximum));
  const [stepText, setStepText] = useState(String(step));
  useEffect(() => setMinText(String(minimum)), [minimum]);
  useEffect(() => setMaxText(String(maximum)), [maximum]);
  useEffect(() => setStepText(String(step)), [step]);

  const snap = (value: number) => field.type === 'integer' ? Math.round(value) : value;

  function commitBound(bound: 'minimum' | 'maximum') {
    const raw = bound === 'minimum' ? minText : maxText;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed) || parsed < lower || parsed > upper) {
      if (bound === 'minimum') setMinText(String(minimum));
      else setMaxText(String(maximum));
      return;
    }
    const value = snap(parsed);
    const nextMinimum = bound === 'minimum' ? value : Math.min(minimum, value);
    const nextMaximum = bound === 'maximum' ? value : Math.max(maximum, value);
    onRange(nextMinimum, nextMaximum, step);
  }

  function commitStep() {
    const parsed = Number(stepText);
    if (!Number.isFinite(parsed) || parsed <= 0 || parsed > Math.max(upper - lower, 1)) {
      setStepText(String(step));
      return;
    }
    onStep(parsed);
  }

  const start = percent(minimum, lower, upper);
  const end = percent(maximum, lower, upper);
  const reference = percent(Math.max(lower, Math.min(upper, current)), lower, upper);
  return <fieldset className="lab-parameter-range" disabled={disabled}>
    <legend>{field.label}</legend>
    <div className="lab-parameter-values">
      <label>Minimum <input aria-label={`${field.label} minimum`} type="number" min={lower} max={upper}
        step={field.type === 'integer' ? 1 : 'any'} value={minText} disabled={disabled}
        onChange={event => setMinText(event.target.value)} onBlur={() => commitBound('minimum')} /></label>
      <label>Maximum <input aria-label={`${field.label} maximum`} type="number" min={lower} max={upper}
        step={field.type === 'integer' ? 1 : 'any'} value={maxText} disabled={disabled}
        onChange={event => setMaxText(event.target.value)} onBlur={() => commitBound('maximum')} /></label>
      <label>Step <input aria-label={`${field.label} step`} type="number" min="0" step="any" value={stepText}
        disabled={disabled} onChange={event => setStepText(event.target.value)} onBlur={commitStep} /></label>
    </div>
    <div className="lab-parameter-track" style={{ '--range-start': `${start}%`, '--range-end': `${end}%` } as React.CSSProperties}>
      <i className="lab-parameter-reference" style={{ '--range-reference': `${reference}%` } as React.CSSProperties} />
      <input type="range" aria-label={`${field.label} minimum slider`} min={lower} max={upper} step={step}
        value={Math.min(minimum, maximum)} disabled={disabled}
        onChange={event => {
          const value = snap(Number(event.target.value));
          onRange(Math.min(value, maximum), maximum, step);
        }} />
      <input type="range" aria-label={`${field.label} maximum slider`} min={lower} max={upper} step={step}
        value={maximum} disabled={disabled}
        onChange={event => {
          const value = snap(Number(event.target.value));
          onRange(minimum, Math.max(minimum, value), step);
        }} />
    </div>
    <small>{count} values</small>
  </fieldset>;
}
