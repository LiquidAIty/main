# Entity: Trading
# Relationship: Compares prepared daily signals and independent executed orders with Quant's prefix reference and verifies Pareto ties.

from itertools import product
import json
from datetime import date
from importlib.util import module_from_spec, spec_from_file_location

import pytest

from app.python_models.indicator_bot_rules import RuleGroup, StrategyRules, TEMPLATES, evaluate, prepare_daily_rules
from app.python_models.quant_optimization import frontier
from app.python_models.quant_count_studies import DATA
from app.python_models.workbench_bots import _daily_ranges, true_range_average


def history():
    return json.loads((DATA/'market'/'SPY-daily.json').read_bytes())['rows']


@pytest.fixture(scope='module')
def study_replay():
    spec=spec_from_file_location('annual_replay_accounting',DATA/'replay.py')
    module=module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pyramid_profit_matches_saved_native_spy_lots(study_replay):
    base=json.loads((DATA/'SPY-baseline.json').read_bytes())['bots']['channel_20_10/long']['base']
    orders={r['orderId']:r for r in base['sessionDecisions'] if r.get('orderId')}
    result=study_replay.pyramid_lot_pnl(base['allFills'],orders,base['finishedAtPrice'])
    assert base['pyramidFillCount']>0
    for key,value in result.items():
        assert value==pytest.approx(base[key],abs=.00001)


@pytest.mark.parametrize('sign',[1,-1])
def test_count_reduction_keeps_opening_shares_and_charges_both_fees(study_replay,sign):
    def fill(order,quantity,delta,opening):
        side=('buy' if opening else 'sell') if sign==1 else ('sell_short' if opening else 'buy_to_cover')
        return dict(orderId=order,quantity=quantity,price=100+sign*delta,side=side,tradeCost=quantity*.1)
    decisions={'base':dict(action='ENTER' if sign==1 else 'SHORT'),
               'add':dict(action='ADD' if sign==1 else 'ADD_SHORT',addPath='count_target'),
               'trim':dict(action='REDUCE' if sign==1 else 'REDUCE_SHORT')}
    rows=[fill('base',100,0,True),fill('add',40,5,True),fill('add',60,5,True),fill('trim',50,9,False)]
    pnl=study_replay.pyramid_lot_pnl(rows,decisions,100+sign*7)
    assert pnl['pyramidRealizedNet']==pytest.approx(50*(4-.2))
    assert pnl['pyramidUnrealizedMark']==pytest.approx(50*(2-.1))
    assert pnl['profitableAdds']==1 and pnl['unprofitableAdds']==0
    with pytest.raises(ValueError,match='inventory'):
        study_replay.pyramid_lot_pnl([*rows,fill('trim',51,9,False)],decisions,100)


@pytest.mark.parametrize('name',['donchian_breakout','sma_crossover'])
def test_precomputed_rules_match_prefix_including_warmup_and_late_price_changes(name):
    bars=history()[-105:]
    signals=StrategyRules.model_validate(TEMPLATES[name]['template'])
    groups=(signals.entry,signals.short,signals.exit,RuleGroup())
    read=prepare_daily_rules('SPY',bars,groups)
    ranges=_daily_ranges('SPY',tuple((r['timestamp'],r['high'],r['low'],r['close']) for r in bars),20)
    for i in (5,19,20,21,22,49,50,51,72,104,105):
        assert read(i)==evaluate(groups,bars[:i],3)
        if i>20:
            assert ranges[i-1]==true_range_average(bars[:i],20)
    changed=[*bars[:-1],dict(bars[-1],high=1e6,close=1e6)]
    other=prepare_daily_rules('SPY',changed,groups)
    assert read(104)==other(104)
    assert other(105)==evaluate(groups,changed,3)
    assert prepare_daily_rules('SPY',bars,(StrategyRules.model_validate(TEMPLATES['rsi_mean_reversion']['template']).entry,)) is None


def test_sweep_frontier_matches_pairwise_dominance_including_exact_ties():
    pairs=[(0,3),(1,4),(1,4),(2,1),(3,0),(0,0),(2,4)]
    rows=[dict(id=i,x=x,y=y) for i,(x,y) in enumerate(pairs)]
    for dx,dy in product((1,-1),repeat=2):
        expected=[i for i,(x,y) in enumerate(pairs)
                  if not any((a,b)!=(x,y) and (a-x)*dx>=0 and (b-y)*dy>=0 for a,b in pairs)]
        assert frontier([*rows,dict(id='missing',x=None,y=3)],dict(x='max' if dx>0 else 'min',y='max' if dy>0 else 'min'))==expected


def test_daily_kronos_cutoff_uses_exchange_session_and_filters_incomplete_paths():
    from app.python_models.trading_forward_scenarios import historical_end, path_inputs
    from app.python_models.trading_contract import TradingBoundaryError
    # The information cutoff is Monday at 20:00 Eastern, already Tuesday UTC.
    prices=dict(open=101.,high=103.,low=99.,close=100.,volume=1200)
    cutoff='2026-12-08T01:00:00+00:00'
    label='2026-12-07T05:00:00+00:00'
    target='2026-12-08T05:00:00+00:00'
    paths=[dict(sampleIndex=2,points=[dict(prices,step=1,timestamp=target)]),
           dict(sampleIndex=3,points=[])]
    forecast=dict(status='complete',marketData=dict(symbol='SPY',timeframe='1Day'),component='kronos-mini.ohlc',
        history=[dict(prices,timestamp=label,availableAfter=cutoff)],cutoff=cutoff,issuedAt=cutoff,
        native=dict(candles=dict(samplePaths=paths)),targets=[target])
    begin,end,valid,excluded=path_inputs(forecast,'SPY')
    assert historical_end(forecast)==begin==date(2026,12,8)
    assert end==date(2026,12,9) and [i for i,_ in valid]==[2] and excluded==[3]
    assert valid[0][1][-1]['session']==begin.isoformat()
    with pytest.raises(TradingBoundaryError):
        path_inputs(forecast,'USO')
    with pytest.raises(TradingBoundaryError):
        path_inputs(dict(forecast,history=forecast['history']*2),'SPY')
    with pytest.raises(TradingBoundaryError):
        path_inputs(dict(forecast,evidenceMode='reconstructed'),'SPY')
    with pytest.raises(TradingBoundaryError):
        path_inputs(dict(forecast,history=[dict(prices,timestamp=label,availableAfter=target)]),'SPY')


def _economic_record(run):
    # LumiBot generates new identifiers. Keep their identity relationships and event order.
    ids={}
    def normalize(value):
        if isinstance(value,list):
            return [normalize(item) for item in value]
        if isinstance(value,dict):
            return {k:ids.setdefault(v,len(ids)) if k=='orderId' and isinstance(v,str) else normalize(v)
                    for k,v in value.items()}
        return value
    return normalize({key:run[key] for key in ('orders','fills','decisions','equity','fundingAdjustments',
                                               'inputSnapshotSha256','endingPortfolioValue','costs')})


@pytest.mark.parametrize('enhanced',[False,True])
def test_frog_replay_preserves_execution_and_count_with_independent_accounts(enhanced):
    from app.python_models.trading_backtest import _run
    from app.python_models.trade_count import COUNT_PROJECTION
    bars=history()
    def count(cutoff,action):
        return dict(countProjection=COUNT_PROJECTION,directionalCount=2,investmentCount=2,
                    decisionScope='add',participating=1)
    def replay(prepared):
        return _run('frogtrader',['SPY'],'2025-12-01','2026-12-01',100000,5,0,
                    market_rows={'SPY':bars},prepare_daily=prepared,count_actions=enhanced,
                    count_at=count if enhanced else None)
    reference=replay(False)
    actual=replay(True)
    assert actual['fills'] and not actual['brokerOrdersSubmitted']
    if enhanced:
        assert any(d.get('countSizing') for d in actual['decisions'])
    assert _economic_record(actual)==_economic_record(reference)
