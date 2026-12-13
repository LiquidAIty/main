"""Small, labeled market fixtures for chronological qualification and trade-episode accounting."""
# Entity: Trading
# Relationship: Exercises opening conviction, native reversal models, rolling calibration and the cost and time accounting used in ticker strategy qualification.

from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas_market_calendars as calendars
import pytest

from app.python_models import scalp_conviction as signals
from app.python_models.trading_forward_scenarios import episode_statistics


def sessions():
    schedule = calendars.get_calendar('NYSE').schedule('2026-03-02','2026-07-01')
    return [stamp.to_pydatetime() for stamp in schedule['market_open'][:66]]


def bars_from(opening, offset=0):
    bars=[]
    for i in range(12):
        start = opening + timedelta(minutes=5*i)
        price = 100 + .18*i + (.45 if (i+offset)%4<2 else -.45)
        bars.append(dict(timestamp=start.isoformat(),availableAfter=(start+timedelta(minutes=5)).isoformat(),
            open=price-.04, high=price+.3, low=price-.2, close=price, volume=100+i*3))
    return bars


def opening_packet():
    start = sessions()[-1]
    bars = bars_from(start)
    at = start + timedelta(minutes=30)
    votes = {name:1 for family in signals.OPENING_FAMILIES.values() for name in family}
    native = {model:1 for model in signals.DIRECTIONS}
    future = (at+timedelta(minutes=5)).isoformat()
    return dict(start=start.timestamp(), at=at.timestamp(), bars=bars[:6], votes=votes,
        weights={name:.8 for name in votes}, count=3., predicted_close=110., daily_cutoff=start.isoformat(),
        directional=[dict(timestamp=at.isoformat(),target=future,signals=native)],
        opening_kronos=dict(cutoff=start.isoformat(),contextEnd=start.isoformat(),forecasts=bars),
        envelopes=[dict(cutoff=at.isoformat(),side=side,targets=[future],pricePath=[price])
                   for side,price in ((1,104.),(-1,99.))],
        statistics=dict(trendDirection=1,macdDirection=1,directionalVolume=450.))


def test_six_actual_discovery_candles_four_directional_targets_and_two_chronos_bounds():
    packet = opening_packet()
    qualified = signals.opening_conviction(**packet)
    assert qualified['qualified'] and qualified['primarySide'] == 1 and qualified['kronosOpeningBars'] == 12
    assert set(qualified['directionalVotes']) == set(signals.DIRECTIONS)
    assert len(qualified['votes']) == 14 and len(qualified['familyEvidence']) < 14
    assert not signals.opening_conviction(**{**packet,'envelopes':packet['envelopes'][:1]})['qualified']
    assert not signals.opening_conviction(**{**packet,'daily_cutoff':packet['at']+1})['qualified']
    wrong_clock = [packet['bars'][0], *packet['bars'][2:], packet['bars'][-1]]
    assert len(wrong_clock) == 6
    assert not signals.opening_conviction(**{**packet,'bars':wrong_clock})['qualified']


def test_four_native_reversal_classifiers_use_only_64_finished_sessions():
    clock = sessions()
    history = [(bars_from(day, i), {}) for i,day in enumerate(clock[:64])]
    now = int(clock[64].timestamp())
    target = bars_from(clock[64])
    scored = signals.reversal_readings(history, target, {}, start=now)
    assert len(scored) == 6
    assert all(set(row) == set(signals.REVERSALS) and all(0 <= p <= 1 for p in row.values()) for row in scored.values())
    assert not signals.reversal_readings(history[1:], target, {}, start=now)
    assert not signals.reversal_readings([*history[:-1],(bars_from(clock[65]),{})],target,{},start=now)


def test_mechanisms_complement_each_other_and_report_missing_model_inputs():
    bars = [dict(open=100.,high=100.20,low=99.90,close=100.10,volume=100) for _ in range(4)]
    bars.extend([dict(open=100.40,high=100.70,low=100.30,close=100.60,volume=100),
                 dict(open=100.55,high=100.65,low=99.97,close=100.10,volume=100)])
    signal = signals.pullback_evidence(bars, {'momentumDirection':-1}, {})
    assert signal['qualified'] and signal['mechanisms']['Stocks in Play / CountTrader 5m ORB']
    assert any(not available for available in signal['mechanisms'].values())
    assert signal['reversalConsensus'] is None and set(signal['reversalUnavailable']) == set(signals.REVERSALS)


def test_calibration_uses_prior_window_bin_then_boost_and_keeps_zero_weight_sources():
    dates = [stamp.date().isoformat() for stamp in sessions()]
    positive = ('direction','HMM',1,6,5,5)
    negative = ('direction','MLP',1,6,5,5)
    requested = {day:{positive,negative} for day in dates}
    outcomes = {day:{positive:(4,5),negative:(1,5)} for day in dates}
    context = {day:(0,1,0) for day in dates}
    final = dates[-1]
    def result(edge):
        return signals.calibrate(dates,outcomes,requested,context,'boost64',False,period=(final,final),edge=edge)[final]
    accuracy = result(False)
    edge = result(True)
    assert edge == pytest.approx({key:max(0,2*value-1) for key,value in accuracy.items()})
    assert edge[positive] > 0 and edge[negative] == 0
    outcomes[dates[0]] = {positive:(0,20),negative:(20,20)}
    outcomes[final] = {positive:(0,20),negative:(20,20)}
    assert result(True) == pytest.approx(edge)


def test_episode_objective_groups_adds_and_partial_exits_charges_costs_and_keeps_ordinary_net():
    times = ['14:30','14:40','14:50','15:00','15:10','15:20']
    sides = ['buy','buy','sell','sell','buy','sell']
    quantities = [10,10,5,15,5,5]
    prices = [100,110,115,115,100,96]
    fills=[dict(timestamp=f'2026-03-03T{at}:00+00:00',side=side,quantity=q,price=p,tradeCost=1.)
           for at,side,q,p in zip(times,sides,quantities,prices,strict=True)]
    result = dict(fills=fills,start='2026-03-03',endExclusive='2026-03-04',initialCapital=10_000.,
                  endingPortfolioValue=10_174.,costs={'feePerExecution':1.,'marketImpact':'unavailable'})
    metrics = episode_statistics(result,[])
    occupied = (1000+2100+1575+500)*600/86_400
    assert metrics['completedTrades'] == 2 and metrics['openQuantity'] == 0
    assert [r['net'] for r in metrics['episodes']] == pytest.approx([196.,-22.])
    assert metrics['investedDollarDays'] == pytest.approx(occupied)
    assert metrics['lossAdjustedEfficiency'] == pytest.approx((196.-2*22.)/occupied)
    assert metrics['netProfit'] == metrics['netRealized'] == 174.
    assert metrics['spreadMeasured'] is False
    fills[-1]['tradeCost'] = None
    assert episode_statistics(result,[])['lossAdjustedEfficiency'] is None


def test_exchange_sessions_limit_discovery_and_hourly_harvest_with_earlier_close(monkeypatch):
    from app.python_models import ticker_forecast_pipeline as forecast, trading_ticker_lifecycle as lifecycle

    ny=ZoneInfo('America/New_York')
    def at(day,hour,minute):
        return datetime(2026,11,day,hour,minute,tzinfo=ny)
    assert (forecast.KRONOS,'5Min',12,'2026-11-23') in forecast._slots(at(23,9,29))
    assert all((model,'5Min',1,'2026-11-23/6') in forecast._slots(at(23,10,0)) for model in forecast.DIRECTIONS)
    for i in range(6):
        clock=at(23,10,30)+timedelta(minutes=30*i)
        slots=forecast._slots(clock)
        assert (forecast.KRONOS,'30Min',6,'2026-11-23') in slots
        assert all((model,'30Min',1,'2026-11-23/'+str(i+2)) in slots for model in forecast.DIRECTIONS)
    assert (forecast.KRONOS,'1Hour',5,'2026-11-23') in forecast._slots(at(23,10,30))
    # The NYSE was closed on Thanksgiving; its Friday regular session closed at 13:00 Eastern.
    assert all(frame=='1Day' for _,frame,_,_ in forecast._slots(at(26,10,30)))
    assert all(frame=='1Day' for _,frame,_,_ in forecast._slots(at(27,13,1)))
    for day,hour,minute,strategy,wanted in ((23,13,29,'count_intraday',False),(23,13,30,'count_intraday',True),
            (23,14,29,'harvest_runner',False),(23,14,30,'harvest_runner',True),(27,12,59,'count_intraday',True)):
        now=at(day,hour,minute)
        api=SimpleNamespace(get_clock=lambda:SimpleNamespace(is_open=True,next_close=at(day,13 if day==27 else 16,0)))
        monkeypatch.setattr(lifecycle,'_now',lambda:now)
        assignment=dict(sleeve='intraday',session=now.date().isoformat(),strategy=strategy,exitPlan={})
        assert lifecycle._deadline(assignment,api) is wanted
