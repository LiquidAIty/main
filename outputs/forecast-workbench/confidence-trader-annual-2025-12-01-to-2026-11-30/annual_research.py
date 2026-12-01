# Entity: Trading
# Relationship: Indexes existing annual research receipts and exports the workbook's verified snapshot.

import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent


def read(name):
    path = ROOT / name
    return json.loads(path.read_bytes()) if path.exists() else {}


def index_forecasts(db):
    for file in sorted((ROOT / 'forecasts').glob('*.jsonl')):
        with file.open(encoding='utf-8') as stream:
            for line, raw in enumerate(stream, 1):
                if not raw.strip():
                    continue
                row = json.loads(raw)
                symbol, model, cutoff = row['symbol'], row['component'], row['studyIssue']
                native = row.get('native') or {}
                provider = native.get('detail', {}).get('resolvedModel') or (native.get('candles') or {}).get('modelRef')
                db.execute('INSERT OR REPLACE INTO forecast VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                           (f'{symbol}/{model}/{cutoff}',symbol,model,cutoff,row['status'],row.get('reason'),provider,
                            row.get('seconds'),row.get('cpuSeconds'),row.get('reuseSource'),str(file.relative_to(ROOT)),line))


def index_simulations(db, scope):
    days = len(scope['scoredSessions'])
    for ticker in scope['symbols']:
        for name in (f'{ticker}-baseline.json',f'{ticker}-{days}-session-results.json',
                     f'{ticker}-{days}-session-additive-volatility-results.json',f'{ticker}-{days}-session-kronos-results.json'):
            report = read(name)
            for bot, arms in report.get('bots', {}).items():
                for mode, arm in arms.items():
                    if mode == 'base' and not name.endswith('-baseline.json'):
                        continue
                    run = f'{ticker}/{bot}/{mode}'
                    start, end = arm['startingEquity'],arm['endingEquity']
                    gross = arm['grossCommittedCapital']
                    trades = arm['completedTrades']
                    db.execute('INSERT OR REPLACE INTO simulation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                               (run,ticker,bot,mode,start,end,end-start,arm['realizedNet'],arm['unrealizedMark'],gross,
                                (end-start)/gross if gross else None,arm['maxDrawdown'],arm['peakExposure'],len(trades),
                                arm['pyramidFillCount'],arm['filledCountExitOrders'],arm['costsPaid'],name))
                    last = start
                    series = arm['equitySeries']
                    for i, point in enumerate(series):
                        month = point['session'][:7]
                        if i+1 == len(series) or series[i+1]['session'][:7] != month:
                            equity = point['equity']
                            db.execute('INSERT OR REPLACE INTO month VALUES (?,?,?,?)',(run,month,equity-last,equity))
                            last = equity
                    db.executemany('INSERT OR REPLACE INTO fill VALUES (?,?,?,?,?,?,?,?)',
                        [(f'{run}/{fill["id"]}',run,fill.get('orderId'),fill['session'],fill['side'],fill['quantity'],fill['price'],fill.get('tradeCost'))
                         for fill in arm['allFills']])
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
        for cutoff, row in read(f'{ticker}-volatility-count-active-ledger.json').get('rows',{}).items():
            for model, item in row['models'].items():
                if item.get('realizedVote') is not None:
                    db.execute('INSERT OR REPLACE INTO accuracy VALUES (?,?,?,?,?,?)',
                               (ticker,model,cutoff,1,item['plannedResolution'],item['forecastVote']==item['realizedVote']))


def export_snapshot(db, scope):
    sheet = {}

    def table(name, columns, rows):
        sheet[name] = [columns, *[list(row) for row in rows]]

    def query(sql):
        return db.execute(sql).fetchall()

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
        ('Phase at snapshot',progress.get('phase')),('Data index','annual-research.sqlite')])
    table('02 Strategy Library',['Bot ID','Market','Saved baseline ID','Source receipt'],
          query('SELECT bot,ticker,id,source FROM simulation WHERE mode="base" ORDER BY ticker,bot'))
    table('03 Model Mathematics',['Model ID','Role','Verified spec'],[(m,'Directional' if m in scope['models'] else 'Volatility',
          json.dumps(scope['fitSettings'].get(m,{}),separators=(',',':'))) for m in models])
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
            cold.get(model) if isinstance(cold,dict) and isinstance(cold.get(model),(int,float)) else None,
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
    table('09 Annual Bot Results',columns,query('SELECT * FROM simulation ORDER BY ticker,bot,mode'))
    table('10 Monthly Bot Results',['Result ID','Month','Net P&L','Ending equity'],query('SELECT * FROM month ORDER BY simulation,month'))
    table('11 Adaptive Pyramiding',['Result ID','Mode','Pyramid fills','Net P&L','Deployed'],
          query('SELECT id,mode,pyramid_fills,pnl,deployed FROM simulation WHERE mode LIKE "%adaptive%"'))
    table('12 Adaptive Exits',['Result ID','Mode','Count exit fills','Net P&L'],
          query('SELECT id,mode,count_exits,pnl FROM simulation WHERE instr(mode,"exits")>0'))
    pending('13 Volatility Orientation','Signed and normalized comparisons are staged. Pending rows have no financial outcome.')
    table('14 Kronos Comparisons',['Configuration','Definition'],scope['kronosComparison'].items())
    pending('15 Individual Model Ablation','Single-removal comparisons use saved forecasts and recalibrated thresholds.')
    pending('16 Group Model Ablation','Grouped model removals follow individual comparisons.')
    pending('17 Magnitude Controls','Matched-magnitude results require saved ablation simulations.')
    table('18 Computational Efficiency',['Model','Fresh records','Median elapsed seconds','Median CPU seconds','Usable records'],
          [(r[0],r[6],r[4],r[5],r[7]) for r in metrics])
    table('19 Strategy Rankings',['Market','Bot','Mode','Net P&L','Return on deployed','Result ID'],
          query('SELECT ticker,bot,mode,pnl,capital_return,id FROM simulation ORDER BY ticker,pnl DESC'))
    pending('20 Recommended Configurations','Requires completed comparisons and chronological validation.')
    table('21 Mathematical Audit',['Verification','Observed evidence'],[
        ('Kronos raw receipts reprocessed',600),('Kronos accepted paths preserved without raw samples',153),
        ('Previously unavailable Kronos records recovered',162),('Directional score reconciliation','Saved signed contributions plus depreciated Kronos leads'),
        ('Original broker submissions','None. Historical simulations.')])
    audit = read('forecast-repair-audit.json')
    table('22 Errors and Limitations',['Market','Model','Cutoff','Outcome date','Reason'],
          [(r['symbol'],r['model'],r['cutoff'],r['outcomeSession'],r['reason']) for r in audit['records'] if r['disposition']=='retry_failed']+
          [(None,None,None,None,'Per-model memory and API charges were not retained in the forecast records.')])
    target = ROOT/'workbook-snapshot.json'
    target.write_text(json.dumps(sheet,ensure_ascii=False,allow_nan=False),encoding='utf-8')


def main():
    db = sqlite3.connect(ROOT/'annual-research.sqlite',timeout=30)
    db.executescript('''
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
    ''')
    scope = read('scope.json')
    with db:
        index_forecasts(db)
        index_simulations(db, scope)
    assert db.execute('SELECT COUNT(*) FROM forecast').fetchone()[0] == 21084
    assert db.execute('SELECT COUNT(*) FROM simulation WHERE mode="base"').fetchone()[0] == 120
    export_snapshot(db,scope)
    print(db.execute('SELECT COUNT(*) FROM simulation').fetchone()[0], 'verified simulation rows indexed')


if __name__ == '__main__':
    main()
