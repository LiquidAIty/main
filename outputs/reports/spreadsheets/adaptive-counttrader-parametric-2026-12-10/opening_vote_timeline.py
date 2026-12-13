# Entity: Trading
# Relationship: Adds signed opening confirmations in timestamp order and evaluates the resulting market direction against saved Confidence Count.
import gzip
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass

from run_unified_opening import archived_signals
from study_inputs import ANNUAL, FEE, NATIVE, OPENING, OUT, ROOT, SPLIT, SYMBOLS, divide, iso, read, sign, stamp, write_csv

sys.path.insert(0,str(ROOT/'apps/python-models'))
from app.python_models.native_intraday_rules import intraday_research_signals


PRIMARY='Opening continuation 30m occupancy'
CHECKPOINTS=(5,15,30,60,120,180,240,300,360)
SERIES={'VWAP Trend':'vwap_trend','Noise Area Momentum':'noise_area_momentum'}


@dataclass
class Tally:
    buys: int = 0
    sells: int = 0
    neutral: int = 0

    def add(self, vote):
        self.buys += vote==1
        self.sells += vote==-1
        self.neutral += vote==0

    @property
    def score(self):
        return self.buys-self.sells

    def snapshot(self):
        return dict(score=self.score,side=sign(self.score),buyVotes=self.buys,sellVotes=self.sells,
                    neutralVotes=self.neutral,imbalance=divide(self.score,self.buys+self.sells))


def baseline_evidence():
    sessions={}
    with gzip.open(OUT/'unified-opening-state.jsonl.gz','rt',encoding='utf8') as file:
        for line in file:
            row=json.loads(line)
            observed=row['observations']
            trigger=next(((e['time'],e['side']) for e in observed if e['state']=='BREAKOUT_OBSERVED' and e['source']=='Pderer ORB'),None)
            entry=next((e['time'] for e in observed if e['state']=='DIRECTION_CONFIRMED' and e['source']==PRIMARY),None)
            sessions[row['ticker'],row['session']]=trigger,entry
    return sessions


def observation_batches(bars, prior_close, targets, archive, trigger, start, finish):
    """The input contains only observed prices and the native market decision clocks."""
    archived=defaultdict(lambda:defaultdict(set))
    fresh=set(NATIVE)-set(SERIES)-{'Brusco Opening Bias','Existing CountTrader','Pderer ORB','Opening Session Momentum'}
    for at,source,vote in archive:
        if source in fresh:
            archived[at][source].add(vote)
    high=bars[start]['high']; low=bars[start]['low']
    for at in range(start+300,finish,300):
        batch={k:(next(iter(v)) if len(v)==1 else 0) for k,v in archived[at].items()}
        recent=bars[at-300]
        if at==start+300:
            batch['Brusco Opening Bias']=sign(recent['close']-recent['open'])
        else:
            previous=bars[at-600]['close']
            batch['Existing CountTrader']=1 if previous<=high<recent['close'] else -1 if previous>=low>recent['close'] else 0
        if at==start+1800:
            batch['Opening Session Momentum']=sign(recent['close']-prior_close)
        if trigger is not None and at==trigger[0]:
            batch['Pderer ORB']=trigger[1]
        native=targets.get(at,{})
        for name,key in SERIES.items():
            if key in native:
                batch[name]=native[key]
        yield at,batch


def running_market_votes(symbol,date,batches,entry,start):
    every= Tally()
    distinct=Tally()
    previous_series={}
    trace=[]; readback=[]
    for at,batch in batches:
        for source,vote in sorted(batch.items()):
            every.add(vote)
            new_confirmation=source not in SERIES or vote!=previous_series.get(source,0)
            if new_confirmation:
                distinct.add(vote)
            if source in SERIES:
                previous_series[source]=vote
            trace.append(dict(ticker=symbol,session=date,time=iso(at),source=source,vote=vote,
                newConfirmation=new_confirmation,eventScore=distinct.score,allReadScore=every.score))
        minutes=(at-start)//60
        labels=([f'{minutes}m from open'] if minutes in CHECKPOINTS else [])+(['existing confirmed entry'] if at==entry else [])
        # Settle simultaneous observations before reading the direction.
        for label in labels:
            for mode,tally in (('new confirmations',distinct),('every native reading',every)):
                readback.append(dict(time=at,checkpoint=label,method=mode,**tally.snapshot()))
    return trace,readback


def evaluate(symbol,date,raw,start,finish,bars,readback,daily_close,aggregates):
    issued=raw.get('cutoff')
    signed_count=raw.get('count') if issued and stamp(issued)<start else None
    count_side=sign(signed_count) if signed_count is not None else None
    combined=[]
    for row in readback:
        at,market_side=row['time'],row['side']
        quote=bars[at]['open']
        relative=market_side*signed_count if market_side and signed_count is not None else None
        state=('no market direction' if not market_side else 'Count unavailable' if count_side is None else
               'Count neutral' if not count_side else 'agrees' if relative>0 else 'disagrees')
        combined.append(dict(ticker=symbol,session=date,**row,timeET=iso(at),quote=quote,preOpenCount=signed_count,
            countSide=count_side,positionRelativeCount=relative,relationship=state))
        ahead=at+3600
        next_hour=bars[ahead]['open'] if ahead<finish else daily_close if ahead==finish else None
        for ticker in (symbol,'ALL','ALL '+('Jul-Nov' if date>=SPLIT else 'Dec-Jun')):
            for target,price in (('next 60 minutes',next_hour),('official close',daily_close)):
                if price is None:
                    continue
                n=aggregates[ticker,row['checkpoint'],row['method'],target]
                n['sessions']+=1
                if not market_side:
                    n['neutral']+=1
                    continue
                n['nonzero']+=1
                n['buy']+=market_side>0; n['sell']+=market_side<0
                n['agree']+=state=='agrees'; n['disagree']+=state=='disagrees'
                move=price-quote
                cost=FEE*(price+quote)
                n['marketRight']+=market_side*move>0
                n['marketNetBps']+=10000*(market_side*move-cost)/quote
                if state=='disagrees':
                    n['marketRightWhenDisagree']+=market_side*move>0
                    n['countRightWhenDisagree']+=count_side*move>0
                    n['marketDisagreeNetBps']+=10000*(market_side*move-cost)/quote
                    n['countDisagreeNetBps']+=10000*(count_side*move-cost)/quote
    return combined


def main():
    dates=read(ANNUAL/'scope.json')['scoredSessions']
    archive=archived_signals()
    evidence=baseline_evidence()
    events=[]; decisions=[]; aggregates=defaultdict(Counter); processed=Counter()
    for ticker in SYMBOLS:
        days=read(OPENING/f'{ticker}-evidence.json.gz')['days']
        daily=read(ANNUAL/'market'/f'{ticker}-daily.json')['rows']
        index={row['session']:i for i,row in enumerate(daily)}
        for date,rows,times,_,targets,_ in intraday_research_signals(days,daily,dates[0],dates[-1]):
            if date not in dates:
                continue
            j=index[date]
            prior_close=daily[j-1]['close']
            start=int(times[0].timestamp()); finish=int(times[-1].timestamp())+300
            bars={stamp(b['timestamp']):b for b in rows}
            if list(bars)!=list(range(start,finish,300)) or any(stamp(b['availableAfter'])!=t+300 for t,b in bars.items()):
                raise ValueError(f'Incomplete five-minute market clock {ticker} {date}')
            market_targets={int(t.timestamp()):value for t,value in targets.items()}
            key=ticker,date
            trigger,entry=evidence[key]
            batches=observation_batches(bars,prior_close,market_targets,archive.get(key,()),trigger,start,finish)
            trace,readback=running_market_votes(ticker,date,batches,entry,start)
            events.extend(trace)
            decisions.extend(evaluate(ticker,date,days[date],start,finish,bars,readback,daily[j]['close'],aggregates))
            processed[ticker]+=1
        print(ticker,'ticker-sessions',processed[ticker],flush=True)
    if processed!=Counter({ticker:len(dates) for ticker in SYMBOLS}):
        raise ValueError(f'Unexpected annual coverage {processed}')
    write_csv('unified-opening-running-vote-events.csv',events)
    write_csv('unified-opening-running-vote-count-checks.csv',decisions)
    write_csv('unified-opening-running-vote-summary.csv',(dict(ticker=t,checkpoint=k,method=m,target=h,**n,
        marketAccuracy=divide(n['marketRight'],n['nonzero']),marketMeanNetBps=divide(n['marketNetBps'],n['nonzero']),
        marketAccuracyWhenDisagree=divide(n['marketRightWhenDisagree'],n['disagree']),
        countAccuracyWhenDisagree=divide(n['countRightWhenDisagree'],n['disagree']),
        marketMeanNetBpsWhenDisagree=divide(n['marketDisagreeNetBps'],n['disagree']),
        countMeanNetBpsWhenDisagree=divide(n['countDisagreeNetBps'],n['disagree']))
        for (t,k,m,h),n in sorted(aggregates.items())))
    print('Completed',sum(processed.values()),'ticker-sessions;',len(events),'stamped votes',flush=True)


if __name__=='__main__':
    main()
