"""Offline image, tool and MCP checks without a Gateway, model, database or state mount."""
# Entity: Oracle Deployment
# Relationship: Checks source hashes, dependencies, Main host preparation, managed environment resolution and unauthenticated MCP discovery offline.
from __future__ import annotations
import argparse
from hashlib import sha256
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
# Narrow checks of the shipped boundaries. These do not certify every file in an image.
SOURCES = {
    'product-api': {'apps/backend/src': ('services/projectCardAuthority.ts', 'routes/mcpInternal.routes.ts',
                                         'routes/projects.routes.ts', 'decks/defaultProjectDeck.ts', 'decks/tradingTeam.ts',
                                         'decks/deckDomainClient.ts', 'db/migrations.ts', 'db/initializeEmpty.ts'),
                    'apps/backend/src/decks/prompts': ('analyst.md','quant.md','hedger.md','trader.md',
                                                       'worldview.md','designer.md','learner.md'),
                    'apps/backend/migrations': ('000_empty_projects.sql', '079_worker_storage.sql')},
    'python-rails': {'apps/python-models': ('app/team_operations.py', 'app/card_domain_routes.py', 'app/graph_routes.py',
                                           'app/mcp_provider_operations.py', 'app/mcp_observability.py', 'app/mcp_cbm_provider.py',
                                           'app/python_models/codegraph_repository.py', 'app/python_models/codegraph_changes.py',
                                           'app/python_models/codegraph_reference_reads.py',
                                           'app/python_models/saved_cards.py', 'app/python_models/native_task_result.py',
                                           'app/python_models/agentgraph_query.py', 'app/python_models/agentgraph_records.py',
                                           'app/python_models/agentgraph_inspection.py', 'app/python_models/agentgraph_observations.py',
                                           'app/python_models/worker_artifacts.py', 'app/python_models/worker_records.py',
                                           'app/python_models/trading_tool_operations.py', 'app/python_models/trading_jobs.py',
                                           'app/python_models/native_intraday_rules.py', 'app/python_models/managed_scalp.py',
                                           'app/python_models/paper_scalp.py', 'app/python_models/counttrader.py',
                                           'app/python_models/document_tool_operations.py',
                                           'requirements.txt'),
                     'apps': ('hermes-liquidaity-plugin/plugin.yaml',)},
    'hermes-ui': {'apps/hermes-liquidaity-plugin': ('__init__.py', 'graph_context.py', 'plugin.yaml'),
                  'deploy/oci': ('main_capture.py',),
                  'HermesLatest/hermes_cli': ('web_routers/chat_ws.py', 'web_session_sockets.py')},
    'knowgraph': {'services/knowgraph': ('app.py', 'document_store.py', 'requirements.txt')},
    'worldview': {'deploy/oci': ('worldview-server.mjs',),
                  'agent-products/gods-eye-view': ('package-lock.json', 'vite.config.js')},
    'proxy-test': {'deploy/oci': ('Caddyfile', 'test-proxy.mjs')},
}


def verify_sources(image: str, tag: str) -> bool:
    paths = {}
    for folder, names in SOURCES[image].items():
        target = {'apps/hermes-liquidaity-plugin': '/opt/hermes/plugins/liquidaity',
                  'HermesLatest/hermes_cli': '/opt/hermes/hermes_cli'}.get(folder, '/opt/liquidaity/' + folder)
        if image == 'proxy-test':
            target = '/test'
        for name in names:
            paths[target + '/' + name] = ROOT / folder / name
    result = subprocess.run(['docker', 'run', '--pull=never', '--rm', '--network', 'none', '--read-only',
                             '--memory=192m', '--cpus=1', '--entrypoint', 'sha256sum',
                             f'local/{image}:{tag}', *paths], text=True, capture_output=True, timeout=60)
    if result.returncode not in (0, 1):
        print(f'FAIL {image} unavailable or unable to read image files (Docker {result.returncode})')
        return False
    hashes = {line[66:]: line[:64] for line in result.stdout.splitlines() if line[64:66] == '  '}
    changed = [str(source.relative_to(ROOT)) for dest, source in paths.items()
               if not source.is_file() or hashes.get(dest) != sha256(source.read_bytes()).hexdigest()]
    if changed or result.returncode:
        print(f'FAIL {image} missing or different from checkout: {", ".join(changed)}')
        return False
    print(f'VERIFIED {image} {len(paths)} source files', flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag', default='oracle-prep')
    parser.add_argument('--image', choices=sorted(SOURCES), help='Run only this image during a staged build')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}', args.tag):
        parser.error('invalid image tag')
    selected = [args.image] if args.image else list(SOURCES)
    mismatches = [image for image in selected if not verify_sources(image, args.tag)]
    if mismatches:
        return 1
    checks = [
        ('python-rails', '/opt/liquidaity/apps/python-models/.venv/bin/python', ['-c', """
import sys
sys.path.insert(0, '/opt/liquidaity/apps/python-models')
from app.mcp_observability import CATALOG_SOURCE_PATHS, catalog_source_sha256
from app.python_models.codegraph_reference_reads import read_codegraph_view
from app.python_models.codegraph_repository import managed
import subprocess
from pathlib import Path
version = subprocess.check_output(['codebase-memory-mcp', '--version'], text=True, timeout=10)
assert '0.13.0' in version
for notice in ('LICENSE', 'THIRD_PARTY_NOTICES.md'):
    assert (Path('/usr/local/share/doc/codebase-memory-mcp') / notice).stat().st_size > 0
print(version.strip(), 'and provider notices available')
assert managed()
reply = read_codegraph_view(dict(projectId='unassigned', deckId='deck_builder', cardId='builder',
                                mode='source', filePath='apps/python-models/app/graph_routes.py'))
assert reply['status'] == 'unavailable' and reply['fileSource'] is None and not reply['scope']['cbmProject']
print('Unassigned Project does not receive application source or development index identity')
if not catalog_source_sha256():
    raise RuntimeError('Cannot fingerprint the packaged MCP catalog')
print(len(CATALOG_SOURCE_PATHS), 'declared MCP catalog inputs readable')
"""]),
        ('product-api', 'node', ['--check', '/opt/liquidaity/apps/backend/dist/src/main.js']),
        ('product-api', 'node', ['-e',
         "const team=require('./dist/src/decks/tradingTeam.js').createTradingTeamDeck();if(team.nodes.length!==13||team.edges.length!==12||team.nodes.some(c=>!c.prompt))throw Error('Missing Trading Team assets')"]),
        ('product-api', 'node', ['-e',
         "const fs=require('node:fs'); if(fs.existsSync('.env')||fs.existsSync('.data'))throw Error('private backend input packaged')"]),
        ('product-api', 'node', ['-e',
         "const fs=require('node:fs');const root='/opt/liquidaity/apps/backend';const name='064_trading_proposal_evidence.sql';if(!fs.existsSync(root+'/migrations/'+name)||!fs.readFileSync(root+'/dist/src/db/migrations.js','utf8').includes(name))throw new Error('Trading evidence migration not packaged/registered');console.log('Trading evidence migration packaged and registered; not applied')"]),
        ('product-api', 'node', ['-e',
         "const fs=require('node:fs');const path=require('node:path');const root='/opt/liquidaity/node_modules/.prisma/client';const engine=fs.readdirSync(root).find(n=>n.endsWith('debian-openssl-3.0.x.so.node'));if(!engine)throw new Error('Prisma OpenSSL3 engine missing');require(path.join(root,engine));console.log('Prisma native OpenSSL3 engine loads; no database connection')"]),
        ('python-rails', '/opt/liquidaity/apps/python-models/.venv/bin/python', ['-c',
         "import sys,sqlite3,fastapi,mcp,graphiti_core,engraphis,torch; from importlib.metadata import version; from pathlib import Path; assert sys.version_info[:2]==(3,11); assert sqlite3.sqlite_version_info==(3,53,4); assert version('lumibot')=='4.6.48+mcp2.1'; assert torch.__version__=='2.14.0+cpu' and torch.version.cuda is None; assert torch.tensor([1.,2.]).sum().item()==3.; assert not Path('/opt/data/state.db').exists(); print('rails imports, Torch CPU, shared SQLite3.53.4 and separate CPython verified')"]),
        ('python-rails', '/opt/hermes/.venv/bin/python', ['-c',
         "import sys,sqlite3; assert sqlite3.sqlite_version_info>=(3,51,3); sys.path.insert(0,'/opt/hermes'); from pathlib import Path; from hermes_cli._launchers import runtime_command; c=runtime_command(Path('/opt/hermes'),['--version'],home='/opt/data'); assert c and Path(c[0]).is_file(); print('existing Hermes runtime resolves; not executed; sealed SQLite',sqlite3.sqlite_version)"]),
        ('python-rails', '/opt/liquidaity/apps/python-models/.venv/bin/python', ['-c',
         "import sys;sys.path.insert(0,'/opt/liquidaity/agent-products/kronos');from model import KronosPredictor;print('Kronos package imports; no model weights or inference')"]),
        ('python-rails', '/opt/liquidaity/apps/python-models/.venv/bin/python', ['-c',
         "from lumibot.traders import Trader;print('Pinned LumiBot Trader imports; no broker or strategy started')"]),
        ('python-rails', '/opt/liquidaity/apps/python-models/.venv/bin/python', ['-c',
         """
import sys
sys.path.insert(0, '/opt/liquidaity/apps/python-models')
from app.python_models.trading_tool_operations import trading_tool_operation_definitions
from app.python_models.document_tool_operations import document_tool_operation_definitions
from jsonschema import Draft202012Validator

definitions = trading_tool_operation_definitions() + document_tool_operation_definitions()
catalog = {op.canonical_id: op for op in definitions}
assert len(catalog) == len(definitions), 'duplicate tool identifier'
for op in definitions:
    Draft202012Validator.check_schema(op.parameters_schema)
    assert callable(op.handler), op.canonical_id

# The journal and proposal writers left the catalog in 1a638c95d and 2fb3fa51f.
assert not {'trading.invert_proposal', 'trading.record_review'}.intersection(catalog)
for name, fields in {
    'trading.compare_proposals': {'originalId', 'opposingId', 'underlyingPrices'},
    'trading.read_evidence': {'proposalId', 'closedTradeId', 'workbenchRunId'},
    'trading.read_closed_trade': {'closedTradeId'},
    'documents.search': {'query', 'documentIds'},
    'documents.get_passage': {'passageId'},
}.items():
    op = catalog[name]
    assert op.available and op.access == 'read', name
    scope = {'projectId', 'deckId', '_callerCardId'} if name.startswith('trading.') else {'projectId'}
    assert scope <= op.dispatcher_context_arguments, name
    fields_in_schema = set(op.parameters_schema['properties'])
    assert fields <= fields_in_schema and not scope.intersection(fields_in_schema), name
    assert op.parameters_schema.get('additionalProperties') is False, name
print(len(catalog), 'Trading and document handlers validated. No operations invoked.')
"""]),
        ('python-rails', '/opt/liquidaity/apps/python-models/.venv/bin/python', ['-c', """
import http.client, json, os, secrets, subprocess, sys, time
origin = 'https://release.example.invalid'
issuer = 'https://issuer.example.invalid/'
resource = origin + '/mcp'
metadata = '/.well-known/oauth-protected-resource/mcp'
settings = dict(HOME='/tmp', MCP_TRANSPORT='streamable-http', MCP_HTTP_PORT='8765',
                MCP_PUBLIC_RESOURCE_URL=resource, MCP_OAUTH_ENFORCED='true', MCP_AUTH0_ISSUER_URL=issuer,
                MCP_AUTH0_AUDIENCE=resource, MCP_AUTH0_CLIENT_ID='fixture', MCP_AUTH0_REQUIRED_SCOPE='liquidaity.main',
                DATABASE_URL='postgresql://test:unused@127.0.0.1:5432/empty',
                LIQUIDAITY_INTERNAL_MCP_SECRET=secrets.token_hex(32))
def read(path, method='GET'):
    conn = http.client.HTTPConnection('127.0.0.1',8765,timeout=5)
    try:
        conn.request(method, path, b'{}' if method == 'POST' else None,
                     {'Content-Type':'application/json', 'Accept':'application/json, text/event-stream'})
        response = conn.getresponse()
        return response.status, response.headers, json.load(response)
    finally:
        conn.close()

host = subprocess.Popen([sys.executable, '-B', '/opt/liquidaity/apps/python-models/app/mcp_host.py'],
                        env={**os.environ, **settings}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    deadline = time.monotonic() + 90
    while host.poll() is None and time.monotonic() < deadline:
        try:
            status, _, state = read('/health/ready')
        except ConnectionRefusedError:
            time.sleep(.5)
            continue
        if status == 200:
            break
        if status != 503 or state.get('catalogState') == 'failed':
            raise RuntimeError('MCP initialization failed')
        time.sleep(.5)
    else:
        raise RuntimeError('MCP startup failed or timed out')
    assert state['catalogReady'] is True and state['sourceCurrent'] is True
    assert state['toolCount'] == state['uniqueToolCount'] > 0
    assert 'liquidaity' in state['completedCatalogFamilies']
    status, headers, _ = read('/mcp','POST')
    assert status == 401 and origin+metadata in headers['WWW-Authenticate'] and 'liquidaity.main' in headers['WWW-Authenticate']
    status, _, document = read(metadata)
    assert status == 200 and document['resource'] == resource and document['authorization_servers'] == [issuer]
    print('Offline MCP challenge and metadata verified;',state['toolCount'],'tools; unavailable:',state['unavailableCatalogFamilies'])
finally:
    host.terminate()
    host.wait(timeout=15)
"""]),
        ('hermes-ui', '/opt/hermes/.venv/bin/python', ['-B', '-c', """
import os, secrets
from pathlib import Path
from hermes_cli.env_loader import load_hermes_dotenv
from hermes_cli.managed_scope import get_managed_dir
from agent.secret_scope import get_secret_str
# Only the disposable /opt/data tmpfs is writable. No host credentials are mounted.
managed = Path('/opt/data/managed')
managed.mkdir(mode=0o700)
marker = secrets.token_hex(16)
with (managed / '.env').open('x') as out:
    out.write('MCP_LIQUIDAITY_API_KEY=' + marker + chr(10))
assert get_managed_dir() == managed
load_hermes_dotenv()
assert get_secret_str('MCP_LIQUIDAITY_API_KEY') == marker
print('Hermes resolves the Project managed environment on the temporary home')
"""]),
        ('hermes-ui', '/opt/hermes/.venv/bin/python', ['-B', '-c', r"""
from pathlib import Path
import os,sys,subprocess
from ruamel.yaml import YAML
home=Path('/opt/data/profiles/main')
config=home/'config.yaml'
target=home/'plugins/liquidaity'
check='/opt/liquidaity/deploy/oci/main_capture.py'
def run(write,expected=0):
    result=subprocess.run([sys.executable,'-B',check]+(['--prepare-new-main'] if write else []),text=True,capture_output=True,timeout=28)
    if result.returncode!=expected:
        print('Preparation status',result.returncode,result.stdout[-280:],result.stderr[-500:])
        raise AssertionError('unexpected preparation result')
run(True,2)
assert not home.exists()
home.mkdir(parents=True)
disabled='plugins: {enabled: [liquidaity], disabled: [liquidaity]}\n'
config.write_text(disabled)
run(True,2)
assert not target.exists() and config.read_text()==disabled
normal='plugins: {enabled: [liquidaity]}\nmodel: {default: example, provider: fixture}\n'
config.write_text(normal)
run(False,2)
assert not target.exists() and config.read_text()==normal
target.mkdir(parents=True)
(target/'marker').write_text('retain')
run(True,2)
assert (target/'marker').read_text()=='retain' and config.read_text()==normal
target.rename(home/'plugins/unrelated')
run(True,2)
assert (home/'plugins/unrelated/marker').read_text()=='retain' and config.read_text()==normal
(home/'plugins/unrelated').rename(home/'kept-test-plugin')
run(True)
assert target.is_symlink() and target.resolve()==Path('/opt/hermes/plugins/liquidaity')
data=YAML(typ='safe').load(config.read_text())
assert data['plugins']['isolation']=='host' and data['plugins']['enabled']==['liquidaity']
assert data['model']=={'default':'example','provider':'fixture'}
stored=(config.read_bytes(),config.stat().st_mtime_ns,target.lstat().st_mtime_ns)
run(False)
run(True)
assert stored==(config.read_bytes(),config.stat().st_mtime_ns,target.lstat().st_mtime_ns)
assert not Path('/opt/data/config.yaml').exists()
print('Verified missing profile and disabled selection refusals, existing plugin preservation, exact config, idempotent read and prepare')
"""]),
        ('hermes-ui', '/opt/hermes/.venv/bin/python', ['-c',
         "from pathlib import Path; assert Path('/opt/liquidaity/client/dist/index.html').is_file(); assert Path('/opt/hermes/plugins/liquidaity/plugin.yaml').is_file(); assert not Path('/opt/data/state.db').exists(); print('UI and plugin artifacts present; no profile state baked in')"]),
        ('knowgraph', 'python', ['-c', "import sys;sys.path.insert(0,'/opt/liquidaity/services/knowgraph');import graphiti_core,fastapi,pypdf,document_store;assert document_store.passage_spans('original text')==[(0,13)];print('KnowGraph document store imports; no vector/provider/database call')"]),
        ('worldview', 'node', ['-e',
         "const fs=require('node:fs'); if(fs.existsSync('.gev-logs')||fs.existsSync('.env'))throw Error('private WorldView input packaged')"]),
        ('worldview', 'node', ['--input-type=module', '-e',
         "import assert from 'node:assert/strict';import {createWorldViewServer} from '/opt/liquidaity/deploy/oci/worldview-server.mjs';const server=createWorldViewServer();await new Promise(r=>server.listen(0,'127.0.0.1',r));try{const base='http://127.0.0.1:'+server.address().port;const body=await(await fetch(base+'/health')).json();assert.equal(body.ok,true);assert.equal(body.providers.length,19);assert.equal((await fetch(base+'/src/app/mount.js')).status,404);assert.equal((await fetch(base+'/.env')).status,404);console.log('Node24 WorldView HTTP registration and source denial pass; upstream providers not called')}finally{server.closeAllConnections();await new Promise(r=>server.close(r))}"]),
    ]
    failures = 0
    for image, executable, command in checks:
        if image not in selected:
            continue
        print('CHECK ' + image, flush=True)
        result = subprocess.run(['docker', 'run', '--pull=never', '--rm', '--network', 'none', '--read-only',
                                 '--tmpfs', '/tmp', '--tmpfs', '/opt/data:uid=10000,gid=10000,mode=0700', '--entrypoint', executable,
                                 f'local/{image}:{args.tag}', *command], check=False)
        if result.returncode:
            failures += 1
    if 'proxy-test' in selected:
        proxy = subprocess.run(['docker', 'run', '--pull=never', '--rm', '--network', 'none', '--read-only',
                                '--tmpfs', '/tmp', '--tmpfs', '/root/.config', '--tmpfs', '/root/.local',
                                f'local/proxy-test:{args.tag}'], check=False)
        failures += int(proxy.returncode != 0)
    print('NOT RUN model calls, authenticated saved-Card execution, graph persistence, host deployment')
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
