# Entity: Trading
# Relationship: Reconciles saved annual decisions and measures forward direction and recovery on observed session and hourly prices.
import csv
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import mean,median
from zoneinfo import ZoneInfo
from session_inputs import HERE, ROOT, FIRST, LAST, HOLDOUT, read, write_gzip, read_gzip, observed
from app.python_models.postgres import connect_postgres

def export(name, rows):
    with (HERE/name).open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)


def decisions(db, ticker, rows, project, deck, card):
    cache=ROOT/ticker/'swing-observations.json.gz'
    keys={r['annual_receipt_id']:r['bot'] for r in rows}
    if cache.exists():
        data=read_gzip(cache)
        if set(data)==set(keys):return data
    result={}
    for study in sorted(set(r['annual_study_id'] for r in rows)):
        stream=db.execute("""SELECT e->>'id',e#>>'{genome,genes,baseBot}',
          (SELECT jsonb_agg(jsonb_build_array(t->>'session',t->>'cutoff',t->>'positionDirection',t->>'action')
                           ORDER BY seq)
           FROM jsonb_array_elements(e->'decisions') WITH ORDINALITY AS a(t,seq))
          FROM ag_catalog.trading_lifecycle_runs r CROSS JOIN LATERAL jsonb_array_elements(lifecycle_events) e
          WHERE project_id=%s AND deck_id=%s AND card_id=%s AND lifecycle_run_id=%s AND status='completed'
          AND data_provenance#>>'{definition,ticker}'=%s AND data_provenance#>>'{definition,periodMode}'='bot_only'
          AND e->>'status'='completed' AND e->>'phase'='training'""",(project,deck,card,study,ticker))
        for rid,bot,events in stream:
            if rid not in keys:continue
            assert bot==keys[rid] and len(events)==250,(ticker,bot,len(events))
            result[rid]=events
    if set(result)!=set(keys):raise ValueError('Receipt mismatch on '+ticker)
    write_gzip(cache,result)
    return result


def fraction(flags):
    return mean(flags) if flags else None


def summarize(active,days,bars,dev):
    signals=[];persist=[];exits=[];down=[];callbacks=[];holds=[]
    bad=[];first=[];confirmed=[];pairs=0
    all_days=[d for d in days if (d<HOLDOUT)==dev]
    base=[]
    for i,d in enumerate(all_days):
        future=all_days[i:i+5]
        candle=bars[d]
        price=candle['open']
        if active[d]:
            signals.append(candle['close']>price)
            if i and active[all_days[i-1]]:pairs+=1
        if len(future)<5:continue
        up=bars[future[-1]]['close']>price
        base.append(up)
        if i and active[all_days[i-1]] and not active[d]:exits.append(up)
        if not active[d]:continue
        persist.append(up)
        if candle['close']>=price:continue
        later=[bars[date] for date in future[1:]]
        rec=next((n for n,c in enumerate(later,1) if c['close']>=price),None)
        down.append(rec is not None)
        if rec is not None:holds.append(rec)
        bad.append(min(c['low']/price-1 for c in later[:rec]))
        callbacks.append(bool(active[future[1]])==(rec is not None))
        if active[future[1]]:first.append(rec is not None)
        else:confirmed.append(rec is None)
    hit=fraction(persist);benchmark=fraction(base)
    return dict(sessions=len(all_days),long_days=len(signals),next_open_close_up=fraction(signals),
        consecutive_long_pairs=pairs,five_day_samples=len(persist),five_day_up=hit,unconditional_five_day_up=benchmark,
        lift=hit-benchmark if hit is not None else None,
        removed_long_samples=len(exits),up_after_long_removed=fraction(exits),
        adverse_closes=len(down),recovered_by_fifth_close=fraction(down),not_recovered_by_fifth_close=len(down)-sum(down),
        median_additional_closes_to_recovery=median(holds) if holds else None,
        mean_low_vs_original_open=fraction(bad),pullback_label_agreement=fraction(callbacks),
        kept_long_samples=len(first),kept_long_recovery=fraction(first),
        dropped_long_samples=len(confirmed),dropped_long_nonrecovery=fraction(confirmed))


def direction(project,deck,card):
    with (HERE/'original-104-matrix.csv').open(encoding='utf-8-sig') as f:matrix=list(csv.DictReader(f))
    assert len(matrix)==1872
    for r in matrix:
        r['role']=r['role'].replace('native strategy','Original rules')
    summary=[];frozen=[];timing=[]
    with connect_postgres() as db:
        for ticker in sorted(set(r['ticker'] for r in matrix)):
            rows=[r for r in matrix if r['ticker']==ticker]
            records=decisions(db,ticker,rows,project,deck,card)
            daily={b['session']:b for b in read(ROOT/ticker/'market.json')['rows'] if FIRST<=b['session']<=LAST}
            days=sorted(daily)
            assert len(days)==250
            signals={}
            for row in rows:
                rid=row['annual_receipt_id']
                active={}
                for day,stamp,position,action in records[rid]:
                    assert datetime.fromisoformat(stamp)<datetime.fromisoformat(day+'T09:30:00').replace(tzinfo=ZoneInfo('America/New_York'))
                    active[day]=action in ('ENTER','ADD') or (position=='long' and action!='EXIT')
                assert sorted(active)==days
                signals[row['bot']]=active
                dev=summarize(active,days,daily,True)
                test=summarize(active,days,daily,False)
                summary.append(dict(ticker=ticker,bot=row['bot'],receipt=rid,cadence=row['cadence'],
                    **{'development_'+k:v for k,v in dev.items()},**{'validation_'+k:v for k,v in test.items()}))
            eligible=[r for r in summary if r['ticker']==ticker and r['bot']!='buy_and_hold' and
                      r['development_five_day_samples']>=30 and r['development_lift']>0]
            if not eligible:continue
            pick=sorted(eligible,key=lambda r:(-r['development_lift'],-r['development_five_day_samples'],r['bot']))[0]
            frozen.append(pick)
            active=signals[pick['bot']]
            # Hourly endpoints are observations. No fills, borrowed buying power or exits are inferred.
            source=observed(ticker)
            for i,day in enumerate(days):
                if not active[day] or not source['days'][day]['complete']:continue
                bars=source['days'][day]['bars']
                opening=bars[0]['open']
                for n in range(12,len(bars),12):
                    end=bars[n-1]
                    if end['close']>=opening:continue
                    split=day<HOLDOUT
                    horizon=days[i:i+5]
                    if len(horizon)<5 or (horizon[-1]<HOLDOUT)!=split:continue
                    if any(not source['days'][d]['complete'] for d in horizon):continue
                    after=[(d,b) for d in horizon for b in source['days'][d]['bars'] if b['timestamp']>=end['availableAfter']]
                    recovery=next((j for j,(_,b) in enumerate(after) if b['high']>=opening),None)
                    window=after[:recovery+1] if recovery is not None else after
                    timing.append(dict(ticker=ticker,bot=pick['bot'],receipt=pick['receipt'],session=day,
                        phase='development' if split else 'validation',hour=n//12,available=end['availableAfter'],
                        opening=opening,observed=end['close'],recovered=recovery is not None,
                        bars_through_first_touch=recovery+1 if recovery is not None else None,
                        same_session=window[-1][0]==day if recovery is not None else None,
                        adverse_low=min(b['low'] for _,b in window)/end['close']-1,
                        context_lost=any(not active[d] for d,_ in window)))
            print(ticker,len(records),pick['bot'],flush=True)
    export('swing-direction.csv',summary)
    export('swing-context-selection.csv',frozen)
    export('swing-pullback-observations.csv',timing)
    export('baseline-annual-results.csv',matrix)
    print(len(summary),len(frozen),len(timing))

if __name__=='__main__':
    import sys
    direction(*sys.argv[1:])
