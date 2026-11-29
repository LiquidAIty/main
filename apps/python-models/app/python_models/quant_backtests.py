# Entity: Trading
# Relationship: Projects saved Quant simulations and the attached study into the existing Backtests view.

import json
from math import isfinite
from os import environ
from pathlib import Path

from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _require_forecast_card
from app.python_models.trading_workbench_runs import read_run


MODES = {'base':'Original bot','entry':'Entry adjustment','exits':'Exit adjustment',
         'adds':'Pyramiding adjustment','complete':'Full Confidence Count'}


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
            for key, mode in MODES.items():
                record = dict(id=f'{symbol}/{bot}/{key}',instrument=symbol,bot=bot,mode=mode,status='pending')
                if arm := arms.get(key):
                    if arm.get('status') in ('running','pending','failed','error'):
                        record.update(status='failed' if arm['status']=='error' else arm['status'],reason=arm.get('reason'))
                        rows.append(record)
                        continue
                    attribution = arm.get('differenceFromBase') or {}
                    record.update(status='completed',pnl=arm['endingEquity']-arm['startingEquity'],
                        returnRate=arm.get('netReturnOnStartingEquity'),drawdown=arm.get('maxDrawdown'),
                        costs=arm.get('costsPaid'),exposure=arm.get('peakExposure'),
                        details=dict(equity=_equity(arm.get('equitySeries',()),arm['startingEquity']),
                                     fills=arm.get('allFills',[]),countHistory=_count_history(arm),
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


def quant_backtests(project,deck,card,run_id=None):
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
        active = _study_view(root,scope) if scope else None
        if active:
            choices.insert(0,{k:active[k] for k in ('id','title','status')})
        if not choices:
            return {'runs':[],'selected':None}
        selected = run_id or choices[0]['id']
        if active and selected==active['id']:
            return {'runs':choices,'selected':active}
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
