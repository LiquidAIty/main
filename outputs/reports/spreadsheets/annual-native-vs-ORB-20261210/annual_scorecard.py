# Entity: Trading
# Relationship: Compares saved annual native and opening-strategy executions on elapsed committed principal.
import argparse
import csv
import json
import os
from collections import defaultdict, deque
from datetime import datetime
from math import fsum
from statistics import fmean, median
from zoneinfo import ZoneInfo
from zipfile import ZIP_DEFLATED, ZipFile
from pathlib import Path
import psutil

from rank_native import HERE, YEAR, read, source_records

DATA = YEAR.parent / 'CountTrader-ORB-20261210'
PUBLIC = DATA / 'orb-source-comparison' / 'annual-20251201-20261130'
FIRST, LAST = '2025-12-01', '2026-11-30'
SYMBOLS = ('SPY', 'GLD', 'USO')
NY = ZoneInfo('America/New_York')


def write_json(path, value):
    temp = path.with_name(f'{path.name}.{os.getpid()}.partial')
    temp.write_text(json.dumps(value, allow_nan=False, indent=2), encoding='utf8')
    temp.replace(path)


def write_csv(name, rows):
    if not rows:
        return
    path = HERE / name
    temp = path.with_name(f'{path.name}.{os.getpid()}.partial')
    fieldnames = list(dict.fromkeys(key for row in rows for key in row))
    with temp.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)


def elapsed_days(start, end):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()/86400


def ratio(numerator, denominator):
    return numerator/denominator if denominator else None


def summarize_trades(pnls, durations):
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    return dict(completedTrades=len(pnls), winningTrades=len(wins), losingTrades=len(losses),
                grossProfitCompletedNetFees=fsum(wins), grossLossCompletedNetFees=-fsum(losses),
                profitFactor=ratio(fsum(wins),-fsum(losses)),
                winRate=ratio(len(wins),len(pnls)), averageWinner=fmean(wins) if wins else None,
                averageLoser=fmean(losses) if losses else None,
                averageHoldingHours=24*fmean(durations) if durations else None)


def realized_dollar_days(fills):
    lots=deque()
    committed=[]
    for fill in fills:
        units=fill['quantity']
        if fill['side']=='buy':
            lots.append([units,fill['price'],fill['timestamp']])
            continue
        while units>1e-9:
            available,price,entered=lots[0]
            sold=min(units,available)
            committed.append(sold*price*elapsed_days(entered,fill['timestamp']))
            units-=sold
            lots[0][0]-=sold
            if lots[0][0]<=1e-9:
                lots.popleft()
    return fsum(committed)


def native_rows():
    with (HERE/'native-by-ticker.csv').open(encoding='utf-8-sig', newline='') as stream:
        metrics = {(row['symbol'],row['bot']):row for row in csv.DictReader(stream)}
    extension = read(YEAR/'winning-trade-fitness/original-extension-receipts.json.gz')
    by_market = defaultdict(dict)
    rankings, curves = [], {}
    for symbol in SYMBOLS:
        for bot, fills, equity, trades, opened, _, source in source_records(symbol,extension):
            metric = metrics[symbol,bot]
            pnl = float(metric['annualNet'])
            capital_days = float(metric['capitalDays'])
            realized=float(metric['realizedNet'])
            realized_days=realized_dollar_days(fills) if opened else capital_days
            duration = float(metric['fundedCalendarDays'])
            closed = [t['pnl'] for t in trades]
            holding = [elapsed_days(t['open']['timestamp'],t['closes'][-1]['timestamp']) for t in trades]
            replay_day = (trades[-1]['closes'][-1]['session'] if trades else
                          opened['open']['session'] if opened else LAST)
            details = summarize_trades(closed,holding)
            hours = sorted(24*duration for duration in holding if duration>0)
            by_market[symbol][bot] = dict(annualNet=pnl,startingCapital=float(metric['startingCapital']),
                drawdownPct=float(metric['drawdownPct']),fees=float(metric['fees']),fills=len(fills),
                completedCycles=len(trades),capitalDays=capital_days,profitPerCapitalDay=ratio(pnl,capital_days),
                totalEntryPrincipal=float(metric['grossBoughtPrincipal']),
                profitPerInvestedDollar=ratio(pnl,float(metric['grossBoughtPrincipal'])),
                grossProfits=details['grossProfitCompletedNetFees'],grossLosses=details['grossLossCompletedNetFees'],
                averageHoldingHours=details['averageHoldingHours'],peakInvestedCapital=float(metric['peakPrincipal']),
                holdingHours=dict(samples=len(hours),unresolved=len(holding)-len(hours),
                                  minimum=hours[0],median=median(hours),maximum=hours[-1]) if hours else None,
                replayDate=replay_day)
            key = (symbol,bot,'Original bot')
            curves[key] = [day['equity'] for day in equity]
            rankings.append(dict(symbol=symbol,strategy=bot,configuration=key[-1],category='Native original',
                netProfit=pnl,startingCapital=float(metric['startingCapital']),accountDays=duration,
                dollarDays=capital_days,dollarSessions=float(metric['investedDollarSessions']),
                realizedNetProfit=realized,realizedDollarDays=realized_days,
                netPerAccountDay=pnl/duration,netPerBenchmarkSession=pnl/251,
                netPer1000DollarDays=ratio(realized*1000,realized_days),
                markedNetPer1000DollarDays=ratio(pnl*1000,capital_days),
                netPer1000DollarSessions=ratio(pnl*1000,float(metric['investedDollarSessions'])),
                averageCommitted=capital_days/duration,
                capitalUtilization=ratio(capital_days,duration*float(metric['startingCapital'])),
                peakCommitted=float(metric['peakPrincipal']),maxDrawdownPct=float(metric['drawdownPct']),
                costs=float(metric['fees']),markedOpenPnl=float(metric['openMarkedNet']),
                sameBarDurationsUnresolved=0,source=source, **details))
    if len(rankings)!=len(metrics) or len(rankings)!=309:
        raise ValueError('Incomplete native annual benchmark')
    write_json(YEAR/'native-capital-efficiency.json',dict(period=[FIRST,LAST],markets=by_market))
    return rankings, curves


def completed_opening_receipts():
    for path in sorted(DATA.glob('*-20251201-20261130.json.gz')):
        receipt=read(path)
        if receipt['mode'].startswith(('reference-','baseline-','orb15-','orb30-','trail')):
            yield path,receipt
    for path in sorted((PUBLIC/'receipts').glob('*.json.gz')):
        if any(arm in path.name for arm in ('-source-directions-','-long-only-','-native-day-')):
            yield path,read(path)


def market_context(symbol):
    evidence=read(DATA/f'{symbol}-evidence.json.gz')['days']
    market=read(YEAR/'market'/f'{symbol}-daily.json')['rows']
    context={}; opening_volumes=[]
    for i, day in enumerate(market):
        saved=evidence.get(day['session'])
        if not saved:
            continue
        bars=saved['bars']
        if FIRST<=day['session']<=LAST:
            prior=[b['close'] for b in market[i-20:i]]
            opening=bars[0]
            context[day['session']]=dict(
                bars=bars, openingVolume=opening['volume'],
                priorClose=prior[-1], count=saved['count'], median=saved['median'], forecastCutoff=saved['cutoff'],
                relativeOpeningVolume=ratio(opening['volume'],fmean(opening_volumes[-14:])) if len(opening_volumes)>=14 else None,
                marketRegime='Above prior 20-session mean' if prior[-1]>=fmean(prior) else 'Below prior 20-session mean',
                openingGapPct=100*(opening['open']/prior[-1]-1))
        opening_volumes.append(bars[0]['volume'])
    return context


def opening_metrics(path, receipt, context, account_days):
    if receipt['period']!=[FIRST,LAST] or len(receipt['sessions'])!=251 or receipt['sessions']!=receipt['flatAtCutoff']:
        raise ValueError(f'Unexpected session coverage in {path}')
    mode=receipt['mode'].removesuffix('-20251201-20261130')
    strategy=receipt.get('bot','ORB-Reference' if mode.startswith('reference') else 'CountTrader')
    symbol=receipt['symbol']; trades=receipt['trades']; summary=receipt['summary']
    capital=float(summary['startingCapital']); pnl=summary['netProfit']
    daily=defaultdict(float); diagnostics=[]
    for trade in trades:
        buys=trade['buys'] if 'buys' in trade else [trade['entry']]
        first=buys[0]; last=trade['exit']; side=trade.get('direction',1)
        avg=elapsed_days(first['time'],last['time'])
        committed=fsum(fill['quantity']*fill['price']*elapsed_days(fill['time'],last['time']) for fill in buys)
        day=trade['session']; daily[day]+=trade['net']; source=context[day]
        entry_time=datetime.fromisoformat(first['time']); exit_time=datetime.fromisoformat(last['time'])
        market=source['bars']; opening=market[0]
        hours=elapsed_days(market[0]['timestamp'],market[-1]['timestamp'])*24+5/60
        opening_minutes=int(receipt['settings'].get('opening_minutes',5))
        opening_range=market[:opening_minutes//5]
        high=max(b['high'] for b in opening_range); low=min(b['low'] for b in opening_range)
        future=[bar for bar in market if datetime.fromisoformat(bar['timestamp'])>exit_time]
        inside=[bar for bar in market if entry_time<datetime.fromisoformat(bar['timestamp'])<exit_time]
        extremes=([bar['high'] for bar in future] if side>0 else [bar['low'] for bar in future])
        during=([bar['high'] for bar in inside] if side>0 else [bar['low'] for bar in inside])
        stop=trade.get('stop',first.get('stop'))
        initial_stop=trade.get('initialStop',first.get('stop'))
        distance=abs(initial_stop-first['price']) if initial_stop is not None else None
        risk=trade.get('plannedRisk') or (distance*first['quantity'] if distance is not None else None)
        diagnostics.append(dict(symbol=symbol,strategy=strategy,configuration=mode,session=day,
            direction=side,entryTime=entry_time.astimezone(NY).isoformat(),exitTime=exit_time.astimezone(NY).isoformat(),
            minutesFromOpen=(entry_time-datetime.fromisoformat(opening['timestamp'])).total_seconds()/60,
            elapsedHours=24*avg,openPrice=first['price'],exitPrice=last['price'],stop=stop,
            initialStopDistance=distance,realizedRewardToRisk=ratio(trade['net'],risk),
            exitReason=last['stage'],netProfit=trade['net'],grossProfit=trade['gross'],fees=trade['fees'],
            dollarDays=committed,dollarSessions=committed*24/hours,
            entryPrincipal=fsum(fill['quantity']*fill['price'] for fill in buys),
            closedBackInsideOpeningRange=(market[-1]['close']<=high if side>0 else market[-1]['close']>=low)
                if strategy!='Brusco' else None,
            bestFavorableMoveInsideTrade=max(0.,*(side*(v-first['price']) for v in during)) if during else None,
            bestFavorableMoveAfterExit=max(0.,*(side*(v-last['price']) for v in extremes)) if extremes else None,
            openingVolume=source['openingVolume'],relativeOpeningVolume=source['relativeOpeningVolume'],
            openingGapPct=source['openingGapPct'],marketRegime=source['marketRegime']))
    if abs(fsum(daily.values())-pnl)>.03:
        raise ValueError(f'Only flat, reconciled executions may be ranked: {path}')
    denominator=fsum(row['dollarDays'] for row in diagnostics)
    realized_r=[row['realizedRewardToRisk'] for row in diagnostics if row['realizedRewardToRisk'] is not None]
    row=dict(symbol=symbol,strategy=strategy,configuration=mode,
             category='CountTrader' if strategy=='CountTrader' else 'Opening strategy',
             startingCapital=capital,netProfit=pnl,accountDays=account_days,
             dollarDays=denominator,dollarSessions=fsum(x['dollarSessions'] for x in diagnostics),
             realizedNetProfit=pnl,realizedDollarDays=denominator,
             netPerAccountDay=pnl/account_days,netPerBenchmarkSession=pnl/251,
             netPer1000DollarDays=ratio(pnl*1000,denominator),markedNetPer1000DollarDays=ratio(pnl*1000,denominator),
             netPer1000DollarSessions=ratio(pnl*1000,fsum(x['dollarSessions'] for x in diagnostics)),
             averageCommitted=denominator/account_days,
             capitalUtilization=ratio(denominator,account_days*capital),
             peakCommitted=max((trade['entryPrincipal'] for trade in diagnostics),default=0.),
             maxDrawdownPct=summary['maxDrawdown']*100,costs=summary['fees'],markedOpenPnl=0,
             averageRealizedRewardToRisk=fmean(realized_r) if realized_r else None,
             sameBarDurationsUnresolved=sum(t['elapsedHours']==0 for t in diagnostics),source=str(path),
             **summarize_trades([t['net'] for t in trades],[x['elapsedHours']/24 for x in diagnostics]))
    gross=fsum(t['gross'] for t in trades)
    fills=receipt['fills']; notional=fsum(f['quantity']*f['price'] for f in fills)
    shares=fsum(f['quantity'] for f in fills)
    sensitivity={k:row[k] for k in ('symbol','strategy','configuration','completedTrades')}
    sensitivity.update(grossBeforeFees=gross,recordedFees=summary['fees'],notionalTraded=notional,sharesTraded=shares,
                       netZeroFees=gross,net2Point5Bps=gross-notional*.00025,net5Bps=pnl,
                       net10Bps=gross-notional*.001,netPoint0035PerShare=gross-shares*.0035,
                       breakEvenFeeBps=ratio(10000*gross,notional))
    equity=capital; curve=[]
    for day in receipt['sessions']:
        equity+=daily[day]
        curve.append(equity)
    return row, curve, diagnostics, sensitivity


def count_opportunities(receipt, strategy, configuration, context, diagnostics):
    pending=defaultdict(list)
    for i,trade in enumerate(diagnostics):
        pending[trade['session']].append((i,trade))
    matched=set()
    rows=[]

    def add(day, stamp, direction, trade, eligibility):
        actual=context[day]
        bars=actual['bars']; close=bars[-1]['close']
        # A missing forecast, or a forecast issued after the decision, cannot qualify it.
        causal=datetime.fromisoformat(actual['forecastCutoff'])<=datetime.fromisoformat(stamp)
        count=actual['count'] if causal else None
        median=actual['median'] if causal else None
        agreement=count*direction if count is not None else None
        entry=trade['openPrice'] if trade else None
        reward=direction*(median-entry)-.0005*(median+entry) if median is not None and entry is not None else None
        rows.append(dict(symbol=receipt['symbol'],strategy=strategy,configuration=configuration,
            session=day,decisionTime=stamp,direction=direction,eligibility=eligibility,
            forecastCutoff=actual['forecastCutoff'],immediateCount=count,agreement=agreement,
            countAgreement=('unavailable' if agreement is None else 'agrees' if agreement>0 else
                            'opposes' if agreement<0 else 'neutral'),medianClose=median,
            executableEntry=entry,predictedRewardAfterFees=reward,
            close=close,countCloseToCloseCorrect=count*(close-actual['priorClose'])>0 if count else None,
            countOpenToCloseCorrect=count*(close-bars[0]['open'])>0 if count else None,
            nativeEntryToCloseCorrect=direction*(close-entry)>0 if entry is not None else None,
            nativeTradeNet=trade['netProfit'] if trade else None,
            capitalDays=trade['dollarDays'] if trade else None))

    for signal in receipt['decisions']:
        if 'gates' in signal and not signal['submitted']:
            continue
        if 'side' not in signal and 'submitted' not in signal:
            continue
        allowed=signal.get('approved',signal.get('submitted',False))
        day=signal['session']; stamp=signal['time']; side=signal.get('side',1)
        expiry=signal.get('until') or context[day]['bars'][-1]['timestamp']
        trade=None
        if allowed:
            for i,candidate in pending[day]:
                if (i not in matched and candidate['direction']==side and
                        datetime.fromisoformat(stamp)<=datetime.fromisoformat(candidate['entryTime'])<=datetime.fromisoformat(expiry)):
                    matched.add(i); trade=candidate; break
        add(day,stamp,side,trade,'approved' if allowed else signal.get('rejectedBy') or 'blocked')
    for i,trade in enumerate(diagnostics):
        if i not in matched:
            add(trade['session'],trade['entryTime'],trade['direction'],trade,'executed setup')
    return rows


def summarize_count_filters(rows):
    groups=defaultdict(list)
    for row in rows:
        groups[row['symbol'],row['strategy'],row['configuration']].append(row)
    filters={
        'A · Native':lambda r:True,
        'B · Count agrees':lambda r:r['agreement'] is not None and r['agreement']>0,
        'C · Count opposes':lambda r:r['agreement'] is not None and r['agreement']<0,
        'D · Count at least 1':lambda r:r['agreement'] is not None and r['agreement']>=1,
        'Count and median agree':lambda r:r['agreement'] is not None and r['agreement']>0
            and r['predictedRewardAfterFees'] is not None and r['predictedRewardAfterFees']>0
    }
    result=[]
    for (symbol,strategy,config), group in groups.items():
        filled=[r for r in group if r['nativeTradeNet'] is not None]
        baseline=fsum(r['nativeTradeNet'] for r in filled)
        for label,accepts in filters.items():
            retained=[r for r in filled if accepts(r)]
            rejected=[r for r in filled if not accepts(r)]
            pnl=fsum(r['nativeTradeNet'] for r in retained)
            capital_days=fsum(r['capitalDays'] for r in retained)
            equity=peak=100000.; drawdown=0.
            for row in sorted(retained,key=lambda r:(r['session'],r['decisionTime'])):
                equity+=row['nativeTradeNet']; peak=max(peak,equity); drawdown=max(drawdown,1-equity/peak)
            accuracies={}
            for field in ('countCloseToCloseCorrect','countOpenToCloseCorrect','nativeEntryToCloseCorrect'):
                scores=[r[field] for r in retained if r[field] is not None]
                accuracies[field+'Rate']=ratio(sum(scores),len(scores))
                accuracies[field+'Observations']=len(scores)
            result.append(dict(symbol=symbol,strategy=strategy,configuration=config,screen=label,
                candidateSignals=len(group),nativeExecutedTrades=len(filled),
                retainedTrades=len(retained),retainedFraction=ratio(len(retained),len(filled)),
                lossesAvoided=sum(r['nativeTradeNet']<0 for r in rejected),
                winnersRejected=sum(r['nativeTradeNet']>0 for r in rejected),
                grossLossAvoided=-fsum(min(0,r['nativeTradeNet']) for r in rejected),
                profitsSacrificed=fsum(max(0,r['nativeTradeNet']) for r in rejected),
                netProfit=pnl,netChange=pnl-baseline,dollarDays=capital_days,
                netPer1000DollarDays=ratio(pnl*1000,capital_days),realizedTradeSequenceDrawdown=drawdown,
                **accuracies))
    return result


def rank(rows):
    ordered=sorted(rows,key=lambda r:(r['netPer1000DollarDays'] is None,
                                     -(r['netPer1000DollarDays'] or 0),r['strategy'],r.get('symbol','')))
    for i,row in enumerate(ordered,1):
        row['efficiencyRank']=i if row['netPer1000DollarDays'] is not None else None
    return ordered


def pool(rows, curves):
    groups=defaultdict(list)
    for row in rows:
        groups[row['strategy'],row['configuration']].append(row)
    combined=[]
    sum_fields=('netProfit','startingCapital','accountDays','dollarDays','dollarSessions','completedTrades',
                'winningTrades','losingTrades','grossProfitCompletedNetFees','grossLossCompletedNetFees',
                'costs','markedOpenPnl','realizedNetProfit','realizedDollarDays','sameBarDurationsUnresolved')
    for (strategy,config), group in groups.items():
        if set(r['symbol'] for r in group)!=set(SYMBOLS):
            continue
        row={key:fsum(r[key] for r in group) for key in sum_fields}
        curve=zip(*(curves[g['symbol'],strategy,config] for g in group),strict=True)
        peak=row['startingCapital']; drawdown=0.
        for values in curve:
            value=fsum(values); peak=max(peak,value); drawdown=max(drawdown,1-value/peak)
        row.update(strategy=strategy,configuration=config,category=group[0]['category'],
            netPer1000DollarDays=ratio(row['realizedNetProfit']*1000,row['realizedDollarDays']),
            markedNetPer1000DollarDays=ratio(row['netProfit']*1000,row['dollarDays']),
            netPer1000DollarSessions=ratio(row['netProfit']*1000,row['dollarSessions']),
            netPerAccountDay=row['netProfit']/row['accountDays'],
            netPerBenchmarkSession=row['netProfit']/251,averageCommitted=row['dollarDays']/row['accountDays'],
            capitalUtilization=ratio(row['dollarDays'],fsum(g['startingCapital']*g['accountDays'] for g in group)),
            completedTrades=int(row['completedTrades']),winRate=ratio(row['winningTrades'],row['completedTrades']),
            averageWinner=ratio(row['grossProfitCompletedNetFees'],row['winningTrades']),
            averageLoser=ratio(-row['grossLossCompletedNetFees'],row['losingTrades']),
            profitFactor=ratio(row['grossProfitCompletedNetFees'],row['grossLossCompletedNetFees']),
            averageHoldingHours=ratio(fsum((g['averageHoldingHours'] or 0)*g['completedTrades'] for g in group),
                                      row['completedTrades']),
            maxDrawdownPct=max(g['maxDrawdownPct'] for g in group),
            maxSynchronizedDailyDrawdownPct=100*drawdown,profitableAccounts=sum(g['netProfit']>0 for g in group))
        combined.append(row)
    return rank(combined)


def holding_risk_order(pooled):
    holds=sorted({row['averageHoldingHours'] for row in pooled if row['averageHoldingHours'] is not None})
    risks=sorted({row['maxDrawdownPct'] for row in pooled})
    hold_rank={value:i/max(1,len(holds)-1) for i,value in enumerate(holds)}
    risk_rank={value:i/max(1,len(risks)-1) for i,value in enumerate(risks)}
    rows=[dict(row,holdingPercentile=hold_rank.get(row['averageHoldingHours']),
               drawdownPercentile=risk_rank[row['maxDrawdownPct']]) for row in pooled]
    return sorted(rows,key=lambda row:(row['holdingPercentile'] is None,
        max(row['holdingPercentile'] or 0,row['drawdownPercentile']),
        (row['holdingPercentile'] or 0)+row['drawdownPercentile']))


def write_report(pooled, opening_count):
    lines=[
        '# Annual capital-efficiency research',
        '',
        f'December 1, 2025 through November 30, 2026. The snapshot contains all 309 saved native original accounts and {opening_count} completed opening-strategy accounts.',
        'SPY, GLD and USO each started with $100,000 per strategy and paid 5 basis points per execution.',
        'The pooled rows sum net realized profit and dollar-days across three independent accounts.',
        '',
        '| Strategy | Configuration | Annual marked P&L | Net / $1,000-day | Trades | Mean hours | Worst account drawdown |',
        '|---|---|---:|---:|---:|---:|---:|'
    ]
    native=[row for row in pooled if row['category']=='Native original' and row['netPer1000DollarDays'] is not None]
    opening=[row for row in pooled if row['category']!='Native original']
    for row in [*native[:6],*opening]:
        efficiency=row['netPer1000DollarDays']
        value=f'${efficiency:,.3f}' if efficiency is not None else '—'
        hours=row['averageHoldingHours']
        holding=f'{hours:,.2f}' if hours is not None else '—'
        lines.append(f"| {row['strategy']} | {row['configuration']} | ${row['netProfit']:,.2f} | {value} | "
                     f"{row['completedTrades']} | {holding} | {row['maxDrawdownPct']:.2f}% |")
    lines.extend(('', 'Open positions contribute to marked P&L and total exposure. The realized efficiency ratio uses only closed quantities.',
        'Daily native timestamps describe session-level resolution. A five-minute same-bar round trip has zero recorded elapsed time.',
        'The holding-and-risk table moves strategies with either long average holds or high observed drawdown toward the bottom.',
        'Count agreement comparisons hold observed fills fixed. They can estimate avoided losses and sacrificed winners for these trades.',
        'The three independently funded accounts can overlap. The pooled results describe comparative historical simulations.'))
    path=HERE/'annual-benchmark-summary.md'
    temp=path.with_suffix('.partial')
    temp.write_text('\n'.join(lines)+'\n',encoding='utf8')
    temp.replace(path)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--native-only',action='store_true')
    parser.add_argument('--after-pids',type=int,nargs='*',default=[])
    parser.add_argument('--zip',type=Path)
    args=parser.parse_args()
    for pid in args.after_pids:
        try:
            psutil.Process(pid).wait()
        except psutil.NoSuchProcess:
            continue
    ranking,curves=native_rows()
    if args.native_only:
        return
    contexts={symbol:market_context(symbol) for symbol in SYMBOLS}
    days=next(row['accountDays'] for row in ranking)
    detail=[]; fees=[]; opportunities=[]; receipts=[]
    for path,receipt in completed_opening_receipts():
        row,curve,trades,sensitivity=opening_metrics(path,receipt,contexts[receipt['symbol']],days)
        ranking.append(row)
        curves[row['symbol'],row['strategy'],row['configuration']]=curve
        detail.extend(trades); fees.append(sensitivity)
        receipts.append(path)
        if row['category']=='Opening strategy':
            opportunities.extend(count_opportunities(receipt,row['strategy'],row['configuration'],
                                                     contexts[receipt['symbol']],trades))
    write_csv('annual-strategy-capital-efficiency.csv',rank(ranking))
    pooled=pool(ranking,curves)
    write_csv('annual-family-capital-efficiency.csv',pooled)
    write_csv('annual-holding-time-and-risk.csv',holding_risk_order(pooled))
    write_csv('orb-trade-diagnostics.csv',detail)
    write_csv('orb-fee-sensitivity.csv',fees)
    write_csv('count-entry-opportunities.csv',opportunities)
    write_csv('count-fixed-trade-comparison.csv',summarize_count_filters(opportunities))
    write_report(pooled,len(receipts))
    write_json(HERE/'annual-benchmark-coverage.json',dict(period=[FIRST,LAST],nativeOriginals=309,
        completedOpeningAccounts=len(fees),accounting='The primary ranking uses realized net profit and elapsed entry principal of the shares actually closed. Marked net and total elapsed exposure are reported separately. Native timestamps resolve to sessions. Same-bar intraday elapsed time is unresolved and recorded as zero.',
        exchangeSessionAccounting='Native principal at close. Intraday weighted fraction of the regular session.',
        pooledDrawdown='Synchronized daily marks of three independent accounts. Per-account ORB drawdown uses intraday marks.',
        feeSensitivity='Existing fill prices, quantities and timing held fixed.',
        diagnosticExcursion='Observed whole bars strictly between entry and exit or after exit. Entry and exit bars excluded from ambiguous excursions.'))
    print(f'{len(ranking)-len(receipts)} native controls and {len(receipts)} completed annual opening accounts',flush=True)
    if args.zip:
        temp=args.zip.with_suffix('.partial')
        with ZipFile(temp,'w',ZIP_DEFLATED,compresslevel=2) as archive:
            for path in receipts:
                archive.write(path,'receipts/'+path.name)
            for path in sorted(HERE.iterdir()):
                if path.is_file() and path.suffix in ('.csv','.json','.py','.md'):
                    archive.write(path,'benchmark/'+path.name)
        with ZipFile(temp) as archive:
            if archive.testzip() is not None:
                raise ValueError('Benchmark ZIP did not pass its integrity check')
        temp.replace(args.zip)


if __name__=='__main__':
    main()
