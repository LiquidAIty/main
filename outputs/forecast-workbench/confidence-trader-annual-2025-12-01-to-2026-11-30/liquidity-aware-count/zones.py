# Entity: Trading
# Relationship: Measures saved Kronos close-path events against causal price zones before selecting Count management experiments.

from collections import Counter, defaultdict
import csv
from itertools import islice
import json
from math import isfinite

import pandas as pd
from pandas_market_calendars import get_calendar

from market import ANNUAL, HERE, MARKETS
from app.python_models.trading_chart_context import (
    NEXT_TIMEFRAME, PROFILE_TIMEFRAME, profile_price_evidence, read_chart_context, volume_profile,
)
from app.python_models.workbench_bots import true_range_average

HORIZONS = (1, 2, 3, 5, 7)
FAMILIES = ('structure', 'volume', 'combined')
DAILY_WINDOW, WEEKLY_WINDOW, PROFILE_WINDOW, ATR_LENGTH = 20, 4, 20, 14


def write_csv(name, rows):
    with (HERE/name).open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def weekly_bars(daily):
    sessions = {row['session']:row for row in daily}
    first, last = daily[0]['session'], daily[-1]['session']
    schedule = get_calendar('NYSE').schedule(first, pd.Timestamp(last)+pd.Timedelta(days=7))
    for _, group in schedule.groupby(pd.Grouper(freq='W-FRI')):
        dates = [index.date().isoformat() for index in group.index]
        if dates and all(day in sessions for day in dates):
            bars = [sessions[day] for day in dates]
            yield dict(timestamp=bars[0]['timestamp'],availableAfter=bars[-1]['availableAfter'],
                       open=bars[0]['open'],close=bars[-1]['close'],volume=sum(b['volume'] for b in bars),
                       low=min(b['low'] for b in bars),high=max(b['high'] for b in bars))


def confirmed_pivots(bars,edge):
    extreme=max if edge=='high' else min
    for index in range(len(bars)-3,1,-1):
        window=[b[edge] for b in bars[index-2:index+3]]
        price=bars[index][edge]
        if price==extreme(window) and window.count(price)==1:
            yield price,bars[index+2]['availableAfter']


def confirmed_weekly_structure(weekly):
    levels=[]
    for edge in ('high','low'):
        latest=list(islice(confirmed_pivots(weekly[-52:],edge),2))
        if len(latest)==2 and latest[0][0]!=latest[1][0]:
            price,confirmed=latest[0]
            relation='higher' if price>latest[1][0] else 'lower'
            levels.append(dict(label=f'Confirmed weekly {relation} {edge}',low=price,high=price,
                               availableAfter=confirmed,dependencyGroup='structure'))
    return levels


def structural_levels(daily, weekly, ticker):
    cutoff = pd.Timestamp(daily[-1]['availableAfter'])
    assert all(pd.Timestamp(b['availableAfter'])<=cutoff for b in weekly)
    context = read_chart_context(daily,ticker,'1Day','sip',
                                 lambda interval,_cutoff: {'history':weekly} if interval=='1Week' else {},
                                 current_window=DAILY_WINDOW,higher_window=WEEKLY_WINDOW,
                                 profile_window=PROFILE_WINDOW,read_profile=False)
    levels = []
    for label in ('higher','current'):
        data = context[label]
        assert data['status']=='available'
        for edge in ('high','low'):
            levels.append(dict(label=f"{data['timeframe']} {edge}",low=data[edge],high=data[edge],
                               availableAfter=data['availableAfter'],dependencyGroup='structure'))
    # Use the last strict pivot on each side after two completed confirmation bars.
    pivots = daily[-2*DAILY_WINDOW:]
    for edge in ('high','low'):
        pivot=next(confirmed_pivots(pivots,edge),None)
        if pivot:
            price,confirmed=pivot
            levels.append(dict(label=f'Confirmed swing {edge}',low=price,high=price,
                               availableAfter=confirmed,dependencyGroup='structure'))
    return levels


def merge_levels(levels, atr):
    # One fixed research setting. Expand by 0.10 ATR on each side and union overlaps.
    ordered = sorted(levels,key=lambda row:(row['low'],row['high'],row['label']))
    zones = []
    for source in ordered:
        low, high = source['low']-.10*atr, source['high']+.10*atr
        if zones and low<=zones[-1]['high']:
            zones[-1]['high'] = max(zones[-1]['high'],high)
            zones[-1]['evidence'].append(source)
        else:
            zones.append(dict(low=low,high=high,evidence=[source]))
    return zones


def opposing_zone(zones, side, mark):
    if side==1:
        return next((zone for zone in zones if zone['high']>=mark),None)
    return next((zone for zone in reversed(zones) if zone['low']<=mark),None)


def path_event(sequence, zone, side, atr):
    if zone is None or any(price is None or not isfinite(price) for price in sequence):
        return None,None
    near, far = sorted((side*zone['low'],side*zone['high']))
    moved = [side*price for price in sequence]
    reached = next((i for i,close in enumerate(moved,1) if close>=near),None)
    if reached is None:
        return 'noContact',None
    # End-state definitions use a fixed 0.25 ATR buffer beyond either zone edge.
    if moved[-1]>=far+.25*atr:
        return 'continuation',reached
    if moved[-1]<=near-.25*atr:
        return 'rejection',reached
    return 'consolidation',reached


def sample_paths(ticker, agreement):
    daily = json.loads((ANNUAL/'market'/f'{ticker}-daily.json').read_bytes())['rows']
    hourly = json.loads((HERE/f'{ticker}-hourly.json').read_bytes())['sessions']
    map_close = {pd.Timestamp(row['timestamp']):row for row in daily}
    indices = {row['session']:i for i,row in enumerate(daily)}
    weekly = list(weekly_bars(daily))
    path = ANNUAL/'forecasts'/f'{ticker}-kronos-mini.ohlc.jsonl'
    with path.open(encoding='utf-8') as stream:
        forecasts = list(map(json.loads,stream))
    seen = set()
    for saved in forecasts:
        origin = pd.Timestamp(saved['studyIssue'])
        if origin not in agreement:
            continue
        assert origin not in seen and saved['status']=='complete'
        seen.add(origin)
        history = saved['history'][-1]
        end = indices[history['session']]
        prefix = daily[:end+1]
        mark = prefix[-1]['close']
        assert abs(mark-history['close'])<.005 and pd.Timestamp(prefix[-1]['availableAfter'])<=origin
        atr = true_range_average(prefix,ATR_LENGTH)
        structure = structural_levels(prefix,[w for w in weekly if pd.Timestamp(w['availableAfter'])<=origin],ticker)
        profile_days = [d['session'] for d in prefix[-PROFILE_WINDOW:]]
        volume_levels = None
        if all(day in hourly for day in profile_days):
            profile_bars = [bar for day in profile_days for bar in hourly[day]]
            assert all(pd.Timestamp(bar['availableAfter'])<=origin for bar in profile_bars)
            profile = profile_price_evidence(volume_profile(profile_bars))
            if profile['status']=='available':
                volume_levels = [{**row,'availableAfter':profile_bars[-1]['availableAfter']}
                                 for row in profile['levels']]
        forecasts_only, observed = [], []
        for step in saved['native']['countPath']:
            bar = map_close.get(pd.Timestamp(step['target']))
            forecasts_only.append(step.get('close'))
            observed.append(bar['close'] if bar and
                            pd.Timestamp(bar['availableAfter'])==pd.Timestamp(step['availableAfter']) else None)
        assert len(forecasts_only)==7
        level_sets = (structure, volume_levels, structure+volume_levels if volume_levels is not None else None)
        for family, levels in zip(FAMILIES,level_sets):
            for side in (1,-1):
                zone = opposing_zone(merge_levels(levels,atr),side,mark) if levels is not None else None
                near = (zone['low'] if side==1 else zone['high']) if zone else None
                for horizon in HORIZONS:
                    predicted, first = path_event(forecasts_only[:horizon],zone,side,atr)
                    actual, actual_first = path_event(observed[:horizon],zone,side,atr)
                    yield dict(ticker=ticker,origin=origin.isoformat(),session=agreement[origin]['session'],
                               side=side,family=family,horizon=horizon,agreement=agreement[origin]['agreement'],
                               profileAvailable=volume_levels is not None,zoneAvailable=zone is not None,
                               mark=mark,atr=atr,distanceATR=max(0.,side*(near-mark))/atr if zone else None,
                               zoneLow=zone['low'] if zone else None,zoneHigh=zone['high'] if zone else None,
                               zoneSources=json.dumps(zone['evidence'],separators=(',',':')) if zone else None,
                               predicted=predicted,predictedFirst=first,actual=actual,actualFirst=actual_first)
    assert seen==set(agreement)


def summarize(rows):
    groups = defaultdict(list)
    paired = Counter((r['ticker'],r['origin'],r['side'],r['horizon'])
                     for r in rows if r['predicted'] and r['actual'])
    for row in rows:
        market = row['ticker']
        gate = row['agreement']
        key = market,row['origin'],row['side'],row['horizon']
        for sample in ('available','paired'):
            if sample=='paired' and paired[key]!=len(FAMILIES):
                continue
            for ticker in (market,'ALL'):
                for agreement in ('all',gate):
                    groups[ticker,row['family'],row['horizon'],sample,agreement].append(row)
    for (ticker,family,horizon,sample,agreement), group in sorted(groups.items()):
        resolved = [r for r in group if r['predicted'] and r['actual']]
        correct = sum(r['predicted']==r['actual'] for r in resolved)
        baseline = max(Counter(r['actual'] for r in resolved).values(),default=0)
        for event in ('touch','rejection','consolidation','continuation'):
            def matches(value):
                return (value!='noContact') if event=='touch' else value==event
            true = sum(matches(r['actual']) for r in resolved)
            alerts = sum(matches(r['predicted']) for r in resolved)
            hits = sum(matches(r['actual']) and matches(r['predicted']) for r in resolved)
            yield dict(ticker=ticker,family=family,horizon=horizon,sample=sample,agreement=agreement,
                       event=event,total=len(group),eligible=len(resolved),actualEvents=true,forecastEvents=alerts,
                       correctEvents=hits,baseRate=true/len(resolved) if resolved else None,
                       precision=hits/alerts if alerts else None,recall=hits/true if true else None,
                       exactAccuracy=correct/len(resolved) if resolved else None,
                       majorityAccuracy=baseline/len(resolved) if resolved else None)


def main():
    assert (NEXT_TIMEFRAME['1Day'],PROFILE_TIMEFRAME['1Day'])==('1Week','1Hour')
    with (ANNUAL/'standardized-kronos-count'/'agreement-origins.csv').open(encoding='utf-8-sig') as stream:
        agreement = [r for r in csv.DictReader(stream) if r['fitness']=='7' and r['lead']=='1']
    rows = [row for ticker in MARKETS for row in sample_paths(
        ticker,{pd.Timestamp(r['origin']):r for r in agreement if r['ticker']==ticker})]
    assert len(rows)==753*len(FAMILIES)*2*len(HORIZONS)
    write_csv('zone-event-origins.csv',rows)
    write_csv('zone-event-accuracy.csv',list(summarize(rows)))
    print(len(rows),'event rows from',len(agreement),'distinct ticker and forecast origin pairs',flush=True)


if __name__=='__main__':
    main()
