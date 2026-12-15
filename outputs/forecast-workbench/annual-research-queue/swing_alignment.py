# Entity: Trading
# Relationship: Reconciles completed session studies with their fills and compares observed trade outcomes with prior swing context.
from collections import Counter,defaultdict
from datetime import datetime
from math import fsum,isclose
from statistics import median
import csv
import sys
from swing_direction import HERE,ROOT,FIRST,LAST,HOLDOUT,read_gzip,observed,export,connect_postgres

def records(name):
    with (HERE/name).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))

def aligned(direction):
    return {day:action in ('ENTER','ADD') or (pos=='long' and action!='EXIT')
            for day,_,pos,action in direction}

def test_pullbacks():
    selection=records('swing-context-selection.csv')
    observations=[]
    for row in selection:
        ticker=row['ticker']
        signal=aligned(read_gzip(ROOT/ticker/'swing-observations.json.gz')[row['receipt']])
        days=sorted(day for day in signal if day>=HOLDOUT)
        source=observed(ticker)['days']
        for i,day in enumerate(days[:-4]):
            window=days[i:i+5]
            if not all(source[d]['complete'] for d in window):continue
            tape=source[day]['bars']
            target=tape[0]['open']
            first=next((j for j in range(12,len(tape),12) if tape[j-1]['close']<target),None)
            if first is None:continue
            mark=tape[first-1]
            after=tape[first:]+[b for d in window[1:] for b in source[d]['bars']]
            hit=next((n for n,b in enumerate(after) if b['high']>=target),None)
            span=after[:hit+1] if hit is not None else after
            through=span[-1]['timestamp'][:10]
            observations.append(dict(ticker=ticker,bot=row['bot'],signal_receipt=row['receipt'],long_context=signal[day],
                day=day,hour=first//12,cutoff=mark['availableAfter'],mark=mark['close'],target=target,
                recovered=hit is not None,first_touch_bar=span[-1]['timestamp'] if hit is not None else None,
                same_session=hit is not None and through==day,measured_trading_minutes=len(span)*5,
                hours_to_observation_end=(datetime.fromisoformat(span[-1]['availableAfter'])-datetime.fromisoformat(mark['availableAfter'])).total_seconds()/3600,
                adverse_low=min(b['low'] for b in span)/mark['close']-1,
                context_lost=any(not signal[d] for d in window if d<=through) if signal[day] else None))
    export('reversion-first-hourly-deviations.csv',observations)
    for state in [True,False]:
        group=[r for r in observations if r['long_context']==state]
        recovered=[r for r in group if r['recovered']]
        print('long,observed,recovered,same-session,recovered intact,median trading minutes to touch,median adverse,worst adverse',
            state,len(group),len(recovered),sum(r['same_session'] for r in recovered),
            sum(r['context_lost']==False for r in recovered),median(r['measured_trading_minutes'] for r in recovered),
            median(r['adverse_low'] for r in group),min(r['adverse_low'] for r in group))
    # Compare within ticker and first deviation hour. Equal weight per eligible long-context observation.
    reference=defaultdict(list)
    for r in observations:
        if not r['long_context']:reference[r['ticker'],r['hour']].append(r['recovered'])
    common=[r for r in observations if r['long_context'] and reference[r['ticker'],r['hour']]]
    print('common support, recoveries, equivalent no-long rate',len(common),sum(r['recovered'] for r in common),
          fsum(sum(a)/len(a) for r in common if (a:=reference[r['ticker'],r['hour']]))/len(common))
    return selection

def reconcile(project,deck,card,selection):
    selected={r['ticker']:r for r in selection}
    record=[];context=[];opportunities=[];receipts=set()
    with connect_postgres() as db:
        studies=db.execute("""SELECT lifecycle_run_id,status,data_provenance->'definition',data_provenance->'coverage',
            jsonb_array_length(lifecycle_events),error_code FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND data_provenance#>>'{definition,timeframe}'='5Min'
            AND data_provenance->>'methodology'='session controls' ORDER BY created_at DESC""",(project,deck,card)).fetchall()
        for sid,status,d,c,n,error in studies:
            ticker=d['ticker']
            if d['first']!=FIRST or d['last']!=LAST or ticker not in selected:continue
            if status!='completed':
                print('Separate submission',sid,ticker,status,n,error)
                continue
            assert n==d['budget'] and c['newForecasts']==0
            guide=selected[ticker]
            signal=aligned(read_gzip(ROOT/ticker/'swing-observations.json.gz')[guide['receipt']])
            for rid,bot,category,source,m in db.execute("""SELECT e->>'id',e#>>'{genome,genes,baseBot}',
                e#>>'{genome,genes,strategyCategory}',e->>'sourceReceipt',e->'metrics'
                FROM ag_catalog.trading_lifecycle_runs CROSS JOIN LATERAL jsonb_array_elements(lifecycle_events) e
                WHERE lifecycle_run_id=%s AND e->>'status'='completed'""",(sid,)):
                assert rid not in receipts and (HERE/source).resolve().is_relative_to(ROOT.resolve())
                receipts.add(rid)
                saved=read_gzip(HERE/source)
                trades=saved['trades']
                assert saved['bot']==bot and saved['ticker']==ticker and len(trades)==m['trades']
                assert len(saved['flatAtCutoff'])==c['evaluationSessions'] and len(saved['fills'])==2*len(trades)
                assert isclose(fsum(t['net'] for t in trades),m['pnl'],abs_tol=.005)
                assert isclose(fsum(t['fees'] for t in trades),m['fees'],abs_tol=.005)
                assert isclose(m['gross_wins']-m['gross_losses'],m['pnl'],abs_tol=.005)
                record.append(dict(ticker=ticker,bot=bot,category=category,study=str(sid),receipt=rid,
                    first=FIRST,last=LAST,sessions=c['evaluationSessions'],excluded=c['excludedSessions'],**m))
                validation=[t for t in trades if t['session']>=HOLDOUT]
                for state in (True,False):
                    subset=[t for t in validation if signal[t['session']]==state]
                    context.append(dict(ticker=ticker,bot=bot,provider=guide['bot'],receipt=rid,long_context=state,
                        trades=len(subset),profitable=sum(t['net']>0 for t in subset),net=fsum(t['net'] for t in subset),
                        losses=fsum(-min(0,t['net']) for t in subset),fees=fsum(t['fees'] for t in subset),
                        gross_entry_principal=fsum(t['entry']['price']*t['entry']['quantity'] for t in subset)))
                for t in validation:
                    opportunities.append(dict(ticker=ticker,bot=bot,provider=guide['bot'],receipt=rid,
                        long_context=signal[t['session']],entry=t['entry']['time'],exit=t['exit']['time'],
                        net=t['net'],fees=t['fees'],committed=t['entry']['price']*t['entry']['quantity']))
    print('reconciled',len(record),Counter(r['category'] for r in record))
    if len(record)!=360:return
    assert len(set((r['ticker'],r['bot']) for r in record))==360
    export('session-backtests.csv',record)
    export('swing-alignment.csv',context)
    export('swing-alignment-trades.csv',opportunities)
    for name in ['Day trading','Scalping','Opening range']:
        rows=[r for r in record if r['category']==name]
        print(name,'profits, losses, flat, no trades, trade count',sum(r['pnl']>0 for r in rows),
              sum(r['pnl']<0 for r in rows),sum(r['pnl']==0 for r in rows),sum(not r['trades'] for r in rows),sum(r['trades'] for r in rows))
    for flag in (True,False):
        rows=[r for r in context if r['long_context']==flag]
        print('alignment, trades, wins, net per $10k gross purchases',flag,sum(r['trades'] for r in rows),
              sum(r['profitable'] for r in rows),10000*fsum(r['net'] for r in rows)/fsum(r['gross_entry_principal'] for r in rows))
    paired=[]
    by={(r['ticker'],r['bot']):r for r in record}
    for ticker in selected:
        base=by[ticker,'orb_reference'];memory=by[ticker,'orb_reference_memory']
        paired.append(dict(ticker=ticker,sessions=base['sessions'],control=base['pnl'],memory=memory['pnl'],
                           difference=memory['pnl']-base['pnl'],control_profit=base['pnl']>0,
                           control_receipt=base['receipt'],memory_receipt=memory['receipt']))
    export('opening-range-comparison.csv',paired)
    print('opening range improved, flat, worse',*[sum(op(r['difference']) for r in paired) for op in
        (lambda x:x>.005,lambda x:abs(x)<=.005,lambda x:x<-.005)])

if __name__=='__main__':
    if len(sys.argv)==1:test_pullbacks()
    else:reconcile(*sys.argv[1:],records('swing-context-selection.csv'))
