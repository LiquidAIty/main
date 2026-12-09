# Entity: Trading
# Relationship: Replays the chart's measured zones against the frozen Count baseline and retains actual sleeve reduction fills.

import argparse
from collections import defaultdict, deque
from dataclasses import replace
from functools import partial
from math import fsum
from unittest.mock import patch

from attribution_replays import CASES, REFERENCE
from candle_performance import daily
import dynamic_policy
import run

from app.python_models.quant_backtests import _read_report
from app.python_models.quant_study_policy import LIQUIDITY_HARVEST_ARMS, liquidity_harvest_decision
from app.python_models.trade_count import timestamp
from app.python_models.trading_chart_context import (
    LIQUIDITY_ATR_LENGTH, LIQUIDITY_WINDOWS, _structural_level, current_liquidity_intervals,
    measure_liquidity_intervals, supertrend,
)


AUTHORIZATION = {'missing-decision-evidence', 'immediate-count-not-renewed', 'renewed-target-at-or-below-native'}


def snapshots(ticker, feed, minimum_visits, *, sensitivity_distances=()):
    market = _read_report(run.ANNUAL, f'market/{ticker}-daily.json')['rows']
    sessions = {}
    for suffix in ('', '-holdout', '-annual-prefix'):
        archive = _read_report(run.ANNUAL, f'liquidity-aware-count/{ticker}-five-minute-liquidity-observations{suffix}.json') or {}
        if tuple(archive.get(key) for key in ('symbol', 'feed', 'sourceTimeframe', 'adjustment')) == (ticker, feed, '5Min', 'raw'):
            for day, rows in archive['sessions'].items():
                sessions.setdefault(day, rows)

    histories = {}
    nearby_history = deque(maxlen=60)
    snapshots = {}
    count = LIQUIDITY_WINDOWS['current']
    for index in range(count, len(market)):
        bar = market[index]
        cutoff = timestamp(bar['availableAfter'])
        frozen_at = timestamp(market[index - 1]['availableAfter'])
        current, selected = _structural_level(market[index-count:index], '1Day', count)
        if current['status'] != 'available':
            continue
        volatility = supertrend(selected, length=LIQUIDITY_ATR_LENGTH)
        atr = volatility['points'][-1]['atr'] if volatility['status'] == 'available' else None
        recent = [row for row in sessions.get(bar['session'], ()) if frozen_at < timestamp(row['availableAfter']) <= cutoff]
        if not recent or max(timestamp(row['availableAfter']) for row in recent) != cutoff:
            recent = []
        low, high = current['low'], current['high']
        floor = min((row['low'] for row in recent), default=low)
        ceiling = max((row['high'] for row in recent), default=high)
        intervals = current_liquidity_intervals(current, atr, floor, ceiling)
        boundaries = {row['id']: row['low'] if row['side']=='upper' else row['high'] for row in intervals}
        boundaries.update({'upper-breakout': high, 'lower-breakout': low})
        if atr is not None and 0 < atr < high-low and 'upper-harvest' in boundaries:
            upper_early, lower_early = high-.50*atr, low+.50*atr
            if upper_early < boundaries['upper-harvest'] and lower_early > boundaries['lower-harvest']:
                intervals += [
                    dict(id='upper-early', side='upper', low=upper_early, high=boundaries['upper-harvest']),
                    dict(id='lower-early', side='lower', low=boundaries['lower-harvest'], high=lower_early),
                ]
                boundaries.update({'upper-early': upper_early, 'lower-early': lower_early})
        measured = measure_liquidity_intervals(recent, intervals, include_visits=True)
        zones = {zone['id']:zone for zone in measured['candles']}
        nearby, nearby_prior = None, tuple(nearby_history)
        if sensitivity_distances and atr and atr>0 and recent:
            half = atr / 16
            nearby_rows = measure_liquidity_intervals(recent,[
                dict(id='nearby',side='upper',low=bar['close']-half,high=bar['close']+half),
            ],include_visits=True)['candles']
            if nearby_rows:
                nearby = nearby_rows[0]
                if nearby['occupiedIntervals'] >= minimum_visits and nearby['intensity'] > 0:
                    nearby_history.append(nearby['intensity'])
        aligned = {}
        for side, label, edge in ((1,'upper','high'),(-1,'lower','low')):
            levels = {}
            for location in ('early','harvest','liquidity','breakout'):
                key = f'{label}-{location}'
                zone = zones.get(key)
                history = histories.setdefault(key, deque(maxlen=60))
                levels[location] = (zone,boundaries.get(key),tuple(history))
                if zone and zone['occupiedIntervals'] >= minimum_visits and zone['intensity'] > 0:
                    history.append(zone['intensity'])
            if sensitivity_distances and atr and atr>0:
                anchor = high if side>0 else low
                levels.update({distance:anchor-side*distance*atr for distance in sensitivity_distances})
                levels['nearby'] = (nearby,nearby_prior,bar['close'])
            aligned[side] = (levels, bar[edge], frozen_at.isoformat())
        snapshots[cutoff] = aligned
    return snapshots, market


def run_variant(index, arm, policy, retained, reference, *, market_inputs=None, decision_rule=None,
                intraday_monitor=None):
    case = run.replay.WORKER_INPUTS['cases'][index]
    bundle = run.replay.WORKER_INPUTS
    bundle['profiles'][case['ticker']]['count'][arm] = bundle['profiles'][case['ticker']]['count'][run.BASE]
    bundle['fitnessWindows'][arm] = 7
    frozen = {
        row['cutoff']: row for row in reference['permissionDecisions'] if row.get('zonePermissions')
    }
    run.WORKER['dynamic'] = {case['ticker']: frozen if market_inputs is None else market_inputs}
    evaluate_permission = dynamic_policy.integrated_permission

    def retained_permission(row, side):
        if row.get('positionDirection') != ('long' if side>0 else 'short'):
            return dict(allowPyramid=False,allowVolatilityBoost=False,allowReversePyramid=True,
                        warningReasons=['missing-decision-evidence'],targetMultiplier=1.)
        return dict(row['zonePermissions'])

    def rule(cutoff, side, mark, profitable, count_exit, permission):
        zones, extreme, frozen_at = retained.get(timestamp(cutoff), {}).get(side, ({},None,None))
        critical = [reason for reason in permission.get('warningReasons',())
                    if market_inputs is not None or reason in AUTHORIZATION]
        decide = decision_rule or liquidity_harvest_decision
        decision = decide(policy,zones,side,extreme,profitable,
                                               count_exit=count_exit,critical=critical)
        return {**decision,'boundaryAsOf':frozen_at,'observedExtreme':extreme,'referencePrice':mark}

    with patch.object(dynamic_policy,'INTEGRATED',arm), \
         patch.object(dynamic_policy,'DYNAMIC_ARMS',(*dynamic_policy.DYNAMIC_ARMS,arm)), \
         patch.object(dynamic_policy,'HARVESTS',(*dynamic_policy.HARVESTS,arm)), \
         patch.object(dynamic_policy,'integrated_permission',retained_permission if market_inputs is None else evaluate_permission), \
         patch.object(run,'research_strategy',partial(run.research_strategy,harvest_rule=rule if policy else None,
                                                      intraday_monitor=intraday_monitor)):
        return run.run_arm((index,arm),persist=False)


def metrics(case, saved, market, capital, start):
    closes = {row['session']:row['close'] for row in market}
    positions = [*saved['positions'], *([saved['openPosition']] if saved.get('openPosition') else [])]
    equity = saved['equity']
    final_day = equity[-1]['session']
    count_orders = set(saved.get('countAddOrderIds', ()))
    close_sessions = {row['orderId']: row['session'] for position in positions for row in position['closes']}
    reductions = [{**row, 'session': close_sessions[row['orderId']]} for row in saved.get('reductions', ())
                  if row['orderId'] in close_sessions]
    reduction_orders = {row['orderId'] for row in reductions}
    observed_reductions = [row for row in reductions if row['session'] >= start]
    reductions_by_order = {row['orderId']: row for row in observed_reductions}
    events = defaultdict(list)
    realized = reinvestments = 0.
    missed = []
    for position in positions:
        timeline = []
        run.count_lots(position,count_orders,closes[final_day],reduction_orders,timeline=timeline)
        for event in timeline:
            events[event['time']].append(event)
        funded_again = False
        side = 1 if position['open']['side']=='buy' else -1
        for fill in sorted([*position['adds'],*position['closes']],key=lambda row:row['id']):
            if fill['orderId'] in reduction_orders:
                funded_again = True
                reduction = reductions_by_order.get(fill['orderId'])
                if reduction is not None:
                    native = next((row for row in position['closes'] if row['id']>fill['id'] and
                                   row['orderId'] not in reduction_orders),None)
                    later = native['price'] if native else closes[final_day]
                    missed.append(max(0.,side*(later-fill['price']))*reduction['quantity'])
            elif funded_again and fill['orderId'] in count_orders:
                if fill['session'] >= start:
                    reinvestments += 1
                funded_again = False

    closed = [position for position in saved['positions'] if position['closes'][-1]['session'] >= start]
    realized = saved.get('realized', fsum(position['pnl'] for position in saved['positions']))
    if start > equity[0]['session']:
        realized -= fsum(position['pnl'] for position in saved['positions'] if position not in closed)
        realized -= fsum(row['incrementalNet'] for row in reductions if row['session']<start and
                         any(any(fill['orderId']==row['orderId'] for fill in p['closes']) for p in closed))
    opening = next((row['equity'] for row in reversed(equity) if row['session']<start),capital)
    peak_equity, drawdown, exposure, peak_exposure = opening, 0., 0., 0.
    for day in equity:
        session = day['session']
        peak_day = exposure
        for event in sorted(events[session],key=lambda row:row['sequence']):
            exposure = event['native']+event['count']
            peak_day = max(peak_day,exposure)
        if session>=start:
            peak_exposure = max(peak_exposure,peak_day)
            peak_equity = max(peak_equity,day['equity'])
            drawdown = max(drawdown,peak_equity-day['equity'])
    marked = [row for row in daily(case,saved,saved.get('arm','native'),market,final_day,capital)
              if row['session']>=start]
    count_candles = fsum(row['countPeakPrincipal'] for row in marked)
    added = fsum(row['countNetCandle'] for row in marked)
    return dict(netRealized=realized,netMarked=equity[-1]['equity']-opening,countAddedProfit=added,
                realizedCountAdded=fsum(row['countRealizedCandle'] for row in marked),
                realizedHarvestProfit=fsum(r['incrementalNet'] for r in observed_reductions if r['incrementalNet']>0),
                protectiveResetNet=fsum(r['incrementalNet'] for r in observed_reductions if r['incrementalNet']<=0),
                releasedPrincipal=fsum(r['basis'] for r in observed_reductions),
                missedUpside=fsum(missed),peakCapitalExposure=peak_exposure,
                netCountPer1000DollarCandles=1000*added/count_candles if count_candles else None,
                drawdown=drawdown,worstTrade=min((p['pnl'] for p in closed),default=None),
                harvestFills=sum(r['incrementalNet']>0 for r in observed_reductions),
                protectiveResetFills=sum(r['incrementalNet']<=0 for r in observed_reductions),
                reinvestments=int(reinvestments),
                structuralFills=sum('structural-harvest' in r.get('liquidityEvidence',{}).get('reasons',()) for r in observed_reductions),
                pressureFills=sum('opposing-liquidity-pressure' in r.get('liquidityEvidence',{}).get('reasons',()) for r in observed_reductions))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--case',choices=CASES,required=True)
    parser.add_argument('--pressure-threshold',type=float,default=.10)
    parser.add_argument('--report-only',action='store_true')
    args = parser.parse_args()
    if not 0 < args.pressure_threshold <= 5:
        parser.error('Pressure threshold must be in (0, 5].')
    run.configure()
    bundle = run.replay.WORKER_INPUTS
    index,case = next((i,c) for i,c in enumerate(bundle['cases']) if f"{c['ticker']}/{c['bot']}"==args.case)
    data = _read_report(run.ANNUAL, 'scope.json')
    print('Saved-only matched cohort', args.case, bundle['sessions'][0], bundle['sessions'][-1], data['feed'],flush=True)
    if args.report_only:
        market = _read_report(run.ANNUAL, f"market/{case['ticker']}-daily.json")['rows']
    else:
        retained,market = snapshots(case['ticker'],data['feed'],LIQUIDITY_HARVEST_ARMS['B'].minimum_visits)
        print('Boundary sessions',len(retained),'with measured activity on',
              sum(any(level[0] for levels, _, _ in sides.values() for level in levels.values())
                  for sides in retained.values()),flush=True)
    reference = run.replay.read(run.series(case,REFERENCE))
    native = {key: case[key] for key in ('equity','positions','openPosition')}
    controls = [('Original',native), ('A',reference)]
    records = []

    def report(label, result):
        for period, start in (('full',bundle['sessions'][0]),('holdout','2026-08-01')):
            records.append(dict(arm=label,period=period,receipt=result.get('id',case['source']),
                                 **metrics(case,result,market,bundle['startingCapital'],start)))
        print(label,records[-2],records[-1],flush=True)

    for label,result in controls:
        report(label,result)
    for letter,policy in LIQUIDITY_HARVEST_ARMS.items():
        arm = f'current-zone-harvest-{letter.lower()}'
        settings = replace(policy,pressure_threshold=args.pressure_threshold)
        path = run.series(case,arm)
        if path.exists():
            result = run.replay.read(path)
            if result.get('liquidityPolicy') != vars(settings) or result.get('baselineReceipt') != reference['id']:
                raise ValueError(f'Saved arm settings differ for {path.name}.')
        elif args.report_only:
            continue
        else:
            result = run_variant(index,arm,settings,retained,reference)
            result['liquidityPolicy'] = vars(settings)
            result['liveEnabled'] = False
            result['baselineReceipt'] = reference['id']
            run.replay.write(path,result)
        report(letter,result)
    run.write_csv(f"current-zone-harvest-{case['ticker']}-{case['bot']}.csv",records)


if __name__ == '__main__':
    main()
