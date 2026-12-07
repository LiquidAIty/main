# Entity: Trading
# Relationship: Captures completed five-minute SIP observations for independent liquidity-zone validation.

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import argparse
import json

import pandas as pd
from pandas_market_calendars import get_calendar

from market import HERE, MARKETS, AlpacaInstrumentRef, ensure_env_loaded, get_historical_bars

START, END = "2026-08-03", "2026-11-30"


def capture(ticker, sessions):
    start, end = sessions[0][1]["market_open"], sessions[-1][1]["market_close"]
    result = get_historical_bars(
        AlpacaInstrumentRef(ticker), "5Min", start=start.isoformat(),
        end=(end-pd.Timedelta(microseconds=1)).isoformat(), limit=1000, feed="sip",
    )
    if result.status != "available" or result.truncated or result.diagnostics:
        raise RuntimeError(f"{ticker} {start.date()}: {result.status} {result.diagnostics}, truncated={result.truncated}")
    bars = {pd.Timestamp(bar.timestamp): asdict(bar) for bar in result.bars}
    if len(bars) != len(result.bars):
        raise ValueError(f"{ticker}: duplicate five-minute bars")
    covered, incomplete = {}, []
    for index, day in sessions:
        session = index.date().isoformat()
        expected = pd.date_range(day["market_open"], day["market_close"], freq="5min", inclusive="left")
        if any(stamp not in bars for stamp in expected):
            incomplete.append(session)
            continue
        covered[session] = [
            {**bars[stamp], "availableAfter": (stamp+pd.Timedelta(minutes=5)).isoformat()}
            for stamp in expected
        ]
    return covered, incomplete, result.fetchedAt


def main(start=START,end=END,suffix=""):
    ensure_env_loaded()
    schedule = list(get_calendar("NYSE").schedule(start_date=start, end_date=end).iterrows())
    batches = [schedule[index:index+4] for index in range(0,len(schedule),4)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for ticker in MARKETS:
            sessions, unavailable, fetched = {}, [], []
            for covered, missing, fetched_at in pool.map(lambda batch: capture(ticker,batch),batches):
                sessions.update(covered)
                unavailable.extend(missing)
                fetched.append(fetched_at)
            path = HERE/f"{ticker}-five-minute-liquidity-observations{suffix}.json"
            path.write_text(json.dumps(dict(symbol=ticker,provider="alpaca",feed="sip",adjustment="raw",
                 sourceTimeframe="5Min",session="NYSE regular hours",start=start,end=end,
                 fetchedAt=fetched,unavailable=unavailable,sessions=sessions),separators=(",",":")),encoding="utf8")
            print(ticker,len(sessions),"complete sessions",sum(map(len,sessions.values())),"actual bars",len(unavailable),"incomplete",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--holdout",action="store_true")
    parser.add_argument("--annual-prefix",action="store_true")
    args=parser.parse_args()
    if args.annual_prefix:
        main("2025-09-22","2026-03-31","-annual-prefix")
    elif args.holdout:
        main("2026-04-01","2026-09-30","-holdout")
    else:
        main()
