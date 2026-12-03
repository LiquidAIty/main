# Entity: Trading
# Relationship: Evaluates Quant design spaces against recorded annual simulations and returns their financial evidence.

import sqlite3
from contextlib import closing
from math import isfinite
from pathlib import Path

from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from app.python_models.postgres import connect_postgres
from app.python_models.quant_backtests import ANNUAL_STUDY, _attached_study, _read_report
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _require_forecast_card


METRICS = {'peak_commitment':'Peak committed principal ($)', 'pnl': 'Net P&L ($)', 'capital_return': 'Return on deployed capital',
           'drawdown': 'Maximum drawdown', 'exposure': 'Peak closing exposure ($)', 'fees': 'Fees ($)',
           'trades': 'Completed trades', 'pyramid_fills': 'Pyramid fills', 'count_exits': 'Count exits'}
PARAMETERS = ('entry', 'pyramid', 'exit', 'volatilityPyramid', 'kronos')


class BotLookup(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['ticker_results']
    projectId: str
    deckId: str
    cardId: str
    ownerUserId: str | None = None
    ticker: str = ''
    mode: str = ''
    resultId: str = Field(default='', max_length=200)


def ticker_results(project, deck, card, ticker='', mode='', result_id=''):
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cur:
        caller=_require_forecast_card(cur,project,deck,card,write=False)
        if not caller['enabled'] or caller['runtime_profile'] not in ('quant-analyst','trading'):
            raise TradingBoundaryError('A saved Quant or Trader Card is required to read study evidence.')
        attached,_=_attached_study(project)
        if not attached: raise TradingBoundaryError('No saved annual market study is attached to this Project.')
        root=(attached.parent/ANNUAL_STUDY).resolve()
        if root.parent!=attached.parent: raise TradingBoundaryError('Invalid attached study.')
        manifest=_read_report(root,'optimization-manifest.json')
        if not manifest: raise TradingBoundaryError('The attached study has no published optimization manifest.')
        ticker=ticker.strip().upper() or manifest['symbols'][0]
        modes=sorted({c['mode'] for stage in manifest['stages'].values() for c in stage['configurations']})
        if mode and mode not in modes: raise TradingBoundaryError('Unknown study configuration.')
        # Return only historical summaries published by a Quant Card in this Project and deck.
        cur.execute("""SELECT r.lifecycle_run_id AS id,coalesce(r.data_provenance->>'control',r.status) AS status,
            r.data_provenance->'definition' AS definition,r.data_provenance->'savedSolutions' AS selected,
            (SELECT coalesce(jsonb_agg(jsonb_build_object('id',e->'id','status',e->'status','metrics',e->'metrics','reason',e->'reason',
                         'phase',e->'phase','family',e->'genome'->'category','genes',e->'genome'->'genes','receipt',e->'sourceReceipt')),'[]')
             FROM jsonb_array_elements(r.lifecycle_events) e) AS candidates
            FROM ag_catalog.trading_lifecycle_runs r JOIN ag_catalog.agent_card_revisions rev ON rev.revision_id=r.card_revision_id
            WHERE r.project_id=%s AND r.deck_id=%s AND rev.runtime_profile='quant-analyst' AND r.mode='workbench'
            AND r.data_provenance->>'format'='quant.count-study.v1' AND r.data_provenance->'definition'->>'ticker'=%s
            ORDER BY r.created_at DESC""",(project,deck,ticker))
        studies=cur.fetchall()
    report=dict(ticker=ticker,markets=manifest['symbols'],modes=modes,period=manifest['dateRange'],
                pnlBasis='Ending marked account equity minus starting equity, after recorded simulated transaction fees.',
                startingCapital=None,simulations=0,ranking=[],studies=studies,replay=None)
    if ticker not in manifest['symbols']: return report
    scope=_read_report(root,'scope.json')
    dbpath=(root/'annual-research.sqlite').resolve()
    if dbpath.parent!=root: raise TradingBoundaryError('Invalid simulation index.')
    with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        if result_id:
            row=db.execute('SELECT * FROM simulation WHERE ticker=? AND id=?',(ticker,result_id)).fetchone()
            if not row or row['mode'] not in modes: raise TradingBoundaryError('Simulation unavailable for the selected market.')
            return dict(simulation=dict(row),months=[dict(r) for r in db.execute(
                'SELECT month,pnl,equity FROM month WHERE simulation=? ORDER BY month',(result_id,))],
                fills=[dict(r) for r in db.execute('SELECT session,side,price,quantity,fee FROM fill WHERE simulation=? ORDER BY session,id',(result_id,))])
        records=[dict(r) for r in db.execute("""SELECT id,bot,mode,pnl,realized,unrealized,fees,drawdown,deployed,
                 exposure,capital_return,trades,pyramid_fills,start,end
                 FROM simulation WHERE ticker=? ORDER BY pnl DESC,id""",(ticker,)) if r['mode'] in modes]
    bases={r['bot']:r for r in records if r['mode']=='base'}
    best={}
    for r in records:
        if mode and r['mode']!=mode: continue
        if r['bot'] not in best:
            best[r['bot']]=dict(**r,original=bases.get(r['bot']))
    days=scope['scoredSessions']
    # The default chart opens the original Buy and Hold history as a market reference.
    reference=bases.get('buy_and_hold/long')
    replay=dict(resultId=f'{ticker}/buy_and_hold/base',symbol=ticker,date=days[-1],sessions=days) if reference else None
    if replay:
        market=_read_report(root,f'market/{ticker}-daily.json')
        if market:
            replay['previewHistory']=[bar for bar in market['rows'] if bar['session']<days[-1]][-60:]
    return dict(report,simulations=len(records),startingCapital=scope['startingCapital'],ranking=list(best.values()),replay=replay)


class DesignQuery(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ownerUserId: str | None = None
    studyId: str | None = None
    cohort: Literal['training','validation'] | None = None
    projectId: str
    deckId: str
    cardId: str
    ticker: str = ''
    bot: str = ''
    parameters: dict[str, list[str]] = Field(default_factory=dict, max_length=5)
    objectives: dict[str, str] = Field(default_factory=lambda: {'pnl': 'max', 'drawdown': 'min', 'peak_commitment': 'min'}, min_length=1, max_length=24)
    limits: dict[str, tuple[float | None, float | None]] = Field(default_factory=dict, max_length=24)
    solution: str = Field(default='', max_length=250)


def frontier(rows, objectives):
    """Keep ties. A feasible point dominates another only if strictly better on at least one objective."""
    best = []
    for row in rows:
        values = [row.get(key) for key in objectives]
        if any(value is None or not isfinite(value) for value in values):
            continue
        point = tuple(value if direction == 'max' else -value for value, direction in zip(values, objectives.values()))
        if any(other != point and all(a >= b for a, b in zip(other, point)) for _, other in best):
            continue
        best = [(key, other) for key, other in best
                if other == point or not all(a >= b for a, b in zip(point, other))]
        best.append((row['id'], point))
    return [key for key, _ in best]


def explore(root: Path, query: DesignQuery):
    manifest = _read_report(root, 'optimization-manifest.json')
    if not manifest:
        raise TradingBoundaryError('This study has no saved optimization definition.')
    configurations = {config['mode']: config for stage in manifest['stages'].values() for config in stage['configurations']}
    if any(key not in PARAMETERS for key in query.parameters):
        raise TradingBoundaryError('Unknown design parameter.')
    if any(key not in METRICS or direction not in ('min', 'max') for key, direction in query.objectives.items()):
        raise TradingBoundaryError('Invalid optimization objective.')
    for key, (low, high) in query.limits.items():
        if key not in METRICS or any(not isfinite(v) for v in (low, high) if v is not None) or (
                low is not None and high is not None and low > high):
            raise TradingBoundaryError('Invalid constraint bounds.')
    database = (root / 'annual-research.sqlite').resolve()
    if database.parent != root or not database.is_file():
        raise TradingBoundaryError('The attached study has no published simulation database.')
    ticker = query.ticker or manifest['symbols'][0]
    if ticker not in manifest['symbols']:
        raise TradingBoundaryError('Choose a market from the attached study.')
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        from itertools import groupby
        from app.python_models.quant_study_policy import principal_balances
        fills=db.execute('''SELECT f.simulation,f.side,f.quantity,f.price,f.fee AS tradeCost FROM fill f
            JOIN simulation s ON s.id=f.simulation WHERE s.ticker=? ORDER BY f.simulation,f.session,
            CAST(substr(f.id,length(f.simulation)+2) AS INTEGER)''',(ticker,))
        peaks={key:max(principal for _,principal,_ in principal_balances(group))
               for key,group in groupby(fills,key=lambda f:f['simulation'])}
        candidates = db.execute('SELECT * FROM simulation WHERE ticker=? ORDER BY bot,mode', (ticker,))
        rows = []
        detail = None
        for item in candidates:
            item=dict(item,peak_commitment=peaks.get(item["id"],0. if item["exposure"]==0 else None))
            config = configurations.get(item['mode'])
            if config is None or (query.bot and item['bot'] != query.bot):
                continue
            if any(allowed and config.get(key, 'unspecified') not in allowed for key, allowed in query.parameters.items()):
                continue
            if any(item[key] is None or (lo is not None and item[key] < lo) or (hi is not None and item[key] > hi)
                   for key, (lo, hi) in query.limits.items()):
                continue
            rows.append({key: item[key] for key in ('id', 'bot', 'mode', *METRICS)})
            if query.solution == item['id']:
                base = (_read_report(root, f'{ticker}-baseline.json') or {}).get('bots', {}).get(item['bot'], {}).get('base', {})
                baseline = db.execute("SELECT id,pnl,drawdown,exposure FROM simulation WHERE ticker=? AND bot=? AND mode='base'",
                                      (ticker, item['bot'])).fetchone()
                detail = dict(simulation=dict(item), configuration=config,
                              strategy=dict(engine=base.get('engine'), settings=base.get('settings')),
                              baseline=dict(baseline) if baseline else None,
                              referenceModels={'directional': manifest['directionModels'], 'volatility': manifest['volatilityModels']},
                              validation='Annual historical comparison; independent qualification has not been established.',
                              months=[dict(r) for r in db.execute('SELECT month,pnl,equity FROM month WHERE simulation=? ORDER BY month', (item['id'],))],
                              fills=[dict(r) for r in db.execute('SELECT order_id,session,side,quantity,price,fee FROM fill WHERE simulation=? ORDER BY session,id', (item['id'],))])
        generations = [dict(r) for r in db.execute('''SELECT train_end,generation,count(*) AS evaluated,
            sum(pareto) AS pareto,max(pnl) AS bestPnl FROM evolution_population WHERE ticker=?
            GROUP BY train_end,generation ORDER BY train_end,generation''', (ticker,))]
    return dict(period=manifest['dateRange'], markets=manifest['symbols'], bots=[bot+'/long' for bot in manifest['botRoster']],
                metrics=METRICS, configurations=configurations, parameters=PARAMETERS, rows=rows,
                frontier=frontier(rows, query.objectives), detail=detail, generations=generations)


def quant_optimization(query: DesignQuery):
    if query.studyId:
        from app.python_models.quant_count_studies import StudyRequest, saved_view, study_action
        study=study_action(StudyRequest(action='read',projectId=query.projectId,deckId=query.deckId,
            cardId=query.cardId,ownerUserId=query.ownerUserId,studyId=query.studyId))
        return saved_view(study,query)
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _require_forecast_card(cursor, query.projectId, query.deckId, query.cardId)
        if authority['runtime_profile'] != 'quant-analyst':
            raise TradingBoundaryError('Optimization requires the saved Quant Card.')
    attached, _ = _attached_study(query.projectId)
    if attached is None:
        raise TradingBoundaryError('No optimization study is attached to this Project.')
    root = (attached.parent / ANNUAL_STUDY).resolve()
    if root.parent != attached.parent:
        raise TradingBoundaryError('Invalid attached study.')
    return explore(root, query)
