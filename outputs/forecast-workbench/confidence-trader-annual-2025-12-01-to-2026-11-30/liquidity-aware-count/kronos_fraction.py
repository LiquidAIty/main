# Entity: Trading
# Relationship: Verifies agreement-gated equal fractions of the saved later Kronos votes against the unchanged immediate Count.

from collections import Counter
import argparse
import csv
import json
from math import fsum, isclose
import sys

from dynamic_zones import ANNUAL, HERE, MARKETS, write_csv

STANDARD=ANNUAL/'standardized-kronos-count'
sys.path.insert(0,str(STANDARD))
from prepare import DirectionalFitness, KRONOS, replay, sign
from fitness import WINDOW


def calculate(ticker,bundle):
    expected=bundle['profiles'][ticker]['count']['7-A']
    roster=bundle['retainedDirectional']
    evidence=replay.read(ANNUAL/'research-evidence'/f'{ticker}.json.gz')
    physics=DirectionalFitness(evidence,roster,bundle['sessions'][0],bundle['policy'])
    for at in sorted(expected):
        weights=physics.observe(at)
        event=evidence['events'][at]['votes']
        raw={model:event.get(model,{}).get('1') for model in roster}
        immediate=fsum(vote*(weights[model] or 0.) for model,vote in raw.items() if vote is not None)
        other=fsum(vote*(weights[model] or 0.) for model,vote in raw.items() if model!=KRONOS and vote is not None)
        assert isclose(immediate,expected[at]['d'],rel_tol=0.,abs_tol=1e-12)
        first=raw[KRONOS]
        fit=weights[KRONOS]
        later={int(lead):vote for lead,vote in event.get(KRONOS,{}).items() if 2<=int(lead)<=WINDOW}
        agrees=first in (-1,1) and first==sign(other)
        extra=fsum(vote*(fit or 0.)/WINDOW for vote in later.values()) if agrees else 0.
        assert abs(extra)<=(len(later)*(fit or 0.)/WINDOW)+1e-12
        yield dict(ticker=ticker,origin=at,session=evidence['targets'][at],horizon=WINDOW,
                   immediateCount=immediate,otherModelsCount=other,kronosVote=first,kronosFit=fit,
                   firstVoteWeight=(first or 0.)*(fit or 0.),agrees=agrees,validLater=len(later),
                   laterVotes=json.dumps(later,sort_keys=True),laterContribution=extra,
                   preVolatilitySizingCount=immediate+extra,
                   immediateAuthorizesLong=immediate>0,immediateAuthorizesShort=immediate<0)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--compare',action='store_true')
    args=parser.parse_args()
    if args.compare:
        compare()
        return
    assert WINDOW==7
    bundle=replay.read(STANDARD/'validated-inputs.json.gz')
    assert len(bundle['retainedDirectional'])==16 and bundle['retainedDirectional'].count(KRONOS)==1
    rows=[row for ticker in MARKETS for row in calculate(ticker,bundle)]
    assert len(rows)==753
    with (HERE/'single-volatility-multipliers.csv').open(encoding='utf8',newline='') as stream:
        multipliers={(r['ticker'],r['origin']):float(r['multiplier']) for r in csv.DictReader(stream)}
    assert len(multipliers)==753
    for row in rows:
        factor=multipliers[row['ticker'],row['origin']]
        row.update(qualifiedVolatilityMultiplier=factor,
                   finalSizingCount=row['preVolatilitySizingCount']*factor)
    write_csv('kronos-equal-fraction-origins.csv',rows)
    summary=[]
    for ticker in MARKETS:
        count=Counter()
        selected=[r for r in rows if r['ticker']==ticker]
        for row in selected:
            immediate,extra=row['immediateCount'],row['laterContribution']
            count['origins']+=1
            count['agreement']+=row['agrees']
            count['sizingChanged']+=abs(extra)>1e-12
            count['longSizingLarger']+=immediate>0 and extra>1e-12
            count['longSizingSmaller']+=immediate>0 and extra<-1e-12
            count['longTargetAtMostZero']+=immediate>0 and immediate+extra<=0.
        summary.append(dict(ticker=ticker,maxAbsoluteContribution=max(abs(r['laterContribution']) for r in selected),**count))
    write_csv('kronos-equal-fraction-summary.csv',summary)
    print('753 decisions preserve immediate Count and its direction',flush=True)


def compare():
    import run
    from dynamic_policy import KRONOS_FRACTION

    finalists=replay.read(ANNUAL/'volatility-sensitivity'/'raw-pyramid-followup'/'final-count-study'/
                          '27f1becd5432dc82429729ca'/'manifest.json')['contract']['cases']
    keys={(r['ticker'],r['bot']) for r in finalists}
    assert len(keys)==5
    run.configure((KRONOS_FRACTION,))
    rows=[]
    for index,case in enumerate(replay.WORKER_INPUTS['cases']):
        ticker,bot=case['ticker'],case['bot']
        if (ticker,bot) not in keys:
            continue
        prior=replay.read(run.series(case,run.BASE))
        path=run.series(case,KRONOS_FRACTION)
        if path.is_file():
            current=replay.read(path)
        else:
            current,=replay.account_batch(index,[KRONOS_FRACTION])
        original_wins={(p['open']['session'],p['open']['side']) for p in case['positions'] if p['pnl']>0}
        def losses(saved):
            return sum(p['pnl']<0 and (p['open']['session'],p['open']['side']) in original_wins for p in saved['positions'])
        base,new=prior['metrics'],current['metrics']
        rows.append(dict(ticker=ticker,bot=bot,source=case['source'],
                         controlReceipt=prior['id'],newReceipt=current['id'],volatilityControl='existing binary doubler',
                         originalProfit=case['pnl'],immediateProfit=base['pnl'],extendedProfit=new['pnl'],
                         incrementalChange=new['pnl']-base['pnl'],
                         immediatePeak=base['peak_commitment'],extendedPeak=new['peak_commitment'],
                         immediateDrawdown=base['dollar_drawdown'],extendedDrawdown=new['dollar_drawdown'],
                         immediateEfficiency=base['peak_efficiency'],extendedEfficiency=new['peak_efficiency'],
                         originalWinners=len(original_wins),baselineFlips=losses(prior),extendedFlips=losses(current)))
        assert all(r.get('zonePermissions',{}).get('sizingDelta') is not None for r in current['permissionDecisions'])
        print(ticker,bot,round(rows[-1]['incrementalChange'],2),flush=True)
    assert len(rows)==5
    write_csv('kronos-equal-fraction-matched-accounts.csv',rows)


if __name__=='__main__':
    main()
