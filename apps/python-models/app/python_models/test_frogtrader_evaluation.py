"""Deterministic Count checks and regression fixtures backed by preserved study receipts."""
# Entity: Trading
# Relationship: Verifies fixed-profile Count arithmetic, primitive isolation, cache reuse and falsifications using archived market outcomes.

import csv

from pydantic import ValidationError
import pytest

from app.python_models import frogtrader_evaluation as frog
from app.python_models.frogtrader_registry import PROFILES, live_uses, study_use
from app.python_models.trading_forecast import _MODELS, KRONOS_SOURCE_REVISION, _timestamp
from app.python_models.trading_forecast_qualification import STUDY, PRIMITIVE_TESTS, qualify_primitive, read, study_evidence, with_preorigin_baseline
from app.python_models.frogtrader_study import discovery_cases, comparator_cases


def contribution(model, primitive, votes, status='PASS', score=0., availability='AVAILABLE', applicable=True):
    return dict(model=model, profileId=model, nativeSourceId=model, primitive=primitive, votes=votes,
                applicable=applicable, currentInference=availability, qualification=dict(status=status, score=score))


@pytest.mark.parametrize(('votes', 'signal'), [([1, -1], 'BUY'), ([-1, 1], 'SELL'),
                                                ([0, 0], 'NO_TRADE'), (None, 'NO_TRADE')])
def test_daily_entry_count_uses_only_qualified_direction_at_its_cutoff(monkeypatch, votes, signal):
    cutoff = '2026-10-08T20:00:00-04:00'
    record = dict(cutoff=cutoff, horizon=12, history=[dict(availableAfter=cutoff)])
    row = contribution('kronos', 'DIRECTION', votes)

    def produce(symbol, frame, *, end, **profile):
        assert (symbol, frame, end, profile['horizon']) == ('AAPL', '1Day', cutoff, 12)
        return record

    def score(observed, profile, returns, *, entry_only):
        assert observed is record and entry_only
        return {**frog.contribution_totals([row]), 'contributions': [row],
                'qualificationRule': 'rule', 'profileVersion': 'profile'}

    monkeypatch.setattr(frog, '_forecast_market_bars', produce)
    monkeypatch.setattr(frog, 'evaluate_record', score)
    result = frog.daily_entry_count('AAPL', cutoff)
    assert result['normalized']['direction'] == signal
    assert result['normalized']['bullCountCoverage'] == int(votes is not None)
    assert result['normalized']['sources'] == ([dict(nativeSourceId='kronos', primitive='DIRECTION', votes=votes)] if votes else [])
    record['history'][0]['availableAfter'] = '2026-10-07T20:00:00-04:00'
    assert frog.daily_entry_count('AAPL', cutoff)['status'] == 'unavailable'


def test_unweighted_counts_and_independent_sides():
    rows = [contribution(model, 'DIRECTION', votes, score=index / 3)
            for index, (model, votes) in enumerate([('a', [1, -1]), ('b', [1, 1]), ('c', [-1, 0]), ('d', [0, 1])])]
    rows.extend([contribution('e', 'DIRECTION', None, 'FAIL'),
                 contribution('f', 'DIRECTION', None, 'UNAVAILABLE'), contribution('g', 'DIRECTION', None, availability='UNAVAILABLE'),
                 contribution('a', 'EXCURSION_SIZE', [-1, 1]), contribution('a', 'TIMING', None)])
    assert frog.contribution_totals(rows) == dict(bullCount=1, bullCountCoverage=4, bearCount=1, bearCountCoverage=4,
        bullSize=-1, bullSizeCoverage=1, bearSize=1, bearSizeCoverage=1)
    with pytest.raises(ValueError, match='same native execution'):
        frog.contribution_totals([rows[0], {**rows[0], 'profileId': 'alias', 'primitive': 'BARRIER'}])
    for invalid in (.5, True, 2):
        with pytest.raises(ValueError, match='must be'):
            frog.contribution_totals([contribution('x', 'DIRECTION', [invalid, 0])])
    for invalid_use in (contribution('x', 'DIRECTION', [1, -1], 'FAIL'),
                        contribution('x', 'DIRECTION', [1, -1], availability='UNAVAILABLE'),
                        contribution('x', 'DIRECTION', [1, -1], applicable=False)):
        with pytest.raises(ValueError, match='ineligible'):
            frog.contribution_totals([invalid_use])


def test_each_primitive_defines_one_test_and_clear_positive_or_negative_skill():
    assert set(PRIMITIVE_TESTS) == {'DIRECTION', 'BARRIER', 'CONTINUATION', 'VOLATILITY_SIZE', 'EXCURSION_SIZE', 'TAIL_SIZE', 'TIMING'}
    rows = [dict(actual=label, prediction=label, baseline=0) for label in [-1, 0, 1] * 3]
    outcome = qualify_primitive('DIRECTION', rows, len(rows))
    assert outcome['status'] == 'PASS' and outcome['score'] == 1
    assert outcome['classCases'] == {-1: 3, 0: 3, 1: 3}
    assert 'base rate' in outcome['baseline']
    assert qualify_primitive('DIRECTION', [{**r, 'prediction': 0} for r in rows], len(rows))['status'] == 'FAIL'
    assert qualify_primitive('DIRECTION', rows[:4], len(rows))['status'] == 'PASS'
    assert qualify_primitive('DIRECTION', rows[:1], len(rows))['status'] == 'INSUFFICIENT_DATA'
    assert qualify_primitive('EXCURSION_SIZE', [], 4)['status'] == 'INSUFFICIENT_DATA'
    assert qualify_primitive('EXCURSION_SIZE', [dict(actual=[1., .8], prediction=[1., .8], baseline=[.5, .5])] * 8, 8)['status'] == 'PASS'


def test_pinned_profiles_match_study_lock_and_request_has_no_tuning_controls():
    from app.trading_routes import ForecastRequest
    from app.python_models.trading_tool_operations import trading_tool_operation_definitions
    assert {key: dict(value) for key, value in PROFILES.items()} == read(STUDY / 'comparison-lock.json')['configurations']
    with pytest.raises(TypeError):
        PROFILES['1Hour']['seed'] = 444
    for legacy in ('select_recent_fit', 'temperature', 'include_replay'):
        with pytest.raises(ValidationError):
            ForecastRequest(projectId='p', deckId='d', cardId='c', symbol='RDW', **{legacy: True})
    operations = {op.canonical_id: op for op in trading_tool_operation_definitions()}
    assert 'trading.accept_assignment' not in operations
    assert operations['trading.record_decision'].parameters_schema['properties']['action']['enum'] == ['WAIT', 'OPEN', 'ADD', 'HOLD', 'REDUCE', 'CLOSE']


def test_blind_contract_rejects_unrelated_evidence_and_wrong_slots():
    request = dict(primitive='DIRECTION', bull=1, bear=0, reason='Observed price behavior', horizonBars=12)
    assert frog.BlindForecast.model_validate(request).bear == 0
    for extras in ({'bullSize': 1}, {'bull': .5}, {'Kronos': {}}, {'bullCount': 2}):
        with pytest.raises(ValidationError):
            frog.BlindForecast.model_validate({**request, **extras})


def archived_weekly_origin(cutoff='2026-11-19T20:00:00Z'):
    model, revision, tokenizer, tokenizer_revision, _ = _MODELS['small']
    return dict(marketData=dict(symbol='RDW', timeframe='1Week', feed='iex', adjustment='raw'), cutoff=cutoff, horizon=5,
                modelRef=model, modelRevision=revision, tokenizerRef=tokenizer, tokenizerRevision=tokenizer_revision,
                sourceRevision=KRONOS_SOURCE_REVISION)


def test_reads_exact_kronos_and_garch_archive_without_inference():
    current = archived_weekly_origin()
    profile = dict(PROFILES['1Week'])
    direction, variance, scheduled, missing = study_evidence(current, profile, 200)
    assert missing is None and scheduled == 20
    assert len(direction) >= 8 and len(variance) >= 8
    assert any(row['outcomes']['DIRECTION'][0] == row['outcomes']['DIRECTION'][1] for row in direction)
    assert any(row['outcomes']['DIRECTION'][0] != row['outcomes']['DIRECTION'][1] for row in direction)
    assert all(_timestamp(row['targetEnd']) < _timestamp(current['cutoff']) for row in direction + variance)
    assert all(read(STUDY / 'trials' / f"{row['receipt']}.json")['configuration'] == profile for row in direction)
    rows = with_preorigin_baseline([{**r, 'actual': r['outcomes']['DIRECTION'][1], 'prediction': r['outcomes']['DIRECTION'][0]} for r in direction], (-1, 0, 1))
    assert qualify_primitive('DIRECTION', rows, scheduled)['status'] in ('PASS', 'FAIL')
    assert any(row['score'] < row['baselineScore'] for row in variance)
    assert any(row['score'] > row['baselineScore'] for row in variance)
    assert qualify_primitive('VOLATILITY_SIZE', variance, scheduled)['status'] == 'PASS'
    assert not study_evidence({**current, 'modelRevision': 'mismatch'}, profile, 200)[0]
    boundary = study_evidence(archived_weekly_origin(direction[0]['targetEnd']), profile, 200)[0]
    assert all(_timestamp(r['targetEnd']) <= _timestamp(direction[0]['targetEnd']) for r in boundary)


def test_current_adapters_run_by_default_independent_of_qualification(monkeypatch):
    calls = []
    record = {**archived_weekly_origin(), 'status': 'available', 'parameters': {'sampleCount': 10}, 'history': [],
              'volatilityComparison': {'status': 'available', 'constantVariance': 2, 'varianceForecast': [3] * 5}}
    def predict(symbol, timeframe, **profile):
        calls.append((symbol, timeframe, profile))
        return record
    monkeypatch.setattr(frog, '_forecast_market_bars', predict)
    monkeypatch.setattr(frog, 'study_evidence', lambda *args, **kwargs: ([], [], 0, 'fixture'))
    monkeypatch.setattr(frog, 'chronos_current', lambda *args: [8.] * 5)
    monkeypatch.setattr(frog, 'pattern_current', lambda *args: (1, {'fixture': True}))
    evaluation = frog.evaluate('RDW', '1Week')['evaluation']
    assert len(calls) == 1 and calls[0][2]['seed'] == 443
    rows = evaluation['contributions']
    assert len([r for r in rows if r['model'] == 'Kronos Small' and r['primitive'] == 'DIRECTION']) == 1
    assert set(row['primitive'] for row in rows if row['model'] == 'GARCH') == {'VOLATILITY_SIZE'}
    pattern = next(r for r in rows if r['model'] == 'GaussianNB')
    assert pattern['applicable'] and pattern['currentInference'] == 'AVAILABLE'
    assert pattern['currentPrediction'] == 'BULLISH' and pattern['votes'] is None
    ranker = next(r for r in rows if r['model'] == 'LightGBM LambdaRank')
    assert not ranker['applicable'] and ranker['qualification']['status'] == 'UNAVAILABLE'


def test_zero_recall_and_barrier_study_control_and_native_comparator_read():
    discovery = STUDY / 'broad-discovery-2026-11-16'
    summary = read(discovery / 'reports' / '20261116T184525Z' / 'task-tables.json')
    tail = next(r for r in summary if r['candidate'] == 'logistic-tail-market-pooled' and r['timeframe'] == '1Hour')
    assert tail['confusion'] == [[21, 0], [3, 0]]
    rows = [dict(actual=actual, prediction=predicted, baseline=[.875, .125])
            for actual, counts in enumerate(tail['confusion']) for predicted, count in enumerate(counts) for _ in range(count)]
    result = qualify_primitive('TAIL_SIZE', rows, len(rows))
    assert result['status'] == 'FAIL' and result['classRecall'][1] == 0 and result['score'] == .5
    barrier = next(r for r in summary if r['candidate'] == 'lightgbm-barrier-candle-pooled' and r['timeframe'] == '1Hour')
    assert frog.barrier_signal('UPPER_BARRIER') == (1, -1)
    assert frog.barrier_signal('LOWER_BARRIER') == (-1, 1)
    assert frog.barrier_signal('NEITHER') == (0, 0)
    assert barrier['confusion'][2][2] == 13 and barrier['meanLoss'] < barrier['baselineLoss']
    candidates, by_profile = discovery_cases(archived_weekly_origin())
    cases, scheduled, missing = by_profile['lightgbm-barrier-candle-pooled']
    assert len(candidates) == 100 and len(cases) == scheduled == 4 and missing is None
    barrier_result = qualify_primitive('BARRIER', cases, scheduled)
    assert barrier_result['status'] == ('PASS' if barrier_result['score'] < barrier_result['baselineScore'] else 'FAIL')
    saved, scheduled = comparator_cases(archived_weekly_origin(), dict(PROFILES['1Week']))
    assert scheduled == 20 and 0 < len(saved['bolt']) <= 19 and 0 < len(saved['pattern']) <= 19
    comparator = read(STUDY / 'bolt' / 'AAPL-1Day-00.json')
    assert comparator['pointStatistic'] == 'median' and len(comparator['median']) == comparator['horizon']
    assert any(r['baselineLoss'] > r['meanLoss'] for r in summary if r['candidate'] == 'bolt-return-levels-zero_shot' and r['meanLoss'] is not None)
    assert any(r['baselineLoss'] < r['meanLoss'] for r in summary if r['candidate'] == 'bolt-return-levels-zero_shot' and r['meanLoss'] is not None)
    candidate = next(c for c in read(discovery / 'manifest-v4.json')['candidates'] if c['id'] == barrier['candidate'])
    assert study_use(candidate)['runtimeAdapter'] in ('LIVE', 'UNAVAILABLE')
    assert all(r['supportedPrimitives'] == ['VOLATILITY_SIZE'] for r in live_uses() if 'GARCH' in r['modelFamily'])


def test_archived_malformed_paths_and_good_price_wrong_direction_remain_visible():
    with (STUDY / 'trials.csv').open(encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    malformed = next(r for r in rows if r['status'] == 'invalid_prediction' and r['quality_validPaths'])
    assert read(STUDY / 'trials' / f"{malformed['case']}.json")['metrics']['validity']['invalidPaths'] > 0
    wrong = next(r for r in rows if r['valid_baselinePass'] == 'True' and r['valid_terminalDirectionCorrect'] == 'False')
    metrics = read(STUDY / 'trials' / f"{wrong['case']}.json")['metrics']['valid']
    assert metrics['priceMae'] < metrics['unchangedCloseMae'] and metrics['terminalDirectionCorrect'] is False
    assert study_evidence({**archived_weekly_origin(), 'marketData': {'symbol': 'UNTESTED', 'timeframe': '1Week'}}, {}, 200)[3]


def test_blind_provider_gets_one_question_per_primitive_and_only_observed_state():
    sent = []
    def transport(body):
        sent.append(body)
        return {'answers': {'DIRECTION': {'type': 'choice', 'choice': 'BULL'},
                            'VOLATILITY_SIZE': {'type':'choice','choice':'HIGHER'}}}
    result, _ = frog.blind_forecasts({'symbol':'RDW','timeframe':'1Week','bullCount':7},
        [{'close':7., 'count':99, 'forecast':100., 'action':'ADD'}],5,
        ['DIRECTION','DIRECTION','VOLATILITY_SIZE'],transport)
    assert len(sent) == 1 and set(sent[0]['questions']) == {'DIRECTION','VOLATILITY_SIZE'}
    assert sent[0]['state']['observed'] == [{'close':7.}] and 'bullCount' not in sent[0]['state']
    assert result['DIRECTION']['bull'] == 1 and result['VOLATILITY_SIZE']['bullSize'] == result['VOLATILITY_SIZE']['bearSize'] == -1
