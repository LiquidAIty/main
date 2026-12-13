# Entity: Trading
# Relationship: Aligns immutable daily Kronos paths by target session and measures their range reliability using only resolved observations.

from collections import defaultdict
from datetime import date, datetime, timedelta
from math import fsum, isfinite, log, sqrt
from statistics import fmean, median, stdev
from zoneinfo import ZoneInfo


def _time(value):
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else None


def _valid(row):
    prices = [row.get(key) for key in ('low', 'open', 'close', 'high')]
    return (row.get('valid') is not False
            and all(type(p) in (float, int) and isfinite(p) and p > 0 for p in prices)
            and prices[0] <= min(prices[1:3]) <= max(prices[1:3]) <= prices[3])


def _quantile(pairs, q):
    ordered = sorted(pairs)
    threshold = q * fsum(w for _, w in ordered)
    mass = 0.
    for value, weight in ordered:
        mass += weight
        if mass >= threshold:
            return value
    return ordered[-1][0]


def _score(points, actual, spot):
    closes = sorted(row['close'] for row in points)
    count = len(closes)
    # Empirical CRPS in price units, using the sorted-sample identity for pairwise distances.
    crps = fmean(abs(x - actual['close']) for x in closes) - fsum(
        (2*i-count+1)*x for i, x in enumerate(closes)) / (count*count)
    lower, upper = (_quantile([(x, 1.) for x in closes], q) for q in (.1, .9))
    hi, lo = (median(row[field] for row in points) for field in ('high', 'low'))
    return dict(crps=crps, highError=hi-actual['high'], lowError=lo-actual['low'],
                upperCovered=actual['high'] <= hi, lowerCovered=actual['low'] >= lo,
                covered=lower <= actual['close'] <= upper, width=upper-lower,
                tail=actual['close'] < lower or actual['close'] > upper,
                volatilityError=(log(hi/lo) - log(actual['high']/actual['low'])) / sqrt(4*log(2)),
                correct=(median(closes)-spot)*(actual['close']-spot) > 0,
                loss=(crps + abs(hi-actual['high']) + abs(lo-actual['low'])) / spot)


def _bins(history, row):
    # Ticker, model and native timeframe are fixed before this function is called.
    matched = [item for item in history if item['lead'] == row['lead']]
    exact = [item for item in matched if item['weekday'] == row['weekday'] and item['regime'] == row['regime']]
    if not matched:
        return None
    fallback = fmean(item['loss'] for item in matched)
    loss = (fsum(item['loss'] for item in exact) + 3 * fallback) / (len(exact) + 3)
    accuracy = (sum(item['correct'] for item in exact) + 3*fmean(item['correct'] for item in matched)) / (len(exact)+3)
    return [loss, len(exact), len(matched), row['weekday'], row['regime'], row['lead'], row['witching'], accuracy]


def _reliability(resolved, targets):
    from sklearn.ensemble import HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits

    features, outcomes, weights = [], [], []
    # The entire target session is one observation cluster, even with many overlapping origins.
    counts = defaultdict(int)
    by_lead = defaultdict(list)
    for row in resolved:
        counts[row['date']] += 1
        by_lead[row['lead']].append(row)
    for row in resolved:
        prior = [r for r in by_lead[row['lead']] if r['resolvedAt'] <= row['issuedAt'] and r['date'] < row['date']]
        stats = _bins(prior, row)
        if stats:
            features.append(stats)
            outcomes.append(row['loss'])
            weights.append(1/counts[row['date']])
    binned = [(row, _bins(by_lead[row['lead']], row)) for row in targets]
    ready = [(row, x) for row, x in binned if x and x[2] >= 3]
    for row, stats in ready:
        row['rangeLoss'] = stats[0]
        row['directionalEdge'] = max(0., 2*stats[-1]-1)
        row['resolvedSamples'] = stats[2]
    if len(counts) >= 20 and len(features) >= 20 and ready:
        # Fit only on as-issued bins. A regression on range loss is independent of directional edge.
        with threadpool_limits(limits=1):
            model = HistGradientBoostingRegressor(max_iter=20, max_leaf_nodes=7, min_samples_leaf=10,
                                                   early_stopping=False, random_state=0)
            model.fit(features, outcomes, sample_weight=weights)
            predictions = model.predict([stats for _, stats in ready])
        for (row, stats), prediction in zip(ready, predictions, strict=True):
            row['rangeLoss'] = (stats[0] + max(0., float(prediction))) / 2
        return 'binned and boosted'
    return 'binned' if ready else 'unweighted · insufficient resolved history'


def _regime(bars):
    closes = [bar['close'] for bar in bars[-21:]]
    if len(closes) < 21:
        return -1
    moves = [abs(log(b/a)) for a, b in zip(closes, closes[1:])]
    return int(fmean(moves[-5:]) > fmean(moves))


def build_cloud(anchor, vintages):
    """Use the selected forecast as the as-of boundary. Never persist a calibrated result into a raw forecast."""
    cutoff = _time(anchor.get('cutoff'))
    as_of = _time(anchor.get('issuedAt') or anchor.get('generatedAt'))
    if not cutoff or not as_of or as_of < cutoff or anchor.get('evidenceMode') == 'reconstructed':
        return None
    history = [bar for bar in anchor.get('history', []) if _valid(bar) and _time(bar.get('availableAfter'))
               and _time(bar['availableAfter']) <= cutoff]
    if not history:
        return None
    history.sort(key=lambda r: r['availableAfter'])
    observed = {bar['timestamp'][:10]: bar for bar in history[-64:]}
    targets = {stamp[:10]: stamp for stamp in anchor.get('targets', [])[:64]}
    if not targets:
        return None
    from app.python_models.trading_forecast import _bar_windows, _timestamp
    first = _timestamp(observed[min(observed)]['timestamp']) - timedelta(days=7)
    last = _timestamp(targets[max(targets)]) + timedelta(days=7)
    sessions = [label.date() for label, _ in _bar_windows(first, last, '1Day')]
    expiries = set()
    for year, month in {(d.year, d.month) for d in sessions if d.month in (3, 6, 9, 12)}:
        third = date(year, month, 15)
        friday = third + timedelta(days=(4-third.weekday()) % 7)
        candidates = [d for d in sessions if friday-timedelta(days=4) <= d <= friday]
        if candidates and friday <= last.date():
            expiries.add(max(candidates))
    records, future, used = [], [], set()
    for vintage in [anchor, *vintages]:
        issued = _time(vintage.get('issuedAt') or vintage.get('generatedAt'))
        origin = _time(vintage.get('cutoff'))
        market = vintage.get('marketData', {})
        if (not issued or not origin or origin > cutoff or not origin <= issued <= as_of or origin.date() in used
                or vintage.get('evidenceMode') == 'reconstructed' or vintage.get('status') != 'complete'
                or vintage.get('component') != anchor['component']
                or any(market.get(k) != anchor['marketData'].get(k) for k in ('symbol','timeframe','feed','adjustment'))):
            continue
        candles = (vintage.get('native') or {}).get('candles') or {}
        paths = candles.get('samplePaths') or []
        past = [row for row in vintage.get('history', []) if _valid(row) and _time(row.get('availableAfter'))
                and _time(row['availableAfter']) <= origin]
        if not paths or not past:
            continue
        used.add(origin.date())
        samples = defaultdict(list)
        for path_id, path in enumerate(paths):
            seen = set()
            for cell in path.get('points', []):
                lead = cell.get('step')
                if type(lead) is not int or lead in seen or not 1 <= lead <= min(64,len(vintage['targets'])):
                    continue
                day = vintage['targets'][lead-1][:10]
                opening = datetime.fromisoformat(day + 'T09:30:00').replace(tzinfo=ZoneInfo('America/New_York'))
                if cell.get('timestamp', '')[:10] != day or not _valid(cell) or issued >= opening:
                    continue
                seen.add(lead)
                samples[lead, day].append({**{k:cell[k] for k in ('open','high','low','close')}, 'sample':path_id})
        regime = _regime(past)
        for (lead, day), points in samples.items():
            target_day = date.fromisoformat(day)
            row = dict(date=day, lead=lead, weekday=target_day.weekday(), regime=regime,
                       witching=int(target_day in expiries), origin=origin.isoformat(), issuedAt=issued.isoformat(),
                       forecastId=vintage.get('forecastId'), seed=(candles.get('parameters') or {}).get('seed'))
            if day in observed:
                actual = observed[day]
                records.append({**row, **_score(points, actual, past[-1]['close']),
                                'actual':actual, 'resolvedAt':actual['availableAfter']})
            elif day in targets:
                future.append({**row, 'samples':points})
    if not future:
        return None
    for row in records:
        row['resolvedAt'] = _time(row['resolvedAt'])
        row['issuedAt'] = _time(row['issuedAt'])
    method = _reliability(records, future)
    closes = [r['close'] for r in history[-64:]]
    returns = [log(b/a) for a, b in zip(closes, closes[1:])]
    cloud = []
    for lead, (day, timestamp) in enumerate(targets.items(), 1):
        origins = [r for r in future if r['date'] == day]
        if not origins:
            continue
        trained = [row['rangeLoss'] for row in origins if 'rangeLoss' in row]
        typical = median(trained) if trained else 1.
        scores = [1 / max(1e-9, typical + r.get('rangeLoss', typical)) for r in origins]
        prices, all_prices = [], []
        for row, score in zip(origins, scores, strict=True):
            weight = score/fsum(scores)
            row['weight'] = weight
            points = row['samples']
            row.update({k:median(p[k] for p in points) for k in ('open','high','low','close')})
            prices.extend((p['close'], weight / len(points)) for p in points)
            all_prices.extend((p['close'], 1/len(points)) for p in points)
        avg = fsum(p*w for p,w in prices)
        historical = [(closes[-1]*closes[i]/closes[i-lead],1.) for i in range(lead,len(closes))]
        cloud.append(dict(date=day, timestamp=timestamp, lead=lead, origins=origins, calibratedOrigins=len(trained),
            effectiveOrigins=1 / fsum(row['weight']**2 for row in origins),
            median=_quantile(prices,.5), p10=_quantile(prices,.1), p90=_quantile(prices,.9),
            p25=_quantile(prices,.25), p75=_quantile(prices,.75),
            outerLow=min(p['low'] for r in origins for p in r['samples']),
            outerHigh=max(p['high'] for r in origins for p in r['samples']),
            dispersion=sqrt(fsum(w*(p-avg)**2 for p,w in prices)),
            unweighted=[_quantile(all_prices,q) for q in (.1,.9)],
            empirical=[_quantile(historical,q) for q in (.1,.9)] if historical else None,
            persistence=closes[-1], realizedMove=closes[-1]*stdev(returns)*sqrt(lead) if len(returns)>1 else None))
    for row in records:
        row['issuedAt'] = row['issuedAt'].isoformat()
        row['resolvedAt'] = row['resolvedAt'].isoformat()
    return dict(targets=cloud, calibration=method, trainingSessions=len({r['date'] for r in records}),
                resolved=records, symbol=anchor['marketData']['symbol'], asOf=as_of.isoformat())


def attach_saved_cloud(project, deck, card, forecast):
    """Only read the authenticated Card's matching saved daily vintages. No inference per contract."""
    from app.python_models.postgres import connect_postgres
    market = forecast.get('marketData') or {}
    candles = (forecast.get('native') or {}).get('candles') or {}
    if (market.get('timeframe') != '1Day' or not candles.get('samplePaths')
            or forecast.get('component') not in ('kronos-mini.ohlc','kronos-base.ohlc')):
        return None
    with connect_postgres() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT DISTINCT ON (left(payload->>'cutoff',10)) payload
            FROM ag_catalog.trading_forecasts
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND payload->>'component'=%s
              AND payload->'marketData'->>'symbol'=%s AND payload->'marketData'->>'timeframe'='1Day'
              AND payload->'marketData'->>'feed'=%s AND payload->>'status'='complete'
              AND payload->>'evidenceMode' IS DISTINCT FROM 'reconstructed'
              AND left(payload->>'cutoff',10) < %s AND payload->'native'->'candles' ? 'samplePaths'
            ORDER BY left(payload->>'cutoff',10) DESC, created_at, forecast_id LIMIT 127
        """, (project, deck, card, forecast['component'], market['symbol'], market.get('feed'), forecast['cutoff'][:10]))
        cloud = build_cloud(forecast, [row[0] for row in cursor.fetchall()])
    if cloud and candles.get('chart'):
        candles['chart']['cloud'] = cloud
    return cloud
