# Entity: Trading
# Relationship: Replays the development-selected swing filter against the original flat-at-close session accounts on the later evaluation period.
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from math import fsum, isclose
from swing_alignment import aligned, records, read_gzip, ROOT, export, HOLDOUT, LAST
from session_inputs import write_gzip, NY
from session_controls import SessionMarket, NativeAccount


class SwingAlignedDay(NativeAccount):
    """Apply the previous completed swing decision only to the opening of exposure."""

    def block(self,signal,quote,bar,day):
        if not self.support[self.day]:return 'swing context absent'
        return super().block(signal,quote,bar,day)


def score(trades,capital):
    peak=equity=capital
    drawdown=principal=0.
    for t in trades:
        assert t['entry']['side']=='buy' and t['exit']['side']=='sell'
        assert t['entry']['quantity']==t['exit']['quantity'] and t['session']>=HOLDOUT
        principal=max(principal,t['entry']['price']*t['entry']['quantity'])
        equity+=t['net']
        peak=max(peak,equity)
        drawdown=max(drawdown,1-equity/peak)
    return dict(trades=len(trades),net=equity-capital,fees=fsum(t['fees'] for t in trades),
                gross_losses=fsum(max(0,-t['net']) for t in trades),closed_trade_drawdown=drawdown,
                peak_commitment=principal,pnl_per_1000=(equity-capital)*1000/principal if principal else None)


def compare(item):
    provider,originals=item
    symbol=provider['ticker']
    directory=ROOT/symbol
    decisions=read_gzip(directory/'swing-observations.json.gz')[provider['receipt']]
    permissions=aligned(decisions)
    for date,cutoff,_,_ in decisions:
        assert datetime.fromisoformat(cutoff)<datetime.fromisoformat(date+'T09:30:00').replace(tzinfo=NY)
    permitted=[permissions[d] for d in permissions if HOLDOUT<=d<=LAST]
    market=None
    out=[]
    for control in originals:
        bot=control['bot']
        archived=read_gzip(directory/(control['receipt']+'.json.gz'))
        assert (archived['ticker'],archived['bot'])==(symbol,bot)
        # Each original account is flat overnight. Start both arms from the same saved cash.
        previous=next(r for r in reversed(archived['equity']) if r['time'][:10]<HOLDOUT)
        assert previous['invested']==0
        capital=previous['equity']
        baseline=[t for t in archived['trades'] if t['session']>=HOLDOUT]
        before=score(baseline,capital)
        assert isclose(capital+before['net'],archived['equity'][-1]['equity'],abs_tol=.005)
        gated_file=directory/('aligned-'+control['receipt'][:20]+'-'+provider['receipt'][:20]+'.json.gz')
        if all(permitted):
            trades=baseline
            source='all sessions authorized'
        elif not any(permitted):
            trades=[]
            source='no sessions authorized'
        elif gated_file.exists():
            replay=read_gzip(gated_file)
            assert replay['provider']==provider['receipt'] and replay['original']==control['receipt']
            trades=replay['trades']
            source='gated replay'
        else:
            if market is None:
                market=SessionMarket(symbol)
                market.memory.update(read_gzip(directory/'session-context.json.gz')['memory'])
            account=SwingAlignedDay(market,bot,capital)
            account.support=permissions
            replay=account.run(HOLDOUT,LAST)
            assert replay['flatAtCutoff']==[d for d in archived['flatAtCutoff'] if d>=HOLDOUT]
            trades=replay['trades']
            assert isclose(fsum(t['net'] for t in trades),account.cash-capital,abs_tol=.005)
            import json
            compact=json.loads(json.dumps(trades,default=lambda x:x.item(),allow_nan=False))
            write_gzip(gated_file,dict(trades=compact,provider=provider['receipt'],original=control['receipt'],
                capital=capital,sessions=replay['flatAtCutoff']))
            source='gated replay'
        assert all(permissions[t['session']] for t in trades)
        after=score(trades,capital)
        out.append(dict(ticker=symbol,bot=bot,category=control['category'],provider=provider['bot'],
            provider_receipt=provider['receipt'],source=source,control_receipt=control['receipt'],
            starting_cash=capital,first=HOLDOUT,last=LAST,permitted_sessions=sum(permissions[d] for d in archived['sessions'] if d>=HOLDOUT),
            net_difference=after['net']-before['net'],
            **{'original_'+k:v for k,v in before.items()},**{'aligned_'+k:v for k,v in after.items()}))
    print(symbol,len(out),'comparisons',flush=True)
    return out


if __name__=='__main__':
    grouped=defaultdict(list)
    for r in records('session-backtests.csv'):grouped[r['ticker']].append(r)
    providers=records('swing-hosts.csv')
    assert len(providers)==18 and all(len(grouped[r['ticker']])==20 for r in providers)
    with ProcessPoolExecutor(max_workers=3) as pool:
        rows=[v for group in pool.map(compare,[(p,grouped[p['ticker']]) for p in providers]) for v in group]
    assert len(set(r['control_receipt'] for r in rows))==360
    export('day-trading-gated-comparison.csv',rows)
    print('completed',len(rows),'positive',sum(x['aligned_net']>0 for x in rows),flush=True)
