# Entity: Trading
# Relationship: Evolves compatible strategy settings on earlier annual candles and validates frozen Pareto candidates in subsequent periods.

import copy
import math
import os
import random
from dataclasses import asdict, replace
from statistics import median

import optimization_runs as runs
from annual_ablation import ROOT, SCOPE, load, save
from app.python_models.indicator_bot_rules import TEMPLATES, StrategyRules
from app.python_models.daily_strategy_rules import DAILY_LENGTH_BOUNDS, DAILY_RULES, FIXED_LOOKBACK_RULES
from policy_experiments import Policy, stable_id
from research_evidence import iso
import robustness
import strategy_switching

OUTPUT=ROOT/'evolution'
SEED=443
PARENTS=12
OFFSPRING=12
GENERATIONS=4
FOLDS=[('2026-05-29','2026-06-01','2026-08-31'),('2026-08-31','2026-09-01','2026-11-30')]
CLASSES=('original','original_count','composed','composed_count')


def genome(config, policy, lineage, *, composed=False):
    category=('composed' if composed else 'original')+('_count' if policy.effective()!=Policy().effective() else '')
    return dict(id=stable_id([runs.configuration_id(config),policy.effective()]),strategy=config,policy=asdict(policy),
                category=category,parents=lineage)


def metric_vector(result, cpu, requests):
    values=list(result['monthlyPnl'].values())
    return (result['accountReturn'],result.get('returnOnGrossCommitted') or 0.,-result['drawdown'],
            sum(x>0 for x in values)/len(values) if values else 0.)


def dominates(a,b):
    return all(x>=y for x,y in zip(a,b)) and any(x>y for x,y in zip(a,b))


def fronts(items):
    remaining=list(items)
    while remaining:
        front=[r for r in remaining if not any(dominates(other['objectives'],r['objectives']) for other in remaining)]
        yield front
        ids={r['genome']['id'] for r in front}
        remaining=[r for r in remaining if r['genome']['id'] not in ids]


def select_parents(records, size=PARENTS, *, include_zero_fills=False):
    active=[r for r in records if include_zero_fills or r['result']['fills']>0]
    pool=[]
    for front in fronts(active):
        if len(pool)+len(front)<=size:
            pool.extend(front)
        else:
            distance={r['genome']['id']:0. for r in front}
            for k in range(len(front[0]['objectives'])):
                order=sorted(front,key=lambda r:r['objectives'][k])
                spread=order[-1]['objectives'][k]-order[0]['objectives'][k]
                if not spread: continue
                distance[order[0]['genome']['id']]=distance[order[-1]['genome']['id']]=math.inf
                for i in range(1,len(order)-1):
                    distance[order[i]['genome']['id']]+=(order[i+1]['objectives'][k]-order[i-1]['objectives'][k])/spread
            pool.extend(sorted(front,key=lambda r:(-distance[r['genome']['id']],r['genome']['id']))[:size-len(pool)])
        if len(pool)==size: break
    return pool


def design_space(definition):
    e=definition['evolution']; bot=definition['bot']
    if definition.get('screenSurvivors'):
        return {**definition['alternatives'],'sourceReceipt':list(definition['screenSurvivors'])}
    space={**definition['alternatives'],**({'forecastRoster':['studied','reduced']} if e.get('rosterOmissions') else {}),'baseBot':list(dict.fromkeys([bot,*e.get('baseBots',[])])),
            'entrySource':list(dict.fromkeys([None,*e['entrySources']])),
            'exitSource':list(dict.fromkeys([None,*e['exitSources']])),
            'entryLength':[None,*e['entryLengths']], 'exitLength':[None,*e['exitLengths']],
            'allocation':[None,*e.get('allocations',[])],'stopMultiple':[None,*e.get('stopMultiples',[])]}
    for key, values in (e.get('parameterAlternatives') or {}).items():
        options=values if e.get('algorithmVersion') == 2 else [None,*values]
        space['param:'+key]=list(dict.fromkeys(options))
    return space


def assemble(definition,genes,parents):
    policy=Policy(**{**definition.get('seedPolicy',{}),**{k:genes[k] for k in definition['alternatives']}})
    if 'sourceReceipt' in genes:
        source=definition['screenSurvivors'][genes['sourceReceipt']]
        g=genome(copy.deepcopy(source['strategy']),policy,parents,composed=source['composed'])
        return dict(g,genes={**genes,'baseBot':source['baseBot']})
    evolution=definition.get('evolution') or {}
    declared_parameters=bool(evolution.get('parameterAlternatives') or evolution.get('parameterValues'))
    contract_bot=definition['bot']
    templates=definition.get('strategyTemplates') or {}
    def baseline(bot):
        if bot in templates:
            return dict(bot=bot,engine='custom_indicator',settings={'strategy':templates[bot]},allocation=None,
                        strategyVersion=(definition.get('strategyVersions') or {}).get(bot,1))
        return default_frog() if bot=='frogtrader' else runs.baseline_config(bot)
    bot=genes['baseBot']; config=copy.deepcopy(baseline(bot))
    if declared_parameters and (bot!=contract_bot or
            genes.get('entrySource') or genes.get('exitSource') or
            genes.get('entryLength') is not None or genes.get('exitLength') is not None or
            genes.get('stopMultiple') is not None):
        return None
    if genes.get('forecastRoster')=='reduced':
        policy=recipe({**asdict(policy),'omit':sorted(set(policy.omit)|set(definition['evolution']['rosterOmissions']))})
    rules=as_rules(config); changed=False
    for role in ('entry','exit'):
        source=genes[role+'Source'] or bot; length=genes[role+'Length']
        if source==bot and length is None: continue
        donor=as_rules(baseline(source))
        if not rules or not donor or not donor.get(role,{}).get('rules'): return None
        group=copy.deepcopy(donor[role])
        if length is not None:
            rule=group['rules'][0]
            lengths={'ema','sma','donchian','rsi','bands','obv'}|(DAILY_RULES.keys()-FIXED_LOOKBACK_RULES)
            smallest,largest=DAILY_LENGTH_BOUNDS.get(rule['indicator'],(2,120))
            if rule['indicator'] not in lengths or length<=rule.get('fastLength',0) or not smallest<=length<=largest:
                return None
            rule['length']=length
        if group!=rules[role]:
            rules[role]=group; changed=True
    if genes['stopMultiple'] is not None:
        if not rules and bot!='channel_20_10': return None
        config['settings']['stopN']=genes['stopMultiple']
        if rules and rules.get('atrStop') is not True:
            rules['atrStop']=True
            changed=True
    parameter_values={}
    if declared_parameters:
        from app.python_models.indicator_bot_rules import (
            apply_setting_parameters, apply_template_parameters, default_parameter_values,
        )
        template=templates.get(contract_bot)
        parameter_values=default_parameter_values(contract_bot, template)
        parameter_values.update(evolution.get('parameterValues') or {})
        parameter_values.update({key[6:]:value for key,value in genes.items()
                                 if key.startswith('param:') and value is not None})
        try:
            if contract_bot in TEMPLATES or template is not None:
                rules=apply_template_parameters(contract_bot,rules or TEMPLATES[contract_bot]['template'],
                                                parameter_values,template=template).model_dump(mode='json')
            else:
                config['settings']=apply_setting_parameters(contract_bot,config['settings'],parameter_values)
            changed=True
        except (ValueError,KeyError,IndexError,TypeError):
            return None
    if changed:
        if not declared_parameters:
            if bot in SCOPE['cashSizingStudyBots']: config['allocation']=SCOPE['cashSizingStudyAllocation']*100
            config.update(bot=bot if bot in templates or bot=='frogtrader' else 'evolved',engine='custom_indicator')
        if contract_bot in TEMPLATES or contract_bot in templates or not declared_parameters:
            config['settings']['strategy']=StrategyRules.model_validate(rules).model_dump(mode='json')
    if genes['allocation'] is not None: config['allocation']=genes['allocation']
    g=genome(config,policy,parents,composed=changed or genes['allocation'] is not None or genes['stopMultiple'] is not None)
    if declared_parameters:
        g['parameters']=parameter_values
    if definition.get('periodMode')=='bot_only':
        g['id']=stable_id([bot,g['id']])
    return dict(g,genes=genes)


def selectable(records,objectives,limits):
    ranked=[]
    for row in records:
        if row.get('status')!='completed': continue
        review=row.get('eligibility')
        if row.get('controlBaseline') or (review and not (
                review['eligibleForValidation'] or review['status']=='baseline_eligible')):
            continue
        m=row['metrics']
        if any(m.get(k) is None or not math.isfinite(m[k]) for k in {*objectives,*limits}): continue
        if any((lo is not None and m[k]<lo) or (hi is not None and m[k]>hi) for k,(lo,hi) in limits.items()): continue
        ranked.append(dict(row,objectives=[m[k] if sense=='max' else -m[k] for k,sense in objectives.items()]))
    return ranked


def tpe_population(definition,generation,records,count):
    """Fit TPE to the completed saved trials and propose the next distinct parameter mixes."""
    from itertools import islice, product
    from math import isfinite
    from optuna import create_study
    from optuna.distributions import CategoricalDistribution
    from optuna.samplers import TPESampler
    from optuna.trial import TrialState, create_trial

    options=definition['evolution']
    domains={f'param:{key}':values for key,values in options['parameterAlternatives'].items()}
    distributions={key:CategoricalDistribution(values) for key,values in domains.items()}
    objectives=definition['objectives']
    study=create_study(directions=[direction+'imize' for direction in objectives.values()],sampler=TPESampler(seed=options['seed']+generation))
    seen=set()
    for record in records:
        genes=record.get('genome',{}).get('genes',{})
        if any(genes.get(key) not in values for key,values in domains.items()):continue
        parameters={key:genes[key] for key in domains}
        point=tuple(parameters.values())
        if point in seen:continue
        seen.add(point)
        scores=[(record.get('metrics') or {}).get(key) for key in objectives]
        if record['status']=='completed' and all(isinstance(value,(int,float)) and isfinite(value) for value in scores):
            study.add_trial(create_trial(params=parameters,distributions=distributions,values=scores))
    base={key:values[0] for key,values in design_space(definition).items()}
    children=[]
    def admit(parameters):
        point=tuple(parameters[key] for key in domains)
        if point in seen:return
        seen.add(point)
        if child:=assemble(definition,{**base,**parameters},[]):
            children.append(child)

    for _ in range(max(32,count*12)):
        if len(children)>=count:break
        trial=study.ask(fixed_distributions=distributions)
        admit(trial.params)
        # These candidates have no result yet. Never pass a guessed score back to TPE.
        study.tell(trial,state=TrialState.FAIL)
    for point in islice(product(*domains.values()),max(128,count*32)):
        if len(children)>=count:break
        admit(dict(zip(domains,point)))
    return children


def next_population(definition,generation,records,count):
    """Sample the declared space without constructing its Cartesian product."""
    space=design_space(definition)
    base={k:v[0] for k,v in space.items()}
    options=definition['evolution']
    if not generation and options.get('algorithmVersion') == 2 and options.get('parameterAlternatives'):
        from app.python_models.indicator_bot_rules import parameter_seed
        base.update({'param:'+key:value for key,value in parameter_seed(
            definition['bot'],options.get('parameterValues') or {},options['parameterAlternatives'],
            (definition.get('strategyTemplates') or {}).get(definition['bot'])).items()})
    if definition.get('screenSurvivors'):
        seeds=[dict(base,sourceReceipt=key) for key in space['sourceReceipt']]
        return breed_population(definition,space,seeds,generation,records,count,
                                lambda genes,parents:assemble(definition,genes,parents))
    seeds=[]
    # Seed all permitted reference families before random exploration; no performance ranking across future bars.
    for source in space['exitSource']:
        for auth in space.get('authorization',[None]):
            for bot in definition.get('trainingSeedOrder',space['baseBot']):
                genes=dict(base,exitSource=source,baseBot=bot)
                if auth is not None: genes['authorization']=auth
                seeds.append(genes)
    return breed_population(definition,space,seeds,generation,records,count,
                            lambda genes,parents:assemble(definition,genes,parents))


def breed_population(definition,space,seeds,generation,records,count,build):
    e=definition['evolution']
    rng=random.Random(f"{e['seed']}/{definition['ticker']}/{generation}")
    # Only completed training observations may steer the next generation.
    # Validation rows remain readable evidence and never enter this mating pool.
    training=[row for row in records if row.get('phase','training')=='training']
    prior=selectable(training,definition['objectives'],definition['limits'])
    pool=select_parents(prior,e['population'],include_zero_fills=True)
    if generation and not pool: return []
    seen={r['genome']['id'] for r in training}; children=[]

    def tournament():
        sample=rng.sample(pool,min(len(pool),e['tournament']))
        return select_parents(sample,1,include_zero_fills=True)[0]['genome']
    for attempt in range(max(40,count*40)):
        lineage=[]
        if not generation and attempt<len(seeds):
            genes=seeds[attempt]
        elif pool:
            a=tournament(); genes=dict(a['genes']);lineage=[a['id']]
            if rng.random()<e['crossover']:
                b=tournament();lineage.append(b['id'])
                for k in space:
                    if rng.random()<.5: genes[k]=b['genes'][k]
            for k,options in space.items():
                if len(options)>1 and rng.random()<e['mutation']: genes[k]=rng.choice(options)
        else: genes={k:rng.choice(options) for k,options in space.items()}
        g=build(genes,lineage)
        if g and g['id'] not in seen:
            children.append(g);seen.add(g['id'])
            if len(children)==count: break
    return children


def next_portfolio_population(definition,pinned,generation,records,count):
    """Vary ticker membership, evaluated configurations and capital weights with the same selector."""
    by_receipt={}
    for row in pinned:
        if row['phase']!='training' or row['metrics']['pnl']<=0 or not row['eligibility']['eligibleForValidation']:
            raise ValueError('Portfolio genes require a profitable, matched Count training receipt.')
        by_receipt[row['receiptId']]=row
    weights=definition['weightPercents']
    if len({row['ticker'] for row in by_receipt.values()})<2 or not weights or any(type(w) is not int or not 0<w<100 for w in weights):
        raise ValueError('Portfolio search needs multiple markets and explicit integer capital weights.')
    space={receipt:[None,*sorted(set(weights))] for receipt in sorted(by_receipt)}

    def build(genes,parents):
        selected=[(key,weight) for key,weight in sorted(genes.items()) if weight is not None]
        if (not 2<=len(selected)<=5 or sum(weight for _,weight in selected)>100
                or len({by_receipt[key]['ticker'] for key,_ in selected})<2):
            return None
        members=[dict(by_receipt[key],weight=weight/100) for key,weight in selected]
        return dict(id=stable_id(selected),genes=genes,parents=parents,category='portfolio_count',members=members)

    training=[row for row in records if row.get('phase')=='training']
    seeds=[]
    weight=min(weights)
    ordered=list(by_receipt)
    for i,key in enumerate(ordered):
        other=next((peer for peer in ordered[i+1:]+ordered[:i] if by_receipt[peer]['ticker']!=by_receipt[key]['ticker']),None)
        if other:
            seeds.append(dict.fromkeys(space)|{key:weight,other:weight})
    return breed_population(dict(definition,ticker='portfolio'),space,seeds,generation,training,count,build)


def recipe(row):
    return Policy(**dict(row,omit=tuple(row.get('omit',()))))


def as_rules(config):
    settings=config['settings']
    if config['engine']=='frogtrader':
        rules=copy.deepcopy(TEMPLATES['donchian_breakout']['template'])
        rules['entry']['rules'][0]['length']=settings.get('donchianEntryLength',20)
        rules['exit']['rules'][0]['length']=settings.get('donchianExitLength',10)
        return rules
    rules=settings.get('strategy') or TEMPLATES.get(config['engine'],{}).get('template')
    return copy.deepcopy(rules) if isinstance(rules,dict) else None


def default_frog():
    settings=runs.annual.replay.BotSettings().model_dump(mode='json')
    return dict(bot='frogtrader',engine='frogtrader',settings=settings,allocation=None)


def crossover(a,b,rng, *, locked_strategy=False):
    first=copy.deepcopy(a['strategy']); second=b['strategy']
    if locked_strategy:
        return first
    entry=as_rules(first); exit_rules=as_rules(second)
    if entry and exit_rules and exit_rules.get('exit',{}).get('rules'):
        entry['exit']=copy.deepcopy(exit_rules['exit'])
        first['engine']='custom_indicator'
        first['settings']['strategy']=StrategyRules.model_validate(entry).model_dump(mode='json')
        if first['allocation'] is None and first['bot'] in SCOPE['cashSizingStudyBots']:
            first['allocation']=SCOPE['cashSizingStudyAllocation']*100
        first['bot']='evolved'
    elif first['engine'] != second['engine']:
        return None
    return first


def mutate(config,rng, *, locked_strategy=False):
    if locked_strategy:
        return
    settings=config['settings']; rules=as_rules(config); engine=config['engine']
    choices=[]
    if rules:
        for role in ('entry','exit'):
            for row in rules.get(role,{}).get('rules',[]):
                if row['indicator'].startswith('study_'): continue
                # These study fields are used by the original indicator implementation.
                if row['indicator'] in ('sma','ema','rsi','donchian','bands','adx','obv'):
                    choices.append((row,'length',max(2,1+row.get('fastLength',0)),120))
        choices.extend([(settings,'unitRiskPercent',.1,5.)] if engine in TEMPLATES else [])
    elif engine=='supertrend_long':
        choices.extend([(settings,'trendLength',2,60),(settings,'trendMultiplier',.25,12.)])
    elif engine=='frogtrader':
        choices.extend([(settings,'donchianEntryLength',2,120),(settings,'donchianExitLength',2,120),
                        (settings,'unitRiskPercent',.1,5.),(settings,'atrLength',2,60)])
        if settings.get('frogAtrStop'): choices.append((settings,'stopN',.25,10.))
    elif engine=='channel_20_10':
        choices.extend([(settings,'atrLength',2,60),(settings,'unitRiskPercent',.1,5.),(settings,'stopN',.25,10.)])
    if rules and (not choices or rng.random()<.25):
        rules['atrStop']=not bool(rules.get('atrStop'))
    elif choices:
        owner,key,lo,hi=rng.choice(choices)
        before=owner.get(key,20)
        after=max(lo,min(hi,before*rng.choice((.75,1.25))))
        owner[key]=round(after) if type(before) is int else round(after,5)
    if rules: settings['strategy']=StrategyRules.model_validate(rules).model_dump(mode='json')
    if engine=='frogtrader' and rng.random()<.2: settings['frogAtrStop']=not settings.get('frogAtrStop',False)
    config['settings']=runs.annual.replay.BotSettings.model_validate(settings).model_dump(mode='json')


def training_costs(ticker, end):
    result={}
    for model in SCOPE['models']+SCOPE['volatilityModels']:
        readings=[]
        with (ROOT/'forecasts'/f'{ticker}-{model}.jsonl').open() as stream:
            import json
            for line in stream:
                row=json.loads(line)
                if row['studyIssue'][:10]<=end and row.get('cpuSeconds') is not None:
                    readings.append(row['cpuSeconds'])
        result[model]=median(readings) if readings else None
    return result


def evaluate(g,first,last,stage,costs,freeze=None,seed_arm=None):
    cfg=g['strategy']; policy=recipe(g['policy'])
    if seed_arm is not None:
        score=runs.scoped_score(seed_arm,first,last)
        evidence=f'{runs.engine.TICKER}/{cfg["bot"]}/long/{seed_arm.get("mode","base")}'
    else:
        record=runs.extended_result(cfg,policy,first,last,freeze=freeze,stage=stage)
        score=record['result']; evidence=record['id']
    active=policy.active(); models=[]
    if 'kronos' in active: models.extend(SCOPE['models'])
    if 'volatility_fit' in active: models.extend(SCOPE['volatilityModels'])
    models=[m for m in models if m not in policy.omit]
    cpu=math.fsum(costs[m] for m in models if costs.get(m) is not None and m not in ('llm.direction_sequence','jev.direction_sequence'))
    remote=sum(m in ('llm.direction_sequence','jev.direction_sequence') for m in models)
    return dict(genome=g,result=score,evidence=evidence,objectives=metric_vector(score,cpu,remote),
                localCpuSecondsPerCutoff=cpu,externalModelRequestsPerCutoff=remote,
                unmeasuredCpu=[m for m in models if costs.get(m) is None],window=[first,last])


def run_fold(ticker,fold):
    train_end,start,end=fold
    directory=OUTPUT/ticker/start
    finished=directory/'validation.json'
    if finished.exists() and (directory/'switching.json').exists(): return load(finished)
    rng=random.Random(f'{SEED}.{ticker}.{start}')
    costs=training_costs(ticker,train_end)
    primary=runs.annual.baseline.read(f'{ticker}-251-session-results.json')
    population={}; known_modes=runs.reference_modes()
    shortlist=load(ROOT/'count-first'/f'frozen-{train_end}.json')['settings']
    for mode in shortlist:
        if mode.startswith('vol_entry__'):
            known_modes[mode]=replace(known_modes[mode.removeprefix('vol_entry__')],entry='vol',entry_vol='norm',entry_sign=1)
    allowed=[known_modes[m] for m in shortlist]
    # Every original competes with the same training-selected policy shortlist in this fold.
    for bot in SCOPE['botRoster']:
        cfg=runs.baseline_config(bot)
        arms=dict(primary['bots'][bot+'/long']); raw=genome(cfg,Policy(),[])
        extra=ROOT/'count-first'/ticker/f'{bot}.json.gz'
        if extra.exists(): arms.update(load(extra)['arms'])
        population[raw['id']]=evaluate(raw,runs.FIRST,train_end,'evolution-training',costs,seed_arm=arms['base'])
        for mode in shortlist:
            if mode=='base': continue
            arm=arms[mode]
            g=genome(cfg,known_modes[mode],[])
            population[g['id']]=evaluate(g,runs.FIRST,train_end,'evolution-training',costs,seed_arm=arm)
    frog=default_frog()
    for p in allowed:
        g=genome(frog,p,['verified-donchian-reference'],composed=True)
        population[g['id']]=evaluate(g,runs.FIRST,train_end,'evolution-training',costs)
    originals=[r['genome'] for r in population.values() if as_rules(r['genome']['strategy'])]
    for _ in range(6):
        a,b=rng.sample(originals,2); cfg=crossover(a,b,rng)
        if cfg is None: continue
        mutate(cfg,rng)
        g=genome(cfg,recipe(a['policy']),[a['id'],b['id']],composed=True)
        if g['id'] not in population:
            population[g['id']]=evaluate(g,runs.FIRST,train_end,'evolution-training',costs)
    seed_ids=list(population)
    save(directory/'seed-sources.json',dict(ticker=ticker,trainEnd=train_end,commonPolicies=shortlist,
         examinedBenchmarks=SCOPE['botRoster'],seeds=seed_ids,profileScope='Internal chronological research'))
    frontier_history=[]; stagnant=0; variations=0
    for generation in range(GENERATIONS+1):
        active=[r for r in population.values() if r['result']['fills']>0]
        frontier=next(fronts(active),[])
        frontier_values={tuple(r['objectives']) for r in frontier}
        if frontier_history and frontier_values==frontier_history[-1]: stagnant+=1
        else: stagnant=0
        frontier_history.append(frontier_values)
        save(directory/f'generation-{generation:02d}.json.gz',dict(ticker=ticker,trainingThrough=train_end,
             generation=generation,seed=SEED,seedIds=seed_ids,distinctCandidates=len(population),records=list(population.values()),
             pareto=[r['genome']['id'] for r in frontier],stagnation=stagnant))
        if generation==GENERATIONS or stagnant>=2 or not active: break
        parents=select_parents(active); new=0
        for attempt in range(OFFSPRING*8):
            if new==OFFSPRING: break
            a,b=(rng.choice(parents)['genome'] for _ in range(2))
            cfg=crossover(a,b,rng)
            if cfg is None: continue
            mutate(cfg,rng)
            p=recipe(rng.choice((a,b))['policy']) if rng.random()<.75 else rng.choice(allowed)
            if rng.random()<.25: cfg['allocation']=rng.choice((None,SCOPE['cashSizingStudyAllocation']*100))
            g=genome(cfg,p,[a['id'],b['id']],composed=True)
            if g['id'] in population: continue
            population[g['id']]=evaluate(g,runs.FIRST,train_end,'evolution-training',costs); new+=1;variations+=1
        if not new: break
    # Select all four challengers from training before reading any validation results.
    frozen={}; switching_candidates={}
    for cls in CLASSES:
        entries=[r for r in population.values() if r['genome']['category']==cls and r['result']['fills']>0]
        pareto=next(fronts(entries),[])
        if pareto:
            finalists=sorted(pareto,key=lambda r:(-r['result']['netPnl'],r['genome']['id']))[:2]
            for r in finalists:
                switching_candidates[r['genome']['id']]=r
                region=robustness.neighbors(r,train_end,directory)
                r['region']=dict(medianPnl=region['medianPnl'],lowerQuartilePnl=region['lowerQuartilePnl'],
                                 worstDrawdown=region['worstDrawdown'],source=f"regions/{r['genome']['id']}.json")
            frozen[cls]=max(finalists,key=lambda r:(r['region']['medianPnl'],r['region']['lowerQuartilePnl'],
                              r['result'].get('returnOnGrossCommitted') or 0,-r['region']['worstDrawdown'],r['genome']['id']))
    save(directory/'frozen-selection.json',dict(ticker=ticker,trainEnd=train_end,validation=[start,end],candidates=frozen))
    freeze=next(iso(b['availableAfter']) for b in runs.engine.BARS if b['session']==train_end)
    validations={cls:evaluate(r['genome'],start,end,'walk-forward-validation',costs,freeze=freeze) for cls,r in frozen.items()}
    robustness.value_controls(frozen,start,end,freeze,directory)
    summary=dict(ticker=ticker,trainEnd=train_end,validation=[start,end],count=len(population),offspring=variations,
                 classes=validations,chronology='Internal walk-forward comparison on previously examined history')
    save(finished,summary)
    strategy_switching.evaluate(frozen,list(switching_candidates.values()),ticker,start,end,train_end,directory)
    return summary


def main():
    for ticker in SCOPE['symbols']:
        runs.engine.ticker_setup(ticker)
        folds=[run_fold(ticker,fold) for fold in FOLDS]
        common=set.intersection(*(set(f['classes']) for f in folds))
        performance={}
        for kind in sorted(common):
            observations=[f['classes'][kind]['result'] for f in folds]
            performance[kind]=dict(netReturn=math.prod(1+x['accountReturn'] for x in observations)-1,
                                   fills=sum(x['fills'] for x in observations),
                                   maximumFoldDrawdown=max(x['drawdown'] for x in observations))
        eligible=[k for k,v in performance.items() if v['netReturn']>0 and v['fills']>0]
        chosen=max(eligible,key=lambda k:(performance[k]['netReturn'],-performance[k]['maximumFoldDrawdown'],k)) if eligible else None
        # The selected family uses its last independently frozen genome. Future paper validation remains untouched.
        candidate=folds[-1]['classes'][chosen] if chosen else None
        full_year=None
        if candidate:
            g=candidate['genome']; cfg=g['strategy']; p=recipe(g['policy'])
            assert not p.omit
            full_year=runs.extended_result(cfg,p,runs.FIRST,runs.LAST,stage='profile-annual-verification')
        save(OUTPUT/f'frogtrader-{ticker}.json',dict(ticker=ticker,profile=candidate,category=chosen,
            status='candidate_for_forward_paper_validation' if chosen else 'no_qualified_trade',
            familyResults=performance,folds=[f['validation'] for f in folds],productionDefaultChanged=False,
            annualPerformance=full_year['result'] if full_year else None,annualReceipt=full_year['id'] if full_year else None,
            directionalRoster=SCOPE['models'],volatilityRoster=SCOPE['volatilityModels'],calibrationThrough=runs.LAST,
            sharpeAndDSR='annual-research.sqlite: sharpe joined to trial by the annual receipt ID. Trial-count estimates evolve as the search completes.',
            parameterNeighborhood=(runs.load(OUTPUT/ticker/FOLDS[-1][1]/'regions'/(candidate['genome']['id']+'.json')) if candidate else None),
            paperAuthorization='Requires owner approval and a verified, compatible pinned Trader paper execution.',
            note='Fold returns are returns of the frozen selection procedure. Selecting a family across those folds is research selection and needs later forward validation.'))
        save(OUTPUT/'progress.json',dict(ticker=ticker,stage='profile_saved',pid=os.getpid()))
    save(OUTPUT/'progress.json',dict(stage='complete',markets=SCOPE['symbols']))


if __name__=='__main__': main()
