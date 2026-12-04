# Entity: Trading
# Relationship: Replays archived reversal agreement and per-bot economic exits against the same annual raw pyramiding controls.

import argparse
from collections import Counter
from math import fsum, isclose, isfinite
from time import perf_counter

import numpy as np

from app.python_models.forecast_features import make_example
from app.python_models.quant_study_policy import adverse_closing_quantile, position_reversal
from app.python_models.trade_count import COUNT_PROJECTION, native_action_opportunities
from app.python_models.workbench_bots import BotSettings, true_range_average

import exit_count_study as previous
import optimization_runs as evaluator
import top_pyramid_cases as lab


a, annual = lab.ablation, lab.annual
OUT = lab.FOLLOWUP/'bot-relative-exits'
ARCHIVED_CONTROL = previous.OUT/'project-receipts.json.gz'
REVERSALS = ('logistic.reversal','catboost.reversal','randomforest.reversal','extratrees.reversal')
QUANTILES = ('chronos2.sequence','bolt.sequence','timesfm.sequence')
OMIT = (*lab.plans()['weakDirectional'],*REVERSALS)
RAW = evaluator.Policy(authorization='raw',kronos='K3')
ADAPTIVE = evaluator.Policy(authorization='raw',kronos='K3',exit='adaptive')


def scan_market(ticker):
    bars=annual.replay.data[ticker]['rows']
    sessions=set(lab.SESSIONS)
    origins={annual.timestamp(bar['availableAfter']):i for i,bar in enumerate(bars[:-1])
             if bars[i+1]['session'] in sessions}
    evidence={at.isoformat():dict(close=bars[i]['close'],probabilities={},quantiles={}) for at,i in origins.items()}
    dataset={f'{ticker}/1Day':dict(rows=bars,slot=np.arange(len(bars)),
        available=np.array([annual.timestamp(b['availableAfter']).timestamp() for b in bars]),
        **{name:np.array([b[name] for b in bars]) for name in ('open','high','low','close','volume')})}
    labels={}
    for at,i in origins.items():
        current, prior=bars[i]['close'],bars[i-8]['close']
        trend=int(current>prior)-int(current<prior)
        evidence[at.isoformat()]['trend']=trend
        if trend:
            outcome=make_example(dataset,ticker,'1Day',i,1)['targets']['reversal']
            labels[at]=outcome
    observations={model:[] for model in REVERSALS}
    for model in REVERSALS:
        for at,day,settled,row in previous.saved_forecasts(ticker,model,bars,origins):
            probability=row['native']['value'][1]
            if not isfinite(probability) or not 0<=probability<=1:
                continue
            evidence[at.isoformat()]['probabilities'][model]=probability
            if at in labels:
                observations[model].append(dict(date=day,settled=settled.isoformat(),probability=probability,actual=labels[at]))
    for model in QUANTILES:
        for at,_,_,row in previous.saved_forecasts(ticker,model,bars,origins):
            quantiles=row['native']['detail']['nativeOutput']['quantiles']
            lower,upper=quantiles['0.1'][0],quantiles['0.9'][0]
            if isfinite(lower) and isfinite(upper) and 0<lower<=upper:
                evidence[at.isoformat()]['quantiles'][model]=(lower,upper)
    volatility=a.load(lab.STUDY/f'{ticker}-volatility-count-active-ledger.json')['rows']
    for cutoff,row in volatility.items():
        at=annual.timestamp(cutoff)
        if at not in origins:
            continue
        if row['target']!=bars[origins[at]+1]['session'] or annual.timestamp(row['asOf'])!=at:
            raise ValueError('Saved volatility forecast and execution dates disagree.')
        pair=[row['models'].get(model,{}) for model in previous.PAIR]
        if all(model.get('status')=='complete' and model['fit']['fitFactor'] is not None for model in pair):
            evidence[at.isoformat()]['expansion']=all(model['forecastVote']==-1 for model in pair)
    return evidence,observations


def prepare():
    path=OUT/'evidence.json.gz'
    if path.exists():
        return a.load(path)
    pooled={model:[] for model in REVERSALS}
    markets={}
    for ticker in a.SCOPE['symbols']:
        markets[ticker],items=scan_market(ticker)
        for model,obs in items.items():
            pooled[model].extend(obs)
    fits={model:previous.calibration(obs) for model,obs in pooled.items()}
    sparse=Counter()
    for days in markets.values():
        for data in days.values():
            if data['trend']==1:
                sparse[sum(p>.5 for p in data['probabilities'].values())]+=1
    evidence=dict(markets=markets,fits=fits,sparseLongVotes=dict(sparse))
    a.save(path,evidence)
    a.save(OUT/'plan.json',dict(cases=lab.plans()['cases'],period=[lab.SESSIONS[0],lab.SESSIONS[-1]],
        omitted=OMIT,rawKronos='K3',reversalModels=REVERSALS,quantileModels=QUANTILES,
        calibrationThrough=previous.CALIBRATION_END,controls='Full-roster raw control receipts from the paired Exit Count study.',
        entry='Original bot sizing, held fixed.',
        reversal='At least two distinct adverse reversal classifier votes. Cutoffs use the same December–January balanced-accuracy calibration per model. The old 0.5 vote overlap is reported separately.',
        quantile='All three retained terminal closing tails cross the bot’s Wilder ATR times stopN risk line, and both GARCH models expand or Logistic Reversal votes against the position.',
        economic='Existing per-bot adaptive exit rank. Training comes from mature positions of that exact raw-pyramid control. Test full and reduced rosters separately.',
        convergence='An exit must pass the full-roster bot’s existing adaptive threshold and get at least two calibrated reversal votes at the same cutoff.',
        maximumNewReplays=30))
    print('Frozen cutoffs', {key:value['probabilityCutoff'] for key,value in fits.items()},
          'raw .5 overlap',dict(sparse),flush=True)
    return evidence


def overlay_exit(mode, prices, evidence, learned):
    close, distance = prices
    probabilities = evidence['row'].get('probabilities',{})
    trend = evidence['row'].get('trend')
    reversal_votes = {}
    for model, fit in evidence['fits'].items():
        p=probabilities.get(model)
        threshold=fit['probabilityCutoff']
        if threshold is not None:
            reversal_votes[model]=position_reversal(evidence['side'],trend,p,threshold)
    agreed = None if any(v is None for v in reversal_votes.values()) else sum(reversal_votes.values())>=2
    expanding = evidence['row'].get('expansion')
    risks = {model:adverse_closing_quantile(evidence['side'],close,*levels,distance)
             for model,levels in evidence['row'].get('quantiles',{}).items()}
    all_tails = len(risks)==len(QUANTILES) and all(risks.values())
    confirmed = reversal_votes.get('logistic.reversal')
    if mode=='reversal_two':
        passed=bool(agreed)
    elif mode in ('quantiles_and_risk','combined_exit'):
        passed=all_tails and (expanding is True or confirmed is True)
    else:
        passed=bool(agreed and learned is not None and evidence['count'] is not None and evidence['count']<=learned)
    return dict(triggered=passed,reversals=reversal_votes,quantiles=risks,expansion=expanding,
                adaptiveThreshold=learned,rawCount=evidence['count'],riskDistance=distance)


def replay_overlay(ticker, config, case, modes, forecasts, fits, thresholds, *, entry_boost=None):
    engine=evaluator.engine
    scope=a.SCOPE
    bars=engine.BARS
    score=engine.scores(evaluator.replace(RAW,omit=OMIT) if entry_boost is not None else RAW)
    ready=max(engine.iso(fit['knownAt']) for fit in fits.values())
    settings=BotSettings.model_validate(config['settings'])
    atr={engine.iso(b['availableAfter']):(b['close'],settings.stopN*true_range_average(bars[:i+1],settings.atrLength))
         for i,b in enumerate(bars) if engine.iso(b['availableAfter']) in forecasts and i>=settings.atrLength}
    options={'settings':settings}
    if config.get('allocation') is not None:
        options['base_allocation_percent']=config['allocation']
    elif case['bot'] in scope['cashSizingStudyBots']:
        options['base_allocation_percent']=scope['cashSizingStudyAllocation']*100
    rules={**scope['thresholds'],'pyramid':{**scope['thresholds']['pyramid'],'mode':'raw'},
           'exit':{**scope['thresholds']['exit'],'mode':'manual','manual':-1.}}
    results={}
    for name in modes:
        def at(cutoff,action):
            time=engine.iso(cutoff)
            raw=score.get(time,{})
            result=dict(directionalCount=raw.get('d'),investmentCount=raw.get('s'),
                        participating=raw.get('n',0),countProjection=COUNT_PROJECTION,
                        decisionScope='add' if action.startswith('ADD') else 'position')
            if action in ('EXIT','COVER') and name!='combined_native':
                if time>=ready and time in forecasts and time in atr:
                    diagnostics=overlay_exit(name,atr[time],dict(row=forecasts[time],fits=fits,
                        side=-1 if action=='COVER' else 1,count=raw.get('d')),thresholds.get(time))
                    result.update(directionalCount=-1. if diagnostics['triggered'] else None,exitEvidence=diagnostics)
                else:
                    result['directionalCount']=None
            return result
        begun=perf_counter()
        if entry_boost is not None:
            options['volatility_entry_at']=lambda at:entry_boost.get(engine.iso(at),0.)
        run=annual.replay.simulate(config['engine'],ticker,scope['executionStart'],scope['executionEndExclusive'],
            count_at=at,count_thresholds=rules,action_opportunities={'exit':[],'pyramid':[]},
            count_entries=False,count_adds=True,count_exits=name!='combined_native',**options)
        assert not run['brokerOrdersSubmitted']
        arm=annual.replay.stats(run,bars,run['decisions'])
        results[name]=describe(arm,case,perf_counter()-begun)
    return results


def describe(arm,case,elapsed):
    metrics=lab.stats(arm,case)
    metrics.update(seconds=elapsed,fees=arm['costsPaid'],minimumCash=arm['lowestCashAtClose'],
                   peakExposure=arm['peakExposure'])
    ids={fill['orderId'] for fill in arm['allFills']}
    metrics['exitReceipts']=[
        dict(cutoff=row['cutoff'],session=row['session'],evidence=row.get('countExit'),
             threshold=row.get('countThresholds',{}).get('exit'),
             fills=[f for f in arm['allFills'] if f['orderId']==row['orderId']])
        for row in arm['sessionDecisions'] if row.get('exitReason')=='count_requested_early_exit'
        and row.get('orderId') in ids
    ]
    assert len(metrics['exitReceipts'])==metrics['countExits']
    return metrics


def original(ticker,bot):
    for item in a.load(ARCHIVED_CONTROL):
        d=item['design']['definition']
        if (d['ticker'],d['bot'])==(ticker,bot):
            baseline_id=item['design']['baselineId']
            variant=next(c for c in item['design']['candidates'] if c['id']==baseline_id)
            saved_policy={'opening_basis':RAW.opening_basis,'opening_allocation':RAW.opening_allocation,
                          'agreement_multiplier':RAW.agreement_multiplier,**variant['policy']}
            assert saved_policy=={**evaluator.asdict(RAW),'omit':[]}
            return next(x for x in item['receipts'] if x['id']==baseline_id and x['status']=='completed')
    raise ValueError('Missing exact prior matched control.')


def contraction_boost(ticker):
    ledger=a.load(lab.STUDY/f'{ticker}-volatility-count-active-ledger.json')['rows']
    factors={}
    for at,row in ledger.items():
        forecasts=[row['models'].get(model,{}) for model in previous.PAIR]
        factors[evaluator.engine.iso(at)]=float(all(
            forecast.get('status')=='complete' and forecast['fit']['fitFactor'] is not None
            and forecast['forecastVote']==1 for forecast in forecasts))
    return factors


def execute(ticker):
    evidence=prepare()
    cases=[c for c in lab.plans()['cases'] if c['ticker']==ticker]
    engine=evaluator.engine
    engine.ticker_setup(ticker,write_cache=False)
    annual.prepare_ticker(ticker,a.SCOPE,{}, {})
    a.save(OUT/f'{ticker}-combined-plan.json',dict(cases=cases,omitted=OMIT,baseline='combined_native',
        candidate='combined_exit',entry='Both GARCH models vote contraction to request 2x; otherwise original sizing.',
        pyramid='Trimmed raw K3 on original base with invested/pending principal deducted.',
        exit='All three closing quantiles adverse beyond the bot risk line, plus expansion agreement or Logistic Reversal.',
        newReplays=2*len(cases),newForecasts=0))
    entry=contraction_boost(ticker)
    for case in cases:
        bot=case['bot']
        path=OUT/f'{ticker}-{bot}.json.gz'
        if path.exists():
            continue
        config=evaluator.baseline_config(bot)
        args=(bot,config['engine'],config['settings'])
        dates=(lab.SESSIONS[0],lab.SESSIONS[-1])
        allocation=config.get('allocation')
        control=original(ticker,bot)
        prior=control['metrics']
        observed=native_action_opportunities(control,engine.BARS)['exit']
        rows=dict(control=dict(net=prior['pnl'],drawdown=prior['drawdown'],countExits=0,peakExposure=prior['exposure'],
                                fees=prior['fees'],minimumCash=prior['minimum_cash'],reused=True))
        begun=perf_counter()
        trimmed,trim_opps=engine.run_account(*args,evaluator.replace(RAW,omit=OMIT),*dates,allocation=allocation)
        rows['trimmed_raw']=describe(trimmed,case,perf_counter()-begun)
        for mode,omitted,training in (('adaptive',(),observed),('trimmed_adaptive',OMIT,trim_opps['exit'])):
            begun=perf_counter()
            adapted,_=engine.run_account(*args,evaluator.replace(ADAPTIVE,omit=omitted),*dates,
                          training=dict(exit=training,pyramid=[],entry=[]),allocation=allocation)
            rows[mode]=describe(adapted,case,perf_counter()-begun)
            seen=Counter()
            for step in adapted['sessionDecisions']:
                exit_rule=step.get('countThresholds',{}).get('exit')
                if exit_rule:
                    seen[exit_rule['status']]+=1
            rows[mode].update(resolvedTrainingPositions=len({r['episode'] for r in training}), thresholdStatuses=dict(seen))
            if not omitted:
                cutoffs={engine.iso(d['cutoff']):d['countThresholds']['exit']['value']
                         for d in adapted['sessionDecisions'] if d.get('countThresholds',{}).get('exit',{}).get('status')=='calibrated'}
        rows.update(replay_overlay(ticker,config,case,
            ('reversal_two','quantiles_and_risk','adaptive_reversal'),evidence['markets'][ticker],evidence['fits'],cutoffs))
        rows.update(replay_overlay(ticker,config,case,
            ('combined_native','combined_exit'),evidence['markets'][ticker],evidence['fits'],{},entry_boost=entry))
        a.save(path,dict(case=case,control=control['id'],rows=rows))
        print(ticker,bot,[(name,round(result['net'],2),result['countExits'])
                         for name,result in rows.items()],flush=True)


def summarize():
    cases=[a.load(OUT/f'{case["ticker"]}-{case["bot"]}.json.gz') for case in lab.plans()['cases']]
    totals={}
    for mode in cases[0]['rows']:
        arms=[case['rows'][mode] for case in cases]
        reference={'trimmed_adaptive':'trimmed_raw','combined_native':'trimmed_raw','combined_exit':'combined_native'}.get(mode,'control')
        deltas=[arm['net']-case['rows'][reference]['net'] for arm,case in zip(arms,cases,strict=True)]
        totals[mode]=dict(pnl=fsum(x['net'] for x in arms),change=fsum(deltas),reference=reference,wins=sum(v>.005 for v in deltas),
            ties=sum(isclose(v,0,abs_tol=.005) for v in deltas),
            countExits=sum(x['countExits'] for x in arms),averageDrawdown=fsum(x['drawdown'] for x in arms)/len(arms))
        print(mode,totals[mode],flush=True)
    a.save(OUT/'results.json',dict(cases=cases,totals=totals,newReplays=sum(len(c['rows'])-1 for c in cases),
           reusedControls=len(cases),newForecasts=0,brokerOrders=0))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','run','summary'))
    parser.add_argument('ticker',nargs='?',choices=a.SCOPE['symbols'])
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.action=='run':
        if args.ticker is None:
            parser.error('A ticker is required.')
        execute(args.ticker)
    else:
        summarize()
