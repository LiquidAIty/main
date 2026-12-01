# Entity: Trading
# Relationship: Retains the original study accounting used by the November replay.


from collections import deque
import sys, math
from contextlib import redirect_stdout
from fractions import Fraction
from io import StringIO
from pathlib import Path
from datetime import timedelta
from time import perf_counter
import csv,json
import pandas as pd
from dotenv import load_dotenv


from app.python_models.alpaca_market_data import read_last_equity_quote,read_equity_tape
from app.python_models.trade_count import confidence_management,timestamp
from app.python_models.trading_backtest import _run
from app.python_models.workbench_bots import BotSettings

P=Path(r'C:\Users\jerem\.codex\visualizations\2026\11\26\01a21708-ac6d-7b13-b8d1-f90c14ce419d')
def metric(data):
    queue=deque()
    trades=[]
    add_fills=[]
    net=0.
    fees=0.
    sign=None
    current_trade=None
    for z in data['fills']:
        direction=1 if z['side'] in ('buy','buy_to_cover') else -1
        qty=float(z['quantity']);price=z['price'];fee=z['tradeCost'] or 0.
        fees+=fee
        if sign is None or sign==direction:
            if sign is None:
                sign=direction
                current_trade=dict(open=z,adds=[],closes=[],pnl=0.)
            else:
                add_fills.append(z)
                current_trade['adds'].append(z)
            queue.append((qty,price,fee/qty))
        else:
            v=qty
            earned=0.
            while v>1e-7:
                if not queue:raise ValueError('A fill closed more than the held shares.')
                left,basis,entry_fee=queue.popleft()
                used=min(left,v)
                earned+=used*((price-basis)*sign-entry_fee-fee/qty)
                left-=used;v-=used
                if left>1e-7:queue.appendleft((left,basis,entry_fee))
            net+=earned
            current_trade['pnl']+=earned
            current_trade['closes'].append(z)
            if not queue:
                trades.append(current_trade)
                current_trade=None
                sign=None
    decisions=data['decisions']
    risk=data['metrics'].get('max_drawdown')
    daily={}
    peak_shares=0.
    peak_value=0.
    held=0.
    for f in data['fills']:
        daily.setdefault(f['session'],[]).append(f)
    holdings=0.
    for b in market:
        d=label(b['timestamp']).isoformat()
        if not start<=d<end: continue
        for f in daily.get(d,()):
            holdings+=f['quantity']*(1 if f['side'] in ('buy','buy_to_cover') else -1)
            peak_shares=max(peak_shares,abs(holdings))
            peak_value=max(peak_value,abs(holdings)*f['price'])
        peak_value=max(peak_value,abs(holdings)*b['close'])
    intent={r['orderId']:r for r in decisions if r.get('orderId')}
    counted_adds=[dict(fill=f,count=intent.get(f['orderId'],{}).get('countSizing',{}).get('count'),
        target=intent.get(f['orderId'],{}).get('targetQuantity'), opening=intent.get(f['orderId'],{}).get('baseQuantity'))
        for f in add_fills]
    return dict(completedTrades=trades,tradeCount=len(trades),openTrade=current_trade,addsFilled=add_fills,
        eligibleAdds=sum(r.get('eligibleAction') in ('ADD','ADD_SHORT') for r in decisions),
        declinedAdds=sum(r.get('orderStatus') in ('count_declined_optional_add','count_add_no_support') for r in decisions),
        allFills=data['fills'],realizedNet=net,unrealizedMark=data['endingPortfolioValue']-data['initialCapital']-net,
        startingEquity=data['initialCapital'],endingEquity=data['endingPortfolioValue'],
        costsPaid=fees,maxDrawdown=risk,peakExposure=peak_value,peakShares=peak_shares,addEvidence=counted_adds,
        countExitRequests=sum(r.get('exitReason')=='count_requested_early_exit' for r in decisions),
        managementDecisions=[r for r in decisions if r.get('countExit') or r.get('countSizing')])


import gzip,math,statistics
from collections import Counter
from app.python_models.trade_count import COUNT_PROJECTION
Q=Path('outputs/trader-kronos-study-2026-11-15/count-rebuild')
run=sys.argv[1]
roster=('supertrend_long','channel_20_10','frogtrader','buy_and_hold','ema_crossover','sma_crossover',
        'rsi_mean_reversion','macd_trend','bollinger_reversion','donchian_breakout','volume_trend')
date_of=lambda stamp:pd.Timestamp(stamp).tz_convert('America/New_York').date()
label=date_of
metadata=json.loads((P/'spy-2025-frogtrader-baseline.json').read_text())
fresh_market=Q/'fresh-close-evidence.json'
captured=json.loads(fresh_market.read_text()) if fresh_market.exists() else {}
def quote(inst,*,start,end):
    k=f'{inst.symbol}/{start}/{end}'
    return captured.get(k,{}).get('quote') if run=='fresh' else metadata['quotes'].get(k)
def tape(inst,*,start,end,feed,include_quotes):
    k=f'{inst.symbol}/{start}/{end}'
    if run=='fresh':
        return {'trades':captured.get(k,{}).get('trades',{'status':'unavailable'})}
    return metadata['tape'].get(k,{'trades':{'status':'unavailable'}})
def stock(symbol):
    if symbol=='SPY':
        with (P/'spy-2025-alpaca-iex-observations.csv').open() as f:
            rows=[{k:(v if k=='timestamp' else float(v)) for k,v in r.items()} for r in csv.DictReader(f)]
        for row in rows:
            row['availableAfter']=(pd.Timestamp(row['timestamp']).tz_convert('America/New_York').normalize()+pd.DateOffset(hours=20)).isoformat()
        return rows
    with gzip.open(P/f'{symbol.lower()}-20-fresh-fixture.json.gz','rt') as f:return [
        dict(timestamp=r['ts'],availableAfter=r['available'],**{k:r[k] for k in ('open','high','low','close','volume')})
        for r in json.load(f)['bars']]
def reversal_tape(market):
    """Diagnostic interval warnings only. Never broadcast a terminal event to each future candle."""
    by_day={r['timestamp'][:10]:r for r in market}
    raw={}
    for name in ('spy-2025-fresh-part0.jsonl','spy-2025-fresh-part1.jsonl'):
        with (P/name).open() as f:
            for line in f:
                if not line.endswith('\n'):continue
                item=json.loads(line)
                if item.get('kind')=='origin':
                    raw[timestamp(item['origin'])]=item
    outcomes={'catboost.reversal':[],'randomforest.reversal':[]}
    signal={}
    for now,item in sorted(raw.items()):
        c=[v['close'] for v in item['history'][-65:]]
        trend=(c[-1]>c[-9])-(c[-1]<c[-9])
        if len(c)!=65 or not trend:continue
        standard=max(1e-6,statistics.stdev(math.log(y/x) for x,y in zip(c,c[1:])))
        weighted=Fraction()
        for f in item['forecasts']:
            model=f['component']
            if model not in outcomes or f['status']!='complete':continue
            pred=f['native']['value']
            if len(pred)!=2 or pred[1]<=pred[0]:continue
            available=[x for end,x in outcomes[model] if end<=now][-5:]
            if available:
                weighted-=trend*Fraction(sum(available),len(available))
            last=by_day.get(f['targets'][-1][:10])
            if last:
                actual=math.log(last['close']/c[-1])*trend < -max(.002,.25*standard*math.sqrt(len(f['targets'])))
                outcomes[model].append((timestamp(last['availableAfter']),actual))
        signal[now]=float(weighted)
    return signal
result={'phase':run,'brokerOrdersSubmitted':False,'results':{}}
for symbol in (('SPY',) if run=='archive' else ('SPY','GLD','USO')):
    with (Q/f'{symbol.lower()}-{run}-count.jsonl').open(encoding='utf8') as f: recorded=[json.loads(l) for l in f]
    observations=[r for r in recorded if r['kind']=='count']
    assert observations and all(r['countProjection']==COUNT_PROJECTION for r in observations)
    signals={timestamp(r['origin']):r for r in observations}
    start=date_of(observations[0]['candles'][0]['target']).isoformat()
    end=(date_of(observations[-1]['candles'][0]['target'])+timedelta(days=1)).isoformat()
    market=stock(symbol)
    results={}
    close={date_of(r['timestamp']):r['close'] for r in market}
    scores=Counter()
    for r in observations:
        pc=r['directionalCount']
        y=close[date_of(r['candles'][0]['target'])]-close[date_of(r['origin'])]
        if pc is not None:
            scores['decisions']+=1;scores['right']+=(pc>0)-(pc<0)==(y>0)-(y<0)
            scores['down']+=y<0;scores['caughtDown']+=pc<0 and y<0
    reversal=reversal_tape(market) if run=='archive' else {}
    for name,side in [*((s,'long') for s in roster),('frogtrader','short')]:
        key=name if side=='long' else name+'_short'
        variants=['original','pc_exit','pc_only','pc_plus_vc']
        if run=='archive' and name in ('supertrend_long','channel_20_10','buy_and_hold'):
            variants+=['ridge_addback','bayes_addback','reversal_warning_exit']
        lanes={}
        opening=None
        for mode in variants:
            def count_at(at,action):
                k=timestamp(at);r=signals.get(k)
                if r is None:return {}
                if mode=='reversal_warning_exit':
                    return dict(directionalCount=reversal.get(k),investmentCount=None,
                                decisionScope='position')
                base=r if side=='long' else r['short']
                pc=base['directionalCount'];vc=base['volatilityCount']
                if mode in ('ridge_addback','bayes_addback'):
                    model='ridge.return' if mode=='ridge_addback' else 'gaussiannb.direction'
                    info=r['shadows'].get(model)
                    if info and info['vote'] is not None and info['fit']['fitFactor'] is not None:
                        pc=(pc or 0)+info['vote']*info['fit']['fitFactor']*(1 if side=='long' else -1)
                total=pc if mode=='pc_only' else (pc or 0)+(vc or 0) if pc is not None or vc is not None else None
                return dict(directionalCount=pc,volatilityCount=vc,investmentCount=total,
                            decisionScope='add' if action.startswith('ADD') else 'position')
            args={}
            if name=='frogtrader':
                args.update(settings=BotSettings(**metadata['settings']),paper_limit={**metadata['limits'],'side':side},
                            quote_reader=quote,tape_reader=tape)
            with redirect_stdout(StringIO()):
                sim=_run(name,[symbol],start,end,100000,5,0,market_rows={symbol:market},unit_quantity=2,
                    count_at=None if mode=='original' else count_at,count_exits=mode!='original',
                    count_adds=mode not in ('original','pc_exit','reversal_warning_exit'),**args)
            assert not sim['brokerOrdersSubmitted']
            first=next(((f['session'],f['side'],f['quantity'],f['price']) for f in sim['fills']),None)
            if mode=='original':opening=first
            assert opening==first,(name,mode,opening,first)
            data=metric(sim)
            data['missingQuoteDecisions']=sum(r.get('orderStatus')=='historical_quote_unavailable' for r in sim['decisions'])
            lanes[mode]=data
        results[key]=lanes
    result['results'][symbol]=dict(window=[start,end],quality=dict(scores),bots=results,
            forecasts=recorded[-1],warnings_scope='Native terminal reversal diagnosis, not part of routine candle Count' if reversal else None)
    (Q/f'{run}-bot-replays.json').write_text(json.dumps(result,default=str,allow_nan=False,separators=(',',':')),encoding='utf8')
    print(symbol,run,sum(len(x) for x in results.values()),'simulated replays',dict(scores),flush=True)

