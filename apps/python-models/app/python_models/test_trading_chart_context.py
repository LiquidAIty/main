"""Deterministic profile/reference-period contracts; not provider parity claims."""
# Entity: Trading
# Relationship: Tests causal measured liquidity zones, the structural control, price allocation and observed ATR across chart and bot decisions.

from dataclasses import replace
import pytest
from app.python_models import trading_chart_context as context
from app.python_models import trading_forecast as forecast
from app.python_models.alpaca_market_data import HistoricalBars, MarketBar


def bar(timestamp="2026-11-13T14:30:00Z", **changes):
    return dict(timestamp=timestamp, open=10., high=11., low=9., close=10.5, volume=100., **{}) | changes


def test_chart_liquidity_combines_regions_and_uses_completed_reference_bars(monkeypatch):
    monkeypatch.setenv("QUANT_LIQUIDITY_APPROACH_PERCENT", "25")
    monkeypatch.setenv("QUANT_LIQUIDITY_APPROACH_SPLIT", ".50")
    current = dict(low=90., high=110., timeframe="1Day",
                   timestamp="2026-11-13T14:30:00Z", availableAfter="2026-11-13T14:40:00Z")
    rows = [
        bar("2026-11-12T14:30:00Z", availableAfter="2026-11-12T14:35:00Z",
            low=111., high=112., open=111., close=112., volume=10000.),
        bar("2026-11-13T14:30:00Z", availableAfter="2026-11-13T14:35:00Z",
            low=111., high=112., open=112., close=111., volume=100.),
        bar("2026-11-13T14:35:00Z", availableAfter="2026-11-13T14:40:00Z",
            low=89., high=90., open=89., close=90., volume=200.),
    ]
    zones = context._current_chart_zones(rows, current, 4.)
    assert [(zone["id"], zone["low"], zone["high"]) for zone in zones] == [
        ("lower-liquidity", 89., 91.), ("upper-liquidity", 109., 112.)]
    assert (zones[0]["upVolume"], zones[0]["downVolume"], zones[0]["occupiedIntervals"]) == (200., 0., 1)
    assert (zones[1]["upVolume"], zones[1]["downVolume"], zones[1]["occupiedIntervals"]) == (10000., 100., 2)
    assert all(zone["intensity"] > 0 for zone in zones)


def test_tick_rows_match_documented_rounding_example():
    result = context.volume_profile([bar(low=10., high=11., open=10., close=11.)], row_count=30)
    assert result["ticksPerRow"] == 3
    assert result["rowCount"] == 34
    assert result["bins"][-1]["high"] == 11.02
    assert all(row['high'] - row['low'] == pytest.approx(.03) for row in result['bins'])
    assert result["totalVolume"] == pytest.approx(100)


def test_directional_volume_conservation_and_no_origin_price_dependency():
    rows = [bar(open=9., close=11., low=8., high=12., volume=100.),
            bar(open=11., close=9., low=8., high=12., volume=300.),
            bar(open=10., close=10., low=10., high=10., volume=40.)]
    result = context.volume_profile(rows, row_count=4)
    assert [(r["volume"], r["upVolume"], r["downVolume"]) for r in result["bins"]] == [
        (100., 25., 75.), (100., 25., 75.), (140., 65., 75.), (100., 25., 75.)]
    assert result["totalVolume"] == 440.
    assert result['sourceTotalVolume'] == 440. and result['allocationDifference'] == 0.
    assert sum(row['estimatedDelta'] for row in result['bins']) == -160.
    assert all(r["volume"] == pytest.approx(r["upVolume"] + r["downVolume"]) for r in result["bins"])
    # Adjacent equal-volume rows: above POC wins a same-distance tie. Stop before exceeding 70%.
    assert result["levels"] == [{"label": "POC", "price": 10.5}, {"label": "VAH 70%", "price": 12.}, {"label": "VAL 70%", "price": 10.}]


def test_invalid_data_is_unavailable_not_repaired():
    assert context.volume_profile([bar(high=8.)])["status"] == "unavailable"
    assert context.volume_profile([bar(volume=0.)])["status"] == "unavailable"


def test_liquidity_intervals_conserve_volume_and_assign_shared_flat_endpoint_once():
    intervals = [
        dict(id='upper-outer',side='upper',low=115.,high=120.), dict(id='upper-middle',side='upper',low=109.,high=115.),
        dict(id='upper-inward-atr',side='upper',low=106.,high=109.), dict(id='lower-outer',side='lower',low=80.,high=85.),
        dict(id='lower-middle',side='lower',low=85.,high=91.), dict(id='lower-inward-atr',side='lower',low=91.,high=94.),
    ]
    rows = [bar(low=80.,high=120.,open=90.,close=110.,volume=400.),
            bar(low=85.,high=85.,open=85.,close=85.,volume=60.),
            bar(low=109.,high=115.,open=115.,close=109.,volume=60.)]
    result = context.measure_liquidity_intervals(rows, intervals)
    assert result['status'] == 'available'
    assert result['sourceVolume'] == pytest.approx(520.)
    assert result['allocatedEdgeVolume'] == pytest.approx(400.)
    assert result['excludedVolume'] == pytest.approx(120.)
    assert result['allocationDifference'] == pytest.approx(0.)
    candles = {row['id']:row for row in result['candles']}
    assert candles['lower-outer']['volume'] == pytest.approx(50.)
    assert candles['lower-middle']['volume'] == pytest.approx(120.)
    assert candles['lower-middle']['occupiedIntervals'] == 2
    assert candles['lower-middle']['price'] == pytest.approx(86.5)
    assert candles['upper-middle']['upVolume'] == pytest.approx(60.)
    assert candles['upper-middle']['downVolume'] == pytest.approx(60.)
    assert candles['upper-middle']['intensity'] == pytest.approx(10.)
    assert result['upperVolume'] + result['lowerVolume'] + result['middleVolume'] + result['outsideVolume'] == pytest.approx(result['sourceVolume'])
    assert all(row['volume'] == pytest.approx(row['upVolume'] + row['downVolume']) for row in result['candles'])
    assert all(row['low'] <= row['price'] <= row['high'] for row in result['candles'])


def test_opening_ranges_wait_for_completed_five_minute_bars():
    from app.python_models.opening_range_context import opening_range_context

    rows = [bar(f'2026-12-10T14:{minute:02d}:00Z', availableAfter=f'2026-12-10T14:{minute+5:02d}:00Z')
            for minute in (30, 35, 40, 45, 50)]
    result = opening_range_context(rows, '2026-12-10T14:45:00Z')
    assert [r['minutes'] for r in result['ranges']] == [5, 15]
    assert result['premarketHigh'] is None
    assert 'drive' not in result


def test_opening_drive_uses_the_completed_native_pair_and_same_slot_volume():
    from app.python_models.opening_range_context import opening_range_context

    prior = [bar(f'2026-12-{date:02d}T14:{minute}:00Z', availableAfter=f'2026-12-{date:02d}T14:{minute+1}:00Z',
                 volume=100. + date * 10) for date in (2, 3, 4, 7, 8) for minute in (30, 31)]
    current = [bar('2026-12-09T14:30:00Z', availableAfter='2026-12-09T14:31:00Z',
                   open=110., low=109., high=111., close=111., volume=500.),
               bar('2026-12-09T14:31:00Z', availableAfter='2026-12-09T14:32:00Z',
                   open=111., low=111., high=114., close=114., volume=500.)]
    premarket = [bar('2026-12-09T14:25:00Z', availableAfter='2026-12-09T14:30:00Z',
                     open=110., low=110., high=112., close=111.)]
    finished = opening_range_context(premarket, '2026-12-09T14:32:00Z', minute_rows=prior + current,
                                     previous_day={'high': 109., 'close': 108.})
    assert finished['drive']['close'] == 114.
    assert finished['drive']['invalidationLow'] == 109.
    assert finished['drive']['relativeVolumeZ'] > 3.
    missing = opening_range_context(premarket, '2026-12-09T14:32:00Z', minute_rows=prior + current[:1],
                                    previous_day={'high': 109., 'close': 108.})
    assert missing['drive'] is None


def test_observed_momentum_uses_two_price_averages_and_bollinger_warmup():
    from app.python_models.observed_trend import observed_trend_series

    rows = [bar(f'row-{i}', availableAfter=f'end-{i}', close=100. + i) for i in range(21)]
    result = observed_trend_series(rows, '1Day')
    assert len(result['bollinger']) == 2
    assert result['bollinger'][-1]['center'] == 110.5
    assert result['bollinger'][-1]['upper'] > 110.5 > result['bollinger'][-1]['lower']
    assert result['momentum'] == [{'timestamp': 'row-20', 'fast': 116., 'slow': 110.}]


def test_real_liquidity_context_uses_eight_thirty_thirty_structure_and_inward_atr(monkeypatch):
    import pandas as pd
    def rows(count,frame,high,low):
        start=pd.Timestamp('2026-01-01',tz='UTC')
        return [bar((start+pd.Timedelta(days=i)).isoformat(),availableAfter=(start+pd.Timedelta(days=i,hours=1)).isoformat(),
                    high=high,low=low,open=(high+low)/2,close=(high+low)/2) for i in range(count)]
    current,higher,lower=rows(30,'1Day',115.,85.),rows(8,'1Week',120.,80.),rows(30,'1Hour',109.,91.)
    cutoff=current[-1]['availableAfter']; calls=[]
    def history(frame,at):
        calls.append((frame,at)); return {'history':lower if frame=='1Hour' else higher}
    monkeypatch.setattr(context,'supertrend',lambda *_a,**_k:{'status':'available','points':[{'atr':3.}]})
    prices=[117.5,112.,107.5,82.5,88.,92.5]
    monkeypatch.setattr(context,'_read_liquidity_source',lambda *_a,**_k:{'status':'available',
        'rows':[bar(f'2026-02-01T{i:02d}:00:00Z',low=price,high=price,open=price,close=price,volume=10.) for i,price in enumerate(prices)],
        'source':{'timeframe':'5Min','barCount':6}})
    result=context.read_liquidity_candles(current,higher,'SPY','1Day','iex',history,cutoff)
    assert calls==[('1Hour',cutoff)]
    assert result['status']=='available' and result['atr']==3.
    assert (result['upperAtrCap'],result['lowerAtrCap'])==(106.,94.)
    assert [(row['low'],row['high']) for row in result['candles']]==[
        (115.,120.),(109.,115.),(106.,109.),(80.,85.),(85.,91.),(91.,94.)]
    assert result['current']['barsUsed']==30 and result['higher']['barsUsed']==8 and result['lower']['barsUsed']==30


def test_liquidity_context_rejects_non_nested_structure_without_source_read(monkeypatch):
    import pandas as pd
    def rows(count,high,low):
        start=pd.Timestamp('2026-01-01',tz='UTC')
        return [bar((start+pd.Timedelta(hours=i)).isoformat(),availableAfter=(start+pd.Timedelta(hours=i+1)).isoformat(),
                    high=high,low=low,open=(high+low)/2,close=(high+low)/2) for i in range(count)]
    current,higher,lower=rows(30,115.,85.),rows(8,120.,80.),rows(30,116.,91.)
    monkeypatch.setattr(context,'supertrend',lambda *_a,**_k:{'status':'available','points':[{'atr':3.}]})
    monkeypatch.setattr(context,'_read_liquidity_source',lambda *_a,**_k:pytest.fail('non-nested structure must not fetch five-minute data'))
    result=context.read_liquidity_candles(current,higher,'SPY','1Day','iex',lambda *_:{'history':lower},current[-1]['availableAfter'])
    assert result['status']=='unavailable' and result['candles']==[]
    assert 'non-nested' in result['reason']


def test_shared_market_memory_uses_completed_structure_and_reports_concentration_without_moving_harvest(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal
    from app.python_models.count_harvest import harvest_decision

    end = datetime(2026,10,9,20,tzinfo=timezone.utc)
    def bars(n, step, low, high):
        result=[]
        for i in range(n):
            close=end-step*(n-i-1)
            result.append(bar((close-step).isoformat(),availableAfter=close.isoformat(),
                              low=low,high=high,open=99.,close=101.))
        return result
    daily=bars(40,timedelta(days=1),90.,110.)
    daily[-1].update(low=96.,high=104.)
    weeks=bars(8,timedelta(weeks=1),85.,115.)
    hours=bars(30,timedelta(hours=1),95.,105.)
    tape=bars(6,timedelta(minutes=5),95.,105.)
    for candle,price in zip(tape,(86.,92.,96.,104.,108.,114.)):
        candle.update(open=price,high=price,low=price,close=price,volume=1000. if price==114 else 10.)
    monkeypatch.setenv('QUANT_LIQUIDITY_APPROACH_PERCENT','89')
    monkeypatch.setenv('QUANT_LIQUIDITY_APPROACH_SPLIT','.85')
    def read():return context.market_memory(daily,weeks,hours,tape,end.isoformat(),structural_control=True)
    memory=read()
    assert memory['status']=='available'
    assert len(memory['regions'])==6
    assert memory['concentration']['upper']['strongest']==['breakout']
    assert memory['concentration']['upper']['outsideLiquidity']
    assert sum(r['volume'] for r in memory['regions'])==1050
    assert memory['zones']['upper']['breakoutBeyond']==110.
    assert memory['zones']['lower']['breakoutBeyond']==90.
    assert sum(p['volume'] for p in memory['priceProfile'])==40
    for r in memory['regions']:
        assert r['directionalDelta']==r['upVolume']-r['downVolume']
        assert r['normalizedDirectionalPressure']==pytest.approx(r['directionalDelta']/r['volume'])
        assert r['volumePerDollar']==pytest.approx(r['volume']/(r['high']-r['low']))
    assert not memory['pressureExecution']
    for side,edge in [(1,105.),(-1,95.)]:
        boundary=edge-side*memory['atr']*.25
        assert not harvest_decision(memory,side,boundary-side*.01,101 if side>0 else 99,Decimal(1),Decimal(100),Decimal(0))['triggered']
        triggered=harvest_decision(memory,side,boundary,101 if side>0 else 99,Decimal(1),Decimal(100),Decimal(0))
        assert triggered['boundary']==boundary and triggered['reasons']==['structural-harvest']
        assert not harvest_decision(memory,side,boundary,100,Decimal(1),Decimal(100),Decimal(0))['triggered']
    hours.append(bar(end.isoformat(),availableAfter=(end+timedelta(hours=1)).isoformat(),
                     high=107.,low=94.,open=99.,close=101.))
    assert read()==memory
    changed=context.market_memory(daily,weeks,hours,tape,hours[-1]['availableAfter'],structural_control=True)
    assert changed['innerHigh']==107 and changed['innerLow']==94
    assert changed['harvestDepth']==memory['harvestDepth']
    assert memory['innerHigh']==105 and memory['innerLow']==95
    daily[-1].update(low=95.,high=105.)
    assert read()['harvestDepth']>memory['harvestDepth']
    daily[-1].update(low=97.,high=103.)
    assert read()['harvestDepth']<memory['harvestDepth']
    weeks.clear()
    missing=read()
    assert missing['status']=='unavailable' and missing['regions']==[]


def test_peak_uses_unsmoothed_full_bins_and_ignores_partial_edges_and_secondary_metrics():
    volumes=[5,7,9,22,36,23,10,4]
    rows=[dict(id='upper-liquidity',low=i,high=i+1,volume=v,occupiedIntervals=999-i,intensity=i)
          for i,v in enumerate(volumes)]
    rows.append(dict(id='upper-liquidity',low=8,high=8.01,volume=1000))
    peak=context._density_peak(rows,'upper',0,8.01,1.)
    assert peak['peakPrice']==4.5 and peak['liquidity']==[3,6]
    assert peak['excludedPartialBins']==1
    assert context._density_peak([dict(r,volume=2) for r in rows],'upper',0,8.01,1.)['status']=='unavailable'
    assert context._density_peak(rows[4:],'upper',4,8.01,1.)['reason']=='missing-measured-shoulder'
    assert context._density_peak([],'upper',0,8.01,None)['status']=='unavailable'


def test_pressure_identity_minimum_visits_and_same_edge_changes():
    from datetime import datetime,timedelta,timezone
    start=datetime(2026,1,7,15,tzinfo=timezone.utc)
    bars=[]
    for i,v in enumerate([100,20,90,50,60,10,80,40,150,100,90,50,70,40]):
        t=start+timedelta(minutes=i*5)
        bars.append(bar(t.isoformat(),availableAfter=(t+timedelta(minutes=5)).isoformat(),
                        open=101. if i%2 else 100.,close=100. if i%2 else 101.,
                        low=100.,high=101.,volume=v))
    def read(rows):
        return context.measure_liquidity_intervals(rows,[dict(id='upper-liquidity',low=100.,high=101.,side='upper')],
                                                   include_visits=True,directional_changes=True)
    result=read(bars)
    assert sum(x['volume'] for x in result['priceProfile'])==pytest.approx(sum(x['volume'] for x in bars))
    for row in [*result['candles'],*result['priceProfile']]:
        v,o,i=(row[key] for key in ['volumeDelta','occupancyDelta','intensityDelta'])
        assert v==pytest.approx((o+i)/(1+o*i)) and -1<=v<=1
        for key in ('up','down'):
            assert row[key+'Volume']==pytest.approx(row[key+'OccupiedIntervals']*row[key+'Intensity']*(row['high']-row['low']))
        assert len(row['pressureTrend'])==7
        assert row['pressureTrend'][-1]['through']==bars[-1]['availableAfter']
    prev=read(bars[:-1])['candles'][0]
    for key in ['volumeDelta','occupancyDelta','intensityDelta','volumeDifference','occupancyDifference','intensityDifference']:
        assert result['candles'][0][key+'Change']==pytest.approx(result['candles'][0][key]-prev[key])
    for row in [*result['candles'],*result['priceProfile']]:
        assert row['volume']==row['upVolume']+row['downVolume']
        assert row['volumeDifference']==row['upVolume']-row['downVolume']
        assert row['occupancyDifference']==row['upOccupiedIntervals']-row['downOccupiedIntervals']
        assert row['intensityDifference']==row['upIntensity']-row['downIntensity']
        assert row['intensity']==pytest.approx(row['volume']/row['occupiedIntervals']/(row['high']-row['low']))
    assert read(bars[:1])['candles'][0]['intensityDifference'] is None
    assert read(bars[:1])['candles'][0]['volumeDifferenceChange'] is None
    assert read(bars[:5])['candles'][0]['intensityDelta'] is None
    assert read(bars[:1])['candles'][0]['downIntensity'] is None
    assert context._directional(0,0,0,0,1)['occupancyDelta'] is None
    assert context._directional(0,0,3,3,1)['volumeDelta'] is None
    assert context._directional(0,0,3,3,1)['intensityDelta'] is None


def test_spy_market_memory_from_completed_bars_matches_chart_count_and_harvest(monkeypatch):
    from pathlib import Path
    import json
    from app.python_models.quant_backtests import _saved_liquidity
    from app.python_models.trade_count import timestamp
    from app.python_models.count_harvest import structural_harvest
    root=Path(__file__).resolve().parents[4]/'outputs/forecast-workbench/confidence-trader-annual-2025-12-01-to-2026-11-30'
    monkeypatch.syspath_prepend(str(root/'liquidity-aware-count'))
    from counttrader_replay import market_reader
    scope=json.loads((root/'scope.json').read_text())
    daily=json.loads((root/'market/SPY-daily.json').read_text())['rows']
    read=market_reader('SPY',scope['scoredSessions'])
    cut=timestamp('2026-11-27T18:00:00Z')
    chart=_saved_liquidity(root,'SPY',scope['feed'],[b for b in daily if timestamp(b['availableAfter'])<=cut],cut)['marketMemory']
    bot=read(cut)
    for key in ('zones','regions','priceProfile','discovery','atr','memoryWindows','pressureExecution'):
        assert bot[key]==chart[key]
    assert not bot['pressureExecution'] and bot['measurementBars']==3006
    assert timestamp(bot['firstObservation'])==timestamp('2026-10-05T13:30:00Z')
    assert timestamp(bot['lastObservation'])==cut
    assert bot['harvestDepth']==pytest.approx(.25*bot['atr'])
    for side,name,edges,entry,peak in [(1,'upper',[766.65,772.35],762.4723,769.025),
                                       (-1,'lower',[715.35,718.20],722.3777,716.775)]:
        z=bot['zones'][name]
        assert z['liquidity']==pytest.approx(edges)
        assert z['peakPrice']==pytest.approx(peak)
        assert z['harvestEntry']==pytest.approx(entry,abs=.0001)
        assert z['breakoutBeyond']==pytest.approx(edges[1 if side>0 else 0])
        assert timestamp(z['memoryStart'])==timestamp('2026-10-02T04:00:00Z') and timestamp(z['memoryEnd'])==cut
        assert not structural_harvest(bot,side,z['harvestEntry']-side*.0001,True)['triggered']
        decision=structural_harvest(bot,side,z['harvestEntry'],True)
        assert decision['triggered'] and decision['boundary']==chart['zones'][name]['harvestEntry']
        assert not structural_harvest(bot,side,z['harvestEntry'],False)['triggered']
    earlier=read(timestamp('2026-11-23T21:00:00Z'))
    assert earlier['zones']['upper']!=bot['zones']['upper']
    assert 'lower' not in earlier['zones']
    assert earlier['discovery']['lower']['status']=='unavailable'
    assert earlier['zones']['upper']['memoryStart']!=bot['zones']['upper']['memoryStart']


@pytest.mark.parametrize('side',[1,-1])
def test_harvest_contact_survives_new_boundary_only_to_next_assessment(side):
    from types import SimpleNamespace
    from datetime import datetime, timedelta, timezone
    from app.python_models.counttrader import CountTrader
    trader=SimpleNamespace(pending_harvest=None,receipt={})
    now=datetime(2026,11,27,16,tzinfo=timezone.utc)
    name='upper' if side>0 else 'lower'
    def read(offset,level,assess,profitable=True):
        at=now+timedelta(minutes=offset)
        memory=dict(status='available',cutoff=at.isoformat(),zones={name:dict(harvestEntry=level)},
                    regions=[dict(id=name+'-harvest',side=name,harvestEntryBoundary=level)])
        return CountTrader.harvest_contact(trader,at,dict(marketMemory=memory),side,100.,profitable,assess=assess)
    assert not read(0,100.,False)
    assert read(5,100.+side,True)
    assert not read(10,100.+side,True)
    contact,=trader.receipt['harvestContacts']
    assert contact['decision']['boundary']==100. and contact['time']==now.isoformat()
    assert not read(15,100.,False)
    assert not read(20,100.+side,True,False)


def test_replay_harvest_pressure_is_position_relative_and_requires_visits():
    from app.python_models.quant_study_policy import liquidity_pressure

    zone = dict(low=98., high=99., upVolume=100., downVolume=200., occupiedIntervals=5)
    assert liquidity_pressure(zone, 1, 5) == 20.
    assert liquidity_pressure(zone, -1, 5) == -20.
    assert liquidity_pressure({**zone, 'occupiedIntervals': 1}, 1, 5) is None
    assert liquidity_pressure({**zone, 'high': 98.}, 1, 5) is None
    assert liquidity_pressure(None, 1, 5) is None


def test_replay_harvest_uses_frozen_contact_pressure_and_independent_exits():
    from app.python_models.quant_study_policy import LiquidityHarvestStudy, liquidity_harvest_decision

    zone = dict(low=98., high=99., upVolume=100., downVolume=200., occupiedIntervals=5)
    gated = LiquidityHarvestStudy('harvest', True, minimum_history=3)
    fallback = LiquidityHarvestStudy('early', True, 'harvest', minimum_history=3)
    zones = {'early': (None, 97., ()), 'harvest': (zone, 98., (80., 100., 120.))}
    decide = lambda settings, extreme, profitable=True, **signals: liquidity_harvest_decision(
        settings, zones, 1, extreme, profitable, **signals)
    qualified = decide(gated, 98.)
    assert qualified['reasons'] == ['opposing-liquidity-pressure']
    assert qualified['normalizedPressure'] == .2
    assert not decide(gated, 97.99)['triggered']
    assert not decide(fallback, 97.5)['triggered']
    assert decide(fallback, 98.)['reasons'] == ['structural-harvest']
    assert not decide(gated, 98., False)['triggered']
    assert decide(gated, 95., False, count_exit=True)['reasons'] == ['immediate-count-exit']
    assert decide(gated, 95., False, critical=['risk'])['reasons'] == ['risk']


@pytest.mark.parametrize("chart_frame,source_frame", [
    ("5Min", "1Min"), ("15Min", "5Min"), ("1Hour", "15Min"),
    ("1Day", "1Hour"), ("1Week", "1Day"), ("1Month", "1Week"),
])
def test_profile_uses_fixed_lower_source_and_rejects_partial_provider_results(monkeypatch, chart_frame, source_frame):
    history = [bar("2026-11-09T05:00:00Z", availableAfter="2026-11-14T01:00:00Z")]
    stamp = "2026-11-09T05:00:00Z" if source_frame in {"1Day", "1Week"} else "2026-11-13T14:30:00Z"
    page = HistoricalBars(provider="alpaca", feed="iex", symbol="RDW", timeframe=source_frame, status="available",
                          fetchedAt="2026-11-14T12:00:00Z", bars=[MarketBar(**bar(stamp))])
    calls = []
    def read(instrument, timeframe, **kwargs):
        calls.append((instrument.symbol, timeframe, kwargs))
        return page
    monkeypatch.setattr(context, "get_historical_bars", read)
    result = context.read_volume_profile(history, "RDW", chart_frame, "iex")
    assert result["source"]["timeframe"] == source_frame
    assert result["source"]["barCount"] == 1
    assert calls[0][0:2] == ("RDW", source_frame)
    assert calls[0][2]["start"] == "2026-11-09T05:00:00+00:00"
    monkeypatch.setattr(context, "get_historical_bars", lambda *a, **k: replace(page, diagnostics="malformed"))
    assert context.read_volume_profile(history, "RDW", chart_frame, "iex")["status"] == "unavailable"


def test_profile_never_substitutes_a_coarser_resolution_when_its_window_is_too_large(monkeypatch):
    import pandas as pd
    start = forecast._timestamp("2024-01-01T00:00:00Z")
    history = [bar(start.isoformat(), availableAfter="2026-11-13T21:00:00Z")]
    calls = []
    def read(instrument, timeframe, **kwargs):
        calls.append(timeframe)
        cursor = forecast._timestamp(kwargs["start"])
        rows = [MarketBar(**bar((cursor + pd.Timedelta(hours=i)).isoformat())) for i in range(1000)]
        return HistoricalBars(provider="alpaca", feed="iex", symbol="RDW", timeframe=timeframe, status="available",
                              fetchedAt="2026-11-14T12:00:00Z", bars=rows, truncated=True)
    monkeypatch.setattr(context, "get_historical_bars", read)
    result = context.read_volume_profile(history, "RDW", "1Day", "iex")
    assert calls == ["1Hour"] * 10
    assert result["status"] == "unavailable"
    assert result["source"]["timeframe"] == "1Hour"
    assert "no substitute" in result["reason"]


def test_one_minute_profile_reports_missing_second_data_without_fallback(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("No supported finer source exists; do not fetch a substitute")
    monkeypatch.setattr(context, "get_historical_bars", unexpected)
    result = context.read_volume_profile([bar(availableAfter="2026-11-13T14:31:00Z")], "RDW", "1Min", "iex")
    assert result["status"] == "unavailable"
    assert "second-level" in result["reason"]


def test_monthly_profile_excludes_weekly_bars_crossing_either_window_boundary(monkeypatch):
    history = [bar("2026-09-01T04:00:00Z", availableAfter="2026-09-30T20:00:00-04:00")]
    rows = [MarketBar(**bar(f"2026-{day}T04:00:00Z")) for day in ["08-31", "09-07", "09-14", "09-21", "09-28"]]
    monkeypatch.setattr(context, "get_historical_bars", lambda *a, **k: HistoricalBars(provider="alpaca", feed="iex", symbol="RDW",
        timeframe="1Week", status="available", fetchedAt="2026-11-14T12:00:00Z", bars=rows))
    result = context.read_volume_profile(history, "RDW", "1Month", "iex")
    assert result["status"] == "available"
    assert result["source"]["barCount"] == 3
    assert result["source"]["excludedBoundaryBars"] == 2
    assert result["source"]["firstTimestamp"] == "2026-09-07T04:00:00Z"
    assert forecast._timestamp(result["source"]["lastAvailableAfter"]) == forecast._timestamp("2026-09-26T00:00:00Z")
    assert result["totalVolume"] == pytest.approx(300.)


@pytest.mark.parametrize("interval,last,next_label", [
    ("1Day", "2026-11-13T05:00:00Z", "2026-11-16T05:00:00Z"),
    ("1Week", "2026-11-09T05:00:00Z", "2026-11-16T05:00:00Z"),
    ("1Month", "2026-10-01T04:00:00Z", "2026-11-01T04:00:00Z"),
])
def test_future_calendar_periods_and_twenty_target_support(interval, last, next_label):
    result = forecast._future_timestamps(last, interval, 20)
    assert len(result) == 20
    assert result.iloc[0] == forecast._timestamp(next_label)
    assert result.is_monotonic_increasing


def test_month_and_week_close_at_last_scheduled_session_not_calendar_weekend():
    start, end = forecast._timestamp("2026-01-01T00:00:00Z"), forecast._timestamp("2026-02-01T00:00:00Z")
    windows = dict(forecast._bar_windows(start, end, "1Month"))
    assert windows[forecast._timestamp("2026-01-01T05:00:00Z")] == forecast._timestamp("2026-01-31T01:00:00Z")


def test_high_low_uses_observed_fields_and_the_higher_completed_period(monkeypatch):
    rows = [bar(availableAfter="2026-11-13T14:31:00Z", high=12., low=8.)]
    monkeypatch.setattr(context, "read_volume_profile", lambda *a: {"status": "unavailable"})
    received = []
    def higher(interval, cutoff):
        received.append((interval, cutoff))
        return {"history": [bar(high=14., low=7., availableAfter=cutoff)]}
    result = context.read_chart_context(rows, "RDW", "1Min", "iex", higher)
    assert received == [("5Min", "2026-11-13T14:31:00Z")]
    assert (result["current"]["high"], result["current"]["low"]) == (12., 8.)
    assert (result["higher"]["high"], result["higher"]["low"]) == (14., 7.)
    assert context.NEXT_TIMEFRAME["1Month"] == "3Month"


def test_backtest_context_disables_liquidity_source_reads(monkeypatch):
    import pandas as pd
    start=pd.Timestamp('2026-01-01',tz='UTC')
    rows=[bar((start+pd.Timedelta(days=i)).isoformat(),availableAfter=(start+pd.Timedelta(days=i,hours=21)).isoformat()) for i in range(30)]
    higher=[bar((start+pd.Timedelta(weeks=i)).isoformat(),availableAfter=(start+pd.Timedelta(weeks=i,days=5)).isoformat()) for i in range(8)]
    calls=[]
    def history(frame,cutoff):
        calls.append((frame,cutoff)); return {'history':higher}
    monkeypatch.setattr(context,'_read_liquidity_source',lambda *_a,**_k:pytest.fail('read_profile=False must not fetch five-minute data'))
    result=context.read_chart_context(rows,'SPY','1Day','iex',history,current_window=30,higher_window=8,
                                      profile_window=30,read_profile=False)
    assert calls==[('1Week',rows[-1]['availableAfter'])]
    assert result['liquidity']['status']=='unavailable' and result['liquidity']['candles']==[]


def test_supertrend_uses_wilder_atr_and_actual_prices_only():
    from app.python_models.trading_chart_context import supertrend
    rows = [{"timestamp": f"2026-11-{i+1:02d}T05:00:00Z", "availableAfter": f"2026-11-{i+1:02d}T21:00:00Z",
        "open": 100., "high": 102., "low": 98., "close": 100., "volume": 1000.} for i in range(10)]
    result = supertrend(rows)
    assert result["points"] == [{"timestamp": rows[-1]["timestamp"], "value": 112., "direction": "down", "atr": 4.}]
    rows.append({**rows[-1], "timestamp": "2026-11-11T05:00:00Z", "availableAfter": "2026-11-11T21:00:00Z",
                 "open": 100., "high": 121., "low": 100., "close": 120.})
    up = supertrend(rows)
    assert up["direction"] == "up"
    assert up["points"][-1]["atr"] == pytest.approx(5.7)
    assert up["points"][-1]["value"] == pytest.approx(93.4)
    assert up["points"][:-1] == result["points"]  # No future-data effect on prior indicator points.
    assert len(up["points"]) == len(rows) - 9
    assert supertrend(rows[:9])["status"] == "unavailable"


def test_projected_supertrend_continues_actual_atr_without_relabeling_forecasts_as_observed():
    from app.python_models.trading_chart_context import supertrend
    history = [{"timestamp": f"2026-11-{i+1:02d}T05:00:00Z", "availableAfter": f"2026-11-{i+1:02d}T21:00:00Z",
        "open": 100., "high": 102., "low": 98., "close": 100., "volume": 1000.} for i in range(10)]
    predicted = [{"timestamp": "2026-11-11T05:00:00Z", "open": 100., "high": 121., "low": 100., "close": 120., "volume": 1000.}]
    actual = supertrend(history)
    projected = supertrend(history, forecast_rows=predicted)
    assert projected["points"] == actual["points"]
    assert projected["direction"] == actual["direction"] == "down"
    assert projected["informationCutoff"] == history[-1]["availableAfter"]
    assert projected["projection"][0]["value"] == pytest.approx(93.4)
    assert projected["projection"][0]["atr"] == pytest.approx(5.7)
    assert projected["projection"][0]["direction"] == "up"
    invalid = supertrend(history, forecast_rows=[{**predicted[0], "high": 1.}])
    assert invalid["points"] == actual["points"] and invalid["projection"] == []
    assert invalid["projectionReason"]


def test_supertrend_matches_published_reference_recurrence_on_identical_ohlc():
    """Independent array reference for TradingView's published Supertrend equations; not TV engine execution."""
    import numpy as np
    import pandas as pd
    prices = [100. + 15*np.sin(i*.4) + .2*i for i in range(100)]
    rows = [dict(timestamp=(pd.Timestamp('2026-01-01',tz='UTC')+pd.Timedelta(days=i)).isoformat(),
        availableAfter=(pd.Timestamp('2026-01-01',tz='UTC')+pd.Timedelta(days=i,hours=21)).isoformat(),
        open=float(p),close=float(p),high=float(p+2),low=float(p-2),volume=100.) for i,p in enumerate(prices)]
    highs,lows,closes = [np.array([r[field] for r in rows]) for field in ('high','low','close')]
    tr = np.maximum(highs-lows, np.maximum(abs(highs-np.r_[closes[0],closes[:-1]]), abs(lows-np.r_[closes[0],closes[:-1]])))
    atr = np.full(len(rows), np.nan); atr[9] = np.mean(tr[:10])
    for i in range(10,len(rows)): atr[i] = atr[i-1] + (tr[i]-atr[i-1])/10
    upper,lower = (highs+lows)/2+3*atr, (highs+lows)/2-3*atr
    values = np.full(len(rows), np.nan); values[9] = upper[9]
    directions = ['down'] * len(rows)
    for i in range(10,len(rows)):
        if not (upper[i] < upper[i-1] or closes[i-1] > upper[i-1]): upper[i] = upper[i-1]
        if not (lower[i] > lower[i-1] or closes[i-1] < lower[i-1]): lower[i] = lower[i-1]
        if values[i-1] == upper[i-1]: directions[i] = 'up' if closes[i] > upper[i] else 'down'
        else: directions[i] = 'down' if closes[i] < lower[i] else 'up'
        values[i] = lower[i] if directions[i] == 'up' else upper[i]
    result = context.supertrend(rows[:80], forecast_rows=rows[80:])
    both = result['points'] + result['projection']
    assert [r['value'] for r in both] == pytest.approx(values[9:].tolist())
    assert [r['atr'] for r in both] == pytest.approx(atr[9:].tolist())
    assert [r['direction'] for r in both] == directions[9:]
    assert len(set(directions[9:])) == 2


@pytest.mark.parametrize('timeframe,day,hours,close', [
    ('2Hour','2026-10-30',[12,14,16,18],20), ('2Hour','2026-11-02',[14,16,18,20],22),
    ('4Hour','2026-10-30',[12,16],20), ('4Hour','2026-11-02',[12,16,20],22),
    ('4Hour','2026-11-27',[12,16],19),
])
def test_native_multi_hour_labels_follow_provider_utc_buckets_and_exchange_completion(timeframe,day,hours,close):
    windows=forecast._bar_windows(forecast._timestamp(day+'T12:00:00Z'),forecast._timestamp(day+'T23:59:59Z'),timeframe)
    assert [stamp.hour for stamp,_ in windows]==hours
    assert windows[-1][1].hour==close
    for stamp,finished in windows:
        assert stamp<finished
        assert (finished-stamp).total_seconds() <= (2 if timeframe=='2Hour' else 4)*3600


@pytest.mark.parametrize('timeframe,label,before,after', [
    ('2Hour','2026-11-13T20:00:00Z','2026-11-13T21:30:00Z','2026-11-13T22:00:00Z'),
    ('4Hour','2026-11-13T20:00:00Z','2026-11-13T21:30:00Z','2026-11-13T22:00:00Z'),
    ('4Hour','2026-11-27T16:00:00Z','2026-11-27T18:30:00Z','2026-11-27T19:00:00Z'),
])
def test_multi_hour_bucket_waits_for_actual_iex_session_end(timeframe,label,before,after):
    rows=[MarketBar(**bar(label))]
    history=HistoricalBars('alpaca','iex','SPY',timeframe,'available',after,bars=rows)
    with pytest.raises(forecast.TradingForecastError,match='insufficient_history'):
        forecast._prepare_history(history,forecast._timestamp(before),1)
    assert forecast._prepare_history(history,forecast._timestamp(after),1)[0][-1]['availableAfter']==forecast._timestamp(after).isoformat()


def test_four_hour_profile_accepts_complete_iex_premarket_source(monkeypatch):
    history=[bar('2026-11-13T12:00:00Z',availableAfter='2026-11-13T16:00:00Z')]
    rows=[MarketBar(**bar(f'2026-11-13T{hour}:00:00Z')) for hour in ('12','14')]
    monkeypatch.setattr(context,'get_historical_bars',lambda *a,**k:HistoricalBars(
        'alpaca','iex','RDW','2Hour','available','2026-11-14T01:00:00Z',bars=rows))
    result=context.read_volume_profile(history,'RDW','4Hour','iex')
    assert result['status']=='available'
    assert result['source']['barCount']==2
    assert result['totalVolume']==pytest.approx(200)
    assert result['allocationDifference']==pytest.approx(0,abs=1e-9)
