# Entity: Trading
# Relationship: Compares the original rolling pyramid threshold with all economic opportunities resolved so far in the annual study.

import csv
import json
import math
from pathlib import Path

import annual_replay as annual
from annual_ablation import load, save

ROOT = Path(__file__).resolve().parent
MODES = {k: annual.MODES[k] for k in ('adaptive_adds','adaptive_adds_exits',
                                      'adaptive_volatility_adds','adaptive_volatility_adds_exits')}


def decision(rows, settings, cutoff):
    return annual.action_thresholds({'pyramid':settings},{'pyramid':rows},cutoff)['pyramid']


def allowed(count, result):
    return count is not None and count>0 and result['value'] is not None and count>=result['value']


def market(ticker, scope):
    path=ROOT/f'{ticker}-251-session-results.json'
    report=json.loads(path.read_bytes())
    assert report['kronosConfiguration']=='K2'
    counts={annual.timestamp(k):{field:value[field] for field in
            ('directionalCount','investmentCount','participating','countProjection')} for k,value in report['counts'].items()}
    training=report['thresholdTraining']
    arms={key:{mode:annual.summary(key.split('/')[0],mode,row) for mode,row in group.items() if mode in MODES}
          for key,group in report['bots'].items()}
    terminals=report['finalAdaptiveThresholds']
    del report
    original=annual.baseline.read(f'{ticker}-baseline.json')['bots']
    raw_risk=annual.baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows']
    risk={annual.timestamp(k):{'normalized':row['volatilityCount']} for k,row in raw_risk.items()}
    reference_settings=dict(scope['thresholds']['pyramid'],mode='adaptive')
    end=annual.replay.data[ticker]['rows'][-1]['availableAfter']
    evidence=[]
    for bot in scope['botRoster']:
        key=bot+'/long'
        rows=training[key]['base']['pyramid']
        expanded=dict(reference_settings,historyLength=max(1,len(rows)))
        equal=dict(expanded,halfLife=None)
        # Keep the exact original source of opportunities and its as-of maturity rule.
        # An older eligible observation does not exist before its economic outcome resolves.
        reference=decision(rows,reference_settings,end)
        assert reference['value']==terminals[key]['pyramid']['value']
        candidate=decision(rows,expanded,end)
        changed=[]; numerical=0; snapshots={}
        maturities=sorted({annual.timestamp(row['resolvedAt']) for row in rows if row.get('resolvedAt')})
        for at,group in sorted(counts.items()):
            bucket=sum(m<=at for m in maturities)
            if bucket not in snapshots:
                snapshots[bucket]=(decision(rows,reference_settings,at.isoformat()),decision(rows,expanded,at.isoformat()))
            before,after=snapshots[bucket]
            numerical+=before['value']!=after['value']
            count=group['directionalCount']
            assert count==group['investmentCount']
            if allowed(count,before)!=allowed(count,after):
                changed.append(dict(cutoff=at.isoformat(),count=count,reference=before['value'],expanded=after['value']))
        record=dict(ticker=ticker,bot=bot,cutoff=end,rolling30=reference,expanding=candidate,
                    expandingEqualWeightAtYearEnd=decision(rows,equal,end),
                    distinctResolvedPositions=len({row['episode'] for row in rows if row.get('resolvedAt') and annual.timestamp(row['resolvedAt'])<=annual.timestamp(end)}),
                    datesWithDifferentThreshold=numerical,changedAuthorizations=changed)
        if changed:
            receipt=ROOT/'pyramid-history'/f'{ticker}-{bot}.json.gz'
            if receipt.exists():
                previous=load(receipt)
                assert previous['changedAuthorizations']==changed and set(previous['arms'])==set(MODES)
                new=previous['arms']
            else:
                run_scope=dict(scope,thresholds=dict(scope['thresholds'],pyramid=expanded))
                annual.prepare_ticker(ticker,run_scope,counts,risk)
                _,new=annual.compare_bot(bot,original[key]['base'],set(),{'base':training[key]['base']},MODES)
                save(receipt,dict(bot=bot,ticker=ticker,arms=new,changedAuthorizations=changed))
            record.update(source=str(receipt.relative_to(ROOT)),evaluation='simulated',modes={m:annual.summary(bot,m,a) for m,a in new.items()})
        else:
            # Same authorization at EVERY decision cutoff gives identical actions by induction from the same opening state.
            record.update(source=path.name,evaluation='identical_authorizations',modes=arms[key])
        record['referencePnl']={m:r['netPnl'] for m,r in arms[key].items()}
        evidence.append(record)
    return evidence


def main():
    scope=annual.baseline.read('scope.json'); results=[]
    for ticker in scope['symbols']:
        path=ROOT/'pyramid-history'/f'{ticker}-comparison.json'
        if path.is_file(): rows=json.loads(path.read_bytes())
        else:
            rows=market(ticker,scope)
            save(path,rows)
        results.extend(rows)
        print(ticker,len(rows),'accounts;',sum(bool(r['changedAuthorizations']) for r in rows),'changed authorization histories',flush=True)
    assert len(results)==120
    totals={}
    for m in MODES:
        ref=math.fsum(r['referencePnl'][m] for r in results)
        new=math.fsum(r['modes'][m]['netPnl'] for r in results)
        totals[m]=dict(rolling30Pnl=ref,expandingPnl=new,difference=new-ref,
                       pyramidFills=sum(r['modes'][m]['pyramidFills'] for r in results))
    save(ROOT/'pyramid-history'/'comparison-summary.json',dict(accounts=120,totals=totals,
         changedAccounts=sum(bool(r['changedAuthorizations']) for r in results),
         calibratedAtEnd=sum(r['expanding']['value'] is not None for r in results),
         definition='Original entries and economic scorer. Compare the last 30 resolved opportunities with all resolved opportunities since the study began, using the identical 15-outcome half-life. A full preceding year is only available at the final close. Equal weighting is an additional end-date threshold diagnostic.'))
    with (ROOT/'pyramid-history'/'account-comparison.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream); writer.writerow(['Ticker','Strategy','Mode','Resolved economic opportunities','Distinct resolved positions','Rolling 30 threshold at end',
             'Expanding threshold at end','Expanding equal-weight threshold at end','Cutoffs with different permissions','Rolling 30 net P&L','Expanding net P&L','Difference','Evidence'])
        for r in results:
            for m,v in r['modes'].items():
                ref=r['referencePnl'][m]
                writer.writerow([r['ticker'],r['bot'],m,r['expanding']['decisionSteps'],r['distinctResolvedPositions'],r['rolling30']['value'],r['expanding']['value'],
                                 r['expandingEqualWeightAtYearEnd']['value'],len(r['changedAuthorizations']),ref,v['netPnl'],v['netPnl']-ref,r['source']])
    print(json.dumps(totals),flush=True)


if __name__=='__main__':
    import argparse
    import psutil
    parser=argparse.ArgumentParser()
    parser.add_argument('--resume-after',type=int)
    args=parser.parse_args()
    if args.resume_after:
        try:
            predecessor=psutil.Process(args.resume_after)
            if any(Path(arg).name==Path(__file__).name for arg in predecessor.cmdline()):
                predecessor.wait()
        except psutil.NoSuchProcess:
            pass
    if not (ROOT/'pyramid-history'/'account-comparison.csv').is_file(): main()
