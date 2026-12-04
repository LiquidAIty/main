# Entity: Trading
# Relationship: Inventories revision-pinned public strategy source paths without importing or executing their implementations.

import csv
import argparse
import json
import re
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote,unquote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
VERIFIED_LICENSES={
    'StockSharp/AlgoTrading':('StockSharp-Custom (proprietary)','StockSharp Custom License Notice'),
    'msd-rs/py-alpha-lib':('BSD-2-Clause','BSD 2-Clause License'),
    'gbeced/pyalgotrade':('Apache-2.0','Licensed under the Apache License, Version 2.0'),
}
# Directory and filename selectors describe each publisher's source layout. They
# deliberately exclude test algorithms, framework dependencies and language mirrors.
SOURCES = {
    'StockSharp/AlgoTrading': (r'(?i)^API/(?:\d{4}-\d{4}/)?(\d{4}_[^/]+)/PY/[^/]+\.py$', 'strategy example'),
    'QuantConnect/Lean': (r'^Algorithm\.Python/(?!.*(?:Regression|BenchmarkAlgorithm|TestAlgorithm))([^/]+)\.py$', 'algorithm example; includes platform demonstrations'),
    'freqtrade/freqtrade-strategies': (r'^user_data/strategies/(?:[^/]+/)*([^/]+)\.py$', 'strategy example'),
    'je-suis-tm/quant-trading': (r'(?i)^(?:[^/]+/)*([^/]*(?:backtest|strategy)[^/]*)\.py$', 'research backtest'),
    'Lumiwealth/lumibot': (r'^lumibot/example_strategies/([^/]+)\.py$', 'strategy example; includes order demonstrations'),
    'mementum/backtrader': (r'^samples/([^/]+)/[^/]+\.py$', 'backtesting sample; includes framework demonstrations'),
    'quantopian/zipline': (r'^(?:zipline/)?examples/([^/]+)\.py$', 'algorithm example'),
    'gbeced/pyalgotrade': (r'^samples/(?:[^/]+/)*([^/]+)\.py$', 'algorithm sample'),
    'jesse-ai/example-strategies': (r'^(?:strategies/)?([^/]+)/__init__\.py$', 'strategy example'),
    'vnpy/vnpy_ctastrategy': (r'^vnpy_ctastrategy/strategies/([^/]+)\.py$', 'CTA strategy'),
    'vnpy/vnpy_portfoliostrategy': (r'^vnpy_portfoliostrategy/strategies/([^/]+)\.py$', 'portfolio strategy'),
    'hummingbot/hummingbot': (r'^(?:scripts|controllers/(?:directional_trading|market_making|generic))/(?:[^/]+/)*([^/]+)\.py$', 'trading script or strategy controller'),
    'nautechsystems/nautilus_trader': (r'^nautilus_trader/examples/strategies/([^/]+)\.py$', 'strategy example'),
    'quantstart/qstrader': (r'^(?:examples|qstrader/examples)/(?:[^/]+/)*([^/]+)\.py$', 'strategy example'),
    'paperswithbacktest/awesome-systematic-trading': (r'^static/strategies/([^/]+)\.py$', 'research replication'),
    'RoboticAutomations/freqtradestrategies': (r'(?i)^(?:[^/]+/)*(?:strategies|freqaimodels)/(?:[^/]+/)*([^/]+)\.py$', 'contributed strategy or experimental model; variants included'),
    'lvlh2/alpha101': (r'^src/alpha101/(alphas)\.py$', 'factor collection; requires portfolio rules'),
    'msd-rs/py-alpha-lib': (r'(?i)^(?:[^/]+/)*(alpha101[^/]*|gtja[^/]*|alpha191[^/]*)\.(?:rs|py)$', 'factor collection; requires portfolio rules'),
    'kernc/backtesting.py': (r'^doc/examples/([^/]+)\.py$', 'research example'),
    'pmorissette/bt': (r'^docs/source/([^/]+)\.ipynb$', 'portfolio research example'),
    'fja05680/pinkfish': (r'^examples/(?:basics|portfolios|strategies)/([^/]+)/strategy\.(?:py|ipynb)$', 'research strategy or portfolio'),
    'casoon/pine-scripts': (r'^strategies/([^/]+)/[^/]+\.pine$', 'Pine strategy source'),
    'michaelchu/optopsy': (r'^(?:examples|strategies|optopsy/strategies)/(?:[^/]+/)*([^/]+)\.(?:py|ipynb)$', 'option strategy research or payoff implementation'),
}


def git_index(repo):
    """Use Git's public tree listing. No checkout, imports, builds or strategy execution."""
    with tempfile.TemporaryDirectory(prefix='quant-source-tree-') as tmp:
        git=['git','-c','core.hooksPath=NUL','-c','credential.helper=','-c','http.lowSpeedLimit=256','-c','http.lowSpeedTime=45']
        subprocess.run([*git,'clone','--bare','--depth=1','--filter=blob:none','--single-branch',
                        'https://github.com/'+repo+'.git',tmp],check=True,capture_output=True,timeout=150)
        def read(*args):
            return subprocess.run([*git,'-C',tmp,*args],check=True,capture_output=True,timeout=50).stdout
        sha=read('rev-parse','HEAD').decode().strip()
        entries=[]
        for record in read('ls-tree','-rz','HEAD').split(b'\0'):
            if not record: continue
            head,name=record.split(b'\t',1)
            _,kind,blob=head.decode().split()
            entries.append(dict(type=kind,path=name.decode('utf-8',errors='replace'),sha=blob))
        license_path=next((f['path'] for f in entries if re.fullmatch(r'licen[cs]e(?:\.\w+)?',f['path'],re.I)),None)
        license_id='unidentified'
        if license_path:
            body=read('show','HEAD:'+license_path).decode(errors='replace')[:5000]
            for needle,identifier in (('Apache License','Apache-2.0'),('MIT License','MIT'),('GNU AFFERO GENERAL PUBLIC LICENSE','AGPL (see file)'),('GNU GENERAL PUBLIC LICENSE','GPL (see file)'),('BSD 3-Clause','BSD-3-Clause')):
                if needle.lower() in body.lower():license_id=identifier;break
        return sha,license_id,dict(tree=entries,truncated=False)


def get(url):
    request = Request(url, headers={'User-Agent': 'LiquidAIty-public-strategy-catalog', 'Accept': 'application/vnd.github+json'})
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def published_text(repo,sha,path):
    with urlopen(Request(f'https://raw.githubusercontent.com/{repo}/{sha}/'+quote(path),headers={'User-Agent':'LiquidAIty-public-strategy-catalog'}),timeout=45) as response:
        return response.read().decode('utf-8')


def publisher_metadata(repo,sha):
    info={}
    if repo=='RoboticAutomations/freqtradestrategies':
        for line in published_text(repo,sha,'CATALOG.md').splitlines():
            cells=line.split('|')
            if len(cells)<5:continue
            link=re.search(r'\]\(([^)]+\.py)\)',cells[2])
            if not link:continue
            path=unquote(link[1]).removeprefix('./')
            frame=re.search(r'`(\d+(?:m|h|d|w|M))`',cells[3])
            flag=cells[1].strip()
            info[path]=dict(family=path.rsplit('/',2)[-2] if '/' in path else '',timeframe=frame[1] if frame else 'unreviewed',
                sourceAudit={'🔴':'publisher flagged lookahead','🟡':'publisher flagged for review','🟢':'publisher scanner found no pattern; unverified'}.get(flag,'unreviewed'))
    elif repo=='StockSharp/AlgoTrading':
        categories=re.findall(r'\[([^\]]+?) \(\d+\)\]\((StrategyTypes/[^)]+\.md)\)',published_text(repo,sha,'API/README.md'))
        def read_category(item):
            family,link=item
            page=published_text(repo,sha,'API/'+link)
            return {name:dict(family=family) for name in re.findall(r'href=\.\./\d+-\d+/([^/]+)/PY>',page)}
        with ThreadPoolExecutor(max_workers=3) as pool:
            for category in pool.map(read_category,categories):info.update(category)
    return info


def inventory(item, via_git=False):
    repo,(pattern,kind) = item
    api = 'https://api.github.com/repos/' + repo
    manifest = dict(repository=repo)
    rows=[]
    try:
        if via_git:
            sha,license_id,tree=git_index(repo)
        else:
            meta = get(api)
            repo = meta['full_name']
            commit = get(api+'/commits/'+quote(meta['default_branch'],safe=''))
            sha=commit['sha']
            tree = get(api+'/git/trees/'+commit['commit']['tree']['sha']+'?recursive=1')
            license_id=(meta.get('license') or {}).get('spdx_id') or 'unidentified'
        manifest.update(repository=repo,revision=sha,license=license_id,treeTruncated=tree.get('truncated',False))
        details=publisher_metadata(repo,sha)
        for file in tree['tree']:
            path=file['path']
            match=re.match(pattern,path)
            if file['type']!='blob' or not (match or path in details) or (path.endswith('/__init__.py') and repo.lower()!='jesse-ai/example-strategies'):
                continue
            if re.search(r'(^|/)(?:tests?|fixtures|deprecated/helpers)(?:/|$)',path,re.I):
                continue
            name=match[1] if match else Path(path).stem
            row=dict(repository=repo,name=name,source_type=kind,path=path,source_revision=sha,
                             blob_sha=file['sha'],repository_license=license_id,
                             url=f'https://github.com/{repo}/blob/{sha}/'+quote(path),timeframe='unreviewed',execution='source only')
            row.update(details.get(path,details.get(name,{})))
            rows.append(row)
        manifest.update(status='partial tree' if manifest['treeTruncated'] else 'indexed',sourceFiles=len(rows))
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:
        manifest.update(status='unavailable',error=str(exc),sourceFiles=0)
    return manifest,rows


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--git-tree',action='store_true')
    parser.add_argument('--refresh',action='store_true')
    parser.add_argument('--repository',action='append',default=[])
    args=parser.parse_args()
    existing=[]
    pending=dict(SOURCES)
    if not args.refresh and (ROOT/'manifest.json').exists():
        manifest=json.loads((ROOT/'manifest.json').read_bytes())
        with (ROOT/'sources.csv').open(encoding='utf-8-sig',newline='') as stream:
            saved=list(csv.DictReader(stream))
        for m in manifest['repositories']:
            if m.get('status')=='indexed' and m['repository'] in pending and m['repository'] not in args.repository:
                existing.append((m,[r for r in saved if r['repository']==m['repository']]))
                del pending[m['repository']]
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=existing+list(pool.map(lambda item:inventory(item,args.git_tree),pending.items()))
    for m,items in results:
        if m.get('revision') and m['repository'] in VERIFIED_LICENSES:
            name,signature=VERIFIED_LICENSES[m['repository']]
            notice=published_text(m['repository'],m['revision'],'LICENSE')
            if signature not in notice[:500]:raise ValueError('Re-review changed license notice: '+m['repository'])
            m['license']=name
            m['licenseSource']=f"https://github.com/{m['repository']}/blob/{m['revision']}/LICENSE"
            for item in items:item['repository_license']=name
    rows=sorted((r for _,items in results for r in items),key=lambda r:(r['repository'],r['path']))
    if not rows:raise RuntimeError('No public source inventories available')
    seen={}
    for row in rows:
        measured=row.get('timeframe','unreviewed')
        if row['repository']=='michaelchu/optopsy':
            group='Options'
        elif row['repository']=='vnpy/vnpy_portfoliostrategy' or row.get('family') in ('Arbitrage, Pairs & Relative Value','Factor, Portfolio & Rotation'):
            group='Multi-asset and portfolio'
        elif row['repository'] in ('lvlh2/alpha101','msd-rs/py-alpha-lib') or row.get('family') in ('Quantitative, Adaptive & Experimental','Fundamental, Macro & Asset-Specific'):
            group='Experimental or alternative data'
        elif re.fullmatch(r'\d+[mh]',measured) or row.get('family')=='Scalping & Execution':
            group='Intraday'
        elif re.fullmatch(r'\d+[dwM]',measured):
            group='Daily and positional'
        else:
            group='Source review required'
        row['catalogGroup']=group
        row['duplicateBlobOf']=seen.get(row['blob_sha'],'')
        seen.setdefault(row['blob_sha'],row['url'])
    with (ROOT/'sources.csv').open('w',encoding='utf-8-sig',newline='') as f:
        fields=list(dict.fromkeys(key for row in rows for key in row))
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
    counts=Counter(r['repository'] for r in rows)
    payload=dict(checkedAt=datetime.now(timezone.utc).isoformat(),repositories=[m for m,_ in results],
                 sourceFiles=len(rows),uniqueSourceBlobs=len({r['blob_sha'] for r in rows}),counts=dict(counts))
    (ROOT/'manifest.json').write_text(json.dumps(payload,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(payload,indent=2))


if __name__=='__main__':
    main()
