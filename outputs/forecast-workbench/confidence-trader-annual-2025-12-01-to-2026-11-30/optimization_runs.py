# Entity: Trading
# Relationship: Caches genuine strategy replays and stages distinct policy, calibration, and interaction experiments.

import hashlib
import itertools
import json
import math
import os
import random
import sqlite3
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
    for name in ('raw_adds','raw_adds_exits','volatility_adds','volatility_adds_exits','adaptive_adds',
                 'adaptive_adds_exits','adaptive_volatility_adds','adaptive_volatility_adds_exits','directional_exits_only'):
        modes['vol_entry__'+name]=replace(modes[name],entry='vol',entry_vol='norm',entry_sign=1)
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
        methods=('R30','T1','T2','T3','T4','T5','T6') if dimension in ('directional_fit','volatility_fit') else ('R30','T1','T2','T3','T4','T5')
        for method in methods:
            for decay in ('decay','equal'):
                add('calibration',dimension+' '+method+' '+decay,replace(common,**{dimension:method,weight:decay}))
    return list(unique.values())


def baseline_config(bot):
    from app.python_models.indicator_bot_rules import DAILY_RULES, OPTIMIZER_TEMPLATE_BOTS, registered_daily_config
    from app.python_models.option_signals import UNDERLYING
    if bot in DAILY_RULES or bot in OPTIMIZER_TEMPLATE_BOTS:
        return registered_daily_config(bot)
    old=engine.BASES[bot+'/long']['base']
    allocation=old.get('baseAllocationPercent') if bot==UNDERLYING else None
    return dict(bot=bot,engine=old['engine'],settings=old['settings'],allocation=allocation)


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
    reference_fields={field:getattr(neutral,field) for field in ('entry','entry_vol','entry_sign','target','add_vol','add_sign',
                      'kronos','directional_fit','volatility_fit','directional_weight','volatility_weight','signal','omit',
                      'fit_window','half_life','volatility_strength')}
    key=stable_id([configuration_id(config),reference_fields,end,freeze,getattr(engine,'RESEARCH_CONTEXT',None)])
    path=STORE/'training'/engine.TICKER/(key+'.json.gz')
    if path.exists(): return load(path)
    args=config['bot'],config['engine'],config['settings']
    _,ref=engine.run_account(*args,neutral,FIRST,end,allocation=config.get('allocation'),freeze=freeze)
    save(path,ref)
    return ref


def publish_record(path,record):
    from annual_research import index_policy
    save(path,record)
    db=sqlite3.connect(ROOT/'annual-research.sqlite',timeout=120)
    try:
        with db: index_policy(db,path,record)
    finally:
        db.close()


def extended_result(config, policy, first, last, *, freeze=None, stage='research',starting_capital=None, publish=True,
                    bot_only=False,replay_from=None):
    ticker=engine.TICKER
    context=getattr(engine,'RESEARCH_CONTEXT',None)
    parts=[configuration_id(config),policy.active(),first,last,freeze,ticker]
    if starting_capital is not None: parts.append(starting_capital)
    if bot_only: parts.append('continuous-bot-only')
    if replay_from: parts.append(['continuing',replay_from])
    key=stable_id(parts+[context] if context else parts)
    path=STORE/'receipts'/ticker/(key+'.json.gz')
    if publish and path.exists(): return {**load(path),'replayedFromCache':True}
    started=perf_counter()
    if publish and not context and starting_capital is None and policy.active()==Policy().active() and config['bot']+'/long' in engine.BASES and first==FIRST and configuration_id(config)==configuration_id(baseline_config(config['bot'])):
        old=engine.BASES[config['bot']+'/long']['base']
        record=dict(id=key,ticker=ticker,config=config,policy=asdict(policy),first=first,last=last,stage=stage,
            result=scoped_score(old,first,last),source=f'{ticker}-baseline.json#'+config['bot']+'/long/base',seconds=0.)
        publish_record(path,record)
        return record
    args=config['bot'],config['engine'],config['settings']; allocation=config.get('allocation')
    # Freeze economic outcomes before a held-out fold. The same frozen date applies to all candidates.
    train_end=min(last,freeze[:10]) if freeze else last
    needs_training=policy.authorization in ('adaptive','joint','conditional','raw_gate') or policy.exit in ('adaptive','conditional','joint','add') or policy.entry=='authorize'
    training=annotated_base(config,policy,train_end,freeze) if needs_training else dict(exit=[],pyramid=[],entry=[])
    if policy.authorization!='original' and policy.exit in ('adaptive','conditional','joint','add'):
        unexited=replace(policy,exit='original')
        refkey=stable_id([configuration_id(config),unexited.active(),train_end,freeze,context])
        refpath=STORE/'exit-reference'/ticker/(refkey+'.json.gz')
        if refpath.exists(): exits=load(refpath)
        else:
            _,opps=engine.run_account(*args,unexited,FIRST,train_end,training,allocation,freeze)
            exits=opps['exit']; save(refpath,exits)
        training=dict(training,exit=exits)
    if any(window!='R30' for window in (policy.add_history,policy.exit_history,policy.vol_history)):
        training=engine.compatible_prior(config,policy,training)
    arm,_=engine.run_account(*args,policy,replay_from or first,last,training,allocation,freeze,starting_capital,
                             bot_only=bot_only,count_start=first if replay_from else None)
    stats=scoped_score(arm,first,last,starting_capital if starting_capital is not None else SCOPE['startingCapital'])
    stats.update(realizedPnl=arm['realizedNet'],openPnl=arm['unrealizedMark'],pyramidRealized=arm['pyramidRealizedNet'],
                 pyramidOpen=arm['pyramidUnrealizedMark'],profitableAdds=arm['profitableAdds'],losingAdds=arm['unprofitableAdds'],
                 pyramidFills=arm['pyramidFillCount'],countExits=arm['filledCountExitOrders'],holdingSessions=arm['holdingSessions'])
    record=dict(id=key,ticker=ticker,config=config,policy=asdict(policy),first=first,last=last,stage=stage,
        freeze=freeze,startingCapital=starting_capital if starting_capital is not None else SCOPE['startingCapital'],
        seconds=perf_counter()-started,result=stats,brokerOrdersSubmitted=False,thresholdTraining=training,researchContext=context,
        decisions=arm['sessionDecisions'],fills=arm['allFills'],orders=arm['orderEvents'],dailyEquity=arm['equitySeries'],
        completedTrades=arm['completedTrades'],openTrade=arm['openTrade'],blocked=arm['orderStatuses'])
    if replay_from:
        continuing_scope(record,engine.BARS)
    elif publish:
        publish_record(path,record)
    return record


def continuing_scope(record,bars):
    """Keep the genuine opening state and score only the requested management period."""
    first=record['first']
    prior=next((row for row in reversed(record['dailyEquity']) if row['session']<first),None)
    if prior is None:
        raise ValueError('The replay did not record a session preceding the comparison.')
    history=[fill for fill in record['fills'] if fill['session']<first]
    signed=[fill['quantity'] if fill['side'] in ('buy','buy_to_cover') else -fill['quantity'] for fill in history]
    previous_cash=record['startingCapital']-math.fsum(quantity*fill['price']+fill['tradeCost']
                                                    for quantity,fill in zip(signed,history))
    mark=next(row['close'] for row in bars if row['session']==prior['session'])
    quantity=math.fsum(signed)
    if not math.isclose(previous_cash+quantity*mark,prior['equity'],rel_tol=0,abs_tol=.005):
        raise ValueError('The inherited fills, cash and closing mark do not reconcile.')
    orders=[order for order in record['orders'] if order['session']<first]
    record['startingState']=dict(session=prior['session'],equity=prior['equity'],cash=previous_cash,shares=quantity,
                                 mark=mark,fillIdentity=stable_id([[f[key] for key in ('session','side','price','quantity','tradeCost')]
                                                                 for f in history]),
                                 orderIdentity=stable_id([[o[key] for key in ('timestamp','side','status','orderType')]
                                                          for o in orders]))
    record['openingFills']=history
    record['fills']=[fill for fill in record['fills'] if fill['session']>=first]
    record['orders']=[order for order in record['orders'] if order['session']>=first]
    record['dailyEquity']=[row for row in record['dailyEquity'] if row['session']>=first]
    decisions={row['orderId']:row for row in record['decisions'] if row.get('orderId')}
    record['decisions']=[row for row in record['decisions'] if row['session']>=first]
    trades=record['completedTrades']
    already_realized=math.fsum(trade['pnl'] for trade in trades if trade['closes'][-1]['session']<first)
    record['completedTrades']=[trade for trade in trades if trade['closes'][-1]['session']>=first]
    stats=record['result']
    stats['realizedPnl']-=already_realized
    stats['openPnl']=stats['netPnl']-stats['realizedPnl']
    previous_pyramids=annual.replay.pyramid_lot_pnl(history,decisions,mark)
    stats['pyramidRealized']-=previous_pyramids['pyramidRealizedNet']
    stats['pyramidOpen']-=previous_pyramids['pyramidUnrealizedMark']
    stats['pyramidFills']=len({fill['orderId'] for fill in record['fills']
                             if decisions.get(fill['orderId'],{}).get('action') in ('ADD','ADD_SHORT')})


def run_portfolio(members,first,last,*,freeze=None,markets=None):
    """Evaluate a candidate in the same LumiBot account and fee path as single-bot research."""
    import pandas as pd
    from app.python_models.trading_backtest import _run
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.quant_study_policy import principal_balances

    if freeze and _timestamp(freeze).tz_convert('America/New_York').date().isoformat()>=first:
        raise ValueError('The portfolio holdout must begin after the selection freeze.')
    names=sorted({member['ticker'] for member in members})
    if len(names)<2 or not 2<=len(members)<=5 or len({member['receiptId'] for member in members})!=len(members):
        raise ValueError('Use two to five distinct pinned configurations from multiple tickers.')
    constituents,market={},{}
    for member in members:
        ticker=member['ticker']
        retained=(markets or {}).get(member.get('sourceStudy'))
        sessions=retained['sessions'] if retained else SCOPE['scoredSessions']
        if first>last or not {first,last}<=set(sessions):
            raise ValueError('Choose a shared evaluation period covered by each pinned forecast study.')
        config=member['config']
        policy=Policy(**member['policy'])
        constituent,bars=engine.portfolio_inputs(ticker,config,policy,member['weight'],freeze=freeze,market=retained)
        constituents[member['receiptId']]=dict(constituent,symbol=ticker)
        if ticker in market:
            old={bar['session']:bar for bar in market[ticker]}
            if any(old.get(bar['session'])!=bar for bar in bars if first<=bar['session']<=last):
                raise ValueError(f'{ticker} constituents need matching shared-account candles.')
        else:
            market[ticker]=bars
    result=_run('portfolio',names,first,engine.end_after(last),100000,
                SCOPE['feeBps'],SCOPE['slippagePerShare'],constituents=constituents,market_rows=market,market_feed=SCOPE['feed'])
    equity=[float(row['portfolio_value']) for row in result['equity']]
    first_day=float(result['initialCapital'])
    peak=first_day
    drawdown=dollars=0.
    for value in equity:
        peak=max(peak,value)
        dollars=max(dollars,peak-value)
        drawdown=max(drawdown,1-value/peak)
    peak_principal=max((invested for _,invested,_ in principal_balances(result['fills'])),default=0.)
    pnl=result['endingPortfolioValue']-first_day
    result['portfolioMetrics']=dict(pnl=pnl,peak_commitment=peak_principal,drawdown=drawdown,dollar_drawdown=dollars,
                                    net_return=pnl/first_day,fees=math.fsum(row['tradeCost'] for row in result['fills']),
                                    exposure=max((float(row['portfolio_value'])-float(row['cash']) for row in result['equity']),default=0.),
                                    peak_efficiency=pnl/peak_principal if peak_principal else None)
    prices=pd.DataFrame({symbol:pd.Series({row['session']:row['close'] for row in market[symbol]
                                          if first<=row['session']<=last}) for symbol in names})
    correlations=prices.pct_change(fill_method=None).dropna().corr()
    result['underlyingReturnCorrelation']=json.loads(correlations.to_json())
    return result


def run_policy(spec,bot):
    p=Policy(**dict(spec['policy'],omit=tuple(spec['policy']['omit'])))
    heldout=spec['stage']=='calibration'
    result=extended_result(baseline_config(bot),p,HOLDOUT if heldout else FIRST,LAST,
                           freeze=FREEZE if heldout else None,stage=spec['stage'])
    return result['id']


def run_controls(specs, batch, workers=4, checkpoint=None):
    quantity=len(specs)*len(SCOPE['symbols'])*len(SCOPE['botRoster'])
    total=0
    for ticker in SCOPE['symbols']:
        engine.compact_readings(ticker)
        with ProcessPoolExecutor(max_workers=workers,initializer=engine.ticker_setup,initargs=(ticker,)) as pool:
            for spec in specs:
                completed={pool.submit(run_policy,spec,bot):bot for bot in SCOPE['botRoster']}
                for f in as_completed(completed):
                    bot=completed[f]
                    try:
                        identifier=f.result()
                    except Exception as exc:
                        save(STORE/'policy-progress.json',dict(phase=batch,status='failed',ticker=ticker,bot=bot,
                             configuration=spec,completed=total,expected=quantity,error=repr(exc),pid=os.getpid()))
                        raise
                    total+=1
                    save(STORE/'policy-progress.json',dict(phase=batch,status='running',ticker=ticker,bot=bot,
                         resultId=identifier,completed=total,expected=quantity,pid=os.getpid()))
                if checkpoint: checkpoint()
    save(STORE/f'{batch}-complete.json',dict(phase=batch,status='complete',completed=total,expected=quantity))
