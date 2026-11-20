"""Inventory, verify and reclassify preserved forecast evidence without inference."""
# Entity: Trading
# Relationship: Freezes the original study inventory and generates the separate FrogTrader mapping report from saved model and comparator results.

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import sys
from collections import defaultdict
from datetime import datetime, timezone
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'apps' / 'python-models'))
from app.python_models.frogtrader_registry import PROFILES, PROFILE_VERSION, live_uses, study_use
from app.python_models.trading_forecast_qualification import (STUDY, QUALIFICATION_RULE, PRIMITIVE_TESTS, read, market_outcomes,
    rated_paths, qualify_primitive, study_evidence)
from app.python_models.frogtrader_study import comparator_cases, discovery_cases, discovery_inference_reason, DISCOVERY
from app.python_models.frogtrader_evaluation import count_effect, contribution_totals, primitive_votes
from app.python_models.trading_forecast import _MODELS, KRONOS_SOURCE_REVISION, _timestamp

OUTPUT = ROOT / 'outputs' / 'frogtrader-study-mapping'
ORIGINALS = [STUDY, ROOT / 'outputs' / 'trader-input-sensitivity-2026-11-15',
             ROOT / 'outputs' / '01a1a895-17eb-70f2-aaa7-825737e1b728']


def inventory():
    for root in ORIGINALS:
        for path, directories, names in os.walk(root):
            directories[:] = sorted(d for d in directories if d not in {'.venv', 'node_modules', '__pycache__'})
            for name in sorted(names):
                file = Path(path) / name
                relative = file.relative_to(ROOT)
                if set(relative.parts) & {'data', 'trials', 'bolt', 'pattern', 'garch', 'raw', 'native-models', 'ranking', 'lower', 'backtest-sources'}:
                    role = 'raw-evidence'
                elif file.suffix.lower() in {'.xlsx', '.png', '.jpg', '.md'}:
                    role = 'presentation'
                else:
                    role = 'derived-or-provenance'
                with file.open('rb') as stream:
                    yield relative.as_posix(), dict(role=role, sha256=hashlib.file_digest(stream, 'sha256').hexdigest())


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        stream.write(value)


def mapping():
    discovery = STUDY / 'broad-discovery-2026-11-16'
    summary = discovery / 'reports' / '20261116T184525Z' / 'task-tables.json'
    manifest = read(discovery / 'manifest-v4.json')
    table = read(summary)
    rows = live_uses()
    for candidate in manifest['candidates']:
        row = study_use(candidate)
        entries = [x for x in table if x['candidate'] == candidate['id']]
        row.update(studyEvidence=[summary.relative_to(STUDY).as_posix(), 'broad-discovery-2026-11-16/raw/'],
                   coverage=[{key: x.get(key) for key in ('timeframe', 'horizon', 'scheduled', 'attempted', 'outputs', 'marketDateClusters',
                                                          'baselineLoss', 'meanLoss', 'reasons')} for x in entries])
        if not any(x['outputs'] for x in entries):
            row['runtimeAdapter'] = 'UNAVAILABLE'
            row['notes'] = 'No successful candidate output in the retained screen; consult attempt counts and failure reasons.'
        rows.append(row)
    with (STUDY / 'comparators.csv').open(encoding='utf-8-sig', newline='') as stream:
        comparators = list(csv.DictReader(stream))
    for name, method, native, task in (
        ('pattern', 'GaussianNB', 'classScores, predictedDirection and completed training origins', 'direction'),
        ('bolt', 'Chronos-Bolt Tiny', 'median and marginal quantiles', 'return'),
    ):
        receipts = [r for r in comparators if r['model'] == name]
        rows.append({**study_use(dict(task=task, method=method, id=f'original-study/{name}',
                                     primaryMetric='terminal direction, compared against H-bar momentum', baseline='study trend baseline')),
                     'nativeOutput': native, 'studyEvidence': ['comparators.csv', f'{name}/'],
                     'coverage': dict(scheduled=len(receipts), available=sum(r['status'] == 'available' for r in receipts))})
    rows.extend([
        dict(modelProfileId='original-study/kronos-mini', modelFamily='Kronos-mini', oldTask='paired control',
             nativeOutput='Sampled OHLC trajectories', supportedPrimitives=['DIRECTION', 'BARRIER', 'CONTINUATION', 'EXCURSION_SIZE'],
             countTargets=[], qualificationMetric='paired cohort metrics', baseline='historical momentum', studyEvidence=['trials/', 'comparison-lock.json'],
             runtimeAdapter='RESEARCH_ONLY', notes='Separate Mini checkpoint and restored weekly setting record. Small remains the explicit comparison-lock runtime profile.'),
        {**study_use(dict(task='ranking', method='LightGBM LambdaRank', id='lightgbm-ranking-market-pooled',
                         primaryMetric='same-date RankIC and gross spread', baseline='momentum and shifted-label control')),
         'studyEvidence': ['broad-discovery-2026-11-16/ranking/', 'broad-discovery-2026-11-16/ranking-manifest.json'],
         'coverage': {'receipts': 16, 'dateWindows': 4}, 'notes': 'Negative mean RankIC; shifted-label control had larger gross spread. No Count use.'},
    ])
    return rows


def report(rows):
    lines = ['# FrogTrader study mapping', '',
             'This inventory maps archived results to eligible questions. Each live evaluation records its own qualification.', '',
             '- Original archive includes fixed outputs, invalid paths, failed cases, comparator predictions, sensitivity, GARCH and paper simulations.',
             '- The previous window fit, parameter search, replay and AND gate experiments remain historical evidence.',
             '- Runtime reads exact fixed-profile history. Timing, ranks, marginal quantiles and raw range alone produce no vote.',
             '- Hourly LightGBM barrier had 18/24 correct outcomes and only 5/11 directional events correct. The longer-frame results contradicted a universal win.',
             '- Ridge improved some 4H return error. TimesFM, Bolt and Kronos helped different horizons. Chronos-2 context changes were mixed.',
             '- Gaussian GARCH had mixed QLIKE vs constant variance. The zero-mean arch experiment is a separate profile.',
             '- The hourly tail fixture caught 0/3 tails despite 21/24 total correct. Never qualify that result on accuracy.',
             '- The study did not establish profitability, a universal model or a final Turtle strategy.', '',
             '### Study script disposition', '',
             '- **Keep** frozen snapshot and window readers, artifact identity checks, path validity metrics and chronology checks in `scripts/trading-forecast-study.py`.',
             '- **Reuse** the existing forecast and variance owners through Python. Runtime imports none of the study scripts.',
             '- **Archive as research** the sensitivity and parameter sweeps, replay-gate summaries, and the component strategy and agreement simulations in `scripts/trading-forecast-paper-backtest.py`.',
             '- **Keep** `scripts/trading-study-workbook.mjs` and the original workbook as historical presentation. This mapping is a separate artifact.',
             '- **Remove from live entry points** recent-fit control, tuning, assignment admission and intervention. Historical backtest and job records keep their identities.', '',
             '| Model / profile | Old task | Native output | Primitive | Count targets | Metric | Baseline | Coverage | Runtime | Evidence |',
             '|---|---|---|---|---|---|---|---|---|---|']
    for row in rows:
        coverage = row.get('coverage')
        if isinstance(coverage, list):
            coverage = '; '.join(f'{x["timeframe"]} {x["outputs"]}/{x["scheduled"]}' for x in coverage)
        fields = [f'{row["modelFamily"]} / {row["modelProfileId"]}', row.get('oldTask'), row['nativeOutput'],
                  ', '.join(row['supportedPrimitives']), ', '.join(row['countTargets']), row['qualificationMetric'], row['baseline'],
                  coverage, row['runtimeAdapter'], ', '.join(row['studyEvidence'])]
        lines.append('| ' + ' | '.join(str(x if x else '—').replace('|', '\\|') for x in fields) + ' |')
    return '\n'.join(lines) + '\n'


def walk_forward():
    """Reuse immutable forecasts. A held-out target enters the outcome column only after its Count is fixed."""
    windows, audit = [], []
    for source in sorted((STUDY / 'data').glob('*.json')):
        symbol, _, frame = source.stem.rpartition('-')
        if frame not in PROFILES:
            continue
        profile = dict(PROFILES[frame])
        horizon = profile['horizon']
        outcomes = market_outcomes(symbol, frame, horizon)
        if not outcomes:
            continue
        context = dict(marketData=dict(symbol=symbol, timeframe=frame, feed='iex', adjustment='raw'),
                       horizon=horizon, cutoff=outcomes[-1]['targetEnd'], sourceRevision=KRONOS_SOURCE_REVISION)
        streams = []

        def register(name, model_id, native, primitive, cases, scheduled, runtime, source_artifact, reason=None, runtime_reason=None):
            q = qualify_primitive(primitive, cases, scheduled) if primitive in PRIMITIVE_TESTS else {}
            status = q.get('status', 'UNAVAILABLE')
            if reason and reason.startswith('Archived execution:') and not cases:
                status = 'UNAVAILABLE'
            spec = PRIMITIVE_TESTS.get(primitive)
            audit.append(dict(symbol=symbol, timeframe=frame, horizon=horizon, model=name, profile=model_id,
                              nativeOutput=native, primitive=primitive, countTarget=('Size' if primitive.endswith('_SIZE')
                              else 'Count' if primitive in ('DIRECTION','CONTINUATION','BARRIER') else 'Evidence'),
                              metric=spec.metric if spec else '', baseline=q.get('baseline'), cases=len(cases),
                              scheduled=scheduled, historicalResult=status, score=q.get('score'), baselineScore=q.get('baselineScore'),
                              applicable=bool(spec), runtime=runtime, runtimeReason=runtime_reason,
                              reason=reason or q.get('reason'), source=source_artifact))
            if runtime == 'LIVE' and spec:
                streams.append((model_id, primitive, cases))

        returns = 200 if frame == '1Week' else 600
        for variant in ('small', 'mini'):
            ref, rev, tok, trev, _ = _MODELS[variant]
            record = dict(context, modelRef=ref, modelRevision=rev, tokenizerRef=tok, tokenizerRevision=trev)
            native, vols, scheduled, why = study_evidence(record, dict(profile, model_variant=variant), returns)
            for primitive, classes in [('DIRECTION', (-1,0,1)), ('BARRIER', (0,1,2)), ('CONTINUATION', (0,1)), ('EXCURSION_SIZE', None)]:
                register('Kronos '+variant, 'kronos/'+variant, 'Sampled OHLC', primitive,
                         rated_paths(native, primitive, outcomes, classes), scheduled, 'LIVE','trials/', why)
            if variant == 'small':
                for case in vols:
                    receipt = read(STUDY / 'garch' / case['receipt'])
                    case.update(nativeVariance=float(np.mean(receipt['forecast']['varianceForecast'])), reference=receipt['constantVariance'])
                register('GARCH', 'garch', 'Conditional variance', 'VOLATILITY_SIZE', vols, scheduled, 'LIVE','garch/')
        comparators, scheduled = comparator_cases(context, profile)
        for name in ('bolt', 'pattern'):
            register('Chronos-Bolt' if name=='bolt' else 'GaussianNB', name, 'Median close' if name=='bolt' else 'Shape class',
                     'DIRECTION', comparators.get(name, []), scheduled, 'LIVE',name+'/')
        candidates, archived = discovery_cases(context)
        for candidate in candidates:
            role = study_use(candidate)
            primitive = next(iter(role['supportedPrimitives']), 'EVIDENCE')
            cases, total, why = archived.get(candidate['id'], ([],0,'No matching receipt.'))
            register(candidate['method'], candidate['id'], role['nativeOutput'], primitive, cases, total,
                     role['runtimeAdapter'], DISCOVERY+'/raw/', why,
                     discovery_inference_reason(candidate) if role['runtimeAdapter'] != 'LIVE' else None)
        register('LightGBM LambdaRank','lightgbm-ranking-market-pooled','Relative rank','EVIDENCE',[],0,
                 'RESEARCH_ONLY',DISCOVERY+'/ranking/', 'Cross-sectional ranks have no absolute-side vote.')

        snapshot = read(source)['rows']
        positions = {_timestamp(b['availableAfter']):i for i,b in enumerate(snapshot)}
        for target in outcomes:
            cutoff = _timestamp(target['cutoff'])
            admitted, contributions, receipts = set(), [], []
            for model_id, primitive, cases in streams:
                current = next((r for r in cases if _timestamp(r['cutoff']) == cutoff), None)
                if current is None:
                    continue
                prior = [r for r in cases if _timestamp(r['targetEnd']) <= cutoff]
                q = qualify_primitive(primitive, prior, len(prior))
                signal, reference = current['prediction'], None
                if primitive == 'VOLATILITY_SIZE':
                    if model_id == 'garch':
                        signal, reference = current['nativeVariance'], current['reference']
                    else:
                        i = positions.get(cutoff)
                        if i is not None:
                            closes = [r['close'] for r in snapshot[max(0,i-600):i+1]]
                            reference = float(np.mean(np.diff(np.log(closes))**2)) if len(closes)>200 else None
                elif primitive == 'EXCURSION_SIZE':
                    if isinstance(signal, list):
                        reference = current['baseline']
                    elif prior:
                        reference = float(np.mean([r['actual'] for r in prior]))
                votes = primitive_votes(primitive, signal, reference, target['trend'])
                effect, _ = count_effect(primitive, q['status'], True, True, votes, model_id, admitted)
                contributions.append(dict(primitive=primitive, applicable=True, currentInference='AVAILABLE',
                                          qualification=q, nativeSourceId=model_id, votes=effect))
                if effect is not None:
                    receipts.append(dict(profile=model_id, primitive=primitive, votes=effect, receipt=current['receipt'],
                                         priorReceipts=[r['receipt'] for r in prior]))
            totals = contribution_totals(contributions)
            windows.append(dict(symbol=symbol,timeframe=frame,horizon=horizon,cutoff=target['cutoff'],
                targetEnd=target['targetEnd'], targets=target['targets'],originClose=target['originClose'],
                terminalClose=target['terminalClose'], realizedReturn=target['terminalClose']/target['originClose']-1,
                excursions=target['labels']['EXCURSION_SIZE'], **totals, contributors=receipts))
    return windows, audit


def save_count_validation():
    windows, audit = walk_forward()
    output = OUTPUT / ('count-validation-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    output.mkdir()
    write(output/'cutoffs.json',json.dumps(dict(rule=QUALIFICATION_RULE, windows=windows),allow_nan=False))
    groups = defaultdict(list)
    for row in windows:
        for field in ('bullCount','bearCount','bullSize','bearSize'):
            groups[(row['timeframe'],row['horizon'],field,row[field],row[field+'Coverage'])].append(row)
    bins = []
    for (frame,h,field,value,coverage), rows in sorted(groups.items()):
        rets = [r['realizedReturn'] * (1 if field.startswith('bull') else -1) for r in rows]
        bins.append(dict(timeframe=frame,horizon=h,field=field,value=value,coverage=coverage,
                         observations=len(rows),dates=len({r['cutoff'] for r in rows}),
                         meanSideReturn=float(np.mean(rets)),medianSideReturn=float(np.median(rets)),
                         meanFavorableLogExcursion=float(np.mean([r['excursions'][0 if field.startswith('bull') else 1] for r in rows])),
                         meanAdverseLogExcursion=float(np.mean([r['excursions'][1 if field.startswith('bull') else 0] for r in rows])),
                         positiveRate=float(np.mean(np.array(rets)>0))))
    for name, data in [('count-bins',bins),('model-audit',audit)]:
        with (output/(name+'.csv')).open('x',encoding='utf-8',newline='') as stream:
            writer = csv.DictWriter(stream,fieldnames=list(data[0]))
            writer.writeheader()
            writer.writerows(data)
    print(f'{len(windows)} historical cutoffs, {len(bins)} Count/coverage bins, {len(audit)} audit rows: {output}', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('freeze', 'map', 'verify', 'validate-count'))
    action = parser.parse_args().action
    manifest = OUTPUT / 'original-study-sha256.json'
    if action == 'validate-count':
        save_count_validation()
    elif action == 'freeze':
        files = dict(inventory())
        write(manifest, json.dumps(files, indent=2))
        print(f'Frozen {len(files)} original files.')
    elif action == 'verify':
        before, after = read(manifest), dict(inventory())
        if before != after:
            raise SystemExit(f'Study mismatch: {[k for k in before.keys() | after.keys() if before.get(k) != after.get(k)][:20]}')
        print(f'Verified {len(before)} preserved files ({sum(r["role"] == "raw-evidence" for r in before.values())} raw evidence).')
    else:
        rows = mapping()
        write(OUTPUT / 'registry-study-map.json', json.dumps(dict(version=PROFILE_VERSION, profiles=rows), indent=2))
        write(OUTPUT / 'FrogTraderStudyMapping.md', report(rows))
        print(f'Mapped {len(rows)} study and runtime profiles.')


if __name__ == '__main__':
    main()
