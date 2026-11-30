# Entity: Trading
# Relationship: Reproduces the locked annual Count study offline from frozen market data and records forecast, simulation, and forward-learning evidence.

import contextlib
import hashlib
import io
import json
import logging
import os
import sys
from collections import Counter, defaultdict, deque
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from importlib.metadata import version
from math import log
from pathlib import Path
from threading import Event

STUDY = Path(__file__).resolve().parent
ROOT = STUDY.parents[2]
sys.path.insert(0, str(ROOT / 'apps/python-models'))
for variable in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS'):
    os.environ.setdefault(variable, '1')

import pandas as pd
from dotenv import load_dotenv
from pandas_market_calendars import get_calendar

from app.python_models.forecast_components import COMPONENTS, forecast_recipe
from app.python_models.forecast_workbench import required_symbols, run_component
from app.python_models.frogtrader_agreement import SCORING_VERSION, measured_fit
from app.python_models.trade_count import (
    action_thresholds, native_action_opportunities, qualified_trade_evidence, timestamp,
)
from app.python_models.trading_backtest import _run
from app.python_models.trading_trade_qualification import count_outcomes, qualification_plan
from app.python_models.volatility_count import (
    ACTIVE_VOLATILITY_MODELS, volatility_ensemble_count, volatility_vote,
)
from app.python_models.workbench_bots import BotSettings

ZONE = 'America/New_York'
KRONOS = 'kronos-mini.ohlc'
REMOTE = {'jev.direction_sequence', 'llm.direction_sequence'}
PROVIDER_CREDIT_LIMIT = Event()
FRAME = '1Day'
MODES = {
    'base': ('Original bot', False, False, False),
    'raw_adds': ('Raw Count pyramiding', True, False, False),
    'raw_adds_exits': ('Raw pyramiding + adaptive exits', True, True, False),
    'volatility_adds': ('Volatility-adjusted raw pyramiding', True, False, True),
    'volatility_adds_exits': ('Volatility-adjusted raw pyramiding + adaptive exits', True, True, True),
}
MARKET = {}
SCOPE = {}
CLOSES = {}
FIRST = LAST = 0


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n', encoding='utf-8')
    temporary.replace(path)


def now():
    return datetime.now(timezone.utc).isoformat()


def load_inputs():
    global SCOPE, MARKET, CLOSES, FIRST, LAST
    load_dotenv(ROOT / 'apps/backend/.env', override=False)
    SCOPE = read(STUDY / 'scope.json')
    MARKET = {name: read(STUDY / 'market' / f'{name}-daily.json')['rows'] for name in SCOPE['inputSymbols']}
    days = [row['session'] for row in MARKET['SPY']]
    FIRST = days.index(SCOPE['scoredSessions'][0])
    LAST = days.index(SCOPE['scoredSessions'][-1])
    schedule = get_calendar('NYSE').schedule(days[0], date.fromisoformat(days[-1]) + timedelta(days=21))
    CLOSES = {str(day.date()): row.market_close.isoformat() for day, row in schedule.iterrows()}
    expected_days = list(CLOSES)
    assert days == expected_days[:len(days)], 'Market history has a missing or duplicated NYSE session.'
    assert len(SCOPE['scoredSessions']) == 250 and days[FIRST:LAST+1] == SCOPE['scoredSessions']
    assert FIRST - 67 >= 639, 'The earliest forecast needs 640 completed source candles.'
    assert len(set(SCOPE['models'])) == len(SCOPE['models']) == 25
    assert len(set(SCOPE['botRoster'])) == len(SCOPE['botRoster']) == 10
    assert tuple(SCOPE['volatilityModels']) == ACTIVE_VOLATILITY_MODELS
    assert SCOPE['scoringVersion'] == SCORING_VERSION
    for name, rows in MARKET.items():
        assert [row['session'] for row in rows] == days, name
        assert all(timestamp(row['availableAfter']) == timestamp(CLOSES[row['session']]) for row in rows), name
    logging.getLogger('lightning.pytorch').setLevel(logging.ERROR)
    logging.getLogger('pytorch_lightning').setLevel(logging.ERROR)
    logging.getLogger('lightning_fabric').setLevel(logging.ERROR)


def forecast_path(symbol, model):
    return STUDY / 'forecasts' / f'{symbol}-{model}.jsonl'


def credit_rejection(record):
    reason = (record.get('reason') or '').casefold()
    return record.get('status') != 'complete' and '402 payment required' in reason


def forecasts(symbol, model):
    path = forecast_path(symbol, model)
    if not path.exists():
        return []
    with path.open(encoding='utf-8') as source:
        rows = [json.loads(line) for line in source if line.strip()]
    # A provider rejection did not produce a forecast. Leave the attempt in
    # the ledger and resume only the missing origin after credits are restored.
    return [row for row in rows if model not in REMOTE or not credit_rejection(row)]


def target_close(label):
    return CLOSES[str(pd.Timestamp(label).tz_convert(ZONE).date())]


def generate(symbol, model):
    variance = model in ACTIVE_VOLATILITY_MODELS
    first = FIRST - 67 if model == KRONOS else FIRST - 61
    spec = COMPONENTS[model]
    peers = required_symbols(spec, symbol)
    existing = forecasts(symbol, model)
    seen = {timestamp(row['studyIssue']) for row in existing}
    if len(seen) != len(existing):
        raise ValueError(f'Duplicate forecast origins in {symbol}/{model}.')
    totals = Counter(row['status'] for row in existing)
    with forecast_path(symbol, model).open('a', encoding='utf-8', newline='\n', buffering=1) as sink:
        for index in range(first, LAST+1):
            cutoff = MARKET[symbol][index]['availableAfter']
            if timestamp(cutoff) in seen:
                continue
            if model in REMOTE and PROVIDER_CREDIT_LIMIT.is_set():
                return symbol, model, dict(totals, creditLimited=True)
            lower = 0 if variance else index-639
            frozen = {'series': {peer: {'rows': MARKET[peer][lower:index+1],
                                         'slot': list(range(lower,index+1))} for peer in peers}}
            result = run_component(symbol, FRAME, 1, model, 'current', cutoff, decision_cutoff=cutoff,
                                   frozen_market=frozen, count_path_horizon=7 if model == KRONOS else None)
            result['studyIssue'] = cutoff
            result['studyPhase'] = 'seed' if index < FIRST-31 else 'calibration' if index < FIRST-1 else 'forward'
            result['reconstructedAt'] = result.get('issuedAt') or now()
            if result['status'] == 'complete':
                assert timestamp(result['cutoff']) == timestamp(cutoff)
                if index < LAST:
                    assert timestamp(result['targets'][0]) == timestamp(MARKET[symbol][index+1]['timestamp'])
                result['marketData'].update(feed='sip', regularSession=True)
                result['targetAvailability'] = [target_close(label) for label in result['targets']]
                for step in result['native'].get('countPath', ()):
                    step['availableAfter'] = target_close(step['target'])
                result['history'] = result['history'][-65:]
                result['issuedAt'] = cutoff
                result['evidenceMode'] = 'issued'
                # The coherent seven-step Count path is retained in its native field.
                result['native'].pop('candles', None)
            sink.write(json.dumps(result, allow_nan=False, separators=(',', ':')) + '\n')
            if model in REMOTE and credit_rejection(result):
                PROVIDER_CREDIT_LIMIT.set()
                return symbol, model, dict(totals, creditLimited=True)
            totals[result['status']] += 1
    assert sum(totals.values()) == LAST-first+1, (symbol,model,totals)
    return symbol, model, dict(totals)


def direction_evidence(symbol):
    rows = MARKET[symbol]
    index = {timestamp(row['availableAfter']): i for i, row in enumerate(rows)}
    choices = qualification_plan('Annual Count research', 'long', FRAME, symbol=symbol,
                                 model_ids=SCOPE['models'], kronos={'horizon':7,'decay':.5})['models']
    configs, observations, timeline = {}, defaultdict(list), defaultdict(list)
    ignored = Counter()
    for model in SCOPE['models']:
        option = choices[model]
        use, = option['uses']
        criterion = option['criteria'][use]
        candidates = [record for record in forecasts(symbol, model)
                      if record['status'] == 'complete' and record['modelRecipe'] == option['recipe']]
        # Keep the saved design's identity pin for model-backed forecasts.
        identity = next((row['native']['detail'].get('resolvedModel') for row in reversed(candidates)
                         if row['studyPhase'] == 'seed'), None)
        for row in candidates:
            stamp = timestamp(row['studyIssue'])
            if identity and row['native']['detail'].get('resolvedModel') != identity:
                ignored[model] += 1
                continue
            if model == KRONOS and len(row['native'].get('countPath', ())) != 7:
                ignored[model] += 1
                continue
            initial_fit = {'criterion':criterion, 'use':use, 'modelRecipe':option['recipe'], 'fitnessReceipts':[]}
            config = {key:row[key] for key in ('component','symbol','timeframe','horizon','marketData','modelRecipe')}
            configs.setdefault(model, dict(config, configurationId=model, initialFit=initial_fit))
            obs = dict(row, configurationId=model, forecastId=f'{symbol}/{model}/{stamp.isoformat()}')
            observations[stamp].append(obs)
            i = index[stamp]
            max_observed = FIRST-31 if row['studyPhase'] == 'seed' else LAST
            actual = rows[i+1:min(i+(7 if model == KRONOS else 1),max_observed)+1]
            for result in count_outcomes(obs, criterion, use, actual):
                measurement = result['measurement']
                receipt = {key:obs[key] for key in ('component','configurationId','symbol','modelRecipe','forecastId','cutoff','issuedAt')}
                timeline[timestamp(measurement['through'])].append(
                    dict(receipt, scoringVersion=SCORING_VERSION, outcomes=[result]))
    # A lead has one forecast per daily target. Retain only its most recent 30 resolved answers.
    history = defaultdict(lambda: deque(maxlen=30))
    counts = {}
    for row in rows[:LAST+1]:
        stamp = timestamp(row['availableAfter'])
        for receipt in timeline[stamp]:
            lead = receipt['outcomes'][0]['measurement']['lead']
            history[receipt['component'],lead].append(receipt)
        if stamp not in observations or index[stamp] < FIRST-61:
            continue
        active = [item for window in history.values() for item in window]
        evidence = qualified_trade_evidence(configs.values(), observations[stamp], 'long', validations=active)
        if len(evidence) > 1:
            raise ValueError(f'Conflicting next-session forecast groups for {symbol} at {stamp}.')
        if evidence:
            counts[stamp.isoformat()] = evidence[0]
    final_cutoff = timestamp(rows[LAST]['availableAfter'])
    unresolved = []
    for stamp in sorted(observations)[-7:]:
        for row in observations[stamp]:
            path = row['native'].get('countPath', ())
            if timestamp(row['targetAvailability'][0])>final_cutoff or any(timestamp(x['availableAfter'])>final_cutoff for x in path):
                unresolved.append(row)
    state = dict(configurations=list(configs.values()), missingConfigurations=sorted(set(choices)-configs.keys()),
                 resolvedFitness=[item for window in history.values() for item in window],
                 pendingForecasts=unresolved, identityOrPathExclusions=dict(ignored))
    return counts, state


def risk_evidence(symbol):
    rows = MARKET[symbol]
    logged = [0.0] + [log(new['close']/old['close']) for old,new in zip(rows,rows[1:])]
    raw = {model: {timestamp(row['studyIssue']):row for row in forecasts(symbol, model)}
           for model in ACTIVE_VOLATILITY_MODELS}
    history = {model:deque(maxlen=30) for model in raw}
    pending = defaultdict(list)
    counts = {}
    for index in range(FIRST-61,LAST+1):
        cutoff = rows[index]['availableAfter']
        stamp = timestamp(cutoff)
        for model, receipt in pending.pop(stamp, ()):
            history[model].append(receipt)
        evidence = {}
        next_row = rows[index+1] if index < LAST else None
        for model in raw:
            record = raw[model][stamp]
            if record['status'] != 'complete':
                evidence[model] = {key:record.get(key) for key in ('status','reason','cutoff')}
                continue
            detail = record['native']['detail']
            expected = detail['stepVariance'][0]
            mean = detail.get('meanPercentReturn',0)/100
            recent = [(value-mean)**2 for value in logged[index-39:index+1]]
            predicted = volatility_vote(recent,expected)
            actual_variance = (logged[index+1]-mean)**2 if next_row else None
            realized = volatility_vote(recent,actual_variance) if next_row else None
            criterion = dict(scoringVersion=SCORING_VERSION, component=model, symbol=symbol, frame=FRAME,
                             horizon=1, fitWindow=30, fitHalfLife=15, comparison='rolling20.native_variance.v1',
                             target='demeaned_squared_log_return' if model=='garch.variance' else 'squared_log_return')
            fit = measured_fit({'criterion':criterion}, history[model], criterion, as_of=cutoff)
            identity = f'{symbol}/{model}/{cutoff}'
            planned = record['targetAvailability'][0]
            evidence[model] = dict(status='complete', forecast=expected, realized=actual_variance,
                forecastVote=predicted['vote'], realizedVote=realized['vote'] if realized else None,
                forecastRisk=predicted, realizedRisk=realized, fit=fit, fitCriterion=criterion,
                modelRecipe=record['modelRecipe'], forecastId=identity, plannedResolution=planned)
            if realized:
                receipt = dict(forecastId=identity, component=model, symbol=symbol, cutoff=cutoff, issuedAt=cutoff,
                    scoringVersion=SCORING_VERSION, outcomes=[dict(criterion=criterion, measurement=dict(
                        scoringVersion=SCORING_VERSION, through=planned, prediction=predicted['vote'], actual=realized['vote']))])
                pending[timestamp(planned)].append((model,receipt))
        value = volatility_ensemble_count(evidence)
        counts[stamp.isoformat()] = dict(asOf=cutoff, target=next_row['session'] if next_row else list(CLOSES)[LAST+1], volatilityCount=value, models=evidence)
    return counts, {model:list(receipts) for model,receipts in history.items()}


def accounting(symbol, bot, result, training, sizing, config):
    cash = initial = Decimal(SCOPE['startingCapital'])
    held = basis = realized = purchased = costs = Decimal(0)
    peak_equity = initial
    full_drawdown = peak_exposure = Decimal(0)
    fills_by_date = defaultdict(list)
    for fill in result['fills']:
        fills_by_date[fill['session']].append(fill)
    trace_orders = {row['orderId']:row for row in result['decisions'] if row.get('orderId')}
    pending = {}
    for order in result['orders']:
        pending[order['orderId']] = order
    episode = []
    trades = []
    lots = deque()
    pyramid_realized = Decimal(0)
    equity = []
    adds = []
    fees_for = lambda f: Decimal(str(f['tradeCost'] if f['tradeCost'] is not None else 0))
    positions_closed = 0
    days = MARKET[symbol][FIRST:LAST+1]
    for bar in days:
        day = bar['session']
        for fill in fills_by_date[day]:
            quantity, price = map(lambda field: Decimal(str(fill[field])), ('quantity','price'))
            fee = fees_for(fill)
            costs += fee
            if fill['side'] == 'buy':
                committed = quantity*price
                purchased += committed
                cash -= committed+fee
                held += quantity
                basis += committed+fee
                decision = trace_orders.get(fill['orderId'], {})
                is_add = decision.get('action')=='ADD'
                if is_add:
                    adds.append({'fill':fill, 'decision':decision})
                lots.append([quantity, (committed+fee)/quantity, is_add])
            elif fill['side']=='sell' and Decimal(0)<quantity<=held:
                closing_cost = Decimal(0)
                remaining = quantity
                while remaining:
                    shares, per_share, is_add = lots[0]
                    closed = min(remaining, shares)
                    closing_cost += per_share*closed
                    if is_add:
                        pyramid_realized += closed*(price-per_share-fee/quantity)
                    shares -= closed
                    remaining -= closed
                    if shares:
                        lots[0][0] = shares
                    else:
                        lots.popleft()
                basis -= closing_cost
                proceeds = quantity*price-fee
                cash += proceeds
                realized += proceeds-closing_cost
                held -= quantity
            else:
                raise ValueError(f'Unexpected inventory change {symbol}/{bot}: {fill["side"]}')
            if cash < Decimal('-.000001'):
                raise ValueError(f'Unleveraged cash overrun {symbol}/{bot}: {cash}')
            episode.append(fill)
            if not held:
                pnl = sum((Decimal(str(f['quantity']))*Decimal(str(f['price']))*(1 if f['side']=='sell' else -1)
                           - fees_for(f) for f in episode), Decimal(0))
                trades.append(dict(open=episode[0], closes=[row for row in episode if row['side']=='sell'],
                                   pnl=float(pnl), fills=episode))
                episode = []
                basis = Decimal(0)
                positions_closed += 1
        close = Decimal(str(bar['close']))
        exposure = held*close
        value = cash+exposure
        peak_equity = max(value,peak_equity)
        drawdown = value/peak_equity-1
        full_drawdown = min(drawdown,full_drawdown)
        peak_exposure = max(peak_exposure,exposure)
        equity.append(dict(session=day, equity=float(value), cash=float(cash), shares=float(held),
            exposure=float(exposure), drawdown=float(drawdown), realizedPnl=float(realized),
            unrealizedPnl=float(exposure-basis), grossPurchased=float(purchased), fees=float(costs)))
    months = {}
    previous = {'equity':float(initial),'realizedPnl':0,'unrealizedPnl':0,'grossPurchased':0,'fees':0}
    for i, item in enumerate(equity):
        month = item['session'][:7]
        if i+1<len(equity) and equity[i+1]['session'].startswith(month):
            continue
        fields = ('equity','realizedPnl','unrealizedPnl','grossPurchased','fees')
        delta = {key:item[key]-previous[key] for key in fields}
        months[month] = dict(pnl=delta.pop('equity'), **delta, endingEquity=item['equity'],
                             cumulativePnl=item['equity']-float(initial))
        previous = item
    last = equity[-1]
    pyramid_mark = sum((shares*(Decimal(str(days[-1]['close']))-per_share)
                        for shares,per_share,is_add in lots if is_add),Decimal(0))
    terminal = dict(last, openPositionFills=episode, openCostBasis=float(basis),
        openOrderEvents=[row for row in pending.values() if row['status'] in ('new','submitted','accepted','partial_fill')],
        lastDecision=result['decisions'][-1] if result['decisions'] else None,
        adaptiveThresholds=action_thresholds(sizing,training,days[-1]['availableAfter']) if config['countExits'] else None)
    return dict(status='completed', configuration=config, settings=result['botSettings'], startingEquity=float(initial),
        endingEquity=last['equity'], realizedNet=last['realizedPnl'], unrealizedMark=last['unrealizedPnl'],
        netReturnOnStartingEquity=(last['equity']-float(initial))/float(initial),
        netReturnOnGrossCommittedCapital=(last['equity']-float(initial))/float(purchased) if purchased else None,
        grossCommittedCapital=float(purchased), peakExposure=float(peak_exposure), costsPaid=float(costs),
        maxDrawdown=float(-full_drawdown), tradeCount=positions_closed, completedTrades=trades,
        pyramidRealizedNet=float(pyramid_realized), pyramidUnrealizedMark=float(pyramid_mark),
        pyramidFillCount=len(adds), pyramidFillOrders=adds, allFills=result['fills'], orderEvents=result['orders'],
        sessionDecisions=result['decisions'], equitySeries=equity, monthly=months, finalState=terminal,
        fundingAdjustments=result['fundingAdjustments'], sources=result['sources'], brokerOrdersSubmitted=False)


def market_study(symbol):
    bars = MARKET[symbol][:LAST+1]
    days = SCOPE['scoredSessions']
    counts, direction_state = direction_evidence(symbol)
    risk, risk_state = risk_evidence(symbol)
    report = dict(symbol=symbol, scoredSessions=len(days), counts=counts, volatility=risk, bots={},
                  thresholdTraining={}, endLearningState=dict(asOf=bars[-1]['availableAfter'],
                    direction=direction_state, volatilityResolvedFitness=risk_state, latestVolatility=risk.get(
                        timestamp(bars[-1]['availableAfter']).isoformat())))
    target = STUDY / f'{symbol}-{len(days)}-session-results.json'
    settings = SCOPE['thresholds']
    first = (date.fromisoformat(days[0])-timedelta(days=1)).isoformat()
    warm = bars[FIRST-61]['session']
    end = SCOPE['executionEndExclusive']

    def count_at(cutoff, action):
        row = counts.get(timestamp(cutoff).isoformat())
        if row is None:
            return {}
        return {key:row[key] for key in ('directionalCount','investmentCount','countProjection','participating')} | {
            'decisionScope':'add' if action.startswith('ADD') else 'position'}

    def volatility_at(cutoff):
        row = risk.get(timestamp(cutoff).isoformat())
        return row['volatilityCount'] if row else None

    for bot in SCOPE['botRoster']:
        allocation = SCOPE['botConfigurations'][bot]['baseAllocationPercent']
        bot_settings = BotSettings.model_validate(SCOPE['botConfigurations'][bot]['settings'])

        def simulate(start, **kwargs):
            with contextlib.redirect_stdout(io.StringIO()):
                result = _run(bot,[symbol],start,end,SCOPE['startingCapital'],SCOPE['feeBps'],SCOPE['slippagePerShare'],
                    settings=bot_settings,market_rows={symbol:bars},market_feed=SCOPE['feed'],
                    base_allocation_percent=allocation,**kwargs)
            assert result['brokerOrdersSubmitted'] is False
            return result

        key = f'{bot}/long'
        report['bots'][key] = arms = {}
        try:
            reference = simulate(warm,count_at=count_at,count_thresholds=settings,count_exits=False,count_adds=False)
            training = native_action_opportunities(reference,bars)
            report['thresholdTraining'][key] = training
        except Exception as error:
            training = None
            print(f'TRAINING FAILED {symbol}/{bot}: {error}', flush=True)
        for mode,(label,adds,exits,volatility) in MODES.items():
            config = dict(bot=bot, symbol=symbol, side='long', mode=mode, label=label, countEntries=False,
                          countAdds=adds, countExits=exits, pyramidAuthorization='raw' if adds else None,
                          volatilityEntry=False, volatilityPyramiding=volatility,
                          baseAllocationPercent=allocation, botSettings=bot_settings.model_dump())
            try:
                if exits and training is None:
                    raise ValueError('Economic training simulation failed.')
                run = simulate(first, **(dict(count_at=count_at,count_exits=exits,count_adds=adds,
                        count_thresholds=settings,action_opportunities=training,
                        volatility_pyramid_at=volatility_at if volatility else None) if adds else {}))
                arms[mode] = accounting(symbol,bot,run,training,settings,config)
            except Exception as error:
                arms[mode] = dict(status='failed',configuration=config,reason=str(error))
            print(f'REPLAY {symbol} {bot} {mode} {arms[mode]["status"]}',flush=True)
        save(target,report)
    return report


def summarize(reports, forecast_jobs):
    aggregate = {}
    for mode in MODES:
        arms = [bot.get(mode,{}) for report in reports for bot in report['bots'].values()]
        done = [arm for arm in arms if arm.get('status')=='completed']
        monthly = defaultdict(lambda: defaultdict(float))
        for arm in done:
            for month, value in arm['monthly'].items():
                for key in ('pnl','realizedPnl','unrealizedPnl','grossPurchased','fees'):
                    monthly[month][key] += value[key]
        annual = dict(completedAccounts=len(done), plannedAccounts=len(arms),
            realizedPnl=sum(arm['realizedNet'] for arm in done), openPnl=sum(arm['unrealizedMark'] for arm in done),
            pnl=sum(arm['endingEquity']-arm['startingEquity'] for arm in done),
            grossPurchased=sum(arm['grossCommittedCapital'] for arm in done), fees=sum(arm['costsPaid'] for arm in done),
            maxIndividualDrawdown=max((arm['maxDrawdown'] for arm in done),default=None),
            peakIndividualExposure=max((arm['peakExposure'] for arm in done),default=None))
        annual['returnOnGrossPurchased'] = annual['pnl']/annual['grossPurchased'] if annual['grossPurchased'] else None
        aggregate[mode] = dict(annual=annual, monthly=monthly)
    save(STUDY/'250-session-summary.json',dict(modes=aggregate, forecasts=forecast_jobs, completedAt=now()))


def main():
    load_inputs()
    if '--preflight' in sys.argv:
        from inspect import signature
        from app.python_models.trade_count import count_threshold_settings
        assert 'volatility_pyramid_at' in signature(_run).parameters
        assert count_threshold_settings(SCOPE['thresholds'])['pyramid']['mode']=='raw'
        for symbol in SCOPE['symbols']:
            for model in (*SCOPE['models'],*ACTIVE_VOLATILITY_MODELS):
                assert set(required_symbols(COMPONENTS[model],symbol))<=MARKET.keys(), (symbol,model)
        print(f'Preflight passed, {len(SCOPE["scoredSessions"])} sessions, {len(MARKET)} aligned inputs.',flush=True)
        return
    (STUDY/'forecasts').mkdir(exist_ok=True)
    jobs = [(symbol,model) for model in (*SCOPE['models'],*ACTIVE_VOLATILITY_MODELS) for symbol in SCOPE['symbols']]
    local_jobs = [job for job in jobs if job[1] not in REMOTE]
    local_jobs.sort(key=lambda job:job[1] not in ('ets.return','gaussiannb.direction','garch.variance'))
    runtime = dict(pid=os.getpid(), startedAt=now(), status='forecasting', plannedForecastJobs=len(jobs),
                   plannedSimulations=len(SCOPE['symbols'])*len(SCOPE['botRoster'])*len(MODES),
                   progress={}, versions={name:version(name) for name in ('lumibot','pandas','pandas-market-calendars')})
    progress = STUDY/'progress.json'
    save(progress,runtime)
    print(f'ANNUAL STUDY START pid={os.getpid()} jobs={len(jobs)}',flush=True)
    with ProcessPoolExecutor(max_workers=3,initializer=load_inputs) as local, \
            ThreadPoolExecutor(max_workers=3) as remote:
        submitted = {local.submit(generate,*job):job for job in local_jobs}
        submitted.update({remote.submit(generate,*job):job for job in jobs if job[1] in REMOTE})
        for future in as_completed(submitted):
            symbol,model = submitted[future]
            try:
                _,_,result = future.result()
            except Exception as error:
                result = dict(failed=str(error))
            runtime['progress'][f'{symbol}/{model}'] = result
            save(progress,runtime)
            print(f'FORECAST {symbol} {model} {result}',flush=True)
    blocked = [model for model,value in runtime['progress'].items() if value.get('creditLimited')]
    failed = [model for model,value in runtime['progress'].items()
              if value.get('creditLimited') or 'failed' in value or not value.get('complete',0)]
    if failed:
        runtime.update(status='forecast_incomplete', incomplete=failed, creditLimited=blocked, updatedAt=now())
        save(progress,runtime)
        print(f'FORECAST INCOMPLETE: {failed}',flush=True)
        return 1
    runtime.update(status='replaying',updatedAt=now())
    save(progress,runtime)
    reports = []
    for symbol in SCOPE['symbols']:
        reports.append(market_study(symbol))
    summarize(reports,runtime['progress'])
    successes = sum(arm.get('status')=='completed' for report in reports for bot in report['bots'].values() for arm in bot.values())
    runtime.update(status='completed' if successes==runtime['plannedSimulations'] else 'partial',
                   completedSimulations=successes,completedAt=now())
    save(progress,runtime)
    print(f'ANNUAL STUDY {runtime["status"]} {successes}/{runtime["plannedSimulations"]}',flush=True)
    return 0 if runtime['status']=='completed' else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        progress = STUDY/'progress.json'
        prior = read(progress) if progress.exists() else {}
        save(progress,dict(prior,pid=os.getpid(),status='failed',reason=str(error),updatedAt=now()))
        raise


