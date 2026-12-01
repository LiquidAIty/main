# Entity: Trading
# Relationship: Traces primary annual winners and losses back to saved orders, market forecasts and fitted Count decisions.

import math
from pathlib import Path
from annual_ablation import ROOT,load,save
from research_evidence import iso


def case(ticker,leader,arm,base,counts,risks):
    order_decisions={r['orderId']:r for r in arm['sessionDecisions'] if r.get('orderId')}
    baseline={trade['open']['session']:trade for trade in base['completedTrades']}
    completed=arm['completedTrades']
    if not completed: return []
    best=max(completed,key=lambda t:t['pnl']); worst=min(completed,key=lambda t:t['pnl'])
    output=[]
    for label,t in [('largest_closed_gain' if best['pnl']>0 else 'highest_closed_pnl',best),
                    ('largest_closed_loss' if worst['pnl']<0 else 'lowest_closed_pnl',worst)]:
        fills=[t['open'],*t['adds'],*t['closes']]
        cash=0.; shares=0.; steps=[]
        for f in fills:
            change=f['quantity'] if f['side'] in ('buy','buy_to_cover') else -f['quantity']
            shares+=change;cash-=change*f['price']+f['tradeCost']
            d=order_decisions.get(f['orderId'],{}); at=d.get('cutoff')
            evidence=counts.get(iso(at),{}) if at else {}
            risk=risks.get(iso(at),{}) if at else {}
            votes=[{k:v.get(k) for k in ('forecastId','component','vote','fitFactor','contribution')} for v in evidence.get('votes',())]
            later=[{k:v.get(k) for k in ('lead','target','distanceWeight','vote','fitFactor','contribution')} for v in evidence.get('kronosFutureVotes',())]
            total=math.fsum(v['contribution'] for v in votes)+math.fsum(v['contribution'] for v in later)
            reported=evidence.get('directionalCount')
            if reported is not None and not math.isclose(total,reported,abs_tol=1e-10): raise ValueError('Count audit mismatch')
            steps.append(dict(orderId=f['orderId'],fillId=f['id'],session=f['session'],side=f['side'],quantity=f['quantity'],
                price=f['price'],fee=f['tradeCost'],action=d.get('action'),addPath=d.get('addPath'),exitReason=d.get('exitReason'),
                cutoff=at,count=reported,volatilityNormalized=risk.get('volatilityCount'),thresholds=d.get('countThresholds'),
                baseInvestment=d.get('baseInvestment'),target=d.get('targetInvestment'),committed=d.get('currentInvestment'),
                pending=d.get('pendingInvestment'),requestedAdditional=d.get('additionalInvestment'),votes=votes,kronosLater= later))
        assert abs(shares)<1e-8 and math.isclose(cash,t['pnl'],abs_tol=1e-5), (ticker,t['open']['orderId'],cash,t['pnl'])
        original=baseline.get(t['open']['session'])
        output.append(dict(ticker=ticker,bot=leader['bot'],mode=leader['mode'],label=label,entry=t['open']['session'],
            exit=t['closes'][-1]['session'],netPnl=t['pnl'],reconstructed=cash,
            matchedOriginalPnl=original['pnl'] if original else None,
            evidence=f"{ticker}-251-session-results.json#bots/{leader['bot']}/long/{leader['mode']}",fills=steps))
    return output


def main():
    rankings=load(ROOT/'annual-rankings.json')['markets']
    results={}; examples=[]
    for ticker,rows in rankings.items():
        original={r['bot']:r for r in rows if r['mode']=='base'}
        conditioned=[r for r in rows if r['mode']!='base']
        def difference(r): return r['netPnl']-original[r['bot']]['netPnl']
        by_kind={'highestNet':max(conditioned,key=lambda r:r['netPnl']),'largestImprovement':max(conditioned,key=difference),
                 'largestDeterioration':min(conditioned,key=difference)}
        results[ticker]={name:dict(r,originalNetPnl=original[r['bot']]['netPnl'],difference=difference(r),
                            tiedModes=[o['mode'] for o in conditioned if o['bot']==r['bot'] and abs(o['netPnl']-r['netPnl'])<1e-7])
                         for name,r in by_kind.items()}
        report=load(ROOT/f'{ticker}-251-session-results.json')
        dated={iso(at):g for at,g in report['counts'].items()}
        risk={iso(at):v for at,v in load(ROOT/f'{ticker}-volatility-count-active-ledger.json')['rows'].items()}
        for (bot,mode),leader in { (r['bot'],r['mode']):r for r in by_kind.values()}.items():
            arms=report['bots'][bot+'/long']
            examples.extend(case(ticker,leader,arms[mode],arms['base'],dated,risk))
    save(ROOT/'annual-leaders-and-trade-audit.json',dict(markets=results,trades=examples,
        interpretation='Retrospective annual extrema selected from 15 original-entry modes. Matching uses entry session. Closed-trade P&L is independently rebuilt from all executed cash flows and fees. Open P&L is marked separately.'))


if __name__=='__main__': main()
