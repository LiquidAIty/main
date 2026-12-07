# Entity: Trading
# Relationship: Captures regular-session SIP volume for the saved annual Count study and reconciles it to the pinned daily bars.

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import json
from pathlib import Path
import sys

import pandas as pd
from pandas_market_calendars import get_calendar

HERE = Path(__file__).resolve().parent
ANNUAL = HERE.parent
sys.path.insert(0, str(HERE.parents[3] / 'apps' / 'python-models'))

from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
from app.python_models.provider_config import ensure_env_loaded

MARKETS = ('SPY', 'GLD', 'USO')
START, END = '2025-10-01', '2026-12-01'


def read_month(ticker, start, end):
    result = get_historical_bars(AlpacaInstrumentRef(ticker), '30Min', start=start.isoformat(),
                                 end=(end-pd.Timedelta(microseconds=1)).isoformat(),
                                 limit=1000, sort='asc', feed='sip')
    if result.status != 'available' or result.diagnostics or result.truncated:
        raise RuntimeError(f'{ticker} {start.date()} {result.status} {result.diagnostics} truncated={result.truncated}')
    return result.fetchedAt, [asdict(bar) for bar in result.bars]


def aggregate(rows):
    return dict(open=rows[0]['open'], close=rows[-1]['close'],
                high=max(b['high'] for b in rows), low=min(b['low'] for b in rows),
                volume=sum(b['volume'] for b in rows))


def reconcile(ticker, schedule, pages):
    pinned = {row['session']: row for row in json.loads(
        (ANNUAL/'market'/f'{ticker}-daily.json').read_bytes())['rows']}
    observed = {}
    for _, rows in pages:
        for row in rows:
            timestamp = pd.Timestamp(row['timestamp'])
            if timestamp in observed and observed[timestamp] != row:
                raise ValueError(f'Conflicting SIP bars {ticker} {timestamp}')
            observed[timestamp] = row
    sessions, unavailable = {}, {}
    for index, window in schedule.iterrows():
        session = index.date().isoformat()
        stamps = pd.date_range(window.market_open, window.market_close, freq='30min', inclusive='left')
        if session not in pinned or any(time not in observed for time in stamps):
            unavailable[session] = 'Missing pinned daily or observed regular-session half-hour bar'
            continue
        rows = [observed[time] for time in stamps]
        daily = aggregate(rows)
        fields = [k for k in daily if abs(daily[k]-pinned[session][k]) > (.005 if k!='volume' else 1)]
        if fields:
            unavailable[session] = dict(unreconciled=fields)
            continue
        sessions[session] = [
            dict(timestamp=stamp.isoformat(),
                 availableAfter=min(stamp+pd.Timedelta(hours=1), window.market_close).isoformat(),
                 **aggregate(rows[i:i+2]))
            for i,stamp in enumerate(stamps) if i%2==0
        ]
    return dict(symbol=ticker, provider='alpaca', feed='sip', adjustment='raw',
                sourceTimeframe='30Min', profileTimeframe='1Hour', session='NYSE regular hours',
                method='Consecutive half-hours from the regular open, with a closing partial hour.',
                fetchedAt=[stamp for stamp,_ in pages], unavailable=unavailable, sessions=sessions)


def main():
    ensure_env_loaded()
    boundaries = pd.date_range(START, END, freq='MS', tz='UTC')
    schedule = get_calendar('NYSE').schedule(START, (boundaries[-1]-pd.Timedelta(days=1)).date())
    with ThreadPoolExecutor(max_workers=4) as pool:
        for ticker in MARKETS:
            futures = [pool.submit(read_month, ticker, a, b) for a,b in zip(boundaries,boundaries[1:])]
            profile_input = reconcile(ticker, schedule, [future.result() for future in futures])
            path = HERE/f'{ticker}-hourly.json'
            path.write_text(json.dumps(profile_input,separators=(',',':')),encoding='utf-8')
            print(ticker,len(profile_input['sessions']), 'matched sessions',
                  len(profile_input['unavailable']), 'unavailable',flush=True)


if __name__=='__main__':
    main()
