# Entity: Trading
# Relationship: Compares equal opening-source votes and equal confirmation-family votes at identical market-only decision prices.
from collections import Counter, defaultdict

from run_unified_opening import archived_signals, make_market_sessions, score
from study_inputs import SPLIT, inputs, iso, sign, write_csv
from unified_opening import Direction, POLICIES, decision_stream

PRIMARY='Opening continuation 30m occupancy'
FAMILIES={
    'opening bias':('Brusco Opening Bias',),
    'range break':('Pderer ORB','Stocks in Play','Existing CountTrader'),
    'persistence':('Ascendro Break and Retest','VWAP Reclaim','VWAP Trend'),
    'larger range':('Saarva ORB','Bateman ORB','Noise Area Momentum'),
    'opening context':('Gap Continuation','Gap Fade','Opening Gap Reversal','Opening Session Momentum'),
}


def main():
    _,markets=inputs()
    archived=archived_signals()
    selected=[p for p in POLICIES if p.name==PRIMARY]
    result=[]; groups=defaultdict(Counter)
    for ticker,session,_,market in make_market_sessions(markets,archived):
        confirmed,states,_=decision_stream(market,selected)
        decision=confirmed.get(PRIMARY)
        if decision is None:
            continue
        votes=next(r['votes'] for r in states if r['state']=='OPENING_VOTES')
        family={key:sign(sum(votes[s] for s in members)) for key,members in FAMILIES.items()}
        fair={
            'original independent market direction':decision.side,
            'equal vote per original source':sign(sum(votes.values())),
            'equal vote per confirmation family':sign(sum(family.values())),
            'equal family votes without context':sign(sum(v for k,v in family.items() if k!='opening context')),
        }
        result.append(dict(ticker=ticker,session=session,decision=iso(decision.time),price=decision.price,
                           **votes,**family,**fair))
        for method,side in fair.items():
            for cohort in (ticker,'ALL',f"ALL {'Jul-Nov' if session>=SPLIT else 'Dec-Jun'}"):
                totals=groups[cohort,method,'coverage']; totals['matched']+=1;totals['picked']+=bool(side)
                if not side:
                    continue
                direction=Direction(decision.time,side,decision.price,decision.reference,())
                for item in score(market,direction):
                    row=groups[cohort,method,item['target']]
                    row.update(matched=1,correct=int(item['correct']),netBps=item['netBps'],long=int(side>0),short=int(side<0))
    write_csv('unified-opening-equal-votes.csv',result)
    write_csv('unified-opening-equal-vote-summary.csv',(dict(ticker=t,method=m,target=h,**n,
        accuracy=n['correct']/n['matched'] if h!='coverage' else None,
        meanNetBps=n['netBps']/n['matched'] if h!='coverage' else None) for (t,m,h),n in sorted(groups.items())))
    print('Common market-only timestamps:',len(result),flush=True)


if __name__=='__main__':
    main()
