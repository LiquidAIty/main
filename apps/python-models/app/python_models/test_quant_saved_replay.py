# Entity: Trading
# Relationship: Tests saved annual chart replay against normalized SQLite Count, forecast and trade rows rather than research JSON blobs.

import json
import sqlite3

from app.python_models.quant_backtests import _indexed_count_evidence, _indexed_overlays


CUTOFF = '2026-11-27T18:00:00+00:00'
OUTCOME = {'timestamp': '2026-11-30T05:00:00+00:00', 'availableAfter': '2026-11-30T21:00:00+00:00'}


def test_indexed_count_evidence_preserves_recorded_values(tmp_path):
    db = sqlite3.connect(tmp_path / 'annual-research.sqlite')
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE count_reading(ticker TEXT,cutoff TEXT,value REAL,participating INTEGER,source TEXT);
        CREATE TABLE contribution(ticker TEXT,cutoff TEXT,model TEXT,lead INTEGER,vote INTEGER,fit REAL,value REAL);
        CREATE TABLE accuracy(ticker TEXT,model TEXT,cutoff TEXT,lead INTEGER,resolved_at TEXT,correct INTEGER);
        CREATE TABLE forecast(id TEXT PRIMARY KEY,ticker TEXT,model TEXT,cutoff TEXT,status TEXT,reason TEXT);
        INSERT INTO count_reading VALUES('USO','%s',4.5,2,'saved.json');
        INSERT INTO contribution VALUES('USO','%s','alpha.return',1,1,0.75,0.75);
        INSERT INTO contribution VALUES('USO','%s','beta.direction',1,-1,0.25,-0.25);
        INSERT INTO accuracy VALUES('USO','alpha.return','%s',1,'%s',0);
        INSERT INTO accuracy VALUES('USO','beta.direction','%s',1,'%s',1);
        INSERT INTO forecast VALUES('USO/alpha.return/%s','USO','alpha.return','%s','complete',NULL);
        INSERT INTO forecast VALUES('USO/beta.direction/%s','USO','beta.direction','%s','complete',NULL);
    """ % (CUTOFF, CUTOFF, CUTOFF, CUTOFF, OUTCOME['availableAfter'], CUTOFF, OUTCOME['availableAfter'],
           CUTOFF, CUTOFF, CUTOFF, CUTOFF))
    evidence = _indexed_count_evidence(db, 'USO', CUTOFF, OUTCOME, {'timeframe': '1Day'}, 'K2')
    assert evidence['count'] == evidence['directionalCount'] == evidence['investmentCount'] == 4.5
    assert (evidence['supporting'], evidence['opposing'], evidence['neutral']) == (1, 1, 0)
    assert evidence['recordedKronosPolicy'] == 'K2'
    assert evidence['candles'][0]['target'] == OUTCOME['timestamp']
    alpha, beta = evidence['votes']
    assert alpha['forecastId'] == f'USO/alpha.return/{CUTOFF}'
    assert (alpha['vote'], alpha['fitFactor'], alpha['contribution']) == (1, 0.75, 0.75)
    assert (alpha['prediction'], alpha['actual'], alpha['correct']) == (1, -1, False)
    assert (beta['vote'], beta['fitFactor'], beta['contribution']) == (-1, 0.25, -0.25)
    assert (beta['prediction'], beta['actual'], beta['correct']) == (-1, -1, True)


def test_indexed_overlays_read_the_recorded_forecast_line(tmp_path):
    ledger = tmp_path / 'forecasts' / 'USO-alpha.return.jsonl'
    ledger.parent.mkdir()
    first = {'component': 'alpha.return', 'cutoff': CUTOFF, 'symbol': 'USO', 'status': 'complete', 'forecastId': 'old'}
    row = {
        'component': 'alpha.return', 'family': 'Alpha', 'use': 'Return', 'task': 'return',
        'phase': 'current', 'status': 'complete', 'cutoff': CUTOFF, 'timeframe': '1Day',
        'horizon': 1, 'origin': {'close': 10}, 'targets': [OUTCOME['timestamp']],
        'native': {'label': 'Alpha', 'lines': [], 'bands': [], 'levels': []},
        'seconds': 0.25, 'forecastId': f'USO/alpha.return/{CUTOFF}', 'symbol': 'USO',
    }
    ledger.write_text(json.dumps(first) + '\n' + json.dumps(row) + '\n', encoding='utf-8')
    db = sqlite3.connect(tmp_path / 'annual-research.sqlite')
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE forecast(id TEXT,ticker TEXT,model TEXT,cutoff TEXT,status TEXT,reason TEXT,ledger TEXT,line INTEGER);
    """)
    db.execute('INSERT INTO forecast VALUES(?,?,?,?,?,?,?,?)', (
        row['forecastId'], 'USO', 'alpha.return', CUTOFF, 'complete', None, 'forecasts/USO-alpha.return.jsonl', 2))
    overlays, coverage = _indexed_overlays(
        db, tmp_path, {'models': ['alpha.return', 'missing.return'], 'volatilityModels': []}, 'USO', CUTOFF, OUTCOME)
    assert coverage == [
        {'component': 'alpha.return', 'status': 'complete', 'reason': None},
        {'component': 'missing.return', 'status': 'pending'},
    ]
    assert len(overlays) == 1 and overlays[0]['forecastId'] == row['forecastId']
    assert overlays[0]['history'] == [] and overlays[0]['actual'] == [OUTCOME]
