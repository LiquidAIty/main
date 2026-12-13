"""Labeled observations exercising the quarterly study's measurement and cutoff rules."""
# Entity: Trading
# Relationship: Verifies the late-start study against fixed exchange sessions, observed marks, and distinct paper-account receipts.

from datetime import timedelta

import pytest
from types import SimpleNamespace

from mark import study as mark


def test_manifest_pins_real_calendar_and_ranks_only_comparable_measured_equities():
    manifest=mark.create_manifest()
    assert len(manifest['warmupSessions'])==64 and manifest['warmupSessions'][0]['date']=='2026-09-11'
    assert manifest['warmupSessions'][-1]['date']=='2026-12-10'
    assert [s['date'][8:] for s in manifest['studySessions']]==['11','14','15','16','17','18']
    assert manifest['activeTickers']==['SPY','GLD','USO'] and manifest['futuresStatus']=='deferred'
    stats=[r['averageDailyDollarVolumeUsd'] for r in manifest['inventory'] if r['dollarVolumeRank']]
    assert stats==sorted(stats,reverse=True)


def test_benchmark_uses_first_open_signed_move_and_actual_calendar_occupation():
    sessions=mark.create_manifest()['studySessions'][:2]
    opened,closed=sessions
    market={s['date']:{'open':100.,'close':c,'source':'labeled bar fixture'} for s,c in zip(sessions,[102.,105.])}
    cutoff=mark.stamp(closed['closeUtc'])
    result=mark.benchmark('SPY',market,sessions,cutoff)
    assert result['grossDirectionalPnlUsdPerReferenceShare']==5 and result['profitPerInvestedDollar']==.05
    assert result['investedDollarDaysPerReferenceShare']==100*(cutoff-mark.stamp(opened['openUtc'])).total_seconds()/86_400
    assert mark.benchmark('USO',market,sessions,cutoff)['profitPerInvestedDollar']==-.05
    del market[opened['date']]
    assert mark.benchmark('SPY',market,sessions,cutoff)['profitPerInvestedDollar'] is None


def test_incomplete_candle_and_future_mark_never_enter_the_report():
    last=mark.stamp('2026-12-11T21:00:00Z')
    current={'open':99.,'high':101.,'low':98.,'close':100.,'availableAfter':last.isoformat()}
    assert mark.valid_bar(current,last,last)
    assert not mark.valid_bar(current,last,last-timedelta(seconds=1))
    assert not mark.valid_bar({**current,'low':100.5},last,last)


def test_no_account_pnl_without_transfers_and_each_account_counted_once():
    manifest=mark.create_manifest()
    start=mark.stamp(manifest['originUtc'])
    end=mark.stamp(manifest['studySessions'][0]['closeUtc'])
    base=dict(role='main',paperOnly=True,accountId='fixture-primary',sourceReceiptId='fixture-base',currency='USD',
              observedAt=start.isoformat(),equityUsd=100_000,cumulativeExternalNetTransfersUsd=0)
    observed={**base,'observedAt':end.isoformat(),'equityUsd':101_025,'cumulativeExternalNetTransfersUsd':1_000,
              'sourceReceiptId':'fixture-mark'}
    result=mark.account_marks([base,observed,observed],manifest,end)
    assert result['main']['netPnlUsd']==25 and result['main']['equityChangeUsd']==1_025
    assert result['scalp']['netPnlUsd'] is None
    assert mark.account_marks([base,{**observed,'cumulativeExternalNetTransfersUsd':None}],manifest,end)['main']['netPnlUsd'] is None
    with pytest.raises(ValueError,match='distinct'):
        mark.account_marks([base,{**base,'role':'scalp','sourceReceiptId':'second role'}],manifest,end)


def test_confirmed_assignment_keeps_measured_money_and_unavailable_costs_separate():
    start=mark.stamp(mark.ORIGIN)
    end=mark.stamp('2026-12-11T21:00:00Z')
    entry=dict(side='buy',quantity=1,filledQuantity=1,averageFillPrice=100.,filledAt='2026-12-11T15:00:00Z',commissionUsd=.1,orderId='first')
    close={**entry,'side':'sell','averageFillPrice':101.,'filledAt':'2026-12-11T17:00:00Z','orderId':'close'}
    a=dict(assignmentId='fixture',accountId='fixture-account',createdAt=start.isoformat(),status='closed',filledQuantity=1,
           openQuantity=0,strategy='initializer',sleeve='core',side='buy',entryOrder=entry,exitOrders=[close],settlements=[])
    mandate={'ticker_id':'fixture-ticker','assignments':[a]}
    result=mark.attributed(mandate,start,end)['performance']
    assert result['netProfit']==pytest.approx(.8) and result['profitPerInvestedDollar']==pytest.approx(.008)
    assert result['investedDollarDays']==pytest.approx(100*2/24)
    close.pop('commissionUsd')
    assert mark.attributed(mandate,start,end)['performance']['profitPerInvestedDollar'] is None
    assert mark.attributed(mandate,start,mark.stamp('2026-12-11T16:00:00Z'))['unavailableAtCutoff']==['fixture']


def test_captured_sip_requires_every_five_minute_bar_in_the_real_session():
    from app.python_models.alpaca_market_data import MarketBar
    session=mark.registered_sessions()[0][-1]
    start,end=mark.stamp(session['openUtc']),mark.stamp(session['closeUtc'])
    bars=[MarketBar(timestamp=(start+timedelta(minutes=5*i)).isoformat(),open=100.+i,high=101.+i,
                    low=99.+i,close=100.5+i,volume=100+i) for i in range(78)]
    history=SimpleNamespace(symbol='SPY',status='available',truncated=False,feed='sip',timeframe='5Min',bars=bars)
    rows,daily=mark.aggregate_session('SPY',session,history)
    assert len(rows)==78 and mark.stamp(daily['availableAfter'])==end
    assert (daily['open'],daily['high'],daily['low'],daily['close'],daily['volume'])==(100.,178.,99.,177.5,sum(range(100,178)))
    bars[1]=bars[0]
    with pytest.raises(ValueError,match='missing_regular'):
        mark.aggregate_session('SPY',session,history)
    history.bars=bars[:-1]
    with pytest.raises(ValueError,match='77/78'):
        mark.aggregate_session('SPY',session,history)


def test_scheduler_invokes_once_per_close_and_finalized_study_stays_complete():
    scope=mark.create_manifest()
    first,last=scope['studySessions'][0],scope['studySessions'][-1]
    close=mark.stamp(first['closeUtc'])
    assert mark._next_capture(scope,{},close-timedelta(seconds=1))=='admission'
    marked={'refresh':{'slot':'admission','complete':True}}
    assert mark._next_capture(scope,marked,close)==first['date']
    marked={'refresh':{'slot':first['date'],'complete':True}}
    assert mark._next_capture(scope,marked,close+timedelta(hours=50)) is None
    marked['refresh'].update(complete=False,attemptedAtUtc=close.isoformat())
    assert mark._next_capture(scope,marked,close+timedelta(minutes=10)) is None
    assert mark._next_capture(scope,marked,close+timedelta(minutes=15))==first['date']
    final=mark.stamp(last['closeUtc'])
    assert mark._next_capture(scope,{'refresh':{'slot':last['date'],'complete':True}},final+timedelta(days=30)) is None
    assert not mark._registered({**scope,'studySessions':[*scope['studySessions'],{'date':'2027-01-04'}]})
    assert mark.quarterly_study_view('other',scope['deckId'])['status']=='unavailable'
