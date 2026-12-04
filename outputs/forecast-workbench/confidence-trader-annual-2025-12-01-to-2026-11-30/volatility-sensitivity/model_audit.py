# Entity: Trading
# Relationship: Regrades saved annual forecasts and prepares causal accuracy-filtered readings for historical research.

import gzip
import json
import math
import sqlite3
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median, quantiles

from app.python_models.forecast_components import COMPONENTS
from app.python_models.frogtrader_agreement import answer, kronos_count_path, kronos_future_directions
from app.python_models.trading_trade_qualification import count_outcomes, qualification_plan
from app.python_models.volatility_count import volatility_vote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCOPE = json.loads((ROOT/'scope.json').read_bytes())
SYMBOLS = SCOPE['symbols']
KRONOS = 'kronos-mini.ohlc'
HALF_LIFE = 15
FIT_WINDOW = 30


def load(name):
    return json.loads((ROOT/name).read_bytes())


def at(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc).isoformat()


def write(name, value):
    path = HERE/name
    if path.suffix == '.gz':
        with gzip.open(path, 'wt', encoding='utf-8') as stream:
            json.dump(value, stream, separators=(',', ':'), allow_nan=False)
    else:
        path.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n', encoding='utf-8')


def fit(history):
    if len(history) < 2:
        return None
    weights = [2**(-age/HALF_LIFE) for age in range(len(history)-1, -1, -1)]
    return math.fsum(weight for good, weight in zip(history, weights, strict=True) if good)/math.fsum(weights)


def ratio(numerator, denominator):
    return numerator/denominator if denominator else None


def compare_fit(rebuilt, recorded, checks, key):
    checks[key+'_compared'] += 1
    if rebuilt is None or recorded is None:
        equal = rebuilt is None and recorded is None
    else:
        equal = math.isclose(rebuilt, recorded, rel_tol=0, abs_tol=1e-12)
    if not equal:
        checks[key+'_mismatch'] += 1


def wilson(correct, total):
    if not total:
        return None, None
    p = correct/total
    z = 1.959963984540054
    center = p+z*z/(2*total)
    half = z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))
    return (center-half)/(1+z*z/total), (center+half)/(1+z*z/total)


def timing(rows):
    seen = [r for r in rows if r['status'] == 'complete']
    values = sorted(r['seconds'] for r in seen if r['seconds'] is not None and r['seconds']>0)
    return dict(timed=len(values), timingCoverage=ratio(len(values),len(seen)),
                secondsP50=median(values) if values else None,
                secondsP90=values[math.ceil(len(values)*.9)-1] if values else None,
                secondsTotal=math.fsum(values) if values else None,
                provider=' / '.join(sorted({r['provider'] for r in seen if r['provider']})))


def grades_for(ticker, bars, origins, archive, checks):
    grades, availability = {}, {}
    plan = qualification_plan('Annual forecast audit', 'long', '1Day', symbol=ticker, model_ids=SCOPE['models'])
    for model, choice in plan['models'].items():
        use, = choice['uses']
        criterion = choice['criteria'][use]
        horizon = criterion.get('countPathHorizon', 1)
        accepted = {}
        with (ROOT/'forecasts'/f'{ticker}-{model}.jsonl').open(encoding='utf-8') as stream:
            for row in map(json.loads, stream):
                issued = at(row['studyIssue'])
                if issued in accepted:
                    checks['repeated_forecast_origins'] += 1
                if issued in origins:
                    accepted[issued] = row
        saved = {(at(row['cutoff']), score['measurement']['lead']):score['measurement']
                 for row in archive['models'][model] for score in row.get('outcomes', [])}
        estimate = defaultdict(Counter)
        for origin, i in origins.items():
            row = accepted.get(origin)
            for lead in range(1,horizon+1):
                estimate[lead]['planned'] += 1
            if not row or row['status'] != 'complete' or row['modelRecipe'] != choice['recipe']:
                status = row['status'] if row else 'missing'
                for lead in range(1,horizon+1):
                    estimate[lead]['failed' if status in ('error','failed') else 'missing'] += 1
                continue
            history = row['history']
            if (at(row['cutoff']) != origin or at(row['issuedAt']) < origin
                    or not history or at(history[-1]['timestamp']) != at(bars[i]['timestamp'])
                    or any(history[-1][name]!=bars[i][name] for name in ('open','high','low','close','volume'))
                    or any(at(bar['availableAfter']) > origin for bar in history)):
                checks['origin_mismatch'] += 1
                for lead in range(1,horizon+1):
                    estimate[lead]['missing'] += 1
                continue
            first = answer(row)
            votes = {1:first[0]} if first is not None else {}
            path = kronos_count_path(row,horizon)
            votes.update({lead:signed for lead,_,_,signed in kronos_future_directions(path)})
            measured = {x['measurement']['lead']:x['measurement']
                        for x in count_outcomes(row,criterion,use,bars[i+1:i+1+horizon])}
            for lead in range(1,horizon+1):
                if i+lead >= len(bars):
                    estimate[lead]['unresolved'] += 1
                    continue
                if lead not in votes:
                    estimate[lead]['missing' if model==KRONOS else 'abstained'] += 1
                    continue
                resolved = at(bars[i+lead]['availableAfter'])
                result = measured.get(lead)
                if not result or at(result['through']) != resolved or at(row['issuedAt']) >= resolved:
                    checks['target_mismatch'] += 1
                    estimate[lead]['missing'] += 1
                    continue
                checks['grade_compared'] += 1
                if result != saved.get((origin,lead)):
                    checks['grade_mismatch'] += 1
                target_kind = COMPONENTS[model].task
                prediction, actual = result['prediction'],result['actual']
                if target_kind=='direction':
                    prediction-=1
                    actual-=1
                grades[model,lead,origin] = dict(issued=origin,resolved=resolved,session=bars[i+lead]['session'],
                    prediction=prediction,actual=actual,vote=result['vote'],correct=int(prediction==actual))
                estimate[lead]['eligible'] += 1
        for lead, counts in estimate.items():
            availability[model,lead] = counts
    return grades, availability


def volatility_grades(ticker, bars, origins, checks):
    items, coverage, weights = {}, defaultdict(Counter), {}
    ledger = {at(origin):item for origin,item in load(f'{ticker}-volatility-count-active-ledger.json')['rows'].items()}
    returns = [0.]+[math.log(b['close']/a['close']) for a,b in zip(bars,bars[1:])]
    for model in SCOPE['volatilityModels']:
        past = deque(maxlen=FIT_WINDOW)
        for origin,i in origins.items():
            coverage[model,1]['planned'] += 1
            row = ledger.get(origin,{}).get('models',{}).get(model,{})
            if row.get('status') != 'complete':
                coverage[model,1]['missing'] += 1
                continue
            if ledger[origin]['target'] != bars[i+1]['session'] or at(row['plannedResolution']) != at(bars[i+1]['availableAfter']):
                coverage[model,1]['missing'] += 1
                checks['volatility_target_mismatch'] += 1
                continue
            if row.get('realizedVote') is None:
                coverage[model,1]['unresolved'] += 1
                continue
            reported = row['fit']['fitFactor']
            compare_fit(fit(past),reported,checks,'volatility_fit')
            center = row['modelDetails'].get('meanPercentReturn',0)/100
            recent = [(move-center)**2 for move in returns[i-39:i+1]]
            actual_var = (returns[i+1]-center)**2
            prediction = volatility_vote(recent,row['forecast'])['vote']
            actual = volatility_vote(recent,actual_var)['vote']
            checks['volatility_target_compared'] += 1
            if (prediction,actual) != (row['forecastVote'],row['realizedVote']):
                checks['volatility_target_mismatch'] += 1
            past.append(actual==prediction)
            persistence = row['referenceVote']
            coverage[model,1]['eligible'] += 1
            items[model,1,origin] = dict(issued=origin,resolved=at(row['plannedResolution']),session=bars[i+1]['session'],
                prediction=prediction,actual=actual,correct=int(prediction==actual),target=row['target'],
                persistence=int(persistence==actual),qlike=row['qlike'],persistenceQlike=row['persistenceQlike'])
            weights[model,1,origin] = dict(fit=reported,vote=prediction)
    return items,coverage,weights


def archived_weights(archive, grades, checks):
    grouped = defaultdict(list)
    for (model,lead,_),grade in grades.items():
        grouped[model,lead].append(grade)
    for values in grouped.values():
        values.sort(key=lambda g:g['resolved'])
    by_origin = {at(origin):r for origin,r in archive['counts'].items()}
    running = defaultdict(lambda:0)
    histories = defaultdict(lambda:deque(maxlen=FIT_WINDOW))
    binaries = defaultdict(lambda:deque(maxlen=FIT_WINDOW))
    weights, gates = {}, {}
    for origin, group in sorted(by_origin.items()):
        immediate, later = group['votes'], group['kronosFutureVotes']
        roster = []
        for vote in [*immediate,*later]:
            lead = vote.get('lead',1)
            model = KRONOS if lead>1 else vote['component']
            key = model,lead
            events = grouped[key]
            eligible_binary = COMPONENTS[model].task!='reversal'
            while running[key] < len(events) and events[running[key]]['resolved'] <= origin:
                grade = events[running[key]]
                if grade['issued']>=origin:
                    raise ValueError('A current forecast entered its own fitness estimate.')
                histories[key].append(grade['correct'])
                if eligible_binary and abs(grade['prediction'])==abs(grade['actual'])==1:
                    binaries[key].append(grade['correct'])
                running[key] += 1
            recorded = vote['fitFactor']
            compare_fit(fit(histories[key]),recorded,checks,'directional_fit')
            factor = 2**(1-lead)
            if not math.isclose(vote['contribution'],vote['vote']*(recorded or 0.)*factor,abs_tol=1e-12):
                checks['weighted_vote_mismatch'] += 1
            quality = fit(binaries[key])
            weights[model,lead,origin] = dict(fit=recorded,vote=vote['vote'],binaryFit=quality,
                binaryN=len(binaries[key]),contribution=vote['contribution'])
            roster.append((lead, vote['vote'], recorded, quality, eligible_binary, factor))
        near = math.fsum(v[1]*(v[2] or 0)*v[5] for v in roster if v[0]==1)
        full = math.fsum(v[1]*(v[2] or 0)*v[5] for v in roster)
        checks['count_compared'] += 1
        if (group['directionalCount'] is not None and not math.isclose(full,group['directionalCount'],abs_tol=1e-12)
                or not math.isclose(near,math.fsum(v['contribution'] for v in immediate),abs_tol=1e-12)):
            checks['count_mismatch'] += 1
        for mode in ('gate', 'skill'):
            first = []
            future = []
            filtered = 0
            for lead, vote, prior, accuracy, binary, factor in roster:
                if binary and (accuracy is None or accuracy<=.5):
                    filtered += int(vote!=0)
                    continue
                new = max(0.,2*accuracy-1) if mode=='skill' and binary else prior or 0.
                (first if lead==1 else future).append(vote*factor*new)
            gates.setdefault(origin,{})[mode] = dict(d=math.fsum(first) if first else None,
                s=math.fsum(first+future) if first or future else None,n=len(first),filtered=filtered)
    return weights,gates


def metrics(target, groups, coverage, weight_rows, runtime):
    binary = [r for r in groups if abs(r['prediction'])==abs(r['actual'])==1] if target!='reversal' else []
    correct, bcorrect = sum(r['correct'] for r in groups),sum(r['correct'] for r in binary)
    volatility = target.startswith('variance')
    baseline_name = 'Variance persistence' if volatility else 'No reversal' if target=='reversal' else 'Always up (matched Up/Down)'
    baseline_n = len(groups) if volatility or target=='reversal' else len(binary)
    if volatility:
        baseline = sum(r['persistence'] for r in groups)
    elif target=='reversal':
        baseline = sum(r['actual']==0 for r in groups)
    else:
        baseline = sum(r['actual']==1 for r in binary)
    fit_rows = [r['fit'] for r in weight_rows if r['fit'] is not None]
    binary_fit = [r['binaryFit'] for r in weight_rows if r.get('binaryFit') is not None and r['vote']!=0]
    signed = [r for r in weight_rows if r['vote']!=0]
    low95,high95=wilson(bcorrect,len(binary))
    return dict(planned=coverage['planned'],eligible=len(groups),correct=correct,accuracy=ratio(correct,len(groups)),
        coverage=ratio(len(groups),coverage['planned']),missing=coverage['missing'],failed=coverage['failed'],
        unresolved=coverage['unresolved'],abstained=coverage['abstained'],flat=sum(r['prediction']==0 for r in groups),
        actualUp=sum(r['actual']==1 for r in binary),binaryN=len(binary),binaryCorrect=bcorrect,
        binaryAccuracy=ratio(bcorrect,len(binary)),binaryLow95=low95,binaryHigh95=high95,baseline=baseline_name,
        baselineN=baseline_n,benchmark=ratio(baseline,baseline_n),
        qlike=mean(r['qlike'] for r in groups) if volatility and groups else None,
        persistenceQlike=mean(r['persistenceQlike'] for r in groups) if volatility and groups else None,
        usedFits=len(fit_rows),fitMean=mean(fit_rows) if fit_rows else None,
        fitMedian=median(fit_rows) if fit_rows else None,ordinaryFitAtOrBelow50=ratio(sum(f<=.5 for f in fit_rows),len(fit_rows)),
        signedVotes=len(signed),binaryFitKnown=len(binary_fit),binaryFitBelow=ratio(sum(f<.5 for f in binary_fit),len(binary_fit)),
        binaryFitAtOrBelow50=ratio(sum(f<=.5 for f in binary_fit),len(binary_fit)),
        **runtime)


def removals(rows):
    eligible=[r for r in rows if r['ticker']=='Pooled' and r['lead']==1 and not r['target'].startswith('variance')
              and r['binaryN']>=100]
    def lift(row):
        return row['binaryAccuracy']-max(.5,row['benchmark'])
    weak=sorted((r for r in eligible if lift(r)<0),key=lambda r:(lift(r),r['model']))
    times=[r['secondsP50'] for r in eligible if r['secondsP50'] is not None]
    q75=quantiles(times,n=4,method='inclusive')[2]
    slow=sorted((r for r in weak if r['secondsP50'] is not None and r['secondsP50']>=q75),
                key=lambda r:(lift(r),-r['secondsP50'],r['model']))
    jev, luna = 'jev.direction_sequence','llm.direction_sequence'
    return [
        dict(label='Jev removed', models=[jev],why='Explicitly requested provider comparison.'),
        dict(label='Luna removed',models=[luna],why='Explicitly requested provider comparison.'),
        dict(label='Jev and Luna removed',models=[jev,luna],why='Explicitly requested combined provider comparison.'),
        dict(label='Lowest benchmark lift removed',models=[r['model'] for r in weak[:2]],
             why='Two lowest pooled lead-1 binary hit-rate lifts versus max(50%, matched always-up) among models with at least 100 comparable results.'),
        dict(label='Slow weak models removed',models=[r['model'] for r in slow[:2]],
             why=f'Two lowest lifts within the weak group with recorded median time at or above the eligible-model 75th percentile ({q75:.3f}s).'),
    ]


def main():
    db = sqlite3.connect((ROOT/'annual-research.sqlite').as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    forecast=defaultdict(list)
    by_status=Counter()
    for row in db.execute('SELECT ticker,model,status,seconds,provider FROM forecast'):
        forecast[row['ticker'],row['model']].append(row)
        forecast['Pooled',row['model']].append(row)
        by_status[row['status']] += 1
    checks=Counter()
    grades=defaultdict(list)
    coverage=defaultdict(Counter)
    weights=defaultdict(list)
    monthly=defaultdict(lambda:defaultdict(list))
    all_gates={}
    for ticker in SYMBOLS:
        bars=load(f'market/{ticker}-daily.json')['rows']
        origins={at(bars[i-1]['availableAfter']):i-1 for i,b in enumerate(bars) if b['session'] in SCOPE['scoredSessions']}
        archive=load(f'{ticker}-251-session-results.json')
        outcome,covered=grades_for(ticker,bars,origins,archive,checks)
        measured,gates=archived_weights(archive,outcome,checks)
        risk,risk_coverage,risk_measured=volatility_grades(ticker,bars,origins,checks)
        for (model,lead,origin),item in (outcome|risk).items():
            for group in (ticker,'Pooled'):
                grades[group,model,lead].append(item)
                monthly[group,model,lead,item['session'][:7]]['outcomes'].append(item)
        for (model,lead),item in (covered|risk_coverage).items():
            for group in (ticker,'Pooled'):
                coverage[group,model,lead].update(item)
        for (model,lead,origin),item in (measured|risk_measured).items():
            for group in (ticker,'Pooled'):
                weights[group,model,lead].append(item)
                month=bars[origins[origin]+1]['session'][:7]
                monthly[group,model,lead,month]['weights'].append(item)
        all_gates[ticker]=gates
        print('Regraded',ticker,len(outcome),'directional and reversal and',len(risk),'volatility targets',dict(checks),flush=True)
    db.close()
    rows=[]
    for (group,model,lead),slots in sorted(coverage.items()):
        subset=grades[group,model,lead]
        task=COMPONENTS[model].task
        target='variance · '+subset[0]['target'] if task=='variance' and subset else task
        rows.append(dict(ticker=group,model=model,lead=lead,target=target,
                         **metrics(target,subset,slots,weights[group,model,lead],timing(forecast[group,model]) if lead==1 else
                                   dict(provider='',timed=None,timingCoverage=None,secondsP50=None,secondsP90=None,secondsTotal=None))))
        assert sum(slots[x] for x in ('eligible','missing','failed','unresolved','abstained'))==slots['planned'],(group,model,lead,slots)
    history=[]
    for (group,model,lead,month),values in sorted(monthly.items()):
        w=[r['fit'] for r in values['weights'] if r['fit'] is not None]
        result=values['outcomes']
        correct=sum(r['correct'] for r in result)
        history.append(dict(ticker=group,model=model,lead=lead,month=month,
            eligible=len(result),correct=correct,accuracy=ratio(correct,len(result)),weights=len(w),
            usedFit=mean(w) if w else None))
    sets=removals(rows)
    write('model-audit.json',dict(checks=dict(checks),forecasts=dict(by_status),rows=rows,monthly=history,removals=sets,
          annualFirst=SCOPE['scoredSessions'][0],annualLast=SCOPE['scoredSessions'][-1]))
    write('accuracy-count-series.json.gz',all_gates)
    write('removal-sets.json',sets)
    print('Predeclared removal sets',[(r['label'],r['models']) for r in sets],flush=True)


if __name__=='__main__':
    main()
