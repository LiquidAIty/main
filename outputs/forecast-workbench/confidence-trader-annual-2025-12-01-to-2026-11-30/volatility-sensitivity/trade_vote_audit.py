# Entity: Trading
# Relationship: Compares archived directional votes on winning and losing raw-pyramiding positions.

import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
OUTPUT=ROOT/'volatility-sensitivity'/'raw-pyramid-followup'/'lean-profile-study'


def time(value):
    return datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()


def audit(db):
    trades=[dict(r) for r in db.execute("""SELECT t.*,s.ticker,s.bot,s.pnl AS accountPnl
        FROM trade t JOIN simulation s ON s.id=t.simulation WHERE s.mode='raw_adds' AND s.bot LIKE '%/long'""")]
    ranked={}
    for label,sign in [('winner',1),('loser',-1)]:
        pool=sorted((r for r in trades if sign*r['pnl']>0),key=lambda r:(-sign*r['pnl'],r['simulation'],r['number']))
        ranked[label]=dict(population=len(pool),trades=pool[:math.ceil(.2*len(pool))])
    filled={(row['simulation'],row['order_id']) for row in db.execute("""SELECT f.simulation,f.order_id
        FROM fill f JOIN simulation s ON s.id=f.simulation WHERE s.mode='raw_adds' AND f.side='buy'""")}
    decisions=defaultdict(list)
    for row in db.execute("""SELECT d.*,s.ticker FROM decision d JOIN simulation s ON s.id=d.simulation
        WHERE s.mode='raw_adds' AND s.bot LIKE '%/long'"""):
        if row['cutoff']:
            decisions[row['simulation']].append((row['session'],(row['ticker'],time(row['cutoff'])),
                row['add_path']=='count_target' and (row['simulation'],row['order_id']) in filled))

    grades={}
    for row in db.execute('SELECT * FROM accuracy WHERE lead=1'):
        at=time(row['cutoff'])
        if row['resolved_at'] and time(row['resolved_at'])>at and row['correct'] in (0,1):
            grades[(row['ticker'],at,row['model'])]=row['correct']
    votes=[]
    for row in db.execute('SELECT * FROM contribution WHERE lead=1'):
        date=(row['ticker'],time(row['cutoff']))
        actual=grades.get((*date,row['model']))
        if row['vote'] in (-1,1) and row['fit'] is not None and row['fit']>0 and actual is not None:
            votes.append((date,row['model'],row['vote'],actual,row['cutoff'][:10]<='2026-05-29'))

    comparison={}
    for mode in ('held','actualAdds'):
        cohorts={}
        for name,data in ranked.items():
            dates=set()
            for trade in data['trades']:
                for session,date,added in decisions[trade['simulation']]:
                    if trade['opened']<session<trade['closed'] and (mode=='held' or added):
                        dates.add(date)
            cohorts[name]=dates
        shared=cohorts['winner']&cohorts['loser']
        for dates in cohorts.values():
            dates.difference_update(shared)
        stats=defaultdict(lambda:defaultdict(lambda:defaultdict(int)))
        for date,model,vote,actual,early in votes:
            for name,dates in cohorts.items():
                if date not in dates:
                    continue
                result=stats[model][name]
                result['scored']+=1
                result['correct']+=actual
                if vote<0:
                    result['opposed']+=1
                    result['correctOpposition']+=actual
                    result['wrongOpposition']+=1-actual
                    result['wrongFirstHalf' if early else 'wrongSecondHalf']+=1-actual
        comparison[mode]=dict(uniqueWinners=len(cohorts['winner']),uniqueLosers=len(cohorts['loser']),
            sharedExcluded=len(shared),
            models=[dict(model=m,winner=dict(v['winner']),loser=dict(v['loser'])) for m,v in sorted(stats.items())])
    return dict(source='annual-research.sqlite: saved raw_adds long accounts, net closed trades and archived forecast grades',
        method='Top quintile within positive and negative closed trades. Unique ticker/cutoff, excluding cross-cohort dates. Actual Count adds must match executed buy fills. Native forecast labels determine correctness, rather than eventual whole-trade P&L.',
        selection=ranked,metrics=comparison)


if __name__=='__main__':
    with sqlite3.connect((ROOT/'annual-research.sqlite').as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        result=audit(db)
    (OUTPUT/'winner-loser-vote-audit.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print([(name,data['population'],len(data['trades'])) for name,data in result['selection'].items()])
    for name,report in result['metrics'].items():
        print(name,report['uniqueWinners'],report['uniqueLosers'],report['sharedExcluded'])
        ranked=sorted((row for row in report['models'] if row['winner'].get('scored',0)),
                      key=lambda row:-row['winner'].get('wrongOpposition',0)/row['winner']['scored'])
        for row in ranked:
            print(row)
