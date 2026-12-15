# Entity: Trading
# Relationship: Runs the published Stocks in Play opening-breakout control through LumiBot on archived ETF sessions.
import gzip
import json
import os
import sys
from datetime import datetime
from math import floor
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory
from time import perf_counter

import pandas as pd
import psutil
from lumibot.entities import Asset, Data, TradingFee, TradingSlippage
from app.python_models.counttrader import CountTrader, CountTraderSettings
from app.python_models.trading_backtest import _limit_stock_buy_fills
from counttrader_replay import ExchangeSessionData,TZ,publish,summarize
from counttrader_study import load,save

MODE='reference-20260909-20261130'
FIRST='2026-09-09'; LAST='2026-11-30'
ROOT=Path(__file__).resolve().parents[1]


def native_order(setup, cash, risk_budget, all_in=False):
    """Stocks in Play, long lane. Use only the completed range and prior daily observations."""
    high=setup['high']
    distance=.1*setup['atr14']
    capacity=floor(cash/(high*1.0005))
    shares=capacity if all_in else min(capacity,floor(risk_budget/distance)) if distance>0 else 0
    gates=dict(positiveOpening=setup['openingDirection']=='up',price5=setup['open']>5,
               avgVolume1M=setup['averageDailyVolume14']>=1e6,atr50c=setup['atr14']>.50,
               relativeVolume=setup['relativeVolume'] is not None and setup['relativeVolume']>=1,cash=shares>0)
    return shares,distance,gates


class ORBReference(CountTrader):
    def initialize(self,symbol,observations,config,receipt):
        super().initialize(symbol,observations,config,receipt)
        self.direction,self.entry_side,self.exit_side=1,'buy','sell'
        self.entry=None
        self.stop_distance=None
        _limit_stock_buy_fills(self.broker,[])

    def on_filled_order(self,position,order,price,quantity,multiplier):
        if order.is_buy_order():
            self.initial_stop=self.stop=float(price)-self.stop_distance
            if self.receipt['settings'].get('allIn'):
                self.risk_budget=float(quantity)*(self.stop_distance+.0005*(float(price)+self.stop))
        super().on_filled_order(position,order,price,quantity,multiplier)
        if order.is_buy_order():
            self.protect()

    def on_trading_iteration(self):
        now=self.get_datetime()
        bar=self.observations.get(now)
        if not bar:return
        day=bar['session']; price=bar['open']
        if self.day!=day:
            if self.quantity() or (self.entry and self.entry.is_active()):
                raise RuntimeError(f'Position or working entry survived {self.day}')
            self.day=day;self.entry=None;self.buys=[];self.protection=None;self.stop=None
            self.consumed_loss=0.;self.risk_budget=.01*float(self.get_portfolio_value())
            self.receipt['sessions'].append(day)
            if len(self.receipt['sessions']) in (1,30,58):
                print(self.symbol,day,'session',len(self.receipt['sessions']),flush=True)
        self.snapshot(now,price)
        if bar['expiry']:
            if self.entry and self.entry.is_active():
                self.cancel_order(self.entry)
                self._executor.process_queue(skip_first_iteration_events=False)
            if self.quantity() and price<=self.stop:
                self.broker.process_pending_orders(strategy=self)
                self._executor.process_queue(skip_first_iteration_events=False)
            if self.quantity():self.market_order(self.quantity(),'sell','session-expiration',price)
            if self.quantity() or (self.entry and self.entry.is_active()):
                raise RuntimeError('Expiry left open inventory or entry')
            self.receipt.setdefault('flatAtCutoff',[]).append(day)
            self.snapshot(now,price)
            return
        if bar['arm'] and self.entry is None:
            setup=self.receipt['days'][day]
            high=setup['high']
            shares,self.stop_distance,gates=native_order(setup,float(self.get_cash()),self.risk_budget,
                                                         self.receipt['settings'].get('allIn',False))
            if self.receipt.get('experiment'):
                shares,gates=self.research_entry(setup,shares,gates)
            self.receipt['decisions'].append(dict(session=day,time=now.isoformat(),gates=gates,stopTrigger=high,
                      intendedShares=shares,stopDistance=self.stop_distance,submitted=all(gates.values())))
            if all(gates.values()):
                self.entry=self.place(shares,'buy','originating',stop_price=high)
        if self.entry and self.entry.is_active():
            # Only the broker sees the current high/low when matching the resting buy stop.
            # If both levels are touched, give the new protective stop the same bar.
            self.broker.process_pending_orders(strategy=self)
            self._executor.process_queue(skip_first_iteration_events=False)


def run(symbol,out,*,all_in=False,period=(FIRST,LAST),opening_minutes=5,
        experiment=None,strategy_type=ORBReference,output=None):
    tick=perf_counter()
    evidence=load(out/f'{symbol}-evidence.json.gz')['days']
    daily=json.loads((ROOT/f'market/{symbol}-daily.json').read_bytes())['rows']
    market=pd.DataFrame(daily).set_index('session')
    prev=market.close.shift()
    tr=pd.concat([market.high-market.low,(market.high-prev).abs(),(market.low-prev).abs()],axis=1).max(axis=1)
    atr=tr.rolling(14).mean().shift(); avgvol=market.volume.rolling(14).mean().shift()
    import pandas_market_calendars as calendars
    first_day,last_day=period
    schedule=calendars.get_calendar('NYSE').schedule(first_day,last_day)
    days=list(schedule.index.strftime('%Y-%m-%d')); observations={}; dayinfo={}; volhist=[]
    allbars=[]
    opening_bars=opening_minutes//5
    for day,row in sorted(evidence.items()):
        bars=row['bars'];opening=bars[:opening_bars]
        opening_volume=sum(bar['volume'] for bar in opening)
        rvol=opening_volume/fmean(volhist[-14:]) if len(volhist)>=14 else None
        volhist.append(opening_volume)
        if day not in days:continue
        dayinfo[day]=dict(cutoff=row['cutoff'],open=opening[0]['open'],
            high=max(bar['high'] for bar in opening),low=min(bar['low'] for bar in opening),
            averageDailyVolume14=float(avgvol.loc[day]),atr14=float(atr.loc[day]),relativeVolume=rvol,
            actualClose=bars[-1]['close'],openingDirection='up' if opening[-1]['close']>opening[0]['open'] else 'down-or-flat')
        if experiment and 'count' in row:
            dayinfo[day]['count']=row['count']
        bounds=schedule.loc[day]; expiry=bounds.market_close-pd.Timedelta(minutes=5)
        for b in bars:
            t=pd.Timestamp(b['timestamp']);observations[t]=dict(session=day,open=b['open'],
                expiry=t==expiry,minutesLeft=int((bounds.market_close-t).total_seconds()/60),
                arm=t==bounds.market_open+pd.Timedelta(minutes=opening_minutes))
            allbars.append(b)
    prices=pd.DataFrame(allbars)
    prices.index=pd.to_datetime(prices.timestamp,utc=True).dt.tz_convert(TZ)
    prices=prices[['open','high','low','close','volume']]
    asset=Asset(symbol,asset_type='stock');feed=Data(asset,prices,timestep='minute')
    cfg=CountTraderSettings()
    kind='reference-all-in' if all_in else 'reference'
    if opening_minutes!=5:
        kind+=f'-{opening_minutes}min'
    mode=kind+'-'+first_day.replace('-','')+'-'+last_day.replace('-','')
    if experiment:
        mode+=f'--{experiment}'
    path=(output or out)/f'{symbol}-{mode}.json.gz'
    if path.exists():
        raise FileExistsError(f'Completed receipt already exists for {symbol} {mode}')
    receipt=dict(symbol=symbol,mode=mode,experiment=experiment,engine='LumiBot',period=list(period),sessions=[],days=dayinfo,
        fills=[],trades=[],decisions=[],equity=[],settings=dict(opening_minutes=opening_minutes,relative_volume=1.,
        openingRangeRule='Stock-in-Play source 5-minute range' if opening_minutes==5 else 'Matched longer-range adaptation',
        atr_reference='arithmetic mean of prior 14 completed daily true ranges',stopATR=.1,riskFraction=None if all_in else .01,
        allIn=all_in,positionSizing='maximum cash-funded whole shares after fees' if all_in else 'minimum of 1% risk and cash-funded shares',
        startingCapital=100000,feeRate=.0005,slippage=0,longOnly=True,leverage=1,expiryMinutesBeforeClose=5),
        sources=['https://ssrn.com/abstract=4729284','https://www.quantconnect.com/research/18444/opening-range-breakout-for-stocks-in-play/'])
    with TemporaryDirectory() as scratch:
        folder=Path(scratch)
        _,st=strategy_type.run_backtest(ExchangeSessionData,pd.Timestamp(first_day,tz=TZ).to_pydatetime(),
            (pd.Timestamp(last_day,tz=TZ)+pd.Timedelta(days=1)).to_pydatetime(),pandas_data={asset:feed},
            parameters=dict(symbol=symbol,observations=observations,config=cfg,receipt=receipt),budget=100000,
            benchmark_asset=None,risk_free_rate=0,auto_adjust=False,buy_trading_fees=[TradingFee(percent_fee=.0005)],
            sell_trading_fees=[TradingFee(percent_fee=.0005)],buy_trading_slippages=[TradingSlippage(amount=0)],
            sell_trading_slippages=[TradingSlippage(amount=0)],show_plot=False,show_tearsheet=False,save_tearsheet=False,
            show_indicators=False,show_progress_bar=False,quiet_logs=True,save_logfile=False,save_stats_file=False,
            logfile='',trades_file=str(folder/'trades.csv'),settings_file=str(folder/'settings.json'),
            plot_file_html=str(folder/'plot.html'),indicators_file=str(folder/'indicators.html'))
        receipt=st.receipt;receipt.update(endingEquity=float(st.get_portfolio_value()),endingQuantity=st.quantity(),seconds=perf_counter()-tick)
        st.broker.export_trade_events_to_csv(str(folder/'orders.csv'))
        receipt['brokerEvents']=json.loads(pd.read_csv(folder/'orders.csv').to_json(orient='records'))
    assert receipt['endingQuantity']==0 and receipt['flatAtCutoff']==days
    for t in receipt['trades']:
        t['publishedCommission']=.0035*(sum(b['quantity'] for b in t['buys'])+t['exit']['quantity'])
        t['netAtPublishedFeeSameFills']=t['gross']-t['publishedCommission']
    # summarize() also reads CountTrader-specific originating gates for its optional conditional diagnostic.
    decisions=receipt['decisions'];receipt['decisions']=[]
    receipt['summary']=summarize(receipt);receipt['decisions']=decisions
    receipt['summary']['netAtPublishedFeeSameFills']=sum(t['netAtPublishedFeeSameFills'] for t in receipt['trades'])
    assert abs(sum(t['net'] for t in receipt['trades'])-receipt['summary']['netProfit'])<.02
    save(path,receipt)
    if not experiment:
        publish(receipt,out)
    print(symbol,json.dumps(receipt['summary']),flush=True)


if __name__=='__main__':
    psutil.Process().cpu_affinity([4,5,6,7])
    run(sys.argv[1],Path(sys.argv[2]).resolve(),all_in='--all-in' in sys.argv[3:],
        period=('2025-12-01',LAST) if '--annual' in sys.argv[3:] else (FIRST,LAST))

