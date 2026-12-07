# Entity: Trading
# Relationship: Compares original trades and Count harvests on matched execution, principal, losses, and realized payoff.

import argparse
from collections import defaultdict
from datetime import date
from math import fsum, isclose
from statistics import median

from dynamic_policy import FULL_HARVEST, INTEGRATED
from run import ANNUAL, BASE, INPUTS, MARKETS, count_lots, replay, series, write_csv

CUT='2026-06-01'
FORECAST='consolidated-harvest-forecast'
HARVESTS=('harvest-negative','consolidated-harvest-observed',FORECAST,'consolidated-harvest-or')


def key(trade):
    return trade['open']['session'],trade['open']['side']


def trades(saved):
    result={key(t):(t,True) for t in saved['positions']}
    if saved['openPosition']:
        t=saved['openPosition']
        assert key(t) not in result
        result[key(t)]=t,False
    return result


def marked(trade,prices,index,ending):
    start=index[trade['open']['session']]
    stop=index[ending]
    if stop<start:
        return []
    opening=[trade['open'],*trade['adds']]
    ids={r['id'] for r in opening}
    by_day=defaultdict(list)
    for fill in sorted([*opening,*trade['closes']],key=lambda r:r['id']):
        by_day[fill['session']].append(fill)
    sign=1 if trade['open']['side']=='buy' else -1
    cash=units=0.
    marks=[]
    for row in prices[start:stop+1]:
        for fill in by_day[row['session']]:
            changed=fill['quantity'] if fill['id'] in ids else -fill['quantity']
            units+=changed
            cash-=sign*changed*fill['price']+fill['tradeCost']
        marks.append(cash+sign*units*row['close'])
    return marks


def measures(pair,prices,index,last,count_ids,reductions):
    t,closed=pair
    ending=t['closes'][-1]['session'] if closed else last
    marks=marked(t,prices,index,ending)
    if closed:
        assert isclose(marks[-1],t['pnl'],rel_tol=0.,abs_tol=.02)
    capital,timeline={},[]
    lots=count_lots(t,count_ids,prices[index[last]]['close'],reductions,capital,last,timeline)
    pnl=t['pnl'] if closed else marks[-1]
    high=drawdown=0.
    for mark in marks:
        high=max(high,mark)
        drawdown=max(drawdown,high-mark)
    own=fsum(r['pnl'] for r in lots)
    harvested=[fill for order in {r['orderId'] for r in t['closes']} for fill in reductions.get(order,())]
    result=dict(outcome=('open' if not closed else 'win' if pnl>0 else 'loss' if pnl<0 else 'flat'),
                pnl=pnl,nativePortionPnl=pnl-own,countPnl=own,
                countRealized=fsum(r['realized'] for r in lots),
                countUnrealized=own-fsum(r['realized'] for r in lots),
                countFees=fsum(r['fees'] for r in lots),
                harvestFills=len(harvested),harvestNet=fsum(r['incrementalNet'] for r in harvested),
                peakOutlay=max(r['native']+r['count'] for r in timeline),peakCountOutlay=capital['peak'],
                worstMarkedLoss=max(0.,-min(marks)),maxTradeDrawdown=drawdown,exit=ending)
    return result, list(harvest_cycles(timeline,t['open']['side'],prices[index[last]]['close'],last,reductions))


def harvest_cycles(timeline,side,final_close,last,reductions):
    active=None
    totals=0.
    sign=1 if side=='buy' else -1
    for fill in timeline:
        if active is None:
            if fill['countQuantity']<=1e-8:
                continue
            active=dict(cycleStart=fill['time'],openingOrder=fill['order'],peakCountOutlay=0.,
                        releasedBasis=0.,cashFlow=0.,harvestFills=0)
        active['peakCountOutlay']=max(active['peakCountOutlay'],fill['count'])
        active['releasedBasis']+=fill['releasedBasis']
        active['cashFlow']+=fill['countCashFlow']
        active['harvestFills']+=fill['order'] in reductions
        if fill['countQuantity']<=1e-8:
            totals+=active['cashFlow']
            if fill['order'] in reductions:
                reason='Count harvest' if active['cashFlow']>=0 else 'Count capital release at a loss'
            else:
                reason='Native exit'
            yield dict(**active,cycleEnd=fill['time'],settledBy=reason,
                       countPnl=active['cashFlow'],settled=True,cumulativeSettledPnlWithinTrade=totals,
                       heldCalendarDays=(date.fromisoformat(fill['time'])-date.fromisoformat(active['cycleStart'])).days)
            active=None
    if active is not None:
        mark=active['cashFlow']+sign*timeline[-1]['countQuantity']*final_close
        yield dict(**active,cycleEnd=last,settledBy='Open at study end',countPnl=mark,settled=False,
                   cumulativeSettledPnlWithinTrade=totals,
                   heldCalendarDays=(date.fromisoformat(last)-date.fromisoformat(active['cycleStart'])).days)


def dataset(bundle,gld_only,case_keys=(),*,integrated=False):
    markets={t:replay.read(ANNUAL/'market'/f'{t}-daily.json')['rows'] for t in MARKETS}
    indexes={t:{r['session']:i for i,r in enumerate(rows)} for t,rows in markets.items()}
    previous={t:max(r['session'] for r in rows if r['session']<CUT) for t,rows in markets.items()}
    pairs,cycles=[],[]
    coverage=defaultdict(set)
    for case in bundle['cases']:
        if not replay.eligible(case):
            continue
        ticker,bot=case['ticker'],case['bot']
        if case_keys and f'{ticker}/{bot}' not in case_keys:
            continue
        if gld_only and ticker!='GLD':
            continue
        originals=trades(case)
        prices,index=markets[ticker],indexes[ticker]
        last=bundle['sessions'][-1]
        as_of=previous[ticker]
        selection_pnl=fsum(marked(t,prices,index,min(t['closes'][-1]['session'],as_of) if closed else as_of)[-1]
                           for t,closed in originals.values() if t['open']['session']<=as_of)
        warning_sample=not gld_only and any(t[1] and t[0]['pnl']>0 for t in originals.values())
        study=('Integrated structural zones' if integrated else 'Full Count harvest pilot' if case_keys
               else 'GLD full forecast' if gld_only else 'Warning cohort')
        if not (integrated or case_keys or gld_only or warning_sample):
            continue
        coverage[study,ticker].add(bot)
        arms=((BASE,INTEGRATED) if integrated else (BASE,FORECAST,FULL_HARVEST) if case_keys
              else (BASE,FORECAST) if gld_only else (BASE,*HARVESTS))
        if not case['fills']:
            continue
        own=None
        for arm in ('original',*arms):
            saved=case if arm=='original' else replay.read(series(case,arm))
            current=trades(saved)
            count_ids=set(saved.get('countAddOrderIds',()))
            reductions=defaultdict(list)
            for fill in saved.get('reductions',()):
                reductions[fill['orderId']].append(fill)
            measured={k:measures(v,prices,index,last,count_ids,reductions) for k,v in current.items()}
            if arm=='original':
                own={k:result for k,(result,_) in measured.items()}
            for k in sorted(own.keys()|current.keys()):
                base=own.get(k,{})
                result,completed=measured.get(k,({},[]))
                row=dict(study=study,ticker=ticker,bot=bot,arm=arm,entry=k[0],side=k[1],
                         receipt=saved.get('id',case['source']),selectionPnl=selection_pnl,
                         profitableBeforeCut=selection_pnl>0 and k[0]>=CUT,
                         originalOutcome=base.get('outcome','additional entry'),
                         match='matched' if k in own and k in current else 'missing' if k in own else 'additional',
                         originalPnl=base.get('pnl'),actualOutcome=result.get('outcome','missing'))
                row.update({field:result.get(field) for field in
                    ('pnl','nativePortionPnl','countPnl','countRealized','countUnrealized','countFees','harvestFills',
                     'harvestNet','peakOutlay','peakCountOutlay','worstMarkedLoss','maxTradeDrawdown','exit')})
                pairs.append(row)
                cycles.extend(dict(study=study,ticker=ticker,bot=bot,arm=arm,originalEntry=k[0],
                                   side=k[1],receipt=row['receipt'],profitableBeforeCut=row['profitableBeforeCut'],
                                   **event) for event in completed)
    expected=(len(set(case_keys)) if case_keys else 100 if gld_only else
              sum(replay.eligible(case) for case in bundle['cases']) if integrated else 243)
    assert sum(map(len,coverage.values()))==expected
    return pairs,coverage,cycles


def summarize(rows):
    groups=defaultdict(list)
    for r in rows:
        scopes=('All histories','Profitable before June') if r['profitableBeforeCut'] else ('All histories',)
        cohorts=('All entries',r['originalOutcome'])
        if r['match']=='matched':
            cohorts+=('Matched entries',)
        for scope in scopes:
            for cohort in cohorts:
                groups[r['study'],r['ticker'],scope,r['arm'],cohort].append(r)
    for (study,ticker,scope,arm,cohort),group in groups.items():
        closed=[r for r in group if r['actualOutcome'] in ('win','flat','loss')]
        observed=[r for r in group if r['pnl'] is not None]
        wins=[r['pnl'] for r in closed if r['pnl']>0]
        losses=[-r['pnl'] for r in closed if r['pnl']<0]
        avg_win=fsum(wins)/len(wins) if wins else None
        avg_loss=fsum(losses)/len(losses) if losses else None
        yield dict(study=study,ticker=ticker,scope=scope,arm=arm,cohort=cohort,
                   accounts=len({r['bot'] for r in group}),
                   wins=len(wins),losses=len(losses),flat=len(closed)-len(wins)-len(losses),
                   open=sum(r['actualOutcome']=='open' for r in group),
                   missing=sum(r['match']=='missing' for r in group),
                   additional=sum(r['match']=='additional' for r in group),
                   averageWin=avg_win,averageLoss=avg_loss,
                   winToLoss=avg_win/avg_loss if avg_win is not None and avg_loss else None,
                   profitFactor=fsum(wins)/fsum(losses) if losses else None,
                   medianTradePeakOutlay=median(r['peakOutlay'] for r in observed) if observed else None,
                   maxTradePeakOutlay=max((r['peakOutlay'] for r in observed),default=None),
                   worstRealizedLoss=max(losses,default=0.),
                   worstMarkedLoss=max((r['worstMarkedLoss'] for r in observed),default=None),
                   worstTradeDrawdown=max((r['maxTradeDrawdown'] for r in observed),default=None),
                   countRealized=fsum(r['countRealized'] for r in observed),
                   countUnrealized=fsum(r['countUnrealized'] for r in observed),
                   countNet=fsum(r['countPnl'] for r in observed),
                   nativePortion=fsum(r['nativePortionPnl'] for r in observed),
                   harvestFills=sum(r['harvestFills'] for r in observed),harvestNet=fsum(r['harvestNet'] for r in observed))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--gld',action='store_true')
    parser.add_argument('--integrated',action='store_true')
    parser.add_argument('--cases',nargs='+',default=())
    args=parser.parse_args()
    rows,coverage,cycles=dataset(replay.read(INPUTS),args.gld,args.cases,integrated=args.integrated)
    if args.integrated:
        prefix='integrated-outer-zones-pilot' if args.cases else 'integrated-outer-zones'
        original_wins={(r['ticker'],r['bot'],r['entry'],r['side']) for r in rows
                       if r['arm']=='original' and r['originalOutcome']=='win'}
        assert args.cases or len(original_wins)==906
    else:
        prefix='full-harvest-pilot' if args.cases else 'gld-full' if args.gld else 'warning-cohort'
    write_csv(f'{prefix}-matched-trade-risk.csv',rows)
    write_csv(f'{prefix}-risk-reward.csv',list(summarize(rows)))
    write_csv(f'{prefix}-risk-coverage.csv',[dict(study=study,ticker=ticker,accounts=len(bots))
                  for (study,ticker),bots in coverage.items()])
    if cycles:
        realized=defaultdict(float)
        for cycle in sorted(cycles,key=lambda r:(r['ticker'],r['bot'],r['arm'],r['cycleEnd'],r['cycleStart'])):
            account=cycle['ticker'],cycle['bot'],cycle['arm']
            if cycle['settled']:
                realized[account]+=cycle['countPnl']
            cycle['cumulativeSettledCountPnlPerBot']=realized[account]
        write_csv(f'{prefix}-count-cycles.csv',cycles)
        groups=defaultdict(list)
        for cycle in cycles:
            for scope in ('All histories','Profitable before June') if cycle['profitableBeforeCut'] else ('All histories',):
                groups[cycle['ticker'],cycle['arm'],scope,cycle['settledBy']].append(cycle)
        summary=[]
        for (ticker,arm,scope,reason),sample in sorted(groups.items()):
            wins=[r['countPnl'] for r in sample if r['settled'] and r['countPnl']>0]
            losses=[-r['countPnl'] for r in sample if r['settled'] and r['countPnl']<0]
            reward=fsum(wins)/len(wins) if wins else None
            risk=fsum(losses)/len(losses) if losses else None
            summary.append(dict(ticker=ticker,arm=arm,scope=scope,settledBy=reason,cycles=len(sample),
                                wins=len(wins),losses=len(losses),averageWin=reward,averageLoss=risk,
                                winToLoss=reward/risk if reward is not None and risk else None,
                                worstLoss=max(losses,default=0.),net=fsum(r['countPnl'] for r in sample),
                                medianPeakOutlay=median(r['peakCountOutlay'] for r in sample),
                                maxPeakOutlay=max(r['peakCountOutlay'] for r in sample),
                                medianDays=median(r['heldCalendarDays'] for r in sample),
                                totalBasisReleased=fsum(r['releasedBasis'] for r in sample)))
        write_csv(f'{prefix}-count-cycle-summary.csv',summary)
    print(prefix,len(rows),'trade-policy observations',flush=True)


if __name__=='__main__':
    main()
