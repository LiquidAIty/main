# Entity: Trading
# Relationship: Caches genuine strategy replays and stages distinct policy, calibration, and interaction experiments.

import hashlib
import itertools
import json
import math
import os
import random
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, replace
from pathlib import Path
from statistics import median
from time import perf_counter

import annual_replay as annual
import policy_experiments as engine
from annual_ablation import ROOT, SCOPE, load, save
from policy_experiments import Policy, stable_id
from research_evidence import iso

FIRST=SCOPE['scoredSessions'][0]
LAST=SCOPE['scoredSessions'][-1]
HOLDOUT='2026-11-02'
FREEZE='2026-10-30T20:00:00+00:00'
STORE=ROOT/'optimization'


def policy_of(mode, definition=None):
    if mode=='base': return Policy()
    pyramid,exit_mode,vol,_=definition
    entry=annual.ENTRY_MODES.get(mode)
    k=mode[:2].upper() if mode in annual.KRONOS_MODES else 'K2'
    return Policy(entry='vol' if entry else 'original',entry_vol='raw' if entry=='additive' else 'norm',
        authorization=pyramid or 'original',target='add' if vol=='additive' else 'multiply' if vol else 'direction',
        add_vol='raw' if vol=='additive' else 'norm',exit={'directional':'adaptive','volatility':'joint','additive':'add'}.get(exit_mode,'original'),
        exit_sign=-1 if exit_mode in ('volatility','additive') else 1,exit_vol='raw' if exit_mode=='additive' else 'norm',kronos=k)


def reference_modes():
    modes={'base':Policy()}
    for group in (annual.MODES,annual.ADDITIVE_MODES,annual.KRONOS_MODES):
        modes.update({name:policy_of(name,v) for name,v in group.items()})
    return modes


def controls():
    known={p.key:name for name,p in reference_modes().items()}
    unique={}
    def add(stage,label,policy):
        if policy.key in known and stage!='calibration': return
        item=unique.setdefault((stage,policy.key),dict(id=policy.key,stage=stage,label=label,policy=asdict(policy),aliases=[]))
        if item['label']!=label: item['aliases'].append(label)
    original=Policy()
    for entry in ('direction','vol','add','multiply','authorize'):
        for v,s in itertools.product(('raw','norm'),(1,-1)):
            add('dimensions','entry '+entry,replace(original,entry=entry,entry_vol=v,entry_sign=s))
    for auth in ('raw','adaptive','raw_gate','joint','conditional'):
        for target in ('direction','add','multiply','inverse_vol','inverse_var'):
            for v,s in itertools.product(('raw','norm'),(1,-1)):
                add('dimensions','adds '+auth+' '+target,Policy(authorization=auth,target=target,add_vol=v,add_sign=s))
    for exit_type in ('fixed','adaptive','add','conditional','joint','protect'):
        for v,s in itertools.product(('raw','norm'),(1,-1)):
            add('dimensions','exit '+exit_type,Policy(exit=exit_type,exit_vol=v,exit_sign=s))
    for variant in (Policy(entry='vol'),Policy(authorization='adaptive',target='multiply'),Policy(exit='joint')):
        for sign in (1,-1):
            add('dimensions','historical variance levels',replace(variant,signal='level',entry_sign=sign,add_sign=sign,exit_sign=sign))
    for rank in ('plain','robust'):
        add('dimensions','threshold ranking '+rank,Policy(authorization='raw',exit='adaptive',rank=rank))
    # Staged cross-action comparisons. Static full Cartesian products are represented by the gene domains;
    # the bounded evolutionary search samples their remaining multi-way interactions.
    for es,ps,xs in itertools.product((1,-1),repeat=3):
        for target in ('add','multiply'):
            for auth in ('raw','adaptive'):
                for v in ('raw','norm'):
                    add('interactions','volatility across entry, adds and exits',Policy(entry='vol',entry_vol=v,entry_sign=es,
                        authorization=auth,target=target,add_vol=v,add_sign=ps,exit='add',exit_vol=v,exit_sign=xs))
    common=Policy(authorization='joint',target='multiply',exit='joint',exit_sign=-1)
    add('calibration','frozen rolling 30 reference',common)
    for dimension,weight in (('directional_fit','directional_weight'),('volatility_fit','volatility_weight'),
            ('add_history','add_weight'),('exit_history','exit_weight'),('vol_history','vol_weight')):
        for method in ('R30','T1','T2','T3','T4','T5'):
            for decay in ('decay','equal'):
                add('calibration',dimension+' '+method+' '+decay,replace(common,**{dimension:method,weight:decay}))
    return list(unique.values())


def baseline_config(bot):
    old=engine.BASES[bot+'/long']['base']
    return dict(bot=bot,engine=old['engine'],settings=old['settings'],allocation=None)


def configuration_id(config):
    owner=config['bot']
    allocation=config.get('allocation')
    if allocation is None and owner in SCOPE['cashSizingStudyBots']:
        allocation=SCOPE['cashSizingStudyAllocation']*100
    return stable_id(dict(engine=config['engine'],settings=config['settings'],allocation=allocation))


def scoped_score(arm, first, last, capital=SCOPE['startingCapital']):
    points=[r for r in arm['equitySeries'] if first<=r['session']<=last]
    if not points: raise ValueError('Empty scoring interval')
    prior=[p for p in arm['equitySeries'] if p['session']<first]
    start=prior[-1]['equity'] if prior else capital
    peak=start; dd=0.; monthly={}; equity=start; previous=start
    for i,row in enumerate(points):
        equity=row['equity']; peak=max(peak,equity); dd=max(dd,1-equity/peak)
        if i==len(points)-1 or points[i+1]['session'][:7]!=row['session'][:7]:
            monthly[row['session'][:7]]=equity-previous; previous=equity
    trades=[t for t in arm['completedTrades'] if first<=t['closes'][-1]['session']<=last]
    decisions={r['orderId']:r for r in arm['sessionDecisions'] if r.get('orderId')}
    fills=[f for f in arm['allFills'] if first<=f['session']<=last]
    gross=math.fsum(f['price']*f['quantity'] for f in fills if decisions.get(f['orderId'],{}).get('action') in ('ENTER','SHORT','ADD','ADD_SHORT'))
    pnl=equity-start; ordered=sorted((t['pnl'] for t in trades),reverse=True)
    return dict(netPnl=pnl,accountReturn=pnl/start,returnOnGrossCommitted=pnl/gross if gross else None,
        grossCommitted=gross,drawdown=dd,averageClosingExposure=math.fsum(x['exposure'] for x in points)/len(points),
        peakExposure=max(x['exposure'] for x in points),monthlyPnl=monthly,positiveMonths=sum(x>0 for x in monthly.values()),
        medianTradePnl=median(ordered) if ordered else None,closedTrades=len(trades),fills=len(fills),
        fees=math.fsum(f['tradeCost'] for f in fills),profitableTrades=sum(x>0 for x in ordered),
        pnlWithoutLargestWinner=pnl-math.fsum(x for x in ordered[:1] if x>0),
        pnlWithoutFiveLargestWinners=pnl-math.fsum(x for x in ordered[:5] if x>0))


def annotated_base(config, policy, end, freeze):
    # Fill economics depend on the original strategy, entry, and hypothetical add sizing.
    # Neither a previous ensemble nor a different proposed amount may donate its calibrated threshold.
    neutral=replace(policy,authorization='original',exit='original',entry='original' if policy.entry=='authorize' else policy.entry)
    key=stable_id([configuration_id(config),asdict(neutral),end,freeze])
    path=STORE/'training'/engine.TICKER/(key+'.json.gz')
    if path.exists(): return load(path)
    args=config['bot'],config['engine'],config['settings']
    _,ref=engine.run_account(*args,neutral,FIRST,end,allocation=config.get('allocation'),freeze=freeze)
    save(path,ref)
    return ref


def extended_result(config, policy, first, last, *, freeze=None, stage='research'):
    ticker=engine.TICKER
    key=stable_id([configuration_id(config),policy.active(),first,last,freeze,ticker])
    path=STORE/'receipts'/ticker/(key+'.json.gz')
    if path.exists(): return load(path)
    started=perf_counter()
    if policy.active()==Policy().active() and config['bot']+'/long' in engine.BASES and first==FIRST and configuration_id(config)==configuration_id(baseline_config(config['bot'])):
        old=engine.BASES[config['bot']+'/long']['base']
        record=dict(id=key,ticker=ticker,config=config,policy=asdict(policy),first=first,last=last,stage=stage,
            result=scoped_score(old,first,last),source=f'{ticker}-baseline.json#'+config['bot']+'/long/base',seconds=0.)
        save(path,record)
        return record
    args=config['bot'],config['engine'],config['settings']; allocation=config.get('allocation')
    # Freeze economic outcomes before a held-out fold. The same frozen date applies to all candidates.
    train_end=min(last,freeze[:10]) if freeze else last
    needs_training=policy.authorization in ('adaptive','joint','conditional','raw_gate') or policy.exit in ('adaptive','conditional','joint','add') or policy.entry=='authorize'
    training=annotated_base(config,policy,train_end,freeze) if needs_training else dict(exit=[],pyramid=[],entry=[])
    if policy.authorization!='original' and policy.exit in ('adaptive','conditional','joint','add'):
        unexited=replace(policy,exit='original')
        refkey=stable_id([configuration_id(config),unexited.active(),train_end,freeze])
        refpath=STORE/'exit-reference'/ticker/(refkey+'.json.gz')
        if refpath.exists(): exits=load(refpath)
        else:
            _,opps=engine.run_account(*args,unexited,FIRST,train_end,training,allocation,freeze)
            exits=opps['exit']; save(refpath,exits)
        training=dict(training,exit=exits)
    arm,_=engine.run_account(*args,policy,first,last,training,allocation,freeze)
    stats=scoped_score(arm,first,last)
    stats.update(realizedPnl=arm['realizedNet'],openPnl=arm['unrealizedMark'],pyramidRealized=arm['pyramidRealizedNet'],
                 pyramidOpen=arm['pyramidUnrealizedMark'],profitableAdds=arm['profitableAdds'],losingAdds=arm['unprofitableAdds'],
                 pyramidFills=arm['pyramidFillCount'],countExits=arm['filledCountExitOrders'],holdingSessions=arm['holdingSessions'])
    record=dict(id=key,ticker=ticker,config=config,policy=asdict(policy),first=first,last=last,stage=stage,
        freeze=freeze,seconds=perf_counter()-started,result=stats,brokerOrdersSubmitted=False,thresholdTraining=training,
        decisions=arm['sessionDecisions'],fills=arm['allFills'],orders=arm['orderEvents'],dailyEquity=arm['equitySeries'],
        completedTrades=arm['completedTrades'],openTrade=arm['openTrade'],blocked=arm['orderStatuses'])
    save(path,record)
    return record


def run_policy(spec,bot):
    p=Policy(**dict(spec['policy'],omit=tuple(spec['policy']['omit'])))
    heldout=spec['stage']=='calibration'
    result=extended_result(baseline_config(bot),p,HOLDOUT if heldout else FIRST,LAST,
                           freeze=FREEZE if heldout else None,stage=spec['stage'])
    return result['id']


def run_controls(workers=4):
    specs=controls(); quantity=len(specs)*len(SCOPE['symbols'])*len(SCOPE['botRoster'])
    total=0
    for stage in ('dimensions','interactions','calibration'):
        for ticker in SCOPE['symbols']:
            with ProcessPoolExecutor(max_workers=workers,initializer=engine.ticker_setup,initargs=(ticker,)) as pool:
                for spec in (s for s in specs if s['stage']==stage):
                    completed={pool.submit(run_policy,spec,bot): bot for bot in SCOPE['botRoster']}
                    for f in as_completed(completed):
                        identifier=f.result(); total+=1
                        save(STORE/'policy-progress.json',dict(phase=stage,ticker=ticker,bot=completed[f],
                             resultId=identifier,completed=total,expected=quantity,pid=os.getpid()))
    save(STORE/'policy-progress.json',dict(phase='complete',completed=total,expected=quantity))
