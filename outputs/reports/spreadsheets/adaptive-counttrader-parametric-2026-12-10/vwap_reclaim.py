# Entity: Trading
# Relationship: Replays the pinned VWAP flush-and-reclaim rules on saved ETF bars through the existing Quant LumiBot order path.
from collections import deque
from math import floor
from statistics import fmean
import os
import sys

from study_inputs import FEE, OPENING, OUT, PERIOD, SYMBOLS, read

sys.path.insert(0,str(OPENING/'orb-source-comparison'))
BOT='vwap_reclaim'
SOURCE='https://github.com/flyboy-byte/moomoo-trader/blob/f39df61/mm/evals.py'


def prepare(symbol, reference):
    import pandas as pd
    evidence=read(OPENING/f'{symbol}-evidence.json.gz')['days']
    previous=None; true_ranges=deque(maxlen=14); volumes=deque(maxlen=20); atr=None
    observations=[]; events={}; days={}; signals={}
    for day,info in sorted(evidence.items()):
        raw=info['bars']
        times=[pd.Timestamp(b['timestamp']).tz_convert(reference.TZ) for b in raw]
        included=PERIOD[0]<=day<=PERIOD[1]
        pv=volume=0.; positive=None; crosses=0
        finish=times[-1]+pd.Timedelta(minutes=5)
        expiry=min(finish-pd.Timedelta(minutes=5),times[0]+pd.Timedelta(minutes=375))
        for i,(time,bar) in enumerate(zip(times,raw,strict=True)):
            if included:
                events.setdefault(time,{}).update(day=day,px=bar['open'],expiry=time==times[-1],reclaimExpiry=time>=expiry)
                observations.append(dict(time=time,**{k:bar[k] for k in ('open','high','low','close','volume')}))
            high=bar['high']; low=bar['low']; close=bar['close']
            tr=max(high-low,abs(high-previous),abs(low-previous)) if previous is not None else high-low
            true_ranges.append(tr); volumes.append(bar['volume']); previous=close
            if len(true_ranges)==14:
                atr=fmean(true_ranges) if atr is None else (13*atr+tr)/14
            volume+=bar['volume']; pv+=(high+low+close)*bar['volume']/3
            if not volume:
                continue
            vwap=pv/volume
            above=close>vwap
            if positive is not None and above!=positive:
                crosses+=1
            positive=above
            if not included or i+1==len(times):
                continue
            next_time=times[i+1]
            # Record previous completed data on the next tradable bar.
            if i==0:
                days[day]=dict(cutoff=info['cutoff'],actualClose=raw[-1]['close'])
            events.setdefault(next_time,{}).update(completedClose=close,completedVwap=vwap)
            if (times[0]+pd.Timedelta(minutes=15)<=time and next_time<expiry and
                    above and low<vwap and crosses<=1 and len(volumes)==20 and bar['volume']<fmean(volumes) and atr):
                signals[next_time]=[dict(side=1,kind='market',entry=raw[i+1]['open'],stop=close-atr,target=None,
                    knownAt=next_time.isoformat(),until=next_time.isoformat(),crosses=crosses,atr=atr,
                    signalClose=close,signalVwap=vwap)]
        # The event initialization on each bar preserves the preceding observed indicator fields.
    for stamp,event in events.items():
        if 'px' not in event:
            raise ValueError(f'Incomplete prepared VWAP reclaim event {stamp}')
    if len(days)!=251:
        raise ValueError(f'{symbol}: {len(days)} observed sessions')
    return pd.DataFrame(observations).set_index('time'),events,days,{BOT:signals}


def main():
    for name in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
        os.environ[name]='1'
    sys.path.insert(0,str(OPENING/'orb-source-comparison'))
    import annual_public_orbs as ref

    class Reclaim(ref.PublicORB):
        def exits(self,t,bar):
            if self.active is None:
                return
            close=bar.get('completedClose')
            stop=self.active['signal']['stop']
            if (bar['reclaimExpiry'] or close is not None and
                    (close<bar['completedVwap'] or close<stop)):
                self.order_at_bar(self.quantity(),'sell','time-exit' if bar['reclaimExpiry'] else 'source-exit')

        def order_at_bar(self,qty,side,reason,**kwargs):
            if reason=='native-entry':
                daily=sum(t['net'] for t in self.r['trades'] if t['session']==self.day)
                limit=floor(900/(self.pending['entry']*(1+FEE)))
                qty=min(qty,limit)
                if qty<=0 or daily<=-20:
                    return False
            return super().order_at_bar(qty,side,reason,**kwargs)

    ref.NATIVE_INTRADAY_BOTS={**ref.NATIVE_INTRADAY_BOTS,BOT:dict(source=SOURCE,openingMinutes=15,repeated=True,
        rules='17 September frozen setup. Opening flush and reclaim, at most one session VWAP crossing, quiet volume, exit on completed close below VWAP or one entry ATR.',
        adaptation='Research uses fixed SPY/GLD/USO accounts, $900 position cap and $20 loss floor, regular-session SIP and next-bar fills instead of Moomoo quote polling.')}
    output=OUT/'additional-native'
    ref.OUT=output
    for symbol in SYMBOLS:
        result=ref.run_pair(symbol,BOT,6,prepare(symbol,ref),experiment='source-study',strategy_type=Reclaim,output=output)
        print(symbol,BOT,result['trades'],result['netProfit'],flush=True)


if __name__=='__main__':
    main()
