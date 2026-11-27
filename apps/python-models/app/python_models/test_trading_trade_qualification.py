# Entity: Trading
# Relationship: Exercises per-opportunity qualification, pinned forward votes, and independent Size evidence.

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.python_models import trading_workbench_runs as runs
from app.python_models.forecast_components import COMPONENTS, forecast_recipe
from app.python_models.trade_count import confidence_management, confidence_quantity, qualified_trade_evidence
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_trade_qualification import qualification_plan, qualify_trade_forecasts


def _run(symbol, opportunity, *, risk_score, direction_reversed):
    models = [('elasticnet.return', ['return']), ('student_t.tail', ['tail'])]
    plan = qualification_plan(opportunity,'long','1Day',[{'component':model,'uses':uses} for model,uses in models])
    origin = datetime(2025, 4, 1, tzinfo=timezone.utc)
    config = dict(symbol=symbol,timeframe='1Day',horizon=5,dataCutoff=(origin+timedelta(days=20)).isoformat(),
                  setup=dict(tradeQualification=plan,qualificationWindows=3))
    market = dict(symbol=symbol,timeframe='1Day',feed='iex',adjustment='raw')
    rows=[]
    for i,actual in enumerate((-1,)):
        cutoff=(origin+timedelta(days=5*i)).isoformat()
        end=(origin+timedelta(days=5*(i+1))).isoformat()
        for model,uses in models:
            trial = (dict(metric='Terminal error in ATR',score=1.5,matchedDirection=not direction_reversed,actual=actual)
                     if model=='elasticnet.return' else dict(metric='Category match',score=float(risk_score<.25)))
            rows.append(dict(forecastId=str(uuid4()),component=model,evidenceMode='reconstructed',status='complete',
                symbol=symbol,timeframe='1Day',horizon=5,marketData=market,cutoff=cutoff,
                actual=[{'availableAfter':end}],native={'detail':{}},
                modelRecipe=forecast_recipe(COMPONENTS[model],'1Day'),qualificationTrials={uses[0]:trial}))
    return config,rows


def test_different_opportunities_pin_only_their_passing_uses(monkeypatch):
    first, first_rows = _run('AAPL','first',risk_score=.1,direction_reversed=True)
    second, second_rows = _run('AAPL','second',risk_score=.8,direction_reversed=False)
    snapshots = {}
    for config, observations in ((first,first_rows),(second,second_rows)):
        key=config['setup']['tradeQualification']['opportunity']
        snapshots[key]=dict(workbenchRunId=str(uuid4()),configuration=config,unresolvedSlots=[],
                            forecastQualifications=qualify_trade_forecasts(observations,config))
    monkeypatch.setattr(runs,'read_run',lambda _,p,d,run_id,**kwargs: snapshots[run_id])
    pinned = [runs.qualified_forecast_handoff(None,'project','deck','quant',key,'AAPL','long',opportunity=key)
              for key in ('first','second')]
    assert [[row['component'] for row in item['forecastConfigurations']] for item in pinned]==[
        ['student_t.tail'],['elasticnet.return']]
    assert pinned[0]['forecastConfigurations'][0]['qualifiedUses'][0]['coverage']==1
    assert pinned[1]['forecastConfigurations'][0]['modelRecipe']==second_rows[0]['modelRecipe']
    with pytest.raises(TradingBoundaryError,match='scope_mismatch'):
        runs.qualified_forecast_handoff(None,'project','deck','quant','first','AAPL','long',opportunity='second')


def test_qualification_excludes_outcomes_after_the_trade_cutoff():
    config, observations = _run('AAPL','earlier',risk_score=.1,direction_reversed=False)
    config['dataCutoff']=observations[0]['cutoff']
    reports=qualify_trade_forecasts(observations,config)
    assert all(row['status'] in ('UNAVAILABLE','INCOMPATIBLE') and row['coverage']==0 for row in reports)


def test_pinned_forward_direction_votes_are_integer_and_risk_is_separate():
    models = [('gaussiannb.direction','direction',2),('extratrees.direction','direction',1),('lightgbm.tail','tail',[.9,.1])]
    configs, observations = [], []
    for model, use, value in models:
        receipt = dict(configurationId=str(uuid4()),forecastId=str(uuid4()),component=model,symbol='AAPL',
            timeframe='1Day',horizon=5,modelRecipe=forecast_recipe(COMPONENTS[model],'1Day'),
            marketData=dict(symbol='AAPL',timeframe='1Day',feed='iex',adjustment='raw'),
            status='complete',evidenceMode='issued',cutoff='2025-04-01T20:00:00-04:00',
            native=dict(value=value,scoreKind='class' if use=='direction' else 'native'))
        configs.append(dict(receipt,qualifiedUses=[dict(use=use,status='PASS')]))
        if model!='extratrees.direction':
            observations.append(receipt)
    rejected = dict(observations[0],modelRecipe={'different':True})
    group,=qualified_trade_evidence(configs,observations,'buy')
    assert group['count']==1 and type(group['count']) is int
    assert group['unavailableModels']==['extratrees.direction']
    assert group['sizeEvidence'][0]['value']==[.9,.1]
    assert qualified_trade_evidence(configs,[rejected],'buy')[0]['count'] is None
    assert qualified_trade_evidence(configs,observations,'sell')[0]['count']==-1


def test_catalog_keeps_archives_and_declares_one_directional_use_per_family():
    from app.python_models.forecast_components import ARCHIVED_VARIANTS, directional_family

    plan=qualification_plan('one trade','long','1Day',None)
    assert set(plan['models'])==set(COMPONENTS)
    assert all(plan['models'][key]['incompatible'] for key in ARCHIVED_VARIANTS)
    assert not plan['models']['kronos-mini.ohlc']['incompatible']
    assert not plan['models']['chronos2.sequence']['incompatible']
    active=[directional_family(COMPONENTS[key]) for key,choice in plan['models'].items() if not choice['incompatible']]
    assert len(active)==len(set(active))


def test_count_supports_size_and_management_for_the_actual_trade():
    assert confidence_quantity(100,200,10,20,'buy')['quantity']==150
    assert confidence_quantity(100,200,10,20,'sell')['quantity']==150
    assert confidence_quantity(100,200,-10,20,'sell')['quantity']==100
    assert confidence_quantity(100,200,None,0,'buy')['quantity']==100
    assert confidence_management(-1,held=True,can_manage=True,strategy_allows_add=False)=='EXIT'
    assert confidence_management(0,held=True,can_manage=True,strategy_allows_add=True)=='STAY'
    assert confidence_management(1,held=True,can_manage=True,strategy_allows_add=True)=='PYRAMID'


def test_volatility_votes_only_for_the_approved_movement_payoff():
    model='garch.variance'
    recipe=forecast_recipe(COMPONENTS[model],'1Day')
    row=dict(configurationId='risk',forecastId='forecast',component=model,symbol='AAPL',timeframe='1Day',
             horizon=4,marketData={},modelRecipe=recipe,evidenceMode='issued',status='complete',
             cutoff='2025-01-07T20:00:00Z',native={'value':.0004})
    config=dict(row,qualifiedUses=[dict(status='PASS',use='variance')])
    assert qualified_trade_evidence([config],[row],'buy')[0]['count'] is None
    asks_for_move=dict(minimumLogMovement=.02,movementMeasurement='horizon_volatility',movementPreference='above')
    assert qualified_trade_evidence([config],[row],'sell',payoff=asks_for_move)[0]['count']==1
    assert qualified_trade_evidence([config],[row],'buy',payoff={**asks_for_move,'movementPreference':'below'})[0]['count']==-1
    assert qualified_trade_evidence([config],[row],'buy',payoff={**asks_for_move,'minimumLogMovement':.04})[0]['count']==0


def test_live_forecast_waits_for_the_actual_terminal_bar():
    from app.python_models.trading_trade_qualification import validate_issued_forecast

    row=dict(component='elasticnet.return',configurationId='test',forecastId='issued',
        cutoff='2025-04-01T20:00:00Z',evidenceMode='issued',targetAvailability=['2025-04-02T20:00:00Z'],horizon=1)
    config=dict(qualifiedUses=[dict(status='PASS',use='return',criterion=dict(metric='Terminal error in ATR',threshold=2.))])
    result=validate_issued_forecast(row,config,'2025-04-02T19:00:00Z')
    assert result['status']=='AWAITING_MATURITY' and result['outcomes']==[]


def test_adaptive_count_removes_failed_votes_and_distinguishes_zero_evidence():
    from app.python_models.adaptive_trade_forecasts import forecast_view

    configs=[]
    observations=[]
    for component, output in (('gaussiannb.direction',2),('catboost.direction',0)):
        recipe=forecast_recipe(COMPONENTS[component],'1Day')
        row=dict(configurationId=component,forecastId=component+'-current',component=component,
            symbol='AAPL',timeframe='1Day',horizon=1,modelRecipe=recipe,marketData={},
            cutoff='2025-04-01T20:00:00Z',evidenceMode='issued',status='complete',native=dict(value=output,scoreKind='class'))
        observations.append(row)
        configs.append(dict(row,qualifiedUses=[dict(status='PASS',use='direction',criterion=dict(metric='Category match',threshold=1))]))
    selection=dict(strategy='frogtrader',side='buy',forecastConfigurations=configs,qualificationRunId='first')
    outcome=lambda model,state:dict(kind='forecast_validation',qualificationRunId='first',receipt=dict(
        configurationId=model,forecastId=model+'-current',status='EVALUATED',outcomes=[dict(status=state)]))
    first=forecast_view(selection,[],observations)
    assert first['forecastEvidence'][0]['count']==0 and first['forecastEvidence'][0]['hasVotingEvidence']
    assert all(row['validationStatus']=='AWAITING_MATURITY' for row in first['members'])
    fail_opposition=outcome('catboost.direction','FAIL')
    one=forecast_view(selection,[fail_opposition],observations)
    assert one['forecastEvidence'][0]['count']==1
    assert one['members'][1]['state']=='INVALIDATED'
    no_evidence=forecast_view(selection,[fail_opposition,outcome('gaussiannb.direction','FAIL')],observations)
    assert no_evidence['forecastEvidence'][0]['count']==0
    assert not no_evidence['forecastEvidence'][0]['hasVotingEvidence']
    still_invalid=forecast_view(selection,[fail_opposition,outcome('catboost.direction','PASS')],observations)
    assert still_invalid['members'][1]['state']=='INVALIDATED'


def test_invalid_probability_is_unavailable_but_a_valid_tie_can_be_neutral():
    from app.python_models.forecast_features import forecast_category

    assert forecast_category(dict(value=[.5,.5,0]),'direction') is None
    with pytest.raises(ValueError,match='Invalid forecast probability'):
        forecast_category(dict(value=[2,1,0]),'direction')
    with pytest.raises(ValueError,match='Invalid forecast category'):
        forecast_category(dict(value=-1,scoreKind='class'),'direction')


def _observed_forecast(monkeypatch, component, count, native, *, highs=None):
    import numpy as np
    from app.python_models import forecast_workbench
    from app.python_models.trading_forecast import _timestamp

    origin=datetime(2025,4,1,20,tzinfo=timezone.utc)
    labels=[(origin+timedelta(days=i)).isoformat() for i in range(-64,5)]
    rows=[dict(timestamp=stamp,availableAfter=stamp,open=100,high=101,low=99,close=100,volume=1000)
          for stamp in labels]
    for index,high in enumerate(highs or ()):
        rows[65+index]['high']=high
    def series(symbol,frame,end):
        known=[row for row in rows if _timestamp(row['availableAfter'])<=_timestamp(end)]
        return dict(rows=known,slot=np.arange(len(known)),
                    available=np.asarray([_timestamp(row['availableAfter']).timestamp() for row in known]),
                    **{field:np.asarray([row[field] for row in known]) for field in ('open','high','low','close','volume')})
    monkeypatch.setattr(forecast_workbench,'series',series)
    return dict(component=component,configurationId='test',forecastId='issued',symbol='AAPL',timeframe='1Day',
        cutoff=labels[64],origin=rows[64],history=rows[:65],
        horizon=count,targets=labels[65:65+count],targetAvailability=labels[65:65+count],
        evidenceMode='issued',native=native,modelRecipe=forecast_recipe(COMPONENTS[component],'1Day'))


def test_live_first_hit_resolves_the_recorded_barriers_without_waiting_for_the_horizon(monkeypatch):
    from app.python_models.trading_trade_qualification import validate_issued_forecast

    row=_observed_forecast(monkeypatch,'lightgbm.barrier',4,dict(value=[.1,.8,.1],levels=[95,105]),highs=[106])
    config=dict(qualifiedUses=[dict(status='PASS',use='barrier',criterion=dict(metric='Category match',threshold=1))])
    observed=row['targetAvailability'][0]
    result=validate_issued_forecast(row,config,observed)
    assert result['completedEarly'] and result['outcomes'][0]['status']=='PASS'
    row['native']['value']=[.8,.1,.1]
    assert validate_issued_forecast(row,config,observed)['outcomes'][0]['status']=='FAIL'


def test_live_price_path_only_fails_early_when_remaining_bars_cannot_save_it(monkeypatch):
    from app.python_models.trading_trade_qualification import validate_issued_forecast

    row=_observed_forecast(monkeypatch,'chronos2.sequence',4,dict(value=.2,lines=[]))
    row['native']['lines']=[[dict(timestamp=stamp,value=value)
                            for stamp,value in zip(row['targets'],[115,115,100,100],strict=True)]]
    config=dict(qualifiedUses=[dict(status='PASS',use='return',criterion=dict(
        metric='Path agreement',threshold=.5,strict=True,requiresDirection=True))])
    assert validate_issued_forecast(row,config,row['targetAvailability'][0])['status']=='AWAITING_MATURITY'
    result=validate_issued_forecast(row,config,row['targetAvailability'][1])
    assert result['completedEarly'] and result['outcomes'][0]['status']=='FAIL'
    assert result['maximumAgreement']==.5
    row['history']=[{**bar,'volume':1010} for bar in row['history']]
    assert validate_issued_forecast(row,config,row['targetAvailability'][1])['outcomes'][0]['status']=='FAIL'
    row['native']['lines'][0][0]['value']=float('nan')
    assert validate_issued_forecast(row,config,row['targetAvailability'][1])['status']=='AWAITING_MATURITY'


def test_qualification_override_requires_same_forecast_primitive():
    import pytest
    from app.python_models.trading_contract import TradingBoundaryError
    from app.python_models.trading_trade_qualification import qualification_plan

    with pytest.raises(TradingBoundaryError,match='does_not_measure_model_output'):
        qualification_plan('AAPL test','long','1Day',[{'component':'ewma.variance','acceptance':{
            'variance':{'metric':'Terminal error in ATR','threshold':2},
        }}])
    report=qualification_plan('AAPL test','long','1Day',None,
        acceptance={'return':{'metric':'Terminal error in ATR','threshold':1.5}})
    assert report['models']['mlp.return']['criteria']['return']['threshold']==1.5
    assert report['models']['chronos2.sequence']['criteria']['return']['metric']=='Path agreement'


def test_workbench_garch_needs_only_the_approved_forecast_origin(monkeypatch):
    from unittest.mock import Mock
    import numpy as np
    from app.python_models import forecast_workbench

    closes=np.linspace(97,100,601)
    dataset={'AAPL/1Day':dict(rows=[{'close':float(close)} for close in closes],close=closes,slot=np.arange(len(closes)))}
    monkeypatch.setattr(forecast_workbench,'make_example',lambda *_: {'threshold':.005})
    fit=Mock(return_value=dict(mean=.01,omega=.1,alpha=.1,beta=.8,lastVariance=.5,lastResidual=.1))
    monkeypatch.setattr(forecast_workbench,'_fit_garch',fit)
    native=forecast_workbench._inference(COMPONENTS['garch.variance'],dataset,'AAPL','1Day',2,
        ['2025-04-02T20:00:00Z','2025-04-03T20:00:00Z'],None)
    fit.assert_called_once()
    assert len(fit.call_args.args[0])==600 and native['value']>0


def test_forecast_observer_advances_only_server_selected_executions(monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import Mock
    from app.python_models import adaptive_trade_forecasts, trading_paper_orders

    cursor=Mock()
    cursor.fetchone.return_value={'claimed':True}
    cursor.fetchall.return_value=[{'lifecycle_run_id':'position','deck_id':'deck','card_id':'trader'}]
    connection=Mock()
    connection.cursor.return_value=nullcontext(cursor)
    observer=object()
    monkeypatch.setenv('ALPACA_PAPER_ORDER_PROJECT_ID','project')
    monkeypatch.setattr(adaptive_trade_forecasts,'connect_postgres',lambda: nullcontext(connection))
    monkeypatch.setattr(trading_paper_orders,'_observer',lambda: observer)
    read=Mock()
    monkeypatch.setattr(trading_paper_orders,'read_portfolio_order',read)
    adaptive_trade_forecasts.observe_open_trade_forecasts('other-project')
    read.assert_not_called()
    adaptive_trade_forecasts.observe_open_trade_forecasts('project')
    read.assert_called_once_with('project','deck','trader',observer=observer,execution_id='position',advance_forecasts=True)


def test_invalidated_and_unqualified_models_cannot_be_enabled(monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import Mock
    import pytest
    from app.python_models import adaptive_trade_forecasts, trading_evidence
    from app.python_models.trading_contract import TradingBoundaryError

    cursor=Mock()
    connection=Mock()
    connection.cursor.return_value=nullcontext(cursor)
    connection.transaction.side_effect=nullcontext
    monkeypatch.setattr(adaptive_trade_forecasts,'connect_postgres',lambda: nullcontext(connection))
    monkeypatch.setattr(trading_evidence,'require_evidence_card',lambda *_: {'runtime_profile':'trading'})
    booked=dict(status='running',selection=dict(strategy='frogtrader',side='buy',qualificationRunId='q',
        forecastConfigurations=[dict(component='mlp.return',configurationId='passing',timeframe='1Day',horizon=5,
            qualifiedUses=[dict(use='return',status='PASS')])]),lifecycle_events=[])
    monkeypatch.setattr(adaptive_trade_forecasts,'_booked',lambda *_,**__: booked)
    append=Mock()
    monkeypatch.setattr(adaptive_trade_forecasts,'_append',append)
    def set_model(identity,enabled):
        return adaptive_trade_forecasts.set_trade_forecast_preference('project','deck','trader','test',
            configuration_id=identity,enabled=enabled)
    with pytest.raises(TradingBoundaryError,match='not_eligible'):
        set_model('unqualified',True)
    disabled=set_model('passing',False)
    assert disabled['disabledConfigurations']==['passing']
    booked['lifecycle_events']=[disabled,{'kind':'forecast_validation','qualificationRunId':'q',
        'receipt':{'configurationId':'passing','outcomes':[{'status':'FAIL'}]}}]
    with pytest.raises(TradingBoundaryError,match='not_eligible'):
        set_model('passing',True)
    assert append.call_count==1
