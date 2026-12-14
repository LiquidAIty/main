# Entity: Trading
# Relationship: Verifies PineWASM broker timing, cost reconciliation and independence of strategy lanes in a single prepared batch.

import pytest
from app.python_models.quant_pine import _batch, _ledger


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
