/**
 * Entity: Trading
 * Relationship: Turns a position's gain or loss into the green-up and red-down heat scale shared by the Portfolio map and bot rows.
 */
export type HeatTone = { background: string; color: string };

export function positionPnlPct(position: { unrealizedPnlUsd: number | null; costBasisUsd?: number | null; marketValueUsd: number | null }) {
  const pnl = position.unrealizedPnlUsd;
  if (pnl == null || !Number.isFinite(pnl)) return null;
  const basis = position.costBasisUsd ?? (position.marketValueUsd != null ? position.marketValueUsd - pnl : null);
  if (basis == null || !Number.isFinite(basis) || basis <= 0) return null;
  return pnl / basis;
}

export function heatTone(pct: number | null | undefined): HeatTone {
  if (pct == null || !Number.isFinite(pct) || pct === 0) return { background: '#263b46', color: '#dce8ee' };
  const strength = Math.min(1, Math.abs(pct) / .05);
  return {
    background: `hsl(${pct > 0 ? 148 : 355} ${38 + 18 * strength}% ${20 + 16 * strength}%)`,
    color: '#f1f7f4',
  };
}
