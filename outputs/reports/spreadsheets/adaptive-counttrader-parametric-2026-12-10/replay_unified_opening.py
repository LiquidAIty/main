# Entity: Trading
# Relationship: Executes annual unified opening decisions with the established LumiBot simulator and a common timed exit.
import argparse
import csv
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from collections import defaultdict

from study_inputs import ANNUAL, OPENING, OUT, ROOT, SYMBOLS, read

BOT='unified_opening'
PRIMARY='Opening continuation 30m occupancy'
OUTPUT=OUT/'unified-opening-executed'


def worker(symbol, policies):
    for name in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):
        os.environ[name]='1'
    sys.path[:0]=[str(OPENING/'orb-source-comparison'),str(ANNUAL/'liquidity-aware-count'),str(ROOT/'apps/python-models')]
    import annual_public_orbs as ref
    import pandas as pd

    class TimedOpening(ref.PublicORB):
        def initialize(self,symbol,bot,stage,events,sessions,signals,receipt):
            super().initialize(symbol,bot,stage,events,sessions,signals,receipt)
            self.minutes_before_closing=30

        def block(self,signal,quote,bar,day):
            # The opening selection already applied the requested policy. Allow both sides in the stock simulator.
            return None

    ref.OUT=OUTPUT
    source=dict(source='Unified Opening market-only decision receipts',openingMinutes=30,repeated=False,
                rules='One opening position per session with a completed 30-minute Market Memory zone.',
                adaptation='Common comparison: one cash-funded position, no pyramiding, timed exit 30m before the exchange close.')
    ref.NATIVE_INTRADAY_BOTS={**ref.NATIVE_INTRADAY_BOTS,BOT:source}
    days=read(OPENING/f'{symbol}-evidence.json.gz')['days']
    scored=read(ANNUAL/'scope.json')['scoredSessions']
    with (OUT/'unified-opening-decisions.csv').open(encoding='utf-8-sig',newline='') as handle:
        saved={row['session']:row for row in csv.DictReader(handle)
               if row['ticker']==symbol and row['method']==PRIMARY and row['confirmed']=='True'}
    prices=[]; events={}; sessions={}; entries={policy:defaultdict(list) for policy in policies}
    for date in scored:
        bars=days[date]['bars']
        row=saved.get(date)
        cutoff=pd.Timestamp(bars[-6]['timestamp']).tz_convert(ref.TZ)
        sessions[date]=dict(timedExit=cutoff.isoformat(),**({'openingDecision':row} if row else {}))
        for i,b in enumerate(bars):
            t=pd.Timestamp(b['timestamp']).tz_convert(ref.TZ)
            prices.append(dict(time=t,**{k:b[k] for k in ('open','close','high','low','volume')}))
            events[t]=dict(day=date,px=b['open'],expiry=i==len(bars)-6)
            if row is None or pd.Timestamp(row['time'])!=t or t>=cutoff:
                continue
            for policy in policies:
                if policy=='strict' and row['strict']!='validated':
                    continue
                entries[policy][t].append(dict(side=int(row['side']),kind='market',entry=b['open'],stop=None,target=None,
                    knownAt=t.isoformat(),until=t.isoformat(),openingEvidence=row['evidence']))
    frame=pd.DataFrame(prices).set_index('time')
    results=[]
    for policy in policies:
        prepared=frame,events,sessions,{BOT:entries[policy]}
        arm=policy+'-bidirectional'
        summary=ref.run_pair(symbol,BOT,6,prepared,experiment=arm,strategy_type=TimedOpening,output=OUTPUT)
        name=f'{symbol}-{ref.mode(BOT,6)}--{arm}.json.gz'
        path=OUTPUT/'receipts'/name
        receipt=read(path)
        receipt['settings']['execution']='LumiBot saved five-minute opens. Flatten 30m before the official exchange close.'
        receipt['settings']['openingPolicy']=policy
        assert receipt['sessions']==scored and receipt['flatAtCutoff']==scored and not receipt['endingQuantity']
        expected=0
        for t,signals in entries[policy].items():
            expected+=len(signals)
        for trade in receipt['trades']:
            assert pd.Timestamp(trade['exit']['time'])==pd.Timestamp(sessions[trade['session']]['timedExit'])
        ref.write(path,receipt)
        results.append(dict(symbol=symbol,policy=policy,eligible=expected,receipt=str(path),
            longFills=sum(t['direction']==1 for t in receipt['trades']),shortFills=sum(t['direction']==-1 for t in receipt['trades']),
            lossWeightedProfit=summary['grossProfits']+2*summary['grossLosses'],**summary))
        print(symbol,policy,summary['trades'],summary['netProfit'],flush=True)
    return results


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--symbols',nargs='+',choices=SYMBOLS,default=list(SYMBOLS))
    parser.add_argument('--policies',nargs='+',choices=('market-only','strict'),default=['market-only','strict'])
    options=parser.parse_args()
    from study_inputs import write_csv
    with ProcessPoolExecutor(max_workers=len(options.symbols)) as pool:
        jobs=[pool.submit(worker,s,options.policies) for s in options.symbols]
        write_csv('unified-opening-broker-bidirectional-results.csv',[row for job in jobs for row in job.result()])


if __name__=='__main__':
    main()
