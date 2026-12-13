# Entity: Trading
# Relationship: Reconciles saved Quant opening strategy results and identifies their comparable native controls.
from collections import defaultdict
from statistics import fmean, median

from study_inputs import NATIVE, PERIOD, SYMBOLS, divide, episode, receipt_signals, stamp, write_csv

COMPONENTS = {
    'Stocks in Play':('first 5m high/low','bullish first candle','standing buy-stop at high','relative opening volume >=1','14-day ATR/price/share volume qualification','0.1 x prior 14-session mean TR','none','none','stop or expiry'),
    'Pderer ORB':('first 5m high/low','opening candle side','break first-candle extreme','prior average daily volume','ATR/price/share volume qualifications','0.1 x prior 14-session mean TR','none','none','stop or expiry'),
    'Bateman ORB':('first 30m high/low','confirmed close out of range','next bar market','breakout relative volume >=1.2','pinned source close breakout','0.75 x range, breakeven management','1.5 x range','none','stop, target or expiry'),
    'Saarva ORB':('first 15m high/low','opening breakout','limit into range midpoint on source confirmation','source session confirmation','opening range size and source confirmation','opposite range extreme','1.5 x stop distance','none','stop, target or expiry'),
    'Ascendro Break and Retest':('source scanner opening range','source break and retest','source retest then ignition stop','source scanner conditions','next quiet retest plus directional body','source scanner stop','source scanner target','none','stop, target or expiry'),
    'Brusco Opening Bias':('first 5m high/low','side of first candle','09:35 next bar opening price','none','opening candle direction and proper stop-side entry','opposite first-candle extreme','10 x entry-to-stop','none','stop, target or expiry'),
    'Existing CountTrader':('first 5m high/low','long opening range breakout','next executable quote with Count and reward gates','opening relative volume','VWAP, Count, forecast distance, Market Memory','range low then trailing native protection','adaptive reward and failure exit','Count amplification and exceptional assessment','native stop, OR/VWAP failure, Harvest or expiry'),
    'Noise Area Momentum':('prior 14-session same-slot noise envelope','price outside envelope and favorable VWAP','half-hour mandate','VWAP incorporates volume','envelope and VWAP','source directional mandate','none','none','mandate change or expiry'),
    'Gap Fade':('prior session high and low','fade large outside gap toward prior range','09:35 after qualifying gap','none','prior SMA200 and source gap/range sizes','0.5% protective distance','1.5%','none','stop, target or expiry'),
    'Gap Continuation':('prior high','positive full gap above prior high','09:35 after observing gap','none','gap beyond prior high','none specified','none','none','expiry'),
    'Opening Gap Reversal':('prior daily structure','long dip after an adverse opening gap','09:35 from first completed quote','none','SMA100 and 1.2 x ATR14','none specified','none','none','09:45 expiry'),
    'Opening Session Momentum':('first half hour','prior close to first half-hour close','last half-hour market','none','opening momentum sign','none specified','none','none','last tradable open'),
    'VWAP Trend':('no fixed range','completed bar relative to VWAP','next bar following VWAP-side change','VWAP incorporates volume','same-side VWAP','opposite VWAP signal','none','none','session VWAP change or expiry'),
    'VWAP Reclaim':('no fixed range','long after completed flush below VWAP and close back above','next executable bar open','below 20-bar volume SMA','at most one session VWAP cross','completed-close trigger below signal close less one Wilder ATR14','none','none','VWAP loss, stop or deadline'),
}

MISSING = {
    'Opening Drive':'No separate complete pinned Opening Drive execution rule was retained. The standardized opening candle is graded separately.',
    'Opening Range Failure':'The standardized 15-minute range-failure feature is graded. A source-faithful native order and risk configuration has not been pinned.',
    'Opening Reversal':'The pinned gap reversal has a completed baseline. A separately named generic reversal lacks a retained native definition.',
    'VWAP Reclaim':'The standardized reclaim feature is graded independently of VWAP Trend. A complete source-faithful native execution configuration has not been pinned.',
}


def baseline_reports(records,market,save=write_csv):
    coverage=[]; native_results=[]; components=[]; holdings=[]; native_episodes=defaultdict(list)
    for symbol,mode,path,receipt in records:
        family=next((label for label,key in NATIVE.items() if key==mode),None)
        trades=[episode(t,symbol,family or receipt.get('bot','research variant'),mode) for t in receipt['trades']]
        s=receipt['summary']; settings=receipt['settings']
        profit=sum(max(t['net'],0.) for t in trades); loss=-sum(min(t['net'],0.) for t in trades)
        elapsed=sum(b['quantity']*b['price']*max(0,t['exit']-stamp(b['time']))/86400
                    for t in trades for b in t['entries'])
        durations=[(t['exit']-t['entry'])/60 for t in trades]
        controls=dict(family=family or receipt.get('bot','research variant'),ticker=symbol,mode=mode,
            nativeControl=family is not None,executed=True,source=settings.get('source') or receipt.get('sources'),
            observationMinutes=settings.get('observationMinutes',5),trades=len(trades),annualNet=profit-loss,
            grossWinningProfit=profit,grossRealizedLoss=loss,lossAdjustedProfit=profit-2*loss,
            investedDollarDays=elapsed,capitalEfficiency=divide(profit-loss,elapsed),
            lossAdjustedEfficiency=divide(profit-2*loss,elapsed),profitPerDollarHour=divide(profit-loss,elapsed*24),
            averageHoldingMinutes=fmean(durations) if durations else None,medianHoldingMinutes=median(durations) if durations else None,
            worstDrawdown=s['maxDrawdown'],accountEquity=s['endingEquity'],worstTradeLoss=min([0.,*[t['net'] for t in trades]]),
            peakOccupiedCapital=s.get('peakInvestedCapital'),fees=sum(t['fees'] for t in trades),
            sessionCoverage=len({t['session'] for t in trades})/len(receipt['sessions']),receipt=str(path))
        if abs(controls['annualNet']-(s['endingEquity']-s['startingCapital']))>.05:
            raise ValueError(f'Saved fills do not reconcile at {path}')
        native_results.append(controls)
        if family is None:
            continue
        native_episodes[family,symbol].extend(trades)
        directions=receipt_signals(receipt,family,mode)
        coverage.append(dict(family=family,ticker=symbol,nativeConfiguration=mode,source=controls['source'],
            timeframe='5m replay',started=PERIOD[0],ended=PERIOD[1],completeSessions=len(receipt['sessions']),
            nativeReceiptsAvailable=True,tradeReceipts=len(trades),directionalSignals=len(directions),receipt=str(path),
            positiveSignals=sum(row['side']==1 for row in directions),negativeSignals=sum(row['side']==-1 for row in directions),
            zeroSignalSessions=len(receipt['sessions'])-len({row['session'] for row in directions}),
            adaptation=settings.get('matchedDifferences') or settings.get('sizing'),
            strategyKey=receipt.get('bot'),oneMinuteBaseline='unavailable in scoped five-minute archive'))
        labels=('openingRange','initialDirection','entry','volume','confirmation','stop','target','pyramiding','exit')
        components.append(dict(family=family,ticker=symbol,mode=mode,source=controls['source'],
            **dict(zip(labels,COMPONENTS[family],strict=True)),sessionDeadline=settings.get('execution')
                or settings.get('expiryMinutesBeforeClose') or settings.get('exit_minutes_before_close'),
            VWAP=family in ('Existing CountTrader','Noise Area Momentum','VWAP Trend','VWAP Reclaim'),
            retest=family=='Ascendro Break and Retest',reversal=family in ('Opening Gap Reversal','Gap Fade'),
            holdingMinutes=controls['averageHoldingMinutes'],adaptation=settings.get('matchedDifferences')))
        for lo,hi in ((0,1),(1,30),(30,60),(60,120),(120,240),(240,360),(360,float('inf'))):
            matched=[(trade,minutes) for trade,minutes in zip(trades,durations,strict=True) if lo<=minutes<hi]
            if matched:
                amount=sum(t['net'] for t,_ in matched)
                committed=sum(sum(b['quantity']*b['price']*max(0,t['exit']-stamp(b['time']))/86400
                                  for b in t['entries']) for t,_ in matched)
                holdings.append(dict(family=family,ticker=symbol,mode=mode,minutesFrom=lo,
                    minutesBelow=hi if hi!=float('inf') else None,trades=len(matched),net=amount,
                    grossLoss=-sum(min(t['net'],0.) for t,_ in matched),
                    dollarDays=committed,profitPerDollarHour=divide(amount,committed*24),
                    profitPerDollarDay=divide(amount,committed)))
    for label,reason in MISSING.items():
        for ticker in SYMBOLS:
            if not any(row['family']==label and row['ticker']==ticker for row in coverage):
                coverage.append(dict(family=label,ticker=ticker,nativeReceiptsAvailable=False,missingTest=reason))
    save('01-opening-bot-coverage.csv',coverage)
    save('02-opening-bot-native-results.csv',sorted(native_results,key=lambda r:-r['annualNet']))
    save('04-opening-component-comparison.csv',components)
    save('native-holding-duration-distribution.csv',holdings)
    return coverage,native_results,native_episodes
