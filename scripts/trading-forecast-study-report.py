"""Export measured study evidence without selecting or changing model settings."""
# Entity: Trading
# Relationship: Summarizes frozen forecast outputs, factor contrasts, path integrity and aligned comparator losses into the requested research report and data exports.

import argparse
from collections import Counter,defaultdict
import csv
import importlib.util
import json
from pathlib import Path
import statistics
import math

spec=importlib.util.spec_from_file_location('study',Path(__file__).with_name('trading-forecast-study.py'))
study=importlib.util.module_from_spec(spec); spec.loader.exec_module(study)


def average(values):
    values=[v for v in values if isinstance(v,(int,float)) and math.isfinite(v)]
    return statistics.mean(values) if values else None


def save_json(path,value):
    path.write_text(json.dumps(value,indent=2,allow_nan=False),encoding='utf-8')


def save_csv(path,rows):
    if not rows: return
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields); writer.writeheader(); writer.writerows(rows)


def usable(row):
    m=row.get('metrics') or {}
    return m.get('quality',{}).get('status')=='available' and bool(m.get('valid'))


def regime(row):
    history=row.get('indicatorHistory') or (row.get('record') or {}).get('history',[])
    h=row['configuration']['horizon']; closes=[r['close'] for r in history[-h-1:]]
    if len(closes)!=h+1: return 'unavailable'
    total=sum(abs(b-a) for a,b in zip(closes,closes[1:]))
    er=abs(closes[-1]-closes[0])/total if total else 0
    return 'choppy' if er<.3 else 'directional' if er>.6 else 'intermediate'


def summarize(rows):
    moving=[r for r in rows if r['outcome'].get('actualDirection')]
    qualified=[r for r in moving if usable(r)]
    nonempty=[r for r in moving if (r.get('metrics') or {}).get('valid')]
    raw=[r for r in moving if (r.get('metrics') or {}).get('raw')]
    return dict(scheduled=len(rows),moving=len(moving),flat=sum(r['outcome'].get('actualDirection')==0 for r in rows),
        dataUnavailable=sum(r['outcome']['status']!='available' for r in rows),
        rawHits=sum(r['metrics']['raw']['terminalDirectionCorrect'] is True for r in raw),rawAvailable=len(raw),
        coherentHits=sum(r['metrics']['valid']['terminalDirectionCorrect'] is True for r in nonempty),coherentAvailable=len(nonempty),
        usableHits=sum(r['metrics']['valid']['terminalDirectionCorrect'] is True for r in qualified),usable=len(qualified),
        baselineHits=sum(r['outcome']['trendBaselineCorrect'] is True for r in moving),
        strictPasses=sum(bool((r.get('metrics') or {}).get('strictAccepted')) for r in rows),
        rawMaeRatio=average(r['metrics']['raw']['meanPriceErrorRatio'] for r in raw),
        usableMaeRatio=average(r['metrics']['valid']['meanPriceErrorRatio'] for r in qualified),
        meanChangedDirection=sum(bool((r.get('metrics') or {}).get('filterDirectionChanged')) for r in rows))


def factor_rows(out,rows):
    bykey={r['case']:r for r in rows}; result=[]
    design=study.read(out/'parameter-matrix.json')
    for cell,configs in design.items():
        symbol,tf=cell.split('-',1); data,_=study.dataset(str(out),symbol,tf)
        def case(config):
            key=study.digest(dict(symbol=symbol,timeframe=tf,window=f'{tf}-09',configuration=study.canonical(config),snapshot=data['snapshotHash']))
            return bykey.get(key)
        base=case(study.baseline(tf))
        if not base: continue
        for factor,config in configs:
            current=case(config)
            if not current: continue
            a=(base.get('metrics') or {}).get('valid') or {}; b=(current.get('metrics') or {}).get('valid') or {}
            qa=(base.get('metrics') or {}).get('quality',{}); qb=(current.get('metrics') or {}).get('quality',{})
            row=dict(symbol=symbol,timeframe=tf,factor=factor,baselineCase=base['case'],changedCase=current['case'],
                baselineValue=study.baseline(tf).get(factor),changedValue=config.get(factor),
                kind='mixed interaction screen' if factor=='mixed' else 'multi-factor known recipe' if factor=='known-recipe' else 'paired one-factor probe',
                baselineValid=qa.get('validPaths'),changedValid=qb.get('validPaths'),requested=config['sample_count'],
                qualityPassed=usable(current),terminalCorrect=b.get('terminalDirectionCorrect'),
                wickPassed=b.get('priceMatchFraction',0)>.5,curvePassed=b.get('curvePass'),baselineErrorPassed=b.get('baselinePass'),
                strictPassed=(current.get('metrics') or {}).get('strictAccepted'),configuration=json.dumps(config,sort_keys=True))
            for key in ('terminalReturnPercent','signedBias','curveIC','priceMatchFraction','priceMae'):
                row['baseline_'+key]=a.get(key); row['changed_'+key]=b.get(key)
                row['delta_'+key]=b[key]-a[key] if a.get(key) is not None and b.get(key) is not None else None
            for prefix,trial in [('baseline',base),('changed',current)]:
                st=((trial.get('metrics') or {}).get('supertrend') or {}).get('mean') or {}
                row[prefix+'_projectedFlips']=json.dumps(st.get('projectedFlips'))
                row[prefix+'_missedFlips']=st.get('missedFlips'); row[prefix+'_falseFlips']=st.get('falseWarnings')
            result.append(row)
    return result


def gate_rows(rows):
    groups=defaultdict(list); result=[]
    for r in rows:
        if r['arm']=='fixed': groups[(r['symbol'],r['timeframe'],r['configuration']['model_variant'])].append(r)
    for (symbol,tf,model),group in groups.items():
        group.sort(key=lambda r:r['window'])
        for policy in ('none','strict','terminal','loose_or'):
            bysplit=defaultdict(list)
            for previous,current in zip(group,group[1:]):
                if not previous.get('actual') or not current.get('record',{}).get('history'): continue
                if study._timestamp(previous['actual'][-1]['timestamp'])!=study._timestamp(current['record']['history'][-1]['timestamp']): continue
                if not current['outcome'].get('actualDirection'): continue
                pm=(previous.get('metrics') or {}).get('valid') or {}
                passed=(policy=='none' or usable(previous) and
                    (previous['metrics']['strictAccepted'] if policy=='strict' else pm.get('terminalDirectionCorrect') is True if policy=='terminal'
                     else pm.get('terminalDirectionCorrect') is True or pm.get('baselinePass') is True))
                use=passed and usable(current); hit=use and current['metrics']['valid']['terminalDirectionCorrect'] is True
                baseline=current['outcome']['trendBaselineCorrect'] is True
                bysplit[current['split']].append((use,hit,baseline,hit if use else baseline))
            for split,values in bysplit.items():
                result.append(dict(symbol=symbol,timeframe=tf,model=model,split=split,policy=policy,adjacentMovingWindows=len(values),
                    selected=sum(v[0] for v in values),correctSelected=sum(v[1] for v in values),baselineHits=sum(v[2] for v in values),
                    offlineHybridHits=sum(v[3] for v in values)))
    return result


def run(out):
    rows=[]
    for path in sorted((out/'trials').glob('*.json')):
        r=study.read(path)
        r['outcome']=study.frozen_outcome(str(out),r['symbol'],r['timeframe'],r['window'])
        rows.append(r)
    fixed=[r for r in rows if r['arm']=='fixed']; groups=defaultdict(list)
    for r in fixed: groups[(r['symbol'],r['timeframe'],r['configuration']['model_variant'],r['split'])].append(r)
    cells=[dict(symbol=s,timeframe=tf,model=m,split=split,**summarize(group)) for (s,tf,m,split),group in sorted(groups.items())]
    regimes=defaultdict(list)
    for r in fixed: regimes[(r['timeframe'],r['configuration']['model_variant'],r['split'],regime(r))].append(r)
    regime_table=[dict(timeframe=tf,model=m,split=split,regime=reg,**summarize(group)) for (tf,m,split,reg),group in sorted(regimes.items())]
    trials=[]; rejection=[]; st=[]
    for r in rows:
        m=r.get('metrics') or {}; valid=m.get('valid') or {}; raw=m.get('raw') or {}; quality=m.get('quality') or {}
        trials.append(dict(case=r['case'],arm=r['arm'],symbol=r['symbol'],timeframe=r['timeframe'],window=r['window'],split=r['split'],
            cutoff=r['cutoff'],status=r['status'],reason=r.get('reason'),regime=regime(r),**r['configuration'],
            **{'valid_'+k:v for k,v in valid.items() if not isinstance(v,(dict,list))},
            rawTerminalReturn=raw.get('terminalReturnPercent'),rawDirectionCorrect=raw.get('terminalDirectionCorrect'),
            **{'quality_'+k:v for k,v in quality.items()},strictAccepted=m.get('strictAccepted'),seconds=r.get('seconds')))
        for v in m.get('validity',{}).get('violations',[]):
            for reason in v['reasons']:
                rejection.append(dict(case=r['case'],path=v['path'],bar=v['bar'],numericalBoundaryOnly=v['numericalBoundaryOnly'],**reason))
        if r['arm']=='fixed':
            events=m.get('supertrend') or {}; projected=events.get('mean')
            st.append(dict(case=r['case'],symbol=r['symbol'],timeframe=r['timeframe'],split=r['split'],model=r['configuration']['model_variant'],
                actualFlips=len(events.get('actualFlips',[])),projectedAvailable=bool(projected),qualityAvailable=usable(r),
                matched=(projected or {}).get('matched',0),missed=(projected or {}).get('missedFlips',len(events.get('actualFlips',[]))),
                false=(projected or {}).get('falseWarnings',0),signedLags=json.dumps((projected or {}).get('signedLagBars',[])),
                stateMatches=(projected or {}).get('stateMatches'),persistenceMatches=(projected or {}).get('persistenceStateMatches')))
    factors=factor_rows(out,rows); gates=gate_rows(rows)
    garch=[]
    for path in sorted((out/'garch').glob('*.json')):
        r=study.read(path); a=r.get('garchScore',{}); b=r.get('baselineScore',{})
        garch.append(dict(symbol=r['symbol'],timeframe=r['timeframe'],window=r['window'],split=r['split'],status=r['status'],reason=r.get('reason'),
            units=r['units'],historyReturns=r['historyReturns'],QLIKE=a.get('QLIKE'),baselineQLIKE=b.get('QLIKE'),
            deltaQLIKE=a['QLIKE']-b['QLIKE'] if a and b else None,
            MSE=a.get('MSE'),baselineMSE=b.get('MSE'),
            observedLowerIntervals=sum(x.get('status')=='available' for x in r.get('lowerRealized',[])),
            lowerCoverage='Observed-increment RV only; expected intermediate calendar coverage not yet certified. Excluded from complete-RV claims.'))
    comparators=[]
    for name in ('pattern','bolt'):
        for path in sorted((out/name).glob('*.json')):
            r=study.read(path); outcome=r.get('outcome') or study.frozen_outcome(str(out),r['symbol'],r['timeframe'],r['window'])
            m=r.get('metrics') or r
            comparators.append(dict(model=name,symbol=r['symbol'],timeframe=r['timeframe'],window=r['window'],split=r['split'],
                status=r['status'],reason=r.get('reason'),actualDirection=outcome.get('actualDirection'),
                terminalCorrect=m.get('terminalDirectionCorrect'),baselineCorrect=outcome.get('trendBaselineCorrect'),
                priceMae=m.get('priceMae'),flatMae=m.get('unchangedCloseMae'),seconds=r.get('seconds'),
                trainingExamples=r.get('trainingExamples'),pointStatistic=r.get('pointStatistic','direction classifier')))
    completed=sum((r.get('record') or {}).get('modelExecution')=='completed' for r in rows)
    coverage=dict(generatedAt=study.pd.Timestamp.now(tz='UTC').isoformat(),distinctKronosCases=len(rows),actualKronosExecutions=completed,
        fixedDevelopment=sum(r['split']=='development' for r in fixed),fixedConfirmation=sum(r['split']=='confirmation' for r in fixed),
        parameterCases=sum(r['arm'].startswith('parameter') for r in rows),plannedFixedCases=800,
        plannedParameterEntries=sum(len(c) for c in study.read(out/'parameter-matrix.json').values()),
        statuses=dict(Counter(r['status'] for r in rows)),caseIds=[r['case'] for r in rows],
        garchRecords=len(garch),garchAvailable=sum(r['status']=='available' for r in garch),
        patternRecords=sum(r['model']=='pattern' for r in comparators),boltRecords=sum(r['model']=='bolt' for r in comparators),
        winnerSelection='Removed per latest owner instruction; characterize factors, do not optimize or promote settings.',
        loadedApp='NOT YET VERIFIED',paperBacktest='NOT YET EXECUTED',lowerRV='Coverage audit pending; primary squared-return scores remain usable.')
    for name,table in [('trials',trials),('cells',cells),('regimes',regime_table),('factor-effects',factors),('path-rejections',rejection),
                       ('supertrend-events',st),('garch-benchmark',garch),('replay-gates',gates),('comparators',comparators)]:
        save_csv(out/(name+'.csv'),table)
    save_json(out/'coverage.json',coverage)
    save_json(out/'analysis.json',dict(coverage=coverage,cells=cells,regimes=regime_table,gates=gates))
    text=['# Kronos and comparator study','',f"Evidence snapshot: {coverage['generatedAt']}",'',
        f"{completed} distinct completed Kronos executions retained. {coverage['fixedDevelopment']}/400 fixed development and {coverage['fixedConfirmation']}/400 fixed confirmation forecasts. This report is partial until the planned coverage and checks finish.",'',
        '## A. Bottom line','',
        'No operating configuration or trading edge is declared from this parameter search. The owner changed the objective to bounded factor characterization. Failed and invalid outputs remain in the dataset. Seeds and paths are not independent market windows.','',
        '## B. Implementation and paper alignment','',
        'Kronos uses the pinned upstream model/tokenizer pair and authentic predict_batch samples. The mean is the arithmetic mean of samples; the valid-path display cohort is separately scored. The small checkpoint is the paper-aligned primary model; mini is a paired control, not the paper benchmark. Hourly/daily contexts and T0.6/p0.9/N10 follow the paper task settings. Weekly48/H5/T0.5/p0.75/N16 is a custom experiment.','',
        'The source audit reconstructed the initial owner SHA256 values after removing only the two reviewed study-read/saved-cutoff additions in memory. Original data are not rewritten. Calendar availability, window identity, checkpoint and complete input snapshots are checked before new stages.','',
        'Chronos-Bolt Tiny is a different model: its plotted point estimate is its native median, never mislabeled as a Kronos-style ensemble mean. GARCH is conditional variance, not direction. GaussianNB is a normalized-close pattern classifier with uncalibrated scores.','',
        '## C. Fixed-setting market results','',
        '| Split | Model | Market | Frame | Moving | Raw hits | Usable hits / coverage | Trend baseline hits | MAE / flat, usable |',
        '|---|---|---|---|---:|---:|---:|---:|---:|']
    for r in cells:
        ratio='n/a' if r['usableMaeRatio'] is None else f"{r['usableMaeRatio']:.3f}"
        text.append(f"| {r['split']} | {r['model']} | {r['symbol']} | {r['timeframe']} | {r['moving']} | {r['rawHits']} | {r['usableHits']} / {r['usable']} | {r['baselineHits']} | {ratio} |")
    text+=['','Usable coverage requires at least75% coherent complete paths under the unchanged existing rule. Raw direction does not establish valid OHLC for Supertrend. A ratio below1 beats the unchanged-price error baseline. Counts are small and paired across shared dates.','',
        '## D. Factors and bounds','',
        'Input context16–400; temperature0.3–1.5; top-p0.5–1; top-k0,1,2,5,10,50; sample counts1,4,8,10,16; seeds443–447. One-factor upper context probes are160/128/180/128/128 for1H/2H/4H/1D/1W. Context400 occurs in mixed cases with≤8 samples, not an isolated400-context test. Positive top-k replaces top-p; top-k1 is greedy, so repeated seeds are one effective configuration.','',
        'factor-effects.csv records exact baseline/changed values, terminal-return/bias/curve/wick/error deltas, validity and Supertrend changes. Mixed-case associations cannot be interpreted as isolated causal effects. No too-high→lower-X correction rule has been established.','',
        '## E. What works, fails and remains unknown','',
        'Real model execution, retained raw samples, aligned frozen targets and fixed-setting cross-market comparisons work. Some individual historical fits are good and others fail under identical settings. A passing mean-price fit is not equivalent to detecting a Supertrend reversal. supertrend-events.csv counts flips, missed and false events separately; no-reversal windows demonstrate continuation only.','',
        f"GARCH primary benchmark: {coverage['garchAvailable']}/{len(garch)} available windows, squared percent log-return residuals, compared with constant pre-cutoff variance. Lower-source results currently mean observed-increment RV, not certified complete realized variance. No band-containment scoring is used.",'',
        '## F. Conditional use and paper backtest','',
        'A proposed signal must earn its place against simpler baselines on separate windows. replay-gates.csv applies prior-window gates only to the next truly adjacent window; no gap is bridged and no current target decides its own admission. Gate hybrids are offline diagnostics, not a deployed fallback. The combined two-model/Supertrend/POC/SR/GARCH paper strategy is not yet executed. No broker orders were placed.','',
        '## G. Exact evidence and limitations','',
        'Raw immutable results: trials/<case>.json and trials.jsonl. Frozen source: data/, windows.json, manifest.json. Full source revision check: method-revision.json. Factor design: parameter-matrix.json. Complete export inventory: coverage.json. Other real-model outputs: bolt/, pattern/, garch/. The original study and protected records remain separate and must pass final hash/readback verification.','',
        'Remaining: complete run budget, independent confirmation coverage, tokenizer reconstruction diagnostics, lower-RV source coverage, final preservation readback, loaded selector screenshots and offline paper backtest. Runtime wall measurements include long pauses/host contention and are not clean latency benchmarks.','',
        'Sources: [Kronos paper](https://arxiv.org/abs/2508.02739), [Kronos upstream](https://github.com/shiyu-coder/Kronos), [Chronos-Bolt](https://huggingface.co/amazon/chronos-bolt-tiny), [Supertrend](https://www.tradingview.com/support/solutions/43000634738-supertrend/).']
    (out/'StudyReport.md').write_text('\n'.join(text)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in coverage.items() if k!='caseIds'},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--output',default=str(study.ROOT/'outputs/trader-kronos-study-2026-11-15'))
    run(Path(parser.parse_args().output).resolve())
