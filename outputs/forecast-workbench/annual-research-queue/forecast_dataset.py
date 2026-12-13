# Entity: Trading
# Relationship: Publishes daily market-relative Count, volatility qualification and independently resolved Kronos Fitness 7 alongside the queue's original forecast receipts.

import json
import math
import os
import sys
from collections import defaultdict, deque
from statistics import median

from forecast_worker import (
    ACTIVE_DIRECTIONAL_MODELS, ACTIVE_VOLATILITY_MODELS, ANNUAL, COMPONENTS, KRONOS, MODELS,
    raw_path, read, write,
)
from app.python_models.frogtrader_agreement import (
    FIT_HALF_LIFE, SCORING_VERSION, answer, kronos_future_directions, measured_fit,
)
from app.python_models.trading_trade_qualification import count_outcomes, qualification_plan
from app.python_models.volatility_count import volatility_vote

sys.path.insert(0, str(ANNUAL))
sys.path.insert(0, str(ANNUAL/'liquidity-aware-count'))
from single_volatility import classify_skill, historical_vote


def assess(criterion, history, cutoff, lead):
    fit = measured_fit({'criterion':criterion}, history, criterion, as_of=cutoff, lead=lead)
    return dict(fitness=fit['fitFactor'] if fit['resolved'] == 7 else None,
                resolved=fit['resolved'], evidence=fit['evidenceIds'])


def publish(symbol, bars, first, last, out, *, final_close=None):
    plans = qualification_plan('Annual research', 'long', '1Day', symbol=symbol, fit_window=7)['models']
    criteria = {}
    for model, plan in plans.items():
        criteria[model] = plan['criteria'][plan['uses'][0]]
    for model in ACTIVE_VOLATILITY_MODELS:
        criteria[model] = dict(scoringVersion=SCORING_VERSION, symbol=symbol, component=model, frame='1Day',
            horizon=1, fitWindow=7, fitHalfLife=FIT_HALF_LIFE, comparison='rolling20.native_variance.v1',
            target='demeaned_squared_log_return' if model == 'garch.variance' else 'squared_log_return')
    pending = defaultdict(list)
    histories = defaultdict(lambda:deque(maxlen=7))
    skill = defaultdict(list)
    returns = [None] + [math.log(later['close']/earlier['close']) if 'close' in later else None
                        for earlier, later in zip(bars, bars[1:])]
    score_rows = 0
    outstanding = 0
    file = out/'dataset.jsonl'
    temp = file.with_suffix('.partial')
    with temp.open('w', encoding='utf-8', newline='\n') as target:
        for i in range(first-13, last+1):
            origin, actual = bars[i:i+2]
            at = origin['availableAfter']
            for model, lead, receipt, sample in pending.pop(at, ()):
                histories[model,lead].append(receipt)
                if sample:
                    skill[model].append(sample)
            prices, directional, risk, kronos, files, outcomes = {}, {}, {}, [], {}, {}
            for model in MODELS:
                if model != KRONOS and i < first-7:
                    continue
                path = raw_path(out, model, origin)
                row = read(path)
                files[model] = path.relative_to(out).as_posix()
                criterion = criteria[model]
                ident = f'{symbol}/{model}/{at}'
                sample = None
                if model in ACTIVE_DIRECTIONAL_MODELS:
                    prediction = answer(row)
                    if prediction is None:
                        raise ValueError(f'No directional answer for {ident}')
                    vote = prediction[0]
                    fit = assess(criterion, histories[model,1], at, 1)
                    directional[model] = dict(vote=vote, prediction=prediction[1], **fit,
                        contribution=(vote*fit['fitness'] if fit['fitness'] is not None else None))
                    observed = [bar for bar in bars[i+1:i+8] if 'close' in bar]
                    values = count_outcomes(row, criterion, plans[model]['uses'][0], observed)
                    normalized = row.get('normalized') or {}
                    change = normalized.get('predictedReturn')
                    if COMPONENTS[model].task in ('sequence', 'return', 'ohlc') and (
                            isinstance(change, (int,float)) and math.isfinite(change) and change > -1):
                        prices[model] = (row['native']['countPath'][0]['close'] if model == KRONOS
                                         else origin['close']*(1+change))
                    if model == KRONOS:
                        steps = row['native']['countPath'][:7]
                        candles = (row['native'].get('candles') or {}).get('points', [])
                        votes = {1:vote, **{lead:v for lead, _, _, v in kronos_future_directions(steps)}}
                        for lead, step in enumerate(steps, 1):
                            kronos.append(dict(lead=lead, target=step['target'], availableAfter=step['availableAfter'],
                                close=step['close'], candle=(candles[lead-1] if len(candles)>=lead else None),
                                vote=votes[lead], **assess(criterion, histories[model,lead], at, lead)))
                else:
                    detail = row['native']['detail']
                    forecast = detail['stepVariance'][0]
                    mean = detail.get('meanPercentReturn', 0)/100
                    recent = [(value-mean)**2 for value in returns[i-39:i+1]]
                    projected = volatility_vote(recent, forecast)
                    realized = (returns[i+1]-mean)**2 if returns[i+1] is not None else None
                    realized_vote = volatility_vote(recent, realized)['vote'] if realized is not None else None
                    vote = projected['vote']
                    baseline = historical_vote(dict(forecast=forecast, forecastRisk=projected))
                    fit = assess(criterion, histories[model,1], at, 1)
                    grades = {s:classify_skill(skill[model],s) for s in (-1,1)} if fit['resolved']==7 else {}
                    grade = grades.get(vote)
                    risk[model] = dict(variance=forecast,vote=vote,**fit,reference=projected,
                        qualified=bool(grade and grade['qualified']),
                        contractionQualified=bool(grades.get(1) and grades[1]['qualified']),
                        expansionQualified=bool(grades.get(-1) and grades[-1]['qualified']),
                        historicalSkill=grades, historicalSkillObservations=len(skill[model]))
                    sample = dict(origin=at,through=actual['availableAfter'],prediction=vote,
                                  target=realized_vote,benchmark=baseline)
                    values = ([dict(criterion=criterion, measurement=dict(scoringVersion=SCORING_VERSION, lead=1,
                        through=actual['availableAfter'], prediction=vote, actual=realized_vote, realizedVariance=realized))]
                        if realized is not None else [])
                outcomes[model] = [v['measurement'] for v in values]
                for outcome in values:
                    measurement = outcome['measurement']
                    receipt = dict(forecastId=ident, cutoff=at,issuedAt=at,component=model,symbol=symbol,
                        modelRecipe=row['modelRecipe'], scoringVersion=SCORING_VERSION, outcomes=[outcome])
                    pending[measurement['through']].append((model,measurement.get('lead',1),receipt,sample))
            if i < first:
                continue
            if len(directional)!=16 or len(risk)!=2 or len(kronos)!=7 or not prices:
                raise ValueError(f'Incomplete current model/horizon coverage at {at}')
            missing = [key for key, part in {**directional,**risk,
                       **{f'Kronos {s["lead"]}':s for s in kronos}}.items() if part['fitness'] is None]
            if missing:
                raise ValueError(f'Insufficient seven resolved outcomes for {missing} at {at}')
            unresolved = [step['lead'] for step in kronos if not any(
                m.get('lead')==step['lead'] for m in outcomes[KRONOS])]
            outstanding += len(unresolved)
            item = dict(symbol=symbol, session=actual['session'], cutoff=at, target=actual['timestamp'],
                targetAvailableAfter=actual['availableAfter'], referenceClose=origin['close'], raw=files,
                immediateCount=math.fsum(v['contribution'] for v in directional.values()), directional=directional,
                medianForecastClose=median(prices.values()), comparableCloses=prices, volatility=risk, kronos=kronos,
                actual=actual if 'close' in actual else None, resolvedOutcomes=outcomes, unresolvedKronosLeads=unresolved)
            if i == final_close:
                write(out/'next-session.json', item)
                continue
            target.write(json.dumps(item,separators=(',',':'),allow_nan=False)+'\n')
            score_rows += 1
    temp.replace(file)
    return dict(dataset=str(file), scoredSessions=score_rows, fitnessWindow=7, fitHalfLife=FIT_HALF_LIFE,
                unresolvedEndOfDataKronosOutcomes=outstanding,
                nextSessionForecast=str(out/'next-session.json') if final_close is not None else None,
                lastObservedSession=next(b['session'] for b in reversed(bars) if 'close' in b))
