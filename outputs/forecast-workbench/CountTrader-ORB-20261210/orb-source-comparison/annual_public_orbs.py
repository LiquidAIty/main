# Entity: Trading
# Relationship: Runs source-based opening strategies in independent LumiBot accounts and publishes annual replay receipts.

import argparse
import ast
import csv
import gzip
import json
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from math import floor, fsum
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
ANNUAL=ROOT.parent/'confidence-trader-annual-2025-12-01-to-2026-11-30'
REPO=ANNUAL.parents[2]
OUT=HERE/'annual-20251201-20261130'
FIRST,LAST='2025-12-01','2026-11-30'
FEE=.0005
SYMBOLS=('SPY','GLD','USO')
BOTS=('Bateman','Saarva','Ascendro')
NEW_REFERENCES=('Pderer','Brusco')
STAGES=('source-directions','long-only','positive-count','positive-median-net',
        'open-trade-zone','opening-rvol-and-vwap','all-in-long-only')
SOURCES={'Bateman':'sam-bateman/trading-orb@23f2400a696296cddb00166dd429c0d048bee1bb',
         'Saarva':'DanielSaarva/orb-backtest-audit@c15d8a42afa447c20c2b4beb9e0d7ef625135814',
         'Ascendro':'ascendro-ca/break-and-retest@5544ba63501d1935dc12b51f919ae002603a1512',
         'Pderer':'https://github.com/pderer/orb_strategy/tree/805a0a68e7f9d84991b99d414348c9cae65d2729',
         'Brusco':'https://github.com/giovannibrusco/zarattini-2023-orb-qqq/tree/a46b4e89fb50fd0f748785c9bc1e5c45ecfb381b'}
REFERENCE_CONTRACTS={
    'Pderer': dict(entry='Opening candle direction, then opening high or low breakout', stop='10% of prior 14-session arithmetic ATR from entry',
                   target=None, sourceLicense='No repository license found. Rules independently implemented.',
                   matchedDifferences='Fixed ETF accounts replace the top-20 stock ranking. Uses prior completed daily bars for ATR and volume, cash sizing, long only, market stop gap rules and last tradable five-minute open.'),
    'Brusco': dict(entry='Opening candle direction at 09:35 open', stop='Opposite end of opening range',
                   target='10 times entry-to-stop risk', sourceLicense='MIT. Rules independently implemented.',
                   matchedDifferences='SPY, GLD and USO replace QQQ. $100k cash and long only replace $25k, both directions and up to 4x leverage. Baseline with optional NQ confirmation disabled. Last tradable five-minute open replaces closing price.')
}
for k in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[k]='1'
os.environ.setdefault('MPLBACKEND','Agg')
if __name__=='__main__':
    psutil.Process().cpu_affinity([c for c in psutil.Process().cpu_affinity() if 4<=c<=7])
sys.path.insert(0,str(REPO/'apps/python-models'))
sys.path.insert(0,str(ANNUAL/'liquidity-aware-count'))
import numpy as np
import pandas as pd
from lumibot.entities import Asset,Data,TradingFee,TradingSlippage
from lumibot.strategies import Strategy
from app.python_models.native_intraday_rules import NATIVE_INTRADAY_BOTS, SCALP_RESEARCH_BOTS, intraday_research_signals
from app.python_models.trading_backtest import _limit_stock_buy_fills
from counttrader_replay import ExchangeSessionData,TZ


def now():
    return datetime.now(timezone.utc).isoformat()


def write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+f'.{os.getpid()}.tmp')
    raw=json.dumps(obj,allow_nan=False,separators=(',',':')).encode()
    temp.write_bytes(gzip.compress(raw,compresslevel=1) if path.suffix=='.gz' else raw)
    temp.replace(path)


def source_defs(path,names,env):
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
    if set(names)!={n.name for n in functions}:raise ValueError(f'Pinned definitions missing from {path}')
    exec(compile(ast.Module(body=functions,type_ignores=[]),str(path),'exec'),env)


def opening_references(symbol, days, *, daily=None, first_day=FIRST,last_day=LAST):
    """Derive the two fixed source signals from completed opening observations."""
    archived=daily is None
    if archived:
        daily=json.loads((ANNUAL/'market'/f'{symbol}-daily.json').read_bytes())['rows']
    market=pd.DataFrame(daily).set_index('session')
    prior=market.close.shift()
    true_range=pd.concat([market.high-market.low,(market.high-prior).abs(),(market.low-prior).abs()],axis=1).max(axis=1)
    atr=true_range.rolling(14).mean().shift()
    volume=market.volume.rolling(14).mean().shift()
    prices=[]; events={}; sessions={}; signals={bot:{} for bot in NEW_REFERENCES}
    for day,evidence in sorted(days.items()):
        if not first_day<=day<=last_day:
            continue
        bars=evidence['bars']
        first,second=bars[:2]
        entry_time=pd.Timestamp(second['timestamp']).tz_convert(TZ)
        last_time=pd.Timestamp(bars[-1]['timestamp']).tz_convert(TZ)
        first_direction=(first['close']>first['open'])-(first['close']<first['open'])
        sessions[day]=dict(cutoff=evidence['cutoff'],actualClose=bars[-1]['close'],
                           open=first['open'],high=first['high'],low=first['low'],openingDirection=first_direction,
                           openingVolume=first['volume'],atr14=float(atr.loc[day]),averageVolume14=float(volume.loc[day]))
        for b in bars:
            stamp=pd.Timestamp(b['timestamp']).tz_convert(TZ)
            events[stamp]=dict(day=day,px=b['open'],expiry=stamp==last_time)
            prices.append(dict(time=stamp,**{name:b[name] for name in ('open','high','low','close','volume')}))
        if first_direction==0:
            continue
        trigger=first['high'] if first_direction>0 else first['low']
        opposite=first['low'] if first_direction>0 else first['high']
        if first_direction*(second['open']-opposite)>0:
            signals['Brusco'][entry_time]=[dict(side=first_direction,kind='market',entry=second['open'],
                stop=opposite,target=None,knownAt=entry_time.isoformat(),until=entry_time.isoformat())]
        if first['open']>=5 and volume.loc[day]>=1_000_000 and atr.loc[day]>=.50:
            signals['Pderer'][entry_time]=[dict(side=first_direction,kind='stop',entry=trigger,
                stop=trigger-first_direction*.10*atr.loc[day],target=None,knownAt=entry_time.isoformat(),
                until=last_time.isoformat())]
    if archived and (len(sessions)!=251 or min(sessions)!=FIRST or max(sessions)!=LAST):
        raise ValueError(f'{symbol}: incomplete archived year ({len(sessions)} sessions)')
    return pd.DataFrame(prices).set_index('time'),events,sessions,signals


def prepare_day_strategies(symbol, days, bots):
    daily=json.loads((ANNUAL/'market'/f'{symbol}-daily.json').read_bytes())['rows']
    prices=[]; events={}; sessions={}
    signals={bot:defaultdict(list) for bot in NATIVE_INTRADAY_BOTS}
    for day,bars,times,entries,exits,coverage in intraday_research_signals(
            days,daily,FIRST,LAST,include_scalpers=any(bot in SCALP_RESEARCH_BOTS for bot in bots)):
        first=bars[0]
        sessions[day]=dict(cutoff=days[day]['cutoff'],open=first['open'],high=first['high'],
                           low=first['low'],actualClose=bars[-1]['close'],**coverage)
        for bar,stamp in zip(bars,times,strict=True):
            events[stamp]=dict(day=day,px=bar['open'],expiry=stamp==times[-1],mandates=exits.get(stamp,{}))
            prices.append(dict(time=stamp,**{name:bar[name] for name in ('open','high','low','close','volume')}))
        for bot,orders in entries.items():
            for stamp,signal in orders:
                signals[bot][stamp].append(dict(signal,entry=events[stamp]['px']))
    if len(sessions)!=251 or min(sessions)!=FIRST or max(sessions)!=LAST:
        raise ValueError(f'{symbol}: incomplete archived year ({len(sessions)} sessions)')
    return pd.DataFrame(prices).set_index('time'),events,sessions,signals


def prepare(symbol,bots=BOTS):
    with gzip.open(ROOT/f'{symbol}-evidence.json.gz','rt') as stream:days=json.load(stream)['days']
    if all(bot in NATIVE_INTRADAY_BOTS for bot in bots):
        return prepare_day_strategies(symbol,days,bots)
    if all(bot in NEW_REFERENCES for bot in bots):
        return opening_references(symbol,days)
    return source_signals(symbol,days,FIRST,LAST,enriched=True)


def source_signals(symbol,days,first_day,last_day,*,enriched=False):
    sam=HERE/'sources/sam';daniel=HERE/'sources/daniel';scanner=HERE/'additional-control/source'
    env={'pd':pd,'np':np}
    source_defs(sam/'intraday_data.py',('add_vwap','add_cumulative_volume','add_time_bucket','add_opening_range',
                'add_prev_day_levels','add_relative_volume','add_all_derived'),env)
    source_defs(sam/'orb_strategy.py',('generate_orb_signals',),env)
    exec(compile((daniel/'config_example.py').read_text(),str(daniel/'config_example.py'),'exec'),env)
    source_defs(daniel/'strategy_orb.py',('analyze_session',),env)
    cfg=json.loads((scanner/'config.json').read_bytes())
    env.update(timedelta=timedelta,SESSION_START=cfg['session_start'],MARKET_OPEN_MINUTES=cfg['market_open_minutes'])
    source_defs(scanner/'break_and_retest_strategy.py',('scan_dataframe','is_strong_body'),env)
    raw=pd.DataFrame([b for d in days.values() for b in d['bars']])
    raw['Date']=pd.to_datetime(raw.timestamp,utc=True).dt.tz_convert(TZ)
    raw=raw.sort_values('Date').reset_index(drop=True)
    raw['trading_day']=raw.Date.dt.strftime('%Y-%m-%d');raw['time_decimal']=raw.Date.dt.hour+raw.Date.dt.minute/60
    raw=raw.rename(columns={k:k.title() for k in ('open','high','low','close','volume')})
    raw=env['generate_orb_signals'](env['add_all_derived'](raw,30))
    archived={}; sessions={}; events={};opening_volumes=[]
    sigs={bot:defaultdict(list) for bot in BOTS}
    for day,frame in raw.groupby('trading_day',sort=True):
        opening_vol=float(frame.Volume.iloc[0])
        rvol=opening_vol/(fsum(opening_volumes[-14:])/14) if len(opening_volumes)>=14 else None
        opening_volumes.append(opening_vol)
        if not first_day<=day<=last_day:continue
        frame=frame.reset_index(drop=True); first=frame.iloc[0];last=frame.iloc[-1]
        sessions[day]=dict(cutoff=days[day]['cutoff'],relativeVolume=rvol,openingDirection='up' if first.Close>first.Open else 'down-or-flat',
                           open=float(first.Open),high=float(first.High),low=float(first.Low),actualClose=float(last.Close))
        if enriched:
            history=days[day]
            sessions[day].update(count=history['count'],median=history['median'],models=history['models'],
                                 tradeZone=(history['memory'] or {}).get('tradeZone'))
        prev_vwap=None;prev_close=None
        for b in frame.itertuples():
            t=b.Date;events[t]=dict(day=day,px=float(b.Open),prevVwap=prev_vwap,prevClose=prev_close,
                 expiry=t==last.Date,beforeClose=last.Date,openTime=first.Date)
            if b.signal:
                sigs['Bateman'][t+pd.Timedelta(minutes=5)].append(dict(side=int(b.signal),kind='market',
                  entry=float(b.Close),stop=float(b.stop_price),target=float(b.target_price),width=float(b.or_range),
                  knownAt=(t+pd.Timedelta(minutes=5)).isoformat(),until=(t+pd.Timedelta(minutes=5)).isoformat()))
            prev_close=float(b.Close);prev_vwap=float(b.vwap)
        f15=frame.set_index('Date').resample('15min').agg(dict(Open='first',High='max',Low='min',Close='last',Volume='sum')).dropna()
        f15=f15.rename(columns=str.lower);f15['timestamp_et']=f15.index;f15=f15.reset_index(drop=True)
        setup=env['analyze_session'](f15,None)
        if setup.get('limit_pending'):
            t=f15.iloc[setup['confirmation_bar_idx']].timestamp_et+pd.Timedelta(minutes=15)
            side=1 if setup['direction']=='long' else -1
            entry=float(setup['entry_price']);stop=float(setup['stop_price'])
            until=first.Date.replace(hour=11,minute=45)-pd.Timedelta(minutes=5)
            if t<=until:
                sigs['Saarva'][t].append(dict(side=side,kind='limit',entry=entry,stop=stop,
                    target=entry+1.5*(entry-stop),knownAt=t.isoformat(),until=until.isoformat()))
        scan=frame.rename(columns={'Date':'Datetime'})
        signals,_=env['scan_dataframe'](scan)
        for sg in signals:
            t=sg['datetime']+pd.Timedelta(minutes=5)
            sigs['Ascendro'][t].append(dict(side=1 if sg['direction']=='long' else -1,kind='stop',
                entry=float(sg['entry']),stop=float(sg['stop']),target=float(sg['target']),
                knownAt=t.isoformat(),until=last.Date.isoformat()))
    if enriched and (len(sessions)!=251 or min(sessions)!=FIRST or max(sessions)!=LAST):
        raise ValueError(f'{symbol}: incomplete archived year ({len(sessions)} sessions)')
    raw=raw[raw.trading_day.between(first_day,last_day)].set_index('Date')
    prices=raw[['Open','High','Low','Close','Volume']].rename(columns=str.lower)
    return prices,events,sessions,sigs


class SessionDecisions:
    """Shared native orders, protection and round-trip accounting for both historical clocks."""
    def initialize(self,symbol,bot,stage,events,sessions,signals,receipt):
        self.symbol=symbol;self.bot=bot;self.stage=stage;self.events=events;self.days=sessions
        self.signals=signals;self.r=receipt;self.sleeptime='5M';self.minutes_before_closing=5
        self.set_market('NYSE');self.day=None;self.pending=None;self.active=None
        self.last_tick=None;self.intent={};self.traded=False
        _limit_stock_buy_fills(self.broker,[])

    def quantity(self):
        p=self.get_position(self.symbol)
        return int(p.quantity) if p else 0

    def order_at_bar(self,qty,side,reason,**kwargs):
        o=self.create_order(self.symbol,int(qty),side,**kwargs)
        self.intent[str(o.identifier)]=reason
        self.submit_order(o)
        self.broker.process_pending_orders(strategy=self)
        self._executor.process_queue(skip_first_iteration_events=False)
        if o.is_active():
            self.cancel_order(o);self._executor.process_queue(skip_first_iteration_events=False)
            if o.is_active():raise RuntimeError(f'Working order survived current bar: {o.identifier}')
        return o.is_filled()

    def on_filled_order(self,position,order,price,quantity,multiplier):
        reason=self.intent[str(order.identifier)];t=self.get_datetime()
        fill=dict(time=t.isoformat(),order=str(order.identifier),quantity=int(quantity),price=float(price),
                  fee=float(order.trade_cost),side='buy' if order.is_buy_order() else 'sell',stage=reason)
        self.r['fills'].append(fill)
        if reason=='native-entry':
            setup=self.pending.copy()
            if self.bot=='Bateman':
                setup['stop']+=float(price)-setup['entry'];setup['target']+=float(price)-setup['entry']
            elif self.bot in ('Pderer','orb_reference','orb_reference_memory'):
                setup['stop']+=float(price)-setup['entry']
            elif self.bot=='Brusco':
                setup['target']=float(price)+10*(float(price)-setup['stop'])
            elif self.bot=='opening_gap_fade':
                setup['stop']=float(price)*(1-setup['side']*setup['stopFraction'])
                setup['target']=float(price)*(1+setup['side']*setup['targetFraction'])
            self.active=dict(signal=setup,fill=fill,initialStop=setup['stop'],protectAt=(pd.Timestamp(t).floor('15min')+pd.Timedelta(minutes=15)
                if self.bot=='Saarva' else pd.Timestamp(t)+pd.Timedelta(minutes=5)
                if self.bot in ('Bateman','Pderer') else pd.Timestamp(t)))
            self.pending=None;self.traded=True
        else:
            en=self.active['fill'];s=self.active['signal']['side']
            if int(quantity)!=en['quantity'] or self.quantity()!=0:raise RuntimeError('Exit left unmatched inventory')
            gross=s*en['quantity']*(fill['price']-en['price']);fees=en['fee']+fill['fee']
            actual_minutes=(pd.Timestamp(fill['time'])-pd.Timestamp(en['time'])).total_seconds()/60
            self.r['trades'].append(dict(session=self.day,entry=en,exit=fill,direction=s,gross=gross,net=gross-fees,
                fees=fees,capitalDays=en['quantity']*en['price']*actual_minutes/1440,
                timestampMinutes=actual_minutes,sameBarDurationUnresolved=actual_minutes==0,
                stop=self.active['signal']['stop'],initialStop=self.active['initialStop'],target=self.active['signal']['target']))
            self.active=None

    def block(self,signal,quote,bar,day):
        if self.stage>=1 and signal['side']<0:return 'long-only'
        if self.stage in (0,1,6):return None
        if self.stage>=2 and (day['count'] is None or day['count']<=0):return 'count'
        price=quote if signal['kind']=='market' else signal['entry']
        if self.stage>=3 and (day['median'] is None or day['median']-price<=FEE*(day['median']+price)):return 'median-net'
        zone=day['tradeZone']
        if self.stage>=4 and (not zone or not zone['low']<price<zone['high']):return 'trade-zone'
        if self.stage>=5 and (day['relativeVolume'] is None or day['relativeVolume']<1 or
                            bar['prevVwap'] is None or price<=bar['prevVwap']):return 'rvol-vwap'
        return None

    def exits(self,t,bar):
        active=self.active
        if not active or t<active['protectAt']:return
        s=active['signal'];en=active['fill'];side='sell' if s['side']==1 else 'buy_to_cover'
        if self.bot=='Bateman' and bar['prevClose'] is not None and t>active['protectAt']:
            if s['side']*(bar['prevClose']-en['price'])>=s['width']:
                s['stop']=en['price']+.01*s['side']
        if s['stop'] is not None and self.order_at_bar(en['quantity'],side,'stop',stop_price=s['stop']):return
        if s['target'] is not None:
            self.order_at_bar(en['quantity'],side,'target',limit_price=s['target'])

    def before_market_closes(self):
        self.on_trading_iteration()

    def on_trading_iteration(self):
        t=self.get_datetime(); bar=self.events.get(t)
        if bar is None or self.last_tick==t:return
        self.last_tick=t;day=bar['day'];px=bar['px']
        if day!=self.day:
            if self.active or self.quantity():raise RuntimeError('Unexpected overnight inventory')
            self.day=day;self.pending=None;self.traded=False
            self.r['sessions'].append(day)
            n=len(self.r['sessions'])
            if not getattr(self,'batch_replay',False) and (n in (1,2) or n%20==0):
                write(OUT/'progress'/f'{self.symbol}-{self.r["mode"]}.json',dict(state='running',pid=os.getpid(),
                    sessions=n,day=day,trades=len(self.r['trades']),startedAt=self.r['startedAt'],updatedAt=now()))
            if not getattr(self,'batch_replay',False) and n==1:
                print(f'{self.symbol} {self.r["mode"]} processing {day} (session 1)',flush=True)
        expiry=bar['expiry'] or (self.bot=='Bateman' and t.hour==15 and t.minute>=55)
        if expiry:
            self.pending=None
            qty=self.quantity()
            if qty:self.order_at_bar(abs(qty),'sell' if qty>0 else 'buy_to_cover','time-exit')
            if self.quantity()!=0:raise RuntimeError('Unliquidated position at expiry')
            if bar['expiry']:self.r['flatAtCutoff'].append(day)
        else:
            mandate=bar.get('mandates',{}).get(self.bot)
            if self.active and mandate is not None and mandate!=self.active['signal']['side']:
                qty=self.quantity()
                self.order_at_bar(abs(qty),'sell' if qty>0 else 'buy_to_cover','source-exit')
            self.exits(t,bar)
            for signal in self.signals.get(t,()):
                rejected=self.block(signal,px,bar,self.days[day])
                repeated=NATIVE_INTRADAY_BOTS.get(self.bot,{}).get('repeated',self.bot=='Ascendro')
                if self.active:rejected='position-open'
                elif not repeated and self.traded:rejected='already-traded'
                self.r['decisions'].append(dict(session=day,time=t.isoformat(),approved=rejected is None,
                    rejectedBy=rejected,**signal))
                if rejected is None and self.pending is None:self.pending=signal
            if self.active is None:
                s=self.pending
                if s and t<=pd.Timestamp(s['until']):
                    if 'referenceQuantity' in s:
                        qty=s['referenceQuantity']
                    elif self.stage==6:
                        executable=(px if s['kind']=='market' else max(px,s['entry']) if s['kind']=='stop' else min(px,s['entry']))
                        qty=floor(float(self.get_cash())/(executable*(1+FEE)))
                    else:
                        cap=float(self.get_portfolio_value());risk=abs((px if s['kind']=='market' else s['entry'])-s['stop'])
                        if self.bot=='Bateman':risk_budget=200.; limit=min(50000.,cap*.05)
                        else:risk_budget=cap*(.01 if self.bot=='Saarva' else .10);limit=cap
                        qty=min(floor(risk_budget/risk),floor(min(limit,float(self.get_cash()))/(max(px,s['entry'])*(1+FEE)))) if risk>0 else 0
                    if qty>0 and not (self.bot=='Ascendro' and (px-s['target'])*s['side']>=0):
                        kind={} if s['kind']=='market' else {s['kind']+'_price':s['entry']}
                        if self.order_at_bar(qty,'buy' if s['side']==1 else 'sell_short','native-entry',**kind):
                            self.exits(t,bar)
                if self.pending and t>=pd.Timestamp(self.pending['until']):self.pending=None
        self.r['equity'].append(dict(time=t.isoformat(),equity=float(self.get_portfolio_value()),
                                     invested=abs(self.quantity())*px,cash=float(self.get_cash())))


class PublicORB(SessionDecisions,Strategy):
    """Full LumiBot historical strategy."""


def mode(bot,stage):
    if bot in NATIVE_INTRADAY_BOTS:
        return f'native-day-{bot}-20251201-20261130'
    return 'public-orb-'+bot.lower()+'-'+STAGES[stage]+'-20251201-20261130'


def publish(receipt):
    sym=receipt['symbol'];name=receipt['mode'];dest=ANNUAL/'counttrader'/sym/name
    settings=receipt['settings']
    byday=defaultdict(list);equity=defaultdict(list)
    for t in receipt['trades']:byday[t['session']].append(t)
    for row in receipt['equity']:equity[row['time'][:10]].append(row)
    daily=[];prior=100000.
    roster=[]
    if 2<=receipt['stage']<=5:
        from app.python_models.forecast_components import ACTIVE_DIRECTIONAL_MODELS
        roster=list(ACTIVE_DIRECTIONAL_MODELS)
    for d in receipt['sessions']:
        en=prior+fsum(x['net'] for x in byday[d])
        daily.append(dict(session=d,equity=en,startingEquity=prior,exposure=max(z['invested'] for z in equity[d]),
            capitalDays=fsum(x['entry']['quantity']*x['entry']['price']*x['timestampMinutes']/1440 for x in byday[d]),
            models=len(receipt['days'][d]['models']) if roster else 0))
        prior=en
    fills=[dict(id=i,orderId=f['order'],timestamp=f['time'],session=f['time'][:10],symbol=sym,
           side=f['side'],price=f['price'],quantity=f['quantity'],tradeCost=f['fee'],reason=f['stage'])
           for i,f in enumerate(receipt['fills'])]
    counts={}
    if roster:
        path=ROOT/f'{sym}-forecast.json.gz'
        if not path.exists() and sym=='USO':path=ANNUAL.parent/'tmp/USO_TRIX_FinalMedianReward_20261209/inputs/USO-shared-count-cutoffs.json.gz'
        with gzip.open(path,'rt') as f:origin_counts=json.load(f)['fitness7Counts']
        counts={d:origin_counts.get(receipt['days'][d]['cutoff']) for d in receipt['sessions']}
    write(dest/'replay.json.gz',dict(fills=fills,decisions=receipt['decisions'],counts=counts,roster=roster))
    write(dest/'index.json',dict(symbol=sym,mode=name,settings=settings,period=[FIRST,LAST],summary=receipt['summary'],
        sessions=receipt['sessions'],daily=daily,modelsExpected=len(roster),
        defaultDay=receipt['trades'][-1]['session'] if receipt['trades'] else LAST))


def run_pair(symbol,bot,stage,prepared,*,experiment=None,strategy_type=PublicORB,output=None):
    prices,events,days,signals=prepared
    output=output or OUT
    name=mode(bot,stage)
    if experiment:
        name+=f'--{experiment}'
    file=output/'receipts'/f'{symbol}-{name}.json.gz'
    if file.exists():
        with gzip.open(file,'rt') as f:receipt=json.load(f)
        if not experiment:
            publish(receipt)
        return receipt['summary']
    start=time.monotonic();asset=Asset(symbol,asset_type='stock');data=Data(asset,prices.copy(),timestep='minute')
    strategy=NATIVE_INTRADAY_BOTS.get(bot,{})
    receipt=dict(symbol=symbol,bot=bot,stage=stage,mode=name,experiment=experiment,engine='LumiBot',startedAt=now(),
        settings=dict(strategy=bot,screen=STAGES[stage],source=strategy.get('source') or SOURCES[bot],initialCapital=100000,
            startingCapital=100000,feeRate=FEE,slippage=0,leverage=1,observationMinutes=5,
            opening_minutes=strategy.get('openingMinutes',{'Bateman':30,'Saarva':15}.get(bot,5)),
            allIn=stage==6,sizing=('cash-funded whole shares after fees, no leverage' if stage==6 else
                  {'Bateman':'native $200 risk, $50k and 5% equity notional caps','Saarva':'1% equity stop risk capped at available capital',
                   'Ascendro':'local scanner comparison: 10% stop risk capped at available capital'}[bot]),
            execution='LumiBot 5-minute regular-session order matching, stop first on ambiguous active bracket, flatten at last tradable open; one stock per account',
            **REFERENCE_CONTRACTS.get(bot,{}) | ({'rules':strategy['rules'],'matchedDifferences':strategy['adaptation']}
                                               if strategy else {})),
        period=[FIRST,LAST],sessions=[],flatAtCutoff=[],equity=[],trades=[],fills=[],decisions=[],days=days)
    with TemporaryDirectory() as td:
        folder=Path(td)
        _,st=strategy_type.run_backtest(ExchangeSessionData,pd.Timestamp(FIRST,tz=TZ).to_pydatetime(),
            (pd.Timestamp(LAST,tz=TZ)+pd.Timedelta(days=1)).to_pydatetime(),pandas_data={asset:data},
            parameters=dict(symbol=symbol,bot=bot,stage=stage,events=events,sessions=days,signals=signals[bot],receipt=receipt),
            budget=100000,benchmark_asset=None,risk_free_rate=0,auto_adjust=False,
            buy_trading_fees=[TradingFee(percent_fee=FEE)],sell_trading_fees=[TradingFee(percent_fee=FEE)],
            buy_trading_slippages=[TradingSlippage(amount=0)],sell_trading_slippages=[TradingSlippage(amount=0)],
            show_plot=False,show_tearsheet=False,save_tearsheet=False,show_indicators=False,show_progress_bar=False,
            quiet_logs=True,save_logfile=False,save_stats_file=False,logfile='',trades_file=str(folder/'trades.csv'),
            settings_file=str(folder/'settings.json'),plot_file_html=str(folder/'plot.html'),indicators_file=str(folder/'indicators.html'))
        receipt=st.r
        if st.quantity() or receipt['flatAtCutoff']!=list(days):raise RuntimeError('Incomplete session liquidation')
        ending=float(st.get_portfolio_value());ending_cash=float(st.get_cash())
        st.broker.export_trade_events_to_csv(str(folder/'events.csv'))
        try:receipt['brokerEvents']=json.loads(pd.read_csv(folder/'events.csv').to_json(orient='records'))
        except pd.errors.EmptyDataError:receipt['brokerEvents']=[]
    trades=receipt['trades'];net=fsum(t['net'] for t in trades)
    if abs(net-(ending-100000))>.02:raise RuntimeError(f'Fill net {net} differs from broker equity {ending}')
    cd=fsum(t['capitalDays'] for t in trades);peak=100000.;dd=dda=0.
    for e in receipt['equity']:
        peak=max(peak,e['equity']);dd=max(dd,1-e['equity']/peak);dda=max(dda,peak-e['equity'])
    summary=dict(startingCapital=100000.,endingEquity=ending,netProfit=net,returnFraction=net/100000,
        trades=len(trades),wins=sum(t['net']>0 for t in trades),losses=sum(t['net']<0 for t in trades),
        grossProfits=fsum(max(0.,t['net']) for t in trades),grossLosses=fsum(min(0.,t['net']) for t in trades),
        fees=fsum(t['fees'] for t in trades),maxDrawdown=dd,maxDrawdownDollars=dda,capitalDays=cd,
        netPerDollarDay=net/cd if cd else None,dollarsPer1000CapitalDay=1000*net/cd if cd else None,
        sameBarDurationsUnresolved=sum(t['sameBarDurationUnresolved'] for t in trades),
        capitalDayMethod='Entry principal times elapsed broker timestamp days. Same-bar duration is unresolved and contributes zero elapsed time.',
        peakInvestedCapital=max(e['invested'] for e in receipt['equity']),worstTradeLoss=min([0.,*(t['net'] for t in trades)]),
        winRate=sum(t['net']>0 for t in trades)/len(trades) if trades else None,
        averageInvestedCapital=fsum(e['invested'] for e in receipt['equity'])/len(receipt['equity']))
    receipt.update(summary=summary,endingEquity=ending,endingCash=ending_cash,endingQuantity=0,seconds=time.monotonic()-start)
    write(file,receipt)
    if not experiment:
        publish(receipt)
    write(output/'progress'/f'{symbol}-{name}.json',dict(state='complete',sessions=len(days),pid=os.getpid(),
        seconds=receipt['seconds'],summary=summary,receipt=str(file),updatedAt=now()))
    return summary


def worker(symbol,stages,bots):
    prepared=prepare(symbol,bots); results=[]
    for stage in stages:
        for bot in bots:
            try:run_pair(symbol,bot,stage,prepared);status='complete'
            except Exception as ex:
                import traceback
                trace=traceback.format_exc();status='failed'
                write(OUT/'progress'/f'{symbol}-{mode(bot,stage)}.json',dict(state=status,pid=os.getpid(),
                    error=str(ex),traceback=trace,updatedAt=now()))
                print(trace,flush=True)
            results.append(dict(symbol=symbol,bot=bot,stage=STAGES[stage],state=status))
    return results


def main():
    parser=argparse.ArgumentParser()
    variants=parser.add_mutually_exclusive_group()
    variants.add_argument('--all-in-only',action='store_true')
    variants.add_argument('--plain-only',action='store_true')
    variants.add_argument('--new-references',action='store_true')
    variants.add_argument('--day-strategies',action='store_true')
    variants.add_argument('--scalpers',action='store_true')
    parser.add_argument('--after-pid',type=int)
    parser.add_argument('--workers',type=int,choices=(1,2,3),default=3)
    args=parser.parse_args()
    suffix=('-scalpers' if args.scalpers else '-day-strategies' if args.day_strategies else '-new-references' if args.new_references else '-plain' if args.plain_only
            else '-all-in' if args.all_in_only else '')
    stages=(6,) if args.all_in_only or args.new_references or args.day_strategies or args.scalpers else (0,6) if args.plain_only else tuple(range(6))
    bots=(tuple(SCALP_RESEARCH_BOTS) if args.scalpers else tuple(key for key in NATIVE_INTRADAY_BOTS if key not in SCALP_RESEARCH_BOTS)
          if args.day_strategies else NEW_REFERENCES if args.new_references else BOTS)
    OUT.mkdir(exist_ok=True)
    task=dict(pid=os.getpid(),startedAt=now(),period=[FIRST,LAST],waitForPid=args.after_pid,
        cases=[dict(symbol=s,mode=mode(bot,i)) for s in SYMBOLS for i in stages for bot in bots],
        numberOfSimulations=len(SYMBOLS)*len(bots)*len(stages),affinity=psutil.Process().cpu_affinity())
    if args.after_pid and psutil.pid_exists(args.after_pid):
        write(OUT/f'run{suffix}.json',dict(state='queued',**task))
        try:psutil.Process(args.after_pid).wait()
        except psutil.NoSuchProcess:pass
    write(OUT/f'run{suffix}.json',dict(state='started',**task))
    approved=[]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        tasks={pool.submit(worker,s,stages,bots):s for s in SYMBOLS}
        for future in as_completed(tasks):
            try:approved.extend(future.result())
            except Exception as error:
                import traceback
                write(OUT/f'{tasks[future]}{suffix}-failure.json',dict(error=str(error),traceback=traceback.format_exc()))
    write(OUT/f'summary{suffix}.json',dict(state='complete' if len(approved)==len(task['cases']) and all(r['state']=='complete' for r in approved)
         else 'incomplete',completedAt=now(),outcomes=approved))


if __name__=='__main__':main()
