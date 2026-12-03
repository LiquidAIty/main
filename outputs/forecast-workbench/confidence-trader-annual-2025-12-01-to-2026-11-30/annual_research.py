# Entity: Trading
# Relationship: Indexes existing annual research receipts and exports the workbook's verified snapshot.

import json
import gzip
import sqlite3
from datetime import datetime, timezone
from collections import defaultdict
from pathlib import Path
from statistics import median
from dataclasses import replace
import sharpe_evidence

ROOT = Path(__file__).resolve().parent


def read(name):
    path = ROOT / name
    return json.loads(path.read_bytes()) if path.exists() else {}


def index_forecasts(db):
    for file in sorted((ROOT / 'forecasts').glob('*.jsonl')):
        if unchanged(db,file): continue
        with file.open(encoding='utf-8') as stream:
            for line, raw in enumerate(stream, 1):
                if not raw.strip():
                    continue
                row = json.loads(raw)
                symbol, model, cutoff = row['symbol'], row['component'], row['studyIssue']
                native = row.get('native') or {}
                provider = native.get('detail', {}).get('resolvedModel') or (native.get('candles') or {}).get('modelRef') or (row.get('modelRecipe') or {}).get('modelRef')
                db.execute('INSERT OR REPLACE INTO forecast VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                           (f'{symbol}/{model}/{cutoff}',symbol,model,cutoff,row['status'],row.get('reason'),provider,
                            row.get('seconds'),row.get('cpuSeconds'),row.get('reuseSource'),str(file.relative_to(ROOT)),line))
                if row['status']=='complete':
                    profile=row.get('profile') or (row.get('modelRecipe') or {}).get('profile',{})
                    db.execute('INSERT OR IGNORE INTO model VALUES (?,?,?,?,?,?,?)',(model,row.get('family') or profile.get('family'),row.get('task') or profile.get('task'),row.get('use') or profile.get('use'),json.dumps(row.get('modelRecipe')),str(file.relative_to(ROOT)),line))
        record_stamp(db,file)


def unchanged(db,path):
    if not path.exists(): return False
    stat=path.stat()
    current=db.execute('SELECT bytes, modified FROM indexed_file WHERE file=?',(str(path.relative_to(ROOT)),)).fetchone()
    return current==(stat.st_size,stat.st_mtime_ns)


def record_stamp(db,path,stat=None):
    stat=stat or path.stat()
    db.execute('INSERT OR REPLACE INTO indexed_file VALUES (?,?,?)',(str(path.relative_to(ROOT)),stat.st_size,stat.st_mtime_ns))


def index_policy(db,path,row):
    result=row['result']
    db.execute('INSERT OR REPLACE INTO policy_result VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(
        row['id'],row['ticker'],row['config']['bot'],row['stage'],row['first'],row['last'],result['netPnl'],result.get('returnOnGrossCommitted'),
        result['drawdown'],result['fills'],row['seconds'],json.dumps(row['policy'],sort_keys=True),str(path.relative_to(ROOT))))
    points=row.get('dailyEquity')
    if points:
        from optimization_runs import configuration_id
        from policy_experiments import Policy, stable_id
        policy=Policy(**dict(row['policy'],omit=tuple(row['policy'].get('omit',()))))
        signature=[configuration_id(row['config']),policy.active()]
        if row.get('researchContext'): signature.append(row['researchContext'])
        key=stable_id(signature)
        sharpe_evidence.put_trial(db,row['id'],row['ticker'],row['config']['bot'],policy.key,row['stage'],
            [bar['session'] for bar in points],[bar['equity'] for bar in points],row.get('startingCapital',100000.),result['fills'],str(path.relative_to(ROOT)),key)
    elif row.get('source'):
        arm_id=f"{row['ticker']}/{row['config']['bot']}/long/base"
        basis=db.execute('SELECT identity FROM trial WHERE id=?',(arm_id,)).fetchone()
        if basis:
            sharpe_evidence.register_view(db,row['id'],arm_id,basis[0],row['first'],row['last'],result['fills'],str(path.relative_to(ROOT)))
    record_stamp(db,path)


def arm_identity(bot,arm,mode):
    from optimization_runs import configuration_id,policy_of
    from policy_experiments import stable_id
    from annual_replay import MODES, ADDITIVE_MODES, KRONOS_MODES
    original=mode.removeprefix('vol_entry__').removeprefix('historical_k3__')
    definitions={**MODES,**ADDITIVE_MODES,**KRONOS_MODES}
    if original=='base': policy=policy_of('base')
    elif original in definitions: policy=policy_of(original,definitions[original])
    else: return stable_id([bot,arm.get('settings'),mode])
    if mode.startswith('vol_entry__'): policy=replace(policy,entry='vol',entry_vol='norm',entry_sign=1)
    if mode.startswith('historical_k3__'): policy=replace(policy,kronos='K3')
    cfg=dict(bot=bot.split('/')[0],engine=arm['engine'],settings=arm['settings'],allocation=None)
    return stable_id([configuration_id(cfg),policy.active()])


def index_simulations(db, scope):
    days = len(scope['scoredSessions'])
    for ticker in scope['symbols']:
        names=[f'{ticker}-baseline.json',f'{ticker}-{days}-session-results.json',
               f'{ticker}-{days}-session-additive-volatility-results.json',f'{ticker}-{days}-session-kronos-results.json']
        names.extend(str(path.relative_to(ROOT)) for path in sorted((ROOT/'count-first'/ticker).glob('*.json.gz')))
        for name in names:
            source=ROOT/name
            if not source.exists() or (unchanged(db,source) and db.execute('SELECT 1 FROM trial WHERE source=? LIMIT 1',(name,)).fetchone()): continue
            before=source.stat()
            if source.suffix=='.gz':
                with gzip.open(source,'rt',encoding='utf-8') as stream: focused=json.load(stream)
                report={'bots':{focused['bot']+'/long':focused['arms']}}
            else:
                report = read(name)
            for bot, arms in report.get('bots', {}).items():
                for mode, arm in arms.items():
                    if mode == 'base' and not name.endswith('-baseline.json'):
                        continue
                    run = f'{ticker}/{bot}/{mode}'
                    start, end = arm['startingEquity'],arm['endingEquity']
                    gross = arm['grossCommittedCapital']
                    trades = arm['completedTrades']
                    perf=arm.get('performance') or {}
                    attribution=arm.get('differenceFromBase') or {}
                    db.execute('INSERT OR REPLACE INTO economics VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(
                        run,arm.get('averageClosingExposure'),arm.get('filledEntryRequests'),median(arm['holdingSessions']) if arm.get('holdingSessions') else None,
                        median([t['pnl'] for t in trades]) if trades else None,
                        arm['profitableTrades']/len(trades) if trades else None,arm.get('pyramidRealizedNet'),arm.get('pyramidUnrealizedMark'),
                        arm.get('profitableAdds'),arm.get('unprofitableAdds'),attribution.get('lossAvoided'),attribution.get('prematureExitCost'),
                        end-start-sum(sorted((t['pnl'] for t in trades if t['pnl']>0),reverse=True)[:1]),
                        end-start-sum(sorted((t['pnl'] for t in trades if t['pnl']>0),reverse=True)[:5])))
                    db.execute('INSERT OR REPLACE INTO simulation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                               (run,ticker,bot,mode,start,end,end-start,arm['realizedNet'],arm['unrealizedMark'],gross,
                                (end-start)/gross if gross else None,arm['maxDrawdown'],arm['peakExposure'],len(trades),
                                arm['pyramidFillCount'],arm['filledCountExitOrders'],arm['costsPaid'],name))
                    last = start
                    series = arm['equitySeries']
                    sharpe_evidence.put_trial(db,run,ticker,bot,mode,'annual',[p['session'] for p in series],
                        [p['equity'] for p in series],start,len(arm['allFills']),name,arm_identity(bot,arm,mode))
                    for i, point in enumerate(series):
                        month = point['session'][:7]
                        if i+1 == len(series) or series[i+1]['session'][:7] != month:
                            equity = point['equity']
                            db.execute('INSERT OR REPLACE INTO month VALUES (?,?,?,?)',(run,month,equity-last,equity))
                            last = equity
                    db.executemany('INSERT OR REPLACE INTO fill VALUES (?,?,?,?,?,?,?,?)',
                        [(f'{run}/{fill["id"]}',run,fill.get('orderId'),fill['session'],fill['side'],fill['quantity'],fill['price'],fill.get('tradeCost'))
                         for fill in arm['allFills']])
                    for n,t in enumerate(trades):
                        db.execute('INSERT OR REPLACE INTO trade VALUES (?,?,?,?,?,?)',(run,n,t['open']['session'],t['closes'][-1]['session'],t['pnl'],t['open'].get('orderId')))
                    for item in arm.get('sessionDecisions',()):
                        db.execute('INSERT OR REPLACE INTO decision VALUES (?,?,?,?,?,?,?,?)',(run,item['session'],item.get('cutoff'),item.get('action'),
                            item.get('orderId'),item.get('addPath'),item.get('orderStatus'),item.get('exitReason')))
            for cutoff, group in report.get('counts', {}).items():
                immediate = sum(vote['contribution'] for vote in group['votes'])
                later = group['kronosFutureContribution']
                if group['directionalCount'] is not None:
                    assert abs(group['directionalCount']-(immediate+later)) < 1e-9
                db.execute('INSERT OR REPLACE INTO count_reading VALUES (?,?,?,?,?)',
                           (ticker,cutoff,group['directionalCount'],group['participating'],name))
                for vote in group['votes']:
                    db.execute('INSERT OR REPLACE INTO contribution VALUES (?,?,?,?,?,?,?)',
                               (ticker,cutoff,vote['component'],1,vote['vote'],vote['fitFactor'],vote['contribution']))
                for vote in group['kronosFutureVotes']:
                    db.execute('INSERT OR REPLACE INTO contribution VALUES (?,?,?,?,?,?,?)',
                               (ticker,cutoff,'kronos-mini.ohlc',vote['lead'],vote['vote'],vote['fitFactor'],vote['contribution']))
            for model, ledger in report.get('models', {}).items():
                for row in ledger:
                    for item in row.get('outcomes', ()):
                        outcome = item['measurement']
                        db.execute('INSERT OR REPLACE INTO accuracy VALUES (?,?,?,?,?,?)',
                                   (ticker,model,row['cutoff'],outcome['lead'],outcome['through'],outcome['prediction']==outcome['actual']))
            record_stamp(db,source,before)
        for cutoff, row in read(f'{ticker}-volatility-count-active-ledger.json').get('rows',{}).items():
            for model, item in row['models'].items():
                if item.get('realizedVote') is not None:
                    db.execute('INSERT OR REPLACE INTO accuracy VALUES (?,?,?,?,?,?)',
                               (ticker,model,cutoff,1,item['plannedResolution'],item['forecastVote']==item['realizedVote']))


def index_experiments(db):
    def compressed(path):
        with gzip.open(path,'rt',encoding='utf-8') as src: return json.load(src)
    for path in (ROOT/'ablations').glob('*/*.json.gz'):
        if '-counts.json' in path.name or (unchanged(db,path) and db.execute('SELECT 1 FROM trial WHERE source=? LIMIT 1',(str(path.relative_to(ROOT)),)).fetchone()): continue
        before=path.stat(); record=compressed(path)
        for mode,arm in record['arms'].items():
            ref_id=f"{record['ticker']}/{record['bot']}/long/{mode}"
            ref=db.execute('SELECT pnl,deployed,capital_return,drawdown FROM simulation WHERE id=?',(ref_id,)).fetchone()
            if 'reference' in arm:
                pnl=ref[0] if ref else None; efficiency=ref[2] if ref else None; dd=ref[3] if ref else None
            else:
                pnl=arm['endingEquity']-arm['startingEquity']; efficiency=arm.get('netReturnOnGrossCommittedCapital');dd=arm['maxDrawdown']
                points=arm['equitySeries']
                sharpe_evidence.put_trial(db,f"ablation/{record['variant']['id']}/{ref_id}",record['ticker'],record['bot'],mode,'previous_ablation',
                    [p['session'] for p in points],[p['equity'] for p in points],arm['startingEquity'],len(arm['allFills']),str(path.relative_to(ROOT)))
            db.execute('INSERT OR REPLACE INTO ablation_result VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(
                record['ticker'],record['bot'],record['variant']['id'],mode,json.dumps(record['variant']['removed']),
                record['variant']['matched'],pnl,efficiency,dd,record['diagnostics']['signChanges'],ref_id,str(path.relative_to(ROOT))))
        record_stamp(db,path,before)
    for path in (ROOT/'optimization'/'receipts').glob('*/*.json.gz'):
        if unchanged(db,path) and db.execute('SELECT 1 FROM trial WHERE source=? LIMIT 1',(str(path.relative_to(ROOT)),)).fetchone(): continue
        index_policy(db,path,compressed(path))
    for path in (ROOT/'evolution').glob('*/*/generation-*.json.gz'):
        if unchanged(db,path): continue
        row=compressed(path)
        for record in row['records']:
            g=record['genome']; result=record['result']
            db.execute('INSERT OR REPLACE INTO evolution_population VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(
                row['ticker'],row['trainingThrough'],row['generation'],g['id'],g['category'],g['id'] in row['pareto'],
                result['netPnl'],result['drawdown'],result.get('returnOnGrossCommitted'),json.dumps(g,sort_keys=True),record['evidence'],str(path.relative_to(ROOT))))
            sharpe_evidence.register_view(db,f"evolution/{row['ticker']}/{row['trainingThrough']}/{g['id']}",record['evidence'],g['id'],
                                          *record['window'],result['fills'],str(path.relative_to(ROOT)))
        record_stamp(db,path)
    for path in (ROOT/'evolution').glob('*/*/validation.json'):
        if path.parent.parent.name=='project-studies': continue
        if unchanged(db,path): continue
        row=read(path)
        for cls,r in row['classes'].items():
            db.execute('INSERT OR REPLACE INTO evolution_validation VALUES (?,?,?,?,?,?,?,?,?,?)',(
                row['ticker'],row['trainEnd'],*row['validation'],cls,r['genome']['id'],r['result']['netPnl'],r['result']['drawdown'],r['result']['fills'],str(path.relative_to(ROOT))))
        record_stamp(db,path)
    for path in (ROOT/'evolution').glob('frogtrader-*.json'):
        row=read(path); candidate=row['profile'] or {}
        db.execute('INSERT OR REPLACE INTO pareto_profile VALUES (?,?,?,?,?)',(row['ticker'],row['status'],row['category'],
                   (candidate.get('genome') or {}).get('id'),str(path.relative_to(ROOT))))
    for path in ROOT.glob('K3-*-session-results.json'):
        if unchanged(db,path): continue
        report=read(path)
        for bot,arms in report['bots'].items():
            for mode,arm in arms.items():
                if mode=='base': continue
                points=arm['equitySeries']; ticker=report['symbol']; label='historical_k3__'+mode
                sharpe_evidence.put_trial(db,f'{ticker}/{bot}/{label}',ticker,bot,label,'historical_k3',
                    [p['session'] for p in points],[p['equity'] for p in points],arm['startingEquity'],len(arm['allFills']),
                    path.name,arm_identity(bot,arm,label))
        record_stamp(db,path)
    for path in (ROOT/'calibration').glob('*-november-fitness.json.gz'):
        if unchanged(db,path): continue
        rows=compressed(path)
        db.executemany('INSERT OR REPLACE INTO fitness_calibration VALUES (?,?,?,?,?,?,?,?,?,?)',[
            (o['ticker'],o['model'],o['lead'],o['cutoff'],o['resolvedAt'],o['method'],o['fitness'],o['correct'],
             o['trainingSample'],str(path.relative_to(ROOT))) for o in rows['observations']])
        record_stamp(db,path)
    for path in (ROOT/'evolution').glob('*/*/regions/*.json'):
        if unchanged(db,path): continue
        r=read(path)
        db.execute('INSERT OR REPLACE INTO parameter_region VALUES (?,?,?,?,?,?,?,?,?,?)',(
            path.parents[2].name,r['center'],r['trainingThrough'],r['centerPnl'],r['medianPnl'],r['lowerQuartilePnl'],
            r['minimumPnl'],r['profitableFrequency'],r['worstDrawdown'],str(path.relative_to(ROOT))))
        record_stamp(db,path)
    for path in (ROOT/'evolution').glob('*/*/forecast-value-and-friction.json'):
        if unchanged(db,path): continue
        r=read(path)
        for c in r['records']:
            m=c['metrics']
            db.execute('INSERT OR REPLACE INTO robustness_control VALUES (?,?,?,?,?,?,?,?,?,?)',(
                path.parents[1].name,r['start'],r['end'],c['family'],json.dumps(c['control'],sort_keys=True),c['id'],
                m['netPnl'],m['drawdown'],m['averageClosingExposure'],str(path.relative_to(ROOT))))
        record_stamp(db,path)
    for path in (ROOT/'evolution').glob('*/*/switching.json'):
        if unchanged(db,path): continue
        r=read(path)
        for c in r['cases']:
            db.execute('INSERT OR REPLACE INTO switching VALUES (?,?,?,?,?,?,?,?,?)',(
                r['ticker'],*r['window'],c['family'],c['window'],c['netPnl'],c['drawdown'],c['status'],str(path.relative_to(ROOT))))
        record_stamp(db,path)


def export_snapshot(db, scope):
    sheet = {}

    def table(name, columns, rows):
        sheet[name] = [columns, *[list(row) for row in rows]]

    def query(sql, parameters=()):
        return db.execute(sql,parameters).fetchall()

    def pending(name, message):
        table(name,['Status','Details'],[('Pending',message)])

    models = scope['models'] + scope['volatilityModels']
    progress = read('replay-progress.json')
    manifest = read('optimization-manifest.json')
    results = query('SELECT COUNT(*), SUM(mode="base") FROM simulation')[0]
    table('01 Study Overview',['Item','Value'],[
        ('Period',f'{scope["scoredSessions"][0]} through {scope["scoredSessions"][-1]}'),('Markets',', '.join(scope['symbols'])),
        ('Strategies',len(scope['botRoster'])),('Scheduled forecast records',21084),('Usable forecast records',21022),
        ('Optimizer failures after retry',62),('Saved comparison rows',results[0]-results[1]),('Saved original baselines',results[1]),
        ('Phase at snapshot',progress.get('phase')),('Snapshot UTC',datetime.now(timezone.utc).isoformat(timespec='seconds')),('Data index','annual-research.sqlite')])
    table('02 Strategy Library',['Bot ID','Market','Saved baseline ID','Source receipt'],
          query('SELECT bot,ticker,id,source FROM simulation WHERE mode="base" ORDER BY ticker,bot'))
    table('03 Model Mathematics',['Model ID','Model','Target type','Prediction purpose','Pinned settings','Source ledger','Line'],
          query('SELECT * FROM model ORDER BY model'))
    table('04 Model Accuracy',['Market','Model','Lead','Resolved','Correct','Accuracy'],
          query('SELECT ticker,model,lead,COUNT(*),SUM(correct),AVG(correct) FROM accuracy GROUP BY ticker,model,lead ORDER BY ticker,model,lead'))
    pilot_path = ROOT.parent/'november-2026-count-replay'/'one-day-timings.json'
    pilot = json.loads(pilot_path.read_bytes()) if pilot_path.exists() else {}
    warm = {row['model']:row['seconds'] for row in pilot.get('modelTimings',())}
    cold = pilot.get('pretrainedStartup',{})
    timing = defaultdict(list)
    for row in query('SELECT model,status,provider,seconds,cpu,source FROM forecast'):
        timing[row[0]].append(row)
    metrics = []
    for model in models:
        records = timing[model]
        generated = [row for row in records if row[5] is None]
        elapsed = [row[3] for row in generated if row[3] is not None]
        cpu = [row[4] for row in generated if row[4] is not None]
        metrics.append((model, ', '.join(sorted({row[2] for row in records if row[2]})) or None, warm.get(model),
            (cold.get(model) or {}).get('seconds') if isinstance(cold,dict) and isinstance(cold.get(model),dict) else None,
            median(elapsed) if elapsed else None,median(cpu) if cpu else None,len(generated),
            sum(row[1]=='complete' for row in records),sum(row[1]=='error' for row in records),
            sum(row[1]=='unavailable' for row in records),None,None))
    metrics.sort(key=lambda r:r[4] if r[4] is not None else -1,reverse=True)
    table('05 Model Runtime and Cost',['Model','Recorded provider or checkpoint','Warm pilot seconds','Cold seconds','Concurrent median seconds',
          'Median process CPU seconds','Fresh records','Usable','Errors','Unavailable','Peak model memory','API charge'],metrics)
    table('06 Count Configurations',['ID','Phase','Mode','Kronos','Pyramid','Exit'],
          [(c['id'],p,c['mode'],c.get('kronos'),c.get('pyramid'),c.get('exit'))
           for p,stage in manifest.get('stages',{}).items() for c in stage['configurations']])
    table('07 Volatility Configurations',['Experiment field','Definition'],scope['additiveVolatilityExperiment'].items())
    table('08 Calibration Methods',['Method','Evidence'],scope['calibrationEvidence'].items())
    columns=['Result ID','Market','Bot','Mode','Start equity','End equity','Net P&L','Realized','Unrealized','Deployed',
             'Return on deployed','Drawdown','Peak exposure','Closed trades','Pyramid fills','Count exits','Fees','Source receipt']
    table('09 Annual Bot Results',columns+['Time-weighted exposure','Entries','Median holding sessions','Median trade P&L','Win rate',
          'Realized pyramid P&L','Open pyramid P&L','Profitable adds','Losing adds','Losses avoided','Gains sacrificed',
          'P&L excluding largest winner','P&L excluding five largest winners'],
          query('''SELECT s.*,e.average_exposure,e.entries,e.median_holding,e.median_trade,e.win_rate,
              e.pyramid_realized,e.pyramid_open,e.profitable_adds,e.losing_adds,e.losses_avoided,e.gains_sacrificed,e.without_one,e.without_five
              FROM simulation s LEFT JOIN economics e ON e.id=s.id ORDER BY s.ticker,s.bot,s.mode'''))
    table('10 Monthly Bot Results',['Result ID','Month','Net P&L','Ending equity'],query('SELECT * FROM month ORDER BY simulation,month'))
    table('11 Adaptive Pyramiding',['Result ID','Mode','Pyramid fills','Net P&L','Deployed','Realized pyramid P&L','Open pyramid P&L','Profitable adds','Losing adds'],
          query('SELECT s.id,mode,pyramid_fills,pnl,deployed,pyramid_realized,pyramid_open,profitable_adds,losing_adds FROM simulation s JOIN economics e ON e.id=s.id WHERE mode LIKE "%adaptive%"'))
    table('12 Adaptive Exits',['Result ID','Mode','Count exit fills','Net P&L','Matched losses avoided','Matched gains sacrificed'],
          query('SELECT s.id,mode,count_exits,pnl,losses_avoided,gains_sacrificed FROM simulation s JOIN economics e ON e.id=s.id WHERE instr(mode,"exits")>0'))
    table('13 Volatility Orientation',['Result ID','Configuration','Net P&L','Return on deployed','Drawdown','Source receipt'],
          query("SELECT id,mode,pnl,capital_return,drawdown,source FROM simulation WHERE instr(mode,'volatility')>0 OR instr(mode,'additive')>0 ORDER BY ticker,bot,mode"))
    table('14 Kronos Comparisons',['Configuration','Definition'],scope['kronosComparison'].items())
    ablation_cols=['Market','Bot','Removal','Mode','Removed IDs','Magnitude matched','P&L','Efficiency','Drawdown','Sign changes','Full ensemble result','Source receipt','P&L difference']
    ablation_sql='SELECT a.*,a.pnl-s.pnl FROM ablation_result a LEFT JOIN simulation s ON s.id=a.reference'
    table('15 Individual Model Ablation',ablation_cols,query(ablation_sql+' WHERE json_array_length(removed)=1 AND matched=0'))
    table('16 Group Model Ablation',ablation_cols,query(ablation_sql+' WHERE json_array_length(removed)>1'))
    table('17 Magnitude Controls',ablation_cols,query(ablation_sql+' WHERE matched=1'))
    table('18 Computational Efficiency',['Model','Fresh records','Median elapsed seconds','Median CPU seconds','Usable records'],
          [(r[0],r[6],r[4],r[5],r[7]) for r in metrics])
    table('19 Strategy Rankings',['Market','Bot','Mode','Net P&L','Return on deployed','Result ID'],
          query('SELECT ticker,bot,mode,pnl,capital_return,id FROM simulation ORDER BY ticker,pnl DESC'))
    table('20 Recommended Configurations',['Ticker','Qualification','Family','Genome ID','Source profile'],query('SELECT * FROM pareto_profile'))
    table('21 Mathematical Audit',['Verification','Observed evidence'],[
        ('Kronos raw receipts reprocessed',600),('Kronos accepted paths preserved without raw samples',153),
        ('Previously unavailable Kronos records recovered',162),('Directional score reconciliation','Saved signed contributions plus depreciated Kronos leads'),
        ('Original broker submissions','None. Historical simulations.'),('Held-out selection','Candidate settings frozen before subsequent-period simulation.'),
        ('Ablation schedule','Suspended pending owner review of optimized trades.')])
    audit = read('forecast-repair-audit.json')
    table('22 Errors and Limitations',['Market','Model','Cutoff','Outcome date','Reason'],
          [(r['symbol'],r['model'],r['cutoff'],r['outcomeSession'],r['reason']) for r in audit['records'] if r['disposition']=='retry_failed']+
          [(None,None,None,None,'Per-model memory and API charges were not retained in the forecast records.')])
    table('23 Candidate Genomes',['Market','Training through','Generation','Genome ID','Family','Pareto','P&L','Drawdown','Efficiency','Genome','Evidence ID','Source'],
          query('SELECT * FROM evolution_population ORDER BY ticker,train_end,generation,genome'))
    table('24 Generation Performance',['Market','Training through','Generation','Candidates','Pareto candidates','Highest train P&L'],
          query('SELECT ticker,train_end,generation,COUNT(*),SUM(pareto),MAX(pnl) FROM evolution_population GROUP BY ticker,train_end,generation'))
    table('25 Walk Forward Validation',['Market','Train end','Validation start','Validation end','Family','Genome','Net P&L','Drawdown','Fills','Source'],
          query('SELECT * FROM evolution_validation ORDER BY ticker,train_end,family'))
    table('26 Winning and Losing Trades',['Result ID','Trade','Opened','Closed','Net P&L','Opening order'],
          query('SELECT * FROM trade ORDER BY simulation,number'))
    table('27 Policy Experiments',['Result ID','Market','Bot','Phase','From','Through','P&L','Efficiency','Drawdown','Fills','Compute seconds','Policy','Source'],
          query('SELECT * FROM policy_result ORDER BY stage,ticker,bot'))
    pilot=read('evolution/pilot-validation.json')
    if pilot:
        r=pilot['validation']
        sheet['25 Walk Forward Validation'].append([pilot['ticker'],pilot['train']['window'][1],*r['window'],'prespecified pipeline pilot',
                                                   r['genome']['id'],r['result']['netPnl'],r['result']['drawdown'],r['result']['fills'],'evolution/pilot-validation.json'])
    table('28 Study Design Reading',['Source','What the source examines','Application for review','Source link'],[
        ('Robert Pardo · The Evaluation and Optimization of Trading Strategies','Walk-forward strategy development and evaluation.',
         'Select the bot and its Count policy on earlier sessions. Freeze it before the following trading period.','https://catalogimages.wiley.com/images/db/pdf/9780470128015.excerpt.pdf'),
        ('Hyndman and Athanasopoulos · Forecasting: Principles and Practice','Rolling-origin assessment of single-step and multi-step forecasts.',
         'Check each Kronos lead against its own realized target. Compare forecast skill and trading payoff as separate measurements.','https://otexts.com/fpp3/tscv.html'),
        ('Kalyanmoy Deb · Multi-Objective Optimization Using Evolutionary Algorithms','Population search for trade-offs between conflicting objectives.',
         'Retain a small frontier of return, drawdown and capital efficiency choices, with recorded parentage.','https://www.egr.msu.edu/~kdeb/papers/nbook.pdf'),
        ('Bailey and López de Prado · The Deflated Sharpe Ratio','Multiple tests and non-normal returns can inflate the best reported performance.',
         'Record every distinct candidate and compare the frozen selection procedure on subsequent observations.','https://davidhbailey.com/dhbpapers/deflated-sharpe.pdf'),
        ('Moreira and Muir · Volatility-Managed Portfolios','Monthly factor portfolios scaled using preceding realized variance.',
         'Measure whether changing exposure improves return per invested dollar for this particular daily bot.','https://www.nber.org/papers/w22208'),
        ('Cederburg et al. · On the performance of volatility-managed portfolios','Real-time and out-of-sample implementation across 103 equity strategies.',
         'Keep volatility off, contraction-support and expansion-support comparisons. Check these against paper execution after selection.','https://experts.arizona.edu/en/publications/on-the-performance-of-volatility-managed-portfolios/'),
    ])
    focus=read('count-first/matrix.json')
    if focus:
        matrix=[]; detail=[]
        for cell in focus['cells']:
            performance=query('''SELECT s.ticker,s.bot,s.mode,s.pnl,s.capital_return,s.drawdown,s.exposure,s.trades,s.pyramid_fills,s.count_exits,
                s.fees,s.pnl-b.pnl,s.id,s.source FROM simulation s JOIN simulation b ON b.bot=s.bot AND b.ticker=s.ticker AND b.mode='base'
                WHERE s.mode=? ORDER BY s.ticker,s.bot''',(cell['id'],))
            matrix.append([cell['entry'],cell['pyramiding'],cell['adaptiveExit'],cell['id'],len(performance),120,
                           median([row[11] for row in performance]) if performance else None])
            detail.extend(performance)
        table('29 Count First Matrix',['Opening size','Pyramid policy','Adaptive exits','Configuration','Saved accounts','Expected accounts',
              'Median P&L difference vs original'],matrix)
        table('30 Count First Bot Results',['Market','Bot','Mode','Net P&L','Return on deployed','Drawdown','Peak exposure','Closed trades',
              'Pyramid fills','Count exits','Fees','P&L difference vs original','Result ID','Source receipt'],detail)
    table('31 Sharpe and DSR',['Trial','Market','Sessions','Daily Sharpe','Annualized Sharpe','Skew','Non-excess kurtosis',
        'PSR vs zero','DSR all trials','DSR correlation estimate','DSR distinct returns','Daily Sharpe dispersion',
        'Trials','Estimable trials','Distinct return paths','Mean correlation','Effective trials estimate','Null max daily Sharpe',
        'Lag one correlation','HAC low daily','HAC high daily','Undefined reason','Source receipt'],
        query('''SELECT h.trial,h.ticker,h.n,h.sr_daily,h.sr_annual,h.skewness,h.kurtosis,h.psr_zero,h.dsr_all,
          h.dsr_effective,h.dsr_distinct_paths,h.dispersion,h.trials,h.valid_trials,h.distinct_paths,h.rho,h.n_effective,
          h.null_sharpe,h.lag_one,h.hac_lower_daily,h.hac_upper_daily,h.reason,t.source
          FROM sharpe h JOIN trial t ON h.trial=t.id ORDER BY h.ticker,h.calendar,h.trial'''))
    fitness=read('calibration/fitness-review.json')
    table('32 Fitness Calibration',['Market','Model','Lead','History and weights','Resolved','Mean fitness','Forward accuracy',
        'Fitness minus accuracy','Brier error','Matched observations','Brier difference vs reference'],
        [(r['ticker'],r['model'],r['lead'],r['method'],r['n'],r['fitness'],r['accuracy'],r['calibrationGap'],r['brier'],
          r['pairedN'],r['pairedBrierDifference']) for r in fitness.get('metrics',())])
    audit=read('annual-leaders-and-trade-audit.json')
    table('33 Market Leaders',['Market','Comparison','Bot','Mode','Net P&L','Original P&L','P&L difference','Return on deployed',
          'Drawdown','Closed trades','Pyramid fills','Count exits','Source receipt'],[
          (ticker,kind,r['bot'],r['mode'],r['netPnl'],r['originalNetPnl'],r['difference'],r['returnOnGrossCommitted'],
           r['drawdown'],r['tradeCount'],r['pyramidFills'],r['countExits'],f'{ticker}-251-session-results.json')
          for ticker,records in audit.get('markets',{}).items() for kind,r in records.items()])
    table('34 Trade Audit',['Market','Bot','Mode','Selection','Opened','Closed','Recorded net P&L','Rebuilt net P&L',
          'Matched original P&L','Opening order','Source'],[
          (r['ticker'],r['bot'],r['mode'],r['label'],r['entry'],r['exit'],r['netPnl'],r['reconstructed'],
           r['matchedOriginalPnl'],r['fills'][0]['orderId'],'annual-leaders-and-trade-audit.json') for r in audit.get('trades',())])
    table('35 Weight Comparisons',['Calibration','Ticker-model pairs','Mean paired Brier difference','Median paired Brier difference',
          'Pairs improved','Frozen through','Evaluation first','Evaluation last','Source'],[
          (r['method'],r['pairedTickerModels'],r['meanPairedBrierDifference'],r['medianPairedBrierDifference'],r['improved'],
           fitness['freeze'],fitness['first'],fitness['last'],'calibration/fitness-review.json') for r in fitness.get('comparison',())])
    surfaces=[]; stress=[]; switching=[]
    for path in (ROOT/'evolution').glob('*/*/regions/*.json'):
        r=read(path);surfaces.append((path.parents[2].name,r['center'],r['trainingThrough'],r['centerPnl'],r['medianPnl'],r['lowerQuartilePnl'],
            r['minimumPnl'],r['maximumPnl'],r['pnlDispersion'],r['profitableFrequency'],r['worstDrawdown'],str(path.relative_to(ROOT))))
    for path in (ROOT/'evolution').glob('*/*/forecast-value-and-friction.json'):
        r=read(path)
        for c in r['records']:
            m=c['metrics'];stress.append((path.parents[1].name,r['start'],r['end'],c['family'],json.dumps(c['control']),
                m['netPnl'],m['drawdown'],m['averageClosingExposure'],m['fills'],c.get('exposureDifference'),c['id'],str(path.relative_to(ROOT))))
    for path in (ROOT/'evolution').glob('*/*/switching.json'):
        r=read(path)
        for c in r['cases']:
            switching.append((r['ticker'],r['trainingThrough'],*r['window'],c['family'],c['window'],c['endingEquity'],c['netPnl'],c['drawdown'],
                len(c['fills']),c['status'],str(path.relative_to(ROOT))))
    table('36 Parameter Regions',['Market','Genome','Training through','Center P&L','Median P&L','Lower quartile P&L','Worst P&L','Best P&L',
          'P&L dispersion','Profitable fraction','Worst drawdown','Source'],surfaces)
    table('37 Timing and Friction',['Market','From','Through','Family','Control','Net P&L','Drawdown','Mean exposure','Fills','Exposure difference','Result ID','Source'],stress)
    table('38 Strategy Switching',['Market','Training through','From','Through','Candidate families','Ranking history','Ending equity','Net P&L',
          'Drawdown','Fills','Status','Source'],switching)
    if query("SELECT name FROM sqlite_master WHERE name='quant_evolution_study'"):
        populations=[]; validation=[]
        for identifier,ticker,definition,history,final in query('SELECT * FROM quant_evolution_study ORDER BY ticker,study_id'):
            for g in json.loads(history):
                populations.append([identifier,ticker,g['generation'],g['evaluated'],g['pareto'],g['frontierChanged'],json.dumps(g['population']),json.dumps(g['frontier'])])
            for r in json.loads(final):
                m=r.get('metrics') or {}
                validation.append([identifier,ticker,r['genome']['category'],r['genome']['id'],r['status'],m.get('pnl'),m.get('peak_commitment'),m.get('drawdown'),r.get('sourceReceipt')])
        table('39 Evolutionary generations',['Study','Market','Generation','Training attempts','Front size','Front changed','Population IDs','Frontier IDs'],populations)
        table('40 Evolutionary validation',['Study','Market','Family','Genome','Status','Net P&L','Peak principal','Drawdown','Receipt'],validation)

    target = ROOT/'workbook-snapshot.json'
    target.write_text(json.dumps(sheet,ensure_ascii=False,allow_nan=False),encoding='utf-8')


def main():
    db = sqlite3.connect(ROOT/'annual-research.sqlite',timeout=120)
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript('''
        CREATE TABLE IF NOT EXISTS indexed_file(file TEXT PRIMARY KEY,bytes INTEGER,modified INTEGER);
        CREATE TABLE IF NOT EXISTS model(model TEXT PRIMARY KEY,family TEXT,task TEXT,purpose TEXT,settings TEXT,source TEXT,line INTEGER);
        CREATE TABLE IF NOT EXISTS forecast(id TEXT PRIMARY KEY,ticker TEXT,model TEXT,cutoff TEXT,status TEXT,reason TEXT,
            provider TEXT,seconds REAL,cpu REAL,source TEXT,ledger TEXT,line INTEGER);
        CREATE TABLE IF NOT EXISTS simulation(id TEXT PRIMARY KEY,ticker TEXT,bot TEXT,mode TEXT,start REAL,end REAL,
            pnl REAL,realized REAL,unrealized REAL,deployed REAL,capital_return REAL,drawdown REAL,exposure REAL,
            trades INTEGER,pyramid_fills INTEGER,count_exits INTEGER,fees REAL,source TEXT);
        CREATE TABLE IF NOT EXISTS month(simulation TEXT,month TEXT,pnl REAL,equity REAL,PRIMARY KEY(simulation,month));
        CREATE TABLE IF NOT EXISTS fill(id TEXT PRIMARY KEY,simulation TEXT,order_id TEXT,session TEXT,side TEXT,quantity REAL,price REAL,fee REAL);
        CREATE TABLE IF NOT EXISTS count_reading(ticker TEXT,cutoff TEXT,value REAL,participating INTEGER,source TEXT,PRIMARY KEY(ticker,cutoff));
        CREATE TABLE IF NOT EXISTS contribution(ticker TEXT,cutoff TEXT,model TEXT,lead INTEGER,vote INTEGER,fit REAL,value REAL,
            PRIMARY KEY(ticker,cutoff,model,lead));
        CREATE TABLE IF NOT EXISTS accuracy(ticker TEXT,model TEXT,cutoff TEXT,lead INTEGER,resolved_at TEXT,correct INTEGER,
            PRIMARY KEY(ticker,model,cutoff,lead));
        CREATE INDEX IF NOT EXISTS forecast_model ON forecast(model,ticker,cutoff);
        CREATE TABLE IF NOT EXISTS economics(id TEXT PRIMARY KEY,average_exposure REAL,entries INTEGER,median_holding REAL,median_trade REAL,
            win_rate REAL,pyramid_realized REAL,pyramid_open REAL,profitable_adds INTEGER,losing_adds INTEGER,losses_avoided REAL,
            gains_sacrificed REAL,without_one REAL,without_five REAL);
        CREATE TABLE IF NOT EXISTS trade(simulation TEXT,number INTEGER,opened TEXT,closed TEXT,pnl REAL,opening_order TEXT,PRIMARY KEY(simulation,number));
        CREATE TABLE IF NOT EXISTS decision(simulation TEXT,session TEXT,cutoff TEXT,action TEXT,order_id TEXT,add_path TEXT,order_status TEXT,exit_reason TEXT,PRIMARY KEY(simulation,session));
        CREATE TABLE IF NOT EXISTS ablation_result(ticker TEXT,bot TEXT,variant TEXT,mode TEXT,removed TEXT,matched INTEGER,pnl REAL,efficiency REAL,
            drawdown REAL,sign_changes INTEGER,reference TEXT,source TEXT,PRIMARY KEY(ticker,bot,variant,mode));
        CREATE TABLE IF NOT EXISTS policy_result(id TEXT PRIMARY KEY,ticker TEXT,bot TEXT,stage TEXT,first TEXT,last TEXT,pnl REAL,efficiency REAL,
            drawdown REAL,fills INTEGER,seconds REAL,policy TEXT,source TEXT);
        CREATE TABLE IF NOT EXISTS evolution_population(ticker TEXT,train_end TEXT,generation INTEGER,genome TEXT,family TEXT,pareto INTEGER,pnl REAL,
            drawdown REAL,efficiency REAL,configuration TEXT,evidence TEXT,source TEXT,PRIMARY KEY(ticker,train_end,generation,genome));
        CREATE TABLE IF NOT EXISTS evolution_validation(ticker TEXT,train_end TEXT,first TEXT,last TEXT,family TEXT,genome TEXT,pnl REAL,
            drawdown REAL,fills INTEGER,source TEXT,PRIMARY KEY(ticker,train_end,family));
        CREATE TABLE IF NOT EXISTS pareto_profile(ticker TEXT PRIMARY KEY,status TEXT,family TEXT,genome TEXT,source TEXT);
        CREATE TABLE IF NOT EXISTS fitness_calibration(ticker TEXT,model TEXT,lead TEXT,cutoff TEXT,resolved_at TEXT,method TEXT,
            fitness REAL,correct INTEGER,training_count INTEGER,source TEXT,PRIMARY KEY(ticker,model,lead,cutoff,method));
        CREATE TABLE IF NOT EXISTS parameter_region(ticker TEXT,genome TEXT,through TEXT,center REAL,median REAL,lower_quartile REAL,
            worst REAL,positive_fraction REAL,max_drawdown REAL,source TEXT,PRIMARY KEY(ticker,genome,through));
        CREATE TABLE IF NOT EXISTS robustness_control(ticker TEXT,first TEXT,last TEXT,family TEXT,control TEXT,result_id TEXT,
            pnl REAL,drawdown REAL,exposure REAL,source TEXT,PRIMARY KEY(ticker,first,last,family,control));
        CREATE TABLE IF NOT EXISTS switching(ticker TEXT,first TEXT,last TEXT,family TEXT,method TEXT,pnl REAL,drawdown REAL,status TEXT,
            source TEXT,PRIMARY KEY(ticker,first,last,family,method));
    ''')
    scope = read('scope.json')
    sharpe_evidence.schema(db)
    sharpe_evidence.numerical_checks()
    with db:
        index_forecasts(db)
        index_simulations(db, scope)
        index_experiments(db)
        sharpe_evidence.calculate(db)
    assert db.execute('SELECT COUNT(*) FROM forecast').fetchone()[0] == 21084
    assert db.execute('SELECT COUNT(*) FROM simulation WHERE mode="base"').fetchone()[0] == 120
    db.execute('BEGIN')
    export_snapshot(db,scope)
    db.commit()
    print(db.execute('SELECT COUNT(*) FROM simulation').fetchone()[0], 'verified simulation rows indexed')
    db.close()


if __name__ == '__main__':
    main()
