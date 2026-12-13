# Entity: Trading
# Relationship: Compares causal historical versus blended ranks at simultaneous observed native entry opportunities with both kinds of capital-efficiency evidence.
import csv,datetime as dt,json,gzip,statistics as st,math
from collections import defaultdict
from pathlib import Path
import psutil
psutil.Process().cpu_affinity([i for i in psutil.Process().cpu_affinity() if i in (4,5,6,7)][:1])
HERE=Path(__file__).resolve().parent
REPO=next(p for p in HERE.parents if (p/'apps/python-models').is_dir())
def read(name):
    with (HERE/name).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def save(name,rows):
    if not rows:return
    with (HERE/name).open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def native_horiz_eff(row):
    if row['gate'] not in ('accepted','rejected'):return None
    with gzip.open(HERE/'simulation-receipts'/row['receipt'],'rt') as f:r=json.load(f)
    ent=dt.datetime.fromisoformat(r['scenarioFills'][0]['timestamp'])
    if row['simExit']:
        f=next(z for z in r['scenarioFills'] if z['session']==row['simExit'] and z['side']=='sell')
        last=dt.datetime.fromisoformat(f['timestamp'])
    else:last=dt.datetime.fromisoformat(r['predictedBars'][int(row['horizon'])-1]['availableAfter'])
    delta=(last-ent).total_seconds()/86400.
    amt=float(row['simShares'])*float(row['simEntryPrice'])*delta
    if not amt>0:return None
    # No eligible native bot has a pyramid or partial reduction in the tested trade.
    position=0.;nentry=0
    for f in r['scenarioFills']:
        if dt.datetime.fromisoformat(f['timestamp'])>last:break
        if f['side']=='buy':nentry+=1;position+=f['quantity']
        else:
            position-=f['quantity']
            if abs(position)<1e-7:break
            raise ValueError('A partial exit requires order-level time weighting.')
    if nentry!=1:raise ValueError('Additional lots require order-level time weighting.')
    return float(row['predictedNet'])/amt
def ranks(values):
    n=len(values)
    return [(sum(v<x for v in values)+.5*(sum(v==x for v in values)-1))/(n-1) for x in values]
def main():
    histories=defaultdict(list);real={}; contexts=[]; paths=[]
    for r in read('native-cycle-capital-efficiency.csv'):
        k=(r['symbol'],r['bot']);histories[k].append(r);real['/'.join([*k,r['ordinal']])]=r
    choices=defaultdict(list)
    for r in read('forward-native-events.csv'):
        if not r['realized'] or r['gate'] not in ('accepted','rejected'):continue
        origin=dt.datetime.fromisoformat(r['cutoff']);previous=[p for p in histories[(r['symbol'],r['bot'])] if dt.datetime.fromisoformat(p['exitTime'])<=origin]
        if not previous:continue
        hist=sum(float(p['pnlAfterFees']) for p in previous)/sum(float(p['capitalDays']) for p in previous)
        fwd=native_horiz_eff(r)
        if fwd is None:continue
        point=dict(symbol=r['symbol'],bot=r['bot'],id=r['id'],realHistEfficiency=hist,forecastEfficiency=fwd,
                   historyCycles=len(previous),actualEfficiency=float(real[r['id']]['profitPerCapitalDay']),
                   actualNet=float(r['realized']),actualCapitalDays=float(real[r['id']]['capitalDays']))
        for group in ('cross_ticker',r['symbol']):
            choices[(group,r['cutoff'],r['horizon'],r['mode'],r['method'])].append(point.copy())
    for (group,cut,h,mode,method),slate in sorted(choices.items()):
        if len(slate)<2:continue
        hist=ranks([x['realHistEfficiency'] for x in slate]);fwd=ranks([x['forecastEfficiency'] for x in slate])
        for i,x in enumerate(slate):
            x.update(histRank=hist[i],forecastRank=fwd[i],mixRank=(hist[i]+fwd[i])/2)
            paths.append(dict(group=group,cutoff=cut,horizon=h,mode=mode,method=method,**x))
        for name,score in [('history_only','histRank'),('half_history_half_forecast','mixRank')]:
            m=max(x[score] for x in slate);best=[x for x in slate if x[score]==m]
            # Share ties equally. One hindsight-informed tie breaker would be an unearned advantage.
            contexts.append(dict(group=group,cutoff=cut,horizon=h,mode=mode,method=method,ranker=name,
                options=len(slate),tieCount=len(best),selected='|'.join(sorted(x['id'] for x in best)),
                realizedEfficiencyEqualTie=st.mean([x['actualEfficiency'] for x in best]),
                realizedNetEqualTie=st.mean([x['actualNet'] for x in best]),
                realizedCapitalDaysEqualTie=st.mean([x['actualCapitalDays'] for x in best])))
    save('rank-blend-options.csv',paths);save('rank-blend-decisions.csv',contexts)
    group=defaultdict(list)
    for r in contexts:group[r['group'],r['horizon'],r['mode'],r['method'],r['ranker']].append(r)
    sums=[]
    for (selection,h,mode,method,ranker),rs in group.items():
        sums.append(dict(group=selection,horizon=h,mode=mode,method=method,ranker=ranker,comparisonDates=len(rs),
            ties=sum(x['tieCount']>1 for x in rs),actualMeanProfitPerCapitalDay=st.mean([x['realizedEfficiencyEqualTie'] for x in rs]),
            actualPooledProfitPerCapitalDay=sum(x['realizedNetEqualTie'] for x in rs)/sum(x['realizedCapitalDaysEqualTie'] for x in rs),
            actualNetEqualTie=sum(x['realizedNetEqualTie'] for x in rs)))
    save('rank-blend-summary.csv',sums)
    print('slates',len(contexts),'groups',len(sums),'example',[(r['group'],r['horizon'],r['mode'],r['method'],r['ranker'],r['comparisonDates'],round(r['actualPooledProfitPerCapitalDay']*100,4)) for r in sums if r['horizon']=='7' and ((r['method']=='fitness' and r['mode']=='rebased') or r['method']=='latest')])
if __name__=='__main__':main()

