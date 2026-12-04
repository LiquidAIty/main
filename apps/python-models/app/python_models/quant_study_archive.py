# Entity: Trading
# Relationship: Reads the approved annual optimization receipts as reproducible Quant studies and exact replay reuse evidence.

import gzip
import hashlib
import json
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from app.python_models.quant_backtests import ANNUAL_STUDY
from app.python_models.quant_study_policy import CountStudyPolicy, ENTRY_VOLATILITY_MODELS


DATA=Path(__file__).resolve().parents[4]/'outputs'/'forecast-workbench'/ANNUAL_STUDY
ARCHIVE=DATA/'volatility-sensitivity'/'raw-pyramid-followup'/'quant-optimization-pilot'/'completed.json.gz'
FORMAT='quant.count-study.v1'
OBJECTIVES={'peak_commitment':'min','pnl':'max'}
DIMS={'opening_allocation':[.5,.75,1.], 'agreement_multiplier':[1.,1.5,2.], 'kronos':['K1','K3'],
      'entry':['original','agreement_double'], 'exit':['original','two_negative','both_adverse','negative_count',
      'atr_trailing','count_armed_atr','donchian_close','count_donchian_close','count_chronos_donchian',
      'kronos_future_count','kronos_terminal_break','kronos_path_agreement']}
LABELS={'half_open':'Half opening allocation','three_quarter_open':'Three-quarter opening allocation',
        'moderate_agreement':'1.5× GARCH target'}


@lru_cache(maxsize=2)
def _read(size,modified):
    with gzip.open(ARCHIVE,'rt',encoding='utf-8') as stream:
        return json.load(stream)


def completed_archive():
    if not ARCHIVE.is_file():
        return None
    stat=ARCHIVE.stat()
    return _read(stat.st_size,stat.st_mtime_ns)


@lru_cache(maxsize=2)
def _archive_hash(size,modified):
    with ARCHIVE.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def archive_hash():
    stat=ARCHIVE.stat()
    return _archive_hash(stat.st_size,stat.st_mtime_ns)


def studied_profile(bundle):
    stored=bundle['profile']
    roster=stored['common']['roster']
    volatility=tuple(stored['common']['volatilityModels'])
    if volatility!=ENTRY_VOLATILITY_MODELS:
        raise ValueError('The frozen Profit 16 volatility roster differs from the agreement rule.')
    active=(*roster,*volatility)
    accounts=[dict(ticker=case['ticker'],bot=case['bot'],netProfit=row['receipt']['metrics']['pnl'],
                   endingEquity=row['receipt']['equity'][-1]['equity'])
              for case in bundle['cases'] for row in case['points'] if row['label']=='Studied default']
    return dict(key='profit16',title='Profit 16 studied defaults',directional=roster,accounts=accounts,
                volatility=list(volatility),policy=stored['common']['policy'],
                recipes={model:stored['forecastRecipes'][model] for model in active},
                fitness={model:stored['fitness'][model] for model in active if model in stored['fitness']},
                referencePnl=stored['referencePnl'],study=stored['sourceManifest'],
                period=stored['period'],capitalPerAccount=bundle['execution']['startingCapital'])


def display_parameters(policy):
    return dict(opening_allocation=policy.get('opening_allocation',1.),
                agreement_multiplier=policy.get('agreement_multiplier',2.) if policy.get('target')=='agreement_double' else 1.,
                kronos=policy.get('kronos','K3'),entry=policy.get('entry','original'),exit=policy.get('exit','original'))


def frozen_comparisons(root,bundle,ticker):
    """Read completed, individually identified accounts for the same frozen reference."""
    seen=set()
    for case in bundle['cases']:
        if case['ticker']!=ticker: continue
        saved=next(row for row in case['points'] if row['label']=='Studied default')
        seen.add(case['bot'])
        yield case['bot'],case['strategy'],saved,case['original']
    for manifest_path in sorted((root/'volatility-sensitivity'/'profit16-annual-baseline').glob('*/manifest.json')):
        manifest=json.loads(manifest_path.read_bytes())
        contract=manifest['contract']
        if (contract['source']!=bundle['profile']['sourceManifest'] or contract['execution']!=bundle['execution']
                or contract['sessions']!=bundle['sessions'] or contract['arms'].get('profit16')!=bundle['profile']['common']): continue
        strategies={c['bot']:c['strategy'] for c in contract['cases'] if c['ticker']==ticker}
        for job in manifest['jobs']:
            if job['ticker']!=ticker or job['bot'] in seen: continue
            path=manifest_path.parent/Path(job['file']).name
            if not path.is_file(): continue
            with gzip.open(path,'rt',encoding='utf-8') as stream: data=json.load(stream)
            if data['manifest']!=manifest['id'] or data['job']!=job or data['receipt']['status']!='completed': continue
            seen.add(job['bot'])
            yield job['bot'],strategies[job['bot']],dict(policy=contract['arms']['profit16']['policy'],receipt=data['receipt']),None


def examples(bundle):
    first,last=bundle['period']
    bases={}
    for case in bundle['cases']:
        bases.setdefault(case['ticker'],case['bot'])
    if bundle.get('pilot',{}).get('bots'):
        bases[bundle['pilot']['ticker']]=bundle['pilot']['bots'][0]
    return [
        dict(id=str(uuid5(NAMESPACE_URL,f"{FORMAT}/{bundle['id']}/{ticker}")),
             name=f'{ticker} Profit 16 optimization demonstration',status='completed',archivedDemo=True,
             definition=dict(name=f'{ticker} Profit 16 comparison',ticker=ticker,bot=bot,first=first,last=last,
                             alternatives={},budget=2,objectives=OBJECTIVES.copy(),limits=bundle['limits'],
                             countProfile='profit16',timeframe='1Day'))
        for ticker,bot in bases.items()
    ]


def archive_study(identity):
    bundle=completed_archive()
    if not bundle:
        return None
    chosen=next((row for row in examples(bundle) if row['id']==str(identity)),None)
    if not chosen:
        return None
    definition=chosen['definition']
    cases=[case for case in bundle['cases'] if case['ticker']==definition['ticker']]
    profile=studied_profile(bundle)
    receipts=[]
    candidates=[]
    references={}
    for case in cases:
        strategy=dict(case['strategy'],side='long',timeframe='1Day',startingCapital=profile['capitalPerAccount'])
        points=[dict(label='Original bot',policy=asdict(CountStudyPolicy()),receipt=case['original'],
                     source='annual-original')] + case['points']
        for point in points:
            event=point['receipt']
            candidates.append(dict(id=event['id'],policy=point['policy'],effective=display_parameters(point['policy']),
                strategy=strategy,comparisonKey=case['bot'],label=LABELS.get(point['label'],point['label']),
                source=point['source']))
            receipts.append(dict(event,reused=True))
            if point['label']=='Studied default':
                references[case['bot']]=event['metrics']['pnl']
    return dict(id=chosen['id'],status='completed',error_code=None,receipts=receipts,
        design=dict(format=FORMAT,definition=definition,strategy=candidates[0]['strategy'],candidates=candidates,
                    models=dict(directional=profile['directional'],volatility=profile['volatility']),
                    studiedProfile=profile,archivedDemo=True,reference=bundle['id'],references=references,
                    coverage=dict(evaluationSessions=len(bundle['sessions']),newForecasts=0),
                    pilot=bundle['pilot']|dict(cells={case['bot']:case['cells'] for case in cases
                                                     if case['bot'] in bundle['pilot']['bots']}),
                    research=bundle['research']))


def archive_receipt(key):
    bundle=completed_archive()
    if bundle:
        for case in bundle['cases']:
            for event in [case['original'],*(row['receipt'] for row in case['points'])]:
                if event['id']==key:
                    return event
    return None


def matching_archived_receipt(bundle, definition, strategy, policy, evidence):
    if [definition.first,definition.last]!=bundle['period'] or definition.timeframe!='1Day':
        return None
    if any(strategy[name]!=value for name,value in bundle['execution'].items()):
        return None
    if not evidence.get('files') or evidence!=bundle.get('reuseVersions',{}).get(definition.ticker):
        return None
    case=next((c for c in bundle['cases'] if (c['ticker'],c['bot'])==(definition.ticker,definition.bot)),None)
    if (not case or case['strategy']['settings']!=strategy['settings'] or case['strategy']['engine']!=strategy['engine']
            or case['strategy'].get('allocation')!=strategy.get('baseAllocationPercent')):
        return None
    if policy.effective()==CountStudyPolicy().effective():
        return case['original']['id']
    profile=studied_profile(bundle)
    known=(*profile['directional'],*policy.omit)
    identity=policy.effective(known,ENTRY_VOLATILITY_MODELS)
    for row in case['points']:
        other=CountStudyPolicy(**row['policy'])
        if identity==other.effective(known,ENTRY_VOLATILITY_MODELS):
            return row['receipt']['id']
    return None
