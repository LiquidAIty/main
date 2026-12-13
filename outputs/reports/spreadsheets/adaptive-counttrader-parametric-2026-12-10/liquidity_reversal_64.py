# Entity: Trading
# Relationship: Measures causal five-minute liquidity sweeps around prior daily reference levels over 64 completed sessions.
import csv
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

import pandas_market_calendars as calendars

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'apps/python-models'))
from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
from app.python_models.provider_config import ensure_env_loaded
from app.python_models.trading_chart_context import _latest_confirmed_pivot, supertrend

ensure_env_loaded()
ANNUAL = ROOT / 'outputs/forecast-workbench/confidence-trader-annual-2025-12-01-to-2026-11-30'
OUT = Path(__file__).resolve().parent
STUDY_END = '2026-12-10'
SYMBOLS = ('SPY', 'GLD', 'USO')


def load_market(symbol):
    daily = json.loads((ANNUAL / 'market' / f'{symbol}-daily.json').read_bytes())['rows']
    for location in (ROOT / 'outputs/forecast-workbench/annual-research-queue/recent-2026-09-09_to_2026-12-09/market' / symbol / 'market.json',
                     ROOT / 'outputs/reports/late-start-quarterly-20261211/market' / symbol / 'market.json'):
        if location.exists():
            updated = json.loads(location.read_bytes())['rows']
            daily = list({row['session']: row for row in [*daily, *updated]}.values())
    daily.sort(key=lambda row: row['session'])
    sessions = {}
    for suffix in ('-annual-prefix', '-holdout', ''):
        p = ANNUAL / 'liquidity-aware-count' / f'{symbol}-five-minute-liquidity-observations{suffix}.json'
        sessions.update(json.loads(p.read_bytes())['sessions'])
    p = ROOT / 'outputs/reports/late-start-quarterly-20261211/market' / symbol / '2026-12-10.5Min.json'
    if p.exists():
        sessions['2026-12-10'] = json.loads(p.read_bytes())['bars']
    for tape in sessions.values():
        for row in tape:
            if not row.get('availableAfter'):
                row['availableAfter'] = (datetime.fromisoformat(row['timestamp'].replace('Z', '+00:00')) + timedelta(minutes=5)).isoformat()
    return daily, sessions


def fetch_session(job):
    symbol, day, opened, closed = job
    result = get_historical_bars(AlpacaInstrumentRef(symbol), '5Min', start=opened.isoformat(),
        end=(closed - timedelta(microseconds=1)).isoformat(), limit=1000, feed='sip')
    if result.status != 'available' or result.truncated:
        return symbol, day, None
    bars = [asdict(row) for row in result.bars]
    for row in bars:
        row['availableAfter'] = (datetime.fromisoformat(row['timestamp'].replace('Z', '+00:00')) + timedelta(minutes=5)).isoformat()
    return symbol, day, bars


def scan(tape, level, side, atr):
    edge = 'high' if side == 'resistance' else 'low'
    sign = 1 if side == 'resistance' else -1
    first = next((i for i, bar in enumerate(tape)
                  if sign * (bar['open'] - level) <= 0 and sign * (bar[edge] - level) > 0), None)
    if first is None:
        return None
    depth = 0.
    streak = 0
    for bar in tape[first:first + 12]:
        depth = max(depth, sign * (bar[edge] - level) / atr)
        close = sign * (bar['close'] - level) / atr
        if close <= -.1:
            return depth, 'rejected', tape[first]['timestamp'], bar['availableAfter']
        streak = streak + 1 if close >= .1 else 0
        if streak == 3:
            return depth, 'continued', tape[first]['timestamp'], bar['availableAfter']
    return depth, 'unresolved', tape[first]['timestamp'], tape[min(first + 11, len(tape) - 1)]['availableAfter']


def main():
    data = {symbol: load_market(symbol) for symbol in SYMBOLS}
    calendar = calendars.get_calendar('NYSE')
    schedule = calendar.schedule('2026-08-01', STUDY_END).tail(64)
    jobs = []
    for symbol in SYMBOLS:
        for day, session in schedule.iterrows():
            name = day.date().isoformat()
            if name not in data[symbol][1]:
                cache = OUT / 'liquidity-reversal-inputs' / symbol / (name + '.json')
                if cache.exists():
                    data[symbol][1][name] = json.loads(cache.read_bytes())['bars']
                else:
                    jobs.append((symbol, name, session.market_open.to_pydatetime(), session.market_close.to_pydatetime()))
    print('Acquiring missing regular-session tapes', len(jobs), flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for symbol, day, bars in pool.map(fetch_session, jobs):
            if bars is not None:
                data[symbol][1][day] = bars
                path = OUT / 'liquidity-reversal-inputs' / symbol / (day + '.json')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(dict(symbol=symbol, session=day, provider='alpaca', feed='sip',
                                                timeframe='5Min', adjustment='raw', bars=bars)), encoding='utf8')
    for symbol, (daily, tapes) in data.items():
        existing = {row['session'] for row in daily}
        for day, session in schedule.iterrows():
            name = day.date().isoformat()
            tape = tapes.get(name)
            expected = int((session.market_close - session.market_open).total_seconds() / 300)
            if name in existing or not tape or len(tape) != expected:
                continue
            daily.append(dict(session=name, timestamp=session.market_open.isoformat(), availableAfter=tape[-1]['availableAfter'],
                open=tape[0]['open'], high=max(row['high'] for row in tape), low=min(row['low'] for row in tape),
                close=tape[-1]['close'], volume=sum(row['volume'] for row in tape)))
        daily.sort(key=lambda row: row['session'])
    records = []
    coverage = []
    for symbol, (daily, tapes) in data.items():
        positions = {row['session']: i for i, row in enumerate(daily)}
        for day, session in schedule.iterrows():
            name = day.date().isoformat()
            tape = tapes.get(name)
            expected = int((session.market_close - session.market_open).total_seconds() / 300)
            i = positions.get(name)
            if not tape or len(tape) != expected or i is None or i < 30:
                coverage.append((symbol, name, 'missing data or warmup'))
                continue
            starts = [datetime.fromisoformat(row['timestamp'].replace('Z', '+00:00')) for row in tape]
            if starts != [session.market_open.to_pydatetime() + timedelta(minutes=5*j) for j in range(expected)]:
                coverage.append((symbol, name, 'incomplete regular session'))
                continue
            prior = daily[:i]
            atr_result = supertrend(prior, length=10)
            if atr_result['status'] != 'available':
                coverage.append((symbol, name, 'ATR unavailable'))
                continue
            atr = atr_result['points'][-1]['atr']
            levels = [('yesterday', prior[-1]['high'], prior[-1]['low']),
                      ('donchian30', max(r['high'] for r in prior[-30:]), min(r['low'] for r in prior[-30:]))]
            high, low = _latest_confirmed_pivot(prior, 'high'), _latest_confirmed_pivot(prior, 'low')
            levels.append(('swing', high['price'] if high else None, low['price'] if low else None))
            coverage.append((symbol, name, 'complete'))
            for source, top, bottom in levels:
                for side, level in (('resistance', top), ('support', bottom)):
                    if level is None:
                        continue
                    event = scan(tape, level, side, atr)
                    records.append(dict(symbol=symbol, session=name, source=source, side=side, level=level,
                        atr=atr, outcome=event[1] if event else 'untouched', depthAtr=event[0] if event else '',
                        crossing=event[2] if event else '', resolved=event[3] if event else ''))
        print(symbol, 'complete', sum(1 for a, _, status in coverage if a == symbol and status == 'complete'), flush=True)
    path = OUT / 'liquidity-reversal-64-events.csv'
    with path.open('w', newline='', encoding='utf8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    for symbol in SYMBOLS:
        for source in ('yesterday', 'donchian30', 'swing'):
            for side in ('support', 'resistance'):
                items = [r for r in records if r['symbol'] == symbol and r['source'] == source and r['side'] == side]
                rejected = [r['depthAtr'] for r in items if r['outcome'] == 'rejected']
                bins = Counter(min(int(value / .1), 10) for value in rejected)
                print(symbol, source, side, dict(Counter(r['outcome'] for r in items)),
                      'rejection_median_ATR', round(median(rejected),3) if rejected else None,
                      'rejection_bins_0.1_ATR', dict(sorted(bins.items())), flush=True)
    print('period', schedule.index[0].date(), schedule.index[-1].date(), 'events', len(records),
          'csv', path, 'missing', [r for r in coverage if r[2] != 'complete'], flush=True)


if __name__ == '__main__':
    main()
