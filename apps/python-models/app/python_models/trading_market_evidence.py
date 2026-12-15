# Entity: Trading
# Relationship: Pairs underlying stock readings with listed option quotes, path indicators and price levels from dated interest and equity trades.

from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from math import isfinite

from app.python_models import alpaca_market_data as alpaca
from app.python_models.trading_forecast import _prepare_history, _read_completed_pool, _timestamp


def option_levels(symbol, close, session):
    first, last = session, session + timedelta(days=7)
    source = alpaca.read_option_open_interest(alpaca.AlpacaInstrumentRef(symbol),
        strike_low=round(close * .9, 2), strike_high=round(close * 1.1, 2),
        first_expiration=first.isoformat(), last_expiration=last.isoformat())
    if source['status'] != 'available':
        return dict(status='unavailable', reason=source.get('reason') or 'No complete option contract window.', levels=[])
    groups = defaultdict(list)
    seen = set()
    for row in source['rows']:
        try:
            observed, expiration = date.fromisoformat(row['open_interest_date']), date.fromisoformat(row['expiration_date'])
            interest, strike, multiplier = int(row['open_interest']), float(row['strike_price']), int(row['multiplier'])
            side, contract = row['type'], row['symbol']
            if (row['underlying_symbol'] != symbol or not isfinite(strike) or not .9*close-.01 <= strike <= 1.1*close+.01
                    or not first <= expiration <= last or not session-timedelta(days=7) <= observed <= session
                    or interest <= 0 or multiplier <= 0 or side not in ('call','put') or contract in seen):
                continue
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        seen.add(contract)
        groups[side,strike].append(dict(contract=contract, expires=expiration.isoformat(),
                      observedOn=observed.isoformat(), openInterest=interest, multiplier=multiplier))
    # A high-gamma strike can sit outside the biggest interest concentrations.
    contracts = [row for rows in groups.values() for row in rows]
    for offset in range(0,len(contracts),100):
        batch=contracts[offset:offset+100]
        snapshots=alpaca.read_indicative_option_snapshots([row['contract'] for row in batch])
        for row in batch:
            native=snapshots['rows'].get(row['contract'])
            if isinstance(native, dict):
                row.update(_option_snapshot_fields(row, native, close, snapshots['fetchedAt']))
    candidates = defaultdict(list)
    for (side,strike),rows in groups.items():
        level=dict(label=f'{side.title()} open interest', low=strike, high=strike, price=strike,
                   openInterest=sum(row['openInterest'] for row in rows), contributors=rows,
                   dependencyGroup='options-positioning', quality='published-dated-interest')
        magnitudes = [row['grossGammaUsdPer1pct'] for row in rows if 'grossGammaUsdPer1pct' in row]
        if magnitudes:
            level.update(grossGammaUsdPer1pct=sum(magnitudes), gammaCoverage=len(magnitudes))
        candidates[side].append(level)
    levels, gamma_levels = [], []
    for side in ('call','put'):
        levels.extend(sorted(candidates[side],key=lambda r:(-r['openInterest'],r['price']))[:2])
        covered=[r for r in candidates[side] if r.get('grossGammaUsdPer1pct',0)>0]
        for level in sorted(covered,key=lambda r:(-r['grossGammaUsdPer1pct'],r['price']))[:2]:
            gamma_levels.append(dict(level,label=side.title()+' gross gamma',quality='indicative-unsigned'))
    return dict(status='available' if levels else 'unavailable', levels=levels, fetchedAt=source['fetchedAt'],
        gammaLevels=gamma_levels, gammaContracts=len(contracts),
        gammaObserved=sum('grossGammaUsdPer1pct' in r for r in contracts),
        zeroGamma=None, dealerPositioning='unavailable',
        reason=None if levels else 'No dated positive interest matched the underlying, strike or expiration window.',
        method='Top strikes by published call or put open interest, within 10% of spot and seven calendar days.',
        gammaMethod=('Largest indicative gross gamma estimates per 1% move, within 10% of spot and seven days. '
                     'Dealer direction and zero gamma are unknown.'),
        provider='Alpaca paper option contracts', expiryThrough=last.isoformat())


def _option_snapshot_fields(contract, snapshot, close, fetched):
    fields = {}
    try:
        quote_time = _timestamp(snapshot['latestQuote']['t'])
        available = _timestamp(fetched)
    except (KeyError, TypeError, ValueError):
        return fields
    if quote_time > available or available-quote_time > timedelta(days=4):
        return fields
    fields.update(snapshotFeed='indicative', latestQuoteAt=quote_time.isoformat(), snapshotFetchedAt=fetched)
    iv = snapshot.get('impliedVolatility')
    if type(iv) in (float, int) and isfinite(iv) and iv > 0:
        fields['impliedVolatility'] = iv
    daily = snapshot.get('dailyBar') or {}
    if isinstance(daily, dict) and type(daily.get('v')) is int and daily['v'] >= 0 and daily.get('t'):
        fields.update(optionVolume=daily['v'], optionVolumeBar=daily['t'])
    greeks = snapshot.get('greeks')
    for name in ('delta', 'gamma', 'theta', 'vega'):
        value = greeks.get(name) if isinstance(greeks, dict) else None
        if type(value) in (float, int) and isfinite(value):
            fields[name] = value
    gamma = greeks.get('gamma') if isinstance(greeks, dict) else None
    interest = contract.get('openInterest')
    if interest is not None and type(gamma) in (float, int) and isfinite(gamma) and gamma >= 0:
        magnitude = gamma * interest * contract['multiplier'] * close**2 * .01
        if isfinite(magnitude):
            fields.update(gamma=gamma, grossGammaUsdPer1pct=magnitude)
    return fields


def option_underlying(symbol: str) -> tuple[dict | None, str | None]:
    cutoff = _timestamp(datetime.now(timezone.utc))
    bars = _read_completed_pool(symbol, '1Day', cutoff - timedelta(days=21), cutoff, 1)
    if bars.status != 'available':
        return None, None
    history, _ = _prepare_history(bars, cutoff, 1)
    return (history[-1], bars.feed) if history else (None, None)


def option_chain(symbol: str, close: float, session: date, expiry: date | None = None) -> dict:
    """Read a bounded near-the-money chain without inferring quotes from contract metadata."""
    # Cover a 64-session forecast including exchange holidays. Only the selected expiry is priced.
    distant=expiry is not None and 180<=(expiry-session).days<=365
    last = expiry if distant else session + timedelta(days=100)
    if expiry is not None and not session <= expiry <= last:
        raise ValueError('Expiration must be within the next 100 calendar days.')
    source = alpaca.read_option_open_interest(alpaca.AlpacaInstrumentRef(symbol),
        strike_low=round(close * (.5 if distant else .9), 2), strike_high=round(close * 1.1, 2),
        first_expiration=(expiry if distant else session).isoformat(), last_expiration=last.isoformat(), deliverables=True,
        page_size=500, page_budget=60)
    contracts = {}
    for row in source.get('rows', []):
        try:
            expiration = date.fromisoformat(row['expiration_date'])
            contract, right = row['symbol'], row['type']
            strike, multiplier = float(row['strike_price']), int(row['multiplier'])
            if (row['underlying_symbol'] != symbol or not session <= expiration <= last
                    or right not in ('call', 'put') or not contract.isascii() or not contract.isalnum()
                    or not isfinite(strike) or not (.5 if distant else .9) * close - .01 <= strike <= 1.1 * close + .01
                    or strike <= 0 or multiplier <= 0):
                continue
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            continue
        item = dict(contract=contract, right=right, expiry=expiration.isoformat(), strike=strike,
                    multiplier=multiplier, style=row.get('style'), deliverables=row.get('deliverables'),
                    rootSymbol=row.get('root_symbol'))
        try:
            observed = date.fromisoformat(row['open_interest_date'])
            interest = int(row['open_interest'])
            if session - timedelta(days=7) <= observed <= session and interest >= 0:
                item.update(openInterest=interest, observedOn=observed.isoformat())
        except (KeyError, TypeError, ValueError):
            pass
        contracts[contract] = item

    expirations = sorted({row['expiry'] for row in contracts.values()})
    selected = expiry.isoformat() if expiry else (expirations[0] if expirations else None)
    matching = [row for row in contracts.values() if row['expiry'] == selected]
    if distant:matching=[r for r in matching if r['right']=='call' and r['strike']<close]
    rows = sorted(matching, key=lambda row: (abs(row['strike'] - close), row['contract']))[:100]
    snapshots = alpaca.read_indicative_option_snapshots([row['contract'] for row in rows]) if rows else {}
    for row in rows:
        snapshot = snapshots.get('rows', {}).get(row['contract'])
        if not isinstance(snapshot, dict):
            continue
        fields = _option_snapshot_fields(row, snapshot, close, snapshots['fetchedAt'])
        for key in ('latestQuoteAt', 'snapshotFetchedAt', 'impliedVolatility', 'optionVolume', 'optionVolumeBar',
                    'delta', 'gamma', 'theta', 'vega', 'grossGammaUsdPer1pct'):
            if key in fields:
                row[key] = fields[key]
        if 'latestQuoteAt' not in fields:
            continue
        trade=snapshot.get('latestTrade') or {}
        if isinstance(trade,dict) and type(trade.get('p')) in (float,int) and isfinite(trade['p']) and trade['p']>0:
            row.update(last=trade['p'],lastTradeAt=trade.get('t'))
        bid, ask = snapshot['latestQuote'].get('bp'), snapshot['latestQuote'].get('ap')
        if (type(bid) in (int, float) and type(ask) in (int, float)
                and isfinite(bid) and isfinite(ask) and 0 <= bid <= ask and ask > 0):
            row.update(bid=bid, ask=ask)
            row.update(bidExchange=snapshot['latestQuote'].get('bx'), askExchange=snapshot['latestQuote'].get('ax'))
            for name, field in (('bidSize', 'bs'), ('askSize', 'as')):
                size = snapshot['latestQuote'].get(field)
                if type(size) is int and size >= 0:
                    row[name] = size
    return dict(symbol=symbol, underlyingPrice=close, provider='Alpaca', quoteFeed='indicative',
                expirations=expirations, expiry=selected, contracts=sorted(rows, key=lambda row: (row['strike'], row['right'])),
                limited=len(rows) < len(matching), status='available' if rows else 'unavailable',
                reason=None if rows else source.get('reason') or 'No near-the-money contracts for this expiration.')


def option_workbench_candidates(project, deck, card, symbol, *, expiry=None, forecast_id=None,
                                target=None,risk=None,width=None,long_expiry=None,fees=0.):
    """Return listed research candidates and only the holdings this saved Card can observe."""
    from zoneinfo import ZoneInfo
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_evidence import require_evidence_card
    from app.python_models.trading_contract import TradingBoundaryError
    from app.python_models.count_condor import strategy_library
    from app.python_models.trading_ticker_lifecycle import ticker_status
    from app.python_models.forecast_components import current_forecast_grants

    symbol = symbol.strip().upper()
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority=require_evidence_card(cursor,project,deck,card,(*current_forecast_grants(),'trading.options_candidates',
                              'trading.options_get_chain','trading.read_execution'))
        from app.python_models.portfolio_option_drafts import drafts
        plans=drafts(cursor,project,deck,symbol)
        forecasts=[]
        if authority['runtime_profile']=='quant-analyst':
            cursor.execute("""SELECT forecast_id,payload->>'component' AS label,payload->>'cutoff' AS cutoff,
                payload->'targets' AS targets FROM ag_catalog.trading_forecasts
                WHERE project_id=%s AND deck_id=%s AND card_id=%s AND payload->>'status'='complete'
                AND payload#>>'{marketData,symbol}'=%s AND payload#>>'{marketData,timeframe}'='1Day'
                AND payload->>'component' LIKE 'kronos-%%' AND payload ? 'targets'
                ORDER BY created_at DESC LIMIT 24""",(project,deck,card,symbol))
            forecasts=[dict(id=str(r['forecast_id']),label=r['label'],targets=r['targets'],cutoff=r['cutoff'])
                       for r in cursor.fetchall() if r['targets'] and r['cutoff']]
    try:
        ticker=ticker_status(project,deck,card,symbol)
    except TradingBoundaryError as error:
        ticker={'holdings':{'status':'unavailable','reason':str(error)},'optionPositions':[]}
    holdings=ticker['holdings']
    counts=[]
    if ticker.get('tickerId'):
        with connect_postgres() as connection,connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("""SELECT item#>'{forecastInputs,countEvidence}' AS evidence
                FROM ag_catalog.trading_ticker_mandates m CROSS JOIN LATERAL jsonb_array_elements(m.assignments) item
                WHERE project_id=%s AND deck_id=%s AND ticker_id=%s AND item#>'{forecastInputs,countEvidence}' IS NOT NULL""",
                           (project,deck,ticker['tickerId']))
            for row in cursor.fetchall():
                e=row['evidence'] or {}
                if e.get('cutoff') and e.get('directionalCount') is not None:
                    summary={k:e.get(k) for k in ('cutoff','availableAfter','timeframe','directionalCount','kronosImmediateContribution',
                                                  'kronosFutureContribution','investmentCount')}
                    summary['fitness']=[dict(model=v.get('component'),fit=v.get('fitFactor')) for v in e.get('votes',[])]
                    counts.append(summary)
    bar,feed=option_underlying(symbol)
    session=datetime.now(ZoneInfo('America/New_York')).date()
    chain = (option_chain(symbol,bar['close'],session,expiry) if bar else
             dict(symbol=symbol,status='unavailable',reason='No completed underlying candle.',expirations=[],contracts=[]))
    from app.python_models.option_signals import structures,projections,readings
    from app.python_models.observed_trend import price_chart_indicators
    cloud=None
    projected={}
    history=[]
    if bar and bar.get('timestamp'):
        cutoff=_timestamp(datetime.now(timezone.utc))
        source=_read_completed_pool(symbol,'1Day',cutoff-timedelta(days=500),cutoff,250)
        if source.status=='available':
            history,_=_prepare_history(source,cutoff,250,require_full_window=False)
    if forecast_id:
        from app.python_models.option_vintages import attach_saved_cloud
        from app.python_models.trading_forecast_store import read_forecasts
        forecast=read_forecasts(project,deck,card,forecast_id)
        if forecast.get('marketData',{}).get('symbol') != symbol:
            raise TradingBoundaryError('The selected forecast must belong to the underlying.')
        cloud=attach_saved_cloud(project,deck,card,forecast)
        if forecast.get('history'):
            projected=projections(forecast['history'],forecast.get('native',{}).get('candles',{}).get('samplePaths',[]))
    from pandas_market_calendars import get_calendar
    now=datetime.now(timezone.utc)
    hours=get_calendar('NYSE').schedule(start_date=session,end_date=session)
    opened=not hours.empty and hours.iloc[0].market_open<=now<hours.iloc[0].market_close
    far=option_chain(symbol,bar['close'],session,long_expiry) if bar and long_expiry and target else None
    count=max(counts,key=lambda e:e['cutoff'],default=None)
    memory=((forecast.get('chartContext') or {}).get('liquidity') or {}).get('marketMemory') if forecast_id else None
    if memory and history and memory.get('cutoff')!=history[-1].get('availableAfter'):memory=None
    observed=readings(history) if history else []
    extra=structures(dict(chain,session=session,symbol=symbol,holdings=holdings,memory=memory),history,projected,count,
                     target=target,risk=risk,width=width,far=far,fees=fees,observed=observed)
    indicators=None
    if history:
        trend=price_chart_indicators(history)
        if trend:
            native=observed[-1] or {}
            indicators={key:trend[-1][key] for key in ('timestamp','macd','macdSignal','vwap','vwapAnchorTimestamp')}
            indicators.update(rsi=native.get('rsi'),signal=native.get('signal'))
    return dict(chain,underlyingAsOf=bar['availableAfter'] if bar else None,underlyingFeed=feed,
                underlyingIndicators=indicators,
                forecastIndicators=projected.get('ranges',[]),longContracts=(far or {}).get('contracts',[]),
                marketStatus='Regular session' if opened else 'Closed',plans=plans,forecasts=forecasts,
                confidenceCount=max(counts,key=lambda e:e['cutoff'],default=None),
                holdings=holdings,tickerId=ticker.get('tickerId'),optionPositions=ticker['optionPositions'],
                strategies=strategy_library(chain,session,cloud,holdings=holdings)+extra)



def candle_tape(symbol, feed, start, end):
    start, end = _timestamp(start), _timestamp(end)
    if end <= start or end-start > timedelta(hours=1):
        return dict(status='unavailable', reason='Trade and quote evidence is bounded to one completed candle of at most one hour.')
    # A short quote prefix allows trades near the candle open to use a known prior quote.
    tape = alpaca.read_equity_tape(alpaca.AlpacaInstrumentRef(symbol),
        start=(start-timedelta(seconds=2)).isoformat(), end=end.isoformat(), feed=feed)
    if tape['trades']['status'] != 'available':
        return dict(status='unavailable', reason=tape['trades'].get('reason') or 'No complete trades for this candle.')
    quotes = {}
    if tape['quotes']['status']=='available':
        for q in tape['quotes']['rows']:
            try:
                stamp, bid, ask = _timestamp(q['t']), float(q['bp']), float(q['ap'])
                if stamp in quotes:
                    quotes[stamp] = None  # Equal-time quote ordering is ambiguous.
                else:
                    quotes[stamp] = ((bid, ask) if 0 < bid < ask and isfinite(ask)
                                     and q.get('c') in (None, [], ['R']) else None)
            except (KeyError, TypeError, ValueError):
                continue
    times = sorted(quotes)
    bins, seen = defaultdict(lambda: dict(volume=0.,buy=0.,sell=0.,unclassified=0.)), set()
    for trade in tape['trades']['rows']:
        try:
            stamp, price, size = _timestamp(trade['t']), float(trade['p']), float(trade['s'])
            key = (trade['x'], trade['i'], stamp)
            if (not start <= stamp < end or key in seen or not isfinite(price) or not isfinite(size)
                    or price <= 0 or size <= 0 or not trade.get('c')
                    or not set(trade['c']).issubset({' ', '@', 'I', 'F'})):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        seen.add(key)
        row = bins[price]
        row['volume'] += size
        index = bisect_left(times, stamp)-1
        side = 'unclassified'
        if index >= 0 and stamp-times[index] <= timedelta(seconds=2) and (quote := quotes[times[index]]):
            side = 'buy' if price >= quote[1] else 'sell' if price <= quote[0] else 'unclassified'
        row[side] += size
    if not bins:
        return dict(status='unavailable', reason='No eligible regular, odd-lot or sweep trades in this candle.')
    totals = {key:sum(row[key] for row in bins.values()) for key in ('volume','buy','sell','unclassified')}
    coverage = (totals['buy']+totals['sell']) / totals['volume']
    footprint = [dict(price=p,**b) for p,b in sorted(bins.items(), key=lambda pair: (-pair[1]['volume'],pair[0]))[:30]]
    return dict(status='available', method='Eligible regular, odd-lot and sweep trades at reported prices. Side inferred from a strictly earlier, '
                'same-feed uncrossed quote no more than two seconds old. Mid-spread prints are unclassified.',
                feed=feed, start=start.isoformat(), cutoff=end.isoformat(), observedTrades=len(seen), totals=totals,
                delta=totals['buy']-totals['sell'] if coverage else None, classifiedShare=coverage,
                footprint=footprint, priceCount=len(bins), fetchedAt=tape['trades'].get('fetchedAt'))
