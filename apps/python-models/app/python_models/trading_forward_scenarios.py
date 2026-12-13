# Entity: Trading
# Relationship: Evaluates native swing rules on coherent saved underlying-price scenarios and measures simulated trade episodes.

from datetime import date, datetime, timedelta
from functools import lru_cache
from math import fsum, isfinite
from statistics import fmean, median
from uuid import UUID
from zoneinfo import ZoneInfo

from app.python_models.trading_contract import TradingBoundaryError


NY = ZoneInfo('America/New_York')


def _moment(value):
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError) as error:
        raise TradingBoundaryError('Invalid saved forecast timestamp.') from error
    if stamp.tzinfo is None:
        raise TradingBoundaryError('Saved forecast timestamps must have a timezone.')
    return stamp


def _bar(source, label, available):
    fields = ('open','high','low','close','volume')
    values = [source.get(field) for field in fields]
    if (source.get('valid') is False or any(type(v) not in (int,float) or not isfinite(v) for v in values)
            or min(values[:4]) <= 0 or values[4] < 0
            or values[1] < max(values[0],values[3]) or values[2] > min(values[0],values[3])):
        return None
    return dict(zip(fields,values), timestamp=label.isoformat(), availableAfter=available.isoformat(),
                session=label.astimezone(NY).date().isoformat())


def historical_end(forecast):
    """The last completed New York daily candle, with the historical end exclusive."""
    last=forecast['history'][-1]
    return _moment(last['timestamp']).astimezone(NY).date()+timedelta(days=1)


@lru_cache(maxsize=32)
def _next_sessions(start):
    from app.python_models.trading_forecast import _bar_windows
    return tuple((stamp.to_pydatetime(),end.to_pydatetime()) for stamp,end in
                 _bar_windows(start,start+timedelta(days=160),'1Day') if stamp>start)


def path_inputs(forecast, symbol, path_index=None):
    from app.python_models.trading_forecast import _timestamp

    market = forecast.get('marketData') or {}
    if (forecast.get('status')!='complete' or market.get('symbol')!=symbol or market.get('timeframe')!='1Day'
            or forecast.get('component') not in ('kronos-mini.ohlc','kronos-base.ohlc')):
        raise TradingBoundaryError('Select a complete daily Kronos forecast for this underlying.')
    cutoff = _moment(forecast.get('cutoff'))
    issued = _moment(forecast.get('issuedAt') or forecast.get('generatedAt'))
    if issued < cutoff:
        raise TradingBoundaryError('Forecast issuance precedes its information cutoff.')
    targets = [_moment(value) for value in forecast.get('targets',())]
    if not 1 <= len(targets) <= 64 or targets != sorted(set(targets)):
        raise TradingBoundaryError('A consecutive dated forecast horizon is required.')
    known = []
    previous=None
    for item in forecast.get('history',()):
        available = _moment(item.get('availableAfter'))
        label=_moment(item.get('timestamp'))
        if available > cutoff or label>=available:
            raise TradingBoundaryError('Forecast inputs include a market candle after the decision cutoff.')
        if previous is not None and label<=previous:
            raise TradingBoundaryError('The daily warm-up must be in chronological order.')
        previous=label
        bar = _bar(item,label,available)
        if bar is None:
            raise TradingBoundaryError('The saved native warm-up has an invalid OHLCV bar.')
        known.append(bar)
    if not known or _moment(known[-1]['availableAfter']) != cutoff:
        raise TradingBoundaryError('The dated native warm-up must end at the forecast origin.')
    start = _timestamp(known[-1]['timestamp'])
    calendar = _next_sessions(start)[:len(targets)]
    if [item[0] for item in calendar] != targets:
        raise TradingBoundaryError('The saved path does not match the following exchange sessions.')
    first = next((i for i,target in enumerate(targets)
                  if target.astimezone(NY).replace(hour=9,minute=30,second=0,microsecond=0)>=issued),None)
    if first is None or forecast.get('evidenceMode')=='reconstructed':
        raise TradingBoundaryError('This vintage has no as-issued forward session available for qualification.')
    candles = (forecast.get('native') or {}).get('candles') or {}
    paths = candles.get('samplePaths') or []
    if path_index is not None and (type(path_index) is not int or path_index < 0):
        raise TradingBoundaryError('Invalid forecast sample index.')
    valid, excluded, seen = [], [], set()
    for ordinal,path in enumerate(paths):
        index = path.get('sampleIndex',ordinal)
        if type(index) is not int or index in seen:
            raise TradingBoundaryError('Ambiguous forecast sample identity.')
        seen.add(index)
        if path_index is not None and path_index != index:
            continue
        points = path.get('points') or []
        future = []
        if path.get('valid') is not False and len(points)==len(calendar):
            for step,(point,(label,available)) in enumerate(zip(points,calendar,strict=True),1):
                if point.get('step',step)!=step or _moment(point.get('timestamp'))!=label:
                    break
                row = _bar(point,label,available)
                if row is None:
                    break
                future.append(row)
        if len(future)!=len(targets):
            excluded.append(index)
            continue
        valid.append((index,[*known,*future]))
    if not valid:
        raise TradingBoundaryError('The requested saved forecast has no complete, coherent OHLCV sample path.')
    begin = targets[first].astimezone(NY).date()
    end = targets[-1].astimezone(NY).date()+timedelta(days=1)
    return begin,end,valid,excluded


def native_optimizer_solutions(cursor, project, deck, quant, symbol, as_of, *, study_id=None, solution_id=None):
    """Read completed native holdouts frozen and published before an underlying forecast was issued."""
    from app.python_models.workbench_bots import BotSettings
    when = _moment(as_of) if isinstance(as_of,str) else as_of
    if when is None or when.tzinfo is None:
        raise TradingBoundaryError('A dated, timezone-aware forecast issue is required.')
    cursor.execute("""SELECT r.lifecycle_run_id AS study_id,r.finished_at,e AS receipt
        FROM ag_catalog.trading_lifecycle_runs r
        JOIN ag_catalog.agent_card_revisions v ON v.revision_id=r.card_revision_id
        CROSS JOIN LATERAL jsonb_array_elements(r.lifecycle_events) e
        WHERE r.project_id=%s AND r.deck_id=%s AND r.card_id=%s AND v.runtime_profile='quant-analyst'
          AND r.mode='workbench' AND r.status='completed' AND r.finished_at<=%s
          AND r.data_provenance->>'format'='quant.count-study.v1'
          AND r.data_provenance->'definition'->>'ticker'=%s
          AND r.data_provenance->'definition'->>'periodMode'='bot_only'
          AND r.data_provenance->'definition'->'evolution'->>'validationStart' IS NOT NULL
          AND e->>'phase'='validation' AND e->>'status'='completed'
          AND (r.data_provenance->'search'->'frozen') ? (e->'genome'->>'id')
          AND (%s::uuid IS NULL OR r.lifecycle_run_id=%s)
          AND (%s::text IS NULL OR e->>'id'=%s)
        ORDER BY r.finished_at DESC,r.lifecycle_run_id,e->>'id'""",
        (project,deck,quant,when,symbol,study_id,study_id,solution_id,solution_id))
    best={}
    for row in cursor.fetchall():
        receipt=row['receipt']
        genome=receipt.get('genome') or {}
        native=genome.get('strategy') or {}
        bot=native.get('bot')
        if not bot or native.get('engine') not in (bot,'custom_indicator') or not isinstance(native.get('settings'),dict):
            continue
        clock=receipt.get('clock') or {}
        if not clock.get('start') or not clock.get('end'):
            continue
        start=_moment(clock.get('start'))
        stop=_moment(clock.get('end'))
        average=(receipt.get('metrics') or {}).get('avg_commitment')
        positions=receipt.get('positions') or []
        if stop>when or stop<=start or not positions or type(average) not in (int,float) or average<=0:
            continue
        pnls=[trade.get('pnl') for trade in positions]
        if any(type(p) not in (int,float) or not isfinite(p) for p in pnls):
            continue
        capital_days=average*(stop-start).total_seconds()/86400
        efficiency=fsum(p if p>=0 else 2*p for p in pnls)/capital_days
        settings=BotSettings.model_validate(native['settings']).model_dump(mode='json')
        source=dict(studyId=str(row['study_id']),solutionId=receipt['id'],engine=native['engine'],
                    effectiveSettings=settings,baseAllocationPercent=native.get('allocation'),
                    validationThrough=stop.isoformat(),publishedAt=row['finished_at'].isoformat(),
                    historicalLossAdjustedEfficiency=efficiency)
        if bot not in best or efficiency>best[bot]['historicalLossAdjustedEfficiency']:
            best[bot]=source
    return best


def validated_native_solution(cursor, project, deck, quant, symbol, bot, study_id, solution_id, as_of):
    try:
        study=str(UUID(str(study_id)))
    except ValueError as error:
        raise TradingBoundaryError('Invalid native optimization study ID.') from error
    result=native_optimizer_solutions(cursor,project,deck,quant,symbol,as_of,study_id=study,solution_id=solution_id)
    if bot not in result:
        raise TradingBoundaryError('No matching published native validation for this ticker and forecast issue.')
    return result[bot]


@lru_cache(maxsize=64)
def _session_hours(start,end):
    import pandas_market_calendars as calendars
    sessions=calendars.get_calendar('NYSE').schedule(start,date.fromisoformat(end)-timedelta(days=1))
    return tuple((day.date(),session.market_open.to_pydatetime(),session.market_close.to_pydatetime())
                 for day,session in sessions.iterrows())


def episode_statistics(result, bars):
    """Use position cost while it is occupied. A flat fill closes one episode, including all adds and trims."""
    fills = sorted(result['fills'],key=lambda fill:_moment(fill['timestamp']))
    observations = {date.fromisoformat(row['session']):row for row in bars}
    events = []
    for i,fill in enumerate(fills):
        events.append((_moment(fill['timestamp']),0,i,fill))
    for day,opening,closing in _session_hours(result['start'],result['endExclusive']):
        row = observations.get(day)
        if row:
            events.append((closing,1,opening,row))
    events.sort(key=lambda item:item[:3])
    position, principal, capital_seconds, peak, deployed = 0.,0.,0.,0.,0.
    previous, episode = None,None
    completed = []
    unknown_fees = False
    short_principal = False
    for stamp,kind,order_or_open,event in events:
        if previous is not None:
            interval = principal*(stamp-previous).total_seconds()
            capital_seconds += interval
            if episode is not None:
                episode['dollarSeconds'] += interval
        previous = stamp
        if kind:
            if episode is not None:
                # Signals and fills occur at the daily open. Report within-session OHLC excursion
                # only when the remaining position was established by the market open.
                if episode['lastFill'] <= order_or_open:
                    adverse = event['low'] if position>0 else event['high']
                    pnl = episode['realized']+position*(adverse-principal/abs(position))-episode['fees']
                    episode['maxAdverseExcursionUsd'] = max(episode['maxAdverseExcursionUsd'],-pnl)
            continue
        price, quantity = float(event['price']), float(event['quantity'])
        purchase = event['side'] in ('buy','buy_to_cover','buy_to_open','buy_to_close')
        side = 1 if purchase else -1
        fee = event.get('tradeCost')
        unknown_fees |= fee is None
        cost = float(fee) if fee is not None else 0.
        remaining = quantity
        if position*side < 0:
            close = min(remaining,abs(position))
            basis = principal/abs(position)
            episode['realized'] += (1 if position>0 else -1)*close*(price-basis)
            episode['fees'] += cost*close/quantity
            episode['lastFill'] = stamp
            principal -= basis*close
            position += side*close
            remaining -= close
            if abs(position)<1e-8:
                principal,position = 0.,0.
                episode.update(exit=stamp.isoformat(),holdingMinutes=(stamp-episode['begin']).total_seconds()/60,
                               net=episode['realized']-episode['fees'])
                episode['maxAdverseExcursionUsd']=max(episode['maxAdverseExcursionUsd'],-episode['net'])
                episode.pop('begin'); episode.pop('lastFill')
                completed.append(episode)
                episode=None
        if remaining>1e-8:
            if episode is None:
                episode=dict(entry=stamp.isoformat(),begin=stamp,realized=0.,fees=0.,dollarSeconds=0.,
                             maxAdverseExcursionUsd=0.)
            episode['fees']+=cost*remaining/quantity
            episode['lastFill']=stamp
            principal+=remaining*price
            deployed+=remaining*price
            position+=side*remaining
            peak=max(peak,principal)
            short_principal |= position<0
    wins=fsum(max(0.,row['net']) for row in completed)
    losses=-fsum(min(0.,row['net']) for row in completed)
    days=capital_seconds/86400
    completed_holds=[row['holdingMinutes'] for row in completed]
    duration_known=all(minutes>0 for minutes in completed_holds)
    return dict(completedTrades=len(completed), openQuantity=position, peakCommitment=peak,
        totalEntryPrincipal=deployed,
        realizedPerInvestedDollar=(wins-losses)/deployed if deployed and not unknown_fees else None,
        markedPerInvestedDollar=(result['endingPortfolioValue']-result['initialCapital'])/deployed if deployed else None,
        netRealized=None if unknown_fees else wins-losses, grossWinningProfit=None if unknown_fees else wins,
        grossLosses=None if unknown_fees else losses, investedDollarDays=days,
        lossAdjustedEfficiency=(wins-2*losses)/days if days>0 and duration_known and not (unknown_fees or short_principal) else None,
        netProfit=result['endingPortfolioValue']-result['initialCapital'],
        maximumAdverseExcursionUsd=max([0.,*[row['maxAdverseExcursionUsd'] for row in completed],
                                       *([episode['maxAdverseExcursionUsd']] if episode else [])]),
        entry=fills[0]['timestamp'] if fills else None, exit=completed[-1]['exit'] if completed else None,
        holdingMinutes=median(completed_holds) if completed_holds else None,
        holdingDistributionMinutes=sorted(completed_holds), episodes=completed,
        costBasis=result['costs'], shortMarginMeasured=not short_principal,
        spreadMeasured=False, financingMeasured=False)


def evaluate_native_paths(forecast, bot, symbol, capital, fee_bps, path_index=None, settings=None, allocation=None, *, prepared=None):
    from app.python_models.trading_backtest import _run
    begin,end,valid,excluded=prepared if prepared is not None else path_inputs(forecast,symbol,path_index)
    outcomes=[]
    for index,bars in valid:
        result=_run(bot,[symbol],begin.isoformat(),end.isoformat(),capital,fee_bps,0,
                    market_rows={symbol:bars},market_feed='synthetic-kronos',settings=settings,
                    base_allocation_percent=allocation,synthetic_forward=True)
        stats=episode_statistics(result,bars)
        outcomes.append(dict(stats,sampleIndex=index,fills=result['fills'],endingValue=result['endingPortfolioValue'],
                             inputSnapshotSha256=result['inputSnapshotSha256']))
    dollars=fsum(item['investedDollarDays'] for item in outcomes)
    scored=all(item['investedDollarDays']==0 or item['lossAdjustedEfficiency'] is not None for item in outcomes)
    efficiency=fsum(item['grossWinningProfit']-2*item['grossLosses'] for item in outcomes)/dollars if scored and dollars else None
    return dict(status='complete',mode='synthetic_forward_simulation',forecastId=forecast['forecastId'],
                component=forecast['component'],issuedAt=forecast.get('issuedAt') or forecast.get('generatedAt'),
                cutoff=forecast['cutoff'],start=begin.isoformat(),endExclusive=end.isoformat(),
                excludedSampleIndices=excluded,completedPaths=len(outcomes),paths=outcomes,
                expectedNetProfit=fmean(r['netProfit'] for r in outcomes),
                expectedLossUsd=fmean(r['grossLosses'] for r in outcomes) if all(r['grossLosses'] is not None for r in outcomes) else None,
                expectedCapitalUsd=fmean(r['peakCommitment'] for r in outcomes),lossAdjustedEfficiency=efficiency,
                observedProfits=False, brokerOrdersSubmitted=False,
                costBasis='Simulated native fills and configured fees. Historical bid/ask, market impact and financing are unobserved on forecast paths.')
