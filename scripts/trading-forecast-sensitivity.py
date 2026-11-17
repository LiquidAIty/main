"""Owner-requested one-factor benchmark; invokes existing Kronos computation, never starts the app."""
# Entity: Trading
# Relationship: Records bounded weekly parameter perturbations and mirrored transfer tests through the existing forecast owner without changing operational settings or historical studies.

import argparse
import csv
from dataclasses import asdict, replace
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from scipy.stats import spearmanr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "python-models"))
from app.python_models.trading_forecast import (
    _MODELS, _read_completed_pool, _prepare_history, _timestamp, _forecast_market_bars,
    price_forecast_defaults,
)
from app.python_models.alpaca_market_data import MarketBar, HistoricalBars
from app.python_models.trading_forecast_store import read_forecasts
from app.python_models.trading_forecast_validation import fit_tolerance, recent_fit_metrics, sample_quality, FIT_RULE_VERSION
from app.python_models.trading_chart_context import supertrend


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("project-id", "deck-id", "card-id", "baseline-id", "output"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument('--direction-transfer-from')
    args = parser.parse_args()
    out = Path(args.output).resolve()
    if out.exists():
        raise SystemExit("Use a fresh output directory; existing study data will not be overwritten.")
    baseline = read_forecasts(args.project_id, args.deck_id, args.card_id, args.baseline_id)
    if baseline['marketData']['timeframe'] != '1Week' or baseline['fitAcceptance']['status'] != 'accepted':
        raise SystemExit("The exact saved weekly baseline must pass current acceptance before perturbing it.")
    params = baseline['parameters']
    variant, seed, symbol = params['modelVariant'], params['seed'], baseline['marketData']['symbol']
    if baseline['modelRef'] != _MODELS[variant][0] or baseline['modelRevision'] != _MODELS[variant][1]:
        raise SystemExit("The retained baseline checkpoint differs from the installed checkpoint.")
    cutoff = _timestamp(baseline['cutoff'])
    weekly = dict(history_limit=params['historyLimit'], horizon=baseline['horizon'], temperature=params['temperature'],
                  top_p=params['topP'], sample_count=params['sampleCount'])
    starts = {'1Week': weekly, **{tf: price_forecast_defaults(tf) for tf in ('1Day','4Hour','2Hour','1Hour')}}
    frozen_source=json.loads((Path(args.direction_transfer_from)/'datasets.json').read_text(encoding='utf-8')) if args.direction_transfer_from else None
    if frozen_source: starts={tf:row['startingParameters'] for tf,row in frozen_source.items()}
    snapshots, provenance = {}, {}
    for tf, start in starts.items():
        count = 400 + start['horizon'] + 1
        if frozen_source:
            snapshot=frozen_source[tf]['snapshot']
            bars=HistoricalBars(**{**snapshot,'bars':[MarketBar(**row) for row in snapshot['bars']]})
        else:
            bars = _read_completed_pool(symbol, tf, cutoff-timedelta(days=count*(8 if tf=='1Week' else 3)+14), cutoff, count)
        if bars.status != 'available' or bars.diagnostics:
            raise SystemExit(f"Cannot freeze {tf}: {bars.status} {bars.diagnostics}")
        if tf == '1Week':
            # Exact saved benchmark wins; only the older context-bound probe uses newly read older bars.
            saved = [*baseline['recentReplay']['forecast']['history'], *baseline['recentReplay']['actual']]
            first = _timestamp(saved[0]['timestamp'])
            earlier = [row for row in bars.bars if _timestamp(row.timestamp) < first]
            bars = replace(bars, bars=[*earlier, *[MarketBar(**{key: row[key] for key in ('timestamp','open','high','low','close','volume')}) for row in saved]])
        observed,_ = _prepare_history(bars,cutoff,start['horizon']+1)
        origin,actual = observed[0],observed[1:]
        at = _timestamp(origin['availableAfter'])
        input_rows,_ = _prepare_history(bars,at,start['history_limit'])
        maximum,_ = _prepare_history(bars,at,400,require_full_window=False)
        tolerance = fit_tolerance(input_rows)
        snapshots[tf] = (bars,at,actual,tolerance,len(maximum))
        provenance[tf] = dict(snapshot=asdict(bars),origin=origin,actual=actual,tolerance=tolerance,
                              startingParameters=start,maxAvailableContext=len(maximum),snapshotSha256=digest(asdict(bars)))
    out.mkdir(parents=True)
    (out/'datasets.json').write_text(json.dumps(provenance,indent=2),encoding='utf-8')
    design = dict(baselineId=args.baseline_id,symbol=symbol,checkpoint=_MODELS[variant][:4],seed=seed,
        fitRule=FIT_RULE_VERSION,parameterOrder=['history_limit','temperature','top_p','sample_count'],
        boundsMeaning='Context and sample bounds use supported/data-available limits; temperature 0.3–1.1 follows paper sensitivity range; top-p 0.5–1.0 is a declared engineering bracket.',
        transferRule='Among usable weekly results, identify worse terminal direction or lower same-timestamp mean-close IC. Reflect the most adverse feasible additive delta per factor around each other timeframe baseline, followed by an exact baseline restoration. Price MAE alone never selects a harmful change. No clipping of infeasible reflections.',
        acceptedFieldMeaning='The existing UI acceptance gate, reported separately from trend fitness. IC/RankIC are correlations, not direction-hit percentages.',
        parentStudy=args.direction_transfer_from, studyKind='direction-transfer' if args.direction_transfer_from else 'weekly-bounds-and-reflection',
        maximumModelCalls=16 if args.direction_transfer_from else 46,unchanged='Checkpoint, seed, per-frame horizon, snapshots and tolerance. GARCH and application preferences are never retuned.',
        limitations='One fixed historical window per timeframe; conditional sensitivity, not statistical evidence of transferable causality or future trading edge. No parameter search beyond this declared matrix.')
    (out/'design.json').write_text(json.dumps(design,indent=2),encoding='utf-8')
    results, skipped = [], []

    def run(tf, phase, settings, factor='', source=None):
        bars,at,actual,tolerance,_ = snapshots[tf]
        case_id = f'{len(results)+1:02d}_{tf}_{phase}_{factor}'
        print(json.dumps(dict(event='start',case=case_id,parameters=settings)),flush=True)
        record = _forecast_market_bars(symbol,tf,end=at.isoformat(),model_variant=variant,seed=seed,top_k=0,
            include_volatility=False,include_replay=False,horizon_mode='manual',_bars=bars,**settings)
        quality=sample_quality(record)
        # Provider stamps may use Z or +00:00; identity is the instant.
        aligned = (len(record.get('chart',{}).get('steps',[])) == len(actual) and
                   [_timestamp(row['timestamp']) for row in record.get('chart',{}).get('steps',[])] == [_timestamp(row['timestamp']) for row in actual])
        metrics=None
        if aligned and record['chart']['status']=='available':
            means=[row['mean'] for row in record['chart']['steps']]
            metrics=recent_fit_metrics(means,[row['close'] for row in actual],record['history'][-1]['close'],
                tolerance['priceTolerance'],tolerance['flatTolerance'],actual_ranges=[(row['low'],row['high']) for row in actual])
            metrics['meanSignedError']=sum(m-row['close'] for m,row in zip(means,actual))/len(actual)
            closes=[row['close'] for row in actual]
            varying=np.ptp(means)>0 and np.ptp(closes)>0
            metrics['curveIC']=float(np.corrcoef(means,closes)[0,1]) if varying else None
            metrics['curveRankIC']=float(spearmanr(means,closes).statistic) if varying else None
            indicator_history,_=_prepare_history(bars,at,400,require_full_window=False)
            actual_trend=supertrend(indicator_history,forecast_rows=actual)
            predicted_trend=supertrend(indicator_history,forecast_rows=record['chart'].get('candles',[]))
            realized=[row['direction'] for row in actual_trend['projection']]
            anticipated=[row['direction'] for row in predicted_trend['projection']]
            initial=actual_trend['direction']
            if len(realized)==len(anticipated)==len(actual):
                actual_flips=[i+1 for i,(a,b) in enumerate(zip([initial,*realized[:-1]],realized)) if a!=b]
                predicted_flips=[i+1 for i,(a,b) in enumerate(zip([initial,*anticipated[:-1]],anticipated)) if a!=b]
                metrics.update(supertrendStateAgreement=sum(a==b for a,b in zip(realized,anticipated))/len(actual),
                    supertrendPersistenceAgreement=sum(a==initial for a in realized)/len(actual),
                    actualFlipSteps=actual_flips,predictedFlipSteps=predicted_flips,
                    flipTimingErrors=[min((abs(p-a) for p in predicted_flips),default=None) for a in actual_flips],
                    falsePredictedFlips=max(0,len(predicted_flips)-len(actual_flips)),
                    supertrendActualDirections=realized,supertrendPredictedDirections=anticipated,
                    reversalEvidence='Actual flips present; inspect timing and false flips.' if actual_flips else 'No actual flip in this window; state agreement alone cannot establish reversal-warning skill.')
        result=dict(case=case_id,timeframe=tf,phase=phase,factor=factor,source=source,parameters=settings,
            quality=quality,metrics=metrics,accepted=bool(quality['status']=='available' and metrics and metrics['fitPass']),
            pathDigest=digest(record.get('samplePaths',[])),record=record)
        results.append(result)
        with (out/'results.jsonl').open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(result,allow_nan=False)+'\n')
        print(json.dumps({key:result[key] for key in ('case','accepted','quality','metrics')}),flush=True)
        return result

    if args.direction_transfer_from:
        source_dir=Path(args.direction_transfer_from)
        parent_rows=[json.loads(line) for line in (source_dir/'results.jsonl').read_text(encoding='utf-8').splitlines()]
        parent_baselines={row['timeframe']:row for row in parent_rows if row['phase']=='baseline'}
        weekly_repeat=json.loads((source_dir/'summary.json').read_text(encoding='utf-8'))['weeklyRepeatIdentical']
        for tf in ('1Day','4Hour','2Hour','1Hour'):
            settings=starts[tf]
            for factor,value in (('history_limit',16),('temperature',.3)):
                run(tf,'direction_transfer',{**settings,factor:value},factor,'weekly_one_factor_evidence')
                restored=run(tf,'restore',settings,factor,'parent_paper_baseline')
                if restored['pathDigest'] != parent_baselines[tf]['pathDigest']:
                    raise SystemExit(f'{tf} baseline no longer reproduces the parent study; stopped.')
    else:
        base=run('1Week','baseline',weekly)
        if base['record']['inputSha256'] != baseline['recentReplay']['forecast']['inputSha256']:
            raise SystemExit('Weekly input snapshot differs from the saved reference; transfer testing stopped.')
        limits={'history_limit':(16,min(400,snapshots['1Week'][4])), 'temperature':(.3,1.1),
                'top_p':(.5,1.), 'sample_count':(1,64 if variant=='mini' else 16)}
        variations=[]
        for factor,edges in limits.items():
            for edge in edges:
                if edge != weekly[factor]: variations.append(run('1Week','perturb',{**weekly,factor:edge},factor))
        restored=run('1Week','restore',weekly)
        weekly_repeat=restored['pathDigest']==base['pathDigest']
        if not weekly_repeat:
            raise SystemExit('Fixed-seed weekly baseline did not reproduce; transfer testing stopped.')
        base_ic=base['metrics']['curveIC']
        harmful=[row for row in variations if row['quality']['status']=='available' and row['metrics'] and (
            (base['metrics']['terminalDirectionCorrect'] and not row['metrics']['terminalDirectionCorrect']) or
            (base_ic is not None and (row['metrics']['curveIC'] is None or row['metrics']['curveIC'] < base_ic-1e-9)))]
        for tf in ('1Day','4Hour','2Hour','1Hour'):
            start=starts[tf]; target=run(tf,'baseline',start)
            for factor in limits:
                choices=[]
                for row in harmful:
                    if row['factor'] != factor: continue
                    delta=row['parameters'][factor]-weekly[factor]
                    inverse=round(start[factor]-delta,10)
                    if factor in ('history_limit','sample_count'): inverse=int(inverse)
                    lo,hi={'history_limit':(16,min(400,snapshots[tf][4])), 'temperature':(.01,1.1),
                           'top_p':(.01,1.), 'sample_count':(1,64 if variant=='mini' else 16)}[factor]
                    if not lo<=inverse<=hi:
                        skipped.append(dict(timeframe=tf,factor=factor,source=row['case'],inverse=inverse,reason='Reflected change is outside declared supported bounds; not clipped.'))
                        continue
                    choices.append((row,inverse))
                if not choices: continue
                source,inverse=max(choices,key=lambda pair: (
                    not pair[0]['metrics']['terminalDirectionCorrect'],
                    -(pair[0]['metrics']['curveIC'] if pair[0]['metrics']['curveIC'] is not None else -1)))
                run(tf,'inverse',{**start,factor:inverse},factor,source['case'])
                control=run(tf,'restore',start,factor,source['case'])
                if control['pathDigest'] != target['pathDigest']:
                    raise SystemExit(f'{tf} control did not reproduce; remaining transfers stopped.')
    summary=[]
    for row in results:
        metrics=row['metrics'] or {}
        summary.append({**{key:row[key] for key in ('case','timeframe','phase','factor','source','accepted')},**row['parameters'],
            **{key:metrics.get(key) for key in ('terminalDirectionCorrect','curveIC','curveRankIC','supertrendStateAgreement','supertrendPersistenceAgreement','actualFlipSteps','predictedFlipSteps','reversalEvidence','priceMae','unchangedCloseMae','meanSignedError','priceMatchFraction','terminalReturnPercent','actualReturnPercent')},
            'validPaths':row['quality']['validPaths'],'requestedPaths':row['quality']['requestedPaths']})
    with (out/'summary.csv').open('w',newline='',encoding='utf-8') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(summary[0])); writer.writeheader(); writer.writerows(summary)
    (out/'summary.json').write_text(json.dumps(dict(results=summary,skipped=skipped,weeklyRepeatIdentical=weekly_repeat,
        normalForecastWorkflowUnchanged=True,appPreferencesChanged=False,modelCalls=len(results)),indent=2),encoding='utf-8')
    print(json.dumps(dict(event='complete',output=str(out),calls=len(results))),flush=True)


if __name__=='__main__':
    main()
