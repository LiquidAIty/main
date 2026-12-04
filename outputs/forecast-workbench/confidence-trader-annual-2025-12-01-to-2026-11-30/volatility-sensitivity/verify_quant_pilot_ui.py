# Entity: Trading
# Relationship: Exercises the completed optimization demo and a bounded cached clone in the authenticated Quant workspace.

import argparse
import json
import os
import re
import subprocess
from time import monotonic
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def verify(project, root, agent=False, reference=False, annual=False, evolution=False, stage_validation=False):
    repo=Path.cwd()
    command=['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',
             str(repo/'scripts'/'start-hermes-webapp.ps1'),'-SignInOnly','-NoOpen']
    launch=subprocess.run(command,capture_output=True,text=True,timeout=120)
    urls=[v for v in re.findall(r'https?://[^\s\x1b]+',launch.stdout)
          if urlsplit(v).hostname in ('127.0.0.1','localhost') and
          (urlsplit(v).fragment or urlsplit(v).query or 'launch' in urlsplit(v).path)]
    if launch.returncode or not urls:
        raise RuntimeError('The official Hermes host did not return a local sign-in link.')
    proof=root/'application-verification.json'
    results=json.loads(proof.read_text()) if proof.exists() else {}
    def save():
        proof.write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport=dict(width=1520,height=1000))
        page.set_default_timeout(45000)
        page.on('pageerror',lambda exc:print('Application error:',str(exc)[:300],flush=True))
        def optimization(response):
            return response.request.method=='POST' and urlsplit(response.url).path.endswith('/forecast/optimization')
        scope={}
        def remember_scope(request):
            if request.method=='POST' and urlsplit(request.url).path.endswith('/forecast/optimization'):
                body=request.post_data_json or {}
                scope.update({k:body[k] for k in ('projectId','deckId','cardId') if k in body})
        page.on('request',remember_scope)
        page.on('response',lambda response:print('Quant HTTP',response.status,flush=True)
                if optimization(response) and response.status>=400 else None)
        page.goto(urls[-1],wait_until='domcontentloaded')
        page.wait_for_url('**/agentbuilder**',wait_until='domcontentloaded')
        print('Signed in through Hermes',flush=True)
        page.goto('http://127.0.0.1:9120/agentbuilder?projectId='+project,wait_until='domcontentloaded')
        rail=page.get_by_test_id('rail-quant-button')
        try:
            rail.wait_for(timeout=75000)
        except Exception:
            print('Project landing:',page.title(),urlsplit(page.url).path,page.locator('body').inner_text()[:350],flush=True)
            page.reload(wait_until='domcontentloaded')
        rail.click(timeout=75000)
        page.get_by_role('tab',name='Optimization',exact=True).click()
        lab=page.get_by_role('region',name='Quant optimization laboratory')
        controls=lab.get_by_role('region',name='Project study controls')
        def field(section, label):
            return section.locator('label').filter(has_text=re.compile('^'+label+r'\b')).locator('select').first
        def view_ready(ticker):
            page.wait_for_function("""ticker=>document.querySelector('.quant-optimization figure svg')&&
                [...document.querySelectorAll('.quant-optimization label')].some(e=>
                /^Market\\b/.test(e.textContent.trim())&&e.querySelector('select')?.value===ticker)""",arg=ticker)
            heading=lab.get_by_role('button',name=re.compile(r'^Results \([0-9,]+\)$')).first.inner_text()
            return dict(eligible=int(heading.split('(')[1].split(')')[0].replace(',','')),frontier=lab.locator(
                'svg [data-frontier="true"]').evaluate_all("els=>els.map(x=>x.getAttribute('data-configuration'))"))
        picker=lab.get_by_label('Study',exact=True)
        picker.wait_for(timeout=90000)
        print('Opened Quant Optimization',flush=True)
        if evolution:
            directory=Path(__file__).resolve().parents[1]/'evolution'/'annual-profit16-search'
            report=json.loads((directory/'results.json').read_bytes())['markets']
            checked={}
            for ticker,market in report.items():
                with page.expect_response(lambda r:optimization(r) and (r.request.post_data_json or {}).get('studyId')==market['study'],timeout=120000) as response:
                    picker.select_option(market['study'])
                assert response.value.ok,(response.value.status,response.value.text()[:300])
                view_ready(ticker)
                rows=response.value.json()['rows']
                ids={r['id'] for r in rows if r.get('comparisonFilterPass',True)}
                best=market['highestNetProfit']
                assert best['id'] in ids and all(r['pnl']>0 for r in rows)
                point=lab.locator('figure svg [data-configuration="'+best['id']+'"]')
                point.locator('..').focus()
                point.locator('..').press('Enter')
                inspector=lab.locator('.lab-inspector')
                inspector.wait_for(timeout=90000)
                if format(best['metrics']['pnl'],',.2f') not in inspector.inner_text():
                    lab.get_by_label('Inspect solution').select_option(best['id'])
                    inspector.get_by_text('$'+format(best['metrics']['pnl'],',.2f'),exact=True).first.wait_for()
                lab.evaluate('node=>node.scrollTop=0')
                lab.locator('figure').screenshot(path=str(directory/f'{ticker}-optimizer.png'))
                checked[ticker]=dict(study=market['study'],selected=best['id'],plotted=len(ids),pnl=best['metrics']['pnl'])
                if stage_validation:
                    saved=inspector.get_by_role('button',name='Saved for validation',exact=True)
                    if not saved.count():
                        with page.expect_response(lambda r:optimization(r) and (r.request.post_data_json or {}).get('action')=='save_solution',timeout=90000) as written:
                            inspector.get_by_role('button',name='Save candidate for validation',exact=True).click()
                        assert written.value.ok,(written.value.status,written.value.text()[:250])
                    saved.wait_for()
                    read=page.request.post('http://127.0.0.1:4000/api/trading/forecast/optimization',data={**scope,'studyId':market['study'],'solution':best['id']},timeout=120000)
                    assert read.ok and read.json()['detail']['savedCandidate']['status']=='selected_for_validation'
                    checked[ticker]['selectionStatus']='selected_for_validation'
                print(ticker,checked[ticker],flush=True)
            (directory/'preview-verification.json').write_text(json.dumps(checked,indent=2)+'\n',encoding='utf-8')
            return
        if annual:
            assert picker.input_value()==''
            def map_field(control,value):
                lab.get_by_role('button',name=control,exact=True).click()
                lab.get_by_role('group',name=control+' metrics',exact=True).locator(f'button[data-metric="{value}"]').click()
            assert [lab.get_by_role('button',name=key,exact=True).get_attribute('data-metric') for key in ('X','Y','Area','Color')]==[
                'peak_commitment','pnl','drawdown','peak_efficiency']
            def pull_tray(delta):
                handle=lab.get_by_role('button',name='Chart settings',exact=True)
                handle.scroll_into_view_if_needed()
                box=handle.bounding_box()
                x,y=box['x']+box['width']/2,box['y']+box['height']/2
                page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y+delta,steps=6);page.mouse.up()
                assert handle.get_attribute('aria-expanded')==('true' if delta<0 else 'false')
            pull_tray(-32)
            pull_tray(32)
            out={}
            api='http://127.0.0.1:4000/api/trading/forecast/optimization'
            def query(ticker,**extra):
                response=page.request.post(api,data={**scope,'ticker':ticker,'annualProfile':'profit16','population':'profitable',
                    'objectives':{'peak_commitment':'min','pnl':'max'},**extra},timeout=120000)
                assert response.ok,(response.status,response.text()[:400])
                return response.json()
            def capture(name):
                box=lab.evaluate("""e=>{e.scrollTop=0;const a=e.getBoundingClientRect(),b=e.querySelector('.lab-results').getBoundingClientRect();
                    return {x:Math.max(0,a.x),y:Math.max(0,a.y),width:Math.min(a.width,innerWidth-Math.max(0,a.x)),height:Math.min(a.height,b.top-a.top+150,innerHeight-Math.max(0,a.y))}}""")
                page.screenshot(path=str(root/name),clip=box)
            for ticker in ('*','SPY','GLD','USO'):
                field(lab,'Market').select_option(ticker)
                view_ready(ticker)
                data=query(ticker)
                rows=data['rows']
                marks=lab.locator('figure svg [data-configuration]')
                assert {r['id'] for r in rows}==set(marks.evaluate_all("els=>els.map(e=>e.dataset.configuration)"))
                assert all(r['pnl']>0 for r in rows) and rows
                front={r['id'] for r in rows if not any(
                    s['peak_commitment']<=r['peak_commitment'] and s['pnl']>=r['pnl'] and
                    (s['peak_commitment']<r['peak_commitment'] or s['pnl']>r['pnl']) for s in rows)}
                assert set(data['frontier'])==front
                assert lab.locator('figure svg polyline,figure g[role=button] text,figure [data-frontier]').count()==0
                assert lab.locator('figure svg line').count()==2
                svg=lab.locator('figure svg').bounding_box()
                handles=lab.get_by_role('button',name='X',exact=True).bounding_box()
                assert svg['width']>lab.bounding_box()['width']*.80 and handles['y']>=svg['y']+svg['height']-1
                ramp=lab.locator('.lab-color-ramp').evaluate("e=>getComputedStyle(e).backgroundImage")
                assert all(stop in ramp for stop in ('54, 111, 174','58, 171, 184','154, 174, 138','241, 174, 78')),ramp
                capture('quant-'+('all-markets' if ticker=='*' else ticker)+'-dashboard.png')
                out[ticker]=dict(plotted=len(rows),frontier=len(front),coverage=data['coverage'])
            requests=[]
            page.on('request',lambda r:requests.append(r.url) if r.url.endswith('/forecast/optimization') else None)
            for control,value in [('X','dollar_drawdown'),('Y','mean_trade'),('Color','ticker'),('Area','peak_commitment')]:
                map_field(control,value)
            assert not requests and lab.get_by_text('Market color legend',exact=False).is_visible()
            top=max(rows,key=lambda row:row['pnl'])
            lab.locator('figure [data-configuration="'+top['id']+'"]').locator('..').click()
            inspector=lab.locator('.lab-inspector')
            inspector.wait_for()
            assert top['botLabel'] in inspector.inner_text() and format(top['pnl'],',.2f') in inspector.inner_text()
            inspector.screenshot(path=str(root/'quant-inspected-account.png'))
            assert lab.locator('.lab-results tr[aria-selected=true]').count()==1
            assert lab.locator('.lab-results tbody tr').first.get_attribute('data-receipt')==top['id']
            lab.get_by_role('button',name='Parallel coordinates',exact=True).click()
            line=lab.locator('polyline[data-configuration]').first
            linked=line.get_attribute('data-configuration')
            line.focus();line.press('Enter')
            assert lab.locator('.lab-results tbody tr').first.get_attribute('data-receipt')==linked
            lab.evaluate('e=>e.scrollTop=0')
            panel_box=lab.bounding_box()
            page.screenshot(path=str(root/'quant-parallel-and-table.png'),clip=panel_box)
            lab.get_by_role('button',name='Parameter distributions',exact=True).click()
            group=lab.locator('button[data-bin]').first
            bin_size=int(group.locator('b').inner_text())
            group.click()
            assert lab.locator('.lab-results tr[aria-selected=true]').count()==bin_size
            assert lab.locator('.lab-results tbody tr').first.get_attribute('aria-selected')=='true'
            assert lab.locator('.lab-results tbody tr').count()==len(rows)
            lab.evaluate('e=>e.scrollTop=0')
            page.screenshot(path=str(root/'quant-distribution-and-table.png'),clip=lab.bounding_box())
            lab.get_by_role('button',name=re.compile(r'^Results \(')).click()
            results['linkedSpreadsheet']=dict(selectedNode=top['id'],selectedLine=linked,distributionRows=bin_size,totalRows=len(rows))
            lab.get_by_label('Show',exact=True).select_option('failed')
            bad=query('USO',population='failed')
            assert bad['rows'] and all(row['pnl']<=0 for row in bad['rows'])
            lab.get_by_label('Show',exact=True).select_option('profitable')
            field(lab,'Market').select_option('*')
            view_ready('*')
            for control,value in [('X','peak_commitment'),('Y','pnl'),('Color','peak_efficiency'),('Area','drawdown')]:
                map_field(control,value)
            page.set_viewport_size(dict(width=980,height=880))
            capture('quant-narrow-dashboard.png')
            results['baselineDashboard']=out
            results['fourMappingsLocal']=True
            results['selectedReceipt']=top['id']
            save()
            print(out,flush=True)
            return
        choice=picker.locator('option').all_text_contents()
        picker.select_option(label=next(name for name in choice if 'USO' in name and 'demonstration' in name))
        view_ready('USO')
        if reference:
            accounts=lab.locator('details').filter(has=page.get_by_text(re.compile('^Reference accounts'),exact=False)).first
            accounts.locator('summary').first.click()
            rows=accounts.locator('tbody tr').all_inner_texts()
            assert len(rows)==5 and any('GLD' in row for row in rows) and any('SPY' in row for row in rows)
            combined=accounts.locator('tfoot').inner_text()
            assert '$793,517.7' in combined and '$500,000' in combined
            accounts.screenshot(path=str(root/'profit16-accounts.png'))
            results['fullAccountReference']=dict(accounts=rows,combined=combined)
            accounts.locator('summary').first.click()
            lab.locator('figure').screenshot(path=str(root/'quant-demo-chart.png'))
            save()
            print('Verified the five-account readback, total equity and annotated plot.',flush=True)
            return
        if agent:
            study_id=results['submittedStudy']
            entry=page.get_by_test_id('main-chat-input')
            entry.fill('@quant')
            page.get_by_test_id('main-chat-address-suggestions').get_by_role('option').first.click()
            definition=dict(name='USO Profit 16 cached agent verification',ticker='USO',bot='awesome_zero',
                first='2025-12-01',last='2026-11-30',countProfile='profit16',budget=2,
                alternatives={'opening_allocation':[.5]},objectives={'pnl':'max','drawdown':'min'},
                limits={'minimum_cash':[0,None]},parentStudyId=study_id)
            prompt=(f'Read the saved Quant study {study_id} with trading.get_backtest and give its net profits. '
                    'Use trading.backtest study.action plan on this exact definition. If the plan shows two reusable '
                    'and zero new evaluations, submit once, then retrieve the resulting study using trading.get_backtest. '
                    'If it returns an existing completed ID, reopen it. Report both IDs, actual metrics and cache counts. '
                    'Historical simulation only; no broker operations. Definition '+json.dumps(definition))
            entry.fill(entry.input_value()+prompt)
            page.get_by_test_id('main-chat-submit').click()
            print('Sent scoped request to Quant',flush=True)
            api='http://127.0.0.1:4000/api/trading/forecast/optimization'
            deadline=monotonic()+180
            while monotonic()<deadline:
                catalog=page.request.post(api,data={**scope,'action':'catalog'}).json()
                study=next((s for s in catalog.get('studies',[]) if s['name']==definition['name'] and s['status']=='completed'),None)
                if study:
                    completed=page.request.post(api,data={**scope,'action':'read','studyId':study['id']}).json()
                    assert len(completed['receipts'])==2 and all(e['reused'] for e in completed['receipts'])
                    results['agentSubmittedStudy']=study['id']
                    results['agentReceiptProfits']=[e['metrics']['pnl'] for e in completed['receipts']]
                    break
                page.wait_for_timeout(3500)
            results['quantAgentResponse']=page.get_by_test_id('main-chat-message-row').last.inner_text()[-2200:]
            save()
            if not results.get('agentSubmittedStudy'):
                raise RuntimeError('The completed cache-only Quant-agent submission was not found. See recorded response.')
            print('Verified agent study and its two completed receipts',results['agentSubmittedStudy'],flush=True)
            return
        completed_markets=results.get('markets',{})
        results.setdefault('markets',{})
        for ticker in (('USO',) if set(completed_markets)=={'USO','SPY','GLD'} else ('USO','SPY','GLD','USO')):
            market=field(lab,'Market')
            if market.input_value()!=ticker:
                market.select_option(ticker)
            view=view_ready(ticker)
            results['markets'][ticker]=view
            print(ticker,view['eligible'],'eligible comparisons',flush=True)
        save()
        with page.expect_response(lambda r:optimization(r) and (r.request.post_data_json or {}).get('bot')=='aroon_trend/long',timeout=90000) as selection:
            field(lab,'Strategy').select_option('aroon_trend/long')
        reply=selection.value.json()
        print('Aroon selection',selection.value.status,len(reply.get('eligibleIds',[])),reply.get('error',''),flush=True)
        assert len(reply['eligibleIds']) in (6,8)
        lab.locator('figure svg').wait_for(timeout=90000)
        lab.locator('figure').screenshot(path=str(root/'quant-demo-chart.png'))
        lab.get_by_label('Objective pair',exact=True).select_option('drawdown|net_return')
        lab.get_by_label('Area',exact=True).select_option('peak_commitment')
        lab.get_by_label('Color',exact=True).select_option('bot')
        assert lab.get_by_text('Base strategy color legend',exact=False).is_visible()
        lab.get_by_role('button',name='95%',exact=True).click()
        lab.get_by_role('button',name='Filters',exact=True).click()
        lab.get_by_label('Net P&L ($) objective',exact=True).select_option('max')
        lab.get_by_text('Gold marks the projected frontier',exact=False).wait_for()
        lab.get_by_label('Objective pair',exact=True).select_option('peak_commitment|pnl')
        lab.get_by_label('Minimum reference profit retained (%)').fill('')
        field(lab,'Strategy').select_option('')
        lab.locator('figure').screenshot(path=str(root/'quant-demo-chart.png'))
        results['mappingsAndRetention']=True
        controls.locator('summary').filter(has_text='Add Ticker').click()
        controls.get_by_label('Ticker',exact=True).fill('QQQ')
        with page.expect_response(lambda r:optimization(r) and
                (r.request.post_data_json or {}).get('action')=='evidence') as response:
            controls.get_by_role('button',name='Check evidence').click()
        controls.get_by_role('button',name='Set up candle-only screen').wait_for()
        results['newTickerEvidence']=response.value.json()
        controls.locator('summary').filter(has_text='Add Ticker').click()
        controls.get_by_role('button',name='Clone study',exact=True).click()
        controls.get_by_label('Study name',exact=True).fill('USO Profit 16 · 0.75 opening acceptance')
        group=controls.get_by_role('group',name='Opening allocation × original',exact=True)
        group.get_by_role('checkbox',name='0.75',exact=True).check()
        group.get_by_role('checkbox',name='1',exact=True).uncheck()
        with page.expect_response(lambda r:optimization(r) and
                (r.request.post_data_json or {}).get('action')=='plan',timeout=90000) as response:
            controls.get_by_role('button',name='Preview evaluations').click()
        page.wait_for_function("""()=>[...document.querySelectorAll('button')].some(b=>
            /Launch study|Reopen completed study/.test(b.innerText)&&b.offsetParent)""",timeout=90000)
        preview=response.value.json()
        results['clonePlan']=preview
        if preview.get('existingStudyId'):
            results['submittedStudy']=preview['existingStudyId']
            controls.get_by_role('button',name=re.compile('Reopen completed study')).click()
        else:
            assert preview['new']==0 and preview['reused']==2,preview
            with page.expect_response(lambda r:r.url.endswith('/forecast/optimization') and
                    (r.request.post_data_json or {}).get('action')=='submit') as submission:
                controls.get_by_role('button',name='Launch study').click()
            results['submittedStudy']=submission.value.json()['id']
        save()
        lab.get_by_text(re.compile(r'completed · 2/2 settled')).wait_for(timeout=120000)
        field(lab,'Inspect solution').select_option(index=2)
        lab.get_by_role('button',name='Export solution').wait_for()
        results['completedCloneInspection']=True
        save()
        print('Verified markets, mappings, retention, evidence and completed clone',results['submittedStudy'],flush=True)
        browser.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('project')
    parser.add_argument('output',type=Path)
    parser.add_argument('--agent',action='store_true')
    parser.add_argument('--reference',action='store_true')
    parser.add_argument('--annual',action='store_true')
    parser.add_argument('--evolution',action='store_true')
    parser.add_argument('--stage-validation',action='store_true')
    args=parser.parse_args()
    verify(args.project,args.output,args.agent,args.reference,args.annual,args.evolution,args.stage_validation)
