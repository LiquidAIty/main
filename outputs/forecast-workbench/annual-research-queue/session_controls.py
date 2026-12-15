# Entity: Trading
# Relationship: Replays fixed intraday rules and matched Stocks in Play controls using the Quant session clock and LumiBot price and cost functions.
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime,timedelta
from decimal import Decimal
from math import floor,fsum,isclose
from statistics import fmean,median
from time import perf_counter
import sys

from session_inputs import FIRST,LAST,FIVE,HOLDOUT,ROOT,HERE,NY,observed,read,write_gzip
sys.path.insert(0,str(HERE.parent/'CountTrader-ORB-20261210'/'orb-source-comparison'))
import annual_public_orbs as public
from annual_public_orbs import FEE,SessionDecisions,ExchangeSessionData
from orb_reference import native_order
from lumibot.backtesting import BacktestingBroker
from lumibot.entities import Asset,Order,TradingFee
import pandas as pd

from app.python_models.count_harvest import harvest_decision
from app.python_models.native_intraday_rules import intraday_research_signals, session_strategy_evidence, SESSION_RESEARCH_BOTS
from app.python_models.quant_backtests import _completed_weeks
from app.python_models.trading_chart_context import market_memory
from app.python_models.quant_study_runner import receipt

REFERENCE=('orb_reference','orb_reference_memory')


def aggregate(bars):
    return dict(timestamp=bars[0]['timestamp'],availableAfter=bars[-1]['availableAfter'],
                open=bars[0]['open'],close=bars[-1]['close'],low=min(b['low'] for b in bars),
                high=max(b['high'] for b in bars),volume=sum(b['volume'] for b in bars))


class SessionMarket:
    def __init__(self,ticker):
        self.ticker=ticker
        self.asset=Asset(ticker,asset_type='stock')
        self.source=observed(ticker)
        self.daily=read(ROOT/ticker/'market.json')['rows']
        self.days={day:info for day,info in self.source['days'].items() if info['complete']}
        self.sessions=[day for day in self.days if FIRST<=day<=LAST]
        self.hours=[]
        self.events={}
        self.signals=defaultdict(lambda:defaultdict(list))
        self.reference={}
        self.context={}
        self.memory={}
        self.weeks=_completed_weeks(self.daily,pd.Timestamp(self.daily[-1]['availableAfter']))
        by_day={row['session']:row for row in self.daily}
        for week in self.weeks:
            day=str(pd.Timestamp(week['availableAfter']).tz_convert(NY).date())
            week['availableAfter']=by_day[day]['availableAfter']
        self.daily_times=[pd.Timestamp(b['availableAfter']) for b in self.daily]
        self.week_times=[pd.Timestamp(b['availableAfter']) for b in self.weeks]
        self.tape=[]
        self.starts={}
        for day,info in self.days.items():
            bars=info['bars']
            self.starts[day]=len(self.tape)
            self.tape.extend(bars)
            self.hours.extend(aggregate(bars[i:i+12]) for i in range(0,len(bars),12))
        self.hour_times=[pd.Timestamp(b['availableAfter']) for b in self.hours]
        self.tape_times=[pd.Timestamp(b['availableAfter']) for b in self.tape]
        self.prepare()
        start=pd.Timestamp(FIRST,tz=NY).to_pydatetime()
        end=(pd.Timestamp(LAST,tz=NY)+pd.Timedelta(days=1)).to_pydatetime()
        self.broker=BacktestingBroker(ExchangeSessionData(start,end,pandas_data={}),connect_stream=False)

    def prepare(self):
        volumes=[]
        daily=pd.DataFrame(self.daily).set_index('session')
        prev=daily.close.shift()
        ranges=pd.concat([daily.high-daily.low,(daily.high-prev).abs(),(daily.low-prev).abs()],axis=1).max(axis=1)
        atr=ranges.rolling(14).mean().shift()
        avg=daily.volume.rolling(14).mean().shift()
        for day,info in self.source['days'].items():
            bars=info['bars']
            opened=bars[0] if bars and datetime.fromisoformat(bars[0]['availableAfter'])==datetime.fromisoformat(info['cutoff']) else None
            if day in self.sessions:
                prior=volumes[-14:]
                typical=fmean(prior) if len(prior)==14 and None not in prior else None
                self.reference[day]=dict(open=opened['open'],high=opened['high'],
                    openingDirection='up' if opened['close']>opened['open'] else 'down-or-flat',
                    relativeVolume=opened['volume']/typical if typical else None,
                    atr14=float(atr.loc[day]),averageDailyVolume14=float(avg.loc[day]))
            volumes.append(opened['volume'] if opened else None)
        for day,bars,times,entries,exits,_ in intraday_research_signals(self.days,self.daily,FIRST,LAST,include_scalpers=True):
            prior=bisect_right(self.daily_times,times[0])-1
            week=bisect_right(self.week_times,times[0])-1
            self.context[day]=dict(open=times[0].isoformat(),lastOpen=times[-1].isoformat(),
                daily=self.daily[prior]['availableAfter'],weekly=self.weeks[week]['availableAfter'],
                dailyClose=self.daily[prior]['close'],weeklyClose=self.weeks[week]['close'])
            for i,(bar,t) in enumerate(zip(bars,times,strict=True)):
                self.events[t]=dict(day=day,px=bar['open'],expiry=i==len(bars)-1,
                                    mandates=exits.get(t,{}),bar=bar,previous=bars[i-1] if i else None)
            for bot,orders in entries.items():
                for stamp,signal in orders:
                    self.signals[bot][stamp].append(dict(signal,entry=self.events[stamp]['px']))
            for bot,event in session_strategy_evidence(bars,self.daily[prior]).items():
                if not event['side']:continue
                at=datetime.fromisoformat(event['knownAt'])
                if at not in self.events or at>=times[-1]:continue
                order={k:v for k,v in event.items() if k not in ('exitCondition','exitKnownAt')}
                self.signals[bot][at].append(dict(order,kind='market',entry=self.events[at]['px'],
                    stop=order.get('stop'),target=order.get('target'),until=at.isoformat()))
                if 'holdMinutes' in order:
                    until=min(at+timedelta(minutes=order['holdMinutes']),times[-1].replace(hour=15,minute=50))
                    if event.get('exitCondition')=='MFI midpoint':
                        until=min(until,datetime.fromisoformat(event['exitKnownAt']))
                    if until in self.events:self.events[until]['mandates'][bot]=0
        _,_,_,references=public.opening_references(self.ticker,self.days,daily=self.daily,first_day=FIRST,last_day=LAST)
        _,events,_,signals=public.source_signals(self.ticker,self.days,FIRST,LAST)
        for stamp,info in events.items():
            self.events[stamp]['prevClose']=info['prevClose']
        for name,orders in {**references,**signals}.items():
            self.signals[name.lower()]=orders

    def opening_memory(self,day):
        if day in self.memory:return self.memory[day]
        cutoff=pd.Timestamp(self.days[day]['bars'][0]['availableAfter'])
        def prefix(rows,times,n):
            end=bisect_right(times,cutoff)
            return rows[max(0,end-n):end]
        weeks=prefix(self.weeks,self.week_times,10)
        current=prefix(self.daily,self.daily_times,40)
        lower=prefix(self.hours,self.hour_times,32)
        start=min(current[-30]['timestamp'],weeks[-8]['timestamp'],lower[-30]['timestamp'])
        if any(start[:10]<=missing<day for missing in self.source['gaps']):
            result=dict(status='unavailable',reason='Incomplete five-minute measurement window',cutoff=cutoff.isoformat())
        else:
            result=market_memory(current,weeks,lower,prefix(self.tape,self.tape_times,4800),cutoff.isoformat())
        self.memory[day]={k:result.get(k) for k in ('cutoff','status','reason','referencePrice','atr','harvestDepth','zones','regions','measurementBars')}
        return self.memory[day]

    def save_context(self):
        write_gzip(ROOT/self.ticker/'session-context.json.gz',dict(period=[FIRST,LAST],feed='sip',source='raw',
            sessions=self.context,weeks=self.weeks,hours=self.hours,gaps=self.source['gaps'],memory=self.memory))


class NativeAccount(SessionDecisions):
    """Historical event replay using LumiBot order types, matching and fees, with an isolated cash ledger."""
    batch_replay=True

    def __init__(self,market,bot,capital):
        self.source=market
        self.broker=market.broker
        self.symbol=market.ticker
        self.bot=next((b for b in (*public.BOTS,*public.NEW_REFERENCES) if b.lower()==bot),bot)
        self.stage=1 if self.bot in public.BOTS else 6
        self.signals=market.signals[bot]
        self.events=market.events
        self.days=market.days
        self.cash=capital
        self.units=0
        self.intent={}
        self.day=self.pending=self.active=self.last_tick=None
        self.buy_trading_fees=self.sell_trading_fees=[TradingFee(percent_fee=FEE)]
        self.r=dict(sessions=[],flatAtCutoff=[],equity=[],decisions=[],fills=[],trades=[])

    def get_datetime(self):return self.stamp
    def quantity(self):return self.units
    def get_cash(self):return self.cash
    def get_portfolio_value(self):return self.cash+self.units*self.events[self.stamp]['px']

    def order_at_bar(self,qty,side,reason,**kwargs):
        if side not in ('buy','sell'):raise ValueError('Long-only research account')
        row=self.events[self.stamp]['bar']
        args=(side,row['open'],row['high'],row['low'])
        if 'stop_price' in kwargs:
            price=self.broker.stop_order(kwargs['stop_price'],*args)
        elif 'limit_price' in kwargs:
            price=self.broker.limit_order(kwargs['limit_price'],*args)
        else:
            price=row['open']
        if price is None:return False
        if side=='buy':
            qty=min(qty,floor(self.cash/(price*(1+FEE))))
        if not qty:return False
        order=Order(strategy=self.bot,asset=self.source.asset,quantity=qty,side=side,**kwargs)
        self.intent[str(order.identifier)]=reason
        order.trade_cost=float(self.broker.calculate_trade_cost(order,self,price,quantity=qty))
        signed=qty if side=='buy' else -qty
        self.cash-=price*signed+order.trade_cost
        self.units+=signed
        if self.units<0 or self.cash<-.005:raise ValueError('Inventory or funding violation')
        self.on_filled_order(None,order,price,qty,1)
        return True

    def reference_entry(self,day,opening,expiry):
        setup=self.source.reference[day]
        shares,distance,gates=native_order(setup,self.cash,.01*self.cash)
        self.r['decisions'].append(dict(time=opening.isoformat(),session=day,gates=gates,
                                        intendedShares=shares,stopDistance=distance,submitted=all(gates.values())))
        if all(gates.values()):
            self.signals[opening]=[dict(kind='stop',entry=setup['high'],stop=setup['high']-distance,
                target=None,referenceQuantity=shares,knownAt=opening.isoformat(),side=1,until=expiry.isoformat())]

    def run(self,first,last):
        if self.bot in REFERENCE:
            self.signals={}
            for day in self.source.sessions:
                if not first<=day<=last:continue
                bars=self.days[day]['bars']
                self.reference_entry(day,datetime.fromisoformat(bars[1]['timestamp']).astimezone(NY),
                                     datetime.fromisoformat(bars[-1]['timestamp']).astimezone(NY))
                for bar in bars:
                    self.stamp=datetime.fromisoformat(bar['timestamp']).astimezone(NY)
                    if self.bot=='orb_reference_memory' and self.active:
                        self.check_harvest(day)
                    self.on_trading_iteration()
        else:
            for self.stamp,bar in self.events.items():
                if first<=bar['day']<=last:self.on_trading_iteration()
        if self.units or self.r['flatAtCutoff']!=[d for d in self.source.sessions if first<=d<=last]:
            raise ValueError('Incomplete session liquidation')
        return self.r

    def check_harvest(self,day):
        # The opening level stays fixed. First assess a full bar after the fill.
        entry=self.active['fill']
        prior=self.events[self.stamp]['previous']
        if not prior or datetime.fromisoformat(prior['timestamp'])<=datetime.fromisoformat(entry['time']):return
        memory=self.source.opening_memory(day)
        if memory.get('status')!='available':return
        qty=self.units
        assessment=harvest_decision(memory,1,prior['high'],prior['close'],qty,qty*Decimal(str(entry['price'])),Decimal(str(FEE)))
        if not assessment['triggered']:return
        stop=self.active['signal']['stop']
        hit_stop=self.events[self.stamp]['px']<=stop
        self.r['decisions'].append(dict(session=day,time=self.stamp.isoformat(),trigger='harvest',
            measuredAt=memory['cutoff'],knownAt=prior['availableAfter'],boundary=assessment.get('boundary'),
            estimatedNet=assessment['estimatedNetAtDecision'],stopPriority=hit_stop))
        self.order_at_bar(qty,'sell','stop' if hit_stop else 'harvest')


def session_results(plan,done):
    import json
    def scalar(x):
        if isinstance(x,(datetime,Decimal)):return x.isoformat() if isinstance(x,datetime) else float(x)
        return x.item()
    market=SessionMarket(plan['definition']['ticker'])
    if len(market.sessions)!=plan['coverage']['evaluationSessions']:raise ValueError('Session coverage changed')
    bars=[dict(session=d,timestamp=market.days[d]['bars'][0]['timestamp'],
               availableAfter=market.days[d]['bars'][-1]['availableAfter']) for d in market.sessions]
    for choice in plan['candidates']:
        if choice['id'] in done:continue
        started=perf_counter()
        strategy=choice['strategy']
        bot=strategy['bot']
        capital=strategy['startingCapital']
        result=NativeAccount(market,bot,capital).run(FIRST,LAST)
        trades=result['trades']
        fills=[dict(id=i,session=f['time'][:10],timestamp=f['time'],orderId=f['order'],price=f['price'],
                    side=f['side'],quantity=f['quantity'],tradeCost=f['fee'],reason=f['stage'])
               for i,f in enumerate(result['fills'])]
        if len(fills)!=2*len(trades):raise ValueError('Unmatched trade')
        months=defaultdict(float)
        closing={r['time'][:10]:r for r in result['equity']}
        previous=peak=capital
        dd=0.
        equity=[]
        for day in market.sessions:
            value=closing[day]['equity']
            if closing[day]['invested']!=0:raise ValueError('Unexpected overnight exposure')
            peak=max(peak,value)
            dd=max(dd,1-value/peak)
            months[day[:7]]+=value-previous
            equity.append(dict(session=day,equity=value,exposure=0.))
            previous=value
        net=fsum(t['net'] for t in trades)
        principal=fsum(f['price']*f['quantity'] for f in fills if f['side']=='buy')
        stats=dict(netPnl=net,drawdown=dd,peakExposure=0.,grossCommitted=principal,
            returnOnGrossCommitted=net/principal if principal else None,closedTrades=len(trades),
            medianTradePnl=median(t['net'] for t in trades) if trades else None,monthlyPnl=dict(months),
            positiveMonths=sum(v>0 for v in months.values()),fees=fsum(f['tradeCost'] for f in fills),
            holdingSessions=[1]*len(trades),countExits=0,pyramidFills=0,realizedPnl=net,openPnl=0.,
            pyramidRealized=0.,pyramidOpen=0.)
        decisions=[dict(session=r['session'],cutoff=r['time'],approved=r.get('approved'),reason=r.get('rejectedBy'),
                        trigger=r.get('trigger')) for r in result['decisions']]
        record=dict(first=market.sessions[0],last=market.sessions[-1],startingCapital=capital,orders=[],fills=fills,
            decisions=decisions,completedTrades=[dict(pnl=t['net'],session=t['session'],open=fills[i*2],closes=[fills[i*2+1]])
                for i,t in enumerate(trades)],thresholdTraining=None,dailyEquity=equity,openTrade=None,result=stats,
            seconds=perf_counter()-started,executionPath=dict(accounting='Historical five-minute cash ledger, simulated fills',
                version='5Min',signals=bot))
        event=receipt(record,bars)
        minutes=[t['timestampMinutes'] for t in trades]
        unresolved=sum(t['sameBarDurationUnresolved'] for t in trades)
        event['metrics'].update(win_rate=sum(t['net']>0 for t in trades)/len(trades) if trades else None,
            median_minutes=median(minutes) if minutes and not unresolved else None,same_bar_trades=unresolved)
        if unresolved:
            for k in ('invested_dollar_days','avg_commitment','commitment_return','loss_adjusted_efficiency'):
                event['metrics'][k]=None
        if not isclose(fsum(t['net'] for t in trades),previous-capital,abs_tol=.005):
            raise ValueError('Trade profit and account equity disagree')
        archive=ROOT/market.ticker/(choice['id']+'.json.gz')
        write_gzip(archive,json.loads(json.dumps(dict(ticker=market.ticker,bot=bot,reference=plan['reference'],
            decisionClock='5Min',excluded=[d for d in market.source['gaps'] if FIRST<=d<=LAST],
            **result),default=scalar,allow_nan=False)))
        if bot=='orb_reference_memory':market.save_context()
        event.update(id=choice['id'],status='completed',effective={},phase='training',generation=0,reused=False,
            sourceReceipt=archive.relative_to(HERE).as_posix(),genome=dict(category='original',strategy=strategy,
                policy=choice['policy'],id=choice['id'],genes=dict(baseBot=bot,strategyCategory=strategy['settings']['category'])))
        yield json.loads(json.dumps(event,default=scalar,allow_nan=False))
