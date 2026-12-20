"""Start and supervise only the services shared by the two desktop entry points."""
# Entity: Application Startup
# Relationship: Serializes check-and-start decisions for the host, optional provider and registered tunnel across launchers.
# Entity: MCP Host
# Relationship: Records verified local and HTTPS health without persisting credentials, tool results or conversation data.
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
import http.client
import psutil

from shared_host import (ROOT, STATE, PYTHON, request, single, spawn, settings, owned_process,
                         launch_host, reload_idle, verify_oauth)

SCRIPT = Path(__file__).resolve()
SNAPSHOT = STATE/'status.json'
SETUP = STATE/'gateway.json'
WAKE = STATE/'wake'
BACKOFF = (3, 8, 20, 45, 90, 180)


def read(path, fallback):
    try:
        return json.loads(path.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return fallback


def store(path, value):
    draft=path.with_suffix('.'+str(os.getpid())+'.tmp')
    draft.write_text(json.dumps(value,separators=(',',':')),encoding='utf8')
    os.replace(draft,path)


def endpoint_state(payload,resource):
    matches=[]
    for tunnel in payload.get('tunnels',[]):
        if not isinstance(tunnel,dict) or tunnel.get('public_url','').rstrip('/')!=resource.removesuffix('/mcp'):
            continue
        addr=urlsplit(tunnel.get('config',{}).get('addr',''))
        matches.append(addr.scheme=='http' and addr.hostname in {'127.0.0.1','localhost'}
                       and addr.port==8765 and addr.path in {'','/'} and not addr.query
                       and not addr.fragment and addr.username is None)
    if matches==[True]:
        return 'ready'
    return 'wrong target' if matches else 'other tunnel'


def public_probe(config):
    addr=urlsplit(config['resource'])
    conn=http.client.HTTPSConnection(addr.hostname,addr.port or 443,timeout=6)
    try:
        conn.request('GET','/.well-known/oauth-protected-resource/mcp',headers={'ngrok-skip-browser-warning':'true'})
        reply=conn.getresponse()
        metadata=json.loads(reply.read(16384))
        if reply.status!=200 or metadata.get('resource')!=config['resource'] or config['issuer'] not in [
                x.rstrip('/') for x in metadata.get('authorization_servers',[])]:
            return 'resource mismatch'
        conn.request('HEAD','/mcp')
        auth=conn.getresponse()
        return 'ready' if auth.status==401 and 'resource_metadata=' in auth.getheader('WWW-Authenticate','') else 'challenge failed'
    except (OSError,ValueError,http.client.HTTPException):
        return 'unreachable'
    finally:
        conn.close()


def absent(port, code):
    if code == 0:
        return True
    if code != -1:
        return False
    # A Windows loopback refusal can outlast a short HTTP deadline. A hung listener
    # remains occupied, and a permission error cannot prove the port is free.
    try:
        return not any(c.status == "LISTEN" and c.laddr.port == port
                       for c in psutil.net_connections(kind="tcp"))
    except (OSError, psutil.Error):
        return False


def loopback_process(port,expected):
    try:
        matches={c.pid for c in psutil.net_connections(kind='tcp') if c.status=='LISTEN'
                 and c.laddr.port==port and c.laddr.ip=='127.0.0.1' and c.pid}
        if len(matches)!=1:
            return None
        proc=psutil.Process(matches.pop())
        if proc.name().lower().removesuffix('.exe')!=expected or proc.username()!=psutil.Process().username():
            return None
        return proc
    except (OSError,psutil.Error):
        return None


def installation():
    root=Path(os.environ.get('CODEFOREST_HOME') or STATE.parent/'source')
    ui=(root/'upstream/codebase-memory-mcp/graph-ui').resolve()
    return ui if (ui/'creator/provider.mjs').is_file() else None


def provider_check(ui,rows):
    """Authenticate against the installed process, never an arbitrary receiver on this port."""
    proc=loopback_process(5292,'node')
    if not proc or Path(proc.cwd()).resolve()!=ui or not any(
            (ui/part).resolve()==ui/'creator/provider.mjs' for part in proc.cmdline()[1:] if part.endswith('provider.mjs')):
        return {'provider':'unverified','connectedCoders':0}
    expected=read(ui/'creator/codeforest_v1.json',{})
    available=connected=0
    capabilities=set()
    for row in rows:
        try:
            rid=row['repositoryId']
            from uuid import UUID
            if str(UUID(rid))!=rid:
                continue
            token=(STATE/(rid+'.token')).read_text(encoding='utf8').strip()
            def rpc(method,params):
                status,body,_=request(5292,'/mcp','POST',{'jsonrpc':'2.0','id':1,'method':method,'params':params},token,2)
                return body.get('result',{}) if status==200 else {}
            meta=rpc('initialize',{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'startup','version':'1'}})
            identity=meta.get('serverInfo',{})
            if (identity.get('name')!='codeforest' or not identity.get('version','').startswith('1.')
                    or meta.get('_meta',{}).get('repositoryId')!=rid):
                continue
            request(5292,'/mcp','POST',{'jsonrpc':'2.0','method':'notifications/initialized'},token,2)
            names={t['name'] for t in rpc('tools/list',{}).get('tools',[])
                   if t.get('name') in expected and t.get('inputSchema')==expected[t['name']]['inputSchema']}
            if 'repository_status' not in names:
                continue
            available+=1
            capabilities.update(names)
            if 'connected_coder' in names:
                data=rpc('tools/call',{'name':'connected_coder','arguments':{'repositoryId':rid}}).get('structuredContent',{})
                if data.get('repositoryId')==rid and data.get('state')=='ready' and data.get('threadId'):
                    connected+=1
        except (OSError,ValueError,KeyError,TypeError):
            continue
    return {'provider':'ready' if available==len(rows) else 'partial' if available else 'unavailable',
            'connectedCoders':connected,'availableRepositories':available,'providerTools':len(capabilities)}


class Controller:
    def __init__(self):
        self.retries={}
        self.children={}
        self.last_hash=None
        self.last_probe=0
        self.public='unchecked'
        self.replacing=None

    def attempt(self,name,start):
        when,attempt=self.retries.get(name,(0,0))
        now=time.monotonic()
        if now<when:
            return 'retry pending'
        child=self.children.get(name)
        if child and child.poll() is None:
            return 'starting'
        self.retries[name]=(now+BACKOFF[min(attempt,len(BACKOFF)-1)],attempt+1)
        try:
            self.children[name]=start()
            return 'starting'
        except (OSError,RuntimeError,SyntaxError):
            return 'start failed'

    def host(self,config):
        code,data,_=request(8765,'/health',timeout=5)
        if absent(8765, code):
            # A managed replacement can spend many seconds importing before binding.
            # Hold the actual replacement PID so another tick cannot start a rival.
            if self.replacing and self.replacing.is_running():
                return {'host':'starting'}
            return {'host':self.attempt('host',launch_host)}
        if code!=200 or not owned_process(data):
            return {'host':'unverified'}
        auth=verify_oauth(config)
        result={'host':'initializing','oauth':auth,'sourceCurrent':data.get('sourceCurrent'),
                'revision':data.get('sourceRevision','')[:12],'processId':data.get('processId'),
                'lastExternalRequest':data.get('lastExternalRequest'),'shared':data.get('sharedProviderVersion')==1}
        if not auth:
            result['host']='configuration mismatch'
        elif data.get('sourceCurrent') is False:
            result['host']='stale'
            fingerprint=data.get('currentSourceSha256')
            if fingerprint and self.last_hash==fingerprint:
                outcome=reload_idle(data,config)
                if outcome.startswith('starting:'):
                    try:
                        self.replacing=psutil.Process(int(outcome.split(':')[1]))
                    except psutil.NoSuchProcess:
                        self.replacing=None
                    result['host']='reloading'
                else:
                    result['host']='stale · '+outcome
            self.last_hash=fingerprint
        elif data.get('sourceCurrent') is not True:
            result['host']='revision unknown'
        elif data.get('catalogState')=='failed':
            result['host']='catalog failed'
        elif data.get('catalogReady') and data.get('toolCount',0)>0 and data.get('uniqueToolCount')==data['toolCount']:
            ok,ready,_=request(8765,'/health/ready',timeout=5)
            if ok==200 and ready.get('startupId')==data.get('startupId') and ready.get('sourceCurrent') is True:
                result['host']='ready'
                self.retries.pop('host',None)
                self.replacing=None
                self.last_hash=None
        return result

    def tunnel(self,config,host,force=False):
        if not config['tunnel']:
            return {'tunnel':'disabled','chatgpt':'local only' if not config['resource'] else 'externally managed'}
        code,data,_=request(4040,'/api/tunnels')
        if absent(4040, code):
            self.last_probe=0
            if host.get('host')!='ready' or not host.get('oauth'):
                return {'tunnel':'waiting for host','chatgpt':'offline'}
            # An already running agent could be starting or have inspection disabled.
            if any(p.info['name'] in ('ngrok','ngrok.exe') for p in psutil.process_iter(['name'])):
                return {'tunnel':'agent not ready','chatgpt':'unknown'}
            binary=shutil.which('ngrok')
            if not binary:
                return {'tunnel':'ngrok unavailable','chatgpt':'offline'}
            return {'tunnel':self.attempt('tunnel',lambda:spawn([binary,'http','http://127.0.0.1:8765',
                     '--url',config['resource'].removesuffix('/mcp'),'--inspect=false'])),'chatgpt':'offline'}
        if code!=200 or not loopback_process(4040,'ngrok'):
            return {'tunnel':'unverified','chatgpt':'unknown'}
        state=endpoint_state(data,config['resource'])
        if state!='ready' or host.get('host')!='ready':
            self.last_probe=0
            return {'tunnel':state,'chatgpt':'not ready'}
        self.retries.pop('tunnel',None)
        if force or time.monotonic()-self.last_probe>=90:
            self.public=public_probe(config)
            self.last_probe=time.monotonic()
        return {'tunnel':state,'chatgpt':self.public}

    def provider(self):
        ui=installation()
        rows=[b for b in read(STATE/'repositories.json',[]) if b.get('enabled') is True]
        if not ui or not rows:
            return {'provider':'not configured','connectedCoders':0}
        workspace=request(5288,'/api/deepgraph/health',timeout=2)
        graph='ready' if workspace[0]==200 and workspace[1].get('product')=='CodeForest' else 'closed' if workspace[0]==0 else 'unverified'
        if absent(5292, request(5292,'/mcp','HEAD',timeout=3)[0]):
            node=shutil.which('node')
            state=self.attempt('provider',lambda:spawn([node,'creator/provider.mjs','serve'],ui)) if node else 'node unavailable'
            return {'provider':state,'workspace':graph,'connectedCoders':0}
        details=provider_check(ui,rows)
        if details.get('provider')=='ready':
            self.retries.pop('provider',None)
        return {'workspace':graph,**details}

    def tick(self,force=False):
        config=settings()
        backend=request(4000,'/api/health',timeout=1)
        report={'liquidaity':'ready' if backend[0]==200 and backend[1].get('status')=='ok' else 'offline'}
        setup={'version':1,'root':str(ROOT),'enabled':bool(config['resource'])}
        if (config['resource'] or SETUP.exists()) and read(SETUP,{})!=setup:
            store(SETUP,setup)
        report.update(self.host(config))
        try:
            report.update(self.provider())
        except (OSError,ValueError,KeyError,TypeError,psutil.Error):
            report.update(provider='unavailable',connectedCoders=0)
        report.update(self.tunnel(config,report,force))
        return report


def supervise():
    with single('monitor.lock') as owner:
        if not owner:
            return
        controller=Controller()
        while True:
            force=WAKE.exists()
            WAKE.unlink(missing_ok=True)
            try:
                with single('ensure.lock') as locked:
                    if not locked:
                        time.sleep(2)
                        continue
                    report=controller.tick(force)
            except Exception as exc:
                report={'error':type(exc).__name__,'host':'check failed'}
            try:
                store(SNAPSHOT,dict(report,checkedAt=int(time.time()),supervisor=os.getpid()))
            except OSError:
                # A temporary file lock on the status display must not stop supervision.
                time.sleep(2)
                continue
            wait=20 if report.get('host')=='ready' and report.get('tunnel') in ('ready','disabled') else 4
            for _ in range(wait):
                if WAKE.exists():
                    break
                time.sleep(1)


def start():
    with single('bootstrap.lock') as locked:
        if not locked:
            return
        WAKE.touch()
        with single('monitor.lock') as available:
            if not available:
                return
        spawn([PYTHON,'-B',SCRIPT,'monitor'])


def main(command):
    if command=='monitor':
        supervise()
        return 0
    if command=='status':
        report=read(SNAPSHOT,{})
        if time.time()-report.get('checkedAt',0)>90:
            report['monitor']='no recent check'
        print(json.dumps(report,indent=2))
        return 0 if report.get('host')=='ready' and not report.get('monitor') else 1
    if command not in ('start','ensure'):
        raise SystemExit('Use start, ensure or status')
    now=int(time.time())
    start()
    if command=='start':
        return 0
    for _ in range(150):
        report=read(SNAPSHOT,{})
        if report.get('checkedAt',0)>=now and report.get('host')=='ready' and report.get('chatgpt') in ('ready','local only','externally managed'):
            print(json.dumps(report))
            return 0
        time.sleep(2)
    print(json.dumps(read(SNAPSHOT,{'host':'startup timed out'})))
    return 1

if __name__=='__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv)>1 else 'ensure'))
