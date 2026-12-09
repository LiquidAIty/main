# Entity: Trading
# Relationship: Projects saved Quant simulations, retained forecast evidence, and the attached study into Backtests and its candle replay.

import gzip
import json
from math import fsum, isclose, isfinite
from os import environ
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _require_forecast_card
from app.python_models.trading_workbench_runs import read_run


MODES = {'base':'Original bot','entry':'Entry adjustment','exits':'Exit adjustment',
         'adds':'Pyramiding adjustment','complete':'Full Confidence Count'}
FROG_HARVEST_MODES = {
    'liquidity-winner-count-b': 'annual-winner-count-b',
    'liquidity-winner-count-c': 'annual-winner-count-c',
    'liquidity-winner-count-d': 'annual-winner-count-d',
    'liquidity-winner-count-e': 'annual-winner-count-e',
    'liquidity-winner-count-f': 'annual-winner-count-f',
    'liquidity-count-complete': 'confidence-count-complete',
    'frog-renewal':'empirical-lsr-renew-or-full-harvest',
    'frog-forecast-harvest':'empirical-lsr-renew-or-unbuffered-forecast-harvest',
    'liquidity-structural-harvest':'current-zone-structural-harvest',
    'liquidity-pressure-harvest':'current-zone-pressure-harvest',
}
FROG_HARVEST_LABELS = {'liquidity-winner-count-b':'Annual winner · saved Count policy',
                       'liquidity-winner-count-c':'Annual winner · fixed 25% ATR Harvest',
                       'liquidity-winner-count-d':'Annual winner · Count pressure protection',
                       'liquidity-winner-count-e':'Annual winner · full stacked Count + Harvest protection',
                       'liquidity-winner-count-f':'Annual winner · current-zone full stacked Count + Harvest',
                       'liquidity-count-complete':'Quant · Fitness 7 complete Count replay',
                       'frog-renewal':'FrogTrader · saved renewal replay',
                       'frog-forecast-harvest':'FrogTrader · saved forecast-harvest replay',
                       'liquidity-structural-harvest':'Quant · structural Harvest replay',
                       'liquidity-pressure-harvest':'Quant · structural + opposing-pressure Harvest replay'}
for _letter, _label in {
    'b': 'No discretionary Harvest',
    'c': 'Early Harvest',
    'd': 'Early pressure with Harvest fallback',
    'e': 'Harvest boundary',
    'f': 'Harvest boundary + pressure',
    'g': 'Liquidity boundary',
    'h': 'Liquidity boundary + pressure',
    'i': 'Donchian breakout',
    'j': 'Donchian breakout + pressure',
}.items():
    FROG_HARVEST_MODES[f'liquidity-study-{_letter}'] = f'current-zone-harvest-{_letter}'
    FROG_HARVEST_LABELS[f'liquidity-study-{_letter}'] = f'Quant · {_letter.upper()} · {_label}'
ANNUAL_STUDY = 'confidence-trader-annual-2025-12-01-to-2026-11-30'


def _attached_study(project):
    directory = environ.get('COUNT_STUDY_RESULTS_DIR')
    if not directory or project != environ.get('COUNT_STUDY_RESULTS_PROJECT'):
        return None, None
    allowed = Path(__file__).resolve().parents[4] / 'outputs' / 'forecast-workbench'
    root = Path(directory).resolve()
    if not root.is_relative_to(allowed.resolve()):
        return None, None
    return root, _read_report(root, 'scope.json')


def _read_report(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Study report path is invalid.')
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None


def _harvest_replays(root, symbol, *, bot=None, mode=None):
    folder=(root/'liquidity-aware-count'/'receipts').resolve()
    if not folder.is_relative_to(root) or not folder.is_dir():
        return
    for key,arm in FROG_HARVEST_MODES.items():
        if mode is not None and key!=mode:
            continue
        for path in sorted(folder.glob(f'{symbol}--*--{arm}.json.gz')):
            name=path.name.split('--',2)[1]
            if not path.resolve().is_relative_to(folder) or (bot is not None and name!=bot):
                continue
            with gzip.open(path,'rt',encoding='utf-8') as stream:
                saved=json.load(stream)
            if (saved.get('ticker'),saved.get('bot'),saved.get('arm'))==(symbol,name,arm) and saved.get('equity'):
                yield key,name,saved


def _harvest_fills(saved):
    if not saved.get('positions') and saved.get('rawResult',{}).get('allFills'):
        return sorted(saved['rawResult']['allFills'],key=lambda row:(row.get('session',''),row.get('id',0)))
    positions=[*saved['positions'],*([saved['openPosition']] if saved.get('openPosition') else [])]
    return sorted({fill['id']:fill for position in positions for fill in
                   (position['open'],*position['adds'],*position['closes'])}.values(),key=lambda row:row['id'])


def frog_study_counts(project, symbol, anchor, horizon, offset, *, allow_earlier_anchor=False):
    """Read preserved one-bar Counts only at matching historical decision bars."""
    from app.python_models.trade_count import COUNT_PROJECTION, timestamp
    from app.python_models.frogtrader_agreement import SCORING_VERSION

    root, scope = _attached_study(project)
    if allow_earlier_anchor and root and root.name!=ANNUAL_STUDY:
        annual=(root.parent/ANNUAL_STUDY).resolve()
        archived_scope=_read_report(annual,'scope.json') if annual.parent==root.parent else None
        if archived_scope:
            root,scope=annual,archived_scope
    if (not root or not scope or symbol not in scope['symbols'] or scope['timeframe']!='1Day'
            or scope.get('scoringVersion')!=SCORING_VERSION):
        return None, {}, None
    report = _read_report(root,f"{symbol}-{len(scope['scoredSessions'])}-session-results.json")
    market = _read_report(root,f'market/{symbol}-daily.json')
    if not report or not market or report.get('symbol')!=symbol:
        return None, {}, None
    zone = ZoneInfo('America/New_York')
    if not market['rows']:
        return None, {}, None
    archive_end=timestamp(market['rows'][-1]['availableAfter'])
    if anchor.astimezone(zone).date()>archive_end.astimezone(zone).date() and not allow_earlier_anchor:
        return None, {}, None
    if allow_earlier_anchor:
        anchor=min(anchor,archive_end)
    rows = [row for row in market['rows'] if timestamp(row['availableAfter'])<=anchor]
    first = len(rows)-1-horizon*offset
    if first<65:
        return None, {}, None
    counts = {timestamp(key):value for key,value in report.get('counts',{}).items()}
    matched = {}
    for row,target in zip(rows,rows[1:]):
        cutoff = timestamp(row['availableAfter'])
        record = counts.get(cutoff)
        if (record and record.get('countProjection')==COUNT_PROJECTION and record.get('horizon')==1
                and all(_number(record.get(key)) is not None for key in ('directionalCount','investmentCount'))
                and record.get('referencePrice')==row['close']
                and timestamp(record['target'])==timestamp(target['timestamp'])
                and timestamp(record['availableAfter'])==timestamp(target['availableAfter'])):
            matched[cutoff] = record
    if not any(timestamp(row['availableAfter']) in matched for row in rows[first:first+horizon]):
        return None, {}, None
    return {'rows':rows,'feed':scope['feed']}, matched, scope.get('thresholds')


def _number(value):
    return value if type(value) in (int,float) and isfinite(value) else None


def _equity(points, capital):
    result = []
    peak = _number(capital)
    for point in points:
        value = _number(point.get('equity',point.get('portfolio_value')))
        stamp = point.get('session',point.get('datetime'))
        if value is None or not isinstance(stamp,str):
            continue
        peak = max(peak,value) if peak is not None else value
        result.append(dict(timestamp=stamp,valueUsd=value,drawdownUsd=value-peak,
                           drawdownPercent=(value/peak-1)*100 if peak else 0))
    return result


def _count_history(arm):
    history = []
    for row in arm.get('sessionDecisions',()):
        count = row.get('sharedForecastCounts') or row.get('countSizing') or row.get('countExit') or {}
        thresholds = row.get('countThresholds') or {}
        if count or thresholds:
            history.append(dict(session=row.get('session'),action=row.get('action'),
                count=count.get('directionalCount'),sizingCount=count.get('investmentCount'),
                exitThreshold=(thresholds.get('exit') or {}).get('value'),
                pyramidThreshold=(thresholds.get('pyramid') or {}).get('value')))
    return history


def _exit_evidence(arm, attribution, *, exit_only):
    decisions = {row['orderId']:row for row in arm.get('sessionDecisions', ()) if row.get('orderId')}
    fills, exit_orders, reentries = [], set(), set()
    held = 0.0
    awaiting_reentry = False
    for fill in arm.get('allFills', ()):
        order_id = fill.get('orderId')
        decision = decisions.get(order_id, {})
        held += fill['quantity'] * (1 if fill['side'] in ('buy', 'buy_to_cover') else -1)
        if decision.get('exitReason') == 'count_requested_early_exit':
            threshold = (decision.get('countThresholds') or {}).get('exit') or {}
            fill = {**fill, 'countExit': {'count': (decision.get('countExit') or {}).get('directionalCount'),
                    'threshold': threshold.get('value'), 'status': threshold.get('status')}}
            exit_orders.add(order_id)
            if isclose(held, 0, abs_tol=1e-9):
                awaiting_reentry = True
        elif awaiting_reentry and decision.get('action') in ('ENTER', 'SHORT'):
            reentries.add(order_id)
            awaiting_reentry = False
        fills.append(fill)
    matched = attribution.get('matchedExitTiming', ())
    fees = [_number(fill.get('tradeCost')) for fill in fills if fill.get('orderId') in reentries]
    drawdown_change = _number(attribution.get('maxDrawdown'))
    return dict(fills=fills, exitBenefit=attribution.get('endingEquity') if exit_only else None,
                drawdownImprovement=-drawdown_change if drawdown_change is not None else None,
                improvedExits=sum(row['case']=='avoided_loss' for row in matched),
                worsenedExits=sum(row['case']=='premature_exit' for row in matched),
                unmatchedExits=len(exit_orders)-len(matched), reentryCount=len(reentries),
                reentryFees=fsum(fees) if None not in fees else None)


def _study_view(root, scope):
    rows = []
    days = scope['scoredSessions']
    for symbol in scope['symbols']:
        if not isinstance(symbol,str) or not symbol.isascii() or not symbol.isalnum():
            raise ValueError('Study symbol is invalid.')
        report = _read_report(root,f'{symbol}-{len(days)}-session-results.json') or _read_report(root,f'{symbol}-baseline.json')
        bots = report['bots'] if report and report.get('symbol')==symbol and report.get('scoredSessions')==len(days) else {}
        for bot in scope['botRoster']:
            arms = bots.get(f'{bot}/long',{})
            modes = {**MODES, 'fixed_exit':'Count exits · fixed −1'} if 'fixed_exit' in arms else MODES
            if 'entry_adds' in arms or 'entry_adds' in scope.get('modes',()):
                modes = {**modes, 'entry_adds':'Entry and pyramiding'}
            if 'fixed_complete' in arms or 'fixed_complete' in scope.get('modes',()):
                modes = {**modes, 'fixed_complete':'Full Count · fixed −1 exits'}
            for key, mode in modes.items():
                record = dict(id=f'{symbol}/{bot}/{key}',instrument=symbol,bot=bot,mode=mode,status='pending')
                if arm := arms.get(key):
                    if arm.get('status') in ('running','pending','failed','error'):
                        record.update(status='failed' if arm['status']=='error' else arm['status'],reason=arm.get('reason'))
                        rows.append(record)
                        continue
                    attribution = arm.get('differenceFromBase') or {}
                    fills = dict(fills=arm.get('allFills', []))
                    if key in ('exits','complete','fixed_exit','fixed_complete'):
                        fills = _exit_evidence(arm, attribution, exit_only=key in ('exits','fixed_exit'))
                    record.update(status='completed',pnl=arm['endingEquity']-arm['startingEquity'],
                        returnRate=arm.get('netReturnOnStartingEquity'),drawdown=arm.get('maxDrawdown'),
                        costs=arm.get('costsPaid'),exposure=arm.get('peakExposure'),
                        details=dict(equity=_equity(arm.get('equitySeries',()),arm['startingEquity']),
                                     **fills,countHistory=_count_history(arm),
                                     realized=arm.get('realizedNet'),open=arm.get('unrealizedMark'),
                                     entryImpact=attribution.get('matchedEntrySizingPnl'),
                                     lossAvoided=attribution.get('lossAvoided'),missedGain=attribution.get('prematureExitCost'),
                                     pyramidRealized=arm.get('pyramidRealizedNet'),pyramidOpen=arm.get('pyramidUnrealizedMark')))
                rows.append(record)
    settled = {row['status'] for row in rows}
    status = ('completed' if settled=={'completed'} else 'failed' if settled=={'failed'} else
              'partial' if settled<= {'completed','failed'} else
              'pending' if (root/'stop-workers').exists() else 'running')
    return dict(id='active-study',title=f'{len(days)}-session study',status=status,start=days[0],end=days[-1],rows=rows)


def _annual_study_view(root, scope, *, start=None, end=None, result_ids=()):
    days = scope['scoredSessions']
    start = start or days[0]
    end = end or days[-1]
    if start not in days or end not in days or start > end:
        raise TradingBoundaryError('The display range must use sessions within the saved study.')
    full = start == days[0] and end == days[-1]
    progress = _read_report(root, 'replay-progress.json') or {}
    result_ids = set(result_ids)
    rows = []
    summaries = _read_report(root, 'annual-rankings.json') if full else None
    for symbol in scope['symbols']:
        for key,bot,saved in _harvest_replays(root,symbol):
            points={row['session']:row for row in saved['equity']}
            first,last=days.index(start),days.index(end)
            needed=days[max(0,first-1):last+1]
            if not all(day in points for day in needed):
                continue
            capital=points[days[max(0,first-1)]]['equity']
            period=[points[day] for day in days[first:last+1]]
            fills=[fill for fill in _harvest_fills(saved) if start<=fill['session']<=end]
            reduction_ids={fill['orderId'] for fill in saved.get('reductions',())}
            replay_day=max((fill['session'] for fill in fills if fill['orderId'] in reduction_ids),default=None)
            if replay_day is not None and key.startswith('liquidity-') and replay_day != days[-1]:
                # The chart ends its observed series at the forecast origin.
                replay_day = days[days.index(replay_day)+1]
            equity=_equity(period,capital)
            pnl=period[-1]['equity']-capital
            rows.append(dict(id=f'{symbol}/{bot}/{key}',instrument=symbol,bot=bot,mode=FROG_HARVEST_LABELS[key],
               modeKey=key,status='completed',pnl=pnl,returnRate=pnl/capital if capital else None,
               exposure=max((row.get('exposure',0) for row in period),default=0),
               drawdown=max((-row['drawdownPercent']/100 for row in equity if row['drawdownPercent'] is not None),default=0),
               costs=fsum(row.get('tradeCost') or 0 for row in fills),fillCount=len(fills),replayDate=replay_day,
               details=dict(equity=equity,fills=fills,countHistory=[])))
        if summaries and summaries.get('window')==days and not any(i.startswith(symbol+'/') for i in result_ids):
            published={(r['bot'],r['mode']):r for r in summaries['markets'].get(symbol,[])}
            planned=[(bot,key,label) for bot in scope['botRoster'] for key,label in scope['modeLabels'][bot].items()]
            if all((bot,key) in published for bot,key,_ in planned):
                for bot,key,label in planned:
                    r=published[bot,key]
                    rows.append(dict(id=f'{symbol}/{bot}/{key}',instrument=symbol,bot=bot,mode=label,modeKey=key,
                        status='completed',zeroTrades=r['fills']==0 and r['peakExposure']==0,pnl=r['netPnl'],
                        returnRate=r['accountReturn'],drawdown=r['drawdown'],costs=r['fees'],exposure=r['peakExposure'],
                        capitalEfficiency=r['returnOnGrossCommitted'],trades=r['tradeCount'],fillCount=r['fills'],
                        averageHolding=mean(r['holdingSessions']) if r['holdingSessions'] else None))
                continue
        baseline = (_read_report(root, f'{symbol}-baseline.json') or {}).get('bots', {})
        compared = (_read_report(root, f'{symbol}-{len(days)}-session-results.json') or {}).get('bots', {})
        for bot in scope['botRoster']:
            name = f'{bot}/long'
            arms = {**baseline.get(name, {}), **compared.get(name, {})}
            for key, mode in scope['modeLabels'][bot].items():
                result_id = f'{symbol}/{bot}/{key}'
                record = dict(id=result_id, instrument=symbol, bot=bot, mode=mode, modeKey=key, status='pending')
                rows.append(record)
                arm = arms.get(key)
                if not arm:
                    if progress.get('stage') == 'complete':
                        record.update(status='unavailable', reason='No simulation was saved for this configuration.')
                    elif progress.get('market') == symbol and progress.get('bot') == bot and progress.get('stage') == 'replaying':
                        record['status'] = 'incomplete'
                    continue
                if arm.get('status') in ('failed', 'error', 'unavailable', 'running', 'pending'):
                    record.update(status='failed' if arm['status'] == 'error' else arm['status'], reason=arm.get('reason'))
                    continue
                points = arm.get('equitySeries', ())
                by_day = {point['session']: point for point in points}
                first, last = days.index(start), days.index(end)
                if not all(day in by_day for day in days[max(0, first - 1):last + 1]):
                    record.update(status='incomplete', reason='Daily equity is missing for part of the display range.')
                    continue
                capital = arm['startingEquity'] if not first else by_day[days[first - 1]]['equity']
                period = [by_day[day] for day in days[first:last + 1]]
                fills = [fill for fill in arm.get('allFills', ()) if start <= fill['session'] <= end]
                pnl = (arm['endingEquity'] if full else period[-1]['equity']) - capital
                equity = _equity(period, capital)
                fees = [_number(fill.get('tradeCost')) for fill in fills]
                exposure = [_number(point.get('exposure')) for point in period]
                holds = arm.get('holdingSessions') or []
                trades = arm.get('tradeCount')
                record.update(status='completed', zeroTrades=not fills and all(point.get('exposure') == 0 for point in period), pnl=pnl,
                    returnRate=pnl / capital if capital > 0 else None,
                    drawdown=arm.get('maxDrawdown') if full else max(-point['drawdownPercent'] / 100 for point in equity),
                    costs=fsum(fees) if None not in fees else None,
                    exposure=arm.get('peakExposure') if full else max((value for value in exposure if value is not None), default=None),
                    capitalEfficiency=arm.get('netReturnOnGrossCommittedCapital') if full else None,
                    trades=trades if full else None, averageHolding=mean(holds) if full and holds else None,
                    fillCount=len(fills))
                if result_id in result_ids:
                    attribution = (arm.get('differenceFromBase') or {}) if full else {}
                    evidence = (_exit_evidence(arm, attribution, exit_only=False)
                                if key.endswith('_exits') and full else {'fills': fills})
                    record['details'] = dict(equity=equity, **evidence,
                        countHistory=[step for step in _count_history(arm) if start <= step['session'] <= end],
                        realized=arm.get('realizedNet') if full else None, open=arm.get('unrealizedMark') if full else None,
                        lossAvoided=attribution.get('lossAvoided'), missedGain=attribution.get('prematureExitCost'),
                        pyramidRealized=arm.get('pyramidRealizedNet') if full else None,
                        pyramidOpen=arm.get('pyramidUnrealizedMark') if full else None)
    return dict(id='annual-study', title=f'{len(days)}-session Confidence Trader study',
                status='completed' if all(row['status'] == 'completed' for row in rows) else 'partial',
                start=days[0], end=days[-1], sessions=days, rangeStart=start, rangeEnd=end, rows=rows)


def _saved_liquidity(root, symbol, feed, daily, cutoff, *, read_report=_read_report, include_profile=True):
    import pandas as pd
    import pandas_market_calendars as calendars
    from app.python_models.trade_count import timestamp
    from app.python_models.trading_chart_context import LIQUIDITY_WINDOWS, read_liquidity_candles

    unavailable = dict(status='unavailable', candles=[], reason='Saved intraday observations do not cover this liquidity window.')
    if len(daily) < LIQUIDITY_WINDOWS['current']:
        return unavailable
    hourly = read_report(root, f'liquidity-aware-count/{symbol}-hourly.json') or {}
    if (hourly.get('symbol'), hourly.get('feed'), hourly.get('profileTimeframe')) != (symbol, feed, '1Hour'):
        return unavailable
    by_day = {row['session']: row for row in daily}
    last_day = pd.Timestamp(daily[-1]['session'])
    first_day = last_day - pd.Timedelta(weeks=12)
    last_sunday = last_day + pd.Timedelta(days=6-last_day.weekday())
    schedule = calendars.get_calendar('NYSE').schedule(first_day.date(), last_sunday.date())
    weeks = []
    for _, week in schedule.groupby(schedule.index.to_period('W-SUN')):
        finish = week.market_close.iloc[-1]
        days = [day.date().isoformat() for day in week.index]
        if finish > cutoff or any(day not in by_day for day in days):
            continue
        rows = [by_day[day] for day in days]
        weeks.append(dict(timestamp=rows[0]['timestamp'], availableAfter=finish.isoformat(),
                          open=rows[0]['open'], close=rows[-1]['close'],
                          low=min(row['low'] for row in rows), high=max(row['high'] for row in rows),
                          volume=sum(row['volume'] for row in rows)))
    lower = [bar for day, bars in sorted(hourly['sessions'].items()) if day <= daily[-1]['session']
             for bar in bars if timestamp(bar['availableAfter']) <= cutoff]

    def archived_source(symbol, feed, start, end):
        start = timestamp(start)
        sessions = [day for day, row in by_day.items() if start <= timestamp(row['timestamp'])]
        retained = {}
        for suffix in ('', '-holdout', '-annual-prefix'):
            archive = read_report(root, f'liquidity-aware-count/{symbol}-five-minute-liquidity-observations{suffix}.json') or {}
            if (archive.get('symbol'), archive.get('feed'), archive.get('sourceTimeframe'), archive.get('adjustment')) != (
                    symbol, feed, '5Min', 'raw'):
                continue
            retained.update({day: archive['sessions'][day] for day in sessions
                             if day not in retained and day in archive.get('sessions', {})})
            if len(retained) == len(sessions):
                break
        if not sessions or len(retained) != len(sessions):
            return unavailable
        rows = [bar for day in sessions for bar in retained[day] if timestamp(bar['availableAfter']) <= cutoff]
        if not rows or timestamp(rows[-1]['availableAfter']) != cutoff:
            return unavailable
        return dict(status='available', rows=rows, source=dict(timeframe='5Min', feed=feed,
                    archive='quant-annual-study', barCount=len(rows), start=start.isoformat(), end=end))

    return read_liquidity_candles(daily, weeks, symbol, '1Day', feed, lambda *_: {'history': lower},
                                  cutoff.isoformat(), read_source=archived_source, include_profile=include_profile, include_chart_zones=True)


def _annual_candle(root, scope, result_id, day):
    from app.python_models.trade_count import timestamp
    from app.python_models.trading_chart_context import read_chart_context, supertrend
    from app.python_models.trading_workbench_runs import _supercandle_payload

    parts = result_id.split('/')
    if len(parts) != 3:
        raise TradingBoundaryError('Select a saved annual simulation.')
    symbol, bot, mode = parts
    days = scope['scoredSessions']
    saved_harvest=next((saved for _,_,saved in _harvest_replays(root,symbol,bot=bot,mode=mode)),None) \
        if symbol in scope['symbols'] and mode in FROG_HARVEST_MODES else None
    if symbol not in scope['symbols'] or (mode not in scope['modeLabels'].get(bot,{}) and saved_harvest is None) or day not in days:
        raise TradingBoundaryError('Select a saved simulation and session in the annual study.')
    market = _read_report(root, f'market/{symbol}-daily.json')
    if not market:
        raise TradingBoundaryError('Market candles are unavailable for this simulation.')
    bars = market['rows']
    index = next((i for i, bar in enumerate(bars) if bar['session'] == day), None)
    if not index:
        raise TradingBoundaryError('The historical decision and outcome candles are unavailable.')
    origin, outcome = bars[index - 1:index + 1]
    cutoff = timestamp(origin['availableAfter'])
    overlays, coverage = [], []
    for model in scope['models'] + scope['volatilityModels']:
        path = (root / 'forecasts' / f'{symbol}-{model}.jsonl').resolve()
        found = None
        if path.is_relative_to(root) and path.is_file():
            with path.open(encoding='utf-8') as ledger:
                for line in ledger:
                    if not line.endswith('\n') or cutoff.date().isoformat() not in line:
                        continue
                    row = json.loads(line)
                    if timestamp(row['cutoff']) == cutoff and row['component'] == model and row['symbol'] == symbol:
                        found = row
                        break
        if not found:
            coverage.append(dict(component=model,status='pending'))
            continue
        coverage.append(dict(component=model,status=found['status'],reason=found.get('reason')))
        if found['status'] == 'complete':
            overlays.append({key:found[key] for key in ('component','family','use','task','phase','status','cutoff',
                             'timeframe','horizon','origin','targets','native','normalized','seconds','forecastId','metrics') if key in found})
            overlays[-1].update(history=[],actual=[outcome])

    report = _read_report(root, f'{symbol}-{len(days)}-session-results.json') or {}
    name = f'{bot}/long'
    arm = report.get('bots', {}).get(name, {}).get(mode)
    if arm is None and mode == 'base':
        arm = ((_read_report(root, f'{symbol}-baseline.json') or {}).get('bots', {}).get(name, {}).get(mode))
    count = next((value for key,value in report.get('counts', {}).items() if timestamp(key) == cutoff), None)
    if count:
        count = dict(count,recordedKronosPolicy=report.get('kronosConfiguration'))
        for candle in count.get('candles', ()):
            for vote in candle.get('votes', ()):
                audits = report.get('models', {}).get(vote['component'], ())
                match = next((row for row in audits if row.get('forecastId') == vote.get('forecastId')), None)
                measurement = next((item['measurement'] for item in match.get('outcomes', ())
                                    if item['measurement'].get('lead') == 1), None) if match else None
                if measurement:
                    vote.update(prediction=measurement['prediction'], actual=measurement['actual'],
                                correct=measurement['prediction'] == measurement['actual'])
    volatility = (_read_report(root, f'{symbol}-volatility-count-active-ledger.json') or {}).get('rows', {})
    risk = next((value for key,value in volatility.items() if timestamp(key) == cutoff), None)
    target = timestamp(outcome['timestamp'])
    aligned = [row for row in overlays if row.get('targets') and timestamp(row['targets'][0]) == target]
    supercandle = None
    if count and count.get('horizon') == 1 and count.get('timeframe') == scope['timeframe']:
        decision = [row for row in aligned if row.get('horizon') == 1 and row.get('timeframe') == scope['timeframe']]
        if decision:
            risk_members = []
            for row in aligned:
                member = (risk or {}).get('models', {}).get(row['component'], {})
                if member.get('status') != 'complete' or not row.get('forecastId') or member.get('forecastId') != row['forecastId']:
                    continue
                forecast = member.get('forecast')
                reference = (member.get('forecastRisk') or {}).get('referenceVariance')
                ratio = forecast / reference if isinstance(forecast, (int, float)) and isinstance(reference, (int, float)) and reference > 0 else None
                risk_members.append(dict(component=row['component'], fitFactor=(member.get('fit') or {}).get('fitFactor'),
                                         varianceRatio=ratio))
            supercandle = _supercandle_payload((), decision, aligned, [count], risk_members)
    history = bars[max(0, index - days.index(day) - 30):index]
    context = read_chart_context(bars[:index], symbol, scope['timeframe'], scope['feed'],
                                 lambda *_: {}, current_window=5, profile_window=48, read_profile=False)
    if scope['timeframe'] == '1Day':
        liquidity = _saved_liquidity(root, symbol, scope['feed'], bars[:index], cutoff)
        context['profile'] = liquidity.pop('profile', context['profile'])
        context['liquidity'] = liquidity
    context['supertrend'] = supertrend(history)
    simulation = None if arm is None else dict(endingValue=arm['endingEquity'], computeSeconds=0,
                                               fills=arm.get('allFills', []), decisions=arm.get('sessionDecisions', []))
    starting_capital=arm['startingEquity'] if arm is not None else None
    if saved_harvest:
        simulation=dict(endingValue=saved_harvest['equity'][-1]['equity'],
            computeSeconds=saved_harvest.get('processSeconds',0),fills=_harvest_fills(saved_harvest),
            decisions=saved_harvest.get('permissionDecisions',[]),harvests=saved_harvest.get('reductions',[]))
        starting_capital=saved_harvest['equity'][0]['equity']
    return dict(symbol=symbol, timeframe=scope['timeframe'], feed=scope['feed'], date=day, cutoff=cutoff.isoformat(), origin=origin,
                actual=[outcome], history=history, context=context, overlays=overlays, coverage=coverage,
                resultId=result_id, title=FROG_HARVEST_LABELS[mode] if saved_harvest else scope['modeLabels'][bot][mode],
                simulation=simulation,capital=starting_capital,countEvidence=count,supercandle=supercandle,
                volatilityCount=risk.get('volatilityCount') if risk else None,
                volatilityModels=risk.get('models', {}) if risk else {})


def _saved_row(run, instrument, bot, key, mode, capital):
    if not run:
        return None
    end = _number(run.get('endingValue',run.get('endingPortfolioValue')))
    pnl = end-capital if end is not None and capital is not None else None
    raw_drawdown = (run.get('metrics') or {}).get('max_drawdown')
    drawdown = _number(raw_drawdown.get('drawdown')) if isinstance(raw_drawdown,dict) else _number(raw_drawdown)
    fills = run.get('fills',[])
    fees = [_number(fill.get('tradeCost')) for fill in fills]
    return dict(id=key,instrument=instrument,bot=bot,mode=mode,status='completed',pnl=pnl,
                returnRate=pnl/capital if pnl is not None and capital else None,
                drawdown=abs(drawdown) if drawdown is not None else None,
                costs=sum(fees) if all(fee is not None for fee in fees) else None,
                exposure=_number(run.get('peakExposure')),
                details=dict(equity=_equity(run.get('equity',()),capital),fills=fills,countHistory=[]))


def _workbench_rows(run):
    config = run['configuration']
    indexed = {slot['slot']:slot for slot in run['slots']}
    rows = []
    for key in config['expectedSlots']:
        if not key.startswith('bot@'):
            continue
        slot = indexed.get(key) or {}
        receipt = slot.get('simulation')
        window = key.split('@',1)[1]
        if not receipt:
            event_status = slot.get('status')
            rows.append(dict(id=key,instrument=config['symbol'],bot=config['bot'],mode=f'Window {window}',
                             status='failed' if event_status in ('error','unavailable','failed') else 'pending',
                             reason=slot.get('reason')))
            continue
        instrument = ', '.join(receipt.get('symbols') or [config['symbol']])
        for branch,label in (('baseline','Original bot'),('conditioned','Forecast condition')):
            row = _saved_row(receipt.get(branch),instrument,config['bot'],f'{key}/{branch}',
                             f'{label} · Window {window}',_number(receipt.get('capital')))
            if row:
                rows.append(row)
    return rows


def quant_backtests(project,deck,card,run_id=None, *, start=None, end=None, result_ids=(), replay_date=None):
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _require_forecast_card(cursor,project,deck,card)
        if authority['runtime_profile']!='quant-analyst':
            raise TradingBoundaryError('Quant Backtests needs the saved Quant Card.')
        cursor.execute("""SELECT lifecycle_run_id,mode,status,created_at,
              COALESCE(data_provenance->>'bot',snapshot->'request'->>'bot') AS bot,symbols
            FROM ag_catalog.trading_lifecycle_runs WHERE project_id=%s AND deck_id=%s AND card_id=%s
            AND (mode='local_backtest' OR (mode='workbench' AND data_provenance->>'bot' IS NOT NULL))
            ORDER BY created_at DESC,lifecycle_run_id DESC""",(project,deck,card))
        saved = {str(row['lifecycle_run_id']):row for row in cursor.fetchall()}
        choices = [dict(id=key,title=f"{row['bot'] or 'Simulation'} · {', '.join(row['symbols'] or [])}",
                        status=row['status'],createdAt=row['created_at'].isoformat()) for key,row in saved.items()]
        root,scope = _attached_study(project)
        annual_root = (root.parent / ANNUAL_STUDY).resolve() if root else None
        annual_scope = (_read_report(annual_root, 'scope.json')
                        if annual_root and annual_root.parent == root.parent else None)
        previous = scope if root and root != annual_root else None
        if previous:
            choices.insert(0,dict(id='active-study',title=f"{len(previous['scoredSessions'])}-session study",
                                  status='saved'))
        if annual_scope:
            choices.insert(0,dict(id='annual-study',title=f"{len(annual_scope['scoredSessions'])}-session Confidence Trader study",
                                  status='saved'))
        if not choices:
            return {'runs':[],'selected':None}
        selected = run_id or choices[0]['id']
        if annual_scope and selected=='annual-study':
            if replay_date and len(result_ids) == 1:
                return {'replay': _annual_candle(annual_root, annual_scope, result_ids[0], replay_date)}
            return {'runs':choices,'selected':_annual_study_view(annual_root,annual_scope,start=start,end=end,result_ids=result_ids)}
        if previous and selected=='active-study':
            return {'runs':choices,'selected':_study_view(root,previous)}
        if selected not in saved:
            raise TradingBoundaryError('Saved backtest is unavailable in this Quant view.')
        row = saved[selected]
        choice = next(item for item in choices if item['id']==selected)
        if row['mode']=='workbench':
            run = read_run(cursor,project,deck,selected,producer_card_id=card,native=True)
            status = 'running' if run['status']=='incomplete' else run['status']
            return {'runs':choices,'selected':dict(choice,status=status,rows=_workbench_rows(run))}
        if row['status']!='completed':
            pending=dict(id=selected,instrument=', '.join(row['symbols'] or []),bot=row['bot'] or 'Simulation',
                         mode='Original bot',status=row['status'])
            return {'runs':choices,'selected':dict(choice,rows=[pending])}
    from app.python_models.trading_backtest import read_backtest

    run=read_backtest(project,deck,selected)
    if run['producerCardId']!=card:
        raise TradingBoundaryError('Saved backtest is unavailable in this Quant view.')
    detail=_saved_row(run,', '.join(run['symbols']),run['bot'],selected,'Original bot',_number(run.get('initialCapital')))
    return {'runs':choices,'selected':dict(choice,start=run.get('start'),endExclusive=run.get('endExclusive'),rows=[detail])}
