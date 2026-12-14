# Entity: Trading
# Relationship: Replays saved annual swing fills through the production episode accounting and ranks matched Count policies on prior closed trades.
"""Read-only historical comparison. The strategies were already inspected, so these folds are not untouched."""
from __future__ import annotations

from contextlib import closing
import csv
from datetime import date, timedelta
import json
from math import fsum, isclose
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'apps/python-models'))
from app.python_models.trading_forward_scenarios import _session_hours, episode_statistics

STUDY = ROOT / 'outputs/forecast-workbench/confidence-trader-annual-2025-12-01-to-2026-11-30'
CASES = {'SPY': 'ichimoku_cloud', 'GLD': 'rate_of_change', 'USO': 'awesome_zero'}
# Use the recorded policy names. K1/K3 alone do not establish a seven-day confirmation.
MODES = ('base', 'raw_adds', 'additive_raw', 'volatility_adds', 'additive_adaptive',
         'k1_volatility_adds', 'k3_volatility_adds')
CUTS = ('2026-06-01', '2026-08-01', '2026-10-01', '2026-12-01')


def score(episodes):
    days = fsum(e['dollarSeconds'] for e in episodes) / 86400
    return (fsum(e['net'] if e['net'] > 0 else 2 * e['net'] for e in episodes) / days
            if days and all(e['holdingMinutes'] > 0 for e in episodes) else None)


def summarize(db, root):
    native = json.loads((root / 'native-capital-efficiency.json').read_bytes())
    start, last = native['period']
    end = (date.fromisoformat(last) + timedelta(days=1)).isoformat()
    if [start, end] != ['2025-12-01', CUTS[-1]]:
        raise ValueError('Unexpected annual window')
    openings = {d.isoformat(): ts.isoformat() for d, ts, _ in _session_hours(start, end)}
    for symbol, bot in CASES.items():
        bars = json.loads((root / 'market' / (symbol + '-daily.json')).read_bytes())['rows']
        reference = native['markets'][symbol][bot]
        by_mode = {}
        for mode in MODES:
            key = f'{symbol}/{bot}/long/{mode}'
            run = db.execute('SELECT * FROM simulation WHERE id=?', (key,)).fetchone()
            if run is None:
                raise ValueError('Missing simulation ' + key)
            fills = [dict(timestamp=openings[f['session']], side=f['side'], quantity=f['quantity'],
                          price=f['price'], tradeCost=f['fee']) for f in db.execute(
                'SELECT * FROM fill WHERE simulation=? ORDER BY session, CAST(substr(id,length(simulation)+2) AS INTEGER)', (key,))]
            if run['start'] != reference['startingCapital'] or not isclose(fsum(f['tradeCost'] for f in fills), run['fees'], abs_tol=.01):
                raise ValueError('Capital or recorded fees differ for ' + key)
            result = episode_statistics(dict(fills=fills, start=start, endExclusive=end,
                initialCapital=run['start'], endingPortfolioValue=run['end'], costs=run['fees']), bars)
            episodes = result['episodes']
            if result['openQuantity'] or not isclose(result['netRealized'], run['pnl'], abs_tol=.01):
                raise ValueError('Incomplete or unreconciled ledger ' + key)
            if mode == 'base' and not all(isclose(result[k], reference[v], abs_tol=.01) for k, v in (
                    ('netProfit', 'annualNet'), ('investedDollarDays', 'capitalDays'),
                    ('grossWinningProfit', 'grossProfits'), ('grossLosses', 'grossLosses'))):
                raise ValueError('Native evidence mismatch ' + key)
            by_mode[mode] = episodes
            yield dict(ticker=symbol, bot=bot, mode=mode, simulation=key, start=run['start'],
                       net=run['pnl'], fees=run['fees'], grossWins=result['grossWinningProfit'],
                       grossLoss=abs(result['grossLosses']), worstLoss=max([0.] + [-t['net'] for t in episodes]),
                       drawdownPct=run['drawdown']*100, peakPrincipal=result['peakCommitment'],
                       dollarDays=result['investedDollarDays'], medianHours=result['holdingMinutes']/60,
                       trades=len(episodes), lossAdjusted=score(episodes),
                       netVsNative=run['pnl']/reference['annualNet'] if reference['annualNet']>0 else None)
        for first, stop in zip(CUTS, CUTS[1:]):
            train = {m: [e for e in seq if e['exit'][:10] < first] for m, seq in by_mode.items()}
            ranks = {m: score(seq) for m, seq in train.items() if len(seq)>=2 and score(seq) is not None}
            if 'base' not in ranks or ranks['base'] <= 0:
                print(symbol, first, 'Insufficient profitable native history', file=sys.stderr)
                continue
            winner = max(ranks, key=ranks.get)
            for m in dict.fromkeys(['base',winner]):
                # Do not attribute pre-fold exposure to a new position or force a synthetic liquidation.
                valid = [e for e in by_mode[m] if first <= e['entry'][:10] and e['exit'][:10] < stop]
                print(symbol, first, stop, m, 'train', ranks[m], 'within-fold cycles', len(valid),
                      'fold score', score(valid), file=sys.stderr)


if __name__ == '__main__':
    with closing(sqlite3.connect((STUDY/'annual-research.sqlite').as_uri()+'?mode=ro', uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN')
        rows = list(summarize(conn, STUDY))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
