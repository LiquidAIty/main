# Entity: Trading
# Relationship: Screens saved day-bot entry times on the development period and freezes each ticker's pullback signal source.
from collections import defaultdict
from datetime import datetime
from math import fsum
from swing_alignment import records,read_gzip,export,ROOT,HOLDOUT
from session_inputs import observed,write_gzip

def screen():
    scores=[]
    by_ticker=defaultdict(list)
    for r in records('session-backtests.csv'):by_ticker[r['ticker']].append(r)
    for symbol,group in by_ticker.items():
        location=ROOT/symbol
        source=observed(symbol)['days']
        # Score only executed, flat-at-close entries triggered on a visible pullback.
        bars={}
        for day,info in source.items():
            if not info['bars']:continue
            opening=info['bars'][0]['open']
            for bar in info['bars']:
                bars[datetime.fromisoformat(bar['availableAfter'])]=(bar['close'],opening)
        candidates=[]
        for r in group:
            bot=r['bot']
            record=read_gzip(location/(r['receipt']+'.json.gz'))
            eligible=[]
            for tr in record['trades']:
                if tr['session']>=HOLDOUT:continue
                known=bars.get(datetime.fromisoformat(tr['entry']['time']))
                if known and known[0]<known[1]:eligible.append(tr)
            principal=fsum(t['entry']['price']*t['entry']['quantity'] for t in eligible)
            pnl=fsum(t['net'] for t in eligible)
            # Only a market signal with a known prior-bar decision can be replayed at the next opening.
            signals=sorted(set(t['time'] for t in record['decisions']
                if t.get('approved') and t.get('side')==1 and t.get('kind')=='market'
                and datetime.fromisoformat(t['knownAt'])<=datetime.fromisoformat(t['time'])))
            score=dict(ticker=symbol,bot=bot,receipt=r['receipt'],development_dips=len(eligible),net=pnl,
                per_10000=pnl*10000/principal if principal else None,selected=False,
                development_market_signals=sum(t[:10]<HOLDOUT for t in signals))
            scores.append(score)
            if len(eligible)>=5 and pnl>0 and score['development_market_signals']>=5:
                candidates.append((score,signals))
        if candidates:
            best,times=sorted(candidates,key=lambda x:(-x[0]['per_10000'],x[0]['bot']))[0]
            best['selected']=True
            write_gzip(location/'pullback-signals.json.gz',dict(**best,signals=[t for t in times if t[:10]>=HOLDOUT]))
        print(symbol,len(candidates),best['bot'] if candidates else 'none',flush=True)
    export('day-entry-sources.csv',scores)

if __name__=='__main__':screen()
