# Entity: Trading
# Relationship: Reconciles completed order-level extensions with the component reports and exports the reviewable research archive.
import csv
from collections import defaultdict
from hashlib import file_digest
from statistics import fmean
from zipfile import ZIP_DEFLATED,ZIP_STORED,ZipFile

from study_inputs import ANNUAL,NATIVE,OPENING,OUT,PERIOD,PUBLIC,SYMBOLS,episode,inputs,read,sign,stamp,write_csv,write_json


def load_rows(name):
    with (OUT/name).open(encoding='utf-8-sig',newline='') as stream:
        return list(csv.DictReader(stream))


def reference_paths():
    for file in sorted([*OPENING.glob('*-20251201-20261130.json.gz'),*PUBLIC.glob('*.json.gz'),
                        *(OUT/'additional-native'/'receipts').glob('*--source-study.json.gz')]):
        yield file


def attach_execution_extension():
    directory=OUT/'executed-replays'/'receipts'
    proven=[]
    for path in sorted(directory.glob('*.json.gz')):
        rec=read(path)
        if rec['period']!=PERIOD or len(rec['sessions'])!=251 or rec['flatAtCutoff']!=rec['sessions']:
            raise ValueError(f'Incomplete matched replay {path.name}')
        ticker=rec['symbol']; mode=rec['mode']; short_name,policy=mode.split('--')
        method=short_name.removesuffix('-20251201-20261130')
        family=next(name for name,control in NATIVE.items() if control==method)
        base_file=OPENING/f'{ticker}-{short_name}.json.gz'
        if not base_file.exists():
            base_file=PUBLIC/f'{ticker}-{short_name}.json.gz'
        base=read(base_file)['summary']
        summary=rec['summary']
        episodes=rec['trades']
        gross=sum(max(0,t['net']) for t in episodes)
        lost=-sum(min(0,t['net']) for t in episodes)
        D=sum(sum(b['quantity']*b['price']*max(0,stamp(t['exit']['time'])-stamp(b['time']))/86400
                  for b in (t['buys'] if 'buys' in t else [t['entry']])) for t in episodes)
        if abs(gross-lost-(summary['endingEquity']-summary['startingCapital']))>.05:
            raise ValueError(f'Matched broker and fill P&L differ at {path.name}')
        proven.append(dict(family=family,ticker=ticker,period='annual',variant=policy,
            evidence='actual matched LumiBot order and fill replay against the same native position limits',
            executedEpisodes=len(episodes),grossWins=gross,grossLoss=lost,netProfit=gross-lost,
            lossAdjustedProfit=gross-2*lost,investedDollarDays=D,
            capitalEfficiency=(gross-lost)/D if D else None,lossAdjustedEfficiency=(gross-2*lost)/D if D else None,
            netChange=summary['netProfit']-base['netProfit'],grossLossReduced=abs(base['grossLosses'])-lost,
            finalEquity=summary['endingEquity'],worstDrawdown=summary['maxDrawdown'],transactionCosts=summary['fees'],
            maxOccupiedCapital=summary.get('peakInvestedCapital'),receipt=str(path),baselineReceipt=str(base_file)))
    counts=[r for r in load_rows('10-count-multiplier-results.csv') if not r.get('evidence','').startswith('actual matched LumiBot')]
    write_csv('10-count-multiplier-results.csv',[*counts,*proven])
    write_csv('executed-count-variant-replays.csv',proven)
    return proven


def add_findings(proven):
    path=OUT/'19-research-summary.md'
    base=path.read_text(encoding='utf-8').split('\n## Quantitative findings\n',1)[0].rstrip()
    def num(value):
        return float(value) if value else 0.
    rankings=[row for row in load_rows('05-individual-model-rankings.csv')
              if row['symbol']=='ALL' and row['regime']=='ALL' and num(row['rows'])>=500 and row['balancedAccuracy']]
    rank=sorted(rankings,key=lambda r:-num(r['balancedAccuracy']))[:5]
    signal=[row for row in load_rows('03-opening-direction-by-horizon.csv')
            if row['symbol']=='ALL' and row['horizon']=='60m' and num(row['uniqueTickerSessions'])>=30 and row['balancedAccuracy']]
    signal.sort(key=lambda r:-num(r['balancedAccuracy']))
    lines=[base,'','## Quantitative findings','',
           f'{len(proven)} new executed Count policy receipts are included as of this package.',
           '', '### Forecast and opening direction','']
    for row in rank:
        lines.append(f"- {row['model']} had {num(row['balancedAccuracy']):.1%} balanced close-to-close accuracy across {int(num(row['rows']))} observations.")
    for row in signal[:5]:
        lines.append(f"- {row['family']} had {num(row['balancedAccuracy']):.1%} balanced accuracy at 60 minutes across {int(num(row['uniqueTickerSessions']))} distinct ticker sessions.")
    lines.extend(['','### Position and management comparisons',''])
    for file,title in [('12-expansion-vs-contraction.csv','Volatility screen'),
                       ('14-liquidity-zone-bot-comparisons.csv','Liquidity screen'),
                       ('15-holding-duration-and-risk.csv','Holding screen'),
                       ('16-trend-following-results.csv','Trend screen')]:
        groups=defaultdict(list)
        for row in load_rows(file):
            if row['period']=='annual' and row['variant'] not in ('V0','L0','T0') and num(row['opportunities'])>=30:
                groups[row['variant'],row.get('model')].append(row)
        for (variant,model),runs in sorted(groups.items(),key=lambda item:str(item[0])):
            if not runs:
                continue
            both=sum(num(row['grossLossReduced'])>0 and num(row['netChange'])>=0 for row in runs)
            lines.append(f"- {title} {variant}{' '+model if model else ''} improved gross losses and kept or improved net profit in {both} of {len(runs)} eligible annual strategy and ticker comparisons.")
    candidates=load_rows('candidates-for-order-level-confirmation.csv')
    executed_advancing=[row for row in proven if row['executedEpisodes']>=20 and row['grossLossReduced']>0 and row['netProfit']>0 and row['netChange']>=0]
    lines.extend(['','### Components to carry forward','',
        f'{len(candidates)} paired screens passed the predeclared activity and chronological comparison checks.',
        f'{len(executed_advancing)} new executed Count replays reduced gross losses, retained or improved net profit, finished profitable and had at least 20 episodes.',
        'The approved choice set for a later optimizer is restricted to settings that survive a subsequent matched order-level comparison. Recorded screen results are prioritization evidence.'])
    for row in candidates[:8]:
        lines.append(f"- {row['family']} {row['ticker']} {row['variant']}{' '+row['model'] if row.get('model') else ''} saved {num(row['annualLossesReduced']):,.2f} in realized episode losses, with net P&L change {num(row['annualNetChange']):+,.2f}.")
    path.write_text('\n'.join(lines)+'\n',encoding='utf8')
    genome_path=OUT/'18-proposed-counttrader-genome.json'
    genome=read(genome_path)
    genome['screenedShortlist']=candidates[:12]
    genome['newExecutedCountShortlist']=executed_advancing
    genome['validatedForEvolution']=[]
    genome['selectionGate']='Initial screens are frozen research hypotheses. Add a component to the production or optimizer choice set only after a comparable order-level replay and independent chronological evidence.'
    genome['controlOnlyDefaults']={
        'openingSignal':'native','countQualification':'off','countSizing':'native','volatility':'off','liquidity':'off',
        'trend':'off','holding':'native source control; test exchange close minus 30 minutes separately',
    }
    write_json(genome_path.name,genome)


def attach_trade_model_agreement():
    _,market=inputs()
    original=load_rows('08-model-opening-agreement.csv')
    probability=defaultdict(list)
    for symbol,data in market.items():
        for day in data['days'].values():
            if not day['count']:
                continue
            origin=day['previous']['close']
            if day['officialClose']!=origin:
                hit=sign(day['count'])==sign(day['officialClose']-origin)
                probability[symbol,'official close'].append(hit)
                probability['ALL','official close'].append(hit)
            final=day['bars'].get(day['first']+6*3600)
            if final and final['open']!=origin:
                hit=sign(day['count'])==sign(final['open']-origin)
                probability[symbol,'15:30'].append(hit)
                probability['ALL','15:30'].append(hit)
    for row in original:
        if row['model']=='Confidence Count':
            observed=probability[row['symbol'],row['target']]
            row['allEligibleModelDays']=len(observed)
            row['allEligibleModelAccuracy']=fmean(observed) if observed else None
    direction=defaultdict(dict)
    for r in load_rows('individual-model-forecast-observations.csv'):
        if r['predictionDirection'] in ('-1','1'):
            direction[r['symbol'],r['session']][r['model']]=int(r['predictionDirection'])
    groups=defaultdict(list)
    for path in reference_paths():
        filename=path.name
        symbol=filename.split('-',1)[0]
        mode=filename.split('-',1)[1].removesuffix('.json.gz').removesuffix('--source-study').removesuffix('-20251201-20261130')
        family=next((label for label,key in NATIVE.items() if key==mode),None)
        if family is None:
            continue
        data=read(path)
        for raw in data['trades']:
            trade=episode(raw,symbol,family,mode)
            session=trade['session']; magnitude=sign(trade['exitPrice']-trade['entryPrice'])
            day=market[symbol]['days'][session]; count=day['count']
            candidates=dict(direction[symbol,session])
            if count:
                candidates['Confidence Count']=sign(count)
            for model,side in candidates.items():
                for ticker in (symbol,'ALL'):
                    groups[family,ticker,model].append(dict(symbol=symbol,session=session,
                        agrees=side==trade['direction'],nativeWin=trade['net']>0,
                        nativeSideCorrect=trade['direction']==magnitude,forecastCorrect=side==magnitude,
                        priceFlat=magnitude==0,net=trade['net']))
    result=[]
    for (family,symbol,model),rows in groups.items():
        agreed=[r for r in rows if r['agrees']]
        disagree=[r for r in rows if not r['agrees']]
        comparable=[r for r in rows if not r['priceFlat']]
        result.append(dict(family=family,symbol=symbol,model=model,executedNativeEpisodes=len(rows),
            distinctTickerSessions=len({(r['symbol'],r['session']) for r in rows}),
            agreementN=len(agreed),disagreementN=len(disagree),comparablePriceMoves=len(comparable),
            nativePriceDirectionCorrect=fmean(r['nativeSideCorrect'] for r in comparable) if comparable else None,
            modelPriceDirectionCorrect=fmean(r['forecastCorrect'] for r in comparable) if comparable else None,
            nativeWinRateWhenAgrees=fmean(r['nativeWin'] for r in agreed) if agreed else None,
            nativeWinRateWhenDisagrees=fmean(r['nativeWin'] for r in disagree) if disagree else None,
            nativeNetWhenAgrees=sum(r['net'] for r in agreed),nativeNetWhenDisagrees=sum(r['net'] for r in disagree)))
    write_csv('08-model-opening-agreement.csv',original)
    write_csv('model-agreement-on-executed-native-trades.csv',result)


def manifest(sources):
    rows=[]
    for file in sources:
        with file.open('rb') as stream:
            digest=file_digest(stream,'sha256').hexdigest()
        rows.append(dict(path=str(file),size=file.stat().st_size,sha256=digest))
    return rows


def package(proven):
    expected=sorted(OUT.glob('[01][0-9]-*'))
    if len(expected)!=19:
        raise ValueError(f'Expected 19 deliverable files, found {len(expected)}')
    raw=list(reference_paths())
    executed=sorted((OUT/'executed-replays'/'receipts').glob('*.json.gz'))
    observed=[OPENING/f'{symbol}-evidence.json.gz' for symbol in SYMBOLS]
    observed.extend(ANNUAL/'market'/f'{symbol}-daily.json' for symbol in SYMBOLS)
    forecasts=sorted((ANNUAL/'forecasts').glob('*.jsonl'))
    write_json('reproducible-inputs.json',dict(dateRange=PERIOD,rawExecutionFiles=manifest([*raw,*executed]),
        observedInputFiles=manifest(observed),
        forecastArchive=[dict(path=str(path),bytes=path.stat().st_size) for path in forecasts],
        archivedSourceFiles=[str(OPENING/'orb-source-comparison/annual_public_orbs.py'),
                             str(ANNUAL/'liquidity-aware-count/orb_reference.py')],
        completedAdditionalCountReplays=len(proven)))
    final=OUT/'Adaptive_CountTrader_Parametric_Study_2026-12-10.zip'
    temp=final.with_suffix('.partial')
    with ZipFile(temp,'w',ZIP_DEFLATED,compresslevel=2) as archive:
        for file in sorted(OUT.iterdir()):
            if file.is_file() and file.suffix in ('.csv','.json','.md','.py'):
                archive.write(file,'study/'+file.name)
        for file in (*raw,*executed):
            archive.write(file,'receipts/'+file.name,compress_type=ZIP_STORED)
        for file in observed:
            archive.write(file,'market-inputs/'+file.name,compress_type=ZIP_STORED if file.suffix=='.gz' else ZIP_DEFLATED)
        for file in (OPENING/'orb-source-comparison/annual_public_orbs.py',
                     ANNUAL/'liquidity-aware-count/orb_reference.py'):
            archive.write(file,'replay-source/'+file.name)
    with ZipFile(temp) as check:
        if check.testzip() is not None:
            raise ValueError('Failed research ZIP integrity validation')
    temp.replace(final)
    print(final,len(raw),len(executed),final.stat().st_size,flush=True)


if __name__=='__main__':
    attach_trade_model_agreement()
    executed=attach_execution_extension()
    add_findings(executed)
    package(executed)
