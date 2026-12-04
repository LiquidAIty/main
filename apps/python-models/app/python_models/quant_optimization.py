# Entity: Trading
# Relationship: Evaluates Quant design spaces against recorded annual simulations and returns their financial evidence.

import sqlite3
from collections import deque
from decimal import Decimal
from contextlib import closing
from functools import lru_cache
from itertools import groupby
from math import fsum, isclose, isfinite, sqrt
from pathlib import Path

from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from app.python_models.postgres import connect_postgres
from app.python_models.quant_backtests import ANNUAL_STUDY, _attached_study, _read_report
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _require_forecast_card


METRICS = {'peak_commitment':'Peak committed principal ($)', 'peak_efficiency':'Net profit / peak committed principal', 'pnl': 'Net P&L ($)', 'capital_return': 'Return on deployed capital',
           'drawdown': 'Maximum drawdown', 'exposure': 'Peak closing exposure ($)', 'fees': 'Fees ($)',
           'trades': 'Completed trades', 'mean_trade': 'Average net P&L per closed trade ($)', 'pyramid_fills': 'Pyramid fills', 'count_exits': 'Count exits',
           'net_return':'Account return', 'dollar_drawdown':'Maximum equity drawdown ($)',
           'profit_factor':'Profit factor','win_rate':'Win rate (%)','sharpe':'Sharpe ratio','sortino':'Sortino ratio',
           'turnover':'Cumulative purchases / starting capital'}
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
                         'eligibility',e->'eligibility',
                         'phase',e->'phase','family',e->'genome'->'category','genes',e->'genome'->'genes','receipt',e->'sourceReceipt')),'[]')
             FROM jsonb_array_elements(r.lifecycle_events) e) AS candidates
            FROM ag_catalog.trading_lifecycle_runs r JOIN ag_catalog.agent_card_revisions rev ON rev.revision_id=r.card_revision_id
            WHERE r.project_id=%s AND r.deck_id=%s AND rev.runtime_profile='quant-analyst' AND r.mode='workbench'
            AND r.data_provenance->>'format'='quant.count-study.v1' AND r.data_provenance->'definition'->>'ticker'=%s
            ORDER BY r.created_at DESC""",(project,deck,ticker))
        studies=cur.fetchall()
        from app.python_models.quant_study_archive import completed_archive, examples
        bundle=completed_archive()
        if bundle:
            studies.extend(example for example in examples(bundle) if example['definition']['ticker']==ticker)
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
    model_config = ConfigDict(extra='forbid',allow_inf_nan=False)
    ownerUserId: str | None = None
    studyId: str | None = None
    cohort: Literal['training','validation'] | None = None
    projectId: str
    deckId: str
    cardId: str
    ticker: str = ''
    bot: str = ''
    parameters: dict[str, list[str]] = Field(default_factory=dict, max_length=5)
    objectives: dict[str, Literal['max','min']] = Field(default_factory=lambda: {'dollar_drawdown': 'min', 'pnl': 'max'}, min_length=1, max_length=24)
    profitRetention: float | None = Field(default=None,ge=0,le=1)
    pilotOnly: bool = False
    population: Literal['all','profitable','failed'] = 'all'
    annualProfile: Literal['comparison','profit16'] = 'comparison'
    forecastModel: str = ''
    countMode: str = ''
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


def trade_metrics(profits):
    gains=fsum(p for p in profits if p>0)
    losses=-fsum(p for p in profits if p<0)
    return dict(mean_trade=fsum(profits)/len(profits) if profits else None,
                profit_factor=gains/losses if losses else None,
                win_rate=sum(p>0 for p in profits)/len(profits) if profits else None)


def daily_ratios(start,equities):
    values=[start,*equities]
    if len(equities)<4 or any(v<=0 for v in values):
        return dict(sharpe=None,sortino=None)
    daily=[(b-a)/a for a,b in zip(values,values[1:])]
    mean=fsum(daily)/len(daily)
    deviation=sqrt(fsum((r-mean)**2 for r in daily)/(len(daily)-1))
    downside=sqrt(fsum(min(r,0)**2 for r in daily)/len(daily))
    return dict(sharpe=sqrt(252)*mean/deviation if deviation else None,
                sortino=sqrt(252)*mean/downside if downside else None)


def equity_curve(start,days,values):
    peak=start
    points=[]
    for day,value in zip(days,values,strict=True):
        peak=max(peak,value)
        points.append(dict(timestamp=day,valueUsd=value,drawdownUsd=value-peak,drawdownPercent=100*(value/peak-1)))
    return points


def receipt_metrics(event,capital):
    metrics=dict(event['metrics'])
    closed=event.get('positions')
    if closed is not None and len(closed)==metrics.get('trades'):
        metrics.update(trade_metrics([position['pnl'] for position in closed]))
    if event.get('equity'):
        metrics.update(daily_ratios(capital,[day['equity'] for day in event['equity']]))
    return metrics


@lru_cache(maxsize=6)
def _annual_fill_metrics(database, ticker, modes, closes, capital, version):
    measured={}
    initial=Decimal(str(capital))
    closing_marks=[(day,Decimal(str(price))) for day,price in closes]
    slots=','.join('?' for _ in modes)
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        fills=db.execute(f'''SELECT f.simulation,f.side,f.quantity,f.price,f.fee AS tradeCost,f.session FROM fill f
            JOIN simulation s ON s.id=f.simulation WHERE s.ticker=? AND s.mode IN ({slots}) ORDER BY f.simulation,f.session,
            CAST(substr(f.id,length(f.simulation)+2) AS INTEGER)''',(ticker,*modes))
        for key,group in groupby(fills,key=lambda f:f['simulation']):
            principal_peak=holdings=dollar_dd=pct_dd=principal=purchases=Decimal(0)
            cash=peak=equity=initial
            last_flat_cash=initial
            profits=[]
            lots=deque()
            settled={}
            for fill in group:
                quantity,price,fee=(Decimal(str(fill[k])) for k in ('quantity','price','tradeCost'))
                value=quantity*price
                if fill['side']=='buy':
                    lots.append([quantity,price])
                    holdings+=quantity
                    purchases+=value
                    principal+=value
                    cash-=value+fee
                elif fill['side']=='sell' and holdings>=quantity:
                    holdings-=quantity
                    cash+=value-fee
                    while quantity:
                        sold=min(quantity,lots[0][0])
                        principal-=sold*lots[0][1]
                        lots[0][0]-=sold
                        quantity-=sold
                        if not lots[0][0]: lots.popleft()
                    if holdings==0:
                        profits.append(float(cash-last_flat_cash))
                        last_flat_cash=cash
                else:
                    raise TradingBoundaryError('Unsupported fill in saved long account '+key)
                settled[fill['session']]=(holdings,cash)
                principal_peak=max(principal_peak,principal)
            state=(Decimal(0),initial)
            equity_values=[]
            for day,close in closing_marks:
                state=settled.get(day,state)
                equity=state[1]+state[0]*close
                equity_values.append(float(equity))
                peak=max(peak,equity)
                dollar_dd=max(dollar_dd,peak-equity)
                pct_dd=max(pct_dd,1-equity/peak)
            measured[key]=(*map(float,(principal_peak,dollar_dd,pct_dd,equity-initial,purchases/initial)),len(profits),
                           trade_metrics(profits)|daily_ratios(capital,equity_values),equity_values)
    return measured


def explore(root: Path, query: DesignQuery):
    manifest = _read_report(root, 'optimization-manifest.json')
    if not manifest:
        raise TradingBoundaryError('This study has no saved optimization definition.')
    if query.ticker=='*':
        markets=[explore(root,query.model_copy(update={'ticker':t})) for t in manifest['symbols']]
        view=dict(markets[0])
        view['rows']=[r for market in markets for r in market['rows']]
        view['detail']=next((m['detail'] for m in markets if m['detail']),None)
        view['frontier']=frontier(view['rows'],query.objectives)
        view['generations']=[]
        view.pop('references',None)
        if 'coverage' in view:
            view['coverage']={k:sum(m['coverage'][k] for m in markets) for k in view['coverage']}
        return view
    configurations = {config['mode']: config for stage in manifest['stages'].values() for config in stage['configurations']}
    frozen=query.annualProfile=='profit16'
    if frozen:
        configurations={'base':configurations['base']}
    scope=_read_report(root,'scope.json') or {}
    candidates_catalog=_read_report(root,'strategy-candidates.json') or {}
    titles={c['id']:c['title'] for c in candidates_catalog.get('compatible',[]) if c.get('title')}
    from app.python_models.trading_backtest import _BOTS
    titles.update({k:v['name'] for k,v in _BOTS.items() if v.get('name')})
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
        capital=scope['startingCapital']
        dates=set(scope['scoredSessions'])
        closes=tuple((bar['session'],bar['close']) for bar in _read_report(root,f'market/{ticker}-daily.json')['rows']
                     if bar['session'] in dates)
        if len(closes)!=len(dates): raise TradingBoundaryError('Incomplete closing-price history for this study.')
        wal=database.with_name(database.name+'-wal')
        measures=_annual_fill_metrics(database,ticker,tuple(configurations),closes,capital,
            (database.stat().st_mtime_ns,wal.stat().st_mtime_ns if wal.is_file() else None))
        candidates = db.execute('SELECT * FROM simulation WHERE ticker=? ORDER BY bot,mode', (ticker,))
        references={r['bot'].removesuffix('/long'):r['pnl'] for r in db.execute(
            "SELECT bot,pnl FROM simulation WHERE ticker=? AND mode='base'",(ticker,))}
        rows = []
        detail = None
        for item in candidates:
            item=dict(item)
            config = configurations.get(item['mode'])
            if config is None or (query.bot and item['bot'] != query.bot):
                continue
            if (query.countMode and query.countMode!=item['mode']) or (query.forecastModel and
                    (item['mode']=='base' or query.forecastModel not in manifest['directionModels'])): continue
            measurement=measures.get(item['id'])
            principal,dollar_dd,dd,net,turnover,closed,stats,curve=measurement or (0.,0.,0.,0.,0.,0,trade_metrics([])|dict(sharpe=None,sortino=None),None)
            if closed!=item['trades'] or not isclose(net,item['pnl'],abs_tol=.005) or not isclose(dd,item['drawdown'],abs_tol=1e-8):
                raise TradingBoundaryError('Saved fills and closing equity disagree for '+item['id'])
            item.update(pnl=net,drawdown=dd,peak_commitment=principal,dollar_drawdown=dollar_dd,net_return=net/capital,
                        peak_efficiency=net/principal if principal>0 else None,turnover=turnover,**stats)
            original=references.get(item['bot'].removesuffix('/long'))
            if (query.population=='profitable' and net<=0) or (query.population=='failed' and net>0):
                continue
            if query.profitRetention is not None:
                if original is None or original<=0 or net<original*query.profitRetention: continue
            if any(allowed and config.get(key, 'unspecified') not in allowed for key, allowed in query.parameters.items()):
                continue
            if any(item[key] is None or (lo is not None and item[key] < lo) or (hi is not None and item[key] > hi)
                   for key, (lo, hi) in query.limits.items()):
                continue
            bot_id=item['bot'].removesuffix('/long')
            item['botLabel']=titles.get(bot_id,bot_id.replace('_',' ').title())
            item['policyLabel']=scope.get('modeLabels',{}).get(bot_id,{}).get(item['mode'],item['mode'].replace('_',' '))
            rows.append({key: item[key] for key in ('id','ticker','bot','mode','botLabel','policyLabel', *METRICS)})
            if query.solution == item['id']:
                base = (_read_report(root, f'{ticker}-baseline.json') or {}).get('bots', {}).get(item['bot'], {}).get('base', {})
                baseline = db.execute("SELECT id,pnl,drawdown,exposure FROM simulation WHERE ticker=? AND bot=? AND mode='base'",
                                      (ticker, item['bot'])).fetchone()
                detail = dict(simulation=dict(item), configuration=config,startingCapital=capital,
                              equity=equity_curve(capital,(day for day,_ in closes),curve if curve is not None else [capital]*len(closes)),
                              strategy=dict(engine=base.get('engine'), settings=base.get('settings')),
                              baseline=dict(baseline) if baseline else None,
                              referenceModels={'directional':[],'volatility':[]} if item['mode']=='base' else {'directional': manifest['directionModels'], 'volatility': manifest['volatilityModels']},
                              validation='Annual historical comparison; independent qualification has not been established.',
                              months=[dict(r) for r in db.execute('SELECT month,pnl,equity FROM month WHERE simulation=? ORDER BY month', (item['id'],))],
                              fills=[dict(r) for r in db.execute('SELECT order_id,session,side,quantity,price,fee FROM fill WHERE simulation=? ORDER BY session,id', (item['id'],))])
        generations = [dict(r) for r in db.execute('''SELECT train_end,generation,count(*) AS evaluated,
            sum(pareto) AS pareto,max(pnl) AS bestPnl FROM evolution_population WHERE ticker=?
            GROUP BY train_end,generation ORDER BY train_end,generation''', (ticker,))]
    profile={}
    if frozen:
        from app.python_models.quant_study_archive import completed_archive, frozen_comparisons, studied_profile
        bundle=completed_archive()
        if not bundle or bundle['period']!=manifest['dateRange'] or bundle['execution']['startingCapital']!=capital:
            raise TradingBoundaryError('Matching finalized Profit 16 study evidence is unavailable.')
        profile['studiedProfile']=studied_profile(bundle)
        policy=bundle['profile']['common']['policy']
        config=dict(entry=policy['entry'],pyramid=policy['authorization'],exit=policy['exit'],
                    volatilityPyramid=policy['target'],kronos=policy['kronos'])
        configurations['profit16']=config
        matched=0
        for bot_id,strategy,saved,original_event in frozen_comparisons(root,bundle,ticker):
            bot=bot_id+'/long'
            if original_event and abs(original_event['metrics']['pnl']-references[bot_id])>=.005:
                raise TradingBoundaryError('Profit 16 original bot does not match the annual control.')
            if saved['policy']!=policy: raise TradingBoundaryError('Unexpected reference policy.')
            matched+=1
            if (query.countMode and query.countMode!='profit16') or (query.forecastModel and
                    query.forecastModel not in [*profile['studiedProfile']['directional'],*profile['studiedProfile']['volatility']]): continue
            if (query.bot and bot!=query.bot) or any(vals and config.get(k,'unspecified') not in vals for k,vals in query.parameters.items()): continue
            event=saved['receipt']
            row=dict(receipt_metrics(event,capital),id=event['id'],ticker=ticker,bot=bot,botLabel=titles.get(bot_id,bot_id.replace('_',' ').title()),
                     mode='profit16',policyLabel='Profit 16')
            if (query.population=='profitable' and row['pnl']<=0) or (query.population=='failed' and row['pnl']>0): continue
            if query.profitRetention is not None and row['pnl']<query.profitRetention*references[bot_id]: continue
            if any(row.get(k) is None or (lo is not None and row[k]<lo) or (hi is not None and row[k]>hi) for k,(lo,hi) in query.limits.items()): continue
            rows.append(row)
            if row['id']==query.solution:
                detail=dict(simulation=row,configuration=config,strategy=strategy,policy=policy,startingCapital=capital,
                    baseline=dict(id=f'{ticker}/{bot}/base',pnl=references[bot_id]),
                    referenceModels={'directional':profile['studiedProfile']['directional'],'volatility':profile['studiedProfile']['volatility']},
                    validation='Annual historical simulation.',equity=equity_curve(capital,[d['session'] for d in event['equity']],[d['equity'] for d in event['equity']]),
                    months=[dict(month=m,pnl=v,equity=next(d['equity'] for d in reversed(event['equity']) if d['session'].startswith(m))) for m,v in event['months'].items()],
                    fills=[dict(order_id=f['orderId'],session=f['session'],side=f['side'],quantity=f['quantity'],price=f['price'],fee=f['tradeCost']) for f in event['fills']])
        profile.update(coverage=dict(originals=len(references),profitableOriginals=sum(p>0 for p in references.values()),profit16=matched))
        generations=[]
    return dict(**profile,period=manifest['dateRange'], markets=manifest['symbols'], bots=[bot+'/long' for bot in manifest['botRoster']],
                metrics=METRICS, botLabels={bot+'/long':title for bot,title in titles.items()},configurations=configurations, parameters=PARAMETERS, rows=rows,
                frontier=frontier(rows, query.objectives),references=references,detail=detail,generations=generations)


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
