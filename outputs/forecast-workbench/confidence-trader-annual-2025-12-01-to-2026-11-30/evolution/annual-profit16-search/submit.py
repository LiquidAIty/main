# Entity: Trading
# Relationship: Submits the matched annual evolutionary experiments to the authenticated Quant study endpoint and records their definitions.

import argparse
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL,uuid5

from playwright.sync_api import sync_playwright


def submit(project):
    folder=Path(__file__).resolve().parent
    command=['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File','scripts/start-hermes-webapp.ps1','-SignInOnly','-NoOpen']
    login=subprocess.run(command,capture_output=True,text=True,timeout=120,check=True)
    urls=[s for s in re.findall(r'https?://[^\s\x1b]+',login.stdout) if urlsplit(s).hostname in ('localhost','127.0.0.1') and
          (urlsplit(s).query or urlsplit(s).fragment or 'launch' in urlsplit(s).path)]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page()
        page.goto(urls[-1],wait_until='domcontentloaded')
        page.wait_for_url('**/agentbuilder**')
        page.goto('http://127.0.0.1:9120/agentbuilder?projectId='+project,wait_until='domcontentloaded')
        rail=page.get_by_test_id('rail-quant-button')
        rail.click(timeout=90000)
        with page.expect_request(lambda r:r.method=='POST' and r.url.endswith('/forecast/optimization'),timeout=90000) as selected:
            page.get_by_role('tab',name='Optimization',exact=True).click()
        request=selected.value
        scope={k:request.post_data_json[k] for k in ('projectId','deckId','cardId')}
        def operation(body):
            response=page.request.post(request.url,data={**scope,**body},timeout=180000)
            if not response.ok: raise RuntimeError(f'{response.status} {response.text()[:1000]}')
            return response.json()
        catalog=operation(dict(action='catalog'))
        comparison=operation(dict(ticker='*',annualProfile='profit16',population='all'))
        studies={}
        for ticker in comparison['markets']:
            originals=[r for r in comparison['rows'] if r['ticker']==ticker and r['mode']=='base' and r['pnl']>0]
            bots=sorted(r['bot'].removesuffix('/long') for r in originals)
            population=len(bots)
            offspring=6
            definition=dict(name=f'{ticker} · Annual Profit 16 evolution',ticker=ticker,bot=bots[0],
                first=comparison['period'][0],last=comparison['period'][1],timeframe='1Day',
                budget=2*population+2*offspring,countProfile='profit16',periodMode='saved_count',
                objectives=dict(peak_commitment='min',pnl='max'),limits={},
                alternatives=dict(opening_allocation=[1,.75,.5],agreement_multiplier=[2,1.5,1],kronos=['K3','K1']),
                evolution=dict(population=population,offspring=offspring,generations=3,patience=0,cores=1,tournament=2,
                    crossover=.8,mutation=.35,seed=443,baseBots=bots[1:],rosterOmissions=['jev.direction_sequence'],validationStart=None))
            assert 'jev.direction_sequence' in catalog['studiedProfile']['directional']
            identity=str(uuid5(NAMESPACE_URL,json.dumps([scope,definition],sort_keys=True)))
            preview=operation(dict(action='plan',definition=definition))
            assert preview['method']=='evolution' and preview['coverage']['newForecasts']==0
            result=operation(dict(action='submit',studyId=identity,definition=definition))
            studies[ticker]=dict(id=result['id'],definition=definition,coverage=result['coverage'],
                referenceIds=[r['id'] for r in comparison['rows'] if r['ticker']==ticker and r['mode']=='profit16'])
            (folder/'submitted.json').write_text(json.dumps(studies,indent=2)+'\n',encoding='utf-8')
            print(ticker,identity,'admitted bots',population,'budget',definition['budget'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('project')
    submit(parser.parse_args().project)
