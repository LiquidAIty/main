# Entity: Trading
# Relationship: Ranks the saved research inventory by comparable daily dollar volume and retains causal regular-session SIP inputs for the approved historical window.
from __future__ import annotations

import json
import os
import csv
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
ANNUAL = HERE.parent / "confidence-trader-annual-2025-12-01-to-2026-11-30"
FIRST, LAST = "2026-09-09", "2026-12-09"
INVENTORY = REPO / "outputs/reports/spreadsheets/Trading research ticker inventory 2026-12-10.csv"
sys.path.insert(0, str(REPO / "apps/python-models"))


def now():
    return datetime.now(timezone.utc).isoformat()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    os.replace(temporary, path)


def read(path):
    return json.loads(path.read_bytes())


def get_bars(symbol, frequency, begin, end, limit):
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
    for attempt in range(2):
        outcome = get_historical_bars(AlpacaInstrumentRef(symbol), frequency, start=begin, end=end,
                                      limit=limit, feed="sip")
        if outcome.status != "provider_error" or attempt:
            break
        time.sleep(2)
    if outcome.status not in ("available", "empty") or outcome.truncated or outcome.diagnostics:
        raise RuntimeError(f"{symbol} {begin} {end}: {outcome.status}; {outcome.diagnostics}; truncated={outcome.truncated}")
    return outcome


def prepare_registry(run_dir, end):
    """Only market-data GETs. Dollar volume is mean daily raw close times consolidated shares."""
    from pandas_market_calendars import get_calendar
    import pandas as pd
    from app.python_models.alpaca_market_data import _resolve_paper_creds, _auth_headers, _default_get

    with INVENTORY.open(encoding='utf-8-sig') as stream:
        inventory = list(csv.DictReader(stream))
    if len({r['symbol'] for r in inventory}) != len(inventory):
        raise ValueError("Duplicate research universe identities")
    schedule = get_calendar('NYSE').schedule(pd.Timestamp(end)-pd.Timedelta(days=48), end)
    dates = [v.date().isoformat() for v in schedule.index[-20:]]
    creds, reason = _resolve_paper_creds(None, None)
    if reason:
        raise RuntimeError(f"Read-only market data unavailable: {reason}")

    def rank(row):
        symbol = row['symbol']
        cache = run_dir/'ranking-inputs'/(symbol.replace(':','_').replace('/','_')+'.json')
        if cache.exists():
            return read(cache)
        record = dict(symbol=symbol, name=row['name'], classification=row['research_class'],
                      averageDailyDollarVolume=None, meanDailyShares=None, status='eligible')
        if ':' in symbol:
            record.update(status='unsupported', reason='Qualified local exchange/currency has no configured native NYSE/SIP research adapter')
        elif '/' in symbol:
            record.update(status='unsupported', reason='Native strategy, pooled forecast market inputs and session model require equities; FX/crypto has different volume units and calendar')
        else:
            try:
                if symbol in ('ANT','SPCX'):
                    asset = _default_get(creds.paper_trading_url+'/v2/assets/'+symbol, _auth_headers(creds))
                    expected = ('anthropic',) if symbol == 'ANT' else ('spacex','space exploration technologies')
                    if not any(issuer in str(asset.get('name','')).lower() for issuer in expected):
                        raise ValueError(f"Research issuer does not match instrument {asset.get('symbol')} {asset.get('name')}")
                    record['confirmedIssuer'] = asset['name']
                history = get_bars(symbol, '1Day', dates[0]+'T00:00:00Z', dates[-1]+'T23:59:59Z', 50)
                candles = {bar.timestamp[:10]: bar for bar in history.bars}
                record['volumeSessions'] = {day:dict(close=candles[day].close,shares=candles[day].volume)
                                            for day in dates if day in candles}
                missing = [day for day in dates if day not in candles]
                if not missing:
                    record.update(averageDailyDollarVolume=mean(candles[d].close*candles[d].volume for d in dates),
                                  meanDailyShares=mean(candles[d].volume for d in dates))
                else:
                    record['volumeUnavailable'] = f'Missing {len(missing)} of {len(dates)} ranking sessions: {missing}'
            except (OSError, RuntimeError, ValueError) as error:
                record['volumeUnavailable'] = f'{type(error).__name__}: {error}'
                if symbol in ('ANT','SPCX') and not record.get('confirmedIssuer'):
                    record.update(status='unverified',reason=record['volumeUnavailable'])
        write(cache,record)
        return record
    with ThreadPoolExecutor(max_workers=2) as pool:
        ranked = sorted(pool.map(rank,inventory),key=lambda r:(r['averageDailyDollarVolume'] is None,
                        -(r['averageDailyDollarVolume'] or 0),r['symbol']))
    scope=dict(asOf=end,source=str(INVENTORY),createdAt=now(),period=[FIRST,end],rankingSessions=dates,
               rankingMetric='Arithmetic mean of raw SIP daily close times daily shares, same 20 NYSE sessions; missing last',
               tickers=ranked)
    write(run_dir/'universe.json',scope)
    return scope


def supply_market(record, ticker_dir, progress, last=LAST):
    import pandas as pd
    from pandas_market_calendars import get_calendar

    symbol = record["symbol"]
    target = ticker_dir / "market.json"
    if target.is_file():
        return target
    source = next(iter(sorted((ANNUAL / "market").glob(symbol + "-daily*.json"))), None)
    # A later endpoint extends its predecessor's immutable snapshot with only the missing sessions.
    for prior in reversed(sorted(HERE.glob(f"recent-{FIRST}_to_*/market/{symbol}/market.json"))):
        if prior.parents[2].name < ticker_dir.parents[1].name:
            candidate = read(prior).get("provenance", {})
            if (candidate.get("symbol"), candidate.get("feed"), candidate.get("regularSession"),
                candidate.get("adjustment")) == (symbol, "sip", True, "raw"):
                source = prior
                break
    if source:
        market = read(Path(source))
    else:
        market = dict(provenance=dict(provider="alpaca", symbol=symbol, feed="sip", adjustment="raw",
                    timeframe="1Day", regularSession=True, assetClass="equity", sourceInterval="30Min",
                    method="Observed SIP half-hours in the regular NYSE session"), rows=[], sources=[])
    existing = {row["session"]: row for row in market["rows"]}
    # Completed outcomes after Nov 30 may score prior origins. Never ingest an unfinished session.
    end = min(pd.Timestamp.now(tz="UTC").normalize(), pd.Timestamp(last, tz="UTC"))
    schedule = get_calendar("NYSE").schedule("2022-08-01", end.date())
    schedule = schedule[schedule.market_close < pd.Timestamp.now(tz="UTC")]
    source_months = {}
    for index, day in schedule.iterrows():
        session = index.date().isoformat()
        if session not in existing:
            source_months.setdefault(session[:7], []).append((session, day))
    for month, dates in source_months.items():
        cache = ticker_dir / "input-months" / (month + ".json")
        if cache.is_file():
            observations = read(cache)
        else:
            result = get_bars(symbol, "30Min", dates[0][1].market_open.isoformat(),
                              dates[-1][1].market_close.isoformat(), 1000)
            bars = {pd.Timestamp(bar.timestamp): bar for bar in result.bars}
            rows, missing = [], {}
            for session, window in dates:
                stamps = pd.date_range(window.market_open, window.market_close, freq="30min", inclusive="left")
                absent = [stamp.isoformat() for stamp in stamps if stamp not in bars]
                if absent:
                    missing[session] = absent
                    continue
                observed = [bars[stamp] for stamp in stamps]
                rows.append(dict(session=session,
                    timestamp=pd.Timestamp(session, tz="America/New_York").tz_convert("UTC").isoformat(),
                    availableAfter=window.market_close.isoformat(), open=observed[0].open,
                    close=observed[-1].close, high=max(bar.high for bar in observed),
                    low=min(bar.low for bar in observed), volume=sum(bar.volume for bar in observed),
                    observedHalfHourBars=len(stamps)))
            observations = dict(provider="alpaca", feed="sip", fetchedAt=result.fetchedAt, rows=rows, missing=missing)
            write(cache, observations)
        existing.update({row["session"]: row for row in observations["rows"]})
        progress(dict(completedMarketMonth=month, acquiredSessions=len(existing)))
    missing_annual = [day.date().isoformat() for day in schedule.loc[FIRST:last].index
                      if day.date().isoformat() not in existing]
    if missing_annual:
        raise ValueError(f"{symbol}: absent complete scheduled regular sessions for this study: {missing_annual}")
    market["rows"] = [existing[day] for day in sorted(existing)]
    market["sourceArchive"] = str(source) if source else None
    market["acquiredMonths"] = sorted(source_months)
    market["missingSessions"] = [day.date().isoformat() for day in schedule.index if day.date().isoformat() not in existing]
    write(target, market)
    return target


