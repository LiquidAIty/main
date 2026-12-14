# Entity: Trading
# Relationship: Supplies causal observation windows and recalculated Market Memory to standalone and optimized LumiBot CountTrader replays.
import json
import os
from collections import Counter, defaultdict, deque
from dataclasses import asdict
from math import ceil, fsum
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pandas as pd
import pandas_market_calendars as calendars
from lumibot.backtesting import PandasDataBacktesting
from lumibot.entities import Asset, Data, TradingFee, TradingSlippage

from app.python_models.counttrader import CountTrader, CountTraderSettings, volatility_reduction
from app.python_models.observed_trend import TrendPair
from counttrader_study import load, save

TZ='America/New_York'
FIRST='2025-12-01'
LAST='2026-11-30'


class ExchangeSessionData(PandasDataBacktesting):
    def get_trading_days_pandas(self):
        # A five-minute bar is stamped at its open, including the last bar of the day.
        pcal=super().get_trading_days_pandas()
        if len(pcal):
            schedule=calendars.get_calendar('NYSE').schedule(pcal.index[0].date(),pcal.index[-1].date())
            for day in pcal.index:
                bounds=schedule.loc[str(day.date())]
                pcal.at[day,'market_open']=bounds.market_open.tz_convert(TZ)
                pcal.at[day,'market_close']=bounds.market_close.tz_convert(TZ)
        return pcal


def paper_minute_bars(symbol,session,feed='sip'):
    from dataclasses import asdict
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef,get_historical_bars
    first=pd.Timestamp(session+' 10:00',tz=TZ)
    last=first+pd.Timedelta(minutes=30)
    result=get_historical_bars(AlpacaInstrumentRef(symbol),'1Min',start=first.isoformat(),
                               end=(last-pd.Timedelta(microseconds=1)).isoformat(),feed=feed,limit=30)
    if result.status!='available' or result.truncated or len(result.bars)!=30:
        raise ValueError(f'{symbol} {session}: complete {feed} one-minute execution feed unavailable ({result.status})')
    return [asdict(b) for b in result.bars]


def market_reader(symbol, days):
    """Use the original bars, never the precomputed daily boundary in the saved evidence."""
    from bisect import bisect_right
    from functools import lru_cache
    from app.python_models.quant_backtests import _read_report, harvest_sessions
    from app.python_models.trading_chart_context import market_memory
    root=Path(__file__).resolve().parents[1]
    scope=_read_report(root,'scope.json')
    if symbol not in scope['symbols']:
        raise ValueError('Missing market source for CountTrader.')
    daily=_read_report(root,f'market/{symbol}-daily.json')['rows']
    tape=harvest_sessions(root,symbol,scope['feed'],set(days),daily)
    if not tape:
        raise ValueError('Missing matching five-minute and hourly observations.')
    def window(rows,limit):
        times=[pd.Timestamp(r['availableAfter']).value for r in rows]
        if times!=sorted(set(times)):
            raise ValueError('Unordered or duplicate Market Memory source bars.')
        def prefix(stamp):
            i=bisect_right(times,stamp)
            return rows[max(i-limit,0):i]
        return prefix
    readers=[window(daily,40),window(tape['weeks'],10),window(tape['hours'],32),
             window([b for _,bars in sorted(tape['history'].items()) for b in bars],4800)]
    @lru_cache(maxsize=128)
    def read(when):
        cutoff=pd.Timestamp(when)
        return market_memory(*(reader(cutoff.value) for reader in readers),cutoff.isoformat())
    return read


def observations(days,cfg, *, symbol=None, adaptive=None, period=None, minute_bars=None, simulated_shortable=False):
    history=pd.DataFrame([b for d in days.values() for b in d['bars']]).sort_values('timestamp')
    history.index=pd.to_datetime(history.pop('timestamp'),utc=True).dt.tz_convert(TZ)
    prices=history[['open','high','low','close','volume']].astype(float)
    if prices.index.has_duplicates:
        raise ValueError('Duplicate five-minute bar')
    if cfg.weighting != 'original' and adaptive is None:
        from counttrader_adaptive import prepare_adaptive
        adaptive = prepare_adaptive(symbol, days, cfg, period)
    trend_periods = (5, 15, 30, 60, 240)
    trend_pairs = {minutes: TrendPair(9) for minutes in trend_periods}
    # Population standard deviation; Wilder starts with the first twenty true ranges.
    previous=prices.close.shift()
    tr=pd.concat([prices.high-prices.low,(prices.high-previous).abs(),(prices.low-previous).abs()],axis=1).max(axis=1)
    seeded=tr.copy()
    seeded.iloc[:19]=np.nan
    seeded.iloc[19]=tr.iloc[:20].mean()
    atr=seeded.ewm(alpha=1/20,adjust=False,min_periods=1).mean()
    ratio=2*prices.close.rolling(20).std(ddof=0)/(1.5*atr.replace(0,np.nan))
    releases=(ratio.shift(1)<=1)&(ratio>1)
    expansion=(releases.rolling(6,min_periods=6).max().eq(1))|((ratio>1)&(ratio>ratio.shift()))
    sessions=calendars.get_calendar('NYSE').schedule(min(days),max(days))
    previous_volumes=deque(maxlen=14)
    comparable=defaultdict(lambda:deque(maxlen=20))
    events={}; ranges={}; open_n=cfg.opening_minutes//5
    previous_session_bars=None
    for session,session_data in sorted(days.items()):
        bounds=sessions.loc[session]
        start=bounds.market_open.tz_convert(TZ); end=bounds.market_close.tz_convert(TZ)
        index=pd.date_range(start,end,freq='5min',inclusive='left')
        bars=prices.loc[index]
        n=len(index)
        first=bars.iloc[:open_n]
        vol=float(first.volume.sum())
        rvol=vol/mean(previous_volumes) if len(previous_volumes)==14 and mean(previous_volumes)>0 else None
        previous_volumes.append(vol)
        hi=float(first.high.max()); lo=float(first.low.min())
        up=bool(first.close.iloc[-1]>first.open.iloc[0])
        vwap=((bars.high+bars.low+bars.close)/3*bars.volume).cumsum()/bars.volume.cumsum()
        move=(bars.close/bars.open.shift(5)-1)
        window_vol=bars.volume.rolling(6).sum()
        imbalance=(bars.volume.where(bars.close>=bars.open,-bars.volume)).rolling(6).sum()
        vol_factor,vol_evidence=volatility_reduction(session_data['vol'],cfg.volatility_mode)
        memory=session_data['memory']; predicted=session_data['median']
        opening=float(first.open.iloc[0])
        ranges[session]=dict(cutoff=session_data['cutoff'],count=session_data['count'],median=predicted,
            models=session_data['models'],high=hi,low=lo,openingDirection='up' if up else 'down-or-flat',
            relativeVolume=rvol,openingVolume=vol,open=opening,
            predictedNetAtOpen=predicted-opening-cfg.fee_rate*(predicted+opening) if predicted else None,
            volatility=vol_evidence,tradeZone=memory.get('tradeZone'),closeTime=end.isoformat())
        midpoint_slot=ceil(n/2/(cfg.assessment_minutes/5))*int(cfg.assessment_minutes/5)
        last_slot=n-cfg.deadline_minutes//5
        opens,highs,lows,closes=(bars[col].to_numpy() for col in ('open','high','low','close'))
        vw,moves,volumes,flows=(s.to_numpy() for s in (vwap,move,window_vol,imbalance))
        ratios,expands,released=(s.loc[index].to_numpy() for s in (ratio,expansion,releases))
        trend_by_period = {}
        latest_pressure = {}
        adaptive_day = (adaptive or {}).get(session)
        if adaptive is not None:
            ranges[session]['adaptiveEvidence'] = ({key:value for key,value in adaptive_day.items() if key!='fiveMinute'}
                                                   if adaptive_day else None)
        for i,time in enumerate(index):
            e=events[time]=dict(session=session,open=float(opens[i]),expiry=i==last_slot,pastExpiry=i>last_slot,
                                minutesLeft=5*(n-i),minutesElapsed=5*i,sessionMinutes=5*n)
            if adaptive is not None and i:
                elapsed = i*5
                for minutes, pair in trend_pairs.items():
                    if elapsed % minutes == 0:
                        reading = pair.observe(float(closes[i-1]))
                        if reading is not None:
                            trend_by_period[minutes] = reading[2]
                periods_ready = [minutes for minutes in trend_by_period if minutes <= elapsed]
                e.update(adaptive=adaptive_day, trendDirection=trend_by_period[max(periods_ready)] if periods_ready else None)
                if cfg.five_minute_references and adaptive_day:
                    references = adaptive_day['fiveMinute'].get(int(time.timestamp()))
                    if references:
                        e.update(fiveMinuteReferences=references,trendDirection=references['trendDirection'])
            if i<=open_n and not (adaptive_day and i==open_n):continue
            hist=comparable[i]
            strong_move=strong_vol=False; p_move=p_vol=None
            if i>=6 and len(hist)==20:
                p_move,p_vol=map(float,np.percentile(hist,75,axis=0))
                strong_move=bool(moves[i-1]>max(0.,p_move));strong_vol=bool(volumes[i-1]>p_vol)
            if i>=6:hist.append((float(moves[i-1]),float(volumes[i-1])))
            ratio_now=ratios[i-1]
            pressure_at_bar = session_data['pressure'].get(time.tz_convert('UTC').isoformat())
            if pressure_at_bar is not None:
                latest_pressure = pressure_at_bar
            e.update(vwap=float(vw[i-1]),previousHigh=float(highs[i-1]),previousLow=float(lows[i-1]),close=float(closes[i-1]),
                rangeHigh=hi,rangeLow=lo,openingUp=up,rvol=rvol,
                breakout=bool(closes[i-2]<=hi<closes[i-1]),
                opposite=bool(closes[i-2]>=lo>closes[i-1]),
                count=session_data['count'],median=predicted,volFactor=vol_factor,vol=vol_evidence,
                tradeZone=memory.get('tradeZone'),atr=memory.get('atr'),assess=(i*5)%cfg.assessment_minutes==0,
                midpoint=i==midpoint_slot,strongMove=strong_move,strongVolume=strong_vol,
                flow=float(flows[i-1]) if i>=6 else 0.,
                expansion=bool(expands[i-1]),
                window=dict(expansion=bool(expands[i-1]),estimatedDirectionalVolume=float(flows[i-1]) if i>=6 else None,
                    priceMove=float(moves[i-1]) if i>=6 else None,
                    volume=float(volumes[i-1]) if i>=6 else None,prior75Move=p_move,
                    prior75Volume=p_vol,expansionRatio=float(ratio_now) if pd.notna(ratio_now) else None,
                    squeezeReleased=bool(released[i-1])),
                pressure=latest_pressure if adaptive is not None else pressure_at_bar or {})
            if cfg.short_opening_scalp:
                e['hourlyTrend']=trend_by_period.get(60)
                elapsed=i*5
                if adaptive_day and 30<=elapsed<=60:
                    at=int(time.timestamp())
                    stats=adaptive_day.get('scalpStatistics',{}).get(at,{})
                    e.update(openingConviction=adaptive_day.get('openingConviction',{}),scalpStatistics=stats,
                        pullbackEvidence=adaptive_day.get('pullbackEvidence',{}).get(at,{}),
                        shortable=session_data.get('shortable') is True or simulated_shortable,
                        scalpConvictionValid=not (i>=2 and max(closes[i-2:i])<min(lows[:6]) and closes[i-1]<vw[i-1]
                                                  and (stats.get('macdDirection') or 0)<0))
                if not adaptive_day or elapsed < 60 or time >= end-pd.Timedelta(minutes=cfg.deadline_minutes):
                    continue
                from app.python_models.native_intraday_rules import session_strategy_evidence
                rows=session_data['bars']
                earlier=previous_session_bars
                previous_bounds=(dict(high=max(b['high'] for b in earlier),low=min(b['low'] for b in earlier)) if earlier else None)
                if not elapsed%30 and elapsed<=240:
                    e['sessionBots']=session_strategy_evidence(rows[:i],previous_bounds)
                e['middayTrend']=trend_by_period.get(30)
                if 60<=elapsed<240:
                    path=next((row for row in adaptive_day.get('middayPath',[])
                               if pd.Timestamp(row['timestamp'])<=time<pd.Timestamp(row['availableAfter'])),None)
                    check=next((row for row in adaptive_day.get('middayChecks',[])
                                if pd.Timestamp(row['timestamp'])<=time<pd.Timestamp(row['target']) and path
                                and pd.Timestamp(row['target'])==pd.Timestamp(path['availableAfter'])),None)
                    if path and check:
                        weights={name:max(0.,2*a-1) for name,a in check.get('trailing64Accuracy',{}).items()}
                        directional=sum(check['signals'][name]*w for name,w in weights.items()) if weights else sum(check['signals'].values())
                        e['middayReview']=dict(issuedAt=adaptive_day['middayIssuedAt'],target=check['target'],
                            timeframe='30Min',horizon=6,forecastClose=path['close'],directions=check['signals'],
                            directionalWeights=weights,directionalScore=directional,calibrationSamples=check.get('calibrationSamples',{}),
                            directionalIssuedAt=check['timestamp'],fiveHourlyContextAvailable=len(adaptive_day.get('hourlyPath',[]))==5)
                        trend=e['middayTrend'];count=session_data['count']
                        boundary=float(min(lows[i-6:i]))
                        if (not elapsed%30 and trend==1 and count is not None and count>0 and e['close']>boundary
                                and directional>0 and path['close']>e['open']
                                and e['close']>e['vwap'] and predicted is not None and predicted>e['open']):
                            e['middayOpportunity']=dict(count=count,forecastWeighting='saved',validationVotes=check['signals'],
                                volatility=session_data.get('vol',{}),rangeHigh=float(max(highs[i-6:i])),rangeLow=float(min(lows[i-6:i])),
                                opening=dict(side=trend,time=int(time.timestamp()),boundary=boundary,
                                             continuation=e['middayReview'],confidenceCount='validated',
                                             checks=['completed half-hour trend','VWAP','six half-hour Kronos candles','directional models']))
                if 240<=elapsed<300 and elapsed%15==0:
                    runner_trend=trend_by_period.get(15)
                    count=session_data['count']
                    check=next((r for r in adaptive_day.get('hourlyChecks',[])
                               if pd.Timestamp(r['timestamp'])<=time<pd.Timestamp(r['target'])),None)
                    context=next((r for r in adaptive_day.get('hourlyPath',[]) if check and pd.Timestamp(r['timestamp'])<=time and
                                  pd.Timestamp(r['availableAfter'])==pd.Timestamp(check['target'])),None)
                    e['runnerReview']=dict(qualified=bool(runner_trend==1 and count is not None and count>0 and e['close']>e['vwap']
                        and closes[i-1]>opens[i-3] and predicted is not None and predicted>e['open']
                        and context and context['close']>e['open'] and sum(check['signals'].values())>0),
                        observedAt=time.isoformat(),timeframe='15Min',support=float(min(lows[i-3:i])),
                        contextTimeframe='1Hour' if context else None,contextTarget=check['target'] if context else None)
        previous_session_bars=session_data['bars']
    # Five-minute features stay frozen until the next completed candle. Sub-bar execution
    # uses only supplied real minute opens and their observed order on the exchange clock.
    if minute_bars is not None and cfg.short_opening_scalp:
        for session,rows in minute_bars.items():
            start=pd.Timestamp(session+' 10:00',tz=TZ)
            expected=pd.date_range(start,start+pd.Timedelta(minutes=30),freq='min',inclusive='left')
            minute=pd.DataFrame(rows)
            minute.index=pd.to_datetime(minute.pop('timestamp'),utc=True).dt.tz_convert(TZ)
            if not minute.index.equals(expected):
                raise ValueError('Genuine execution feed must cover all thirty ordered one-minute openings')
            aggregate=minute.resample('5min').agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum'})
            if not np.allclose(prices.loc[aggregate.index,aggregate.columns],aggregate,rtol=0,atol=.00011):
                raise ValueError('Minute tape conflicts with the corresponding genuine five-minute market candles')
            for at,bar in minute.iterrows():
                key=at.floor('5min')
                if key not in events or not bar.low<=min(bar.open,bar.close)<=max(bar.open,bar.close)<=bar.high:
                    raise ValueError('Invalid sub-bar observation')
                e=events[key]; offset=at.minute%5
                events[at]=dict(e,open=float(bar.open),minutesElapsed=e['minutesElapsed']+offset,
                                minutesLeft=e['minutesLeft']-offset)
            prices=prices.drop(index=expected.intersection(prices.index))
            prices=pd.concat([prices,minute[prices.columns]]).sort_index()
    return prices,events,ranges


def short_sessions(events,sessions,cfg):
    selected=[d for d in sessions if '2026-09-28'<=d<='2026-10-02']
    if len(selected)!=5:
        raise ValueError('The requested five-session USO window is incomplete')
    return selected,dict(method='owner-selected high-volume functional week',focus='2026-10-02')


def summarize(receipt):
    trades=receipt['trades'];fills=receipt['fills']; equity=receipt['equity']
    wins=[t['net'] for t in trades if t['net']>0];losses=[t['net'] for t in trades if t['net']<0]
    peak=100000.; dd=0.; peak_dollars=0.; by_day=defaultdict(float)
    for row in equity:
        peak=max(peak,row['equity']);dd=max(dd,1-row['equity']/peak);peak_dollars=max(peak_dollars,peak-row['equity'])
    for t in trades: by_day[t['session']]+=t['net']
    groups=defaultdict(list)
    for d in receipt['decisions']:
        if d['stage']!='originating' or not d['breakout']:continue
        day=receipt['days'][d['session']]
        price=d['sizing']['price'];close=day['actualClose']
        r=(d.get('direction',1)*(close-price)-receipt['settings']['fee_rate']*(price+close))/price
        d['outcomeAtCloseNetReturn']=r
        for name,qualifies in dict(ordinaryORB=True,count=d['gates']['countPositive'],
                median=d['gates']['positiveReward'],relativeVolume=d['gates']['relativeVolume'],
                garchReduction=d['vol']['garch.variance']['factor']<1,gjrReduction=d['vol']['gjr.variance']['factor']<1,
                momentum=d['gates']['aboveVWAP'],squeeze=d['window'].get('expansion'),
                accepted=d['accepted']).items():
            groups[name,bool(qualifies)].append(r)
    stages=defaultdict(list)
    for t in trades:
        for name,n in t['stageNet'].items():stages[name].append(n)
    exposure=[p['invested'] for p in equity if not p.get('afterExpiry')]
    avg=mean(exposure);pnl=receipt['endingEquity']-100000
    capital_days = fsum(b['quantity']*b['price']*(pd.Timestamp(t['exit']['time']) -
        pd.Timestamp(b['time'])).total_seconds()/86400 for t in trades for b in t['buys'])
    episodes=[a['net'] for a in receipt.get('assignments',[]) if a['status']=='closed']
    episode_nets=episodes if receipt['settings'].get('short_opening_scalp') else [t['net'] for t in trades]
    loss_adjusted=fsum(max(0.,n)+2*min(0.,n) for n in episode_nets)
    return dict(startingCapital=100000.,endingEquity=receipt['endingEquity'],netProfit=pnl,returnFraction=pnl/100000,
        lossAdjustedUtility=loss_adjusted, capitalDays=capital_days,
        lossAdjustedEfficiency=loss_adjusted/capital_days if capital_days>0 else None,completedEpisodes=len(episode_nets),
        executionCostBasis='Broker fill prices and configured commissions. No historical spread or additional slippage inferred.',
        netPerCapitalDay=pnl/capital_days if capital_days else None,
        maxDrawdown=dd,maxDrawdownDollars=peak_dollars,drawdownSampling='regular five-minute execution openings and end-of-session flat valuation',
        grossProfits=fsum(wins),grossLosses=fsum(losses),grossDefinition='winning and losing completed trades after fees',
        profitFactor=-fsum(wins)/fsum(losses) if losses else None,trades=len(trades),wins=len(wins),losses=len(losses),
        winRate=len(wins)/len(trades) if trades else None,averageWinner=mean(wins) if wins else None,
        averageLoser=mean(losses) if losses else None,averageRealizedR=mean(t['realizedR'] for t in trades) if trades else None,
        worstDailyLoss=min([0.,*by_day.values()]),worstTradeLoss=min([0.,*losses]),
        fees=fsum(f['fee'] for f in fills),riskBreaches=sum(t['breach']>1e-7 for t in trades),
        peakInvestedCapital=max([0.,*exposure,*[sum(b['quantity']*b['price'] for b in t['buys']) for t in trades]]),
        averageInvestedCapital=avg,netPerAverageInvestedDollar=pnl/avg if avg else None,
        entryStageNet={k:dict(fills=len(v),net=fsum(v)) for k,v in stages.items()},
        exits=dict(Counter(t['exit']['stage'] for t in trades)),
        conditionalSignalOutcomes={f'{k}:{v}':dict(n=len(a),positive=sum(x>0 for x in a),meanNetReturnToClose=mean(a))
            for (k,v),a in groups.items()})


def run(symbol,out,mode,config=None,prepared=None,period=(FIRST,LAST),*,minute_bars=None,simulated_shortable=False,write_result=True):
    cfg=config or CountTraderSettings()
    if prepared is None:
        days=load(out/f'{symbol}-evidence.json.gz')['days']
        if minute_bars=='alpaca':
            minute_bars={d:paper_minute_bars(symbol,d) for d in sorted(days) if period[0]<=d<=period[1]}
        prices,events,ranges=observations(days,cfg,symbol=symbol,period=period,minute_bars=minute_bars,simulated_shortable=simulated_shortable)
    else:
        days,prices,events,ranges=prepared
    sessions=sorted(day for day in days if period[0]<=day<=period[1])
    selection=None
    if mode=='short':
        sessions,selection=short_sessions(events,sessions,cfg)
    start=sessions[0];last=sessions[-1]
    begin=pd.Timestamp(start,tz=TZ).to_pydatetime()
    finish=(pd.Timestamp(last,tz=TZ)+pd.Timedelta(days=1)).to_pydatetime()
    receipt=dict(symbol=symbol,engine='LumiBot',mode=mode,selection=selection,period=[start,last],
        settings=asdict(cfg)|{'effectiveExitMinutesBeforeClose':cfg.deadline_minutes,
                              'forecast_weighting':'saved-fitness-7',
                              'market_weighting_version':'recent-accuracy-plus-boost',
                              'opening_entry_deadline_minutes':cfg.opening_window_minutes if cfg.weighting!='original' else None}
                           |({'scalp_sizing_effective':'maximum risk-limited sleeve tranche','midday_forecast_bars':6,'middayTimeframe':'30Min','middayIssuedAtET':'10:30',
                              'middayHarvestET':'13:30','runnerReviewTimeframe':'15Min','runnerCutoffET':'14:30'}
                              if cfg.short_opening_scalp else {}),
        fills=[],sessions=[],equity=[],decisions=[],trades=[],exceptionalAssessments=[],
        executionObservations='chronological observed minute opens' if minute_bars else 'five-minute boundary opens; no intrabar touch sequence inferred',
        paperShortEligibilityAssumed=simulated_shortable,
        days={day:dict(ranges[day],actualClose=float(days[day]['bars'][-1]['close'])) for day in sessions})
    asset=Asset(symbol,asset_type='stock')
    feed=Data(asset,prices.loc[start:last].copy(),timestep='minute')
    tick=perf_counter()
    print(f'Launching {mode} {symbol} {start} through {last}, PID {os.getpid()}',flush=True)
    with TemporaryDirectory() as scratch:
        folder=Path(scratch)
        active_events={t:v for t,v in events.items() if start<=v['session']<=last}
        _,strategy=CountTrader.run_backtest(ExchangeSessionData,begin,finish,pandas_data={asset:feed},
            parameters=dict(symbol=symbol,observations=active_events,config=cfg,receipt=receipt,
                            memory_at=market_reader(symbol,days)),budget=100000,
            benchmark_asset=None,risk_free_rate=0,auto_adjust=False,
            buy_trading_fees=[TradingFee(percent_fee=cfg.fee_rate)],sell_trading_fees=[TradingFee(percent_fee=cfg.fee_rate)],
            buy_trading_slippages=[TradingSlippage(amount=0)],sell_trading_slippages=[TradingSlippage(amount=0)],
            show_plot=False,show_tearsheet=False,save_tearsheet=False,show_indicators=False,show_progress_bar=False,
            quiet_logs=True,save_logfile=False,save_stats_file=False,logfile='',trades_file=str(folder/'trades.csv'),
            settings_file=str(folder/'settings.json'),plot_file_html=str(folder/'plot.html'), indicators_file=str(folder/'indicators.html'))
        receipt=strategy.receipt
        receipt['endingEquity']=float(strategy.get_portfolio_value())
        receipt['endingCash']=float(strategy.get_cash())
        receipt['endingQuantity']=strategy.quantity()
        strategy.broker.export_trade_events_to_csv(str(folder/'orders.csv'))
        receipt['brokerEvents']=pd.read_csv(folder/'orders.csv').to_dict('records') if (folder/'orders.csv').stat().st_size>2 else []
        receipt['brokerEvents']=json.loads(pd.DataFrame(receipt['brokerEvents']).to_json(orient='records'))
    if receipt['sessions']!=sessions or receipt['endingQuantity']!=0:
        raise ValueError(f'Incomplete sessions or surviving exposure: {len(receipt["sessions"])} of {len(sessions)}, {receipt["endingQuantity"]} shares')
    if receipt.get('flatAtCutoff',[])!=sessions:
        raise ValueError('Missing scheduled end-of-session liquidation assessment')
    receipt['seconds']=perf_counter()-tick
    receipt['summary']=summarize(receipt)
    if cfg.short_opening_scalp:
        if any(episode['status']!='closed' for episode in receipt.get('assignments',[])):
            raise ValueError('Incomplete one-trade assignment')
        if abs(fsum(a['net'] for a in receipt.get('assignments',[]))-receipt['summary']['netProfit'])>.02:
            raise ValueError('Assigned trades differ from flat broker equity')
        intervals = [(pd.Timestamp(a['exitTime'])-pd.Timestamp(a['entryTime'])).total_seconds()/3600
                     for a in receipt.get('assignments',[])]
        measured = [hours for hours in intervals if hours>0]
        if measured:
            receipt['summary'].update(averageHoldingHours=mean(measured),
                holdingHours=dict(samples=len(measured),unresolved=len(intervals)-len(measured),
                                  minimum=min(measured),median=median(measured),maximum=max(measured)))
    if abs(receipt['summary']['netProfit']-sum(t['net'] for t in receipt['trades']))>.02:
        raise ValueError('Trade fill net and final flat broker equity differ')
    if write_result:
        save(out/f'{symbol}-{mode}.json.gz',receipt)
    print(json.dumps(dict(symbol=symbol,mode=mode,seconds=receipt['seconds'],selection=selection,
        summary={k:receipt['summary'][k] for k in ('trades','netProfit','fees','exits','maxDrawdown','endingEquity')})),flush=True)
    if mode=='short' and not receipt['trades']:
        raise ValueError('Short sample did not exercise entry and liquidation')
    if write_result:
        publish(receipt,out)
    return receipt


def publish(receipt,out):
    """Publish a compact completed result only after the broker receipt exists."""
    import gzip
    from collections import defaultdict
    root=Path(__file__).resolve().parent.parent
    symbol=receipt['symbol'];mode=receipt['mode']; sessions=receipt['sessions']
    source=out/f'{symbol}-forecast.json.gz'
    if not source.is_file() and symbol=='USO':
        source=root.parent/'tmp/USO_TRIX_FinalMedianReward_20261209/inputs/USO-shared-count-cutoffs.json.gz'
    forecasts=load(source)
    roster=[*forecasts['modelRoster'],'garch.variance','gjr.variance']
    by_cutoff={v['cutoff']:day for day,v in receipt['days'].items()}
    complete=defaultdict(set)
    for model in roster:
        with (root/'forecasts'/f'{symbol}-{model}.jsonl').open(encoding='utf8') as stream:
            for line in stream:
                r=json.loads(line);day=by_cutoff.get(r.get('cutoff'))
                if (day and r.get('status')=='complete' and r.get('symbol')==symbol and
                    r.get('component')==model and r.get('timeframe')=='1Day' and r.get('horizon')==1 and
                    (r.get('targets') or [''])[0][:10]==day):
                    complete[day].add(model)
    directory=root/'counttrader'/symbol/mode
    directory.mkdir(parents=True,exist_ok=True)
    rows=[]; prior=100000.
    equity_by_day=defaultdict(list)
    for point in receipt['equity']:equity_by_day[point['time'][:10]].append(point)
    trades_by_day=defaultdict(list)
    for trade in receipt['trades']:trades_by_day[trade['session']].append(trade)
    for day in sessions:
        points=equity_by_day[day]
        # All study campaigns close daily. The last intrabar mark can precede the sell fee.
        closing=prior+fsum(t['net'] for t in trades_by_day[day])
        capital_days=fsum(b['quantity']*b['price']*(pd.Timestamp(t['exit']['time'])-
            pd.Timestamp(b['time'])).total_seconds()/86400 for t in trades_by_day[day] for b in t['buys'])
        rows.append(dict(session=day,equity=closing,startingEquity=prior,exposure=max(p['invested'] for p in points),
            capitalDays=capital_days,models=len(complete[day])))
        prior=closing
    if abs(prior-receipt['endingEquity'])>.02:
        raise ValueError('Published daily flat equity differs from the completed broker receipt')
    fills=[dict(id=i,orderId=f['order'],timestamp=f['time'],session=f['time'][:10],symbol=symbol,
        side=f.get('side','buy' if f['stage'] in ('originating','count-amplification','exceptional') else 'sell'),
        price=f['price'],quantity=f['quantity'],tradeCost=f['fee'],reason=f['stage'])
        for i,f in enumerate(receipt['fills'])]
    counts = {day: forecasts['fitness7Counts'].get(receipt['days'][day]['cutoff']) for day in sessions}
    save(directory/'replay.json.gz',dict(fills=fills,counts=counts,decisions=receipt['decisions'],roster=roster,
                                        assignments=receipt.get('assignments',[])))
    manifest=dict(symbol=symbol,mode=mode,settings=receipt['settings'],period=receipt['period'],summary=receipt['summary'],sessions=sessions,daily=rows,
                  modelsExpected=len(roster),defaultDay=receipt['trades'][-1]['session'] if receipt['trades'] else sessions[-1])
    temp=directory/'index.partial'
    temp.write_text(json.dumps(manifest,allow_nan=False),encoding='utf8')
    temp.replace(directory/'index.json')

