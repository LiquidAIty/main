# Entity: Trading
# Relationship: Projects scoped Quant study receipts, Run All coverage, rankings, Pareto comparisons and Market Memory readings.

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
from uuid import UUID

from app.python_models.postgres import connect_postgres
from app.python_models.quant_backtests import ANNUAL_STUDY, _attached_study, _read_report, _indexed_annual_simulation
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _require_forecast_card


METRICS = {'peak_commitment':'Maximum capital committed ($)', 'peak_efficiency':'Capital efficiency', 'pnl': 'Net P&L ($)', 'capital_return': 'Return on deployed capital',
           'realized_pnl':'Realized P&L ($)','unrealized_pnl':'Unrealized P&L ($)',
           'drawdown': 'Maximum drawdown (%)', 'exposure': 'Peak closing exposure ($)', 'fees': 'Fees ($)',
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
    studyIds: list[UUID] = Field(default_factory=list, max_length=250)
    previewOnly: bool = False


def annual_candle_controls(cursor, project, deck, ticker, root, scope, result_id):
    """Read published original-strategy receipts with the same annual market inputs."""
    from hashlib import file_digest
    from app.python_models.quant_study_policy import baseline_profit

    first,last=scope['scoredSessions'][0],scope['scoredSessions'][-1]
    evidence_path=f'market/{ticker}-daily.json'
    evidence_key=(root/evidence_path).relative_to(root.parents[2]).as_posix()
    with (root/evidence_path).open('rb') as stream:
        candle_hash=file_digest(stream,'sha256').hexdigest()
    cursor.execute("""SELECT r.data_provenance->'strategy' AS execution,
        jsonb_build_object('id',e->'id','status',e->'status','metrics',e->'metrics',
        'bot',e->'genome'->'genes'->'baseBot','clock',e->'clock','equity',e->'equity','fills',e->'fills',
        'months',e->'months','realized',e->'realized','unrealized',e->'unrealized') AS receipt
        FROM ag_catalog.trading_lifecycle_runs r
        JOIN ag_catalog.agent_card_revisions rev ON rev.revision_id=r.card_revision_id
        CROSS JOIN LATERAL jsonb_array_elements(r.lifecycle_events) e
        WHERE r.project_id=%s AND r.deck_id=%s AND rev.runtime_profile='quant-analyst' AND r.mode='workbench'
        AND r.data_provenance->>'format'='quant.count-study.v1' AND r.status='completed'
        AND r.data_provenance->'definition'->>'ticker'=%s AND r.data_provenance->>'marketFeed'=%s
        AND r.data_provenance->'definition'->>'periodMode'='bot_only'
        AND r.data_provenance->'definition'->>'timeframe'='1Day'
        AND r.data_provenance->'definition'->>'first'=%s AND r.data_provenance->'definition'->>'last'=%s
        AND r.data_provenance->'definition'->'evolution'->>'validationStart' IS NULL
        AND r.data_provenance->'evidence'->'files'->>(%s::text)=%s
        AND e->>'phase'='training' AND e->>'generation'='0' AND e->'genome'->>'category'='original'
        AND e->>'status'='completed' AND e->'equity'->(-1)->>'session'=%s
        AND (%s='' OR e->>'id'=%s) ORDER BY r.created_at DESC""",
        (project,deck,ticker,scope['feed'],first,last,evidence_key,candle_hash,last,result_id,result_id))
    controls={}
    for row in cursor.fetchall():
        if any(row['execution'].get(key)!=scope[key] for key in ('startingCapital','feeBps','slippagePerShare')):
            continue
        event=row['receipt']
        pnl=baseline_profit(event,scope['startingCapital'])
        if pnl is None or not event['bot']:
            continue
        controls.setdefault(event['bot']+'/long',event)
    return controls


def _comparison_member(definition):
    """Match Quant's two annual Run All views without counting validation or tuned trials."""
    d = definition
    if (d.get('periodMode') != 'bot_only' or d.get('countWindow') or d.get('volatilityArms')
            or d.get('alternatives') or d.get('replayFrom')):
        return False
    evolution = d.get('evolution')
    if d.get('timeframe') == '5Min':
        return not evolution and d.get('budget') == 1 + len(d.get('screenBots') or [])
    if d.get('timeframe') != '1Day' or not evolution:
        return False
    from datetime import date
    try:
        days = (date.fromisoformat(d['last']) - date.fromisoformat(d['first'])).days
    except (KeyError, ValueError, TypeError):
        return False
    return (days >= 350 and evolution.get('generations') == 1 and not evolution.get('validationStart')
            and d.get('budget', 0) >= 4 and d['budget'] == 1 + len(evolution.get('baseBots') or [])
            and not any(evolution.get(k) for k in ('entryLengths','exitLengths','allocations',
                                                   'stopMultiples','entrySources','exitSources',
                                                   'parameterAlternatives','parameterValues')))


def _bot_summary(rows):
    """Aggregate the comparison's already recorded scalar results without another query."""
    from collections import defaultdict
    from statistics import median
    groups = defaultdict(list)
    for row in rows:
        if row.get("bot"):
            groups[row["bot"]].append(row)
    result = []
    for bot, items in groups.items():
        pnl = [row["pnl"] for row in items if isinstance(row.get("pnl"), (int, float)) and isfinite(row["pnl"])]
        draw = [row["drawdown"] for row in items if isinstance(row.get("drawdown"), (int, float)) and isfinite(row["drawdown"])]
        trades = [row["trades"] for row in items if isinstance(row.get("trades"), (int, float)) and isfinite(row["trades"])]
        result.append({"bot": bot, "completed": len(items), "measuredPnl": len(pnl),
                       "profitable": sum(value > 0 for value in pnl),
                       "medianPnl": median(pnl) if pnl else None,
                       "medianDrawdown": median(draw) if draw else None,
                       "medianTrades": median(trades) if trades else None})
    result.sort(key=lambda row: (row["medianPnl"] is None, -(row["medianPnl"] or 0), row["bot"]))
    return result


def _comparison_page(studies, events, timeframe, period, offset, limit, bot):
    """Project only recorded scalar results. Newest study first, first receipt wins within it."""
    unique = {}
    duplicates = 0
    for event in events:
        study = studies[event['studyId']]
        definition = study['definition']
        name = event['bot'] or definition.get('bot')
        if not name or (bot and name != bot):
            continue
        key = definition['ticker'], name
        if key in unique:
            duplicates += 1
            continue
        unique[key] = dict(event, ticker=key[0], bot=name, engine=study['engine'],
                           campaignId=study.get('campaign'),sessions=study.get('sessions'))
    def measured(row):
        return isinstance(row['pnl'], (float, int)) and isfinite(row['pnl'])
    ordered = sorted(unique.values(), key=lambda r: (not measured(r), -r['pnl'] if measured(r) else 0,
                                                      r['ticker'], r['bot']))
    tickers = sorted({s['definition']['ticker'] for s in studies.values()})
    names = {name for _, name in unique}
    by_ticker = {}
    for ticker in tickers:
        pairs = [r for r in ordered if r['ticker'] == ticker]
        best = next((r for r in pairs if measured(r)), None)
        by_ticker[ticker] = dict(completed=len(pairs), profitable=sum(measured(r) and r['pnl'] > 0 for r in pairs),
                                 sessions=sorted({r['sessions'] for r in pairs if r.get('sessions') is not None}),
                                 zeroClosedTrades=sum(r.get('trades')==0 for r in pairs),
                                 best={k:best[k] for k in ('bot','pnl','drawdown','trades','studyId','solution')} if best else None)
    page = ordered[offset:offset+limit]
    from collections import Counter
    coverage=Counter(r.get('sessions') for r in ordered)
    coverage_note=('Results have unequal or unknown session coverage. Compare only matched dates and available sessions.'
                   if len(coverage)>1 or None in coverage else 'Session counts agree. Verify dates for matched comparisons.')
    return dict(source='Quant Run All', timeframe=timeframe, period=list(period), studies=len(studies),
                tickers=len(tickers), bots=len(names), completedPairs=len(ordered), duplicatesExcluded=duplicates,
                profitablePairs=sum(measured(r) and r['pnl'] > 0 for r in ordered),
                botSummary=_bot_summary(ordered), byTicker=by_ticker, ranking=page,
                sessionCounts={str(k):v for k,v in coverage.items()},coverageNote=coverage_note,
                nextOffset=offset+len(page) if offset+len(page)<len(ordered) else None,
                basis='Independent historical simulations. USD pnl is ending marked P&L after costs. '
                      'Realized P&L is separate. Drawdown is a fraction. Includes losses and zero trades. '
                      'Highest recorded pnl then alphabetical ties. No portfolio or out-of-sample claim.')


def saved_comparison(project, deck, card, mode, *, symbol='', timeframe='', first='', last='', campaignId='',
                     bot='', offset=0, limit=5):
    """Read scoped study metadata and completed receipts without loading charts, forecasts or equity paths."""
    from app.python_models.quant_count_studies import PROJECT_READ_SCOPED
    if (mode not in ('recent','comparison') or bool(first) != bool(last) or offset < 0 or not 1 <= limit <= 40
            or timeframe not in ('','1Day','5Min') or (mode == 'recent' and bot)):
        raise TradingBoundaryError('Choose recent or comparison, an optional pair of dates and a valid page.')
    scope = (project, deck, card)
    filters = [PROJECT_READ_SCOPED]
    params = [project, deck]
    if campaignId:
        filters.append("data_provenance->>'campaignId'=%s")
        params.append(campaignId)
    if mode == 'comparison':
        timeframe = timeframe or '1Day'
    for key, value in [('timeframe',timeframe),('ticker',symbol.strip().upper()),('first',first),('last',last)]:
        if value:
            filters.append("data_provenance->'definition'->>%s=%s")
            params.extend([key,value])
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        _require_forecast_card(cur, *scope, grant='trading.get_backtest')
        cur.execute(f"""SELECT lifecycle_run_id::text AS id, data_provenance->'definition' AS definition,
            data_provenance->>'campaignId' AS campaign, data_provenance->>'executionEngine' AS engine,
            data_provenance->'coverage'->'evaluationSessions' AS sessions,
            coalesce(data_provenance->'definition'->'budget',data_provenance->'submitted') AS expected,
            jsonb_array_length(lifecycle_events) AS settled,error_code,
            COALESCE(data_provenance->>'control',status) AS state, created_at, finished_at
            FROM ag_catalog.trading_lifecycle_runs WHERE {' AND '.join(filters)}
            ORDER BY created_at DESC, lifecycle_run_id DESC""", params)
        studies = cur.fetchall()
        if mode == 'recent':
            page = []
            for s in studies[offset:offset+limit]:
                d = s['definition']
                page.append(dict(studyId=s['id'],campaignId=s['campaign'],engine=s['engine'],status=s['state'],
                    name=d.get('name'),expected=s['expected'],settled=s['settled'],failure=s['error_code'],sessions=s['sessions'],
                    ticker=d.get('ticker'),timeframe=d.get('timeframe'),first=d.get('first'),last=d.get('last'),
                    validationStart=(d.get('evolution') or {}).get('validationStart'),
                    runAllMember=s['state']=='completed' and _comparison_member(d),
                    submittedAt=s['created_at'].isoformat(),finishedAt=s['finished_at'].isoformat() if s['finished_at'] else None))
            return dict(source='Quant saved studies, newest submission first',total=len(studies),studies=page,
                        nextOffset=offset+len(page) if offset+len(page)<len(studies) else None)
        eligible = [s for s in studies if s['state']=='completed' and _comparison_member(s['definition'])]
        def dates(s):
            return s['definition']['first'],s['definition']['last']
        period = max(map(dates,eligible), key=lambda p:(p[1],p[0]), default=(first or None,last or None))
        selected = {s['id']:s for s in eligible if dates(s)==period}
        # One projection for the whole population. Do not return raw account and purchase arrays to MCP.
        cur.execute(f"""SELECT r.lifecycle_run_id::text AS "studyId",e.id AS solution,
            e.genome->'genes'->>'baseBot' AS bot, e.metrics->'pnl' AS pnl,
            e.metrics->'drawdown' AS drawdown, e.metrics->'trades' AS trades,
            e.metrics->'fees' AS fees, e.metrics->'peak_commitment' AS "peakCapital",
            e.metrics->'account_history'->(-1)->3 AS "realizedPnl"
            FROM ag_catalog.trading_lifecycle_runs r
            CROSS JOIN LATERAL ROWS FROM (jsonb_to_recordset(r.lifecycle_events)
                AS (id text,status text,phase text,genome jsonb,metrics jsonb)) WITH ORDINALITY AS e
            WHERE {PROJECT_READ_SCOPED} AND r.lifecycle_run_id=ANY(%s::uuid[]) AND e.status='completed'
            AND jsonb_typeof(e.metrics)='object' AND e.phase IS DISTINCT FROM 'validation'
            AND coalesce(e.genome->>'category','original')='original'
            ORDER BY r.created_at DESC,r.lifecycle_run_id DESC,e.ordinality""", (project,deck,list(selected)))
        report=_comparison_page(selected,cur.fetchall(),timeframe,period,offset,limit,bot)
        report['campaignId']=campaignId or None
        if campaignId:report['source']='Quant campaign'
        return report


def ticker_results(project, deck, card, ticker='', mode='', result_id='', *, include_memory=False,
                   study_ids=(), preview_only=False):
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cur:
        _require_forecast_card(cur,project,deck,card,write=False,grant='trading.get_backtest')
        if preview_only:
            attached, _ = _attached_study(project)
            if not attached:
                return {'replay':None}
            root = (attached.parent / ANNUAL_STUDY).resolve()
            scope = _read_report(root,'scope.json') if root.parent==attached.parent else None
            if not scope:
                return {'replay':None}
            requested=ticker.strip().upper()
            best=_indexed_annual_simulation(root,ticker=requested or None)
            ticker=requested or (best['ticker'] if best else scope['symbols'][0])
            days = scope['scoredSessions']
            market = _read_report(root,f'market/{ticker}-daily.json') if ticker in scope['symbols'] else None
            if not market or not best:
                return {'ticker':ticker,'replay':None}
            history = [bar for bar in market['rows'] if bar['session']<days[-1]][-60:]
            bot=best['bot'].removesuffix('/long')
            return {'ticker':ticker,'markets':scope['symbols'],'replay':dict(resultId=f"{ticker}/{bot}/{best['mode']}",symbol=ticker,bot=bot,
                        date=days[-1],sessions=days,previewHistory=history)}
        if study_ids:
            cur.execute("""SELECT r.lifecycle_run_id AS id, coalesce(r.data_provenance->>'control',r.status) AS status,
                r.data_provenance->'definition' AS definition,
                (SELECT coalesce(jsonb_agg(jsonb_build_object('id',e->'id','status',e->'status','metrics',e->'metrics',
                    'phase',e->'phase','family',e->'genome'->'category','genes',e->'genome'->'genes',
                    'parameters',e->'genome'->'parameters') ORDER BY ord),'[]')
                 FROM jsonb_array_elements(r.lifecycle_events) WITH ORDINALITY AS events(e,ord)
                 WHERE e->>'status'='completed' AND e->>'phase' IS DISTINCT FROM 'validation') AS candidates
                FROM ag_catalog.trading_lifecycle_runs r JOIN ag_catalog.agent_card_revisions rev ON rev.revision_id=r.card_revision_id
                WHERE r.project_id=%s AND r.deck_id=%s AND rev.runtime_profile='quant-analyst' AND r.mode='workbench'
                AND r.data_provenance->>'format'='quant.count-study.v1' AND r.data_provenance->'definition'->>'ticker'=%s
                AND r.lifecycle_run_id=ANY(%s) ORDER BY r.created_at DESC""", (project,deck,ticker,list(study_ids)))
            return {'studies':cur.fetchall()}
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
                         'phase',e->'phase','family',e->'genome'->'category','genes',e->'genome'->'genes',
                         'parameters',e->'genome'->'parameters','receipt',e->'sourceReceipt')),'[]')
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
        scope=_read_report(root,'scope.json') if ticker in manifest['symbols'] else None
        new_controls=annual_candle_controls(cur,project,deck,ticker,root,scope,result_id) if scope and mode in ('','base') else {}
    report=dict(ticker=ticker,markets=manifest['symbols'],modes=modes,period=manifest['dateRange'],
                pnlBasis='Ending marked account equity minus starting equity, after recorded simulated transaction fees.',
                startingCapital=None,simulations=0,ranking=[],studies=studies,replay=None)
    if ticker not in manifest['symbols']: return report
    dbpath=(root/'annual-research.sqlite').resolve()
    if dbpath.parent!=root: raise TradingBoundaryError('Invalid simulation index.')
    with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        if result_id:
            if new_controls:
                bot,event=next(iter(new_controls.items()))
                months={}
                for row in event['equity']:
                    months[row['session'][:7]]=row['equity']
                return dict(simulation=dict(id=event['id'],bot=bot,mode='base',realized=event['realized'],
                                            unrealized=event['unrealized'],**event['metrics']),
                            months=[dict(month=month,pnl=event['months'][month],equity=equity) for month,equity in months.items()],
                            fills=[dict(session=f['session'],side=f['side'],price=f['price'],quantity=f['quantity'],fee=f['tradeCost'])
                                   for f in event['fills']])
            row=db.execute('SELECT * FROM simulation WHERE ticker=? AND id=?',(ticker,result_id)).fetchone()
            if not row or row['mode'] not in modes: raise TradingBoundaryError('Simulation unavailable for the selected market.')
            return dict(simulation=dict(row),months=[dict(r) for r in db.execute(
                'SELECT month,pnl,equity FROM month WHERE simulation=? ORDER BY month',(result_id,))],
                fills=[dict(r) for r in db.execute('SELECT session,side,price,quantity,fee FROM fill WHERE simulation=? ORDER BY session,id',(result_id,))])
        records=[dict(r) for r in db.execute("""SELECT id,bot,mode,pnl,realized,unrealized,fees,drawdown,deployed,
                 exposure,capital_return,trades,pyramid_fills,start,end
                 FROM simulation WHERE ticker=? ORDER BY pnl DESC,id""",(ticker,)) if r['mode'] in modes]
    existing_bots={r['bot'] for r in records if r['mode']=='base'}
    records.extend(dict(event['metrics'],id=event['id'],bot=bot,mode='base',realized=event['realized'],
                        unrealized=event['unrealized'],start=scope['scoredSessions'][0],end=scope['scoredSessions'][-1])
                   for bot,event in new_controls.items() if bot not in existing_bots)
    records.sort(key=lambda row:(-row['pnl'],row['id']))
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
    if replay or include_memory:
        market=_read_report(root,f'market/{ticker}-daily.json')
        if market:
            prior=[bar for bar in market['rows'] if bar['session']<days[-1]]
            if replay:
                replay['previewHistory']=prior[-60:]
            if include_memory and prior:
                from app.python_models.quant_backtests import _saved_liquidity
                from app.python_models.trade_count import timestamp
                source=_saved_liquidity(root,ticker,scope['feed'],prior,timestamp(prior[-1]['availableAfter']),include_profile=False)
                report['marketMemory']=source.get('marketMemory') or dict(status='unavailable',reason=source.get('reason'))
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
    detailOnly: bool = False


def frontier(rows, objectives):
    """Keep ties. A feasible point dominates another only if strictly better on at least one objective."""
    if len(objectives)==2:
        # Sort once for the common two-objective chart. Preserve input order and exact ties.
        (x,dx),(y,dy)=objectives.items()
        points=[(r[x] if dx=='max' else -r[x],r[y] if dy=='max' else -r[y],i)
                for i,r in enumerate(rows) if all(r.get(k) is not None and isfinite(r[k]) for k in (x,y))]
        keep=set()
        high=None
        for (_,value), group in groupby(sorted(points,reverse=True),key=lambda p:p[:2]):
            if high is None or value>high:
                high=value
                keep.update(i for _,_,i in group)
        return [r['id'] for i,r in enumerate(rows) if i in keep]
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
    if event.get('realized') is not None: metrics['realized_pnl']=event['realized']
    if event.get('unrealized') is not None: metrics['unrealized_pnl']=event['unrealized']
    closed=event.get('positions')
    if closed is not None and len(closed)==metrics.get('trades'):
        metrics.update(trade_metrics([position['pnl'] for position in closed]))
    if event.get('equity'):
        metrics.update(daily_ratios(capital,[day['equity'] for day in event['equity']]))
    return metrics


@lru_cache(maxsize=6)
def _annual_fill_metrics(database, ticker, modes, closes, capital, version, bot='', solution=''):
    measured={}
    # Different policies can execute the same ledger. Only the ordered economic
    # fills share marks within this exact market, capital and database revision.
    ledgers={}
    initial=Decimal(str(capital))
    closing_marks=[(day,Decimal(str(price))) for day,price in closes]
    slots=','.join('?' for _ in modes)
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as db:
        fills=db.execute(f'''SELECT f.simulation,f.side,f.quantity,f.price,f.fee AS tradeCost,f.session FROM fill f
            JOIN simulation s ON s.id=f.simulation WHERE s.ticker=? AND s.mode IN ({slots})
            {'AND s.bot=?' if bot else ''} {'AND s.id=?' if solution else ''} ORDER BY f.simulation,f.session,
            CAST(substr(f.id,length(f.simulation)+2) AS INTEGER)''',(ticker,*modes,*([bot] if bot else []),*([solution] if solution else [])))
        for key,group in groupby(fills,key=lambda f:f[0]):
            ledger=tuple(f[1:] for f in group)
            if ledger in ledgers:
                measured[key]=ledgers[ledger]
                continue
            principal_peak=holdings=dollar_dd=pct_dd=principal=purchases=Decimal(0)
            cash=peak=equity=initial
            last_flat_cash=initial
            profits=[]
            lots=deque()
            settled={}
            for side,qty,px,cost,session in ledger:
                quantity,price,fee=Decimal(str(qty)),Decimal(str(px)),Decimal(str(cost))
                value=quantity*price
                if side=='buy':
                    lots.append([quantity,price])
                    holdings+=quantity
                    purchases+=value
                    principal+=value
                    cash-=value+fee
                elif side=='sell' and holdings>=quantity:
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
                settled[session]=(holdings,cash)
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
            ledgers[ledger]=measured[key]=(*map(float,(principal_peak,dollar_dd,pct_dd,equity-initial,purchases/initial)),
                len(profits),trade_metrics(profits)|daily_ratios(capital,equity_values),tuple(equity_values))
    return measured


def explore(root: Path, query: DesignQuery):
    manifest = _read_report(root, 'optimization-manifest.json')
    if not manifest:
        raise TradingBoundaryError('This study has no saved optimization definition.')
    if query.ticker=='*':
        if query.detailOnly and query.solution.split('/')[0] in manifest['symbols']:
            return explore(root,query.model_copy(update={'ticker':query.solution.split('/')[0]}))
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
        chosen=query.solution if query.detailOnly else ''
        measures=_annual_fill_metrics(database,ticker,tuple(configurations),closes,capital,
            (database.stat().st_mtime_ns,wal.stat().st_mtime_ns if wal.is_file() else None),query.bot,chosen)
        candidates = db.execute('SELECT * FROM simulation WHERE ticker=?' + (' AND id=?' if chosen else ' ORDER BY bot,mode'),
                                (ticker,chosen) if chosen else (ticker,))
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
                        peak_efficiency=net/principal if principal>0 else None,turnover=turnover,
                        realized_pnl=item['realized'],unrealized_pnl=item['unrealized'],
                        strategyFamily='Original bot' if item['mode']=='base' else 'Count-enhanced bot',**stats)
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
            rows.append({key: item[key] for key in ('id','ticker','bot','mode','botLabel','policyLabel','strategyFamily', *METRICS)})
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
        generations = [] if chosen else [dict(r) for r in db.execute('''SELECT train_end,generation,count(*) AS evaluated,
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
                     mode='profit16',policyLabel='Profit 16',strategyFamily='Count-enhanced bot')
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


def quant_optimization(query: DesignQuery, *, frontier_only=False):
    from app.python_models.quant_count_studies import StudyRequest, annual_campaign_members, saved_view, study_action

    frontier_only = bool(frontier_only and query.studyId and not query.solution and not query.limits and
                         not {'profit_factor','win_rate','mean_trade','sharpe','sortino'}.intersection(query.objectives))
    def read(study_id, campaign=None):
        return study_action(StudyRequest(action='read',projectId=query.projectId,deckId=query.deckId,
            cardId=query.cardId,ownerUserId=query.ownerUserId,studyId=study_id),
            overview=not query.solution or query.detailOnly, campaign=campaign, frontier_only=frontier_only,
            detail_receipt=query.solution if query.detailOnly else '')

    if query.studyId:
        study=read(query.studyId)
        view=saved_view(study,query,frontier_only=frontier_only)
        if query.detailOnly:
            return {'detail':view['detail']}
        d=study['design']['definition']
        def progress(v):
            return dict(status=v['studyStatus'],expected=v['expected'],settled=v['settled'],
                        reused=v['reused'],**v['outcomeCounts'])
        view['studyProgress']={d['ticker']:progress(view)}
        combined=not study['design'].get('portfolio') and not d.get('replayFrom') and len(view['marketStudies'])>1
        view['combinedMarkets']=combined
        if combined and query.ticker=='*':
            compatible=[]
            for ticker,identity in view['marketStudies'].items():
                if str(identity)==str(query.studyId):continue
                other=saved_view(read(identity,view['marketStudies']),query.model_copy(update={'ticker':ticker}),
                                 frontier_only=frontier_only)
                if other['period']==view['period']:
                    compatible.append(other)
                    view['studyProgress'][ticker]=progress(other)
            view=merge_result_views(view,compatible,query)
            view['generations']=[]
        return view
    attached, _ = _attached_study(query.projectId)
    if attached is None:
        raise TradingBoundaryError('No optimization study is attached to this Project.')
    root = (attached.parent / ANNUAL_STUDY).resolve()
    if root.parent != attached.parent:
        raise TradingBoundaryError('Invalid attached study.')
    annual={}
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _require_forecast_card(cursor, query.projectId, query.deckId, query.cardId)
        if authority['runtime_profile'] != 'quant-analyst':
            raise TradingBoundaryError('Optimization requires the saved Quant Card.')
        if query.annualProfile=='profit16':
            scope=(query.projectId,query.deckId,query.cardId)
            _,annual=annual_campaign_members(cursor,scope,_read_report(root,'scope.json'))
    view=explore(root,query)
    if query.detailOnly and view.get('detail'):
        return {'detail':view['detail']}
    view.update(accountBasis='Separate cash accounts',combinedMarkets=True)
    ticker=query.ticker or view['markets'][0]
    markets=annual if ticker=='*' else {ticker:annual[ticker]} if ticker in annual else {}
    if not query.forecastModel and query.countMode in ('','base') and markets:
        supplement=[]
        new_originals={}
        for market,identity in markets.items():
            study=read(identity)
            added=saved_view(study,query.model_copy(update={'ticker':market,'countMode':'','cohort':'training'}))
            if added['period']==view['period']:
                supplement.append(added)
                for event in study['receipts']:
                    genome=event.get('genome') or {}
                    if event.get('status')=='completed' and event.get('phase')=='training' and genome.get('category')=='original':
                        new_originals[market,genome['genes']['baseBot']]=event['metrics']['pnl']
        view=merge_result_views(view,supplement,query)
        if 'coverage' in view:
            view['coverage']['originals']+=len(new_originals)
            view['coverage']['profitableOriginals']+=sum(pnl>0 for pnl in new_originals.values())
    return {'detail':view['detail']} if query.detailOnly else view


def merge_result_views(primary, supplements, query):
    all_views=[primary,*supplements]
    result=dict(primary)
    for key in ('metrics','configurations','botLabels','eligibility'):
        result[key]={name:value for view in all_views for name,value in view.get(key,{}).items()}
    for key in ('bots','parameters'):
        result[key]=list(dict.fromkeys(item for view in all_views for item in view.get(key,())))
    rows={row['id']:row for view in all_views for row in view['rows']}
    result['rows']=list(rows.values())
    result['detail']=next((view['detail'] for view in all_views if view.get('detail')),None)
    feasible={key for view in all_views for key in view.get('feasibleIds',[row['id'] for row in view['rows']])}
    result['feasibleIds']=[key for key in rows if key in feasible]
    result['frontier']=frontier([rows[key] for key in result['feasibleIds']],query.objectives)
    if query.ticker=='*':
        result.pop('references',None)
    return result
