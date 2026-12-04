# Entity: Trading
# Relationship: Runs and records the matched annual pyramiding roster and volatility target comparisons.

import argparse
import hashlib
import sqlite3
from collections import defaultdict
from dataclasses import asdict, replace
from math import fsum, isclose
from pathlib import Path
from time import perf_counter, sleep

import bot_relative_exit_study as archive
from annual_ablation import load, save
from app.python_models.quant_study_policy import (
    EXECUTED_OPENING, ENTRY_VOLATILITY_MODELS, baseline_profit, compare_profit,
    constraint_failures, volatility_agreement,
)
from app.python_models.quant_study_runner import receipt
from evolve_frogtrader import dominates
from optimization_runs import baseline_config, engine, extended_result
from policy_experiments import DONCHIAN_EXIT_MODES, KRONOS_EXIT_MODES, Policy, stable_id

STUDY=archive.lab.STUDY
SOURCE=archive.lab.FOLLOWUP/'lean-profile-study'
OUTPUT=archive.lab.FOLLOWUP/'pyramid-roster-study'
REMOVED='analogue.direction'
ARMS={'A':(False,False),'B':(True,False),'C':(False,True),'D':(True,True)}


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def save_receipt(path, data):
    for delay in (.15,.3,.6):
        try:
            save(path,data)
            return
        except PermissionError:
            sleep(delay)
    save(path,data)


def prepare():
    repo=STUDY.parents[2]
    scope=engine.SCOPE
    prior=load(archive.OUT/'results.json')
    profiles=load(SOURCE/'research-profiles.json')
    planned=load(SOURCE/'historical-analogue-ablation'/'results.json')
    roster=tuple(profiles['profiles']['profit-17']['rosters']['pyramiding'])
    assert set(roster)==set(scope['models'])-set(archive.OMIT) and REMOVED in roster
    reduced=tuple(model for model in roster if model!=REMOVED)
    policies={}
    for label,(omit,doubler) in ARMS.items():
        models=reduced if omit else roster
        policy=replace(archive.RAW,omit=tuple(m for m in scope['models'] if m not in models),
                       opening_basis=EXECUTED_OPENING,target='agreement_double' if doubler else 'direction')
        policies[label]=dict(roster=models,policy=asdict(policy),
                             volatilityModels=ENTRY_VOLATILITY_MODELS if doubler else ())
    saved_receipts=load(archive.ARCHIVED_CONTROL)
    controls={(item['design']['definition']['ticker'],item['design']['definition']['bot']):item['design']
              for item in saved_receipts}
    cases=[]
    ordered=sorted(prior['cases'],key=lambda item:{'trix_signal':0,'rate_of_change':1}.get(item['case']['bot'],2))
    for item in ordered:
        case=item['case']
        ticker,bot=case['ticker'],case['bot']
        original=load(STUDY/f'{ticker}-baseline.json')['bots'][bot+'/long']['base']
        original_net=original['endingEquity']-original['startingEquity']
        assert abs(original_net-case['originalNet'])<.005 and original_net>0
        cases.append(dict(ticker=ticker,bot=bot,originalPnl=original_net,plannedProfit17=item['rows']['trimmed_raw']['net'],
                          referenceId=controls[ticker,bot]['baselineId'],
                          limits=controls[ticker,bot]['definition']['limits'],
                          strategy=dict(bot=bot,engine=original['engine'],settings=original['settings'],allocation=None)))
    assert len(cases)==5 and all(len(arm['roster']) in (16,17) for arm in policies.values())
    inputs=[STUDY/'scope.json',STUDY/'policy_experiments.py',STUDY/'optimization_runs.py',
            STUDY/'replay.py',STUDY/'annual_replay.py',SOURCE/'research-profiles.json']
    app=repo/'apps'/'python-models'/'app'/'python_models'
    inputs += [app/name for name in ('quant_study_policy.py','quant_study_runner.py','workbench_bots.py',
                                     'trading_backtest.py','trade_count.py','volatility_count.py')]
    for ticker in dict.fromkeys(case['ticker'] for case in cases):
        inputs.extend((STUDY/'market'/f'{ticker}-daily.json',STUDY/f'{ticker}-baseline.json',
                       STUDY/f'{ticker}-251-session-results.json',STUDY/f'{ticker}-volatility-count-active-ledger.json'))
        cache=STUDY/'optimization'/'count-history'/f'{ticker}.json.gz'
        if cache.is_file():
            inputs.append(cache)
        inputs.extend(STUDY/'forecasts'/f'{ticker}-{model}.jsonl'
                      for model in (*roster,*ENTRY_VOLATILITY_MODELS))
    contract=dict(sessions=archive.lab.SESSIONS,capital=scope['startingCapital'],cases=cases,arms=policies,
                  feesBps=scope['feeBps'],slippagePerShare=scope['slippagePerShare'],marketFeed=scope['feed'],
                  allocation=dict(bots=scope['cashSizingStudyBots'],fraction=scope['cashSizingStudyAllocation']),
                  execution=scope['execution'],fitness=scope['fitSettings'],kronos='K3',
                  recipes={m:profiles['models'][m]['recipe'] for m in (*roster,*ENTRY_VOLATILITY_MODELS)},
                  evidenceHashes={p.relative_to(repo).as_posix():digest(p) for p in inputs})
    identifier=stable_id(contract)
    run_root=OUTPUT/identifier
    jobs=[dict(ticker=case['ticker'],bot=case['bot'],arm=label,
               file=f"{case['ticker']}-{case['bot']}-{label}.json.gz")
          for case in cases for label in policies]
    reusable=[load(run_root/job['file'])['receipt']['id'] for job in jobs if (run_root/job['file']).is_file()]
    assert len(jobs)==20
    manifest=dict(id=identifier,contract=contract,jobs=jobs,newEvaluations=20-len(reusable),
                  maxAttempts=20,maxBatchSize=4,reusableIds=reusable,newForecastJobs=0,
                  priorPlannedBasis=planned['totals'],
                  expectedRuntime=dict(replaySeconds=[100,150],setupAndReadbackSeconds=[40,75],
                      basis='The five planned-opening replays took 34.57 seconds of replay and 37.33 seconds of setup and output.'))
    save(run_root/'manifest.json',manifest)
    print(run_root/'manifest.json',flush=True)
    print('New evaluations',manifest['newEvaluations'],'reusable',reusable,flush=True)


def run(path, *, phase=None):
    manifest=load(path)
    contract=manifest['contract']
    assert manifest['id']==stable_id(contract)
    root=path.parent
    progress_path=root/'progress.json'
    progress=load(progress_path) if progress_path.is_file() else dict(attempts=[],setupSeconds={})
    for attempt in progress['attempts']:
        saved=root/attempt['file']
        if attempt['status']=='started' and saved.is_file():
            record=load(saved)
            assert record['manifest']==manifest['id']
            event=record['receipt']
            attempt.update(status='completed',receipt=event['id'],seconds=event['metrics']['compute_seconds'])
    engine.RESEARCH_CONTEXT=manifest['id']
    active_ticker=None
    for case in contract['cases']:
        ticker,bot=case['ticker'],case['bot']
        jobs=[job for job in manifest['jobs'] if (job['ticker'],job['bot'])==(ticker,bot)
              and (phase is None or job.get('phase')==phase)]
        if not jobs:
            continue
        assert len(jobs)<=manifest['maxBatchSize']
        if all((root/job['file']).is_file() for job in jobs):
            continue
        if ticker!=active_ticker:
            started=perf_counter()
            engine.ticker_setup(ticker,write_cache=False)
            active_ticker=ticker
            progress['setupSeconds'][ticker]=progress['setupSeconds'].get(ticker,0)+perf_counter()-started
        assert baseline_config(bot)==case['strategy']
        for job in jobs:
            target=root/job['file']
            if target.is_file() or any(row['file']==job['file'] for row in progress['attempts']):
                continue
            assert len(progress['attempts'])<manifest['maxAttempts']
            attempt=dict(job,status='started')
            progress['attempts'].append(attempt)
            save_receipt(progress_path,progress)
            settings=contract['arms'][job['arm']]
            policy=Policy(**settings['policy'])
            try:
                record=extended_result(case['strategy'],policy,contract['sessions'][0],contract['sessions'][-1],
                                       stage='pyramid-roster-study',starting_capital=contract['capital'],publish=False)
                assert record['brokerOrdersSubmitted'] is False
                event=dict(id=record['id'],status='completed',**receipt(record,engine.BARS))
                assert baseline_profit(event,contract['capital']) is not None
                assert [row['session'] for row in event['equity']]==contract['sessions']
                assert policy.exit in ('negative_count',*DONCHIAN_EXIT_MODES,*KRONOS_EXIT_MODES) or event['metrics']['count_exits']==0
                save_receipt(target,dict(manifest=manifest['id'],job=job,receipt=event))
                attempt.update(status='completed',receipt=event['id'],seconds=record['seconds'])
                print(ticker,bot,job['arm'],round(event['metrics']['pnl'],2),round(record['seconds'],2),flush=True)
            except (ValueError, KeyError, AssertionError, RuntimeError) as error:
                attempt.update(status='failed',error=f'{type(error).__name__}: {error}')
                print(ticker,bot,job['arm'],attempt['error'],flush=True)
            save_receipt(progress_path,progress)


def markets_for_report(ticker, source):
    votes=defaultdict(list)
    for row in source.execute(
            'SELECT cutoff,model,lead,vote,fit,value FROM contribution WHERE ticker=? ORDER BY cutoff,model,lead',
            (ticker,)):
        votes[engine.iso(row['cutoff'])].append(dict(row))
    bars=archive.annual.replay.data[ticker]['rows']
    next_bar={engine.iso(bar['availableAfter']):bars[i+1]['session'] for i,bar in enumerate(bars[:-1])}
    closes={engine.iso(bar['availableAfter']):bar['close'] for bar in bars}
    volatility={}
    for cutoff,row in load(STUDY/f'{ticker}-volatility-count-active-ledger.json')['rows'].items():
        at=engine.iso(cutoff)
        assert engine.iso(row['asOf'])==at and next_bar.get(at)==row['target']
        models={model:row['models'].get(model,{}) for model in ENTRY_VOLATILITY_MODELS}
        for model,forecast in models.items():
            if forecast.get('status')!='complete':
                continue
            assert forecast['forecastId']==f'{ticker}/{model}/{at}'
            assert engine.iso(forecast['plannedResolution'])>at
            assert all(engine.iso(obs['target'])<=at for obs in (forecast.get('fit') or {}).get('evidenceIds',()))
        volatility[at]=models
    return votes,volatility,closes


def trace_additions(event, settings, evidence):
    votes,volatility,closes=evidence
    fills=defaultdict(list)
    for fill in event['fills']:
        fills[fill['orderId']].append(fill)
    positions=[*event['positions'], *([event['openPosition']] if event['openPosition'] else [])]
    active=set(settings['roster'])
    trace={}
    for row in event['decisions']:
        status=row.get('orderStatus','')
        if (row.get('eligibleAction') not in ('ADD','ADD_SHORT') and row.get('action') not in ('ADD','ADD_SHORT')
                and status not in ('count_add_unavailable','count_investment_basis_unavailable')):
            continue
        cutoff=engine.iso(row['cutoff'])
        terms=votes.get(cutoff,())
        immediate=[v for v in terms if v['lead']==1 and v['model'] in active]
        kronos=[v for v in terms if v['lead']>1 and v['model']=='kronos-mini.ohlc'] if settings['policy']['kronos']!='K1' else []
        for term in [*immediate,*kronos]:
            expected=(term['fit'] or 0.)*term['vote']*2.**(1-term['lead'])
            assert isclose(term['value'],expected,abs_tol=1e-9)
        near=fsum(v['value'] for v in immediate)
        later=fsum(v['value'] for v in kronos)
        sizing=row.get('countSizing') or {}
        pair=volatility.get(cutoff,{})
        agreement=volatility_agreement(pair,1)
        factor=2 if settings['volatilityModels'] and agreement else 1
        if not settings['volatilityModels']:
            reason='ordinary_raw_target'
        elif agreement is None:
            reason='same_origin_vote_or_fitness_unavailable'
        elif agreement:
            reason='both_models_forecast_contraction'
        else:
            reason='contraction_disagreement' if any(v.get('forecastVote')==1 for v in pair.values()) else 'no_contraction_vote'
        base=row.get('baseInvestment')
        target=row.get('targetInvestment')
        committed=row.get('currentInvestment')
        pending=row.get('pendingInvestment')
        request=row.get('additionalInvestment')
        if target is not None:
            assert row.get('openingBase')==EXECUTED_OPENING and near>0
            assert isclose(sizing['directionalCount'],near,abs_tol=1e-9)
            assert isclose(sizing['investmentCount'],near+later,abs_tol=1e-9)
            assert row.get('volatilityMultiplier',1)==factor
            assert isclose(target,base*max(near+later,0)*factor,abs_tol=1e-6)
            assert isclose(request,max(0,target-committed-pending),abs_tol=1e-6)
            opening_orders={t['open']['orderId'] for t in positions
                            if t['open']['session']<=row['session'] and
                            (not t.get('closes') or row['session']<=t['closes'][-1]['session'])}
            opening_principal=[fsum(f['price']*f['quantity'] for f in fills[order] if f['session']<=row['session'])
                               for order in opening_orders]
            assert any(isclose(value,base,abs_tol=.005) for value in opening_principal)
        executions=fills.get(row.get('orderId'),[])
        quantity=row.get('sizedQuantity',row.get('quantity',0)) or 0
        reference=row.get('limitPrice') or closes.get(cutoff)
        trace[cutoff]=dict(session=row['session'],status=status,action=row.get('action'),path=row.get('addPath'),
                           contributions=immediate,analogue=next((r for r in terms if r['model']==REMOVED and r['lead']==1),None),
                           analogueIncluded=REMOVED in active,immediate=near,kronos=kronos,kronosTerm=later,
                           count=near+later,volatilityVotes={m:r.get('forecastVote') for m,r in pair.items()},
                           volatilityReason=reason,multiplier=factor,openingBase=base,target=target,
                           committed=committed,pending=pending,requested=request,afterSizingCapUnits=quantity,
                           submittedAtReference=quantity*reference if reference is not None else None,actualFills=executions)
    return trace


def changed_fills(before, after):
    def executions(row):
        return [(f['price'],f['quantity'],f['tradeCost']) for f in row.get('actualFills',())]

    return [date for date in sorted(set(before)|set(after)) if executions(before.get(date,{}))!=executions(after.get(date,{}))]


def report(path):
    manifest=load(path)
    contract=manifest['contract']
    root=path.parent
    progress=load(root/'progress.json')
    traces={}
    cases=[]
    comparisons={'B-A':('A','B'),'D-C':('C','D'),'C-A':('A','C'),'D-B':('B','D')}
    database=STUDY/'annual-research.sqlite'
    with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as source:
        source.row_factory=sqlite3.Row
        market={}
        for case in contract['cases']:
            ticker,bot=case['ticker'],case['bot']
            if ticker not in market:
                market[ticker]=markets_for_report(ticker,source)
            key=f'{ticker}-{bot}'
            records={}
            for label in ARMS:
                saved=root/f'{key}-{label}.json.gz'
                if saved.is_file():
                    record=load(saved)
                    assert record['manifest']==manifest['id']
                    records[label]=record['receipt']
            arms={}
            for label,event in records.items():
                trace=trace_additions(event,contract['arms'][label],market[ticker])
                traces[key,label]=trace
                metrics=event['metrics']
                actual=[f for row in trace.values() for f in row['actualFills']]
                assert len({f['orderId'] for f in actual})==metrics['pyramid_fills']
                gate=compare_profit(records.get('A'),event,capital=contract['capital'],limits=case['limits'],
                                    baseline_only=label=='A')
                arms[label]=dict(id=event['id'],metrics=metrics,gate=gate,
                                 deltaVsA=metrics['pnl']-records['A']['metrics']['pnl'] if 'A' in records else None,
                                 addPrincipal=fsum(f['price']*f['quantity'] for f in actual),
                                 requestedAcrossDecisions=fsum(row['requested'] or 0. for row in trace.values()),
                                 submittedAtReference=fsum(row['submittedAtReference'] or 0. for row in trace.values()),
                                 unfilledRequests=sum(row['afterSizingCapUnits']>0 and not row['actualFills'] for row in trace.values()),
                                 blockedRequests=sum((row['requested'] or 0)>0 and not row['afterSizingCapUnits'] for row in trace.values()),
                                 cacheHit=event['id'] in manifest['reusableIds'])
            feasible={label:(m['pnl'],-m['drawdown'],m['peak_efficiency']) for label,a in arms.items()
                      if (m:=a['metrics'])['peak_efficiency'] is not None and not constraint_failures(m,case['limits'])}
            frontier=[label for label,objective in feasible.items()
                      if not any(dominates(other,objective) for other in feasible.values())]
            candidates=[label for label in frontier if arms[label]['gate']['eligibleForValidation']]
            differences={label:dict(delta=arms[b]['metrics']['pnl']-arms[a]['metrics']['pnl'],
                                    changedAddCutoffs=changed_fills(traces[key,a],traces[key,b]))
                         for label,(a,b) in comparisons.items() if a in arms and b in arms}
            cases.append(dict(ticker=ticker,bot=bot,originalPnl=case['originalPnl'],arms=arms,comparisons=differences,
                              pareto=frontier,candidates=candidates or (['A'] if 'A' in feasible else [])))
    totals={label:fsum(case['arms'][label]['metrics']['pnl'] for case in cases) for label in ARMS
            if all(label in case['arms'] for case in cases)}
    bundle=dict(manifest=manifest['id'],capitalPerAccount=contract['capital'],accountCount=len(cases),
                cases=cases,totals=totals,attempts=progress['attempts'],setupSeconds=progress['setupSeconds'],
                totalReplaySeconds=fsum(a.get('seconds',0.) for a in progress['attempts']),
                newForecasts=0,brokerOrders=0,calibration='historical in-sample sensitivity',
                contributionEvidenceSha256=digest(database))
    save_receipt(root/'add-evidence.json.gz',{key:{label:traces[key,label] for label in ARMS if (key,label) in traces}
                                            for key in dict.fromkeys(k for k,_ in traces)})
    save_receipt(root/'results.json',bundle)
    print(root/'results.json',totals)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','run','report'))
    parser.add_argument('manifest',nargs='?',type=Path)
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    else:
        if args.manifest is None:
            parser.error(f'{args.action} requires the prepared manifest path')
        {'run':run,'report':report}[args.action](args.manifest)
