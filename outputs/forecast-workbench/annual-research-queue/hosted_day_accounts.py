# Entity: Trading
# Relationship: Compares each original day bot with the same rules and dedicated reserve under a confirmed executed swing position.
import os
os.environ['IS_BACKTESTING']='true'
from collections import defaultdict
from math import fsum,isclose
from session_inputs import FIRST,LAST,HOLDOUT,ROOT,read_gzip,write_gzip,read
from swing_alignment import records
from session_controls import SessionMarket,NativeAccount
from swing_aligned_day import SwingAlignedDay
from trend_reversion_scalper import OUT,at,parent_history

def study(host_ref,controls):
    ticker=host_ref['ticker']
    target=OUT/('bot-pairs-'+ticker+'.json.gz')
    if target.exists():return read_gzip(target)
    host=read_gzip(ROOT/ticker/'host-evidence.json.gz')
    assert host_ref['receipt']==host['receipt']
    market=SessionMarket(ticker)
    context=read_gzip(ROOT/ticker/'session-context.json.gz')
    market.memory.update(context.get('memory',{}))
    prices={p['session']:p for p in market.daily}
    days={day:([(at(b['timestamp']),at(b['availableAfter']),b['open'],b['low'],b['high'],b['close']) for b in info['bars']],{},not info['complete']) for day,info in market.source['days'].items() if FIRST<=day<=LAST}
    history=parent_history(host,prices,days)
    assert all(s['stop_bar'] is None and not s['add'] for s in history)
    supported={s['day']:s['allowed'] and s['open_qty']>0 for s in history}
    rows=[]
    for c in controls:
        bot=c['bot']
        def account(gated):
            engine=SwingAlignedDay(market,bot,10000.) if gated else NativeAccount(market,bot,10000.)
            if gated:engine.support=supported
            result=engine.run(HOLDOUT,LAST)
            assert engine.units==0 and abs(engine.cash-10000.-fsum(t['net'] for t in result['trades']))<.01
            assert all(e['cash']>=-.005 for e in result['equity'])
            if gated:assert all(supported[t['session']] for t in result['trades'])
            return result['trades']
        original=account(False)
        hosted=account(True) if any(supported[d] for d in market.sessions if d>=HOLDOUT) else []
        rows.append(dict(ticker=ticker,host=host['bot'],bot=bot,parent_receipt=host['receipt'],
             receipt=c['receipt'],original=original,hosted=hosted))
    def plain(x):
        import json
        return json.loads(json.dumps(x,default=lambda v:v.item(),allow_nan=False))
    write_gzip(target,plain(rows))
    return rows

if __name__=='__main__':
    import sys
    grouped=defaultdict(list)
    for c in records('session-backtests.csv'):grouped[c['ticker']].append(c)
    for h in records('swing-hosts.csv'):
        if len(sys.argv)>1 and h['ticker'] not in sys.argv[1:]:continue
        rows=study(h,grouped[h['ticker']])
        print(h['ticker'],len(rows),sum(len(r['original']) for r in rows),sum(len(r['hosted']) for r in rows),flush=True)
