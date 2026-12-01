# Entity: Trading
# Relationship: Compares frozen model-specific fitness estimates with resolved November forecasts on common targets.

from collections import defaultdict
from math import fsum
from statistics import mean, median
from pathlib import Path

from annual_ablation import ROOT, SCOPE, save
from research_evidence import MarketEvidence, history_groups, weighted_groups, iso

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


if __name__=='__main__': main()
