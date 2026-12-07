# Entity: Trading
# Relationship: Tests the Candles volume-median boundary against the frozen integrated Count control without regenerating forecasts.

from concurrent.futures import ProcessPoolExecutor
from time import perf_counter

import dynamic_policy as policy
import run
from attribution_replays import CASES, REFERENCE
from zones import weekly_bars
from app.python_models.trading_chart_context import completed_donchian_bounds, outer_volume_profile, supertrend

ARM='atr1-volume-median-ctf30-htf8'


def observed_bands(ticker, signals):
    daily=run.replay.read(run.ANNUAL/'market'/f'{ticker}-daily.json')['rows']
    lower=run.replay.read(run.HERE/f'{ticker}-hourly.json')['sessions']
    weeks=list(weekly_bars(daily))
    atr={point['timestamp']:point['atr'] for point in supertrend(daily,length=14)['points']}
    result={}
    stats=dict(originsWithBoth=0,support=0,resistance=0,overlap=0)
    for index,bar in enumerate(daily):
        at=bar['availableAfter']
        if at not in signals:
            continue
        original=signals[at]
        structural=dict(support=None,resistance=None)
        current_rows=daily[index-29:index+1]
        higher_rows=[row for row in weeks if row['availableAfter']<=at][-8:]
        if len(current_rows)==30 and len(higher_rows)==8:
            current=completed_donchian_bounds(current_rows)
            higher=completed_donchian_bounds(higher_rows)
            start=min(current_rows[0]['timestamp'],higher_rows[0]['timestamp'])
            observations=[row for day in daily[:index+1] if day['timestamp']>=start
                          for row in lower.get(day['session'],())]
            exact=outer_volume_profile(observations,{'priceIncrement':.01},current,higher,atr[bar['timestamp']])
            stats['overlap']+=exact['status']=='overlap'
            for name,region in exact['regions'].items():
                price=region['refinedInner']
                if price==region['referenceInner']:
                    continue
                low,high=(region['low'],price) if name=='support' else (price,region['high'])
                structural[name]=dict(low=low,high=high,anchor=region['referenceInner'],basis='ATR1 weighted median')
                stats[name]+=1
            stats['originsWithBoth']+=all(structural.values())
        result[at]={**original,'band':structural}
    return result,stats


def trial(index):
    run.configure((REFERENCE,))
    bundle=run.replay.WORKER_INPUTS
    case=bundle['cases'][index]
    ticker=case['ticker']
    saved_path=run.series(case,ARM)
    if saved_path.exists():
        return run.replay.read(saved_path)
    bundle['fitnessWindows'][ARM]=7
    count=bundle['profiles'][ticker]['count']
    count[ARM]=count[run.BASE]
    bands,stats=observed_bands(ticker,run.WORKER['dynamic'][ticker])
    run.WORKER['dynamic'][ticker]=bands
    policy.DYNAMIC_ARMS=(*policy.DYNAMIC_ARMS,ARM)
    policy.HARVESTS=(*policy.HARVESTS,ARM)
    policy.INTEGRATED=ARM
    result=run.run_arm((index,ARM),persist=False)
    result['indicatorEvidence']=stats
    run.replay.write(saved_path,result)
    return result


def main():
    bundle=run.replay.read(run.INPUTS)
    required=set(CASES)
    selected=[(i,case) for i,case in enumerate(bundle['cases']) if f"{case['ticker']}/{case['bot']}" in required]
    assert len(selected)==len(required)
    started=perf_counter()
    rows=[]
    with ProcessPoolExecutor(max_workers=len(selected)) as pool:
        for (_,case), result in zip(selected,pool.map(trial,(i for i,_ in selected)),strict=True):
            control=run.replay.read(run.series(case,REFERENCE))
            base=control['metrics']
            metric=result['metrics']
            rows.append(dict(ticker=case['ticker'],bot=case['bot'],receipt=result['id'],controlReceipt=control['id'],
                             pnl=metric['pnl'],pnlDelta=metric['pnl']-base['pnl'],maxDrawdown=metric['dollar_drawdown'],
                             drawdownDelta=metric['dollar_drawdown']-base['dollar_drawdown'],
                             peakPrincipal=metric['peak_commitment'],peakDelta=metric['peak_commitment']-base['peak_commitment'],
                             countAddOrders=len(result['countAddOrderIds']),harvestFills=len(result['reductions']),
                             **result['indicatorEvidence']))
    run.write_csv(f'{ARM}-matched-results.csv',rows)
    print(f'{len(rows)} matched saved-forecast replays in {perf_counter()-started:.1f}s',flush=True)


if __name__=='__main__':
    main()
