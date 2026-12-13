# Entity: Trading
# Relationship: Scores first-movement and archived opening control receipts with causal quotes, holding intervals and loss-adjusted capital time.
from collections import defaultdict
from datetime import datetime, timedelta
from math import fsum
from pathlib import Path
from statistics import mean
import argparse
import json

from app.python_models.alpaca_market_data import AlpacaInstrumentRef, read_last_equity_quote
from counttrader_study import load


ANNUAL = Path(__file__).resolve().parents[1]
OPENING = ANNUAL.parent/'CountTrader-ORB-20261210'
WEEK = ['2026-09-28','2026-10-02']


def stamp(value):
    return datetime.fromisoformat(value.replace('Z','+00:00'))


def matching_receipts(symbol):
    result={}
    for file in OPENING.glob(f'{symbol}-q-*.json.gz'):
        row=load(file)
        settings=row.get('settings',{})
        if row['period']==WEEK and settings.get('short_opening_scalp') and not settings.get('scalp_sizing'):
            result[settings['opening_window_minutes'],settings['require_scalp_forecast_agreement']]=row
    if set(result)!={(45,False),(45,True),(70,False),(70,True)}:
        raise ValueError('Expected the two scalp policies with both forecast settings.')
    return result


def trade_costed(trade, quotes, observations):
    buys=trade['buys']
    exit=trade['exit']
    quantity=sum(fill['quantity'] for fill in buys)
    entry=fsum(fill['quantity']*fill['price'] for fill in buys)/quantity
    start,end=stamp(buys[0]['time']),stamp(exit['time'])
    duration=(end-start).total_seconds()/60
    direction=trade.get('direction',1)
    fills=[*buys,exit]
    spreads=[quotes.get(fill['time']) for fill in fills]
    spread_cost=(fsum(fill['quantity']*(quote['ask']-quote['bid'])/2
                      for fill,quote in zip(fills,spreads,strict=True)) if all(spreads) else None)
    net=trade['net']-spread_cost if spread_cost is not None else None
    marks=[direction*(row['close']-entry)*quantity for row in observations if start<stamp(row['availableAfter'])<=end]
    giveback=(max(0.,max(marks)-trade['gross']) if marks and duration>0 else None)
    return dict(session=trade['session'],entryTime=buys[0]['time'],exitTime=exit['time'],side=direction,
                feeOnly=trade['net'],fees=trade['fees'],spreadCost=spread_cost,netAfterSpread=net,
                holdingMinutes=duration if duration>0 else None,
                dollarMinutes=entry*quantity*duration if duration>0 else None,
                directionCorrect=direction*(exit['price']-entry)>0,profitGiveback=giveback)


def summarize(trades):
    complete=all(row['netAfterSpread'] is not None for row in trades)
    net=fsum(row['netAfterSpread'] for row in trades) if complete else None
    loss=-fsum(min(0.,row['netAfterSpread']) for row in trades) if complete else None
    dollars=fsum(row['dollarMinutes'] for row in trades) if all(row['dollarMinutes'] is not None for row in trades) else None
    holding=[row['holdingMinutes'] for row in trades if row['holdingMinutes'] is not None]
    giveback=[row['profitGiveback'] for row in trades if row['profitGiveback'] is not None]
    return dict(trades=len(trades),net=net,grossLoss=loss,feeOnlyNet=fsum(row['feeOnly'] for row in trades),
        fees=fsum(row['fees'] for row in trades),spreadCost=fsum(row['spreadCost'] for row in trades) if complete else None,
        dollarMinutes=dollars,netPerDollarMinute=net/dollars if complete and dollars else None,
        lossAdjustedPerDollarMinute=(net-loss)/dollars if complete and dollars else None,
        holdingMinutes=mean(holding) if holding and len(holding)==len(trades) else None,
        profitGiveback=fsum(giveback) if giveback and len(giveback)==len(trades) else None,
        directionalAccuracy=sum(t['directionCorrect'] for t in trades)/len(trades) if trades else None)


def compare(symbol, refresh_quotes):
    receipts=matching_receipts(symbol)
    forecasts=json.loads((ANNUAL/'counttrader/intraday-models'/symbol/'kronos-morning70.json').read_text())['readings']
    days={day for day,reading in forecasts.items() if len(reading['premarket']['forecasts'])==7}
    market=load(OPENING/f'{symbol}-evidence.json.gz')['days']
    native_file=OPENING/f'{symbol}-reference-all-in-20251201-20261130.json.gz'
    native=load(native_file)
    cases={'C: native Stocks in Play': [row for row in native['trades'] if row['session'] in days]}
    transitions={}
    for (window,gated),receipt in receipts.items():
        label=('A' if window==45 else 'B')+(' with forecast gate' if gated else ' with measured gate')
        cases[label]=[row for row in receipt['trades'] if row['session'] in days and row['buys'][0]['stage']=='opening-scalp']
        transitions[label]=dict(qualified=len(receipt.get('hourlyTransitions',[])),
           filled=sum(row['buys'][0]['stage']=='originating' for row in receipt['trades']))
    folder=OPENING/'short-opening-scalp'
    folder.mkdir(exist_ok=True)
    quotes_path=folder/f'{symbol}-sip-spreads.json'
    quotes=json.loads(quotes_path.read_text()) if quotes_path.is_file() else {}
    if refresh_quotes:
        marks={fill['time'] for trades in cases.values() for row in trades for fill in [*row['buys'],row['exit']]}
        for at in sorted(marks):
            if at not in quotes or quotes[at] is None:
                end=stamp(at)
                quotes[at]=read_last_equity_quote(AlpacaInstrumentRef(symbol),
                    start=(end-timedelta(seconds=30)).isoformat(),end=end.isoformat(),feed='sip')
        quotes_path.write_text(json.dumps(quotes,indent=2),encoding='utf8')
    results={}
    for name, trades in cases.items():
        costed=[trade_costed(row,quotes,market[row['session']]['bars']) for row in trades]
        results[name]=dict(summary=summarize(costed),trades=costed)
    seen_patterns=defaultdict(list)
    raw=receipts[70,False]
    for day,saved in raw['days'].items():
        if day not in days:
            continue
        actual={int(stamp(bar['availableAfter']).timestamp()):bar['close'] for bar in market[day]['bars']}
        for pattern in (saved.get('adaptiveEvidence') or {}).get('scalpPatterns',[]):
            time=pattern['time']
            if time+600 not in actual:
                continue
            move=pattern['side']*(actual[time+600]-pattern['observedQuote'])
            seen_patterns[pattern['pattern']].append(dict(correct=move>0,ready=pattern['zoneReady'],
                validated=pattern['marketAgrees'] and pattern['countValidated'] and pattern['finalValidation']))
    pattern_scores={kind:dict(observations=len(rows),correct=sum(row['correct'] for row in rows),
        zoneReady=sum(row['ready'] for row in rows),validated=sum(row['ready'] and row['validated'] for row in rows))
        for kind in ('direct continuation','breakout and retest','failed opening move','liquidity sweep and reclaim',
                     'double test followed by reversal','renewed momentum') for rows in [seen_patterns[kind]]}
    errors=[]
    for day in sorted(forecasts):
        packet=forecasts[day]
        observed={stamp(row['availableAfter']):row for row in packet['actual']}
        for candle in packet['premarket']['forecasts']:
            resolved=observed.get(stamp(candle['availableAfter']))
            if resolved:
                errors.append(dict(session=day,availableAfter=candle['availableAfter'],forecast=candle['close'],
                    actual=resolved['close'],error=candle['close']-resolved['close'],
                    correct=(candle['close']>candle['open'])==(resolved['close']>resolved['open'])))
    report=dict(symbol=symbol,sessions=sorted(days),nativeControl=str(native_file),
        methodology='Preserved broker receipts. Add SIP half-spread observed within 30 seconds before each recorded fill to the recorded fees. Intrabar order and book execution are unresolved.',
        stopAndTarget='Last completed pattern stop, one planned R target and 15-minute cap. Separately qualified hourly handoffs are excluded from the scalp P&L.',
        results=results,hourlyTransitions=transitions,patterns=pattern_scores,
        forecast=dict(resolved=len(errors),mae=mean(abs(row['error']) for row in errors),
                      correct=sum(row['correct'] for row in errors),errors=errors))
    (folder/f'{symbol}-comparison.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8')
    print(json.dumps({key:value for key,value in report.items() if key not in ('results','forecast')},indent=2))
    print(json.dumps({name:row['summary'] for name,row in results.items()},indent=2))
    print({key:value for key,value in report['forecast'].items() if key!='errors'})


def first_movement_comparison(symbol, modes, refresh_quotes, slippage_bps):
    """Evaluate every new counter-move, including any blocked by the portfolio budget."""
    from math import isfinite
    if not isfinite(slippage_bps) or slippage_bps < 0:
        raise ValueError('Use a nonnegative slippage assumption.')
    receipts = {}
    for mode in modes:
        if not mode.startswith('q-') or len(mode) != 14 or not all(c in '0123456789abcdef' for c in mode[2:]):
            raise ValueError('Select a Quant replay ID.')
        row = load(OPENING/f'{symbol}-{mode}.json.gz')
        if not row['settings'].get('short_opening_scalp') or row['endingQuantity']:
            raise ValueError('Select a completed first-movement replay.')
        receipts[row['settings']['scalp_sizing']] = row
    if set(receipts) != {'conviction','fixed-risk'}:
        raise ValueError('Provide both sizing controls.')
    baseline, scaled = receipts['fixed-risk'], receipts['conviction']
    def comparable(receipt):
        return receipt['sessions'], {k:v for k,v in receipt['settings'].items() if k!='scalp_sizing'}
    if comparable(baseline) != comparable(scaled):
        raise ValueError('Different dates or policy inputs.')
    market = load(OPENING/f'{symbol}-evidence.json.gz')['days']
    folder = OPENING/'short-opening-scalp'
    folder.mkdir(exist_ok=True)
    cache = folder/f'{symbol}-sip-spreads.json'
    quotes = json.loads(cache.read_text()) if cache.exists() else {}
    marks = set()
    events = []
    dates = []
    for day in baseline['sessions']:
        evidence = baseline['days'][day]['adaptiveEvidence']
        if not evidence['completeKronosOpening']:
            continue
        dates.append(day)
        bars = {int(stamp(row['timestamp']).timestamp()):row for row in market[day]['bars']}
        for reading in evidence['scalpObservations']:
            if not reading['firstMovement']:
                continue
            at, side = reading['entryAt'], reading['side']
            candle = bars[at]
            entry, exit_price = candle['open'], bars[at+300]['open']
            start = datetime.fromtimestamp(at,stamp(baseline['days'][day]['closeTime']).tzinfo)
            finish = start+timedelta(minutes=5)
            if start.strftime('%H:%M')<'10:00' or finish.strftime('%H:%M')>'10:40':
                raise ValueError('First move outside the approved window.')
            marks.update([start.isoformat(),finish.isoformat()])
            move = side*(exit_price-entry)
            adverse = side*(entry-(candle['low'] if side>0 else candle['high']))
            events.append(dict(session=day,entryTime=start.isoformat(),exitTime=finish.isoformat(),side=side,
                referenceEntry=entry,followingClose=candle['close'],referenceExit=exit_price,
                bodyRecovery=side*(candle['close']-entry)>0, recovery=move>0,returnBps=10000*move/entry,
                maximumAdverseExcursionBps=10000*max(0.,adverse)/entry, movePerShare=move,
                forecastAgreement=reading['forecastAgreement'],rollingAccuracy=reading['recoveryAccuracy']))
    if refresh_quotes:
        for at in sorted(marks):
            if not quotes.get(at):
                end = stamp(at)
                quotes[at] = read_last_equity_quote(AlpacaInstrumentRef(symbol),
                    start=(end-timedelta(seconds=30)).isoformat(),end=at,feed='sip')
        cache.write_text(json.dumps(quotes,indent=2),encoding='utf8')
    for event in events:
        start, finish = (quotes.get(event[key]) for key in ('entryTime','exitTime'))
        if not start or not finish:
            continue
        for quote, key in ((start,'entryTime'),(finish,'exitTime')):
            age = (stamp(event[key])-stamp(quote['observedAt'])).total_seconds()
            if quote.get('feed')!='sip' or not 0 < age <= 30 or not 0 < quote['bid'] <= quote['ask']:
                raise ValueError('Missing causal two-sided quote.')
        side = event['side']
        buy, sell = (start, finish) if side > 0 else (finish, start)
        unit_move = sell['bid']-buy['ask']
        unit_turnover = buy['ask']+sell['bid']
        unit_net = unit_move - unit_turnover*(baseline['settings']['fee_rate']+slippage_bps/10000)
        event.update(quoteEntry=start['ask' if side>0 else 'bid'],quoteExit=finish['bid' if side>0 else 'ask'],
                     quotedGrossPerShare=unit_move,quotedNetPerShare=unit_net,
                     quoteRecovery=unit_move>0,afterCostRecovery=unit_net>0)
    results = {}
    for name,receipt in receipts.items():
        decisions = {d['time']:d for d in receipt['decisions'] if d['stage']=='opening-scalp'}
        actual = {t['buys'][0]['time']:t for t in receipt['trades'] if t['buys'][0]['stage']=='opening-scalp'}
        rows = []
        for event in events:
            at = event['entryTime']
            decision = decisions.get(at)
            event.setdefault('allocations',{})[name] = dict(accepted=bool(decision and decision['accepted']))
            if at not in actual:
                continue
            trade = actual[at]
            entry, exit_fill = trade['buys'][0],trade['exit']
            if not decision or not decision['accepted'] or len(trade['buys']) != 1:
                raise ValueError('Unmatched first-movement fill.')
            duration = (stamp(exit_fill['time'])-stamp(at)).total_seconds()/60
            if (not 0 <= duration <= 5 or exit_fill['stage']=='scalp-candle-end' and duration != 5
                    or stamp(exit_fill['time'])>stamp(event['exitTime'])):
                raise ValueError('Scalp exceeded the one-bar holding limit.')
            row = trade_costed(trade,quotes,market[trade['session']]['bars'])
            quantity = entry['quantity']
            row['brokerFees']=row['fees']
            slippage=None
            if event.get('quoteEntry') is not None and exit_fill['stage']=='scalp-candle-end':
                turnover=quantity*(event['quoteEntry']+event['quoteExit'])
                slippage=turnover*slippage_bps/10000
                row.update(fees=turnover*receipt['settings']['fee_rate'],
                           netAfterSpread=quantity*event['quotedNetPerShare'],
                           dollarMinutes=quantity*event['quoteEntry']*duration)
            if exit_fill['stage']!='scalp-candle-end':
                # Five-minute OHLC cannot time a touch within the bar or identify its spread.
                row.update(holdingMinutes=None,dollarMinutes=None,spreadCost=None,netAfterSpread=None)
            row.update(allocated=entry['price']*quantity,quantity=quantity,exitReason=exit_fill['stage'],
                       slippage=slippage,conviction=decision['sizing']['conviction'],
                       grossMovement=trade['gross'],forecastAgreement=event['forecastAgreement'])
            rows.append(row)
            event['allocations'][name].update(row)
        if len(actual)!=len(rows):
            raise ValueError('Execution has no corresponding first move.')
        summary=summarize(rows)
        summary['grossGains']=fsum(max(0.,r['netAfterSpread']) for r in rows) if summary['net'] is not None else None
        summary['brokerFees']=fsum(r['brokerFees'] for r in rows)
        summary['slippage']=fsum(r['slippage'] for r in rows) if all(r['slippage'] is not None for r in rows) else None
        summary['dollarDays']=summary['dollarMinutes']/1440 if summary['dollarMinutes'] else None
        summary['score']=(summary['grossGains']-2*summary['grossLoss'])/summary['dollarDays'] if (
            summary['dollarDays'] and summary['net'] is not None) else None
        summary['meanConviction']=mean(row['conviction'] for row in rows) if rows else None
        summary['totalMinutes']=sum(r['holdingMinutes'] for r in rows) if all(r['holdingMinutes'] is not None for r in rows) else None
        summary['netWinners']=sum(row['netAfterSpread']>0 for row in rows) if summary['net'] is not None else None
        summary['maximumPrincipal']=max((row['allocated'] for row in rows),default=0.)
        results[name]=summary
    recovered=[e['returnBps'] for e in events if e['recovery']]
    quoted=[e for e in events if 'quoteEntry' in e]
    recovered_quotes=[e['quotedGrossPerShare'] for e in quoted if e['quoteRecovery']]
    metrics=dict(events=len(events),recoveries=len(recovered),recoveryRate=len(recovered)/len(events) if events else None,
                 quotes=len(quoted),quotedRecoveries=len(recovered_quotes),
                 meanQuotedRecoveryPerShare=mean(recovered_quotes) if recovered_quotes else None,
                 netRecoveries=sum(e['afterCostRecovery'] for e in quoted),
                 meanRecoveryBps=mean(recovered) if recovered else None,
                 meanReturnBps=mean(e['returnBps'] for e in events) if events else None,
                 worstAdverseExcursionBps=max((e['maximumAdverseExcursionBps'] for e in events),default=None))
    report=dict(symbol=symbol,period=baseline['period'],eligibleSessions=dates,settings=baseline['settings'],
                modes=modes,metrics=metrics,results=results,events=events,
                slippageBpsPerSide=slippage_bps,
                costBasis='LumiBot fill net retained separately. Score uses prior SIP ask to buy and bid to sell, configured fees and slippage. Spread is already included. Intrabar stop times remain unresolved.',
                timeBasis='Elapsed minutes divided by 1440. Positive loss magnitude is penalized twice.')
    output=folder/f"{symbol}-first-movement-{baseline['mode']}-{scaled['mode']}.json"
    output.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf8')
    print(output)
    print(json.dumps(dict(metrics=metrics,results=results),indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('symbol')
    parser.add_argument('--refresh-quotes',action='store_true')
    parser.add_argument('--first-movement',nargs=2,metavar=('FIXED','CONVICTION'))
    parser.add_argument('--slippage-bps',type=float,default=0.)
    args=parser.parse_args()
    if args.first_movement:
        first_movement_comparison(args.symbol,args.first_movement,args.refresh_quotes,args.slippage_bps)
    else:
        compare(args.symbol,args.refresh_quotes)
