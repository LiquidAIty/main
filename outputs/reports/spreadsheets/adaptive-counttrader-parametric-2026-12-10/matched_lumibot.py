# Entity: Trading
# Relationship: Runs independent Count gate and sizing variants through the retained opening-session LumiBot strategy.
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from math import floor
import os
import sys

from episode_tests import sizing_factor
from study_inputs import ANNUAL, OPENING, OUT, PERIOD, ROOT, SYMBOLS, read

sys.path[:0]=[
    str(OPENING/'orb-source-comparison'),
    str(ANNUAL/'liquidity-aware-count'),
    str(ROOT/'apps/python-models'),
]


def worker(symbol, policies):
    import psutil
    proc=psutil.Process()
    available=proc.cpu_affinity()
    selected=[i for i in available if i in (4,5,6,7)]
    if selected:
        proc.cpu_affinity(selected)
    import annual_public_orbs as reference

    class AdaptiveCountScreen(reference.PublicORB):
        def relative_count(self, signal, day):
            return signal['side']*day['count'] if day.get('count') is not None else None

        def block(self, signal, quote, bar, day):
            blocked=super().block(signal,quote,bar,day)
            if blocked:
                return blocked
            relative=self.relative_count(signal,day)
            if self.r['experiment'] in ('C1','C3') and (relative is None or relative<=0):
                return 'Count unavailable' if relative is None else 'Count disagrees or neutral'
            return None

        def order_at_bar(self,qty,side,reason,**kwargs):
            if reason=='native-entry' and self.r['experiment'] in ('C2','C3'):
                relative=self.relative_count(self.pending,self.days[self.day])
                factor=sizing_factor(relative)
                # The compared long-only baselines allocate available cash.
                capped=min(qty,floor(qty*factor))
                if capped<=0:
                    return False
                qty=capped
            return super().order_at_bar(qty,side,reason,**kwargs)

    output=OUT/'executed-replays'
    reference.OUT=output
    raw=read(OPENING/f'{symbol}-evidence.json.gz')['days']
    completed=[]
    for bots in (reference.NEW_REFERENCES,tuple(reference.NATIVE_INTRADAY_BOTS)):
        prepared=reference.prepare(symbol,bots)
        for day,settings in prepared[2].items():
            settings['count']=raw[day]['count']
        for bot in bots:
            for policy in policies:
                summary=reference.run_pair(symbol,bot,6,prepared,experiment=policy,
                                           strategy_type=AdaptiveCountScreen,output=output)
                print(symbol,bot,policy,summary['trades'],summary['netProfit'],flush=True)
                completed.append((symbol,bot,policy))
    return completed


def stocks_worker(symbol,policies):
    import orb_reference
    class CountStocksInPlay(orb_reference.ORBReference):
        def research_entry(self,setup,shares,gates):
            count=setup['count']
            if self.receipt['experiment'] in ('C1','C3'):
                gates['positionRelativeCountPositive']=count is not None and count>0
            if self.receipt['experiment'] in ('C2','C3'):
                shares=min(shares,floor(shares*sizing_factor(count)))
                gates['cash']=shares>0
            return shares,gates
    output=OUT/'executed-replays'/'receipts'
    output.mkdir(parents=True,exist_ok=True)
    for policy in policies:
        path=output/f'{symbol}-reference-20251201-20261130--{policy}.json.gz'
        if not path.exists():
            orb_reference.run(symbol,OPENING,period=PERIOD,experiment=policy,
                              strategy_type=CountStocksInPlay,output=output)
    return [(symbol,'Stocks in Play',policy) for policy in policies]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--policies',nargs='+',choices=('C1','C2','C3'),default=['C1'])
    parser.add_argument('--workers',type=int,choices=(1,2,3),default=2)
    parser.add_argument('--stocks-in-play',action='store_true')
    args=parser.parse_args()
    for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS','OMP_NUM_THREADS'):
        os.environ[key]='1'
    execution=stocks_worker if args.stocks_in_play else worker
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs={pool.submit(execution,symbol,args.policies):symbol for symbol in SYMBOLS}
        for job in as_completed(jobs):
            print('completed',jobs[job],len(job.result()),flush=True)


if __name__=='__main__':
    main()
