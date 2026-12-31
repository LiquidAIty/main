# Entity: Trading
# Relationship: Projects saved simulations and supplies matched Count and five-minute Harvest evidence from the attached study.

import gzip
import json
import sqlite3
from contextlib import closing
from datetime import timedelta
from functools import lru_cache
from itertools import islice
from math import fsum, isclose, isfinite
from os import environ
from pathlib import Path
from statistics import mean
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

from app.python_models.native_intraday_rules import NATIVE_INTRADAY_BOTS, REGISTERED_ORB_NAMES, SCALP_RESEARCH_BOTS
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
COUNTTRADER_MODES={'baseline-20260909-20261130':'Baseline · Sep 9–Nov 30, 2026',
                   'reference-20260909-20261130':'Published 5-minute control',
                   'reference-all-in-20260909-20261130':'All-in · fixed ATR stop',
                   'baseline-20251201-20261130':'Annual baseline · exchange cutoff',
                   'reference-20251201-20261130':'Annual · published control',
                   'reference-all-in-20251201-20261130':'Annual · all-in fixed ATR stop',
                   **{f'reference-all-in-{minutes}min-20251201-20261130':f'Annual · {minutes}m all-in'
                      for minutes in (15,30,60)},
                   'annual':'Original','short':'Functional week','orb15':'ORB 15 min','orb30':'ORB 30 min',
                   'trail075':'Trail ×0.75','trail150':'Trail ×1.50','trail200':'Trail ×2.00'}
PUBLIC_ORB_ARMS = {'source-directions':'Source sizing and directions', 'long-only':'Source sizing · long only',
                   'all-in-long-only':'All-in · long only'}
PUBLIC_ORB_MODES = {f'public-orb-{bot}-{arm}-20251201-20261130':(bot,label)
                    for bot in REGISTERED_ORB_NAMES for arm,label in PUBLIC_ORB_ARMS.items()}
NATIVE_DAY_MODES = {f'native-day-{bot}-20251201-20261130':bot for bot in NATIVE_INTRADAY_BOTS}


def _orb_bot(kind):
    if kind in NATIVE_DAY_MODES:
        return NATIVE_DAY_MODES[kind]
    if kind in PUBLIC_ORB_MODES:
        return PUBLIC_ORB_MODES[kind][0]
    if kind in COUNTTRADER_MODES:
        return 'orb_reference' if kind.startswith('reference-') else 'counttrader'
    if kind.startswith('q-') and len(kind)==14 and all(c in '0123456789abcdef' for c in kind[2:]):
        return 'counttrader'
    return None


def _orb_name(bot):
    if bot in NATIVE_INTRADAY_BOTS:
        return NATIVE_INTRADAY_BOTS[bot]['name']
    return REGISTERED_ORB_NAMES.get(bot, 'ORB-Reference' if bot=='orb_reference' else 'CountTrader')


def _extended_native_arm(root, symbol, bot, capital):
    path=root/'winning-trade-fitness'/'original-extension-receipts.json.gz'
    if not path.is_file():
        return None
    with gzip.open(path, 'rt', encoding='utf8') as stream:
        saved=json.load(stream).get(symbol, {}).get('originals', ())
    for receipt in saved:
        if receipt['status']=='completed' and receipt['genome']['strategy']['bot']==bot:
            return dict(endingEquity=receipt['equity'][-1]['equity'], startingEquity=capital,
                        allFills=receipt['fills'], sessionDecisions=receipt['decisions'],
                        settings=receipt['genome']['strategy'].get('settings'))
    return None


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
    frozen = {'rows':rows,'feed':scope['feed']}
    if allow_earlier_anchor:
        days = {row['session'] for row in rows[first+1:first+horizon+1] if row.get('session')}
        frozen['harvestSessions'] = harvest_sessions(root, symbol, scope['feed'], days, rows)
    return frozen, matched, scope.get('thresholds')


def _completed_weeks(daily, cutoff, lookback=None):
    import pandas as pd
    import pandas_market_calendars as calendars
    by_day = {row['session']: row for row in daily}
    last_day = pd.Timestamp(daily[-1]['session'])
    first_day = last_day - pd.Timedelta(weeks=lookback) if lookback else pd.Timestamp(daily[0]['session']).to_period('W-SUN').start_time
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
    return weeks


def harvest_sessions(root, symbol, feed, days, daily):
    """Use the same study, instrument, feed and unadjusted tape as the daily Count comparison."""
    hourly = _read_report(root, f'liquidity-aware-count/{symbol}-hourly.json') or {}
    if (hourly.get('symbol'),hourly.get('feed'),hourly.get('profileTimeframe')) != (symbol,feed,'1Hour'):
        return {}
    sessions = {}
    history = {}
    for suffix in ('', '-holdout', '-annual-prefix'):
        saved = _read_report(root, f'liquidity-aware-count/{symbol}-five-minute-liquidity-observations{suffix}.json') or {}
        if tuple(saved.get(k) for k in ('symbol','feed','sourceTimeframe','adjustment')) != (symbol,feed,'5Min','raw'):
            continue
        for day, samples in saved['sessions'].items():
            history.setdefault(day,samples)
            if day in days:
                sessions.setdefault(day, samples)
    if not sessions:
        return {}
    hours = [row for day,rows in sorted(hourly['sessions'].items()) for row in rows]
    from app.python_models.trade_count import timestamp
    return dict(bars=sessions,hours=hours,history=history,weeks=_completed_weeks(daily,timestamp(daily[-1]['availableAfter'])))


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


def _capital_time_metrics(summary, capital_days):
    wins, losses = summary.get('grossProfits'), summary.get('grossLosses')
    capital = {'profitPerInvestedDollar':summary['profitPerInvestedDollar']} if summary.get('profitPerInvestedDollar') is not None else {}
    if (not capital_days or capital_days <= 0 or wins is None or losses is None
            or summary.get('sameBarDurationsUnresolved')):
        return capital
    return dict(capital,grossProfits=wins, grossLosses=abs(losses),
                lossAdjustedPerCapitalDay=(wins-2*abs(losses))/capital_days,
                holdingHours=summary.get('holdingHours'),
                averageHoldingHours=summary.get('averageHoldingHours'),
                peakCommitted=summary.get('peakInvestedCapital'))


@lru_cache(maxsize=512)
def _intraday_entry_principal(path, size, modified):
    """Opening principal per flat-ended session from confirmed simulation fills."""
    with gzip.open(path,'rt',encoding='utf8') as stream:
        return _entry_principal_by_session(json.load(stream).get('fills',[]), require_session=True)


def _entry_principal_by_session(trades, *, require_session=False):
    """Count only newly opened equity exposure, including the opening side of a reversal."""
    totals={}
    positions={}
    for row in trades:
        side=row.get('side')
        symbol=row.get('symbol')
        session=row.get('session')
        qty=_number(row.get('quantity'))
        price=_number(row.get('price'))
        if (side not in ('buy','sell','sell_short','buy_to_cover') or not symbol
                or (require_session and not session)
                or qty is None or price is None or qty<=0 or price<=0):
            return {}
        sign=1 if side in ('buy','buy_to_cover') else -1
        held=positions.get(symbol,0)
        new_qty=qty if held*sign>=0 else max(0.,qty-abs(held))
        totals[session]=totals.get(session,0.)+new_qty*price
        positions[symbol]=held+sign*qty
    return totals


def _annual_study_view(root, scope, *, start=None, end=None, result_ids=(), bots_only=False):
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
    benchmark = _read_report(root, 'native-capital-efficiency.json') if full else None
    native_by_market = benchmark['markets'] if benchmark and benchmark['period']==[start,end] else {}
    forecast_coverage={}
    for symbol in scope['symbols']:
        modes=dict(COUNTTRADER_MODES)
        modes.update({kind:'All-in · long only' for kind in NATIVE_DAY_MODES})
        for path in sorted((root/'counttrader'/symbol).glob('public-orb-*/index.json')):
            kind=path.parent.name
            if kind in PUBLIC_ORB_MODES:
                modes[kind]=PUBLIC_ORB_MODES[kind][1]
        for path in sorted((root/'counttrader'/symbol).glob('q-*/index.json')):
            name=path.parent.name
            if len(name)==14 and all(c in '0123456789abcdef' for c in name[2:]):
                modes[name]=name
        for kind,label in (() if bots_only else modes.items()):
            study=_read_report(root,f'counttrader/{symbol}/{kind}/index.json')
            if not study:
                continue
            selected_days=[d for d in study['daily'] if start<=d['session']<=end]
            if not selected_days:
                continue
            sessions=[d['session'] for d in selected_days]
            coverage=dict(complete=sum(d['models']==study['modelsExpected'] for d in selected_days),total=len(sessions)) \
                if study['modelsExpected'] else None
            if kind=='annual':
                forecast_coverage[symbol]=coverage
            capital=selected_days[0]['startingEquity']
            pnl=selected_days[-1]['equity']-capital
            capital_days=fsum(d['capitalDays'] for d in selected_days) if all('capitalDays' in d for d in selected_days) else None
            path=root/'counttrader'/symbol/kind/'replay.json.gz'
            daily_principal={}
            if path.is_file():
                stat=path.stat()
                daily_principal=_intraday_entry_principal(path,stat.st_size,stat.st_mtime_ns)
            principal=fsum(daily_principal.get(day,0.) for day in sessions)
            curve=_equity(selected_days,capital)
            if kind.startswith('q-'):
                s=study['settings']
                label=(f"{s['opening_minutes']}m · trail {s['trail_distance_factor']:g} · RV {s['relative_volume']:g}"
                       f" · {s['risk_fraction']:.1%} · {s['assessment_minutes']}m · {s['pressure_mode']} · {s['volatility_mode']}"
                       f" · exit −{s['exit_minutes_before_close']}m · pyramid {int(s['exceptional_pyramid'])} · squeeze {int(s['require_squeeze'])}")
                if s.get('forecast_weighting')=='saved-fitness-7' and s.get('weighting') in ('equal','accuracy64','boost64'):
                    weighting_label = {'equal':'Equal market votes','accuracy64':'Recent market accuracy','boost64':'Boosted market votes'}
                    label = weighting_label[s['weighting']] + f' · saved Count · {label}'
                if s.get('short_opening_scalp') and s.get('scalp_sizing'):
                    label = f"First movement · 5 min · {s['scalp_sizing']} · ${s['scalp_budget']:,.0f}"
                elif s.get('short_opening_scalp'):
                    policy = 'A' if s['opening_entry_deadline_minutes']==45 else 'B'
                    gate = 'forecast gate' if s.get('require_scalp_forecast_agreement') else 'observed gate'
                    label = f'Short opening scalp {policy} · {gate}'
            bot_key=_orb_bot(kind)
            rows.append(dict(id=f'{symbol}/{bot_key}/orb-{kind}',instrument=symbol,
                bot=_orb_name(bot_key),
                mode=('Intraday · ' if kind in NATIVE_DAY_MODES else 'ORB · ')+label,modeKey='orb-'+kind,
                parameters=study.get('settings'),
                status='completed',forecastCoverage=coverage,sessions=sessions,pnl=pnl,returnRate=pnl/capital,
                objectives={'capitalDays':capital_days,'profitPerCapitalDay':pnl/capital_days if capital_days else None,
                            'profitPerInvestedDollar':pnl/principal if principal else None,
                            **(_capital_time_metrics(study['summary'],capital_days) if sessions==study['sessions'] else {})},
                drawdown=study['summary']['maxDrawdown'] if sessions==study['sessions'] else
                max(-p['drawdownPercent']/100 for p in curve),
                trades=study['summary'].get('trades') if sessions==study['sessions'] else None,
                costs=study['summary'].get('fees') if sessions==study['sessions'] else None,
                replayDate=study['defaultDay'] if study['defaultDay'] in sessions else sessions[-1]))
        for bot, native in native_by_market.get(symbol, {}).items():
            if bot not in scope['botRoster']:
                rows.append(dict(id=f'{symbol}/{bot}/base', instrument=symbol, bot=bot,
                    mode='Original bot', modeKey='base', status='completed', sessions=days,
                    pnl=native['annualNet'], returnRate=native['annualNet']/native['startingCapital'],
                    drawdown=native['drawdownPct']/100, costs=native['fees'], trades=native['completedCycles'],
                    fillCount=native['fills'], replayDate=native.get('replayDate') or days[-1]))
        for key,bot,saved in (() if bots_only else _harvest_replays(root,symbol)):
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
            planned=[(bot,key,label) for bot in scope['botRoster'] for key,label in scope['modeLabels'][bot].items()
                     if not bots_only or key=='base']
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
        compared = {} if bots_only else (_read_report(root, f'{symbol}-{len(days)}-session-results.json') or {}).get('bots', {})
        for bot in scope['botRoster']:
            name = f'{bot}/long'
            arms = {**baseline.get(name, {}), **compared.get(name, {})}
            for key, mode in scope['modeLabels'][bot].items():
                if bots_only and key!='base':
                    continue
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
    for row in rows:
        if row.get('capitalEfficiency') is not None:
            row.setdefault('objectives',{})['profitPerInvestedDollar']=row['capitalEfficiency']
        if row['modeKey']=='base':
            native=native_by_market.get(row['instrument'], {}).get(row['bot'])
            if native:
                row['objectives']=dict(capitalDays=native['capitalDays'],profitPerCapitalDay=native['profitPerCapitalDay'],
                                       **_capital_time_metrics(native,native['capitalDays']))
        if row['instrument'] in forecast_coverage and 'forecastCoverage' not in row:
            row['forecastCoverage']=forecast_coverage[row['instrument']]
    scalp_options = [dict(id=key,**value) for key,value in SCALP_RESEARCH_BOTS.items()]
    scalp_options.extend((
        dict(id='pderer',name='Pderer ORB',rules='Existing control using the first five-minute opening range.'),
        dict(id='brusco',name='Brusco opening bias',rules='Existing control using direction of the first completed five-minute candle.'),
    ))
    from app.python_models.trading_backtest import strategy_registry
    catalog = [] if bots_only else list(strategy_registry().values())
    if bots_only:
        for row in rows:
            if row.get('sessions')==days:
                row.pop('sessions')
    return dict(id='annual-study', title=f'{len(days)}-session Confidence Trader study',
                status='completed' if all(row['status'] == 'completed' for row in rows) else 'partial',
                start=days[0], end=days[-1], sessions=days, rangeStart=start, rangeEnd=end, rows=rows,
                scalpOptions=scalp_options,strategyLibrary=catalog)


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
    weeks = _completed_weeks(daily,cutoff,12)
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


def _replay_roster(arm, orb, harvest, count, risk, overlays):
    """A study-wide overlay isn't proof that an individual bot used that model."""
    if orb is not None:
        return list(dict.fromkeys(orb.get('roster',[])))
    if harvest is not None:
        return harvest.get('fitness7ModelRoster')
    if not arm:
        return None
    config=arm.get('countConfiguration')
    if not config:
        return []
    ids={item['component']:item.get('forecastId') for item in overlays}
    roster=[]
    if config.get('pyramid') or config.get('entry') or config.get('exit') in ('directional','additive'):
        readings=count or {}
        for vote in [*readings.get('votes',[]),*(vote for candle in readings.get('candles',[]) for vote in candle.get('votes',[]))]:
            model=vote.get('component')
            if vote.get('forecastId') and ids.get(model)==vote['forecastId']:
                roster.append(model)
    if config.get('volatilityPyramid') or config.get('volatilityEntry') or config.get('exit') in ('volatility','additive'):
        for model,record in (risk or {}).get('models',{}).items():
            if record.get('forecastId') and ids.get(model)==record['forecastId']:
                roster.append(model)
    return list(dict.fromkeys(roster)) or None


def _indexed_annual_simulation(root, *, result_id=None, ticker=None):
    database=(root/'annual-research.sqlite').resolve()
    if database.parent!=root or not database.is_file():return None
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        if result_id:
            symbol,bot,mode=result_id.split('/')
            row=db.execute('SELECT * FROM simulation WHERE id=?',(f'{symbol}/{bot}/long/{mode}',)).fetchone()
        else:
            row=db.execute("""SELECT * FROM simulation WHERE mode!='base' AND trades>0
                          AND (? IS NULL OR ticker=?) ORDER BY pnl DESC,id LIMIT 1""",(ticker,ticker)).fetchone()
        return dict(row) if row else None


def _annual_database(root):
    database = (root / 'annual-research.sqlite').resolve()
    if database.parent != root or not database.is_file():
        return None
    return sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)


def _indexed_forecast_line(root, row):
    path = (root / str(row['ledger']).replace('\\', '/')).resolve()
    if not path.is_relative_to(root) or not path.is_file() or not row['line']:
        return None
    with path.open(encoding='utf-8') as stream:
        line = next(islice(stream, max(0, int(row['line']) - 1), int(row['line'])), None)
    return json.loads(line) if line else None


def _indexed_overlays(db, root, scope, symbol, cutoff, outcome):
    cutoff = cutoff.isoformat() if hasattr(cutoff, 'isoformat') else str(cutoff)
    wanted = [*scope['models'], *scope['volatilityModels']]
    rows = {row['model']: dict(row) for row in (
        db.execute("""SELECT id,model,ledger,line,status,reason FROM forecast
                      WHERE ticker=? AND cutoff=? ORDER BY model""", (symbol, cutoff)).fetchall()
    )}
    overlays, coverage = [], []
    for model in wanted:
        row = rows.get(model)
        if not row:
            coverage.append(dict(component=model, status='pending'))
            continue
        status = row['status'] or 'pending'
        if status != 'complete':
            coverage.append(dict(component=model, status=status, reason=row.get('reason')))
            continue
        found = _indexed_forecast_line(root, row)
        if not found or (found.get('component'), found.get('cutoff'), found.get('symbol')) != (model, cutoff, symbol):
            coverage.append(dict(component=model, status='pending'))
            continue
        coverage.append(dict(component=model, status=found.get('status'), reason=found.get('reason')))
        if found.get('status') != 'complete':
            continue
        overlays.append({key: found[key] for key in (
            'component', 'family', 'use', 'task', 'phase', 'status', 'cutoff', 'timeframe',
            'horizon', 'origin', 'targets', 'native', 'normalized', 'seconds', 'forecastId', 'metrics'
        ) if key in found})
        overlays[-1].update(history=[], actual=[outcome])
    return overlays, coverage


def _indexed_count_evidence(db, symbol, cutoff, outcome, scope, kronos):
    cutoff = cutoff.isoformat() if hasattr(cutoff, 'isoformat') else str(cutoff)
    reading = db.execute("""SELECT cutoff,value,participating,source FROM count_reading
                            WHERE ticker=? AND cutoff=?""", (symbol, cutoff)).fetchone()
    if not reading:
        return None
    accuracy = {row['model']: row['correct'] for row in db.execute(
        """SELECT model,correct FROM accuracy
           WHERE ticker=? AND cutoff=? AND lead=1""", (symbol, cutoff)).fetchall()}
    forecast_ids = {row['model']: row['id'] for row in db.execute(
        """SELECT model,id FROM forecast WHERE ticker=? AND cutoff=?""", (symbol, cutoff)).fetchall()}
    contributions = db.execute(
        """SELECT model,vote,fit,value FROM contribution
           WHERE ticker=? AND cutoff=? AND lead=1 ORDER BY model""", (symbol, cutoff)).fetchall()
    votes = []
    for row in contributions:
        vote = int(row['vote'] or 0)
        resolved = accuracy.get(row['model'])
        votes.append(dict(
            component=row['model'], configurationId=row['model'],
            forecastId=forecast_ids.get(row['model']), vote=vote,
            fitFactor=row['fit'], contribution=row['value'],
            prediction=vote, correct=None if resolved is None else bool(resolved),
            actual=None if resolved is None else vote if resolved else -vote,
        ))
    count = reading['value']
    target = outcome['timestamp']
    candle = dict(target=target, availableAfter=outcome['availableAfter'], count=count,
                  directionalCount=count, investmentCount=count, votes=votes)
    return dict(
        timeframe=scope['timeframe'], horizon=1, cutoff=reading['cutoff'], target=target,
        availableAfter=outcome['availableAfter'], count=count, directionalCount=count,
        investmentCount=count, participating=reading['participating'],
        supporting=sum(1 for vote in votes if vote['vote'] > 0),
        opposing=sum(1 for vote in votes if vote['vote'] < 0),
        neutral=sum(1 for vote in votes if vote['vote'] == 0),
        recordedKronosPolicy=kronos, votes=votes, candles=[candle],
    )


def _indexed_count_configuration(root, scope, mode):
    manifest = _read_report(root, 'optimization-manifest.json') or {}
    config = next((item for stage in manifest.get('stages', {}).values()
                   for item in stage.get('configurations', ()) if item.get('mode') == mode), None)
    if config is None:
        return None
    pyramid = config.get('pyramid')
    exit_mode = config.get('exit')
    volatility = config.get('volatilityPyramid')
    entry = config.get('entry')
    thresholds = {**scope['thresholds'],
                  'pyramid': {**scope['thresholds']['pyramid'], 'mode': pyramid if pyramid in ('raw', 'adaptive') else 'raw'}}
    return dict(
        entry=False,
        exit=exit_mode if exit_mode not in ('strategy', 'original', 'off', None) else None,
        pyramid=pyramid if pyramid in ('raw', 'adaptive') else None,
        volatilityPyramid=False if volatility in ('off', 'original', None)
        else True if volatility in ('normalized', 'normalized_multiplier') else volatility,
        volatilityEntry=entry if entry not in ('original', 'off', None) else None,
        exitTrainingReference=config.get('exitTrainingReference') or 'base',
        thresholds=thresholds, kronos=config.get('kronos'),
    )


def _indexed_arm(root, scope, db, indexed, symbol, bars):
    bot = indexed['bot'].removesuffix('/long')
    baseline = _read_report(root, f'{symbol}-baseline.json') or {}
    settings = (((baseline.get('bots', {}).get(f'{bot}/long', {}) or {}).get('base') or {}).get('settings'))
    if not settings:
        candidate_file = scope.get('strategyDefinitions')
        definitions = _read_report(root, candidate_file) if isinstance(candidate_file, str) else {}
        definition = next((row for row in (definitions or {}).get('compatible', ())
                           if row.get('id') == bot), None)
        if not definition or not definition.get('rules'):
            return None
        from app.python_models.indicator_bot_rules import StrategyRules
        from app.python_models.workbench_bots import BotSettings
        settings = BotSettings().model_dump(mode='json')
        rules = StrategyRules.model_validate(definition['rules']).model_dump(mode='json')
        for group in ('entry', 'exit', 'short'):
            for rule in rules[group].get('rules', ()):
                if rule.get('signalLength') == 0:
                    rule.pop('signalLength')
                if rule.get('lookback') == 0:
                    rule.pop('lookback')
        settings['strategy'] = rules
    config = None if indexed['mode'] == 'base' else _indexed_count_configuration(root, scope, indexed['mode'])
    if indexed['mode'] != 'base' and config is None:
        return None
    times = {row['session']: row.get('timestamp') for row in bars}
    rows = db.execute("""SELECT id,order_id,session,side,quantity,price,fee FROM fill
                         WHERE simulation=? ORDER BY session,id""", (indexed['id'],)).fetchall()
    fills = []
    for row in rows:
        suffix = str(row['id']).rsplit('/', 1)[-1]
        fills.append(dict(
            id=int(suffix) if suffix.isdigit() else len(fills) + 1, orderId=row['order_id'],
            timestamp=times.get(row['session']), session=row['session'], symbol=symbol,
            side=row['side'], quantity=row['quantity'],
            price=row['price'], fee=row['fee'], tradeCost=row['fee'], status='fill', orderType='market',
        ))
    decisions = [dict(row) for row in db.execute(
        """SELECT session,cutoff,action,order_id AS orderId,add_path,order_status,exit_reason
           FROM decision WHERE simulation=? ORDER BY session""", (indexed['id'],)).fetchall()]
    for row in decisions:
        row['barTimestamp'] = times.get(row['session'])
        row['stop'] = None
        row['indicators'] = {}
    return dict(
        endingEquity=indexed['end'], startingEquity=indexed['start'], allFills=fills,
        sessionDecisions=decisions, settings=settings, countConfiguration=config, bot=indexed['bot'],
    )


def _annual_candle(root, scope, result_id, day):
    from app.python_models.trade_count import timestamp
    from app.python_models.trading_chart_context import read_chart_context, supertrend
    from app.python_models.trading_workbench_runs import _supercandle_payload

    parts = result_id.split('/')
    if len(parts) != 3:
        raise TradingBoundaryError('Select a saved annual simulation.')
    symbol, bot, mode = parts
    days = scope['scoredSessions']
    indexed=_indexed_annual_simulation(root,result_id=result_id)
    indexed=indexed if (indexed and indexed.get('ticker')==symbol and indexed.get('bot')==f'{bot}/long'
                        and indexed.get('mode')==mode) else None
    orb=None
    if symbol in scope['symbols'] and mode.startswith('orb-') and bot==_orb_bot(mode[4:]):
        folder=root/'counttrader'/symbol/mode[4:]
        index=_read_report(folder,'index.json')
        if index and day in index['sessions']:
            with gzip.open(folder/'replay.json.gz','rt',encoding='utf8') as stream:
                orb=json.load(stream)
    saved_harvest=next((saved for _,_,saved in _harvest_replays(root,symbol,bot=bot,mode=mode)),None) \
        if symbol in scope['symbols'] and mode in FROG_HARVEST_MODES else None
    extension = (_extended_native_arm(root, symbol, bot, scope['startingCapital'])
                 if symbol in scope['symbols'] and mode=='base' and bot not in scope['botRoster'] else None)
    if (symbol not in scope['symbols'] or day not in days or
            (mode not in scope['modeLabels'].get(bot,{}) and not indexed and saved_harvest is None and orb is None and extension is None)):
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
    indexed_arm = None
    if indexed:
        with closing(_annual_database(root)) as db:
            db.row_factory = sqlite3.Row
            overlays, coverage = _indexed_overlays(db, root, scope, symbol, cutoff, outcome)
            indexed_arm = _indexed_arm(root, scope, db, indexed, symbol, bars)
            if indexed_arm is None:
                raise TradingBoundaryError('The saved Count configuration is unavailable for this simulation.')
            count = None if mode == 'base' else _indexed_count_evidence(
                db, symbol, cutoff, outcome, scope,
                (indexed_arm.get('countConfiguration') or {}).get('kronos'))
        if count:
            count = dict(count, recordedKronosPolicy=indexed_arm['countConfiguration'].get('kronos'))
        report = {}
    else:
        overlays, coverage = [], []
        for model in (() if mode=='base' else orb['roster'] if orb else scope['models'] + scope['volatilityModels']):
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

        evidence_name=None
        report = {} if orb or mode=='base' else _read_report(root, evidence_name or f'{symbol}-{len(days)}-session-results.json') or {}
        name = f'{bot}/long'
        arm = indexed_arm or extension or report.get('bots', {}).get(name, {}).get(mode)
        if arm is None and mode == 'base':
            arm = ((_read_report(root, f'{symbol}-baseline.json') or {}).get('bots', {}).get(name, {}).get(mode))
        count = next((value for key,value in report.get('counts', {}).items() if timestamp(key) == cutoff), None)
        if orb:
            count=orb['counts'].get(day)
        elif count:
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
    if indexed:
        arm = indexed_arm
    else:
        arm = extension or report.get('bots', {}).get(f'{bot}/long', {}).get(mode)
        if arm is None and mode == 'base':
            arm = ((_read_report(root, f'{symbol}-baseline.json') or {}).get('bots', {})
                   .get(f'{bot}/long', {}).get(mode))
    volatility = {} if mode=='base' else (_read_report(root, f'{symbol}-volatility-count-active-ledger.json') or {}).get('rows', {})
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
        liquidity = _saved_liquidity(root, symbol, scope['feed'], bars[:index], cutoff, include_profile=False)
        context['profile'] = liquidity.pop('profile', context['profile'])
        context['liquidity'] = liquidity
    context['supertrend'] = supertrend(history)
    from app.python_models.trading_chart_context import add_replay_indicators
    add_replay_indicators(overlays, bars[:index])
    simulation = None if arm is None else dict(endingValue=arm['endingEquity'], computeSeconds=0,
                                               fills=arm.get('allFills', []), decisions=arm.get('sessionDecisions', []))
    starting_capital=arm['startingEquity'] if arm is not None else None
    if saved_harvest:
        simulation=dict(endingValue=saved_harvest['equity'][-1]['equity'],
            computeSeconds=saved_harvest.get('processSeconds',0),fills=_harvest_fills(saved_harvest),
            decisions=saved_harvest.get('permissionDecisions',[]),harvests=saved_harvest.get('reductions',[]))
        starting_capital=saved_harvest['equity'][0]['equity']
    parameters = (arm or {}).get('settings')
    scalp_opening = False
    if orb:
        run_index = _read_report(folder,'index.json')
        summary=run_index['summary']
        settings=run_index.get('settings',{})
        parameters=settings
        scalp_opening=settings.get('opening_entry_deadline_minutes')==70 or settings.get('short_opening_scalp',False)
        simulation=dict(endingValue=summary['endingEquity'],computeSeconds=0,fills=orb['fills'],
                        decisions=orb['decisions'],assignments=orb.get('assignments',[]))
        starting_capital=summary['startingCapital']
    return dict(symbol=symbol, timeframe=scope['timeframe'], feed=scope['feed'], date=day, cutoff=cutoff.isoformat(), origin=origin,
                actual=[outcome], history=history, context=context, overlays=overlays, coverage=coverage,
                modelRoster=list(dict.fromkeys([*(_replay_roster(arm,orb,saved_harvest,count,risk,aligned) or []),
                    *(mark['component'] for mark in (supercandle or {}).get('marks',[]) if mark.get('component'))]))
                    if supercandle else _replay_roster(arm,orb,saved_harvest,count,risk,aligned),
                resultId=result_id, bot=bot, title=_orb_name(bot) if orb else
                FROG_HARVEST_LABELS[mode] if saved_harvest else 'Original bot' if extension else scope['modeLabels'].get(bot,{}).get(mode,mode.replace('_',' ')),
                performance={k:indexed[k] for k in ('pnl','drawdown','fees','trades')} if indexed else None,
                countConfiguration=(arm or {}).get('countConfiguration'),period=[days[0],days[-1]],
                simulation=simulation,capital=starting_capital,parameters=parameters,countEvidence=count,supercandle=supercandle,
                volatilityCount=risk.get('volatilityCount') if risk else None,
                volatilityModels=risk.get('models', {}) if risk else {},
                intraday=_saved_intraday_models(root,symbol,day,days,scalp_opening,
                    decision_minutes=settings.get('opening_entry_deadline_minutes'),
                    lifecycle=settings.get('opening_forecast_bars')==12 and settings.get('short_opening_scalp',False),
                    midday=settings.get('midday_forecast_bars')==6 and settings.get('middayTimeframe')=='30Min')
                    if orb and bot=='counttrader' else None)


def _saved_intraday_models(root, symbol, day, sessions, morning70=False, *, decision_minutes=None, lifecycle=False,midday=False):
    from app.python_models.observed_trend import observed_trend_series
    from app.python_models.trade_count import timestamp
    from app.python_models.trading_chart_context import _observed_volume_mix

    directory = f'counttrader/intraday-models/{symbol}'
    directional = _read_report(root,f'{directory}/'+('morning70-direction.json' if morning70 else 'opening-direction.json')) or {}
    file = 'kronos-morning70.json' if morning70 else 'kronos-opening-5min.json'
    if lifecycle:
        file = 'kronos-opening-hour.json'
    opening = (_read_report(root,f'{directory}/{file}') or {}).get('readings',{}).get(day,{})
    paths = []
    for kind, label, color in (('bolt','Bolt upside','#52d7a2'),('chronos2','Chronos-2 downside','#f09b73')):
        tag = 'morning70' if morning70 else 'first30'
        name = f'{kind}-opening.json' if lifecycle else f'{kind}-{tag}-opening.json'
        reading = (_read_report(root,f'{directory}/{name}') or {}).get('readings',{}).get(day)
        if reading:
            points = [dict(timestamp=t,value=p) for t,p in zip(reading['targets'],reading['pricePath'],strict=True)]
            paths.append(dict(model=label,color=color,side=reading['side'],
                points=[dict(timestamp=reading['cutoff'],value=reading['origin']),
                        *(points if morning70 else points[2::3])]))
    votes = [reading for slot in directional.get('slots',{}).values() for reading in slot['readings'] if reading['day']==day]
    if lifecycle:
        continuation = _read_report(root,f'{directory}/'+('granular-direction.json' if midday else 'continuation-direction.json')) or {}
        completed = opening.get('actual') or []
        votes = [row for row in votes if completed and timestamp(row['timestamp']) < timestamp(completed[-1]['availableAfter'])]
        votes.extend(row for slot in continuation.get('slots',{}).values() for row in slot['readings'] if row['day']==day
                     and (not midday or (completed and timestamp(row['timestamp'])>=timestamp(completed[-1]['availableAfter'])
                          and timestamp(row['target'])<=timestamp(completed[-1]['availableAfter'])+timedelta(hours=3))))
    if not votes and not paths and not opening:
        return None
    prior = sessions[sessions.index(day)-1] if sessions.index(day) else None
    retained = {}
    for suffix in ('-annual-prefix','-holdout',''):
        packet = _read_report(root,f'liquidity-aware-count/{symbol}-five-minute-liquidity-observations{suffix}.json') or {}
        if (packet.get('symbol'),packet.get('feed'),packet.get('sourceTimeframe'))!=(symbol,'sip','5Min'):
            continue
        for session in (prior,day):
            if session not in retained and session in packet.get('sessions',{}):
                retained[session] = packet['sessions'][session]
    if not retained.get(day):
        return None
    prior_bars, realized = retained.get(prior,[]), retained[day]
    source = [*prior_bars,*realized]
    opening_bars = 12 if lifecycle else 14 if morning70 else 6
    close_times = {bar['timestamp']:bar['timestamp'] for bar in source[:len(prior_bars)+opening_bars]}
    history = source[:len(prior_bars)+opening_bars]
    offset = opening_bars
    while offset < len(realized):
        stride = (3 if 48 <= offset < 60 else 6) if midday else (12 if lifecycle else 6)
        window = realized[offset:offset+stride]
        offset += stride
        if len(window)!=stride:
            continue
        first,last = window[0],window[-1]
        history.append(dict(timestamp=first['timestamp'],availableAfter=last['availableAfter'],
            open=first['open'],high=max(row['high'] for row in window),low=min(row['low'] for row in window),
            close=last['close'],volume=fsum(row['volume'] for row in window)))
        close_times[last['timestamp']] = first['timestamp']
    measured = observed_trend_series(source,'5Min')
    def place(rows):
        return [dict(row,timestamp=close_times[row['timestamp']]) for row in rows if row['timestamp'] in close_times]
    profile = dict(status='unavailable')
    context = dict(current=dict(status='unavailable',timeframe='5Min'),higher=dict(status='unavailable',timeframe='1Hour'),
        observedTrend=dict(momentum=place(measured['momentum']),bollinger=place(measured['bollinger']),
            averages=[dict(item,points=place(item['points'])) for item in measured['averages']]),
        profile=profile,liquidity=dict(volumeMix=_observed_volume_mix(history,source,'5Min')))
    early = (opening.get('premarket') or opening.get('priorOnly') or {}).get('forecasts',[])
    outcomes_rows = opening.get('actual',[])
    if lifecycle:
        name = 'kronos-midday-1030.json' if midday else 'kronos-continuation-1030.json'
        hourly = (_read_report(root,f'{directory}/{name}') or {}).get('readings',{}).get(day,{})
        early = [*opening.get('forecasts',[]),*hourly.get('forecasts',[])]
        outcomes_rows = [*outcomes_rows,*hourly.get('actual',[])]
    errors=[]
    if early:
        outcomes={timestamp(row['availableAfter']):row['close'] for row in outcomes_rows}
        for row in early:
            actual=outcomes.get(timestamp(row['availableAfter']))
            if actual is not None:
                errors.append(dict(timestamp=row['availableAfter'],forecast=row['close'],realized=actual,error=row['close']-actual))
        paths.extend((
            dict(model='Kronos forecast close',color='#e7bd77',
                 points=[dict(timestamp=row['availableAfter'],value=row['close']) for row in early]),
            dict(model='Measured close',color='#cce6ec',measured=True,
                 points=[dict(timestamp=row['availableAfter'],value=row['close'])
                         for i,row in enumerate(outcomes_rows if lifecycle else realized[:opening_bars])
                         if lifecycle or not morning70 or i%2==1]),
        ))
    return dict(history=history,context=context,paths=paths,directions=sorted(votes,key=lambda row:row['timestamp']),
                candles=early,sessionBars=len(history)-len(prior_bars),openingMinutes=60 if lifecycle else 70 if morning70 else 30,
                decisionMinutes=decision_minutes,forecastErrors=errors)


def _saved_row(run, instrument, bot, key, mode, capital):
    if not run:
        return None
    end = _number(run.get('endingValue',run.get('endingPortfolioValue')))
    pnl = end-capital if end is not None and capital is not None else None
    raw_drawdown = (run.get('metrics') or {}).get('max_drawdown')
    drawdown = _number(raw_drawdown.get('drawdown')) if isinstance(raw_drawdown,dict) else _number(raw_drawdown)
    fills = run.get('fills',[])
    fees = [_number(fill.get('tradeCost')) for fill in fills]
    measured=run.get('historicalPerformance') or {}
    per_dollar=measured.get('markedPerInvestedDollar')
    if per_dollar is None and pnl is not None and fills and not measured:
        deployed=fsum(_entry_principal_by_session(fills).values())
        per_dollar=pnl/deployed if deployed else None
    return dict(id=key,instrument=instrument,bot=bot,mode=mode,status=run.get('status','completed'),pnl=pnl,
                returnRate=pnl/capital if pnl is not None and capital else None,
                objectives=dict(profitPerInvestedDollar=per_dollar,
                                capitalDays=measured.get('investedDollarDays'),
                                lossAdjustedPerCapitalDay=measured.get('lossAdjustedEfficiency')),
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
                actual=receipt.get('actual') or []
                if actual and len(receipt.get('symbols') or [config['symbol']])==1:
                    row['sessions']=[bar.get('session') or bar['timestamp'][:10] for bar in actual]
                    row['replayDate']=row['sessions'][-1]
                    row['parameters']=config.get('botInputs',{}).get('settings')
                rows.append(row)
    return rows


def _quarterly_rows(report):
    rows=[]
    for symbol, record in report['active'].items():
        for key,label in (('historicalReference','Prior 64-session benchmark'),('benchmark','Forward benchmark')):
            item=record[key]
            rows.append(dict(id=f'{symbol}/{key}',instrument=symbol,bot='Underlying reference',mode=label,
                             modeKey=key,status='completed' if item.get('status')=='marked' else item['status'],
                             pnl=item.get('grossDirectionalPnlUsdPerReferenceShare'),
                             returnRate=item.get('profitPerInvestedDollar'),
                             objectives=dict(profitPerInvestedDollar=item.get('profitPerInvestedDollar'),
                                             capitalDays=item.get('investedDollarDaysPerReferenceShare'))))
        paper=record.get('paper') or {}
        measured=paper.get('performance') or {}
        rows.append(dict(id=f'{symbol}/paper',instrument=symbol,bot='Ticker assignments',mode='Broker paper',
                         modeKey='paper',status=record['currentTickerStatus'],pnl=measured.get('netProfit'),
                         trades=len(paper.get('assignments',[])),
                         objectives=dict(profitPerInvestedDollar=measured.get('profitPerInvestedDollar'),
                                         capitalDays=measured.get('investedDollarDays'),
                                         lossAdjustedPerCapitalDay=measured.get('lossAdjustedEfficiency'))))
    return rows


def _retained_candle(cursor, project, deck, card, run, result, day):
    """Read one exact simulation slot or study event, without invoking a strategy."""
    slot, _, branch = result.partition('/')
    cursor.execute("""SELECT p->>'symbol' AS symbol,p->>'timeframe' AS timeframe,p->>'bot' AS bot,
        p->'botInputs' AS inputs,p->'definition' AS definition,p->>'marketFeed' AS feed,
        p->'strategy' AS strategy,p->'screenBars' AS bars,e AS event
        FROM ag_catalog.trading_lifecycle_runs r
        CROSS JOIN LATERAL (SELECT r.data_provenance AS p) config
        CROSS JOIN LATERAL jsonb_array_elements(r.lifecycle_events) e
        WHERE r.project_id=%s AND r.deck_id=%s AND r.card_id=%s AND r.lifecycle_run_id=%s
        AND r.mode='workbench' AND (e->>'id'=%s OR e->>'slot'=%s) LIMIT 1""", (project,deck,card,run,result,slot))
    row=cursor.fetchone()
    if not row:
        raise TradingBoundaryError('The exact saved candle receipt is unavailable.')
    event=row['event']
    if event.get('slot')==slot and branch in ('baseline','conditioned'):
        saved=event.get('simulation') or {}
        simulation=saved.get(branch)
        if not simulation or len(saved.get('symbols') or [row['symbol']])!=1 or not saved.get('origin'):
            raise TradingBoundaryError('This result does not contain a single-market candle replay.')
        return dict(resultId=result,symbol=row['symbol'],timeframe=row['timeframe'],bot=row['bot'],title=row['bot'],
            parameters=(row['inputs'] or {}).get('settings'),assumptions=row['inputs'],capital=saved.get('capital'),
            simulation=simulation,history=saved.get('history') or [],actual=saved.get('actual') or [],
            origin=saved['origin'],cutoff=saved['cutoff'],date=day,overlays=[],coverage=[],modelRoster=[],countEvidence=None)
    bars=row['bars'] or []
    sessions=[item['session'] for item in event.get('equity',[])]
    day=sessions[-1] if day=='latest' and sessions else day
    definition=row['definition'] or {}
    if event.get('status')!='completed' or day not in sessions or not bars or definition.get('timeframe')!='1Day':
        raise TradingBoundaryError('This result has no retained daily candles at the selected session.')
    index=next((i for i,bar in enumerate(bars) if bar['session']==day),0)
    if not index:
        raise TradingBoundaryError('The saved study has no candle before the requested session.')
    genome=event.get('genome') or {}
    strategy=genome.get('strategy') or row['strategy'] or {}
    origin=bars[index-1]
    bot=strategy.get('bot') or definition['bot']
    return dict(resultId=result,symbol=definition['ticker'],timeframe='1Day',bot=bot,title=bot,
        parameters=strategy.get('settings'),assumptions={k:strategy[k] for k in ('startingCapital','feeBps','slippagePerShare') if k in strategy},
        capital=strategy.get('startingCapital') or (row['strategy'] or {}).get('startingCapital'),
        simulation=dict(endingValue=event['equity'][-1]['equity'],computeSeconds=0,
            fills=event.get('fills') or [],decisions=event.get('decisions') or []),
        history=bars[max(0,index-400):index],actual=[bars[index]],origin=origin,cutoff=origin['availableAfter'],date=day,
        feed=row['feed'],overlays=[],coverage=[],modelRoster=[],countEvidence=None)


def _market_bot_results(cursor,project,deck,card,symbol):
    cursor.execute("""SELECT DISTINCT ON (p->>'bot') r.lifecycle_run_id::text AS run_id,p->>'bot' AS bot,
        e->>'slot' AS slot, (e#>>'{simulation,capital}')::float AS capital,
        COALESCE(e#>>'{simulation,baseline,endingValue}',e#>>'{simulation,baseline,endingPortfolioValue}')::float AS ending,
        COALESCE(e#>>'{simulation,actual,-1,session}',left(e#>>'{simulation,actual,-1,timestamp}',10)) AS session
        FROM ag_catalog.trading_lifecycle_runs r CROSS JOIN LATERAL (SELECT r.data_provenance p) c,
        LATERAL jsonb_array_elements(r.lifecycle_events) e
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='workbench' AND symbols @> jsonb_build_array(%s::text)
          AND p->>'symbol'=%s AND p->>'timeframe'='1Day' AND p->>'bot' IS NOT NULL
          AND e->>'slot' LIKE 'bot@%%' AND jsonb_typeof(e#>'{simulation,baseline}')='object'
          AND jsonb_array_length(COALESCE(e#>'{simulation,actual}','[]'::jsonb))>0
          AND COALESCE(jsonb_array_length(e#>'{simulation,symbols}'),1)=1
        ORDER BY p->>'bot',r.created_at DESC,e->>'slot'""",(project,deck,card,symbol,symbol))
    rows=[dict(id=f"{r['slot']}/baseline",runId=r['run_id'],instrument=symbol,bot=r['bot'],mode='Saved backtest',
               status='completed',pnl=r['ending']-r['capital'] if r['ending'] is not None and r['capital'] is not None else None,
               sessions=[r['session']],replayDate=r['session']) for r in cursor.fetchall() if r['session']]
    root,scope=_attached_study(project)
    if root:
        annual=(root.parent/ANNUAL_STUDY).resolve()
        reference=_read_report(annual,'scope.json') if annual.parent==root.parent else None
        if reference and symbol in reference['symbols']:
            best=_indexed_annual_simulation(annual,ticker=symbol)
            if best:
                bot=best['bot'].removesuffix('/long')
                rows.append(dict(id=f"{symbol}/{bot}/{best['mode']}",runId='annual-study',instrument=symbol,bot=bot,
                    mode='Annual Count',status='completed',pnl=best['pnl'],drawdown=best['drawdown'],
                    sessions=reference['scoredSessions'],replayDate=reference['scoredSessions'][-1]))
            tested={row['bot'] for row in rows}
            original=_annual_study_view(annual,{**reference,'symbols':[symbol]},bots_only=True)
            rows.extend({**row,'runId':'annual-study','sessions':[row.get('replayDate') or original['end']]}
                        for row in original['rows'] if row['status']=='completed' and row['bot'] not in tested)
    return {'runs':[],'selected':{'id':'market-bots','title':symbol,'status':'saved','rows':rows}}


def quant_backtests(project,deck,card,run_id=None, *, start=None, end=None, result_ids=(), replay_date=None, bots_only=False, market_symbol=None):
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _require_forecast_card(cursor,project,deck,card)
        if authority['runtime_profile']!='quant-analyst':
            raise TradingBoundaryError('Quant Backtests needs the saved Quant Card.')
        if replay_date and len(result_ids)==1 and run_id in (None,'','annual-study'):
            attached,_=_attached_study(project)
            annual_root=(attached.parent/ANNUAL_STUDY).resolve() if attached else None
            annual_scope=(_read_report(annual_root,'scope.json') if annual_root and annual_root.parent==attached.parent else None)
            if annual_scope and _indexed_annual_simulation(annual_root,result_id=result_ids[0]):
                day=annual_scope['scoredSessions'][-1] if replay_date=='latest' else replay_date
                return {'replay':_annual_candle(annual_root,annual_scope,result_ids[0],day)}
        if bots_only and market_symbol and not run_id and not replay_date:
            return _market_bot_results(cursor,project,deck,card,market_symbol.strip().upper())
        if run_id and replay_date and len(result_ids)==1:
            try:
                identity=UUID(run_id)
            except ValueError:
                identity=None
            if identity:
                return {'replay':_retained_candle(cursor,project,deck,card,identity,result_ids[0],replay_date)}
        cursor.execute("""SELECT lifecycle_run_id,mode,status,created_at,
              COALESCE(data_provenance->>'bot',snapshot->'request'->>'bot') AS bot,symbols
            FROM ag_catalog.trading_lifecycle_runs WHERE project_id=%s AND deck_id=%s AND card_id=%s
            AND (mode='local_backtest' OR (mode='workbench' AND data_provenance->>'bot' IS NOT NULL))
            ORDER BY created_at DESC,lifecycle_run_id DESC""",(project,deck,card))
        saved = {str(row['lifecycle_run_id']):row for row in cursor.fetchall()}
        choices = [dict(id=key,title=f"{row['bot'] or 'Simulation'} · {', '.join(row['symbols'] or [])}",
                        status=row['status'],createdAt=row['created_at'].isoformat()) for key,row in saved.items()]
        from app.python_models.quarterly_paper_study import quarterly_study_view
        quarterly=quarterly_study_view(project,deck)
        if quarterly['status']=='available':
            manifest, report=quarterly['manifest'],quarterly['report']
            study=dict(id=quarterly['studyId'],title='Quarterly paper study · Dec 11–18, 2026',
                       status=report['phase'],createdAt=manifest['originUtc'])
            choices.append(study)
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
        if root:
            from app.python_models.quant_queue_results import queue_choices, queue_view, queue_replay
            queue_root=root.parent/'annual-research-queue'
            choices.extend(queue_choices(queue_root))
            if run_id and run_id.startswith('queue/'):
                if replay_date and len(result_ids)==1:
                    return {'replay':queue_replay(queue_root,run_id,result_ids[0],replay_date)}
                return {'runs':choices,'selected':queue_view(queue_root,run_id,start=start,end=end,result_ids=result_ids)}
        if not choices:
            return {'runs':[],'selected':None}
        selected = run_id or choices[0]['id']
        if quarterly['status']=='available' and selected==quarterly['studyId']:
            return {'runs':choices,'selected':dict(study,start=manifest['studySessions'][0]['date'],
                end=manifest['targetDate'],reportedAt=report['reportedAtUtc'],rows=_quarterly_rows(report))}
        if annual_scope and selected=='annual-study':
            if replay_date and len(result_ids) == 1:
                day=annual_scope['scoredSessions'][-1] if replay_date=='latest' else replay_date
                return {'replay': _annual_candle(annual_root, annual_scope, result_ids[0], day)}
            return {'runs':choices,'selected':_annual_study_view(annual_root,annual_scope,start=start,end=end,result_ids=result_ids,
                                                               bots_only=bots_only)}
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
