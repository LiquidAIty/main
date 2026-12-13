# Entity: Trading
# Relationship: Runs and packages the staged Adaptive CountTrader research from existing Quant evidence.
import json
from collections import defaultdict
from datetime import datetime, timezone
from statistics import fmean, median

from baselines import baseline_reports
from episode_tests import count_ablation, episode_reports, volatility_grades
from liquidity import available_regional_evidence
from ratings import agreement_ratings, matched_signals, model_ratings, score_signals
from study_inputs import ANNUAL, NATIVE, OUT, PERIOD, SYMBOLS, all_receipts, forecast_model_rows, inputs, write_csv, write_json


def progress(stage,**extra):
    write_json('progress.json',dict(stage=stage,**extra,updated=datetime.now(timezone.utc).isoformat()))
    print(stage,extra,flush=True)


def actual_count_filter(records, counts):
    # The pre-existing stage-2 lane used the long-only stage-1 order sizing and added the Count gate.
    names={'bateman':'Bateman ORB','saarva':'Saarva ORB','ascendro':'Ascendro Break and Retest'}
    by_mode={(ticker,mode):(path,rec) for ticker,mode,path,rec in records}
    executed=[]
    for ticker in SYMBOLS:
        for name,family in names.items():
            base_path,base=by_mode[ticker,f'public-orb-{name}-long-only']
            path,rec=by_mode[ticker,f'public-orb-{name}-positive-count']
            b,s=base['summary'],rec['summary']
            G=s['grossProfits']; L=abs(s['grossLosses']); D=s['capitalDays']
            row=dict(ticker=ticker,family=family,variant='archive C1',
                evidence='actual LumiBot order and fill replay against matched long-only source sizing',
                opportunities=len(base['decisions']),executedEpisodes=s['trades'],grossWins=G,grossLoss=L,
                netProfit=G-L,lossAdjustedProfit=G-2*L,investedDollarDays=D,
                capitalEfficiency=(G-L)/D if D else None,lossAdjustedEfficiency=(G-2*L)/D if D else None,
                grossLossReduced=abs(b['grossLosses'])-L,netChange=s['netProfit']-b['netProfit'],
                finalEquity=s['endingEquity'],worstDrawdown=s['maxDrawdown'],transactionCosts=s['fees'],
                maxOccupiedCapital=s['peakInvestedCapital'],baselineMode=base['mode'],receipt=str(path),baselineReceipt=str(base_path))
            executed.append(row)
    counts.extend(executed)
    write_csv('10-count-multiplier-results.csv',counts)
    return executed


def liquidity_summary(features, liquidity):
    observed=defaultdict(list)
    for (sym,_,_),row in features.items():
        observed[sym,row['minutes']].append(row)
    grouped=[]
    for (ticker,minutes),rows in sorted(observed.items()):
        occupancy=[r['maxPriceBinVisitShare'] for r in rows]
        grouped.append(dict(ticker=ticker,minutes=minutes,measuredClocks=len(rows),
            normalizedIntensitySamples=sum(r['relativeIntensity'] is not None for r in rows),
            normalizedVolumeSamples=sum(r['relativeVolume'] is not None for r in rows),
            occupancyDistinctValues=len(set(occupancy)),medianPeakPriceBinVisit=median(occupancy),
            medianRegionalVisit=median(r['regionalVisitShare'] for r in rows),
            evidence='five-minute touch and OHLCV overlap proxies; actual time and signed print volume are unavailable'))
    for ticker in SYMBOLS:
        grouped.append(dict(ticker=ticker,minutes=1,measuredClocks=0,status='requires missing one-minute bars'))
    grouped.extend(dict(view='outcome',**row) for row in liquidity if row.get('period')=='annual')
    write_csv('13-liquidity-zone-component-results.csv',grouped)
    return grouped


def rangemethod(rows,columns):
    for metric,reversed_order in columns:
        eligible=[r for r in rows if isinstance(r.get(metric),(int,float))]
        ranked=sorted(eligible,key=lambda r:r[metric],reverse=reversed_order)
        for i,r in enumerate(ranked,1):
            yield dict(r,ranking=metric,rank=i)


def portfolio_candidate(reports):
    screened=[]
    for report in reports:
        groups=defaultdict(dict)
        for r in report:
            if r.get('netChange') is not None and r.get('variant') not in ('C0','V0','T0','L0','archive C1'):
                groups[r['family'],r['ticker'],r['variant'],r.get('model'),r.get('riskNormalized')][r['period']]=r
        for key,periods in groups.items():
            early=periods.get('Jan–Jun development and December warm-in')
            later=periods.get('Jul–Nov chronological comparison')
            total=periods.get('annual')
            if early and later and total and all(r['executedEpisodes']>=10 and r['grossLossReduced']>0 and r['netChange']>=0
                                                 and r['executedEpisodes']>=r['opportunities']*.5 for r in (early,later)):
                screened.append(dict(family=key[0],ticker=key[1],variant=key[2],model=key[3],riskNormalized=key[4],
                    firstBlockTrades=early['executedEpisodes'],laterBlockTrades=later['executedEpisodes'],
                    annualLossesReduced=total['grossLossReduced'],annualNetChange=total['netChange'],
                    annualLossAdjustedEfficiency=total['lossAdjustedEfficiency'],evidence=total['evidence']))
    screened.sort(key=lambda r:(r['annualLossesReduced'],r['annualNetChange']),reverse=True)
    write_csv('candidates-for-order-level-confirmation.csv',screened)
    return screened


def output_summary(coverage, native, directional, models, actual, candidates, zones):
    named=[x for x in native if x['nativeControl']]
    combined=defaultdict(list)
    for row in named:
        combined[row['family']].append(row)
    pooled=[]
    for family,rows in combined.items():
        G=sum(r['grossWinningProfit'] for r in rows)
        L=sum(r['grossRealizedLoss'] for r in rows)
        D=sum(r['investedDollarDays'] for r in rows)
        pooled.append(dict(family=family,net=G-L,loss=L,utility=G-2*L,
                           netPer1000=1000*(G-L)/D if D else None,utilityPer1000=1000*(G-2*L)/D if D else None,
                           fills=sum(r['trades'] for r in rows)))
    write_csv('pooled-native-strategy-rankings.csv',sorted(pooled,key=lambda r:-r['net']))
    lines=['# Adaptive CountTrader component study','',
           'December 1, 2025 through November 30, 2026. SPY, GLD and USO used independent $100,000 accounts and retained five-minute observations.',
           f'{len(named)} native controls and {len(native)} annual accounts reconciled to saved Quant receipts.',
           'All annual comparisons are retrospective. The two chronological blocks test consistency.',
           '', '## Executed native controls', '',
           '| Strategy | Net annual P&L | Gross losses | Loss-adjusted utility | Closed episodes |',
           '|---|---:|---:|---:|---:|']
    for row in sorted(pooled,key=lambda r:-r['net']):
        lines.append(f"| {row['family']} | {row['net']:,.2f} | {row['loss']:,.2f} | {row['utility']:,.2f} | {row['fills']} |")
    lines.extend(['','## Evidence coverage','',
        f'{len(actual)} genuine matching Count-entry filter replays were recovered from the saved annual archive.',
        f'{len(candidates)} retained-episode screens passed both chronological blocks on gross-loss reduction and net P&L while retaining at least half of opportunities and ten episodes per block.',
        'The directional, payoff-distance and episode tables retain actual observed prices and distinguish opportunity time from an actual fill.',
        'Exposure and early-exit experiments on retained entry episodes use observed five-minute opening prices and proportional fees. They do not recreate unrelated new opportunities after skipped or shortened trades.',
        'Signed-volume direction in the liquidity region uses candle-direction and OHLCV range allocation. The source archive contains five-minute observations. One-minute signals, signed individual prints and time spent at individual prices remain unmeasured.',
        '', '## Proprietary and unsupported variants',''])
    for row in coverage:
        if not row['nativeReceiptsAvailable'] and row['ticker']=='SPY':
            lines.append(f"- {row['family']}. {row['missingTest']}")
    lines.extend(['','## Proposed implementation scope','',
        'Retain the opening signal, the directional Count gate, native sizing, native stop and the configured exchange deadline as independently switchable research components. Keep the liquidity and volatility parameters provisional until a complete order-level comparison supports their promotion.',
        'Trade pressure and forecasting mathematics remain separate. The forecast source and no-signal behavior appear in the exported settings.',
        'The complete annual benchmark was previously inspected, so an unseen paper or later historical window is required before validating selected policies.'])
    (OUT/'19-research-summary.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    write_json('18-proposed-counttrader-genome.json',dict(status='proposed research genome; current production settings are unchanged',
        dateRange=PERIOD,tickers=list(SYMBOLS),selectionBasis='Keep source-faithful native mechanics, pair combinations on historical episodes, and promote only after new chronological order-level evidence.',
        genes={
            'openingSignal':dict(default='native',choices=['native','completed opening direction','15-minute break','15-minute retest','15-minute range failure','VWAP reclaim'],source='archived native signals and standardized observed opening components',requires='explicit executable strategy when promoting a feature'),
            'openingMinutes':dict(default=60,choices=[5,15,30,60],disabledUnsupported=[1],source='completed session-anchored market bars',prohibits='mixing successive observation lengths in an indicator input'),
            'countQualification':dict(default='off',choices=['off','position-relative sign agreement'],definition='Native direction × saved signed Count > 0',requires='available Fitness 7 direction Count',incompatible='nested CountTrader gate'),
            'countSizing':dict(default='native',choices=['native','archived native investment factor','risk-capped archived factor'],
                definition='positive a = min(2,1+a); negative a = 1/(1+abs(a)); missing or zero = 1',
                source='annual_winners_replay.native_count_investment_factor'),
            'forecastRewardDistance':dict(default='off',choices=['off','median favorable','reliability weighted favorable'],
                parameters={'minimumSupportedWeightFraction':[.25,.5,.75]},
                definition='native side times model price minus executed price, weighted only across saved modeled price points'),
            'volatility':dict(default='off',choices=['off','expansion qualification','contraction favored','inverse volatility risk'],
                requires='qualified causal variance reference and declared target before promotion'),
            'liquidity':dict(default='off',choices=['off','boundary','pressure','pressure and intensity','pressure intensity and volume','plus price-bin visits'],
                parameters={'pressureThreshold':[.10,.20,.30],'paddingATR':[.25,.5]},
                requires='five-minute OHLCV proxy kept distinct from genuine aggressor prints'),
            'trend':dict(default='off',choices=['off','signed Kaufman ER'],parameters={'lookbackHours':[4,6,8],'minimumSignedER':[0,.1,.2]}),
            'holding':dict(default='exchange close minus 30 minutes',choices=['four hours','five hours','six hours','four-hour review','native research control'],
                source='exchange calendar and native episode close',prohibits='orders past the selected production deadline'),
            'harvest':dict(default='native',choices=['native','confirmed added exposure reduction'],
                requires='owned incremental fills and independent stop protection'),
        },candidateEvidence= candidates[:40],untested='Ranges are a bounded proposal for validation and are not tuned production defaults.'))


def main():
    progress('loading actual annual research inputs')
    scope,market=inputs()
    records=list(all_receipts(scope))
    coverage,native,episodes=baseline_reports(records,market)
    progress('native fills reconciled',native=sum(r['nativeControl'] for r in native),accounts=len(native))
    model_rows=forecast_model_rows(scope,market)
    models,prices,correlations=model_ratings(model_rows,market)
    progress('individual forecast recipes graded',rows=len(model_rows),pairedModels=len(correlations))
    directional,paired=score_signals(matched_signals(records,market),market,model_rows)
    agreement_ratings(paired,model_rows)
    progress('opening clocks and agreement graded',horizonRows=len(directional),pairedSignals=len(paired))
    vol,vol_results=volatility_grades(model_rows,market)
    features,hourly=available_regional_evidence(market)
    progress('measured one-region liquidity proxies',observations=len(features))
    counts,volatility,liquidity,holding,trend,combined=episode_reports(episodes,market,features,hourly,vol,
        sorted({row['model'] for row in vol_results if row['scored']}))
    actual=actual_count_filter(records,counts)
    roster=market['SPY']['forecast']['modelRoster']
    count_ablation(episodes,market,vol,features,hourly,roster)
    zones=liquidity_summary(features,liquidity)
    candidates=portfolio_candidate((counts,volatility,liquidity,holding,trend,combined))
    comparisons=[r for r in [*native,*counts,*volatility,*liquidity,*holding,*trend,*combined]
                 if r.get('period','annual')=='annual']
    for row in native:
        row.update(netProfit=row['annualNet'],grossLoss=row['grossRealizedLoss'])
    cols=[('netProfit',True),('grossLoss',False),('capitalEfficiency',True),
          ('lossAdjustedEfficiency',True),('averageHoldingMinutes',False),('worstDrawdown',False)]
    write_csv('all-native-and-overlay-rankings.csv',rangemethod(comparisons,cols))
    output_summary(coverage,native,directional,models,actual,candidates,zones)
    sources=[dict(ticker=ticker,mode=mode,path=str(file)) for ticker,mode,file,rec in records]
    write_json('source-receipt-inventory.json',dict(annualMarket=str(ANNUAL/'market'),
        forecastArchive=str(ANNUAL/'forecasts'),controlSources=sources,
        report='Executed native results remain in the original immutable receipt directory.'))
    progress('evidence reports saved',accounts=len(native),actualMatchedCountReplays=len(actual),episodeScreenCandidates=len(candidates))


if __name__=='__main__':
    main()
