# Entity: Trading
# Relationship: Reconciles the saved Trend Reversion Scalper ledgers and measures matched policy differences by host, method, interval and cost.
from collections import defaultdict, Counter
from math import fsum,isclose
from statistics import median
from pathlib import Path
import csv, gzip, json

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'trend-reversion-scalper'

def read(name):
    with (OUT/name).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))

def write(name,rows):
    with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

def drawdown(start,values):
    worst=0.
    peak=start
    for v in values:
        peak=max(peak,start+v)
        worst=max(worst,1-(start+v)/peak)
    return 100*worst

def audit():
    results=read('results.csv')
    assert len(results)==7200
    by_id={row['id']:row for row in results}
    assert len(by_id)==len(results)
    groups=defaultdict(list)
    totals=defaultdict(lambda:defaultdict(lambda:[0.,0.]))
    ledgers=defaultdict(list)
    holes=read('unrecovered.csv')
    events=read('account-events.csv')
    for t in read('closed-lots.csv'):
        assert isclose(float(t['basis']),float(t['q'])*float(t['entry_price'])+float(t['entry_fee']),abs_tol=.005)
        ledgers[t['id']].append(t)
    transfers=[t for t in events if t['kind']=='transfer']
    for t in transfers:
        assert float(t['realized_change'])==0
        assert int(t['original_order'])==int(t['actual_purchase'])+int(t['quantity'])
        assert float(t['actual_purchase'])>=0
    assert len(transfers)==sum(int(r['transferred']) for r in results)
    assert len(holes)==sum(int(r['open_lots']) for r in results)
    for move in events:
        if move['kind']=='reserve':
            assert float(move['available'])>=-.005 and float(move['remaining'])>=-.005
    seen=set()
    with gzip.open(OUT/'all-equity.jsonl.gz','rt') as f:
        for line in f:
            identity,curve=json.loads(line)
            assert identity not in seen
            seen.add(identity)
            r=by_id[identity]
            key=tuple(r[k] for k in ('cohort','period','method','policy','slippage_bp'))
            groups[key].append(r)
            assert len(curve)=={'annual':250,'development':192,'validation':58}[r['period']]
            assert all(a[0]<b[0] for a,b in zip(curve,curve[1:]))
            assert int(r['entries'])==len(ledgers[identity])+int(r['open_lots'])
            assert int(r['exits'])+int(r['parent_exits'])==len(ledgers[identity])
            assert isclose(fsum(float(v['increment']) for v in ledgers[identity]),float(r['incremental_realized']),abs_tol=.005)
            for x in curve:
                assert min(x[11],x[15])>=-.005
                assert abs(x[2]-x[1]-x[3])<.005 and abs(x[5]-x[4]-x[6])<.005
                if not x[14]:assert abs(x[7]-x[3]+x[6])<.005
                if x[13]:assert abs(x[7]-x[10]+x[8])<.005
                totals[key][x[0]][0]+=x[1]
                totals[key][x[0]][1]+=x[2]
    assert seen==set(by_id)
    summary=[]
    diffs=[]
    for key,rows in sorted(groups.items()):
        cohort,period,method,policy,bp=key
        assert len(rows)==(18 if cohort=='primary' else 7)
        active=[r for r in rows if int(r['entries'])]
        data=dict(zip(('cohort','period','method','policy','slippage_bp'),key))
        data.update(active=len(active),positive=sum(float(r['incremental_marked'])>.005 for r in rows),
            negative=sum(float(r['incremental_marked'])<-.005 for r in rows))
        for k in ('capital','host_marked','host_realized','host_open','host_losses','hosted_marked','hosted_realized',
                  'hosted_open','hosted_losses','incremental_marked','incremental_realized','incremental_fees',
                  'entries','exits','profitable','retained','transferred','retained_profitable','open_lots',
                  'retained_open','retained_value','retained_basis','overnight_basis_sessions','nights','overlap_gap',
                  'post_exit_days','parent_exits','invalidation','trail_exit','gap','parent_adds','add_overlap','add_too_small'):
            data[k]=fsum(float(r[k]) for r in rows)
        daily=totals[key].values()
        top=max(rows,key=lambda r:float(r['incremental_marked']))
        data.update(dd_host=drawdown(data['capital'],[x[0] for x in daily]),
                    dd_hosted=drawdown(data['capital'],[x[1] for x in daily]),
                    best_ticker=top['ticker'],ex_best=data['incremental_marked']-float(top['incremental_marked']),
                    worst_open=min(float(r['worst_retained_mark']) for r in rows),
                    median_per_1000=median(float(r['per_1000']) for r in active) if active else None)
        summary.append(data)
        if policy not in ('D_recover','D_follow','E_transfer'):continue
        bench={'D_recover':'C_trail','D_follow':'C_trail','E_transfer':'D_follow'}[policy]
        paired=groups[(cohort,period,method,bench,bp)]
        raw={r['ticker']:float(r['incremental_marked']) for r in paired}
        diff={r['ticker']:float(r['incremental_marked'])-raw[r['ticker']] for r in rows}
        diffs.append(dict(cohort=cohort,period=period,method=method,policy=policy,comparator=bench,
            slippage_bp=bp,marked_delta=fsum(diff.values()),better=sum(v>.005 for v in diff.values()),
            worse=sum(v<-.005 for v in diff.values()),unchanged=sum(abs(v)<=.005 for v in diff.values()),
            excluding_largest=fsum(diff.values())-max(diff.values())))
    write('policy-summary.csv',summary)
    write('paired-differences.csv',diffs)
    mapping={
        'opening_gap_fade':'Gap fade','opening_gap_reversal':'Volatility-adjusted gap reversal',
        'scalp_bollinger_reversion':'Bollinger overshoot and midpoint recovery',
        'scalp_vwap_ema_pullback':'EMA pullback and VWAP recovery',
        'session_mfi_divergence':'Negative momentum exhaustion',
        'session_sweep_fvg':'Sweep and reclaim','scalp_orb_vwap_retest':'VWAP reclaim after breakout',
        'scalp_macd_band_momentum':'Momentum continuation','session_volume_surge':'Volume confirmation',
        'vwap_trend':'VWAP directional context','noise_area_momentum':'Time-of-day deviation',
        'opening_session_momentum':'Opening to late-session continuation','opening_gap_continuation':'Gap continuation',
        'orb_reference_memory':'Opening breakout with liquidity protection'}
    with (ROOT/'strategy-coverage.csv').open(encoding='utf-8-sig') as f:
        registry={r['bot']:r for r in csv.DictReader(f)}
    controls=read('day-controls.csv')
    report=[]
    for bot in sorted({r['bot'] for r in controls}):
        rows=[r for r in controls if r['bot']==bot and r['period']=='validation']
        assert len(rows)==18
        source=registry[bot]
        report.append(dict(bot=bot,role=mapping.get(bot,'Opening range breakout control'),
            timeframe=source['timeframe'],source=source['source'],rule=source['rules'] or source['adaptation'],
            license=source['license'],annual_profitable=source['profitable'],validation_trades=sum(int(r['trades']) for r in rows),
            validation_positive=sum(float(r['profit'])>0 for r in rows),validation_net=fsum(float(r['profit']) for r in rows),
            stressed_net=fsum(float(r['stressed_net']) for r in rows)))
    write('day-methods.csv',report)
    print('Verified',len(seen),'histories',len(holes),'open lot records',len(transfers),'transfer records')
    for r in summary:
        if r['period']=='validation' and r['slippage_bp']=='2' and (r['cohort']=='primary' or r['transferred']):
            print(r['cohort'],r['method'],r['policy'],int(r['entries']),int(r['retained']),int(r['transferred']),
                  int(r['open_lots']),round(r['incremental_realized'],2),round(r['incremental_marked'],2),
                  round(r['ex_best'],2),round(r['dd_hosted'],3))


if __name__=='__main__':audit()
