# Entity: Trading
# Relationship: Replays controlled model removals from saved annual contributions through the existing simulator.

import gzip
import hashlib
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from statistics import median
from time import perf_counter

import annual_replay as annual

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / 'ablations'
SCOPE = annual.baseline.read('scope.json')
# The two no-exit policies also produce the exposure-matched training records for the exit comparisons.
MODES = {key:annual.MODES[key] for key in ('raw_adds','raw_adds_exits','volatility_adds','volatility_adds_exits',
                                          'adaptive_volatility_adds','adaptive_volatility_adds_exits')}


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary = path.with_name(path.name + f'.{os.getpid()}.tmp')
    opener = gzip.open if path.suffix == '.gz' else open
    options = {'compresslevel':1} if path.suffix == '.gz' else {}
    with opener(temporary,'wt',encoding='utf-8',**options) as out:
        json.dump(data,out,allow_nan=False,separators=(',',':'),ensure_ascii=False)
    temporary.replace(path)


def load(path):
    with (gzip.open(path,'rt',encoding='utf-8') if str(path).endswith('.gz') else open(path,encoding='utf-8')) as src:
        return json.load(src)


def plans():
    timings = {}
    for model in SCOPE['models'] + SCOPE['volatilityModels']:
        samples=[]
        for ticker in SCOPE['symbols']:
            with (ROOT/'forecasts'/f'{ticker}-{model}.jsonl').open(encoding='utf-8') as src:
                for line in src:
                    row=json.loads(line)
                    if not row.get('reuseSource') and isinstance(row.get('seconds'),(float,int)):
                        samples.append(row['seconds'])
        timings[model]=median(samples) if samples else None
    ranked=sorted(timings,key=lambda key:-(timings[key] or 0))
    remotes=['llm.direction_sequence','jev.direction_sequence']
    priority=list(dict.fromkeys([*remotes,'patchtst.return',*ranked]))
    exclusions=[([m],m) for m in priority]
    exclusions.extend([(remotes,'without-api'),([m for m in ranked if m not in remotes][:3],'without-slowest-local'),
                       (ranked[:3],'without-slowest-three'),(['nbeats.return','nhits.return'],'without-nbeats-and-nhits')])
    variants={}
    for removed,label in exclusions:
        for matched in (False,True):
            key=(tuple(sorted(removed)),matched)
            if key not in variants:
                variants[key]=dict(id=label+('-magnitude-matched' if matched else ''),removed=sorted(removed),
                                   matched=matched,aliases=[])
            else:
                variants[key]['aliases'].append(label)
    return dict(variants=list(variants.values()),medianConcurrentWallSeconds=timings,modes=list(MODES),
                reference='25 directional and three volatility models. K2 with original entry and the same economic objectives.',
                magnitudeControl='At a given cutoff retain the reduced ensemble sign and the absolute full-ensemble magnitude. A zero stays zero. Missing evidence stays unavailable. This diagnostic uses the full ensemble as its control.',
                selection='Groups selected by economics use pre-validation outcomes only; subsequent outcomes assess their selection.',
                archivalControl='Earlier N-BEATS and N-HiTS research used a different funding policy.')


def match_magnitude(value, full):
    if value is None or full is None:
        return None
    return math.copysign(abs(full),value) if value else 0.


def readings(counts, variances, variant, scope):
    excluded=set(variant['removed'])
    selected_vol=[m for m in scope['volatilityModels'] if m not in excluded]
    output={}
    risk={}
    diagnostic=dict(signChanges=0,compared=0,absoluteReference=0.,absoluteAblated=0.,
                    directionalUnchanged=True,volatilityUnchanged=True)
    for at, group in counts.items():
        eligible=[v for v in group['votes'] if v['component'] not in excluded]
        later=[] if 'kronos-mini.ohlc' in excluded else group['kronosFutureVotes']
        value=(math.fsum(v['contribution'] for v in eligible)+math.fsum(v['contribution'] for v in later)
               if eligible or later else None)
        full=group['directionalCount']
        if variant['matched'] and excluded.intersection(scope['models']):
            value=match_magnitude(value,full)
        diagnostic['directionalUnchanged'] &= value == full
        if value is not None and full is not None:
            diagnostic['compared']+=1
            diagnostic['signChanges']+=((value>0)-(value<0))!=((full>0)-(full<0))
            diagnostic['absoluteReference']+=abs(full)
            diagnostic['absoluteAblated']+=abs(value)
        output[at]=dict(directionalCount=value,investmentCount=value,countProjection=group['countProjection'],participating=len(eligible))
        evidence=variances[at]['models']
        available=bool(selected_vol) and all(evidence.get(m,{}).get('status')=='complete' and
                                              evidence[m]['fit'].get('fitFactor') is not None for m in selected_vol)
        weight=math.fsum(evidence[m]['fit']['fitFactor'] for m in selected_vol) if available else 0.
        raw=math.fsum(evidence[m]['forecastVote']*evidence[m]['fit']['fitFactor'] for m in selected_vol) if weight else None
        normalized=raw/weight if weight else None
        if variant['matched'] and excluded.intersection(scope['volatilityModels']):
            normalized=match_magnitude(normalized,variances[at]['volatilityCount'])
        diagnostic['volatilityUnchanged'] &= normalized == variances[at]['volatilityCount']
        risk[at]=dict(normalized=normalized,additive=raw)
    return output,risk,diagnostic


def prepare(ticker, counts, risk):
    global market_name, full_counts, full_risk, previous_variant, ticker_baselines
    market_name,full_counts,full_risk,previous_variant=ticker,counts,risk,None
    ticker_baselines=annual.baseline.read(f'{ticker}-baseline.json')['bots']
    annual.prepare_ticker(ticker,SCOPE,counts,{})


def evaluate(variant, bot, selected_modes=None):
    global previous_variant, diagnostic
    if previous_variant!=variant['id']:
        counts,risk,diagnostic=readings(full_counts,full_risk,variant,SCOPE)
        # The price signal series are unchanged across all model exclusions for this ticker.
        annual.prepared=(market_name,SCOPE,annual.replay.data[market_name]['rows'],counts,risk)
        previous_variant=variant['id']
    modes=selected_modes or MODES
    path=OUTPUT/variant['id']/f'{market_name}-{bot}.json.gz'
    record=load(path) if path.exists() else dict(variant=variant,bot=bot,ticker=market_name,arms={},
                                               training=None,diagnostics=diagnostic,elapsedSeconds=0.)
    old=ticker_baselines[bot+'/long']['base']
    for mode,definition in modes.items():
        if mode in record['arms']:
            continue
        if diagnostic['directionalUnchanged'] and (diagnostic['volatilityUnchanged'] or not definition[2]):
            record['arms'][mode]=dict(reference=f'{market_name}/{bot}/long/{mode}',reason='All consumed signed Count readings equal the full ensemble at every cutoff.')
            save(path,record)
            continue
        started=perf_counter()
        training,arms=annual.compare_bot(bot,old,set(),record['training'],{mode:definition})
        record['training']=training
        record['arms'].update(arms)
        record['elapsedSeconds']+=perf_counter()-started
        save(path,record)
    return str(path.relative_to(ROOT))


def market_data(ticker):
    report=annual.baseline.read(f'{ticker}-{len(SCOPE["scoredSessions"])}-session-results.json')
    counts={annual.timestamp(at):row for at,row in report['counts'].items()}
    risk={annual.timestamp(at):row for at,row in annual.baseline.read(f'{ticker}-volatility-count-active-ledger.json')['rows'].items()}
    return counts,risk


def main(*, pilot=False, workers=4):
    path=ROOT/'ablation-manifest.json'
    manifest=load(path) if path.exists() else plans()
    if not path.exists():
        save(path,manifest)
    if pilot:
        prepare('SPY',*market_data('SPY'))
        for variant in manifest['variants'][:2]:
            print(evaluate(variant,'buy_and_hold',{'raw_adds':MODES['raw_adds']}),flush=True)
        return
    total=0
    for ticker in SCOPE['symbols']:
        counts,risks=market_data(ticker)
        with ProcessPoolExecutor(max_workers=workers,initializer=prepare,initargs=(ticker,counts,risks)) as pool:
            for variant in manifest['variants']:
                projected,vol,diag=readings(counts,risks,variant,SCOPE)
                save(OUTPUT/variant['id']/f'{ticker}-counts.json.gz',dict(ticker=ticker,variant=variant,diagnostics=diag,
                    daily={at.isoformat():dict(direction=r['directionalCount'],volatility=vol[at]) for at,r in projected.items()}))
                futures=[pool.submit(evaluate,variant,bot) for bot in SCOPE['botRoster']]
                for future in as_completed(futures):
                    receipt=future.result()
                    total+=1
                    save(OUTPUT/'progress.json',dict(stage='running',pid=os.getpid(),completedBotEnsembles=total,
                         expectedBotEnsembles=len(manifest['variants'])*len(SCOPE['botRoster'])*len(SCOPE['symbols']),receipt=receipt))
    save(OUTPUT/'progress.json',dict(stage='complete',completedBotEnsembles=total))


def select_groups():
    from optimization_runs import scoped_score
    manifest=load(ROOT/'ablation-manifest.json'); score_mode='adaptive_volatility_adds_exits'
    selected={}; table=[]
    for ticker in SCOPE['symbols']:
        primary=annual.baseline.read(f'{ticker}-251-session-results.json')['bots']
        groups=[dict(id='full',removed=[],matched=False)]+[g for g in manifest['variants'] if not g['matched']]
        by_cut={cut:[] for cut in ('2026-05-29','2026-08-31')}
        for g in groups:
            summaries={cut:[] for cut in by_cut}
            for bot in SCOPE['botRoster']:
                arm=primary[bot+'/long'][score_mode]
                if g['removed']:
                    arm_data=load(OUTPUT/g['id']/f'{ticker}-{bot}.json.gz')['arms'][score_mode]
                    if 'reference' not in arm_data: arm=arm_data
                for cut in by_cut: summaries[cut].append(scoped_score(arm,SCOPE['scoredSessions'][0],cut))
            for cut,rows in summaries.items():
                deployed=math.fsum(r['grossCommitted'] for r in rows); pnl=math.fsum(r['netPnl'] for r in rows)
                by_cut[cut].append(dict(id=g['id'],removed=g['removed'],trainingThrough=cut,netPnl=pnl,
                        returnOnGrossCommitted=pnl/deployed if deployed else None,
                        medianBotReturn=median(r['accountReturn'] for r in rows),maximumBotDrawdown=max(r['drawdown'] for r in rows),
                        workloadSeconds=math.fsum(s for m,s in manifest['medianConcurrentWallSeconds'].items() if m not in g['removed'] and s is not None)))
        selected[ticker]={}
        for cut,rows in by_cut.items():
            qualified=[r for r in rows if r['netPnl']>0 and (r['returnOnGrossCommitted'] or 0)>0]
            chosen=[]
            for goal,key,take in [('fastest_qualified','workloadSeconds',min),('capital_efficient','returnOnGrossCommitted',max),('economic','netPnl',max)]:
                if qualified: chosen.append(dict(take(qualified,key=lambda x:(x[key],x['id'])),selection=goal))
            selected[ticker][cut]=chosen
            table.extend(dict(r,ticker=ticker) for r in rows)
    save(OUTPUT/'chronological-selections.json',selected)
    save(OUTPUT/'training-ensemble-comparisons.json',table)


if __name__ == '__main__':
    import sys
    main(pilot='--pilot' in sys.argv)
