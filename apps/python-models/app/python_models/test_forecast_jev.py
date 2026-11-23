# Entity: Trading
# Relationship: Verifies Jev question labels, optional probabilities, and independent qualification evidence without calling a provider.

from datetime import datetime, timedelta, timezone

import pytest
from contextlib import nullcontext
from types import SimpleNamespace

from app.python_models.directional_count import DirectionalCountSetup
from app.python_models.forecast_components import COMPONENTS, forecast_recipe
from app.python_models.forecast_jev import market_label, market_question, question_recipe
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
    setup = DirectionalCountSetup()
    qualified, = qualify_workbench_forecasts([*forecasts, dict(forecasts[0],forecastId='overlapping')],
                                              setup, bar(20)['availableAfter'])
    assert qualified['independentCases'] == 17
    assert qualified['heldOutCases'] + qualified['fitCases'] == qualified['coverage']
    assert qualified['status'] == 'PASS'
    assert qualified['score'] < qualified['baselineScore']
    small, = qualify_workbench_forecasts(forecasts[:3], setup, bar(20)['availableAfter'])
    assert small['status'] == 'INSUFFICIENT_DATA'


def test_held_refresh_uses_one_retained_receipt_per_plan_and_completed_bar(monkeypatch):
    from app.python_models import forecast_workbench, trading_workbench_runs as runs

    retained, calls = set(), []

    class Cursor:
        def execute(self, query, params):
            if 'SELECT data_provenance' in query:
                self.reply = {'data_provenance': {'bot':'rsi_mean_reversion','symbol':'PL',
                    'botInputs':{'forecastComponents':['jev.direction']}}}
            elif 'advisory' in query:
                self.reply = {'acquired': True}
            else:
                self.reply = {'present': True} if params[0] in retained else None

        def fetchone(self):
            return self.reply

    cursor = Cursor()
    monkeypatch.setattr(runs, 'connect_postgres', lambda: nullcontext(SimpleNamespace(
        cursor=lambda **_:nullcontext(cursor))))
    monkeypatch.setattr(runs, '_require_forecast_card', lambda *_:{'current_revision_id':'revision'})
    monkeypatch.setattr(runs, '_insert_forecast', lambda *args,**kwargs:retained.add(args[4]['forecastId']))

    def forecast(symbol, frame, horizon, component, phase, cutoff, **_):
        calls.append((component, cutoff))
        return {'component':component,'status':'complete','cutoff':cutoff}

    monkeypatch.setattr(forecast_workbench, 'run_component', forecast)
    position = {'openQuantity':1, 'entry':{'side':'buy','orderId':'fixture'}, 'paperBot':{
        'workbenchRunId':'fixture-run','cutoff':bar(0)['availableAfter'],'symbol':'PL','horizon':1}}
    assert runs.refresh_held_jev('project','deck','card','plan',1,position)
    assert not runs.refresh_held_jev('project','deck','card','plan',1,position)
    position['paperBot']['cutoff'] = bar(1)['availableAfter']
    assert runs.refresh_held_jev('project','deck','card','plan',1,position)
    position['openQuantity'] = 0
    assert not runs.refresh_held_jev('project','deck','card','plan',1,position)
    assert len(retained) == len(calls) == 2
