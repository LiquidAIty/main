# Entity: Trading
# Relationship: Tests alternative use of saved Counts and economic calibration through the annual LumiBot replay.

import hashlib
import json
import math
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from statistics import median

import annual_replay as annual
from annual_ablation import ROOT, SCOPE, load, save
from research_evidence import MarketEvidence, history_groups, iso, weighted_groups
from app.python_models import workbench_bots


@dataclass(frozen=True)
class Policy:
    entry: str = 'original'
    entry_vol: str = 'norm'
    entry_sign: int = 1
    authorization: str = 'original'
    target: str = 'direction'
    add_vol: str = 'norm'
    add_sign: int = 1
    exit: str = 'original'
    exit_vol: str = 'norm'
    exit_sign: int = 1
    signal: str = 'change'
    kronos: str = 'K2'
    directional_fit: str = 'R30'
    volatility_fit: str = 'R30'
    add_history: str = 'R30'
    exit_history: str = 'R30'
    vol_history: str = 'R30'
    directional_weight: str = 'decay'
    volatility_weight: str = 'decay'
    add_weight: str = 'decay'
    exit_weight: str = 'decay'
    vol_weight: str = 'decay'
    rank: str = 'reference'
    omit: tuple = ()
    fit_window: int = 30
    half_life: float = 15.
    pyramid_sensitivity: float = 1.
    exit_sensitivity: float = 1.
    volatility_strength: float = 1.

    def active(self):
        spec=asdict(self)
        for field,base in (('fit_window',30),('half_life',15.),('pyramid_sensitivity',1.),('exit_sensitivity',1.),('volatility_strength',1.)):
            if spec[field]==base: spec.pop(field)
        entry_uses_v=self.entry not in ('original','direction')
        add_uses_v=self.authorization!='original' and (self.target!='direction' or self.authorization in ('joint','raw_gate','conditional'))
        exit_uses_v=self.exit in ('add','joint','conditional','protect')
        uses_d=self.entry in ('direction','add','multiply') or self.authorization!='original' or self.exit!='original'
        uses_v=entry_uses_v or add_uses_v or exit_uses_v
        if not entry_uses_v: spec.pop('entry_vol'); spec.pop('entry_sign')
        if not add_uses_v: spec.pop('add_vol'); spec.pop('add_sign')
        elif self.target in ('inverse_vol','inverse_var') and self.authorization in ('raw','adaptive'): spec.pop('add_vol')
        if not exit_uses_v or self.exit=='conditional':
            spec.pop('exit_vol'); spec.pop('exit_sign')
        if self.authorization=='conditional' and self.target=='direction':
            spec.pop('add_vol',None);spec.pop('add_sign',None)
        if self.authorization=='original': spec.pop('target')
        if self.authorization not in ('adaptive','joint','conditional'):
            spec.pop('add_history'); spec.pop('add_weight')
        if self.exit in ('original','fixed','protect'):
            spec.pop('exit_history'); spec.pop('exit_weight'); spec.pop('rank')
        if not (self.entry=='authorize' or self.authorization in ('joint','raw_gate','conditional') or self.exit in ('joint','conditional')):
            spec.pop('vol_history'); spec.pop('vol_weight')
        if not uses_d:
            for field in ('kronos','directional_fit','directional_weight'): spec.pop(field)
        if not uses_v:
            for field in ('volatility_fit','volatility_weight','signal'): spec.pop(field)
        spec['omit']=sorted(m for m in self.omit if (uses_d and m in SCOPE['models']) or (uses_v and m in SCOPE['volatilityModels']))
        return spec

    @property
    def key(self):
        return stable_id(self.active())


def stable_id(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()[:24]


def economic_threshold(rows, action, history, weighting, ranking, target, cutoff, frozen, coverage=None):
    at=min(cutoff,frozen) if frozen else cutoff
    unique={}
    for row in rows:
        if not row.get('resolvedAt') or row.get('count') is None: continue
        maturity,origin=iso(row['resolvedAt']),iso(row['cutoff'])
        if not origin<maturity<=at or (row['count']>=0 if action=='exit' else row['count']<=0): continue
        if not math.isfinite(row['count']) or not math.isfinite(row['benefit']): continue
        unique.setdefault((row['episode'],origin),(maturity,origin,row['episode'],row['count'],row['benefit']))
    groups=history_groups(sorted(unique.values()),history,target,at,coverage)
    weighted=weighted_groups(groups,15 if weighting=='decay' else None)
    evidence=sorted((origin,episode,count,benefit,weight) for (_,origin,episode,count,benefit),weight in weighted)
    result=dict(value=None,status='unsupported',score=None,decisionSteps=len(evidence),eligible=len(evidence))
    best=0.; candidates=[]
    for candidate in sorted({r[2] for r in evidence},reverse=action!='exit'):
        first={}
        for _,episode,count,benefit,weight in evidence:
            if (count<=candidate if action=='exit' else count>=candidate):
                first.setdefault(episode,benefit*weight)
        if len(first)<2:
            candidates.append((candidate,len(first),None,None)); continue
        score=math.fsum(first.values())
        strongest=max(first,key=first.get)
        residual=math.fsum(value for episode,value in first.items() if episode!=strongest)
        candidates.append((candidate,len(first),score,residual))
        if score<=0 or (action=='exit' and ranking!='plain' and residual<=0): continue
        objective=residual if ranking=='robust' else score
        if objective>best:
            best=objective
            result.update(value=candidate,status='calibrated',score=score,positions=len(first),scoreWithoutBestPosition=residual)
    result['candidates']=candidates
    return result


def ticker_setup(ticker):
    global TICKER, BARS, BASES, VALUES, RAW, CAL, ECOVER, ARCHIVED
    TICKER=ticker
    BARS=annual.replay.data[ticker]['rows']
    BASES=annual.baseline.read(f'{ticker}-baseline.json')['bots']
    primary=annual.baseline.read(f'{ticker}-251-session-results.json')
    risk=annual.baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows']
    RAW={}
    risk={iso(k):v for k,v in risk.items()}
    for origin,g in primary['counts'].items():
        at=iso(origin); r=risk[at]; measured=r['models']; den=0.; ratios=[]
        raw=None
        if r['volatilityCount'] is not None:
            den=math.fsum(measured[m]['fit']['fitFactor'] for m in SCOPE['volatilityModels'])
            raw=math.fsum(measured[m]['forecastVote']*measured[m]['fit']['fitFactor'] for m in SCOPE['volatilityModels'])
            ratios=[(measured[m]['forecastRisk']['referenceVariance']/measured[m]['forecast'])*measured[m]['fit']['fitFactor']
                    for m in SCOPE['volatilityModels'] if measured[m]['forecast']>0 and measured[m]['forecastRisk']['referenceVariance']>0]
        RAW[at]=dict(d=g['directionalCount'],s=g['investmentCount'],n=g['participating'],raw=raw,norm=r['volatilityCount'],
            varRatio=math.fsum(ratios)/den if den and len(ratios)==len(SCOPE['volatilityModels']) else None,
            votes=[(v['component'],v['contribution']) for v in g['votes']],later=g['kronosFutureContribution'],vol=measured)
    VALUES={}; CAL=None; ARCHIVED=None
    ECOVER=set(SCOPE['scoredSessions'])
    annual.baseline.enable_study_signals(BARS)


def price_coverage(lo,hi,extra=()):
    days=[b['session'] for b in BARS if lo.isoformat()<=b['session']<hi.isoformat()]
    return bool(days) and all(day in ECOVER or day in extra for day in days)


def compatible_prior(config, policy, training):
    """Admit recorded older cash-flow observations only when the original position policy and eligibility match."""
    global ARCHIVED
    if config['bot'] not in SCOPE['originalBotRoster'] or policy.entry!='original' or policy.omit or policy.kronos!='K2' or policy.directional_fit!='R30' or policy.directional_weight!='decay':
        return training
    source=ROOT.parent/'anniversary-count-study'/f'{TICKER}-61-session-results.json'
    if ARCHIVED is None:
        old=load(source)
        ARCHIVED=dict(counts={iso(k):v for k,v in old['counts'].items()},training=old['thresholdTraining'],
                      initial=old['initialization'],settings={k:v['base']['settings'] for k,v in old['bots'].items()})
    name=config['bot']+'/long'
    if name not in ARCHIVED['training'] or ARCHIVED['settings'][name]!=config['settings'] or config.get('allocation') is not None: return training
    if not ARCHIVED['initial'].get(name,{}).get('priorMarketOrigins'): return training
    days=[(iso(a['availableAfter']),b['session']) for a,b in zip(BARS,BARS[1:]) if b['session'].startswith('2025-11')]
    if not days or any(at not in ARCHIVED['counts'] for at,_ in days): return training
    training=dict(training,coverage=dict(training.get('coverage',{})))
    for action in ('exit','pyramid'):
        if action=='pyramid' and policy.target!='direction': continue
        if action=='exit' and policy.authorization!='original': continue
        agrees=True
        for at,_ in days:
            group=ARCHIVED['counts'][at]
            current,unified=group.get('directionalCount'),group.get('investmentCount')
            if current is None or unified is None or ((current<0)!=(unified<0) if action=='exit' else (current>0)!=(unified>0)):
                agrees=False;break
        if not agrees: continue
        earlier=[]
        for r in ARCHIVED['training'][name][action]:
            at=iso(r['cutoff'])
            if r['resolvedAt'][:10]>='2025-12-01' or at not in ARCHIVED['counts']: continue
            group=ARCHIVED['counts'][at]; old=group.get('directionalCount' if action=='exit' else 'investmentCount')
            if old!=r['count'] or group.get('investmentCount') is None: continue
            earlier.append(dict(r,episode='archive/'+r['episode'],count=group['investmentCount']))
        training[action]=earlier+training[action]
        training['coverage'][action]=[day for _,day in days]
    return training


def scores(policy, freeze=None):
    global CAL
    key=(policy.kronos,policy.directional_fit,policy.volatility_fit,policy.directional_weight,policy.volatility_weight,
         policy.signal,tuple(sorted(policy.omit)),freeze,policy.fit_window,policy.half_life)
    if key in VALUES: return VALUES[key]
    variation=policy.fit_window!=30 or policy.half_life!=15
    vary_d=variation or freeze is not None or policy.directional_fit!='R30' or policy.directional_weight!='decay'
    vary_v=variation or freeze is not None or policy.volatility_fit!='R30' or policy.volatility_weight!='decay' or policy.signal!='change'
    if vary_d or vary_v:
        if CAL is None: CAL=MarketEvidence(TICKER)
        other=CAL.scores(policy.directional_fit,policy.volatility_fit,policy.directional_weight,policy.volatility_weight,
                         policy.signal,policy.omit,policy.kronos,freeze,policy.fit_window,policy.half_life)
    else: other={}
    result={}
    for at,row in other.items():
        if at not in RAW and at[:10] < SCOPE['scoredSessions'][0]:
            result[at]=row
    omitted=set(policy.omit)
    for at,row in RAW.items():
        votes=[v for m,v in row['votes'] if m not in omitted]
        near=math.fsum(votes) if votes else None
        later=0. if policy.kronos=='K1' or 'kronos-mini.ohlc' in omitted else row['later']
        total=math.fsum((near or 0.,later)) if votes or later else None
        d=near if policy.kronos=='K3' else total
        v,n,ratio=row['raw'],row['norm'],row['varRatio']
        if omitted.intersection(SCOPE['volatilityModels']):
            selected=[row['vol'][m] for m in SCOPE['volatilityModels'] if m not in omitted]
            den=math.fsum(e['fit']['fitFactor'] for e in selected) if selected and all(
                e['status']=='complete' and e['fit'].get('fitFactor') is not None for e in selected) else 0.
            v=math.fsum(e['forecastVote']*e['fit']['fitFactor'] for e in selected) if den else None
            n=v/den if den else None
            ratio=math.fsum(e['forecastRisk']['referenceVariance']/e['forecast']*e['fit']['fitFactor'] for e in selected)/den if den and all(e['forecast']>0 for e in selected) else None
        alt=other.get(at,{})
        result[at]=dict(d=alt.get('d') if vary_d else d,s=alt.get('s') if vary_d else total,
                        n=alt.get('n',0) if vary_d else len(votes),raw=alt.get('raw') if vary_v else v,
                        norm=alt.get('norm') if vary_v else n,varRatio=alt.get('varRatio') if vary_v else ratio)
    if len(VALUES)>=20: VALUES.pop(next(iter(VALUES)))
    VALUES[key]=result
    return result


def end_after(day):
    return (date.fromisoformat(day)+timedelta(days=1)).isoformat()


def run_account(bot, engine, settings, policy, first, last, training=None, allocation=None, freeze=None, starting_capital=None):
    from app.python_models import trade_count
    dates=[day for day in SCOPE['scoredSessions'] if first<=day<=last]
    if not dates: raise ValueError('No scored sessions in the requested interval.')
    bars=[bar for bar in BARS if bar['session']<=dates[-1]]
    series=scores(policy,freeze)
    target_by_cutoff={iso(a['availableAfter']):b['session'] for a,b in zip(bars,bars[1:])}
    ctx={}
    training=training or {'exit':[],'pyramid':[],'entry':[]}
    def reading(cutoff,action):
        at=iso(cutoff); r=series.get(at,{})
        ctx.update(at=at,action=action,reading=r)
        return dict(directionalCount=r.get('d'),investmentCount=r.get('s'),participating=r.get('n',0),
                    countProjection=trade_count.COUNT_PROJECTION,decisionScope='add' if action.startswith('ADD') else 'position',
                    volatilityRaw=r.get('raw'),volatilityNormalized=r.get('norm'))

    def threshold(rows, action, evidence, target, at, history, weight, rank='reference'):
        converted=[]
        for row in rows:
            score=evidence(row)
            if score is not None: converted.append(dict(row,count=score))
        prior=training.get('coverage',{}).get(action,())
        return economic_threshold(converted,action,history,weight,rank,target,at,freeze,lambda lo,hi: price_coverage(lo,hi,prior))

    def economic_settings(settings, ignored, cutoff):
        at=iso(cutoff); r=series.get(at,{}); target=target_by_cutoff.get(at,at[:10])
        def vol(row,kind,sign):
            value=series.get(iso(row['cutoff']),{}).get(kind)
            return sign*value if value is not None else None
        def exit_evidence(row):
            v=vol(row,policy.exit_vol,policy.exit_sign)
            return row['count']+v if v is not None else None
        def in_regime(row,kind):
            v=series.get(iso(row['cutoff']),{}).get(kind)
            current=r.get(kind)
            return v is not None and current is not None and (v>0)-(v<0)==(current>0)-(current<0)
        erows=training['exit']; prows=training['pyramid']
        if policy.exit=='conditional': erows=[row for row in erows if in_regime(row,policy.exit_vol)]
        if policy.authorization=='conditional': prows=[row for row in prows if in_regime(row,policy.add_vol)]
        if policy.exit in ('original','protect'):
            exit_rule=dict(value=None,status='off',eligible=0,decisionSteps=0)
        elif policy.exit=='fixed':
            exit_rule=dict(value=-1.,status='manual',eligible=0,decisionSteps=0)
        else:
            exit_rule=threshold(erows,'exit',exit_evidence if policy.exit=='add' else lambda x:x['count'],target,at,
                                policy.exit_history,policy.exit_weight,policy.rank)
        if policy.authorization in ('original','raw','raw_gate'):
            pyramid=dict(value=0.,status='raw',eligible=0,decisionSteps=0)
        else:
            pyramid=threshold(prows,'pyramid',lambda x:x['count'],target,at,policy.add_history,policy.add_weight)
        gates={}
        for enabled,label,action,rows,kind,sign in (
            (policy.authorization in ('joint','raw_gate'),'volatilityPyramid','pyramid',prows,policy.add_vol,policy.add_sign),
            (policy.exit=='joint','volatilityExit','exit',erows,policy.exit_vol,policy.exit_sign),
            (policy.entry=='authorize','volatilityEntry','pyramid',training.get('entry',[]),policy.entry_vol,policy.entry_sign)):
            if not enabled: continue
            # Economic scorer thresholds are negative for exits, positive for adds/entry.
            orientation=-sign if action=='exit' else sign
            gate=threshold(rows,action,lambda row:vol(row,kind,orientation),target,at,policy.vol_history,policy.vol_weight)
            value=r.get(kind); x=orientation*value if value is not None else None
            passed=gate['value'] is not None and x is not None and (x<=gate['value'] if action=='exit' else x>=gate['value'])
            gates[label]=dict(gate,reading=x,passes=passed)
            if not passed and label in ('volatilityExit','volatilityPyramid'):
                rule=exit_rule if action=='exit' else pyramid
                rule.update(directionalThreshold=rule['value'],value=None,status='volatility_gate_closed')
        output=dict(exit=exit_rule,pyramid=pyramid,**gates)
        if exit_rule['status']=='calibrated': exit_rule['value']*=policy.exit_sensitivity
        if pyramid['status']=='calibrated': pyramid['value']*=policy.pyramid_sensitivity
        if policy.exit=='add':
            v=r.get(policy.exit_vol); d=r.get('d')
            output['exitEvidence']=d+policy.exit_sign*v if d is not None and v is not None else None
        ctx['thresholds']=output
        return output

    def investment(base,invested,pending,directional,sizing):
        r=ctx.get('reading',{}); v=r.get(policy.add_vol)
        if policy.target=='direction': adjusted=sizing
        elif policy.target in ('inverse_vol','inverse_var'):
            ratio=r.get('varRatio')
            adjusted=(sizing * ratio**((.5 if policy.target=='inverse_vol' else 1.)*policy.add_sign)
                      if sizing is not None and ratio is not None and ratio>0 else None)
        elif v is None or sizing is None: adjusted=None
        elif policy.target=='add': adjusted=max(0.,sizing+policy.volatility_strength*policy.add_sign*v)
        else: adjusted=max(0.,sizing)*max(0.,1+policy.volatility_strength*policy.add_sign*v)
        return annual.ORIGINAL_INVESTMENT_ADDITION(base,invested,pending,directional,adjusted)

    original_quantity=trade_count.confidence_quantity
    def entry_quantity(base,maximum,count,participating,side,**terms):
        if ctx.get('action') not in ('ENTER','SHORT') or policy.entry in ('original','direction'):
            return original_quantity(base,maximum,count,participating,side,**terms)
        raw=ctx.get('reading',{}).get(policy.entry_vol)
        v=policy.entry_sign*raw if raw is not None else None
        factor=None
        if policy.entry=='authorize':
            factor=float(ctx.get('thresholds',{}).get('volatilityEntry',{}).get('passes',False))
        elif v is not None:
            if policy.entry=='vol': factor=max(0.,1+v)
            elif count is not None and policy.entry=='add': factor=max(0.,1+count+v)
            elif count is not None and policy.entry=='multiply': factor=max(0.,1+count)*max(0.,1+v)
        result=original_quantity(base,maximum,factor-1 if factor is not None else None,participating,side,**terms)
        result.update(directionalCount=count,volatilityCount=raw,evidenceAvailable=v is not None)
        return result

    def management(d,**conditions):
        if policy.exit=='add':
            d=(conditions.get('thresholds') or {}).get('exitEvidence') if d is not None and d<0 else None
        if policy.exit=='protect' and ctx.get('priceProtection') and conditions.get('held') and conditions.get('can_manage'):
            return 'EXIT'
        return annual.ORIGINAL_CONFIDENCE_MANAGEMENT(d,**conditions)

    original_strategy=workbench_bots.strategy_for
    def protected_strategy(*args,**kwargs):
        cls=original_strategy(*args,**kwargs)
        observe=cls.observe_count_step
        def observe_price(self,row,signal_day,held,price,mandatory,eligible):
            old=self.invested_orders
            entry=next(iter(old),None) if held else None
            if ctx.get('position')!=entry:
                ctx.update(position=entry,high=price,low=price)
            ctx['high']=max(ctx.get('high',price),price); ctx['low']=min(ctx.get('low',price),price)
            v=series.get(iso(row['cutoff']),{}).get(policy.exit_vol)
            # A separate close-triggered trail. A wider band allows a larger adverse move.
            distance=(self.unit_n*self.settings_stop*max(0.,1+policy.exit_sign*v)
                      if v is not None and self.unit_n and held else None)
            ctx['priceProtection']=bool(distance is not None and ((held>0 and price<ctx['high']-distance)
                                                                   or (held<0 and price>ctx['low']+distance)))
            if distance is not None: row['experimentalTrailingDistance']=distance
            return observe(self,row,signal_day,held,price,mandatory,eligible)
        cls.settings_stop=float(settings.get('stopN',2))
        cls.observe_count_step=observe_price
        return cls

    config=annual.replay.BotSettings.model_validate(settings)
    policy_settings={**SCOPE['thresholds'],'pyramid':{**SCOPE['thresholds']['pyramid'],
                     'mode':'raw' if policy.authorization in ('original','raw','raw_gate') else 'adaptive'}}
    measure_start=annual.replay.manifest['scoredSessions']
    old_capital=annual.replay.manifest['startingCapital']
    if starting_capital is not None: annual.replay.manifest['startingCapital']=starting_capital
    old_stats={k:annual.replay.fill_data.get(k) for k in ('start','end','market')}
    annual.replay.manifest['scoredSessions']=dates
    annual.replay.fill_data.update(start=dates[0],end=end_after(dates[-1]),market=bars)
    try:
        trade_count.confidence_quantity=entry_quantity
        trade_count.investment_addition=investment
        trade_count.confidence_management=management
        trade_count.action_thresholds=economic_settings
        if policy.exit=='protect': workbench_bots.strategy_for=protected_strategy
        options=dict(settings=config)
        if allocation is not None: options['base_allocation_percent']=allocation
        elif bot in SCOPE['cashSizingStudyBots']: options['base_allocation_percent']=SCOPE['cashSizingStudyAllocation']*100
        result=annual.replay.simulate(engine,TICKER,dates[0],end_after(dates[-1]),count_at=reading,
                count_thresholds=policy_settings,action_opportunities=training,count_entries=policy.entry!='original',
                count_adds=policy.authorization!='original',count_exits=policy.exit!='original',**options)
        if result['brokerOrdersSubmitted'] or [r['session'] for r in result['decisions']]!=dates:
            raise ValueError('Simulation scope or order boundary mismatch')
        arm=annual.replay.stats(result,bars,result['decisions'])
        ops=annual.native_action_opportunities(result,bars)
        by_order={row.get('orderId'):row for row in result['decisions'] if row.get('orderId')}
        by_day={row['session']:row for row in bars}
        entries=[]
        for trade in arm['completedTrades']:
            fill=trade['open']; step=by_order.get(fill['orderId'],{})
            amount=step.get('baseInvestment'); cutoff=step.get('cutoff')
            if amount and cutoff:
                entries.append(dict(episode=fill['orderId'],cutoff=cutoff,resolvedAt=by_day[trade['closes'][-1]['session']]['availableAfter'],
                                    count=0.,benefit=trade['pnl']/amount))
        ops['entry']=entries
        return arm,ops
    finally:
        trade_count.confidence_quantity=original_quantity
        trade_count.investment_addition=annual.ORIGINAL_INVESTMENT_ADDITION
        trade_count.confidence_management=annual.ORIGINAL_CONFIDENCE_MANAGEMENT
        trade_count.action_thresholds=annual.action_thresholds
        workbench_bots.strategy_for=original_strategy
        annual.replay.manifest['scoredSessions']=measure_start
        annual.replay.manifest['startingCapital']=old_capital
        annual.replay.fill_data.update(old_stats)
