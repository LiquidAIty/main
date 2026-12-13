# Entity: Trading
# Relationship: Ranks the retained annual native LumiBot baselines using marked P&L and actual FIFO entry principal over elapsed time.
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime
from math import fsum, isclose
from pathlib import Path
from statistics import median
import os
import sys
import psutil

allowed=psutil.Process().cpu_affinity()
psutil.Process().cpu_affinity([next((i for i in allowed if i in (4,5,6,7)),allowed[0])])
for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[key]='1'
HERE=Path(__file__).resolve().parent
REPO=next(v for v in HERE.parents if (v/'apps/python-models').is_dir())
sys.path.insert(0,str(REPO/'apps/python-models'))
from app.python_models.quant_study_policy import principal_balances
from app.python_models.quant_study_runner import commitment

YEAR=REPO/'outputs/forecast-workbench/confidence-trader-annual-2025-12-01-to-2026-11-30'
EXT=YEAR/'winning-trade-fitness/original-extension-receipts.json.gz'
CAPITAL=100000.
def read(path):
    return json.load(gzip.open(path,'rt')) if path.suffix=='.gz' else json.loads(path.read_bytes())
def save_csv(name,rows):
    keys=list(dict.fromkeys(k for r in rows for k in r));p=HERE/name
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.DictWriter(f,fieldnames=keys);out.writeheader();out.writerows(rows)
def ratio(net,area):
    return net/area if area>0 else None
def rank(rows):
    ordered=sorted(rows,key=lambda r:(r['profitPerCapitalDay'] is None,-(r['profitPerCapitalDay'] or 0),r['bot']))
    scoring=0
    for row in ordered:
        if row['profitPerCapitalDay'] is None:row['efficiencyRank']=None;continue
        scoring+=1
        row['efficiencyRank']=scoring
    return ordered
def source_records(symbol,extension):
    archive=YEAR/f'{symbol}-baseline.json'
    for key,x in read(archive)['bots'].items():
        r=x['base'];bot=key.split('/')[0]
        assert r['mode']=='base' and not r['brokerOrdersSubmitted'] and r['startingEquity']==CAPITAL
        yield bot,r['allFills'],r['equitySeries'],r['completedTrades'],r['openTrade'],r['sessionDecisions'],str(archive)+'#bots/'+key+'/base'
    study=extension[symbol];assert study['definition']['periodMode']=='bot_only'
    for r in study['originals']:
        b=r['genome']['strategy']['bot'];p=r['genome']['policy']
        assert r['status']=='completed' and all(p[k]=='original' for k in ('entry','authorization','exit')) and not p['disable_native_additions']
        yield b,r['fills'],r['equity'],r['positions'],r['openPosition'],r['decisions'],str(EXT)+'#'+study['studyId']+'/'+r['id']
def process():
    scope=read(YEAR/'scope.json');days=scope['scoredSessions']; ix={d:i for i,d in enumerate(days)};extension=read(EXT)
    assert len(days)==251 and days[0]=='2025-12-01' and days[-1]=='2026-11-30' and scope['feeBps']==5 and scope['slippagePerShare']==0
    reg=read(HERE.parent/'native-baseline-coverage-2026-12-10.json')['registry']; active=set(reg['bots'])
    results=[];family_lengths=defaultdict(list);family_curves=defaultdict(dict);baselines=[]
    for sym in ('SPY','GLD','USO'):
        market=read(YEAR/'market'/f'{sym}-daily.json');obs={r['session']:r for r in market['rows'] if r['session'] in ix}
        start=datetime.fromisoformat(obs[days[0]]['timestamp']);end=datetime.fromisoformat(obs[days[-1]]['availableAfter'])
        duration=(end-start).total_seconds()/86400;marked_days=0
        for bot,fills,equity,closed,opened,dec,ref in source_records(sym,extension):
            assert [p['session'] for p in equity]==days and [p['session'] for p in dec]==days
            assert all(f['symbol']==sym and isclose(f['tradeCost'],f['price']*f['quantity']*.0005,abs_tol=.005) for f in fills)
            avg,funding,peak=commitment(fills,start,end,include_peak=True);capdays=avg*duration
            bydate=defaultdict(list)
            for fill,bal,_ in principal_balances(fills):
                bydate[fill['session']].append((fill,bal))
            principal=cashflow=qty=0.;exposure_sessions=[];opening_notional=0.
            for day in days:
                for f,principal in bydate[day]:
                    q=f['quantity']*(1 if f['side']=='buy' else -1)
                    cashflow-=q*f['price']+f['tradeCost'];qty+=q
                    if q>0:opening_notional+=q*f['price']
                exposure_sessions.append(max(0.,principal))
            net=equity[-1]['equity']-CAPITAL;lastprice=obs[days[-1]]['close'];openvalue=qty*lastprice;verify=cashflow+openvalue
            if not isclose(net,verify,abs_tol=.006): raise ValueError((sym,bot,net,verify))
            realized=fsum(t['pnl'] for t in closed)+(opened['pnl'] if opened else 0)
            unrlzd=net-realized
            if not opened and abs(unrlzd)>.006: raise ValueError((sym,bot,'closed account mark',unrlzd))
            if opened:marked_days+=1
            lens=[1+ix[t['closes'][-1]['session']]-ix[t['open']['session']] for t in closed]
            h=median(lens) if lens else None
            family_lengths[bot].extend(lens);family_curves[bot][sym]=[p['equity'] for p in equity]
            dd=0;dollars=0;eq_peak=CAPITAL
            for row in equity:
                eq_peak=max(eq_peak,row['equity']);dd=max(dd,1-row['equity']/eq_peak);dollars=max(dollars,eq_peak-row['equity'])
            gross_wins=fsum(max(0.,t['pnl']) for t in closed);gross_loss=fsum(-min(0.,t['pnl']) for t in closed)
            results.append(dict(symbol=sym,bot=bot,activeToday=bot in active,annualNet=net,startingCapital=CAPITAL,endingEquity=equity[-1]['equity'],
                annualReturnPct=100*net/CAPITAL,grossWinningClosed=gross_wins,grossLosingClosed=gross_loss,realizedNet=realized,openMarkedNet=unrlzd,openUnits=qty,openMarketValue=openvalue,markPrice=lastprice,
                fundedCalendarDays=duration,capitalDays=capdays,profitPerCapitalDay=ratio(net,capdays),netPer1000CapitalDay=ratio(1000*net,capdays),
                investedDollarSessions=fsum(exposure_sessions),profitPerDollarSession=ratio(net,fsum(exposure_sessions)),netPer1000DollarSessions=ratio(1000*net,fsum(exposure_sessions)),
                peakPrincipal=peak,averagePrincipal=avg,grossBoughtPrincipal=opening_notional,
                feeBpsPerSide=5,modeledSlippage=0,fees=fsum(f['tradeCost'] for f in fills),drawdownPct=100*dd,drawdownDollars=dollars,
                completedCycles=len(closed),openCycles=int(bool(opened)),winningCycles=sum(t['pnl']>0 for t in closed),losingCycles=sum(t['pnl']<0 for t in closed),
                medianForecastCandles=h,medianElapsedSessions=(h-1 if h is not None else None),medianAtMost7ForecastCandles=bool(h is not None and h<=7),medianAtMost7ElapsedSessions=bool(h is not None and h<=8),
                fills=len(fills),eligibleForCapitalRanking=capdays>0,capitalRankUnavailableReason='no capital committed' if capdays==0 else '',source=ref))
        rows=[r for r in results if r['symbol']==sym];assert len(rows)==103 and len({r['bot'] for r in rows})==103
        baselines.append(dict(symbol=sym,rows=len(rows),originalArchives=2,markedOpenAccounts=marked_days))
    ranked=[r for sym in ('SPY','GLD','USO') for r in rank([r for r in results if r['symbol']==sym])]
    family=[]
    for bot,ls in sorted(family_lengths.items()):
        ms=[x for x in ranked if x['bot']==bot];assert len(ms)==3
        pnl=fsum(x['annualNet'] for x in ms);area=fsum(x['capitalDays'] for x in ms);sess=fsum(x['investedDollarSessions'] for x in ms)
        h=median(ls) if ls else None;curves=family_curves[bot];peak3=3*CAPITAL;dd3=0
        for i in range(len(days)):
            value=fsum(v[i] for v in curves.values());peak3=max(peak3,value);dd3=max(dd3,1-value/peak3)
        family.append(dict(bot=bot,symbols=3,activeToday=bot in active,annualNet=pnl,startingCapital=3*CAPITAL,
            capitalDays=area,profitPerCapitalDay=ratio(pnl,area),netPer1000CapitalDay=ratio(1000*pnl,area),
            investedDollarSessions=sess,profitPerDollarSession=ratio(pnl,sess),netPer1000DollarSessions=ratio(1000*pnl,sess),
            annualReturnPct=100*pnl/(3*CAPITAL),annualSynchronizedIndependentAccountMaxDrawdownPct=dd3*100,
            closedCycles=sum(x['completedCycles'] for x in ms),openCycles=sum(x['openCycles'] for x in ms),
            grossWinningClosed=fsum(x['grossWinningClosed'] for x in ms),grossLosingClosed=fsum(x['grossLosingClosed'] for x in ms),
            fees=fsum(x['fees'] for x in ms),realizedNet=fsum(x['realizedNet'] for x in ms),openMarkedNet=fsum(x['openMarkedNet'] for x in ms),
            medianForecastCandles=h,medianElapsedSessions=h-1 if h is not None else None,medianAtMost7ForecastCandles=bool(h and h<=7),
            positiveTickers=sum(x['annualNet']>0.005 for x in ms),activeCapitalTickers=sum(x['capitalDays']>0 for x in ms),
            nativeSPYNet=next(r['annualNet'] for r in ms if r['symbol']=='SPY'),nativeGLDNet=next(r['annualNet'] for r in ms if r['symbol']=='GLD'),nativeUSONet=next(r['annualNet'] for r in ms if r['symbol']=='USO')))
    family=rank(family);write_sets=[('native-by-ticker.csv',ranked),('native-pooled-families.csv',family),('native-median-at-most-seven-candles.csv',[r for r in ranked if r['medianAtMost7ForecastCandles']])]
    for name,rows in write_sets:save_csv(name,rows)
    names={sym:dict(all=[r['bot'] for r in ranked if r['symbol']==sym and r['medianAtMost7ForecastCandles']],
         profitable=[r['bot'] for r in ranked if r['symbol']==sym and r['medianAtMost7ForecastCandles'] and r['annualNet']>.005],
         elapsedAtMost7=[r['bot'] for r in ranked if r['symbol']==sym and r['medianAtMost7ElapsedSessions']]) for sym in ('SPY','GLD','USO')}
    perf={s:dict(top5=[{'name':r['bot'],'net':r['annualNet'],'per1000':r['netPer1000CapitalDay'],'fees':r['fees'],'ddPct':r['drawdownPct'],'medianCandles':r['medianForecastCandles'],'cycles':r['completedCycles']} for r in [r for r in ranked if r['symbol']==s][:5]],
                    top7CandleProfitable=[(r['bot'],r['netPer1000CapitalDay'],r['annualNet'],r['medianForecastCandles']) for r in ranked if r['symbol']==s and r['medianAtMost7ForecastCandles'] and r['annualNet']>.005][:5],
                    zeroCapital=sum(r['capitalDays']==0 for r in ranked if r['symbol']==s),positive=sum(r['annualNet']>.005 for r in ranked if r['symbol']==s),
                    negative=sum(r['annualNet']<-.005 for r in ranked if r['symbol']==s),noCompleted=sum(not r['completedCycles'] for r in ranked if r['symbol']==s)) for s in names}
    result=dict(period=[days[0],days[-1]],sessions=len(days),simulation='Native unamplified LumiBot original, SIP, zero slippage, 5 bps on each side. Independent $100,000 at inception per strategy and symbol. Each saved bot retained original settings including different native investment sizes.',
       timeAccounting='Numerator is terminal marked equity minus starting capital, after all paid fees. Denominator integrates FIFO entry-price principal over elapsed calendar days between actual recorded fills, with the surviving principal held until final regular close. Original daily-bar timestamps are local midnight dates; intraday execution times are unresolved. Distinct exchange-session denominator sums principal retained at each daily close; changes effective at daily native fill. Rankings use ratio of sums, with zero-capital rows retained unranked. Closed gross results include completed cycles; residual marked P&L is shown separately. No invented fee for liquidating an open position.',
       familyAggregation='Three separately funded accounts per family: sum(net USD)/sum(capital-days), ranked on this ratio. Synchronized sum-of-independent-equities drawdown is provided. This does not model shared capital or competition for orders.',
       holdingTime='medianForecastCandles counts the entry and exit session, as an ORB/Kronos horizon from the preceding close. medianElapsedSessions counts exchange-day boundaries from actual entry to actual final exit, excluding open trades. Both are explicit.',
       roster=dict(actualReceipts=len(ranked),historicalFamilies=len(family),historicalCore=40,historicalExtension=63,activeFamiliesRepresented=sum(r['activeToday'] for r in family),
            retiredCompletedFamilies=sorted(r['bot'] for r in family if not r['activeToday']),activeMissingAnnualReceipt=sorted(active-{r['bot'] for r in family}),currentlyApplicable=len(active),
            requestedApproximate104='103 genuine annual families per ticker. Current active single-symbol population 101 includes native FrogTrader, with no matching archived annual native original for these inputs. 100 currently active families have complete native receipts; three archived defaults also have completed receipts.'),
       symbols=baselines,perTicker=perf,sevenCandleNames=names,
       pooledTop10=family[:10],pooledEligibleSeven=[r['bot'] for r in family if r['medianAtMost7ForecastCandles'] and r['annualNet']>.005],
       maxVerifiedCashflowMarkDiscrepancyUSD=.006,filenames=[name for name,_ in write_sets],noNewBacktests=True)
    (HERE/'native-annual-summary.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf8')
    print(result['roster'])
    for sym in names:print(sym,perf[sym]['top5'][:2],len(names[sym]['all']),len(names[sym]['profitable']),perf[sym]['top7CandleProfitable'][:3])
    print('pool',[(v['bot'],round(v['annualNet'],2),round(v['netPer1000CapitalDay'],3),v['medianForecastCandles']) for v in family[:12]])
if __name__=='__main__':process()

