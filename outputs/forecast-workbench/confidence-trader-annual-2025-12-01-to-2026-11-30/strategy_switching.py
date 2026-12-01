# Entity: Trading
# Relationship: Compares earlier-evidence strategy selection with fixed policies through flat-to-flat LumiBot account segments.

from collections import defaultdict
from datetime import date
from statistics import mean

import optimization_runs as runs
from annual_ablation import ROOT,load,save
from policy_experiments import Policy
from research_evidence import period_intervals,iso


def evaluate(frozen,contenders,ticker,start,end,train_end,folder):
    output=folder/'switching.json'
    if output.exists(): return load(output)
    calendar=runs.SCOPE['scoredSessions']
    dates=[d for d in calendar if start<=d<=end]
    freeze=next(iso(b['availableAfter']) for b in runs.engine.BARS if b['session']==train_end)
    market_days=[bar['session'] for bar in runs.engine.BARS]
    prices=runs.annual.baseline.read(f'{ticker}-251-session-results.json')['bots']
    series={}; config={}
    for r in contenders:
        g=r['genome']; key=g['id']; cfg=g['strategy']; p=Policy(**dict(g['policy'],omit=tuple(g['policy'].get('omit',()))))
        config[key]=(g,cfg,p)
        parent=r['evidence'].split('/')
        arm=None
        if len(parent)>=4 and parent[0]==ticker:
            bot='/'.join(parent[1:-1]); arm=prices.get(bot,{}).get(parent[-1])
            if arm is None and parent[-1].startswith('vol_entry__'):
                saved=ROOT/'count-first'/ticker/(bot.split('/')[0]+'.json.gz')
                if saved.exists(): arm=load(saved)['arms'].get(parent[-1])
        if arm is not None: points=arm['equitySeries']
        else:
            record=runs.extended_result(cfg,p,runs.FIRST,end,stage='strategy-shadow')
            if 'dailyEquity' in record: points=record['dailyEquity']
            else: points=runs.engine.BASES[cfg['bot']+'/long']['base']['equitySeries']
        previous=runs.SCOPE['startingCapital']; returns={}
        for row in points:
            returns[row['session']]=row['equity']/previous-1;previous=row['equity']
        series[key]=returns

    def ranking(key,day,method):
        values=series[key]; used=set(); strata=[]
        for lo,hi in period_intervals(day,method):
            days=[d for d in market_days if lo.isoformat()<=d<hi.isoformat() and d not in used]
            if not days or any(d not in values or d>=day for d in days): return None
            used.update(days); strata.append(mean(values[d] for d in days))
        return mean(strata)

    cases=[]
    for family in ('existing','existing_and_composed'):
        eligible=[key for key,(g,_,_) in config.items() if family!='existing' or g['category'].startswith('original')]
        for method in ('T1','T2','T3','T4','T5'):
            cash=runs.SCOPE['startingCapital']; curve=[]; decisions=[]; decisions_at={}; idx=0; fills=[]
            while idx<len(dates):
                day=dates[idx]; scores={k:ranking(k,day,method) for k in eligible}
                qualified=[k for k in eligible if scores[k] is not None and scores[k]>0]
                if not qualified:
                    decisions.append(dict(day=day,decision='no_trade',reason='no_positive_strategy' if any(x is not None for x in scores.values()) else 'insufficient_history'))
                    curve.append(dict(session=day,equity=cash,exposure=0.));idx+=1;continue
                winner=max(qualified,key=lambda k:(scores[k],k)); g,cfg,policy=config[winner]
                active=decisions_at.get((winner,cash))
                if active is None or any(o['session']<day for o in active['orders']):
                    active=runs.extended_result(cfg,policy,day,end,freeze=freeze,stage='pinned-switching',starting_capital=cash)
                    decisions_at[winner,cash]=active
                events=defaultdict(list); by_session=defaultdict(list)
                for order in active['orders']: events[order['session']].append(order)
                for fill in active['fills']: by_session[fill['session']].append(fill)
                pending=set(); held=0.; decision=dict(day=day,genome=winner,selectionScore=scores[winner],evidence=active['id'],startingCash=cash)
                for point in active['dailyEquity']:
                    session=point['session']
                    if session<day: continue
                    for item in events[session]:
                        if item['status'] in ('new','open','submitted','partial_fill','partially_filled'): pending.add(item['orderId'])
                        elif item['status'] in ('fill','filled','canceled','cancelled','rejected','expired'): pending.discard(item['orderId'])
                    for item in by_session[session]:
                        held+=item['quantity'] if item['side'] in ('buy','buy_to_cover') else -item['quantity']
                        fills.append(dict(item,segment=active['id']))
                    curve.append(point);idx+=1
                    if abs(held)<1e-8 and not pending:
                        cash=point['equity'];break
                decision.update(through=curve[-1]['session'],remainingShares=held,pendingOrders=sorted(pending))
                decisions.append(decision)
            if [r['session'] for r in curve]!=dates: raise ValueError('Switching account lost a session')
            peak=runs.SCOPE['startingCapital']; dd=0.
            for point in curve:
                peak=max(peak,point['equity']);dd=max(dd,1-point['equity']/peak)
            cases.append(dict(family=family,window=method,start=start,end=end,
                endingEquity=curve[-1]['equity'],netPnl=curve[-1]['equity']-runs.SCOPE['startingCapital'],drawdown=dd,
                fees=sum(f['tradeCost'] for f in fills),fills=fills,decisions=decisions,equity=curve,
                status='executed' if fills else 'insufficient_history' if all(d.get('reason')=='insufficient_history' for d in decisions) else 'zero_fills'))
    report=dict(ticker=ticker,trainingThrough=train_end,window=[start,end],cases=cases,
        rule='Compare the earlier mean daily net shadow return in complete historical calendar windows. Each disjoint window has equal weight. Requalify when flat with no outstanding order. Preserve the selected configuration while invested.',
        fixedComparators={cls:r['genome']['id'] for cls,r in frozen.items()})
    save(output,report)
    return report
