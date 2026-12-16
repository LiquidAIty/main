# Entity: Trading
# Relationship: Verifies PineWASM daily order timing, isolated accounts, forecast vetoes and strict intraday stop and limit triggers.

import pytest
from app.python_models.quant_pine import _batch, _ledger


def test_intraday_orders_use_actual_ohlc_and_exact_unrounded_limit():
    from datetime import datetime
    from app.python_models.quant_pine import session_orders
    stamp=datetime.fromisoformat('2026-01-14T10:25:00-05:00')
    bar=dict(timestamp=stamp.isoformat(),open=19.385,high=19.4,low=19.3,close=19.38,volume=11629)
    with session_orders() as (execute,details):
        assert execute(bar,stamp,99403.6514525,0,5125,.0005,limit_price=19.299999999999997)[1]==0
        fill=execute(bar,stamp,99403.6514525,0,5125,.0005,limit_price=19.3)
        assert fill[:3]==pytest.approx((19.3,5125,19.3*5125*.0005))
        assert execute(bar,stamp,fill[3],fill[4],-5125,.0005,stop_price=19.5)[0]==19.385
        assert details['orderEvaluations']==3


def test_daily_forecast_can_block_entry_and_never_looks_ahead_or_gates_a_sale():
    from datetime import date,timedelta
    from app.python_models.quant_pine import workbench_daily
    from app.python_models.workbench_bots import ForecastContext
    bars=[]
    for i in range(29):
        day=str(date(2026,1,5)+timedelta(days=i))
        bars.append(dict(session=day,timestamp=day+'T05:00:00Z',availableAfter=day+'T21:00:00Z',
                         open=10.,low=9.,high=11.,close=10.,volume=900))
    calls=[]
    def context(cutoff):
        calls.append(cutoff)
        return ForecastContext({'direction':dict(status='complete',normalized=dict(
            direction='SELL' if len(calls)==1 else 'BUY'))},('direction',))
    run=workbench_daily('TST',bars,25,dict(bot='buy_and_hold',engine='buy_and_hold',allocation=20),1000,5,context)
    assert calls==[bars[i]['availableAfter'] for i in (24,25)]
    assert run['engine']=='PineWASM' and not run['brokerOrdersSubmitted']
    assert not run['decisions'][0]['entryPermitted'] and run['decisions'][0]['action'] is None
    assert [(row['session'],row['quantity']) for row in run['fills']]==[(bars[26]['session'],20)]
    assert run['equity'][-1]['portfolio_value']==pytest.approx(999.9)


def test_compiled_broker_uses_previous_signal_next_open_and_round_trip_costs():
    bars=[dict(timestamp=f'2026-01-{i:02}T05:00:00Z',session=f'2026-01-{i:02}',open=p,
               high=p+1,low=p-1,close=p,volume=1000,availableAfter=f'2026-01-{i:02}T21:00:00Z')
          for i,p in enumerate((10,10.035,11,12,13),5)]
    first=dict(id='first',entry=[1,0,1,0,0],exit=[0,1,0,0,0],atr=[2]*5,risk=1,allocation=100,
               units=4,addN=.5,stopN=2,turtle=False)
    second=dict(first,id='second',entry=[0,0,0,1,0],allocation=1)
    results=_batch(bars,[first,second],100000,5)
    a,b=[_ledger('TEST',bars,100000,5,p,[{}]*5,r) for p,r in zip([first,second],results,strict=True)]
    assert [(f['session'],f['price'],f['quantity']) for f in a['fills']]==[
        ('2026-01-06',10.035,500),('2026-01-07',11,500)]
    assert a['endingPortfolioValue']==pytest.approx(100000+500*(11-10.035)-.0005*500*(11+10.035))
    assert [(f['session'],f['quantity']) for f in b['fills']]==[('2026-01-09',83)]
    assert all(not s['brokerOrdersSubmitted'] for s in (a,b))


def test_opening_gap_caps_actual_fill_without_changing_prior_intent():
    bars=[dict(timestamp=f'2026-02-0{i}T05:00:00Z',session=f'2026-02-0{i}',open=p,high=p+1,low=p-1,
               close=p,volume=500,availableAfter=f'2026-02-0{i}T21:00:00Z') for i,p in enumerate((10,12,13),2)]
    program=dict(id='gap',entry=[1,0,0],exit=[0,1,0],atr=[2]*3,risk=0,allocation=100,
                 units=4,addN=.5,stopN=2,turtle=False)
    result=_batch(bars,[program],1200,5)[0]
    assert result['lanes'][2][0]==120
    assert result['lanes'][0][1]==99
    record=_ledger('TEST',bars,1200,5,program,[{}]*3,result)
    assert record['decisions'][0]['fundingAdjustment']['executed']==99
    assert record['endingPortfolioValue']==pytest.approx(1200+99-99*25*.0005)
