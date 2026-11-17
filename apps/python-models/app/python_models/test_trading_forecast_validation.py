"""Deterministic recent-fit orchestration; fixtures are not live performance proof."""
# Entity: Trading
# Relationship: Verifies the frozen direction/price/error acceptance gate, saved-run rechecks, ordered trials, leakage prevention, adequate samples and exact selected-parameter reuse across all four timeframes.

import copy
from functools import lru_cache
import pytest
from app.python_models import trading_forecast as forecast
from app.python_models.trading_forecast_validation import (
    candidate_configurations, candidate_rank, recent_fit_metrics, recent_fit_forecast,
    sample_quality, sampling_stability, fit_tolerance,
)
from app.python_models.alpaca_market_data import HistoricalBars, MarketBar

# Cache unchanged real calendar answers only inside this deterministic test suite.
calendar_windows = lru_cache(maxsize=256)(forecast._bar_windows)


def config(horizon=5):
    return dict(historyLimit=48, temperature=.65, topP=.8, topK=0, sampleCount=4,
                seed=456, modelVariant="mini", horizon=horizon, garchReturns=200)


@pytest.mark.parametrize("timeframe,horizon", [("15Min", 26), ("1Hour", 7), ("1Day", 5), ("1Week", 5)])
@pytest.mark.parametrize("accepted_attempt", [1, 2, 3, 4, 5, None])
def test_early_stop_and_exact_forward_reuse(monkeypatch, timeframe, horizon, accepted_attempt):
    monkeypatch.setattr(forecast, "_bar_windows", calendar_windows)
    windows = calendar_windows(forecast._timestamp({"15Min": "2026-10-01", "1Hour": "2026-08-01",
        "1Day": "2025-01-01", "1Week": "2022-01-01"}[timeframe] + "T00:00:00Z"),
        forecast._timestamp("2026-11-14T02:00:00Z"), timeframe)[-120:]
    bars = HistoricalBars("alpaca", "iex", "RDW", timeframe, "available", "2026-11-14T02:00:00Z",
        bars=[MarketBar(label.isoformat(), 100+i, 102+i, 99+i, 101+i, 1000) for i, (label, _) in enumerate(windows)])
    reads, calls = [], []
    monkeypatch.setattr(forecast, "_read_completed_pool", lambda *args: reads.append(args) or bars)
    configurations = [values for _, values in candidate_configurations(timeframe, config(horizon))]
    origin = windows[-horizon-1][0]
    def predict(history, future, variant, count, seed, **sampling):
        assert forecast._timestamp(history[-1]["timestamp"]) < future.iloc[0]
        current = dict(historyLimit=len(history), temperature=sampling["temperature"], topP=sampling["top_p"],
            topK=sampling["top_k"], sampleCount=count, seed=seed, modelVariant=variant,
            horizon=len(future), garchReturns=200)
        calls.append((copy.deepcopy(history), list(future), current))
        accepted = accepted_attempt is not None and current == configurations[accepted_attempt-1]
        values = [history[-1]["close"] + (1 if accepted else -3) * (i+1) for i in range(len(future))]
        points = [dict(timestamp=t.isoformat(), open=v, close=v, high=v+1, low=v-1, volume=100., valid=True)
                  for t,v in zip(future, values)]
        paths = [dict(sampleIndex=i+1, valid=True, points=copy.deepcopy(points)) for i in range(count)]
        paths[-1]["points"][0]["high"] = .1
        if accepted_attempt in (5, None) and current == configurations[0]:
            paths[-2]["points"][0]["high"] = .1  # A poor current cohort warrants the count trial.
        return dict(points=points, samplePaths=paths, aggregation="arithmetic_mean_of_samples")
    monkeypatch.setattr(forecast, "_predict_history", predict)
    result = recent_fit_forecast("RDW", timeframe, history_limit=48, horizon=horizon, sample_count=4,
        seed=456, temperature=.65, top_p=.8, top_k=0, include_volatility=False, end="2026-11-14T02:00:00Z")
    tries = accepted_attempt or 5
    assert len(reads) == 1 and len(calls) == tries + bool(accepted_attempt)
    assert result["recentFit"]["attemptsUsed"] == tries
    frozen = result["recentFit"]["tolerance"]
    assert all(row["metrics"]["priceTolerance"] == frozen["priceTolerance"] for row in result["recentFit"]["candidates"])
    assert result["recentFit"]["toleranceHistory"] == calls[0][0]
    assert [row[2] for row in calls[:tries]] == configurations[:tries]
    assert all(h[-1]["timestamp"] == origin.isoformat() for h, _, _ in calls[:tries])
    assert all(targets == calls[0][1] for _, targets, _ in calls[:tries])
    actual_times = {row["timestamp"] for row in result["recentFit"]["actual"]}
    for history, _, settings in calls[:tries]:
        assert not actual_times.intersection(row["timestamp"] for row in history)
        assert all(forecast._timestamp(row["availableAfter"]) <= forecast._timestamp(result["recentFit"]["cutoff"]) for row in history)
        assert settings["seed"] == 456 and settings["horizon"] == horizon and settings["topK"] == 0
    assert all(row["validPaths"] < row["requestedPaths"] for row in result["recentFit"]["candidates"])
    if accepted_attempt:
        selected = configurations[accepted_attempt-1]
        assert result["recentFit"]["selectedConfiguration"] == selected == calls[-1][2]
        assert result["recentReplay"]["actual"] == result["recentFit"]["actual"]
        assert calls[-1][0][-1]["timestamp"] == windows[-1][0].isoformat()
        assert result["chart"]["steps"][-1]["mean"] == calls[-1][0][-1]["close"] + horizon
        assert result["fitAcceptance"]["status"] == "accepted"
        assert result["forwardQuality"]["status"] == "available"
    else:
        assert result["status"] == "recent_fit_unavailable" and result["points"] == []
        assert result["recentFit"]["selectedConfiguration"] is None
        assert all(row["rejectionReasons"] for row in result["recentFit"]["candidates"])


def test_candidate_order_and_one_factor_changes_preserve_baseline():
    current = config()
    trials = candidate_configurations("1Day", current)
    assert [factor for factor,_ in trials] == ["current", "historyLimit", "temperature", "topP", "sampleCount"]
    assert trials[0][1] == current
    assert trials[1][1]["historyLimit"] == 40 and trials[2][1]["temperature"] == .55
    assert trials[3][1]["topP"] == .9 and trials[4][1]["sampleCount"] == 8
    for factor,trial in trials[1:]:
        assert [key for key in current if current[key] != trial[key]] == [factor]
    assert candidate_configurations("1Day", {**current,"historyLimit":96})[1][1]["historyLimit"] == 48
    assert candidate_configurations("1Day", {**current,"modelVariant":"small","sampleCount":16})[-1][1]["sampleCount"] == 16


@pytest.mark.parametrize('timeframe,lookback,horizon', [('15Min',160,32),('1Hour',80,12),('2Hour',60,12),('4Hour',90,18),('1Day',40,12)])
def test_paper_defaults_reach_real_predictor_boundary_and_reuse_exact_selected_config(monkeypatch,timeframe,lookback,horizon):
    monkeypatch.setattr(forecast,'_bar_windows',calendar_windows)
    windows=calendar_windows(forecast._timestamp('2023-01-01T00:00:00Z'),forecast._timestamp('2026-11-14T02:00:00Z'),timeframe)[-700:]
    bars=HistoricalBars('alpaca','iex','RDW',timeframe,'available','now',bars=[MarketBar(t.isoformat(),100+i,102+i,99+i,101+i,1000) for i,(t,_) in enumerate(windows)])
    monkeypatch.setattr(forecast,'_read_completed_pool',lambda *a:bars)
    calls=[]
    def predict(history,future,variant,count,seed,**sampling):
        calls.append((history,future,variant,count,seed,sampling))
        points=[dict(timestamp=t.isoformat(),open=history[-1]['close']+i,close=history[-1]['close']+i+1,
            high=history[-1]['close']+i+2,low=history[-1]['close']+i-1,volume=100.,valid=True) for i,t in enumerate(future)]
        return dict(points=points,samplePaths=[dict(sampleIndex=i,valid=True,points=copy.deepcopy(points)) for i in range(count)],aggregation='arithmetic_mean_of_samples')
    monkeypatch.setattr(forecast,'_predict_history',predict)
    result=recent_fit_forecast('RDW',timeframe,end='2026-11-14T02:00:00Z',include_volatility=False,seed=443)
    assert len(calls)==2 and result['recentFit']['attemptsUsed']==1
    for history,future,variant,count,seed,sampling in calls:
        assert (len(history),len(future),variant,count,seed)==(lookback,horizon,'mini',10,443)
        assert sampling==dict(temperature=.6,top_p=.9,top_k=0)
    assert result['fitAcceptance']['status']=='accepted'
    assert result['recentFit']['selectedConfiguration']==result['recentFit']['requestedConfiguration']
    assert calls[0][0][-1]['timestamp']==windows[-horizon-1][0].isoformat()
    assert calls[1][0][-1]['timestamp']==windows[-1][0].isoformat()
    assert [r['timestamp'] for r in result['recentReplay']['actual']]==[t.isoformat() for t in calls[0][1]]
    assert len(result['recentFit']['snapshotSha256'])==len(result['recentFit']['candidates'][0]['identity'])==64


@pytest.mark.parametrize("predicted,actual,tolerance,passed", [
    ([101,102,103], [101,102,103], .5, True),
    ([101,100.5,103], [101,102,103], 2., True),
    ([102,101,103], [101,102,103], 2., True),
    ([102,103,101.5], [101,102,103], 2., False),  # Right terminal sign and broad proximity, wrong curve.
    ([101,120,103], [101,102,103], .5, False),  # >50% matches but MAE loses to flat.
    ([110,111,112], [101,102,103], .5, False),  # Correct terminal sign, poor prices.
    ([101,102,99], [101,102,103], .5, False),   # >50% matches, wrong terminal sign.
    ([101,103], [101,102], .5, False),         # Exactly half matches.
    ([100,100], [101,102], 3., False),         # Flat forecast vs moving actual.
    ([101,100], [101,100], .5, False),         # Actual terminal flat is inconclusive.
])
def test_all_acceptance_conditions_are_required(predicted, actual, tolerance, passed):
    assert recent_fit_metrics(predicted, actual, 100, tolerance, .01, actual_ranges=[(a,a) for a in actual])["fitPass"] is passed


def test_actual_flat_steps_are_excluded_but_predicted_flat_is_a_miss():
    partial = recent_fit_metrics([100,101,101,100], [100,101,102,102], 100, .5, .01, actual_ranges=[(a,a) for a in [100,101,102,102]])
    assert partial["comparableDirections"] == 2 and partial["excludedFlatSteps"] == 2
    assert partial["directionMatches"] == 1
    flat = recent_fit_metrics([100,100], [100,100], 100, .5, .01, actual_ranges=[(100,100)]*2)
    assert flat["terminalDirectionCorrect"] is None and not flat["fitPass"]


def test_fuzzy_matching_uses_full_wicks_and_a_fixed_outside_allowance_not_close_only():
    actual = [101.,102.,103.]
    ranges = [(100.5,101.5),(101.5,102.5),(102.5,103.5)]
    inside = recent_fit_metrics([101.4,102.4,103.4], actual, 100., .1, .01, actual_ranges=ranges)
    outside = recent_fit_metrics([101.6,102.6,103.6], actual, 100., .11, .01, actual_ranges=ranges)
    too_far = recent_fit_metrics([102.,103.,104.], actual, 100., .1, .01, actual_ranges=ranges)
    assert inside['priceMatches'] == outside['priceMatches'] == 3
    assert inside['fitPass'] and outside['fitPass']
    assert too_far['priceMatches'] == 0 and not too_far['fitPass']


def test_observed_tolerance_is_standard_atr_at_cutoff_and_has_a_tick_floor():
    rows = [dict(timestamp=f'2026-11-{i+1:02d}T05:00:00Z', availableAfter=f'2026-11-{i+1:02d}T21:00:00Z',
        open=100.,high=102.,low=98.,close=100.,volume=100.) for i in range(16)]
    assert fit_tolerance(rows)['priceTolerance'] == 2.
    assert fit_tolerance(rows)['flatTolerance'] == .01
    tiny = [{**row, 'open':.5, 'high':.5, 'low':.5, 'close':.5} for row in rows]
    assert fit_tolerance(tiny)['priceTolerance'] == .0001


@pytest.mark.parametrize("origin,actual,predicted,score", [
    # Retained RDW 1H record 441ac0d6-b5d1-4de3-a325-087cdf622005.
    (8.02, [7.61,7.52,7.5,7.515,7.52,7.66,7.735],
     [8.143088681357247,8.211230959211077,8.225778647831508,8.239530427115303,8.254363162176949,8.297481264386859,8.343116555895124], .6649413854248667),
    # Retained RDW 1D record d9003306-3a2a-4885-b169-ca656944eb73.
    (7.2, [8.155,8.135,8.405,8.02,7.735],
     [7.087608882359096,6.98555360521589,7.014196293694632,6.979457412447248,7.019011395318167], 1.072834482192993),
])
def test_real_wrong_direction_examples_cannot_pass_even_an_unlimited_price_tolerance(origin,actual,predicted,score):
    metrics = recent_fit_metrics(predicted, actual, origin, 1000., .01, actual_ranges=[(a,a) for a in actual])
    assert metrics["priceMae"] == pytest.approx(score)
    assert metrics["priceMatchFraction"] == 1.
    assert metrics["terminalDirectionCorrect"] is False
    assert not metrics["baselinePass"] and not metrics["fitPass"]


def test_sampling_increase_requires_quality_or_stability_evidence():
    def record(closes, requested=2):
        return {"horizon":1, "history":[{"close":100.}], "parameters":{"sampleCount":requested},
                "chart":{"status":"available","quality":"available","validPaths":len(closes),"steps":[{}],
                "trajectories":[{"points":[{"close":c}]} for c in closes]}}
    assert not sampling_stability(record([110.,112.]))["sampleIncreaseWarranted"]
    assert sampling_stability(record([98.,102.]))["sampleIncreaseWarranted"]
    assert sampling_stability(record([110.,112.],4))["sampleIncreaseWarranted"]
    assert sample_quality(record([110.,112.],4))["status"] == "unavailable"
    assert sample_quality(record([110.,112.]))["status"] == "available"
    assert sample_quality(record([110.]*7,10))["status"] == "unavailable"
    assert sample_quality(record([110.]*8,10))["status"] == "available"


def test_deterministic_ranking_prioritizes_direction_then_terminal_error_then_mae():
    def row(attempt, direction, terminal, mae):
        return {"attempt":attempt,"metrics":{"directionFitFraction":direction,"terminalReturnError":terminal,"priceMae":mae},"validPathFraction":1.}
    rows=[row(1,.6,.1,.1),row(2,.8,2,2),row(3,.8,1,3),row(4,.8,1,2),row(5,.8,1,2)]
    assert min(rows,key=candidate_rank)["attempt"] == 4


def test_unavailable_contexts_do_not_fabricate_inputs_or_run_a_model(monkeypatch):
    windows = calendar_windows(forecast._timestamp("2026-06-01T00:00:00Z"),
        forecast._timestamp("2026-11-14T02:00:00Z"),"1Day")[-19:]
    bars = HistoricalBars("alpaca","iex","RDW","1Day","available","now",
        bars=[MarketBar(t.isoformat(),100,102,99,101,1000) for t,_ in windows])
    monkeypatch.setattr(forecast,"_read_completed_pool",lambda *args:bars)
    monkeypatch.setattr(forecast,"_predict_history",lambda *args,**kwargs:pytest.fail("No complete input"))
    result=recent_fit_forecast("RDW","1Day",end="2026-11-14T02:00:00Z",include_volatility=False)
    assert result["status"]=="recent_fit_unavailable"
    assert all(row["modelExecution"]=="not_attempted" for row in result["recentFit"]["candidates"])
    assert result["recentFit"]["skippedCandidates"][0]["factor"]=="sampleCount"


def test_top_k_remains_zero_during_fitting(monkeypatch):
    monkeypatch.setattr(forecast,"_read_completed_pool",lambda *args:pytest.fail("Invalid settings reached market data"))
    with pytest.raises(forecast.TradingForecastError,match="top_k_zero"):
        recent_fit_forecast("RDW","1Day",top_k=1)


@pytest.mark.parametrize("historical_fit", [True, False])
def test_forward_quality_is_independent_and_count_increase_is_not_automatic(monkeypatch, historical_fit):
    monkeypatch.setattr(forecast, "_bar_windows", calendar_windows)
    windows = calendar_windows(forecast._timestamp("2025-01-01T00:00:00Z"),
        forecast._timestamp("2026-11-14T02:00:00Z"), "1Day")[-120:]
    bars = HistoricalBars("alpaca","iex","RDW","1Day","available","now",
        bars=[MarketBar(t.isoformat(),100+i,102+i,99+i,101+i,1000) for i,(t,_) in enumerate(windows)])
    monkeypatch.setattr(forecast,"_read_completed_pool",lambda *args:bars)
    calls=[]
    def predict(history,future,variant,count,seed,**kwargs):
        calls.append(history[-1]["timestamp"])
        values=[history[-1]["close"]+(1 if historical_fit else -3)*(i+1) for i in range(len(future))]
        points=[dict(timestamp=t.isoformat(),open=v,high=v+1,low=v-1,close=v,volume=100.,valid=True) for t,v in zip(future,values)]
        paths=[dict(sampleIndex=i,valid=True,points=copy.deepcopy(points)) for i in range(count)]
        paths[-1]["points"][0]["high"]=1.
        if history[-1]["timestamp"]==windows[-1][0].isoformat(): paths[-2]["points"][0]["high"]=1.
        return dict(points=points,samplePaths=paths,aggregation="arithmetic_mean_of_samples")
    monkeypatch.setattr(forecast,"_predict_history",predict)
    result=recent_fit_forecast("RDW","1Day",sample_count=4,include_volatility=False,end="2026-11-14T02:00:00Z")
    if historical_fit:
        assert len(calls)==2
        assert result["recentFit"]["candidates"][0]["acceptable"]
        assert result["forwardQuality"]["status"]=="unavailable"
        assert result["forwardQuality"]["validPaths"]==2
    else:
        assert len(calls)==4
        assert result["status"]=="recent_fit_unavailable"
        assert result["recentFit"]["skippedCandidates"][0]["factor"]=="sampleCount"
        assert not result["recentFit"]["samplingStability"]["sampleIncreaseWarranted"]
