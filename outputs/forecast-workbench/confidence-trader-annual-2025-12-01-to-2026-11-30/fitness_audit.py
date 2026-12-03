# Entity: Trading
# Relationship: Compares frozen model-specific fitness estimates on matched November outcomes and traces seasonal grades to archived forecasts.

from collections import Counter, defaultdict
from math import fsum
from statistics import mean, median
from sys import argv

from annual_ablation import ROOT, SCOPE, load, save
from research_evidence import MarketEvidence, weighted_groups, iso

METHODS=('R30','T1','T2','T3','T4','T5','T6')
START='2026-11-02'
END='2026-11-30'
FREEZE='2026-10-30T20:00:00+00:00'


def calculate(ticker):
    market=MarketEvidence(ticker)
    records=[]; summary=defaultdict(list); paired=defaultdict(list)
    for model_lead,labels in market.source['grades'].items():
        model,lead=model_lead.split('@')
        for resolved,correct,issued in labels:
            target=market.date_lookup[issued]
            if not START<=target<=END or resolved[:10]>END: continue
            predictions={}
            for method in METHODS:
                for weighting in ('decay','equal'):
                    effective=min(issued,FREEZE)
                    groups=market.sample(model,lead,issued,method,FREEZE)
                    weighted=weighted_groups(groups,15 if weighting=='decay' else None)
                    p=market.fit(model,lead,issued,method,weighting,FREEZE)
                    if p is not None:
                        assert len(weighted)>=2 and all(r[0]<=effective for r,_ in weighted)
                        assert abs(p-fsum(w*r[1] for r,w in weighted))<1e-11
                    method_id=method+'-'+weighting
                    predictions[method_id]=p
                    row=dict(ticker=ticker,model=model,lead=lead,cutoff=issued,resolvedAt=resolved,correct=bool(correct),
                             method=method_id,fitness=p,trainingSample=sum(len(g) for g in groups),strata=[len(g) for g in groups])
                    records.append(row)
                    if p is not None: summary[model,lead,method_id].append((p,int(correct)))
            base=predictions['R30-decay']
            if base is not None:
                for method_id,p in predictions.items():
                    if p is not None:
                        paired[model,lead,method_id].append((p-int(correct))**2-(base-int(correct))**2)
    metrics=[]
    for (model,lead,method_id),rows in sorted(summary.items()):
        p=mean(r[0] for r in rows); acc=mean(r[1] for r in rows)
        bins=[]
        for i in range(4):
            subset=[r for r in rows if min(3,int(4*r[0]))==i]
            if subset: bins.append(dict(low=i/4,high=(i+1)/4,n=len(subset),predicted=mean(r[0] for r in subset),accuracy=mean(r[1] for r in subset)))
        comparison=paired[model,lead,method_id]
        metrics.append(dict(ticker=ticker,model=model,lead=lead,method=method_id,n=len(rows),fitness=p,accuracy=acc,
            calibrationGap=p-acc,brier=mean((f-y)**2 for f,y in rows),pairedN=len(comparison),
            pairedBrierDifference=mean(comparison) if comparison else None,bins=bins))
    return records,metrics


def main():
    metrics=[]
    for ticker in SCOPE['symbols']:
        rows,result=calculate(ticker)
        save(ROOT/'calibration'/f'{ticker}-november-fitness.json.gz',dict(ticker=ticker,freeze=FREEZE,
             first=START,last=END,observations=rows,metrics=result))
        metrics.extend(result)
    comparison=[]
    for method in sorted({r['method'] for r in metrics}):
        by_model=defaultdict(list)
        for row in metrics:
            if row['method']==method and row['pairedN']:
                by_model[row['ticker'],row['model']].append(row['pairedBrierDifference'])
        if by_model:
            diffs=[mean(v) for v in by_model.values()]
            comparison.append(dict(method=method,pairedTickerModels=len(diffs),meanPairedBrierDifference=mean(diffs),
                                   medianPairedBrierDifference=median(diffs),improved=sum(v<0 for v in diffs)))
    save(ROOT/'calibration'/'fitness-review.json',dict(freeze=FREEZE,first=START,last=END,methods=METHODS,
        comparison=comparison,metrics=metrics,reference='R30-decay',measure='Brier error of predicted correctness. Lower is better. Matched observations within each model and lead; means weight ticker-models equally.',
        sameDate='T6 pools the previous month with any resolved outcome dated exactly one calendar year before the target exchange session. Holidays yield no extra observation. No fixed mass is assigned to a single day.',
        caveat='A single previously examined November is internal diagnostic evidence. Model correctness and economic performance are different targets.'))
    print('Fitness comparison saved for',len(metrics),'model/lead/method groups',flush=True)


def seasonal_provenance(market):
    from annual_forecasts import ARCHIVED, COMPONENTS, compatible, forecast_recipe, lines, procedure
    from app.python_models.trading_trade_qualification import count_outcomes, qualification_plan

    ticker = market.ticker
    bars = procedure.DATA[ticker]
    positions = {iso(bar['availableAfter']): i for i, bar in enumerate(bars[:-1])}
    eligibility = qualification_plan('Verify seasonal fitness', 'long', '1Day', symbol=ticker, model_ids=SCOPE['models'])
    grades = defaultdict(set)
    retained = Counter()
    for model, option in eligibility['models'].items():
        use, = option['uses']
        criterion = option['criteria'][use]
        recipe = forecast_recipe(COMPONENTS[model], '1Day')
        for row in lines(ARCHIVED/'forecasts'/f'{ticker}-{model}.jsonl'):
            issued = iso(row['studyIssue'])
            i = positions.get(issued)
            if i is None or not '2025-10-20' <= issued[:10] < '2025-12-01':
                continue
            if not compatible(row, ticker, model, i, recipe):
                continue
            if identity := market.source['identities'].get(model):
                resolved_model = row['native']['detail'].get('resolvedModel')
                if resolved_model and identity != resolved_model:
                    continue
            if bars[i+1]['session'].startswith('2025-11'):
                retained[model] += 1
            horizon = criterion.get('countPathHorizon', 1)
            for outcome in count_outcomes(row, criterion, use, bars[i+1:i+1+horizon]):
                score = outcome['measurement']
                resolved = iso(score['through'])
                if resolved.startswith('2025-11'):
                    grades[f"{model}@{score.get('lead', 1)}"].add((resolved, score['prediction']==score['actual'], issued))

    risk = ARCHIVED/f'{ticker}-volatility-count-active-ledger.json'
    if risk.is_file():
        for cutoff, record in load(risk)['rows'].items():
            issued = iso(cutoff)
            i = positions.get(issued)
            if i is None or not bars[i+1]['session'].startswith('2025-11'):
                continue
            resolved = iso(bars[i+1]['availableAfter'])
            for model in SCOPE['volatilityModels']:
                row = record['models'].get(model, {})
                if row.get('status')!='complete' or iso(row['plannedResolution'])!=resolved:
                    continue
                retained[model] += 1
                if row.get('realizedVote') is not None:
                    grades[model+'@change'].add((resolved, row['forecastVote']==row['realizedVote'], issued))

    return grades, dict(archive=ARCHIVED.name, compatibleNextCandleForecasts=dict(retained),
                       reconstructedGrades={k:len(v) for k,v in sorted(grades.items())})


def prediction(weighted):
    if len(weighted)<2:
        return None
    assert abs(fsum(w for _,w in weighted)-1.)<1e-12
    latest = max(weighted,key=lambda item:item[0][0])[1]
    return dict(p=fsum(r[1]*w for r,w in weighted),n=len(weighted),latest=latest,
                support=1/fsum(w*w for _,w in weighted))


def matched_report(records, methods):
    matched = [row for row in records if all(row['methods'].get(m) is not None for m in methods)]
    summary = {}
    for method in methods:
        errors = defaultdict(list)
        reliability = defaultdict(list)
        for row in matched:
            estimate = row['methods'][method]
            p, y = estimate['p'], row['correct']
            errors[row['ticker'],row['model']].append((p-y)**2)
            reliability[min(3,int(4*p))].append((p,y))
        estimates = [r['methods'][method] for r in matched]
        summary[method]=dict(available=sum(r['methods'].get(method) is not None for r in records),
            brier=mean(e for values in errors.values() for e in values) if errors else None,
            macroBrier=mean(mean(v) for v in errors.values()) if errors else None,
            medianSamples=median(e['n'] for e in estimates) if estimates else None,
            medianEffectiveSupport=median(e.get('support',0) for e in estimates) if estimates else None,
            medianLatestShare=median(e.get('latest',0) for e in estimates) if estimates else None,
            reliability=[dict(lower=i/4,upper=(i+1)/4,n=len(v),meanForecast=mean(p for p,_ in v),correctRate=mean(y for _,y in v))
                         for i,v in sorted(reliability.items())])
    return dict(eligible=len(records),matched=len(matched),
                tickerModels=len({(r['ticker'],r['model']) for r in matched}),
                matchedByTicker=dict(Counter(r['ticker'] for r in matched)),methods=summary)


def verify():
    from annual_forecasts import procedure

    procedure.load_market()
    records = defaultdict(list)
    evidence = {}
    core = ('constant-0.5','prior-correctness','R30-decay','R30-equal')
    calendar = tuple(f'{method}-{weighting}' for method in METHODS[1:] for weighting in ('decay','equal'))
    shares = (.25,.5,.75)
    for ticker in SCOPE['symbols']:
        if not (ROOT/'research-evidence'/f'{ticker}.json.gz').is_file():
            raise ValueError('The saved fitness evidence is required.')
        market = MarketEvidence(ticker)
        archive, evidence[ticker] = seasonal_provenance(market)
        for model_lead, labels in market.source['grades'].items():
            model, lead = model_lead.split('@')
            if lead=='level':
                continue
            cohort = 'volatilityChange' if lead=='change' else 'directionalNextCandle' if lead=='1' else 'kronosLaterLeads'
            for resolved, correct, issued in labels:
                if not START<=market.date_lookup[issued]<=END or resolved[:10]>END:
                    continue
                at = min(issued, FREEZE)
                past = [row for row in labels if row[0]<=at and row[2]<issued]
                methods = {'constant-0.5':dict(p=.5,n=0),
                           'prior-correctness':prediction(weighted_groups([past],None))}
                for method in METHODS:
                    groups = market.sample(model,lead,issued,method,FREEZE)
                    assert all(row[0]<=at and row[2]<issued for group in groups for row in group)
                    for weighting in ('decay','equal'):
                        methods[f'{method}-{weighting}'] = prediction(weighted_groups(groups,15 if weighting=='decay' else None))
                seasonal = market.sample(model,lead,issued,'T2',FREEZE)
                recent = market.sample(model,lead,issued,'T1',FREEZE)
                if not all(tuple(row) in archive[model_lead] for group in seasonal for row in group):
                    raise ValueError(f'Unverified November 2025 forecast evidence for {ticker} {model_lead}')
                for share in shares:
                    methods[f'recent-share-{share:g}'] = (prediction([
                        *((r,w*share) for r,w in weighted_groups(recent,15)),
                        *((r,w*(1-share)) for r,w in weighted_groups(seasonal,15)),
                    ]) if recent and seasonal else None)
                records[cohort].append(dict(ticker=ticker,model=model,correct=correct,methods=methods))
    report = dict(version=2, first=START,last=END,trainingThrough=FREEZE,seasonalEvidence=evidence,
        measure='Binary Brier loss on matched resolved outcomes. Smaller is better. Macro equally weights ticker-model pairs.',
        weights='Half-life is 15 resolved observations within each group. The latest result receives its ordinary normalized weight. T2 uses 0% recent evidence and T1 uses 100%.',
        interpretation='Archived forecasts were historical replays. November outcomes are used for internal diagnostic comparisons.',
        cohorts={name:dict(rolling=matched_report(rows,core),
                           seasonal=matched_report(rows,(*core,*calendar,*(f'recent-share-{s:g}' for s in shares))))
                 for name,rows in records.items()})
    save(ROOT/'calibration'/'november-fitness-verification.json', report)
    print('Verified matched November diagnostics:',{k:{v:p[v]['matched'] for v in ('rolling','seasonal')}
          for k,p in report['cohorts'].items()},flush=True)


if __name__=='__main__':
    verify() if '--verify' in argv else main()
