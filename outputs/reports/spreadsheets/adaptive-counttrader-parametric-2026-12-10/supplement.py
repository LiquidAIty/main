# Entity: Trading
# Relationship: Extends the completed component reports using additional native receipts and retained volatility validation.
import csv
from collections import defaultdict,deque

from baselines import baseline_reports
from episode_tests import PROOF,count_ablation,evaluate,episode_reports,volatility_grades
from liquidity import signed_er
from ratings import agreement_ratings,matched_signals,score_signals
from run_study import output_summary,portfolio_candidate,progress,rangemethod
from study_inputs import NATIVE,OPENING,OUT,PUBLIC,SPLIT,SUFFIX,SYMBOLS,episode,inputs,read,write_csv


def scalar(text):
    if not text:
        return None
    if text in ('True','False'):
        return text=='True'
    try:
        return int(text) if text.removeprefix('-').isdigit() else float(text)
    except ValueError:
        return text


def csv_rows(name):
    with (OUT/name).open(encoding='utf-8-sig',newline='') as stream:
        return [{key:scalar(value) for key,value in row.items()} for row in csv.DictReader(stream)]


def native_input_records():
    for ticker in SYMBOLS:
        for label,mode in NATIVE.items():
            fname=f'{ticker}-{mode}{SUFFIX}.json.gz'
            resolved=next((directory/fname for directory in (OPENING,PUBLIC) if (directory/fname).is_file()),None)
            if mode=='native-day-vwap_reclaim':
                source=OUT/'additional-native'/'receipts'/fname.replace('.json.gz','--source-study.json.gz')
                resolved=source if source.is_file() else None
            if resolved is not None:
                receipt=read(resolved)
                fields=('symbol','period','sessions','mode','settings','sources','bot','summary','trades','decisions')
                yield label,(ticker,mode,resolved,{key:receipt[key] for key in fields if key in receipt})


def time_features(market):
    active={}; hourly={}
    for row in csv_rows('liquidity-region-observations.csv'):
        first=market[row['ticker']]['days'][row['session']]['first']
        if row['minutes']==60 or row['minutes'] in (5,15,30) and row['seconds']-first==row['minutes']*60:
            active[row['ticker'],row['session'],row['seconds']]=row
    for ticker,series in market.items():
        closes=deque(maxlen=7)
        for session,day in series['days'].items():
            for time in range(day['first']+3600,day['close']+1,3600):
                closes.append(day['bars'][time-300]['close'])
                if len(closes)==7:
                    hourly[ticker,session,time]=signed_er(list(closes))
    return active,hourly


def volatility_extension(native,market,vol,models):
    result=[]
    for (family,ticker),trades in native.items():
        for block,subset in (
                ('annual',trades),
                ('Jan–Jun development and December warm-in',[t for t in trades if t['session']<SPLIT]),
                ('Jul–Nov chronological comparison',[t for t in trades if t['session']>=SPLIT])):
            base,_=evaluate(subset,market,'V0',{}, {},vol)
            result.append(dict(family=family,ticker=ticker,period=block,variant='V0',riskNormalized=False,
                               evidence='executed native episode cashflows; reconstructed five-minute marks',**base))
            for name in models:
                for policy in ('V1','V2','V3','V4'):
                    row,_=evaluate(subset,market,policy,{}, {},vol,model=name,risk_normalized=True)
                    result.append(dict(family=family,ticker=ticker,period=block,variant=policy,model=name,
                        riskNormalized=True,evidence=PROOF,grossLossReduced=base['grossLoss']-row['grossLoss'],
                        netChange=row['netProfit']-base['netProfit'],
                        grossWinningProfitForgone=base['grossWins']-row['grossWins'],**row))
    write_csv('12-expansion-vs-contraction.csv',result)
    return result


def main():
    if not (OUT/'19-research-summary.md').exists():
        raise ValueError('The primary report set must be saved before extending it.')
    _,market=inputs()
    models=csv_rows('individual-model-forecast-observations.csv')
    records=list(native_input_records())
    native={(family,symbol):[episode(t,symbol,family,mode) for t in receipt['trades']]
            for family,(symbol,mode,_,receipt) in records}
    vol,grades=volatility_grades(models,market)
    models_with_variance=sorted({r['model'] for r in grades if r['scored']})
    volatility=volatility_extension(native,market,vol,models_with_variance)
    additions=[record for family,record in records if family=='VWAP Reclaim']
    if additions:
        available={r[0] for r in additions}
        def append(name,rows):
            current=csv_rows(name)
            reference=name=='01-opening-bot-coverage.csv'
            current=[r for r in current if r.get('family')!='VWAP Reclaim' or
                     reference and r.get('ticker') not in available]
            incoming=[row for row in rows if not reference or row['family']=='VWAP Reclaim'
                      and row['ticker'] in available]
            current.extend(incoming)
            write_csv(name,current)
        _,_,episodes=baseline_reports(additions,market,save=append)
        _,pairs=score_signals(matched_signals(additions,market,standardized=False),market,models,save=append)
        agreement_ratings(pairs,models,save=append)
        active,hourly=time_features(market)
        def save_reclaim(name,rows):
            if name!='12-expansion-vs-contraction.csv':
                append(name,rows)
        episode_reports(episodes,market,active,hourly,vol,models_with_variance,save=save_reclaim)
        count_ablation(episodes,market,vol,active,hourly,market['SPY']['forecast']['modelRoster'],save=append)
    coverage=csv_rows('01-opening-bot-coverage.csv')
    baseline=csv_rows('02-opening-bot-native-results.csv')
    counts=csv_rows('10-count-multiplier-results.csv')
    directional=csv_rows('03-opening-direction-by-horizon.csv')
    zones=csv_rows('13-liquidity-zone-component-results.csv')
    liquidity=csv_rows('14-liquidity-zone-bot-comparisons.csv')
    holding=csv_rows('15-holding-duration-and-risk.csv')
    trend=csv_rows('16-trend-following-results.csv')
    combined=csv_rows('17-combined-component-results.csv')
    candidates=portfolio_candidate((counts,volatility,liquidity,holding,trend,combined))
    for row in baseline:
        row.update(netProfit=row['annualNet'],grossLoss=row['grossRealizedLoss'])
    all_rows=[r for r in [*baseline,*counts,*volatility,*liquidity,*holding,*trend,*combined] if r.get('period','annual')=='annual']
    fields=[('netProfit',True),('grossLoss',False),('capitalEfficiency',True),('lossAdjustedEfficiency',True),
            ('averageHoldingMinutes',False),('worstDrawdown',False)]
    write_csv('all-native-and-overlay-rankings.csv',rangemethod(all_rows,fields))
    output_summary(coverage,baseline,directional,models,
                   [r for r in counts if str(r.get('evidence','')).startswith('actual ')],candidates,zones)
    progress('verified additional native and volatility archive',additionalNative=len(additions),volatilityRows=len(volatility),
             nativeControls=len(records))


if __name__=='__main__':
    main()
