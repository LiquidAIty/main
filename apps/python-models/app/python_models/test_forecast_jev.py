# Entity: Trading
# Relationship: Verifies Jev question labels, independent qualification, and Project citation cutoffs without calling a provider.

from datetime import datetime, timedelta, timezone

import pytest
from contextlib import nullcontext
from types import SimpleNamespace

from app.python_models import jev_upstream, trading_forecast_store
from app.python_models.forecast_components import COMPONENTS, forecast_recipe
from app.python_models.forecast_jev import market_label, market_question, question_recipe
from app.python_models.jev_upstream import _project_know_evidence
from app.python_models.trading_forecast_qualification import qualify_workbench_forecasts


def bar(day, close=100):
    stamp = datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)
    return {'timestamp': stamp.isoformat(), 'availableAfter': (stamp + timedelta(hours=20)).isoformat(),
            'open': close, 'high': close + 1, 'low': close - 1, 'close': close, 'volume': 1}


def test_categorical_relative_result_preserves_the_actual_common_cutoff():
    history = [bar(day) for day in range(65)]

    def observed(payload):
        assert payload['state']['cutoff'] == history[-1]['availableAfter']
        assert payload['state']['benchmark'] == 'SPY'
        assert len(payload['state']['observed']) == 65
        return {'answers': {'relative': {'type': 'choice', 'choice': 'OUTPERFORM'}}}

    recipe = question_recipe('relative')
    answer = market_question('relative', 'PL', '1Day', 1, history, recipe, benchmark_rows=history, transport=observed)
    assert answer['probabilities'] is None
    assert market_label('relative', answer['input'], [bar(65, 110)], [bar(65, 105)])['actual'] == 2
    assert market_label('relative', answer['input'], [bar(65, 110)], [bar(66, 105)])['actual'] is None
    with pytest.raises(ValueError, match='same 65'):
        market_question('relative','PL','1Day',1,history,recipe,benchmark_rows=history[1:],transport=observed)


def test_first_hit_distinguishes_ambiguous_bars_and_observed_open():
    inputs = {'levels': {'lower': 95, 'upper': 105}}
    both = {**bar(1), 'high': 106, 'low': 94}
    assert market_label('barrier', inputs, [both]) == {'actual': None, 'firstHitBar': 1}
    assert market_label('barrier', inputs, [{**both, 'open': 105}]) == {'actual': 1, 'firstHitBar': 1}
    assert market_label('barrier', inputs, [bar(1)]) == {'actual': 2, 'firstHitBar': None}
    assert market_label('continuation', {'trend': 'up', 'origin': 100}, [bar(1, 95)])['actual'] == 1


def test_jev_screen_keeps_undated_know_only_with_matching_verified_filing(monkeypatch):
    episode = '00000000-0000-0000-0000-000000000001'
    path = '/Archives/edgar/data/1274494/000127449426000212/fslr-20260930.htm'
    source = f'https://sec.gov{path}'
    know = {'citation': {'url': source}, 'observation': 'Quarterly sales were reported.'}

    def read_exact(project, selector, record_id):
        assert (project, selector, record_id) == ('project', 'graphitiEpisodeId', episode)
        return {'properties': know}

    monkeypatch.setattr('app.python_models.knowgraph_exact_reads.read_knowgraph_exact', read_exact)
    monkeypatch.setattr('app.python_models.knowgraph_know_contract.know_from_properties', lambda properties: properties)
    assert _project_know_evidence('project', [episode, source], '2026-11-23', {path: '2026-11-04'}) == [
        {'id': episode, 'observation': know['observation'], 'sourceUrl': source, 'publishedAt': '2026-11-04'}
    ]
    assert _project_know_evidence('project', [episode], '2026-11-23', {path: '2026-11-23'}) == []
    assert _project_know_evidence('project', [episode], '2026-11-23', {}) == []
    know['citation']['url'] = f'https://example.com{path}'
    assert _project_know_evidence('project', [episode], '2026-11-23', {path: '2026-11-04'}) == []


@pytest.mark.asyncio
@pytest.mark.parametrize('end, expected_mode', [
    ('2024-11-26T12:00:00+00:00', 'requested'), (None, 'latest_completed'),
])
async def test_candidate_book_retains_request_separately_from_observed_data(monkeypatch, end, expected_mode):
    from app.python_models.trading_tool_operations import trading_pick_stocks_tool

    actual = '2024-11-26T01:00:00+00:00'
    saved = []
    monkeypatch.setattr(trading_forecast_store, 'require_forecast_card',
                        lambda *args, **kwargs: {'runtime_profile': 'signal-analyst', 'current_revision_id': 'revision'})
    monkeypatch.setattr(trading_forecast_store, 'save_forecast', lambda *args: saved.append(args[3]))
    monkeypatch.setattr(jev_upstream, 'fundamental_scan', lambda *args, **kwargs: {
        'cutoff': actual, 'candidates': [{'symbol': 'RKLB', 'status': 'complete'},
                                         {'symbol': 'PL', 'status': 'unavailable'}],
    })
    result = await trading_pick_stocks_tool(['RKLB', 'PL'], benchmark='SPY', end=end,
                                            projectId='project', deckId='deck', _callerCardId='analyst')
    assert result['candidateBookId'] == saved[0]['forecastId']
    assert result['requestedCutoff'] == saved[0]['requestedCutoff'] == end
    assert result['cutoff'] == saved[0]['cutoff'] == actual
    assert result['cutoffMode'] == expected_mode
    assert result['screenCoverage'] == {'complete': 1, 'total': 2}


def test_qualification_separates_recipe_and_uses_held_out_independent_windows():
    profile = forecast_recipe(COMPONENTS['jev.barrier'], '1Day')
    labels = profile['marketQuestion']['classes']
    forecasts = []
    for day in range(17):
        future = bar(day + 1)
        truth = day % 3
        forecasts.append({'forecastId': str(day), 'component': 'jev.barrier', 'symbol': 'PL',
            'timeframe': '1Day', 'horizon': 1, 'marketData': {'feed': 'iex'}, 'modelRecipe': profile,
            'status': 'complete', 'phase': 'backtest', 'evidenceMode': 'reconstructed',
            'cutoff': bar(day)['availableAfter'], 'actual': [future], 'targets': [future['timestamp']],
            'targetAvailability': [future['availableAfter']], 'questionOutcome': {'actual': truth},
            'native': {'value': truth, 'detail': {'probabilities': {
                label: .9 if i == truth else .05 for i, label in enumerate(labels)}, 'resolvedModel': 'fixture'}}})
    qualified, = qualify_workbench_forecasts([*forecasts, dict(forecasts[0],forecastId='overlapping')],
                                              bar(20)['availableAfter'])
    assert qualified['independentCases'] == 17
    assert qualified['heldOutCases'] + qualified['fitCases'] == qualified['coverage']
    assert qualified['status'] == 'PASS'
    assert qualified['score'] < qualified['baselineScore']
    small, = qualify_workbench_forecasts(forecasts[:3], bar(20)['availableAfter'])
    assert small['status'] == 'INSUFFICIENT_DATA'


