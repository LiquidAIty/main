# Entity: Trading
# Relationship: Audits this annual study's failed model records and replaces only verified retries.

from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
import json
import math
import sys

import psutil

import forecast_procedure as procedure
from annual_forecasts import compatible
from app.python_models.forecast_components import COMPONENTS, forecast_recipe
from app.python_models.forecast_workbench import normalized_result, project_kronos_count
from app.python_models.trading_forecast import _timestamp


def kronos_evidence(row):
    saved = row['native']['candles']
    chart = saved['chart']
    targets = [point['timestamp'] for point in saved['points']]
    paths = saved['samplePaths']

    def usable(path):
        points = path['points']
        if len(targets) != 7 or [point['timestamp'] for point in points] != targets:
            return False
        for point in points:
            o, h, l, c, v = (point.get(key) for key in ('open', 'high', 'low', 'close', 'volume'))
            if not all(type(value) in (int, float) and math.isfinite(value) for value in (o, h, l, c, v)):
                return False
            if not (0 < l <= min(o, c) <= max(o, c) <= h and v >= 0):
                return False
        return True

    assert not saved.get('bridge', {}).get('points'), 'Inspect intervening candles before retrying this path.'
    verified = sum(usable(path) for path in paths)
    return dict(checkpoint=saved['modelRevision'], parameters=saved['parameters'], requestedPaths=chart['requestedPaths'],
                returnedPaths=len(paths), recordedValidPaths=chart['validPaths'], verifiedValidPaths=verified,
                issues=chart['qualityIssues'], rejectedPaths=chart['rejectedPaths'])


def retry_group(symbol, model, requests):
    recipe = forecast_recipe(COMPONENTS[model], '1Day')
    result = []
    for index, phase in requests:
        _, _, row = procedure.forecast(symbol, model, index, phase)
        if row['status'] == 'complete':
            if not compatible(row, symbol, model, index, recipe):
                raise ValueError(f'Retry for {symbol}/{model}/{row["studyIssue"]} failed provenance validation.')
            if row['observedNextCandle'] != procedure.DATA[symbol][index + 1]:
                raise ValueError('Retry outcome candle does not match the frozen market ledger.')
        result.append(row)
    return result


def publish_retry(path, replacements):
    if not replacements:
        return
    original = path.read_bytes()
    updated = []
    for line in original.splitlines(keepends=True):
        if not line.strip():
            updated.append(line)
            continue
        row = json.loads(line)
        replacement = replacements.pop(_timestamp(row['studyIssue']), None)
        if replacement is None:
            updated.append(line)
            continue
        if row['status'] not in ('error', 'unavailable'):
            raise ValueError('A forecast became usable before publication.')
        updated.append((json.dumps(replacement, allow_nan=False, separators=(',', ':')) + '\n').encode('utf-8'))
    if replacements:
        raise ValueError('A retry did not match an existing study record.')
    temporary = path.with_suffix('.repair.tmp')
    temporary.write_bytes(b''.join(updated))
    if path.read_bytes() != original:
        raise ValueError(f'Concurrent write detected in {path.name}.')
    temporary.replace(path)


def main():
    study = procedure.STUDY
    audit_path = study / 'forecast-repair-audit.json'
    if audit_path.exists():
        raise FileExistsError('An audit already exists for this annual dataset.')
    procedure.load_market()
    scope = procedure.SCOPE
    if procedure.read(study / 'forecast-progress.json')['stage'] != 'complete':
        raise ValueError('The annual forecast generation stage is incomplete.')
    records = []
    requests = {}
    originals = {}
    initial = Counter()
    for symbol in scope['symbols']:
        bars = procedure.DATA[symbol]
        cutoffs = {_timestamp(bar['availableAfter']): index - 1 for index, bar in enumerate(bars)
                   if bar['session'] in scope['scoredSessions']}
        # Each forecast is issued at the close immediately before its scored session.
        cutoffs = {_timestamp(bars[index]['availableAfter']): index for index in cutoffs.values()}
        for model in scope['models'] + scope['volatilityModels']:
            path = procedure.path_for(symbol, model)
            seen = set()
            digest = sha256()
            for line in path.read_bytes().splitlines(keepends=True):
                if not line.strip():
                    continue
                row = json.loads(line)
                at = _timestamp(row['studyIssue'])
                if row['symbol'] != symbol or row['component'] != model or at in seen or at not in cutoffs:
                    raise ValueError(f'Invalid forecast identity in {path.name}.')
                seen.add(at)
                initial[row['status']] += 1
                if row['status'] == 'complete':
                    digest.update(line)
                    continue
                index = cutoffs[at]
                record = dict(symbol=symbol, model=model, cutoff=at.isoformat(),
                              outcomeSession=bars[index + 1]['session'], originalStatus=row['status'],
                              originalReason=row.get('reason'), ledger=path.name)
                records.append(record)
                if row['status'] == 'unavailable':
                    if model != procedure.KRONOS:
                        raise ValueError(f'Unexpected unavailable model in {path.name}.')
                    evidence = record['rawPathAudit'] = kronos_evidence(row)
                    if not evidence['verifiedValidPaths']:
                        record.update(disposition='correctly_unavailable', status='unavailable', reason=row.get('reason'))
                        continue
                requests.setdefault((symbol, model), []).append((index, row['studyPhase'], record))
            if seen != set(cutoffs):
                raise ValueError(f'Incomplete cutoff coverage in {path.name}.')
            originals[path.name] = digest.hexdigest()

    audit = dict(status='retrying', initial=dict(initial), originallyUsableSHA256=originals, records=records)
    procedure.persist(audit_path, audit)
    print(f'Audited {len(records)} records. Retrying {sum(map(len, requests.values()))}.', flush=True)
    valid_retries = {}
    with ProcessPoolExecutor(max_workers=4, initializer=procedure.load_market) as workers:
        futures = {workers.submit(retry_group, symbol, model, [(index, phase) for index, phase, _ in batch]):
                   (symbol, model, batch) for (symbol, model), batch in requests.items()}
        for future in as_completed(futures):
            symbol, model, batch = futures[future]
            replacements = {}
            for row, (_, _, record) in zip(future.result(), batch, strict=True):
                record.update(status=row['status'], reason=row.get('reason'), reconstructedAt=row['reconstructedAt'],
                              seconds=row.get('seconds'))
                record['disposition'] = 'repaired' if row['status'] == 'complete' else 'retry_failed'
                if row['status'] == 'complete':
                    replacements[_timestamp(record['cutoff'])] = row
            path = procedure.path_for(symbol, model)
            valid_retries[path.name] = set(replacements)
            publish_retry(path, replacements)
            procedure.persist(audit_path, audit)
            print(f'{symbol} {model}: {len(valid_retries[path.name])}/{len(batch)} repaired', flush=True)

    final = Counter()
    for name, expected in originals.items():
        digest = sha256()
        path = study / 'forecasts' / name
        for line in path.read_bytes().splitlines(keepends=True):
            if not line.strip():
                continue
            row = json.loads(line)
            final[row['status']] += 1
            if row['status'] == 'complete' and _timestamp(row['studyIssue']) not in valid_retries.get(name, ()):
                digest.update(line)
        if digest.hexdigest() != expected:
            raise ValueError(f'Originally usable forecasts changed in {name}.')
    if sum(initial.values()) != sum(final.values()):
        raise ValueError('Repair changed the number of annual forecast records.')
    audit.update(status='complete', final=dict(final), verifiedOriginalForecasts=initial['complete'])
    procedure.persist(audit_path, audit)
    print(json.dumps(dict(final=final, dispositions=Counter(row['disposition'] for row in records))), flush=True)


def reproject_saved_kronos():
    study = procedure.STUDY
    path = study / 'forecast-repair-audit.json'
    audit = procedure.read(path)
    if audit['status'] != 'complete' or 'kronosProjection' in audit:
        raise ValueError('Require the completed original audit and one Kronos reprojection.')
    procedure.load_market()
    model = procedure.KRONOS
    spec = COMPONENTS[model]
    recipe = forecast_recipe(spec, '1Day')
    rows = []
    totals = Counter(audit['final'])
    for ticker in procedure.SCOPE['symbols']:
        bars = procedure.DATA[ticker]
        indexes = {_timestamp(bar['availableAfter']): index for index, bar in enumerate(bars)}
        ledger = procedure.path_for(ticker, model)
        original = ledger.read_bytes()
        corrected = []
        for line in original.splitlines(keepends=True):
            if not line.strip():
                corrected.append(line)
                continue
            record = json.loads(line)
            at = _timestamp(record['studyIssue'])
            i = indexes[at]
            origin = bars[i]
            outcome = bars[i+1]
            native = record['native']
            candles = native.get('candles')
            original_status = record['status']
            assert record['symbol'] == ticker and record['component'] == model and _timestamp(record['cutoff']) == at
            assert record['observedNextCandle'] == outcome
            if not candles or not candles.get('samplePaths'):
                assert compatible(record, ticker, model, i, recipe), 'Cannot recover raw samples from an unavailable forecast.'
                rows.append(dict(symbol=ticker,cutoff=at.isoformat(),outcomeSession=outcome['session'],
                                 originalStatus=original_status,status=original_status,
                                 evidence='retained accepted path; individual samples were not saved',
                                 retainedRecordSHA256=sha256(line).hexdigest()))
                corrected.append(line)
                continue
            assert candles['history'][-1]['close'] == origin['close']
            assert _timestamp(candles['cutoff']) == at
            assert record.get('modelRecipe', recipe) == recipe
            targets = [point['timestamp'] for point in candles['points']]
            ends = [procedure.SESSION_CLOSES[str(_timestamp(stamp).tz_convert(procedure.EASTERN).date())] for stamp in targets]
            assert len(targets) == 7 and _timestamp(targets[0]) == _timestamp(outcome['timestamp'])
            assert _timestamp(ends[0]) == _timestamp(outcome['availableAfter'])
            raw_hash = sha256(json.dumps(candles, sort_keys=True).encode()).hexdigest()
            if project_kronos_count(native, targets, ends, origin['close']):
                record.update(status='complete', origin=origin, history=record.get('history', bars[i-64:i+1]),
                              targets=[targets[0]], targetAvailability=[ends[0]], actual=[],
                              normalized=normalized_result(spec, native), modelRecipe=recipe,
                              marketData=dict(symbol=ticker,timeframe='1Day',feed='sip',adjustment='raw',regularSession=True),
                              evidenceMode='issued', issuedAt=record['studyIssue'])
                record.pop('reason', None)
                assert compatible(record, ticker, model, i, recipe)
            slots = native['countPath']
            rows.append(dict(symbol=ticker,cutoff=at.isoformat(),outcomeSession=outcome['session'],
                             originalStatus=original_status,status=record['status'],
                             validSamples=[step['validSamples'] for step in slots],rawKronosSHA256=raw_hash))
            totals[original_status] -= 1
            totals[record['status']] += 1
            assert raw_hash == sha256(json.dumps(record['native']['candles'], sort_keys=True).encode()).hexdigest()
            corrected.append((json.dumps(record, allow_nan=False, separators=(',', ':'))+'\n').encode('utf-8'))
        temporary = ledger.with_suffix('.projection.tmp')
        temporary.write_bytes(b''.join(corrected))
        if ledger.read_bytes() != original:
            raise ValueError(f'Concurrent write detected in {ledger.name}.')
        temporary.replace(ledger)
    # Re-open all ledgers to verify the preserved raw samples and unchanged non-Kronos forecasts.
    raw_evidence = {(row['symbol'], _timestamp(row['cutoff'])):row for row in rows}
    verified = Counter()
    for name, expected in audit['originallyUsableSHA256'].items():
        digest = sha256()
        for line in (study/'forecasts'/name).read_bytes().splitlines(keepends=True):
            if not line.strip():
                continue
            record = json.loads(line)
            verified[record['status']] += 1
            if record['component'] == model:
                key = (record['symbol'], _timestamp(record['studyIssue']))
                original = raw_evidence.pop(key)
                if 'rawKronosSHA256' in original:
                    assert original['rawKronosSHA256'] == sha256(json.dumps(record['native']['candles'], sort_keys=True).encode()).hexdigest()
                else:
                    assert original['retainedRecordSHA256'] == sha256(line).hexdigest()
            elif record['status'] == 'complete':
                digest.update(line)
        if not name.endswith(f'-{model}.jsonl'):
            assert digest.hexdigest() == expected, name
    assert not raw_evidence and verified == totals
    audit['kronosProjection'] = dict(method='valid sampled candles at each original exchange target',
        previousTotals=audit['final'],rawRecordsVerified=sum('rawKronosSHA256' in row for row in rows),records=rows)
    audit['final'] = dict(verified)
    procedure.persist(path, audit)
    print(json.dumps(dict(kronosRecords=len(rows),recovered=sum(record['originalStatus']=='unavailable'
           and record['status']=='complete' for record in rows),final=verified)), flush=True)


if __name__ == '__main__':
    if sys.argv[1:] == ['--reproject-kronos']:
        reproject_saved_kronos()
    else:
        main()
