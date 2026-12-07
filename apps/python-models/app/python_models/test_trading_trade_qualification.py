# Entity: Trading
# Relationship: Verifies hand-derived investment outcomes, market-time settlement, linear sizing, and retained evidence projected into the H Supercandle.

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import Mock

import pytest

from app.python_models.forecast_components import COMPONENTS, supports_position_count
from app.python_models.frogtrader_agreement import SCORING_VERSION, answer, measured_fit, resolved_answer
from app.python_models.trade_count import confidence_management, confidence_quantity, investment_addition, qualified_trade_evidence
from app.python_models.trading_trade_qualification import bootstrap_receipts, qualification_plan, validate_issued_forecast
from app.python_models.trading_workbench_runs import _supercandle_payload

ORIGIN = datetime(2025, 2, 3, 20, tzinfo=timezone.utc)


def bar(n, close=100, opening=None, high=None, low=None):
    end = ORIGIN + timedelta(hours=n)
    return dict(timestamp=(end-timedelta(hours=1)).isoformat(), availableAfter=end.isoformat(),
                open=close if opening is None else opening, close=close, high=close if high is None else high,
                low=close if low is None else low, volume=10000)


def inputs(component, value, actual, *, native=None, history=None):
    dates = [row['availableAfter'] for row in actual]
    h = len(actual)
    choice = qualification_plan('test', 'long', '1Hour', symbol='SPY')['models'][component]
    criterion = choice['criteria'][choice['uses'][0]]
    cutoff = ORIGIN.isoformat()
    row = dict(status='complete', configurationId=component, forecastId=f'{component}/current',
        component=component, cutoff=cutoff, issuedAt=cutoff, evidenceMode='issued',
        symbol='SPY', timeframe='1Hour', horizon=h, modelRecipe=choice['recipe'],
        marketData={'adjustment':'raw'}, native=dict(value=value,**(native or {})),
        history=history or [bar(k) for k in range(-64,1)], targets=[r['timestamp'] for r in actual],
        targetAvailability=dates, actual=actual)
    config = {key:row[key] for key in ('component','symbol','timeframe','horizon','modelRecipe','marketData','configurationId')}
    return row,config,criterion


@pytest.mark.parametrize('component', ['arima.return','ets.return','localtrend.return','kronos-mini.ohlc','chronos2.sequence','dlinear.return'])
def test_terminal_sign(component):
    row,_,_ = inputs(component, -.03, [bar(1,98)])
    assert answer(row) == (-1,-1)
    assert resolved_answer(row)['actual'] == -1
    assert resolved_answer(dict(row,actual=[])) is None
    two,_,_=inputs(component, -.03, [bar(1,105),bar(2,98)])
    assert resolved_answer(two) is None


def test_native_median_direction_and_ties():
    row,_,_ = inputs('quantile.quantiles', [-.08, .01, .15], [bar(1,90)])
    assert answer(row) == (1,1)
    assert resolved_answer(row)['actual'] == -1
    row,_,_ = inputs('hmm.direction', [.4,.4,.2], [bar(1,90)])
    assert answer(row) is None


def test_position_scope_preserves_independent_tools():
    plan=qualification_plan('test','short','1Day',symbol='SPY')
    inactive={'ar.return','ridge.return','elasticnet.return','markov.return','lightgbm.barrier',
              'student_t.tail','logistic.time_event','lambdarank.ranking'}
    assert inactive <= COMPONENTS.keys()
    assert not inactive.intersection(plan['models'])
    assert {'hmm.direction','catboost.reversal','kronos-mini.ohlc','tcn.quantiles','arima.return'} <= plan['models'].keys()


@pytest.mark.parametrize('component', ['catboost.reversal','randomforest.reversal','extratrees.reversal',
                                     'logistic.reversal','matrixprofile.reversal'])
def test_reversal_is_an_event_against_preceding_trend(component):
    history = [bar(k,100+k/10) for k in range(-64,1)]
    row,_,_ = inputs(component,[.2,.8],[bar(1,97)],history=history)
    assert answer(row) == (-1,1)
    assert resolved_answer(row)['actual'] == 1
    row['native']['value'] = [.8,.2]
    assert answer(row) is None


def receipt(row,criterion,cutoff,target,forecast_id,correct,version=SCORING_VERSION):
    return dict(component=row['component'],symbol=row['symbol'],modelRecipe=row['modelRecipe'],
        issuedAt=bar(cutoff)['availableAfter'],cutoff=bar(cutoff)['availableAfter'],
        forecastId=forecast_id,scoringVersion=version,
        outcomes=[dict(criterion=criterion,measurement=dict(scoringVersion=version,prediction=1,
            actual=1 if correct else -1,through=bar(target)['availableAfter']))])


def test_rolling_fitness_has_exactly_thirty_resolved_targets():
    row,_,criterion = inputs('arima.return',.03,[bar(1,105)])
    observations=[receipt(row,criterion,t-1,t,str(t),t==-30) for t in range(-30,0)]
    new=receipt(row,criterion,-1,0,'new',False)
    future=receipt(row,criterion,0,1,'future',True)
    wrong_model=dict(new,component='locallevel.return')
    old_rule=receipt(row,criterion,-1,0,'old',True,'expired-scoring')
    moment=lambda hour:bar(hour)['availableAfter']
    prior=measured_fit(None,observations+[new,future],criterion,as_of=moment(-1))
    assert (prior['correct'],prior['resolved'])==(1,30)
    assert prior['fitFactor']==pytest.approx(2**(-29/15)/sum(2**(-age/15) for age in range(30)))
    current=measured_fit(None,[*observations,new,future,wrong_model,old_rule,new],criterion,as_of=moment(0))
    assert (current['correct'],current['incorrect'],current['resolved'],current['fitFactor'])==(0,30,30,0)
    assert current['evidenceIds'][0]['forecastId']=='-29'
    assert current['evidenceIds'][-1]['forecastId']=='new'
    assert measured_fit(None,[future],criterion,as_of=moment(0))['fitFactor'] is None


def test_signed_total_inverts_once_and_old_receipts_do_not_vote():
    # AR's latest answer missed, so +1 Ãƒâ€” 0 contributes zero.
    # Kronos's latest answer matched, so -1 Ãƒâ€” 1 contributes -1.
    rows, configs = [], []
    for component, value, correct in [('arima.return',.03,False),('chronos2.sequence',-.02,True)]:
        row,config,criterion = inputs(component,value,[bar(1,90)])
        history=[receipt(row,criterion,-3,-2,'first',True),receipt(row,criterion,-2,-1,'second',correct)]
        config['initialFit']=dict(criterion=criterion,modelRecipe=row['modelRecipe'],use='return',fitnessReceipts=history)
        rows.append(row)
        configs.append(config)
    long, = qualified_trade_evidence(configs,rows,'long')
    short, = qualified_trade_evidence(configs,rows,'short')
    assert long['directionalCount'] == pytest.approx(-1/(1+2**(-1/15)))
    assert short['directionalCount'] == -long['directionalCount']
    assert short['volatilityCount'] is None
    assert confidence_management(long['directionalCount'],held=True,can_manage=True,strategy_allows_add=True) == 'STAY'
    assert confidence_management(short['directionalCount'],held=True,can_manage=True,strategy_allows_add=True) == 'STAY'
    assert investment_addition(1000,1500,0,1.4,2.8)==(Decimal('2800'),Decimal('1300'))
    assert investment_addition(1000,1500,200,1.4,2.8)[1]==Decimal('1100')
    assert investment_addition(1000,1500,0,0,2.8)[1]==0
    assert confidence_quantity(4,10,3.2,4,'buy',directional_count=3.2)['quantity'] == 10
    for config in configs:
        config['initialFit']['criterion']['scoringVersion']='legacy'
    assert qualified_trade_evidence(configs,rows,'long') == []


def test_quant_and_trader_resolve_the_same_native_forecast(monkeypatch):
    from app.python_models import forecast_workbench

    row,config,criterion = inputs('arima.return',-.03,[bar(1,95)])
    row.update(origin=row['history'][-1],normalized={})
    model = Mock(side_effect=lambda *_,decision_cutoff,**kwargs:
                 {**row,'actual':[]} if decision_cutoff==row['cutoff'] else {'status':'unavailable'})
    market=dict(series={'SPY':dict(rows=[*row['history'],*row['actual']])})
    monkeypatch.setattr(forecast_workbench,'run_component',model)
    choice=dict(uses=['return'],criteria={'return':criterion},recipe=row['modelRecipe'])
    q, = bootstrap_receipts(row,market,choice)
    assert model.call_count==30
    assert model.call_args.kwargs['decision_cutoff']==row['cutoff']
    read = Mock(return_value=market['series']['SPY'])
    monkeypatch.setattr(forecast_workbench,'series',read)
    config['initialFit']=dict(criterion=criterion,use='return')
    assert validate_issued_forecast(row,config,bar(0)['availableAfter'])['status']=='AWAITING_MATURITY'
    read.assert_not_called()
    f=validate_issued_forecast(row,config,bar(1)['availableAfter'])
    assert f['status']=='EVALUATED'
    assert q['outcomes'][0]['measurement']==f['outcomes'][0]['measurement']
    assert f['outcomes'][0]['measurement']['actual']==-1


def test_saved_issue_bootstrap_grades_without_historical_inference(monkeypatch):
    from app.python_models import forecast_workbench
    from app.python_models.trading_forecast import _timestamp
    row,_,criterion=inputs('arima.return',-.03,[bar(1,95)])
    row.update(origin=row['history'][-1],normalized={})
    market={'series':{'SPY':{'rows':[*row['history'],*row['actual']]}}}
    choice=dict(uses=['return'],criteria={'return':criterion},recipe=row['modelRecipe'])
    model=Mock(side_effect=AssertionError('Historical inference was requested'))
    monkeypatch.setattr(forecast_workbench,'run_component',model)
    saved={_timestamp(row['cutoff']):row}
    record,=bootstrap_receipts(row,market,choice,saved=saved)
    assert record['outcomes'][0]['measurement']['actual']==-1
    assert bootstrap_receipts(row,market,choice,saved={})==[]
    model.assert_not_called()


def test_position_catalog_keeps_volatility_out():
    plan=qualification_plan('test','short','1Day',symbol='SPY')
    assert not any(COMPONENTS[k].task=='variance' for k in plan['models'])
    assert not supports_position_count(COMPONENTS['logistic.time_event'])


@pytest.mark.parametrize("frame", ["1Hour", "1Day", "1Week"])
def test_quant_uses_selected_timeframe_and_only_one_candle(frame):
    plan = qualification_plan("single step", "short", frame, symbol="SPY")
    for choice in plan["models"].values():
        criterion, = choice["criteria"].values()
        assert criterion["horizon"] == 1
        assert criterion["frame"] == frame


def test_one_candle_signed_provider_prediction_uses_its_native_answer():
    row, _, _ = inputs("jev.direction_sequence", [1], [bar(1, 105)])
    assert answer(row) == (1, 1)
    assert resolved_answer(row)["actual"] == 1
    row["native"]["value"] = [1, -1]
    assert answer(row) is None


def test_workbench_count_plan_pins_its_scope_before_issuing_slots(monkeypatch):
    from contextlib import nullcontext
    from uuid import uuid4

    import numpy as np

    from app.python_models import forecast_workbench, trading_workbench_runs as runs

    run_id = str(uuid4())
    cursor = Mock()
    cursor.fetchone.return_value = {"owner_user_id": "owner"}
    connection = Mock()
    connection.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(runs, "connect_postgres", lambda: nullcontext(connection))
    monkeypatch.setattr(runs, "_require_forecast_card", lambda *_, **kwargs: {"runtime_profile": "quant-analyst"})
    market = {"rows": [bar(n) for n in range(-64, 1)], "slot": np.arange(65)}
    monkeypatch.setattr(forecast_workbench, "series", lambda *_, **kwargs: market)
    begin = Mock(return_value={"workbenchRunId": run_id, "status": "running"})
    monkeypatch.setattr(runs, "begin_run", begin)
    end = bar(0)["availableAfter"]
    plan = runs.begin_trade_qualification("project", "deck", "quant", symbol="SPY", frame="1Hour",
                                           end=end, opportunity="test pinned horizon", side="long")
    assert (plan["timeframe"], plan["horizon"]) == ("1Hour", 1)
    kwargs = begin.call_args.kwargs
    assert (kwargs["timeframe"], kwargs["horizon"]) == ("1Hour", 1)
    cursor.fetchone.return_value = {
        "data_provenance": {
            "symbol": "SPY", "timeframe": "1Hour", "horizon": 1, "dataCutoff": end,
            "expectedSlots": ["arima.return@1"], "marketDataset": kwargs["market_dataset"],
            "setup": {"tradeQualification": kwargs["trade_qualification"]},
        },
        "lifecycle_events": [],
    }
    slot = runs.trade_qualification_slot("project", "deck", "quant", run_id,
                      slot="arima.return@1", instrument="SPY", anchor=end, component="arima.return")
    assert (slot["timeframe"], slot["horizon"]) == ("1Hour", 1)


def test_latest_completed_outcome_reweights_the_next_vote():
    from app.python_models.adaptive_trade_forecasts import forecast_view

    row, config, criterion = inputs("arima.return", .03, [bar(1, 95)])
    seed = receipt(row, criterion, -1, 0, "quant-last-backtest", True)
    config["initialFit"] = dict(criterion=criterion, modelRecipe=row["modelRecipe"], use="return",
                                through=bar(0)["availableAfter"], fitnessReceipts=[
                                  receipt(row,criterion,-2,-1,'quant-earlier',True),seed])
    # An old numeric summary cannot be used as a live Fit Factor.
    config["currentFit"] = dict(fitFactor=0.25, correct=1, resolved=4)
    selection = dict(forecastConfigurations=[config], qualificationRunId="quant-run", side="long")

    first = forecast_view(selection, [], [row])
    assert first["forecastEvidence"][0]["directionalCount"] == 1
    assert first["members"][0]["fitFactor"] == 1

    resolved = receipt(row, criterion, 0, 1, row["forecastId"], False)
    resolved.update(configurationId=config["configurationId"], status="EVALUATED", through=bar(1)["availableAfter"])
    event = dict(kind="forecast_validation", receipt=resolved, qualificationRunId="quant-run")
    at_next = forecast_view(selection, [event], [row])
    older=2**(-1/15)+2**(-2/15)
    assert at_next["members"][0]["fitFactor"] == pytest.approx(older/(1+older))
    assert at_next["forecastEvidence"][0]["directionalCount"] is None

    next_row = dict(row, cutoff=bar(1)["availableAfter"], issuedAt=bar(1)["availableAfter"],
                    targets=[bar(2)["timestamp"]], targetAvailability=[bar(2)["availableAfter"]],
                    forecastId="next-issued-forecast")
    next_view = forecast_view(selection, [event], [row, next_row])
    vote, = next_view["forecastEvidence"][0]["votes"]
    assert vote["vote"]==1
    assert vote["fitFactor"]==vote["contribution"]==at_next["members"][0]["fitFactor"]
    assert next_view["forecastEvidence"][0]["directionalCount"]==vote["contribution"]
    assert first["forecastEvidence"][0]["directionalCount"] == 1


def test_zero_fitness_still_retains_the_raw_model_vote():
    row, config, criterion = inputs("arima.return", -.03, [bar(1, 95)])
    seed = [receipt(row, criterion, -2, -1, "quant-earlier", False),
            receipt(row, criterion, -1, 0, "quant-last-backtest", False)]
    config["initialFit"] = dict(criterion=criterion, modelRecipe=row["modelRecipe"], use="return",
                                fitnessReceipts=seed)
    long, = qualified_trade_evidence([config], [row], "long")
    short, = qualified_trade_evidence([config], [row], "short")
    assert long["participating"] == short["participating"] == 1
    assert [(g["votes"][0]["vote"],g["votes"][0]["fitFactor"],g["directionalCount"])
            for g in (long,short)] == [(-1,0.0,0.0),(1,0.0,0.0)]


def test_kronos_grades_leads_as_their_candles_close(monkeypatch):
    from app.python_models import forecast_workbench

    row,config,criterion=inputs('kronos-mini.ohlc',.03,[bar(1,105)])
    h=criterion['countPathHorizon']
    predicted=[103,101,102]+[102]*(h-3)
    row['native']['countPath']=[
        dict(target=bar(n)['timestamp'],availableAfter=bar(n)['availableAfter'],close=close)
        for n,close in enumerate(predicted,1)]
    seed=receipt(row,criterion,-8,-4,'quant-run',True)
    grade=seed['outcomes'][0]
    seed['outcomes']=[dict(grade,measurement=dict(grade['measurement'],lead=n)) for n in (1,2,3)]
    miss=receipt(row,criterion,-7,-3,'quant-miss',False)
    miss['outcomes'][0]['measurement']['lead']=2
    miss['outcomes'].extend(dict(grade,measurement=dict(miss['outcomes'][0]['measurement'],
                              lead=n,actual=1)) for n in (1,3))
    config['initialFit']=dict(criterion=criterion,modelRecipe=row['modelRecipe'],use='ohlc',
                              fitnessReceipts=[seed,miss])
    long,=qualified_trade_evidence([config],[row],'long')
    short,=qualified_trade_evidence([config],[row],'short')
    assert long['directionalCount']==1 and short['directionalCount']==-1
    older=2**(-1/15)
    f2=older/(1+older)
    assert long['kronosFutureVotes'][0]['contribution']==pytest.approx(-.5*f2)
    assert long['kronosFutureVotes'][0]['resolved']==2
    assert long['kronosFutureVotes'][1]['contribution']==.25
    assert long['investmentCount']==pytest.approx(1-.5*f2+.25)
    assert short['investmentCount']==-long['investmentCount']

    rates=[*row['history'],bar(1,105),bar(2,102)]
    monkeypatch.setattr(forecast_workbench,'series',lambda *args:dict(
        rows=[b for b in rates if b['availableAfter']<=args[2]]))
    early=validate_issued_forecast(row,config,bar(1)['availableAfter'])
    partial=validate_issued_forecast(row,config,bar(2)['availableAfter'])
    assert early['status']==partial['status']=='PARTIALLY_EVALUATED'
    assert [o['measurement']['lead'] for o in early['outcomes']]==[1]
    assert [(o['measurement']['lead'],o['measurement']['actual'])
            for o in partial['outcomes']]==[(1,1),(2,-1)]


def test_kronos_malformed_candles_leave_gaps_without_shifting_lead_weights():
    from app.python_models.forecast_workbench import project_kronos_count
    from app.python_models.trading_trade_qualification import count_outcomes

    row, config, criterion = inputs('kronos-mini.ohlc', .03, [bar(1, 105)])
    actual = [bar(n, 100+n) for n in range(1,8)]
    sample = [dict(point,high=99) if i in (0,3) else point for i,point in enumerate(actual)]
    other = [dict(sample[1],high=99),dict(sample[2],close=106,high=107)]
    row['native']['candles'] = dict(samplePaths=[dict(points=sample),dict(points=other)])
    assert project_kronos_count(row['native'], [point['timestamp'] for point in actual],
                               [point['availableAfter'] for point in actual], 100)
    path = row['native']['countPath']
    assert [item['validSamples'] for item in path] == [0,1,2,0,1,1,1]
    assert [item['close'] for item in path] == [None,102,104.5,None,105,106,107]
    assert row['native']['value'] is None

    grades = count_outcomes(row,criterion,'ohlc',actual)
    assert [grade['measurement']['lead'] for grade in grades] == [3,6,7]
    seed = [receipt(row,criterion,t-1,t,str(t),True) for t in (-2,-1)]
    for item in seed:
        grade = item['outcomes'][0]
        item['outcomes'] = [dict(grade,measurement=dict(grade['measurement'],lead=lead)) for lead in (1,3,6,7)]
    config['initialFit'] = dict(criterion=criterion,modelRecipe=row['modelRecipe'],use='ohlc',fitnessReceipts=seed)
    long, = qualified_trade_evidence([config],[row],'long')
    short, = qualified_trade_evidence([config],[row],'short')
    assert long['directionalCount'] is None and long['participating'] == 0
    assert long['kronosImmediateContribution'] == 0
    assert [(item['lead'],item['contribution']) for item in long['kronosFutureVotes']] == [(3,.25),(6,.03125),(7,.015625)]
    assert long['kronosTotalContribution'] == .296875
    assert short['kronosTotalContribution'] == -.296875


def test_kronos_count_cannot_exceed_geometric_bound_or_turn_an_exit():
    row,config,criterion=inputs('kronos-mini.ohlc',.03,[bar(1,105)])
    h=criterion['countPathHorizon']
    assert h==7
    row['native']['countPath']=[
        dict(target=bar(n)['timestamp'],availableAfter=bar(n)['availableAfter'],close=100+n)
        for n in range(1,h+1)]
    seed=[receipt(row,criterion,t-1,t,str(t),True) for t in range(-29,1)]
    for item in seed:
        grade=item['outcomes'][0]
        item['outcomes']=[dict(grade,measurement=dict(grade['measurement'],lead=lead)) for lead in range(1,h+1)]
    config['initialFit']=dict(criterion=criterion,modelRecipe=row['modelRecipe'],use='ohlc',fitnessReceipts=seed)
    # The modeled close increases on each candle. At full fitness the finite sum is 2 - 2**(1-h).
    long,=qualified_trade_evidence([config],[row],'long')
    short,=qualified_trade_evidence([config],[row],'short')
    assert long['votes'][0]['resolved']==30
    assert long['kronosTotalContribution']==2-2**(1-h)<2
    assert short['kronosTotalContribution']==-long['kronosTotalContribution']
    assert confidence_management(-.5,held=True,can_manage=True,strategy_allows_add=True,
                                 investment_count=.50,thresholds={
                                     'exit':{'status':'manual','value':-.5},'pyramid':{'status':'manual','value':1}})=='EXIT'


@pytest.mark.parametrize('outcomes,numerator',[
    ([True]*30,sum(2**(-age/15) for age in range(30))),
    ([False]*30,0), ([False]*29+[True],1),
    ([True]*29+[False],sum(2**(-age/15) for age in range(1,30))),
    ([False]*28+[True,False],2**(-1/15)),
    ([True]+[False]*29,2**(-29/15)),
])
def test_exponential_decay_uses_the_same_weight_function_for_every_observation(outcomes,numerator):
    row,_,criterion=inputs('arima.return',.03,[bar(1,105)])
    rows=[receipt(row,criterion,t-1,t,str(t),answer) for t,answer in
          zip(range(1-len(outcomes),1),outcomes,strict=True)]
    expected=numerator/sum(2**(-age/15) for age in range(len(outcomes)))
    fit=measured_fit(None,rows,criterion,as_of=bar(0)['availableAfter'])
    assert fit['fitFactor']==pytest.approx(expected)
    assert fit['correct']==sum(outcomes) and fit['resolved']==len(outcomes)
    assert fit['fitFactor']==fit['correctWeight']
    assert fit['correctWeight']+fit['incorrectWeight']==pytest.approx(1)


def test_single_resolved_forecast_is_reported_without_a_fit_weight():
    row,_,criterion=inputs('arima.return',.03,[bar(1,105)])
    observed=receipt(row,criterion,-1,0,'lone',True)
    fit=measured_fit(None,[observed],criterion,as_of=bar(0)['availableAfter'])
    assert (fit['resolved'],fit['correct'],fit['fitFactor'])==(1,1,None)


def test_fit_parameters_are_pinned_per_run():
    plan=qualification_plan('test','short','1Day',symbol='SPY',fit_window=17,fit_half_life=8)
    criterion=plan['models']['arima.return']['criteria']['return']
    assert (criterion['fitWindow'],criterion['fitHalfLife'])==(17,8)


@pytest.mark.parametrize('count,action', [(-1.5,'EXIT'),(-.5,'EXIT'),(-.4999,'STAY'),
                                         (0,'STAY'),(.4999,'PYRAMID'),(.5,'PYRAMID')])
def test_manual_exit_threshold_does_not_round_investment_support(count,action):
    assert confidence_management(count,held=True,can_manage=True,strategy_allows_add=True,
                                 investment_count=2.8,thresholds={
                                     'exit':{'status':'manual','value':-.5},'pyramid':{'status':'manual','value':1}})==action
    assert confidence_management(-.5,held=True,can_manage=True,strategy_allows_add=False,
                                 decision_scope='add')=='STAY'


def test_adaptive_thresholds_choose_best_normalized_economic_subset():
    from app.python_models.trade_count import action_thresholds, count_threshold_settings

    settings=count_threshold_settings(dict(exit=dict(halfLife=None),pyramid=dict(halfLife=None)))
    def examples(values):
        return [dict(episode=str(j),cutoff=bar(j-1)['availableAfter'],resolvedAt=bar(j)['availableAfter'],
                     count=count,benefit=advantage)
                for j,(count,advantage) in enumerate(values,-3)]
    turns=examples(((-.2,-.01),(-.8,.03),(-1.2,.02)))
    adds=examples(((1.2,-.01),(1.8,.03),(2.4,.02)))
    outcomes={'exit':turns,'pyramid':adds}
    no_history=action_thresholds(settings,{},bar(0)['availableAfter'])
    assert no_history['exit']['value'] is None and no_history['pyramid']['value'] is None
    full=action_thresholds(settings,outcomes,bar(0)['availableAfter'])
    assert full['exit']['value']==-.8 and full['pyramid']['value']==1.8
    assert full['exit']['score']==pytest.approx(1/60)
    assert full['pyramid']['score']==pytest.approx(1/60)
    only_loss=action_thresholds(settings,outcomes,bar(-3)['availableAfter'])
    assert only_loss['exit']['eligible']==1 and only_loss['exit']['status']=='unsupported'
    assert only_loss['exit']['value'] is None and only_loss['pyramid']['value'] is None
    manual=count_threshold_settings(dict(exit=dict(mode='manual',manual=-.9)))
    assert action_thresholds(manual,outcomes,bar(0)['availableAfter'])['exit']['value']==-.9


@pytest.mark.parametrize('status,value,expected',[
    (None,-.5,'STAY'),('unsupported',None,'STAY'),('unsupported',-.5,'STAY'),
    ('stale',-.5,'STAY'),('calibrated',-.8,'EXIT'),('manual',-.9,'EXIT'),
])
def test_exit_requires_a_current_calibration_or_an_explicit_manual_threshold(status,value,expected):
    assert confidence_management(-1,held=True,can_manage=True,strategy_allows_add=False,
        thresholds={'exit':{'status':status,'value':value},'pyramid':{'status':'manual','value':1}})==expected


def test_exit_threshold_counts_the_first_trigger_per_position_and_depreciates_resolved_opportunities():
    from app.python_models.trade_count import _action_threshold

    def sample(episode, issue, resolved, count, benefit):
        return dict(episode=episode,cutoff=bar(issue)['availableAfter'],resolvedAt=bar(resolved)['availableAfter'],
                    count=count,benefit=benefit)

    first=sample('long trade',-20,-3,-.6,.04)
    second=sample('long trade',-18,-3,-.9,.07)
    loss=sample('other trade',-8,-2,-.75,-.05)
    another=sample('second winner',-9,-1,-1.2,.025)
    future=sample('unresolved trade',-7,1,-.6,1)
    config=dict(mode='adaptive',manual=-.5,historyLength=30,halfLife=15)
    lone=_action_threshold('exit',config,[first,second,second,loss,future],bar(0)['availableAfter'])
    assert lone['value'] is None and lone['eligible']==3
    result=_action_threshold('exit',config,[first,second,second,loss,another,future],bar(0)['availableAfter'])
    assert result['value']==-.9 and result['eligible']==4 and result['positions']==2
    weights=sum(2**(-age/15) for age in range(4))
    assert result['score']==pytest.approx((.025+.07*2**(-2/15))/weights)
    assert result['scoreWithoutBestPosition']==pytest.approx(.025/weights)
    assert _action_threshold('exit',config,[first,second,loss],bar(-4)['availableAfter'])['value'] is None


@pytest.mark.parametrize('early_cash,native_price,native_fee,benefit',[
    (999,94,.94,.05994), (1008.99,110,1.10,-.08991),
])
def test_exit_opportunity_uses_completed_native_liquidation_after_fees(early_cash,native_price,native_fee,benefit):
    from app.python_models.trade_count import native_action_opportunities, timestamp
    from zoneinfo import ZoneInfo

    def fill(index, side, price, cost):
        time=bar(index)['timestamp']
        session=timestamp(time).astimezone(ZoneInfo('America/New_York')).date().isoformat()
        return dict(id=index,orderId=str(index),timestamp=time,session=session,side=side,quantity=10,price=price,tradeCost=cost)

    step=dict(cutoff=bar(0)['availableAfter'],resolvedAt=bar(1)['availableAfter'],directionalCount=-.9,
              held=10,baseInvestment=1000,earlyExitCash=early_cash)
    buy=fill(0,'buy',100,1)
    sell=fill(3,'sell',native_price,native_fee)
    market=[bar(n) for n in range(4)]
    trace=[{'countResolvedStep':step}]
    assert native_action_opportunities(dict(decisions=trace,fills=[buy]),market)=={'exit':[], 'pyramid':[]}
    row,=native_action_opportunities(dict(decisions=trace,fills=[buy,sell]),market)['exit']
    assert row['resolvedAt']==bar(3)['availableAfter'] and row['benefit']==pytest.approx(benefit)
    add=dict(step,directionalCount=.9,investmentCount=2.3,pricedAdd={'price':100,'quantity':5,'cash':-500.5})
    row,=native_action_opportunities(dict(decisions=[{'countResolvedStep':add}],fills=[buy,sell]),market)['pyramid']
    expected=.04895 if native_price==110 else -.03097
    assert row['resolvedAt']==bar(3)['availableAfter'] and row['benefit']==pytest.approx(expected)


def test_count_step_grades_economic_direction_and_add_from_executable_next_bar():
    from app.python_models.trade_count import resolve_count_step
    from lumibot.backtesting import BacktestingBroker

    # The existing fill methods only read their price arguments.
    replay=object.__new__(BacktestingBroker)
    here,then=bar(0), bar(1,96,opening=100,high=103,low=95)
    step=dict(cutoff=here['availableAfter'],target=then['timestamp'],held=10,initialInvestment=1000,
              directionalCount=-.8,investmentCount=1.8,feeRate=.001,cash=2000,
              exitOrder=dict(limit=None,quantity=10),addOrder=dict(limit=None,quantity=5))
    hit=resolve_count_step(step,then,limit_fill=replay.limit_order,stop_fill=replay.stop_order)
    assert hit['earlyExitCash']==pytest.approx(999)
    assert hit['pricedAdd']==dict(price=100,quantity=5,cash=pytest.approx(-500.5))
    # At $100 and 0.1% per share, $425 buys four shares for $400.40. $100 buys none.
    partial=resolve_count_step(dict(step,cash=425),then,limit_fill=replay.limit_order,stop_fill=replay.stop_order)
    assert partial['pricedAdd']==dict(price=100,quantity=4,cash=pytest.approx(-400.40))
    unfunded=resolve_count_step(dict(step,cash=100),then,limit_fill=replay.limit_order,stop_fill=replay.stop_order)
    assert 'pricedAdd' not in unfunded
    assert resolve_count_step(step,here,limit_fill=replay.limit_order,stop_fill=replay.stop_order) is None
    missed=resolve_count_step(dict(step,addOrder=dict(limit=90,quantity=5)),then,
                              limit_fill=replay.limit_order,stop_fill=replay.stop_order)
    assert 'pricedAdd' not in missed
    stopped=resolve_count_step(dict(step,mandatoryExit=True),then,
                               limit_fill=replay.limit_order,stop_fill=replay.stop_order)
    assert 'earlyExitCash' not in stopped and 'pricedAdd' not in stopped


def test_supercandle_uses_fitted_prices_real_votes_count_and_independent_volatility():
    target='2026-11-30T05:00:00+00:00'; cutoff='2026-11-29T21:00:00+00:00'
    common=dict(symbol='SPY',timeframe='1Day',horizon=1,cutoff=cutoff,targets=[target],
                origin=dict(close=100.),evidenceMode='issued',status='complete')
    def row(component,task,native=None,direction=None):
        return dict(common,configurationId=component,component=component,task=task,native=native or {},
                    normalized=None if direction is None else {'direction':direction})
    prices=[row('ets.return','return',{'lines':[[{'timestamp':target,'value':101.}]]}),
            row('kronos-mini.ohlc','ohlc',{'candles':{'chart':{'steps':[{'timestamp':target,'mean':103.}]}}})]
    risks=[row('garch.variance','variance',{'bands':[[{'timestamp':target,'low':97.,'high':105.}]]}),
           row('gjr.variance','variance',{'bands':[[{'timestamp':target,'low':96.,'high':106.}]]})]
    tips=[row('hmm.direction','direction',direction='BUY'),row('jev.direction_sequence','direction_sequence'),
          row('gaussiannb.direction','direction',direction='NO_TRADE'),row('mlp.direction','direction',direction='BUY')]
    tips[1]['normalized']={'direction_sequence':[-1]}
    fitted={'ets.return':.5,'kronos-mini.ohlc':1.,'garch.variance':.4,'gjr.variance':.8,
            'hmm.direction':.6,'jev.direction_sequence':.7,'gaussiannb.direction':.3,'mlp.direction':.9}
    votes=[dict(component=component,fitFactor=fit,vote=1) for component,fit in fitted.items()]
    evidence=[dict(cutoff=cutoff,timeframe='1Day',horizon=1,votes=votes,
                   candles=[dict(target=target,count=1.75,votes=[dict(contribution=1.0),dict(contribution=1.25)])])]
    payload=_supercandle_payload([],prices+risks+tips,prices+risks,evidence,[])
    assert payload['source']=='retained-forecast-evidence' and payload['target']==target
    assert payload['weightedMean']==pytest.approx((101*.5+103)/1.5)
    assert [(tip['component'],tip['direction'],tip['fitFactor']) for tip in payload['tips']]==[
        ('hmm.direction','up',.6),('jev.direction_sequence','down',.7),
        ('gaussiannb.direction','neutral',.3),('mlp.direction','up',.9)]
    assert payload['count']==2.25
    assert payload['garch']==dict(low=97.,high=105.,fitFactor=.4)
    assert payload['gjrGarch']==dict(low=96.,high=106.,fitFactor=.8)
    assert payload['railLow']==pytest.approx(99.5)
    assert payload['railHigh']==pytest.approx(103.5)
    assert payload['unavailable']==[]
