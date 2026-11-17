"""Finite offline ablation backtest. Never places broker orders."""
# Entity: Trading
# Relationship: Evaluates fixed historical model and indicator combinations through existing chart-context calculations with frozen observations, delayed bar-price fills and explicit costs.

import argparse
from collections import defaultdict
from dataclasses import asdict
import importlib.util
import json
import math
from pathlib import Path

spec=importlib.util.spec_from_file_location('study',Path(__file__).with_name('trading-forecast-study.py'))
study=importlib.util.module_from_spec(spec); spec.loader.exec_module(study)
from app.python_models import trading_chart_context as context
from app.python_models.alpaca_market_data import get_historical_bars,AlpacaInstrumentRef,HistoricalBars,MarketBar

CURRENT={'1Hour':4,'2Hour':4,'4Hour':4,'1Day':5,'1Week':4}


def prepare_context(out):
    windows=study.read(out/'windows.json'); sources={}
    # One bounded frozen source per symbol/resolution, not one live fetch per trial.
    for symbol in study.SYMBOLS:
        requirements={}
        for tf in study.FRAMES:
            for w in windows[tf]:
                history=study.completed_history(str(out),symbol,tf,w['cutoff'])[-48:]
                if len(history)==48:
                    resolution=context.PROFILE_TIMEFRAME[tf]
                    start=study._timestamp(history[0]['timestamp']); end=study._timestamp(w['cutoff'])
                    old=requirements.get(resolution,(start,end))
                    requirements[resolution]=(min(old[0],start),max(old[1],end))
        # Native monthly observations are required for weekly higher-timeframe extrema.
        requirements['1Month']=(study._timestamp(windows['1Week'][0]['cutoff'])-study.pd.Timedelta(days=100),study._timestamp(study.ASOF))
        for resolution,(start,end) in requirements.items():
            path=out/'backtest-sources'/f'{symbol}-{resolution}.json'
            if not path.exists():
                cursor=start; bars=[]; reason=None; fetched=None
                for page_index in range(10):
                    page=get_historical_bars(AlpacaInstrumentRef(symbol),resolution,start=cursor.isoformat(),
                        end=end.isoformat(),limit=1000,feed='iex',sort='asc')
                    fetched=page.fetchedAt
                    if page.status not in ('available','empty') or page.diagnostics:
                        reason=page.diagnostics or page.status; break
                    bars.extend(asdict(b) for b in page.bars)
                    if not page.truncated: break
                    if not page.bars: reason='Truncated empty page'; break
                    cursor=study._timestamp(page.bars[-1].timestamp)+study.pd.Timedelta(microseconds=1)
                else: reason='Source exceeded10000-bar bound'
                payload=dict(symbol=symbol,timeframe=resolution,start=start.isoformat(),end=end.isoformat(),bars=bars,
                    fetchedAt=fetched,reason=reason,feed='iex',adjustment='raw')
                payload['hash']=study.digest(payload); study.write_new(path,payload)
            sources[symbol,resolution]=study.read(path)
        print(f'Frozen backtest sources {symbol}',flush=True)
    real_reader=context.get_historical_bars
    def frozen_reader(instrument,resolution,*,start,end,limit,feed,sort):
        source=sources[instrument.symbol,resolution]
        rows=[b for b in source['bars'] if study._timestamp(start)<=study._timestamp(b['timestamp'])<=study._timestamp(end)]
        return HistoricalBars('alpaca',feed,instrument.symbol,resolution,'available',source['fetchedAt'],
            bars=[MarketBar(**b) for b in rows[:limit]],diagnostics=source['reason'],truncated=len(rows)>limit)
    context.get_historical_bars=frozen_reader
    try:
        for symbol in study.SYMBOLS:
            for tf in study.FRAMES:
                for w in windows[tf]:
                    path=out/'backtest-context'/f'{symbol}-{w["id"]}.json'
                    if path.exists(): continue
                    before=study.completed_history(str(out),symbol,tf,w['cutoff'])
                    def higher(interval,at):
                        if interval=='1Month':
                            source=sources[symbol,interval]
                            bars=HistoricalBars('alpaca','iex',symbol,interval,'available',source['fetchedAt'],bars=[MarketBar(**b) for b in source['bars']],diagnostics=source['reason'])
                            rows,_=study._prepare_history(bars,study._timestamp(at),400,require_full_window=False)
                        else: rows=study.completed_history(str(out),symbol,interval,at)
                        return dict(history=rows)
                    if not before: result=dict(status='unavailable',reason='No completed history')
                    else:
                        result=context.read_chart_context(before[-400:],symbol,tf,'iex',higher,
                            current_window=CURRENT[tf],higher_window=1,profile_window=48)
                    study.write_new(path,dict(symbol=symbol,timeframe=tf,window=w['id'],cutoff=w['cutoff'],context=result,
                        currentBars=CURRENT[tf],higherBars=1,profileBars=48,
                        provenance='Existing numerical owner; frozen lower-source adapter, no future rows admitted. Source defaults fixed for this experiment, not inferred user preferences.'))
                print(f'Backtest context complete {symbol} {tf}',flush=True)
    finally: context.get_historical_bars=real_reader


def simulate(actual,cutoff,latency,admitted,weights,cost_bps,actual_st):
    eligible=[i for i,b in enumerate(actual) if study._timestamp(b['timestamp'])>study._timestamp(cutoff)+study.pd.Timedelta(seconds=latency)]
    if not admitted or not eligible: return dict(traded=False,returnFraction=0.,reason='Signal flat' if not admitted else 'No executable next bar in horizon')
    entry=eligible[0]; exit_index=len(actual)-1; exit_price=actual[-1]['close']; exit_time=actual[-1]['availableAfter']; exit_at_open=False
    # A realized reversal can only trigger a later opening, not its own close/open.
    for i in range(entry,len(actual)-1):
        if actual_st[i]['direction']=='down':
            later=[j for j in range(i+1,len(actual)) if study._timestamp(actual[j]['timestamp'])>study._timestamp(actual[i]['availableAfter'])]
            if later: exit_index=later[0]; exit_price=actual[exit_index]['open']; exit_time=actual[exit_index]['timestamp']; exit_at_open=True; break
    cash=1.; shares=0.; turnover=0.
    for i in range(entry,exit_index+1):
        if i==exit_index and exit_at_open and i>entry: break
        price=actual[i]['open']; weight=weights[i]
        if not 0<=weight<=1: raise ValueError('Paper exposure must be unlevered and nonnegative')
        cost=max(.01 if price>=1 else .0001,price*cost_bps/10000)/price if cost_bps else 0
        asset_value=shares*price; wealth=cash+asset_value
        desired_change=weight*wealth-asset_value
        # Solve target exposure after the transaction fee. Market moves change
        # actual exposure even when the requested target weight is unchanged.
        change=desired_change/(1+weight*cost if desired_change>=0 else 1-weight*cost)
        cash-=change+abs(change)*cost
        shares+=change/price
        turnover+=abs(change)
    exit_cost=max(.01 if exit_price>=1 else .0001,exit_price*cost_bps/10000)/exit_price if cost_bps else 0
    liquidation=shares*exit_price
    equity=cash+liquidation*(1-exit_cost); turnover+=liquidation
    return dict(traded=turnover>0,returnFraction=equity-1,entryIndex=entry,entryTimestamp=actual[entry]['timestamp'],entryPrice=actual[entry]['open'],
        exitTimestamp=exit_time,exitPrice=exit_price,turnover=turnover,
        fillBasis='Delayed observed bar opens; scheduled horizon-end close. Price-only proxies, not executable broker fills.')


def score(out):
    protocol=dict(version='offline-ablation-v2',position='Long/flat, no leverage; isolated nonoverlapping windows per ticker/frame, not one combined portfolio.',
        entry='First target bar start strictly later than cutoff plus sum of saved Kronos and Chronos runtime; same latency for every variant. Host pauses are retained, not trimmed.',
        exit='Next eligible opening after realized Supertrend down, otherwise predeclared horizon-end close. No intrabar stops or invented event order.',
        costsBpsPerLeg=[0,10,25],primaryCost='10bps per leg or one quote tick, whichever is larger. Assumption, not measured bid/ask.',
        garchWeight='min(1,sqrt(precutoff constant variance / per-step forecast variance)); rebalance turnover charged.',
        accounting='Explicit cash and shares; fee-aware target sizing; price-drifted exposure rebalanced and charged; actual asset value liquidated at exit.',
        limitations='Retrospective raw IEX price-only bars; no dividends, financing, tax, actual fills or continuous-equity claim. Strategy rules introduced after development inspection, so development is exploratory.',
        liveOrders=False)
    if not (out/'paper-protocol-v2.json').exists(): study.write_new(out/'paper-protocol-v2.json',protocol)
    else: assert study.read(out/'paper-protocol-v2.json')==protocol
    results=[]
    for path in sorted((out/'trials').glob('*.json')):
        r=study.read(path)
        if r['arm']!='fixed' or r['configuration']['model_variant']!='small' or not r.get('actual'): continue
        bp=out/'bolt'/f'{r["symbol"]}-{r["window"]}.json'
        if not bp.exists(): continue
        bolt=study.read(bp); m=r['metrics']; record=r['record']; actual=r['actual']; history=r['indicatorHistory']
        st=context.supertrend(history,forecast_rows=actual); projected=context.supertrend(history,forecast_rows=record.get('chart',{}).get('candles',[]))
        kronos=m['quality']['status']=='available' and (m.get('valid') or {}).get('predictedDirection')==1
        chronos=bolt['status']=='available' and bolt['metrics']['predictedDirection']==1
        projected_up=bool(projected.get('projection')) and projected['projection'][-1]['direction']=='up'
        gates={'always_long':True,'observed_supertrend':st['direction']=='up','kronos_only':kronos,
            'chronos_only':chronos,'two_models':kronos and chronos,'two_models_projected_st':kronos and chronos and projected_up}
        context_path=out/'backtest-context'/f'{r["symbol"]}-{r["window"]}.json'; price_context=study.read(context_path)['context'] if context_path.exists() else {}
        profile=price_context.get('profile',{}); cur=price_context.get('current',{}); upper=price_context.get('higher',{})
        poc=next((x['price'] for x in profile.get('levels',[]) if x['label']=='POC'),None); origin=history[-1]['close']
        if poc is not None: gates['two_models_poc']=kronos and chronos and origin>=poc
        context_ok=cur.get('status')=='available' and upper.get('status')=='available'
        if context_ok:
            resistance=sorted([cur['high'],upper['high']]); support=sorted([cur['low'],upper['low']])
            structure=not(resistance[0]<=origin<=resistance[1]) and origin>=support[0]
            gates['two_models_sr']=kronos and chronos and structure
            if poc is not None: gates['forecast_context_stack']=kronos and chronos and projected_up and origin>=poc and structure
        volatility=study.read(out/'garch'/f'{r["symbol"]}-{r["window"]}.json')
        risk=[min(1.,math.sqrt(volatility['constantVariance']/v)) for v in volatility['forecast']['varianceForecast']] if volatility['status']=='available' else None
        latency=(r.get('seconds') or 0)+(bolt.get('seconds') or 0)
        for name,admit in gates.items():
            for risk_mode,weights in [('fixed',[1.]*len(actual)),('garch',risk)]:
                if weights is None: continue
                for cost in protocol['costsBpsPerLeg']:
                    results.append(dict(case=r['case'],symbol=r['symbol'],timeframe=r['timeframe'],window=r['window'],split=r['split'],
                        strategy=name,risk=risk_mode,costBps=cost,latencySeconds=latency,
                        **simulate(actual,r['cutoff'],latency,admit,weights,cost,st['projection'])))
    import csv
    if results:
        with (out/'paper-trades-v2.csv').open('w',encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for r in results for k in r)));writer.writeheader();writer.writerows(results)
    groups=defaultdict(list)
    for r in results: groups[r['strategy'],r['risk'],r['costBps'],r['split'],r['timeframe']].append(r)
    summary=[dict(strategy=s,risk=r,costBps=c,split=sp,timeframe=tf,scheduled=len(xs),trades=sum(x['traded'] for x in xs),
        meanNetReturnPercent=100*sum(x['returnFraction'] for x in xs)/len(xs),positiveWindows=sum(x['returnFraction']>0 for x in xs))
        for (s,r,c,sp,tf),xs in sorted(groups.items())]
    (out/'paper-backtest-v2.json').write_text(json.dumps(dict(protocol=protocol,summary=summary,records=len(results)),indent=2),encoding='utf-8')
    print(json.dumps(dict(event='paper_backtest',records=len(results),groups=len(summary),brokerOrders=0)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['context','score']);parser.add_argument('--output',default=str(study.ROOT/'outputs/trader-kronos-study-2026-11-15'))
    args=parser.parse_args();out=Path(args.output).resolve()
    prepare_context(out) if args.stage=='context' else score(out)
