# Entity: Trading
# Relationship: Assesses local parameter regions, forecast timing and execution friction on frozen research candidates.

import copy
import math
import random
from contextlib import contextmanager
from dataclasses import asdict, replace
from decimal import Decimal
from statistics import median, pstdev, quantiles

import optimization_runs as runs
from annual_ablation import ROOT, save
from policy_experiments import Policy, stable_id
from research_evidence import iso


def _policy(g):
    return Policy(**dict(g['policy'],omit=tuple(g['policy'].get('omit',()))))


def axes(g):
    p=_policy(g); settings=g['strategy']['settings']; engine=g['strategy']['engine']
    result=[]
    if engine=='frogtrader':
        for k,default in [('donchianEntryLength',20),('donchianExitLength',10)]:
            v=settings.get(k,default); result.append(('settings',k,v,max(1,round(v*.1)),2,120))
    if engine=='supertrend_long':
        result.extend([('settings','trendLength',settings.get('trendLength',10),1,2,60),
                       ('settings','trendMultiplier',settings.get('trendMultiplier',3.),.25,.25,12.)])
    rules=settings.get('strategy') or {}
    for role in ('entry','exit'):
        for i,rule in enumerate(rules.get(role,{}).get('rules',[])):
            if rule['indicator'] in ('sma','ema','rsi','donchian','bands','adx','obv'):
                v=rule.get('length',20)
                result.append(('rule',f'{role}/{i}',v,max(1,round(v*.1)),max(2,rule.get('fastLength',0)+1),120))
    if g['strategy'].get('allocation') is not None or g['strategy']['bot'] in runs.SCOPE['cashSizingStudyBots']:
        v=g['strategy'].get('allocation') or runs.SCOPE['cashSizingStudyAllocation']*100
        result.append(('allocation','allocation',v,v*.1,0.01,100.))
    elif engine in ('frogtrader','channel_20_10') or engine in runs.engine.workbench_bots.TEMPLATES:
        v=settings.get('unitRiskPercent',1.)
        result.append(('settings','unitRiskPercent',v,.1,.01,5.))
    if settings.get('frogAtrStop') or rules.get('atrStop') or engine=='channel_20_10':
        result.append(('settings','stopN',settings.get('stopN',2.),.25,.01,10.))
    if p.active()!=Policy().active():
        if p.directional_fit=='R30' or p.volatility_fit=='R30':
            result.append(('policy','fit_window',p.fit_window,5,2,120))
        if p.directional_weight=='decay' or p.volatility_weight=='decay':
            result.append(('policy','half_life',p.half_life,3,1,60))
    if p.exit in ('add','adaptive','conditional','joint'):
        result.append(('policy','exit_sensitivity',p.exit_sensitivity,.1,0,3))
    if p.authorization in ('adaptive','joint','conditional'):
        result.append(('policy','pyramid_sensitivity',p.pyramid_sensitivity,.1,0,3))
    if p.authorization!='original' and p.target in ('add','multiply'):
        result.append(('policy','volatility_strength',p.volatility_strength,.25,0,3))
    return result


def change(gene,axis,value):
    g=copy.deepcopy(gene); kind,key,_,_,_,_=axis
    if kind=='settings': g['strategy']['settings'][key]=value
    elif kind=='allocation': g['strategy']['allocation']=value
    elif kind=='rule':
        role,i=key.split('/');g['strategy']['settings']['strategy'][role]['rules'][int(i)]['length']=value
    else: g['policy'][key]=value
    g['id']=stable_id([runs.configuration_id(g['strategy']),_policy(g).active()])
    return g


def neighbors(record, end, directory):
    g=record['genome']; center=record['result']
    path=directory/'regions'/(g['id']+'.json')
    if path.exists(): return runs.load(path)
    def evaluate(gene):
        res=runs.extended_result(gene['strategy'],_policy(gene),runs.FIRST,end,stage='neighborhood')
        return dict(id=gene['id'],evidence=res['id'],pnl=res['result']['netPnl'],drawdown=res['result']['drawdown'])
    points=[dict(id=g['id'],evidence=record['evidence'],pnl=center['netPnl'],drawdown=center['drawdown'])]
    curves=[]; grid=[]; selected_axes=axes(g)
    def values(axis):
        _,_,v,step,lo,hi=axis
        return sorted({max(lo,v-step),v,min(hi,v+step)})
    for axis in selected_axes:
        line=[]
        for v in values(axis):
            outcome=points[0] if v==axis[2] else evaluate(change(g,axis,v))
            if v!=axis[2]: points.append(outcome)
            line.append(dict(parameter=v,**outcome))
        curves.append(dict(name=axis[1],kind=axis[0],center=axis[2],points=line,
                           slopePnlPerUnit=(line[-1]['pnl']-line[0]['pnl'])/(line[-1]['parameter']-line[0]['parameter']) if len(line)>1 else None))
    if len(selected_axes)>=2:
        a,b=selected_axes[:2]
        for x in values(a):
            for y in values(b):
                gene=change(change(g,a,x),b,y)
                outcome=points[0] if gene['id']==g['id'] else evaluate(gene)
                grid.append(dict(x=x,y=y,**outcome))
    unique={item['id']:item for item in points+grid}
    net=[r['pnl'] for r in unique.values()]
    result=dict(center=g['id'],centerPnl=center['netPnl'],trainingThrough=end,curves=curves,grid=grid,
        axes=[a[1] for a in selected_axes[:2]],evaluations=list(unique.values()),medianPnl=median(net),
        lowerQuartilePnl=quantiles(net,n=4,method='inclusive')[0] if len(net)>1 else net[0],
        minimumPnl=min(net),maximumPnl=max(net),pnlDispersion=pstdev(net),profitableFrequency=sum(x>0 for x in net)/len(net),
        worstDrawdown=max(r['drawdown'] for r in unique.values()))
    save(path,result)
    if curves:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        fig,ax=plt.subplots(figsize=(6.5,3.6))
        first=curves[0];ax.plot([p['parameter'] for p in first['points']],[p['pnl'] for p in first['points']],marker='o')
        ax.set(xlabel=first['name'],ylabel='Net P&L (USD)',title=f'{runs.engine.TICKER} · training through {end}')
        fig.tight_layout();fig.savefig(path.with_suffix('.png'),dpi=140);plt.close(fig)
        if grid:
            xs=sorted({q['x'] for q in grid}); ys=sorted({q['y'] for q in grid})
            data={(q['x'],q['y']):q['pnl'] for q in grid}
            fig,ax=plt.subplots(figsize=(6,3.8))
            im=ax.imshow([[data[x,y] for x in xs] for y in ys],origin='lower',aspect='auto',cmap='viridis')
            ax.set_xticks(range(len(xs)),xs);ax.set_yticks(range(len(ys)),ys)
            ax.set(xlabel=result['axes'][0],ylabel=result['axes'][1],title='Training net P&L (USD)')
            fig.colorbar(im,ax=ax);fig.tight_layout();fig.savefig(path.with_suffix('.heatmap.png'),dpi=140);plt.close(fig)
    return result


def ordered_stream(original,kind,freeze,seed):
    times=sorted(original); mapping={}
    # Preserve the holdout boundary. Null permutations are diagnostic only.
    for pool in ([t for t in times if not freeze or t<=freeze],[t for t in times if freeze and t>freeze]):
        if not pool: continue
        if kind=='block_null':
            blocks=[pool[i:i+5] for i in range(0,len(pool),5)]
            random.Random(str(seed)+pool[0]).shuffle(blocks)
            sequence=[t for block in blocks for t in block]
            mapping.update(zip(pool,sequence))
    output={}
    for i,at in enumerate(times):
        prior=times[i-1] if i else None
        if kind=='block_null': output[at]=original[mapping[at]].copy(); continue
        if not prior:
            output[at]=dict(d=None,s=None,n=0,raw=None,norm=None,varRatio=None); continue
        if kind=='lag': output[at]=original[prior].copy();continue
        row=original[at].copy()
        for key in ('d','s'):
            earlier=original[prior][key]; current=row[key]
            row[key]=None if earlier is None or current is None else math.copysign(abs(current),earlier) if earlier else 0.
        output[at]=row
    return output


@contextmanager
def intervention(spec, freeze):
    import app.python_models.trading_backtest as backtest
    from app.python_models import volatility_count
    old_scores=runs.engine.scores; old_sim=runs.annual.replay.simulate
    old_limit=backtest._limit_stock_buy_fills
    old_fee=runs.annual.replay.manifest['feeBps']; old_mult=volatility_count.volatility_multiplier
    previous=getattr(runs.engine,'RESEARCH_CONTEXT',None)
    runs.engine.RESEARCH_CONTEXT=dict(spec,freeze=freeze)
    try:
        if spec['type'] in ('lag','block_null','matched_magnitude'):
            cache={}
            def shifted(*args,**kwargs):
                key=(args,tuple(sorted(kwargs.items())))
                if key not in cache: cache[key]=ordered_stream(old_scores(*args,**kwargs),spec['type'],freeze,spec.get('seed',443))
                return cache[key]
            runs.engine.scores=shifted
        if spec['type']=='fees': runs.annual.replay.manifest['feeBps']=spec['feeBps']
        if spec['type']=='matched_capital':
            def matched(*args,**kwargs):
                kwargs['volatility_entry_at']=lambda cutoff:spec['scale']
                return old_sim(*args,**kwargs)
            runs.annual.replay.simulate=matched
            volatility_count.volatility_multiplier=lambda value:value
        if spec['type']=='fill_stress':
            bars={r['session']:r for r in runs.engine.BARS}
            def stress_broker(broker,changes,**opts):
                old_limit(broker,changes,**opts)
                execute=broker._execute_filled_order
                def stressed(order,price,qty,strategy):
                    kind=getattr(order.order_type,'value',order.order_type)
                    if str(kind).lower() in ('market','stop'):
                        side=getattr(order.side,'value',order.side)
                        buy=str(side).lower().startswith('buy')
                        bar=bars.get(strategy.get_datetime().date().isoformat())
                        if bar:
                            bump=spec.get('cents',0)/100+float(price)*spec.get('bps',0)/10000
                            trial=min(bar['high'],float(price)+bump) if buy else max(bar['low'],float(price)-bump)
                            price=Decimal(str(trial)) if isinstance(price,Decimal) else trial
                    return execute(order,price,qty,strategy)
                broker._execute_filled_order=stressed
            backtest._limit_stock_buy_fills=stress_broker
        yield
    finally:
        runs.engine.scores=old_scores; runs.annual.replay.simulate=old_sim
        backtest._limit_stock_buy_fills=old_limit; volatility_count.volatility_multiplier=old_mult
        runs.annual.replay.manifest['feeBps']=old_fee; runs.engine.RESEARCH_CONTEXT=previous


def value_controls(frozen, start, end, cutoff, directory):
    path=directory/'forecast-value-and-friction.json'
    if path.exists(): return runs.load(path)
    observations=[]
    for family,record in frozen.items():
        g=record['genome']; cfg=g['strategy']; p=_policy(g)
        controls=[dict(type='fees',feeBps=10),dict(type='fill_stress',cents=1),dict(type='fill_stress',bps=5)]
        if p.active()!=Policy().active():
            controls += [dict(type='lag'),dict(type='matched_magnitude'),dict(type='block_null',seed=443)]
            neutral=runs.extended_result(cfg,Policy(),runs.FIRST,cutoff[:10],stage='risk-match-training')
            denominator=neutral['result']['averageClosingExposure']
            if denominator>0:
                controls.append(dict(type='matched_capital',scale=record['result']['averageClosingExposure']/denominator))
        normal=runs.extended_result(cfg,p,start,end,freeze=cutoff,stage='walk-forward-validation')
        base=runs.extended_result(cfg,Policy(),start,end,freeze=cutoff,stage='original-price-control')
        observations.extend([dict(family=family,control='chronological',id=normal['id'],metrics=normal['result']),
                             dict(family=family,control='underlying_strategy',id=base['id'],metrics=base['result'])])
        for spec in controls:
            with intervention(spec,cutoff):
                tested=runs.extended_result(cfg,Policy() if spec['type']=='matched_capital' else p,start,end,freeze=cutoff,stage='robustness')
            observations.append(dict(family=family,control=spec,id=tested['id'],metrics=tested['result'],
                exposureDifference=tested['result']['averageClosingExposure']-normal['result']['averageClosingExposure']))
    result=dict(start=start,end=end,frozenAt=cutoff,records=observations,
        executionDelay='Daily market and stop simulation does not support delaying every order while preserving protective-order priority. The preceding-session signal control is measured separately.',
        fillStress='Research fill-boundary stress for market and stop orders, bounded by the recorded daily high/low before actual cash and fee checks. Limit orders retain their existing constraints. It is a sensitivity assumption.',
        blockNull='Five-session blocks permuted within each side of the holdout boundary. Diagnostic only.',
        matching='Exposure scale fitted on training only; actual validation exposure and residual mismatch are reported.')
    save(path,result)
    return result
