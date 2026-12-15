# Entity: Trading
# Relationship: Checks path isolation, Wilder continuity, option strikes, coverage and independent exits.
from datetime import date,timedelta
from statistics import mean,pstdev
import pytest
from app.python_models.option_signals import readings,projections,structures,exit_checks


def bar(i,price):
    return dict(timestamp=(date(2026,1,1)+timedelta(days=i)).isoformat()+'T15:00:00Z',open=price,low=price-1,high=price+1,close=price,volume=50)


def test_path_state_is_causal_and_not_averaged():
    history=[bar(i,100+i) for i in range(30)]
    paths=[dict(points=[bar(30,90),bar(31,95)]),dict(points=[bar(30,170),bar(31,171)]),dict(points=[bar(29,200)])]
    result=projections(history,paths)
    assert len(result['paths'])==2
    p=result['paths'][0][0]
    prices=list(range(111,130))+[90]
    assert p['upper']==pytest.approx(mean(prices)+2*pstdev(prices))
    assert p['lower']==pytest.approx(mean(prices)-2*pstdev(prices))
    assert p['rsi']==pytest.approx(100*13/(13+39))
    assert p['direction']==-1
    assert p['signal']==1
    assert result['paths'][1][0]['signal']==-1
    assert p==readings(history+[bar(30,90)])[-1]
    assert p['bandwidth']==pytest.approx(4*pstdev(prices)/mean(prices))


def test_projected_stock_indicators_follow_each_path_with_the_original_reversion_signal():
    from app.python_models.observed_trend import price_chart_indicators
    history=[bar(i,100+i*.5) for i in range(40)]+[bar(40,112),bar(41,110)]
    history=[dict(b,availableAfter=b['timestamp'].replace('15:00','21:00')) for b in history]
    paths=[dict(points=[bar(42,value)]) for value in (95,130)]
    result=projections(history,paths)
    for field in ('vwap','macd','macdSignal'):
        expected=[price_chart_indicators(history,p['points'])[-1][field] for p in paths]
        assert [p[0][field] for p in result['paths']]==pytest.approx(expected)
        assert result['ranges'][0][field]==pytest.approx([min(expected),mean(expected),max(expected)])
    for p,v in zip(paths,result['paths'],strict=True):
        assert v[0]['signal']==readings(history+p['points'])[-1]['signal']


def test_signed_delta_and_sale_floor():
    rows=[dict(expiry='2026-02-01',strike=k,right=side,rootSymbol='QQQ',multiplier=100,contract=side+str(k),
               delta=d,style='american',bid=b,ask=b+.1,latestQuoteAt='2026-01-02T15:00:00Z',
               deliverables=[dict(symbol='QQQ',amount=100,type='equity',settlement_type='T+1',settlement_method='CCC')])
          for side,k,d,b in [('put',70,-.08,.2),('put',80,-.19,1.2),('put',85,-.22,2),
                              ('call',95,.3,5),('call',105,.19,1.4),('call',115,.08,.3)]]
    chain=dict(symbol='QQQ',expiry='2026-02-01',session=date(2026,1,2),underlyingPrice=90,contracts=rows,
               holdings=dict(coverEligibleShares=150,averageEntryPrice=85))
    history=[bar(i,100+i) for i in range(30)]+[bar(30,90)]
    result={s['id']:s for s in structures(chain,history,{},None,target=101)}
    assert [l['strike'] for l in result['reversion_credit']['legs']]==[80,70]
    assert result['target_harvest']['legs'][0]['strike']==105
    assert result['target_harvest']['maximumContracts']==1
    assert result['count_reversion']['conditions']
    assert not result['target_diagonal']['legs']
    for p in (50,75,90):
        assert exit_checks(100,100-p,readings(history)[-1],1)['exits']['capture'+str(p)]
    assert all(exit_checks(1,3,readings(history)[-1],1,protective=True)['exits'].values())
