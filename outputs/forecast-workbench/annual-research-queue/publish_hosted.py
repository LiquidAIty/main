# Entity: Trading
# Relationship: Verifies matched standalone and hosted trades, computes the existing Optimizer frontier on development data and publishes individual Quant curves.
import sys,csv,json,gzip,math
from pathlib import Path
from collections import defaultdict,Counter
from math import fsum,isclose
from statistics import median
from datetime import datetime
from session_inputs import HERE,ROOT,HOLDOUT,LAST,read_gzip
sys.path.insert(0,str(HERE.parent/'confidence-trader-annual-2025-12-01-to-2026-11-30'))
import evolve_frogtrader as evo

OUT=HERE/'trend-reversion-scalper'
ZONE=OUT/'trade-zone'
RANGE=OUT/'measured-range'
def read(p):
    with p.open(encoding="utf-8-sig") as stream:return list(csv.DictReader(stream))
def write(name,rows):
    if not rows:return
    with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader();w.writerows(rows)
def dd(initial,steps):
    peak=initial;worst=0.
    for step in steps:
        peak=max(peak,initial+step)
        worst=max(worst,1-(initial+step)/peak)
    return worst

def day_results(host,prices,accounts,base):
    symbol=host['ticker']
    assert len(accounts)==20
    sessions=[row[0] for row in base['curve']]
    previous=next(v['equity'] for v in reversed(host['equity']) if v['session']<HOLDOUT)
    assert isclose(base['capital'],previous+10000,abs_tol=.01)
    summary=[];charts=[];by_bot={}
    for account in accounts:
        bot=account['bot']
        assert (account['ticker'],account['parent_receipt'])==(symbol,host['receipt'])
        report=dict(ticker=symbol,parent=host["bot"],bot=bot,id=account['receipt'],reserve=10000)
        running={};events=[]
        for variant in ('original','hosted'):
            cash=10000.;turnover=peak=fees=losses=0.
            daily=defaultdict(float)
            orders=account[variant]
            for i,t in enumerate(orders):
                entry=t["entry"];exit=t["exit"]
                assert t["direction"]==1 and entry["quantity"]==exit["quantity"] and t["session"] in sessions
                q=entry["quantity"]
                cost=q*entry["price"]+entry['fee']
                assert cash+.005>=cost and t["entry"]["side"]=="buy" and exit["side"]=="sell"
                if variant=='hosted':
                    assert host["support"][t["session"]] and base['curve'][sessions.index(t["session"])][12]>0
                    events.append(dict(id=bot+str(i),date=t["session"],label=t["session"]+' '+exit['time'][11:16]+' '+exit['stage'],
                        base=0,extra=t["net"]))
                assert math.isclose(t['net'],q*exit["price"]-exit['fee']-cost,abs_tol=.005)
                turnover+=q*(entry["price"]+exit["price"])
                peak=max(peak,cost)
                fees+=t["fees"];cash+=t["net"]
                daily[t["session"]]+=t["net"]
                losses+=max(0,-t["net"])
            amount=0.;series=[]
            for session in sessions:
                amount+=daily[session];series.append(amount)
            assert abs(series[-1]-(cash-10000))<.005
            running[variant]=series
            for k,v in dict(trades=len(orders),net=cash-10000,fees=fees,losses=losses,
                            peak=peak,dd=dd(10000,series),turnover=turnover,stress_net=cash-10000-.0002*turnover).items():
                report[variant+'_'+k]=v
        report['gate_difference']=report['hosted_net']-report['original_net']
        report['host_net']=base["host_marked"]
        report['combined_net']=base["host_marked"]+report['hosted_net']
        curve=[]
        for i,x in enumerate(base['curve']):
            a=x[1];r=x[4];b=running["hosted"][i]
            curve.append([x[0],a,a+b,b,r,r+b,b,0,0,x[9],0,prices[x[0]]+10000+b,x[12],0,0,10000+b])
        chart=dict(id='day|'+symbol+'|'+bot,method='day/'+bot,policy='day_rules',ticker=symbol,
            cohort="primary",host=host['bot'],host_marked=base['host_marked'],host_realized=base['host_realized'],
            capital=base["capital"],hosted_marked=report['combined_net'],hosted_realized=curve[-1][5],
            incremental_marked=report["hosted_net"],incremental_realized=report["hosted_net"],
            hosted_dd=dd(base['capital'],[v[2] for v in curve]),entries=len(account['hosted']),
            profitable=sum(t['net']>0 for t in account['hosted']),retained=0,transferred=0,
            retained_basis=0,retained_open=0,timeframe='5 min execution',curve=curve,
            independent=running['original'],events=events,allocation=10000)
        report["combined_dd"]=chart["hosted_dd"]
        by_bot[bot]=chart
        summary.append(report);charts.append(chart)
    mm=by_bot['orb_reference_memory'];plain=by_bot['orb_reference']
    mm['plainHosted']=[x[3] for x in plain['curve']]
    mm['plainDay']=plain['independent']
    for i,x in enumerate(mm['curve']):
        original=mm['plainDay'][i]
        gate=mm['plainHosted'][i]-original
        memory=mm['independent'][i]-original
        interaction=(x[3]-mm['plainHosted'][i])-memory
        assert isclose(x[2],fsum([x[1],original,gate,memory,interaction]),abs_tol=.005)
    decomposition=dict(ticker=symbol,host=host['bot'],base=x[1],independent=original,gate=gate,
                       memory=memory,interaction=interaction,hosted_increment=x[3],combined=x[2])
    return summary,charts,decomposition

def booked(r):
    return dict(id=r["lot"],date=r["exit"][:10],label=r["exit"][:10]+" "+r["exit"][11:16]+" "+r['reason'],
                base=0,extra=float(r['increment']))

def publish():
    original=OUT/'base-validation.json.gz'
    if not original.exists():
        raw=json.loads((OUT/'quant-results.json').read_text(encoding='utf8'))
        assert len(raw['rows'])==1200
        with gzip.open(original,'wt',encoding='utf8') as f:json.dump(raw,f,allow_nan=False)
    data=read_gzip(original)
    groups=[(OUT/'results.csv',OUT/'closed-lots.csv','prior controls'),(ZONE/'policy-accounts.csv',ZONE/'trades.csv','touch'),(RANGE/'accounts.csv',RANGE/'closed.csv','range')]
    small=OUT/'range-5000'
    groups.append((small/'accounts.csv',small/'closed.csv','range'))
    rows=data['rows']+read_gzip(ZONE/'curves.json.gz')+read_gzip(RANGE/'curves.json.gz')+read_gzip(small/'curves.json.gz')
    eligible=defaultdict(list);index={};exits=defaultdict(list);reports=[]
    for inputs,fills,source in groups:
        observations=read(inputs)
        for s in observations:
            if float(s['slippage_bp'])!=2:continue
            identity=(s['ticker'],s['host'],s['method'],s['policy'],int(float(s.get('allocation',10000))))
            if s['period']=='development' and float(s["entries"])>0:
                record=dict(status="completed",genome=dict(id=s["id"]),identity=identity,
                    metrics={key:float(s[key]) for key in ('hosted_marked','hosted_dd','peak_scalp_basis')})
                eligible[s['ticker'],source].append(record)
            if s['period']=='validation':index[identity]=source
        for r in read(fills):
            if '|2|validation' in r["id"]:exits[r["id"]].append(booked(r))
        cohorts=defaultdict(list)
        for s in observations:
            if s['slippage_bp']=='2':
                cohorts[s['cohort'],s['period'],s['method'],s['policy']].append(s)
        for k,values in cohorts.items():
            report=dict(source=source,cohort=k[0],period=k[1],method=k[2],policy=k[3],allocation=values[0].get('allocation',10000))
            for field in ('entries','exits','profitable','retained','transferred','open_lots','retained_basis',
                          'retained_open','host_realized','hosted_realized','host_marked','hosted_marked',
                          'incremental_marked','incremental_realized','incremental_fees','overnight_basis_sessions',
                          'invalidation','overlap_gap'):
                report[field]=fsum(float(r[field]) for r in values)
            report.update(active=sum(int(r['entries'])>0 for r in values),
                positive=sum(float(r['incremental_marked'])>.005 for r in values),
                excluding_largest=report['incremental_marked']-max(float(r["incremental_marked"]) for r in values))
            reports.append(report)
    front=set()
    for k,pool in eligible.items():
        measured=evo.selectable(pool,{'hosted_marked':'max','hosted_dd':'min','peak_scalp_basis':'min'},{})
        front.update(q["identity"] for q in next(evo.fronts(measured),[]))
    day=[];interactions=[];parent_map={}
    for ref in read(HERE/"swing-hosts.csv"):
        ticker=ref["ticker"]
        for cohort,filename in [('primary',ROOT/ticker/'host-evidence.json.gz'),('channel',OUT/(ticker+'-channel.json.gz'))]:
            if not filename.exists():continue
            host=read_gzip(filename)
            cash=host["initial"];basis=0.;qty=0;history=[];prices={}
            for v in host["equity"]:
                for fill in host["fills"]:
                    if fill["session"]!=v["session"]:continue
                    if fill["side"]=="buy":
                        allocated=fill["quantity"]*fill["price"]+fill["tradeCost"]
                        basis+=allocated;cash-=allocated;qty+=fill["quantity"]
                    else:
                        assert qty==fill["quantity"]
                        cash+=qty*fill["price"]-fill["tradeCost"];qty=0;basis=0.
                if v["session"]>=HOLDOUT:
                    history.append(basis);prices[v['session']]=cash
            assert len(history)==58
            parent_map[ticker,host['bot']]=history
            if cohort=='primary':
                base=next(r for r in rows if r['ticker']==ticker and r['host']==host['bot'])
                summary,comparisons,change=day_results(host,prices,read_gzip(OUT/('bot-pairs-'+ticker+'.json.gz')),base)
                day.extend(summary);rows.extend(comparisons);interactions.append(change)
    for r in rows:
        key=(r['ticker'],r['host'],r['method'],r['policy'],int(r.get('allocation',10000)))
        r['source']=index.get(key,'original day bot')
        r['front']=key in front
        r['parentBasis']=parent_map[key[:2]]
        r['allocation']=key[-1]
        if 'timeframe' not in r:r['timeframe']='Hourly' if r['method'] in ('hourly_dip','hourly_recovery') else '5 min confirmation'
        events=r.get('events',exits[r['id']])
        prior=0.
        for i,p in enumerate(r['curve']):
            assert abs(p[2]-p[1]-p[3])<.005 and abs(p[5]-p[4]-p[6])<.005
            if abs(p[4]-prior)>.00001:
                events.append(dict(id='parent-'+p[0],date=p[0],label=p[0]+' parent close',base=p[4]-prior,extra=0))
            prior=p[4]
        r['events']=sorted(events,key=lambda e:(e['date'],e['label']))
        assert isclose(fsum(t['base']+t['extra'] for t in events),r['hosted_realized'],abs_tol=.005),r['id']
    assert len(rows)==3810 and len({r['id'] for r in rows})==3810
    write('hosted-day-comparison.csv',day)
    write('orb-memory-interaction.csv',interactions)
    write('all-methods.csv',reports)
    write('development-frontier.csv',[{k:v for k,v in r.items() if k not in ('curve','events','parentBasis')} for r in rows if r["front"]])
    data["rows"]=sorted(rows,key=lambda r:(r["source"]!='range',r["source"]!='touch',r["ticker"],r["host"],r["method"],r["policy"]))
    temp=OUT/'quant-results.partial'
    with temp.open('w',encoding='utf8') as stream:
        json.dump(data,stream,allow_nan=False,separators=(',',':'))
    temp.replace(OUT/'quant-results.json')
    print(len(rows),'verified histories',len(front),'development candidates',len(day),'day pairs',flush=True)
    for r in reports:
        if r['period']=='validation' and r['source']=='range' and r['policy']=='D_follow':
            print(r['cohort'],r['method'],r['entries'],r['retained'],r['transferred'],round(r['incremental_marked'],3))
if __name__=='__main__':publish()
