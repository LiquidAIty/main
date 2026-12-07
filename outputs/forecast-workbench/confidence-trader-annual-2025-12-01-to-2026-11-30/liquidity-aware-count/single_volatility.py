# Entity: Trading
# Relationship: Selects a qualified volatility vote using resolved historical outcomes and grades its seven-outcome sizing multiplier.

import argparse
from collections import Counter, defaultdict
import csv
from json import loads
from math import fsum
import sys

from dynamic_volatility import ANNUAL, HERE, MARKETS, MODELS, regime, write_csv

sys.path.insert(0,str(ANNUAL))
from research_evidence import iso, weighted_groups

WINDOW=7
HALF_LIFE=15


def historical_vote(row):
    forecast=row['forecast']
    evidence=row['forecastRisk']
    reference=evidence['referenceVariance']
    dropped=forecast-20*(evidence['nextRollingVariance']-reference)
    return regime((reference-dropped)/20,evidence['stableVarianceChange'])


def saved_ledger(ticker):
    file=f'{ticker}-volatility-count-active-ledger.json'
    annual=loads((ANNUAL/file).read_bytes())['rows']
    warm=ANNUAL.parent/'anniversary-count-study'/file
    early=loads(warm.read_bytes())['rows'] if warm.is_file() else {}
    annual={iso(at):row for at,row in annual.items()}
    saved={iso(at):row for at,row in early.items() if iso(at)<min(annual)}
    return annual,{**saved,**annual}


def answered(ledger,model,recipe,first):
    records={}
    for at,item in sorted(ledger.items()):
        row=item['models'].get(model,{})
        if row.get('status')!='complete' or row.get('modelRecipe')!=recipe:
            continue
        predicted,actual=row['forecastVote'],row.get('realizedVote')
        if type(predicted) is not int or type(actual) is not int or predicted not in (-1,0,1) or actual not in (-1,0,1):
            continue
        resolved=iso(row['plannedResolution'])
        if at>=resolved or resolved in records:
            raise ValueError(f'Invalid or duplicate resolved volatility answer {model} {at}.')
        records[resolved]=dict(origin=at,through=resolved,prediction=predicted,
                               target=actual,benchmark=historical_vote(row))
    ordered=sorted(records.values(),key=lambda r:r['through'])
    seeds=[r for r in ordered if r['through']<=first][-WINDOW:]
    return [*seeds,*(r for r in ordered if r['through']>first)]


def classify_skill(samples,sign):
    actual=sum(row['target']==sign for row in samples)
    other=len(samples)-actual
    if not actual or not other:
        return None

    def measure(field):
        alerts=[row for row in samples if row[field]==sign]
        tp=sum(row['target']==sign for row in alerts)
        fp=len(alerts)-tp
        return tp/actual-fp/other, tp/len(alerts) if alerts else None, tp

    skill,precision,success=measure('prediction')
    baseline,benchmark_precision,_=measure('benchmark')
    return dict(lift=skill-baseline,precision=precision,benchmarkPrecision=benchmark_precision,
                positives=success,qualified=(success>0 and skill>baseline+1e-12 and
                    (benchmark_precision is None or precision>=benchmark_precision)))


def choose(ticker):
    annual,ledger=saved_ledger(ticker)
    first=min(annual)
    recipes={model:next(r['models'][model]['modelRecipe'] for _,r in sorted(annual.items())
                        if r['models'].get(model,{}).get('status')=='complete') for model in MODELS}
    samples={model:answered(ledger,model,recipes[model],first) for model in MODELS}
    read={model:0 for model in MODELS}
    for at,entry in sorted(annual.items()):
        candidates=[]
        for model in MODELS:
            evidence=samples[model]
            cursor=read[model]
            while cursor<len(evidence) and evidence[cursor]['through']<=at:
                cursor+=1
            read[model]=cursor
            history=evidence[:cursor]
            observed=history[-WINDOW:]
            current=entry['models'].get(model,{})
            vote=current.get('forecastVote') if current.get('status')=='complete' and current.get('modelRecipe')==recipes[model] else None
            fit=None
            if len(observed)==WINDOW:
                graded=[(row['through'],row['prediction']==row['target'],row['origin']) for row in observed]
                weights=weighted_groups([graded],HALF_LIFE)
                fit=min(1.,max(0.,fsum(weight*row[1] for row,weight in weights)))
            grades={sign:classify_skill(history,sign) for sign in (-1,1)} if len(observed)==WINDOW else {}
            grade=grades.get(vote)
            score=fsum(value['lift'] for value in grades.values() if value and value['qualified'])/2
            qualified=grade is not None and grade['qualified']
            candidates.append(dict(ticker=ticker,origin=at,session=entry['target'],model=model,vote=vote,fit=fit,
                                   resolved=len(observed),availableSkillOutcomes=len(history),qualified=qualified,
                                   selectionScore=score,
                                   contractionQualified=bool(grades.get(1) and grades[1]['qualified']),
                                   expansionQualified=bool(grades.get(-1) and grades[-1]['qualified']),
                                   skillLift=grade['lift'] if grade else None,precision=grade['precision'] if grade else None,
                                   historicalPrecision=grade['benchmarkPrecision'] if grade else None,
                                   fitTargets='|'.join(row['through'] for row in observed),
                                   actual=current.get('realizedVote'),benchmark=historical_vote(current) if vote is not None else None))
        qualified=sorted((row for row in candidates if row['selectionScore']>0),
                         key=lambda r:r['selectionScore'],reverse=True)
        winner=qualified[0] if qualified else None
        if len(qualified)>1 and abs(winner['selectionScore']-qualified[1]['selectionScore'])<=1e-12:
            winner=None
        active=winner if winner and winner['qualified'] else None
        vote=active['vote'] if active else 0
        fit=active['fit'] if active else None
        adjustment=vote*fit if fit is not None else 0.
        yield candidates,dict(ticker=ticker,origin=at,session=entry['target'],
                              model=active['model'] if active else None,selectedModel=winner['model'] if winner else None,
                              vote=vote,fit=fit,
                              adjustment=adjustment,multiplier=1.+adjustment,
                              actual=active['actual'] if active else None,
                              benchmark=active['benchmark'] if active else None)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--independent',action='store_true')
    args=parser.parse_args()
    if args.independent:
        independent()
        return
    details,decisions=[],[]
    for ticker in MARKETS:
        for candidates,decision in choose(ticker):
            details.extend(candidates)
            decisions.append(decision)
    assert len(decisions)==753 and all(0<=r['multiplier']<=2 for r in decisions)
    groups=defaultdict(Counter)
    for row in decisions:
        outcome=groups[row['ticker'],row['model'] or 'none',row['vote']]
        outcome['selected']+=1
        outcome['correct']+=bool(row['model'] and row['actual']==row['vote'])
        outcome['sameOriginBenchmarkCorrect']+=bool(row['model'] and row['benchmark']==row['actual'])
    write_csv('single-volatility-candidates.csv',details)
    write_csv('single-volatility-multipliers.csv',decisions)
    write_csv('single-volatility-selection.csv',[
        dict(ticker=ticker,model=model,vote=vote,**counts) for (ticker,model,vote),counts in sorted(groups.items())])
    print(len(decisions),'causal multiplier decisions',flush=True)


def model_factor(row):
    if row['qualified']!='True' or not row['fit'] or row['vote'] not in ('-1','1'):
        return 1.
    fitness=float(row['fit'])
    if not 0<=fitness<=1:
        raise ValueError('Volatility fitness outside its valid range.')
    return 1+fitness if row['vote']=='1' else 1-.5*fitness


def independent():
    with (HERE/'single-volatility-candidates.csv').open(encoding='utf8',newline='') as stream:
        candidates={(r['ticker'],r['origin'],r['model']):r for r in csv.DictReader(stream)}
    with (HERE/'single-volatility-multipliers.csv').open(encoding='utf8',newline='') as stream:
        decisions=list(csv.DictReader(stream))
    assert len(candidates)==2*len(decisions) and len(decisions)==753
    audit=[]
    groups=defaultdict(Counter)
    for saved in decisions:
        ticker,at=saved['ticker'],saved['origin']
        current={m:candidates[ticker,at,m] for m in MODELS}
        for model,row in current.items():
            if row['fit']:
                targets=row['fitTargets'].split('|')
                assert len(set(targets))==7 and max(targets)<=at
            if row['qualified']=='True':
                for symbol in (ticker,'ALL'):
                    counts=groups[symbol,model,row['vote']]
                    counts['calls']+=1
                    counts['correct']+=row['vote']==row['actual']
                    counts['benchmarkCorrect']+=row['benchmark']==row['actual']
        factors={m:model_factor(r) for m,r in current.items()}
        selected=saved['selectedModel']
        garch,gjr=factors.values()
        same_targets=current[MODELS[0]]['fitTargets']==current[MODELS[1]]['fitTargets']
        if not same_targets:
            # The independent combination requires the same seven resolved origins.
            garch=gjr=1.
        audit.append(dict(ticker=ticker,origin=at,session=saved['session'],selectedModel=selected,
                          commonFitnessTargets=same_targets,
                          garchVote=current[MODELS[0]]['vote'],garchFit=current[MODELS[0]]['fit'],
                          gjrVote=current[MODELS[1]]['vote'],gjrFit=current[MODELS[1]]['fit'],
                          garchMultiplier=garch,gjrMultiplier=gjr,
                          oneModelMultiplier=factors.get(selected,1.) if same_targets else 1.,
                          jointMultiplier=max(.5,min(2.,garch*gjr))))
    write_csv('consolidated-volatility-origins.csv',audit)
    write_csv('consolidated-volatility-skill.csv',[
        dict(ticker=ticker,model=model,vote=vote,**counts) for (ticker,model,vote),counts in sorted(groups.items())])
    print(len(audit),'independent volatility decisions',flush=True)


if __name__=='__main__':
    main()
