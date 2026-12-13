/**
 * Entity: Project Knowledge Graph
 * Relationship: This file formats source calendar dates and graph timestamps for the Inspector and turn controls.
 */

const calendarFormat = new Intl.DateTimeFormat(undefined, { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' });
const isoDay = /^\d{4}-\d{2}-\d{2}$/;

function calendarDate(value: unknown): string | null {
  if (typeof value === 'string' && isoDay.test(value.trim())) return value.trim();
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const parts = value as Record<string, unknown>;
  if (parts.hour !== undefined || parts.minute !== undefined || parts.second !== undefined || parts.timeZoneOffsetSeconds !== undefined) return null;
  const { year, month, day } = parts;
  if (![year, month, day].every(part => part !== undefined && Number.isInteger(Number(part)))) return null;
  return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

export function graphEntryTime(value: unknown): { dateTime: string; label: string } | null {
  if (value === null || value === undefined || value === '') return null;
  const day = calendarDate(value);
  if (day) {
    const date = new Date(day);
    if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== day) return null;
    return { dateTime: day, label: calendarFormat.format(date) };
  }
  let milliseconds: number;
  if (typeof value === 'object') {
    const parts = value as Record<string, unknown>;
    const [year, month, dayOfMonth] = [parts.year, parts.month, parts.day].map(Number);
    if (![year, month, dayOfMonth].every(Number.isInteger)) return null;
    milliseconds = Date.UTC(year, month - 1, dayOfMonth, Number(parts.hour ?? 0), Number(parts.minute ?? 0),
      Number(parts.second ?? 0), Math.floor(Number(parts.nanosecond ?? 0) / 1_000_000))
      - Number(parts.timeZoneOffsetSeconds ?? 0) * 1_000;
  } else {
    const numeric = Number(value);
    milliseconds = Number.isFinite(numeric) ? numeric * (Math.abs(numeric) < 10_000_000_000 ? 1_000 : 1) : Date.parse(String(value));
  }
  const date = new Date(milliseconds);
  if (!Number.isFinite(date.getTime())) return null;
  return { dateTime: date.toISOString(), label: date.toLocaleString() };
}

