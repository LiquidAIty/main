"""Workstation helpers for one authenticated MCP process. Never claim a port by number alone."""
# Entity: Application Startup
# Relationship: Validates the exact MCP interpreter, checkout, current content hash and idle state before replacing a stale host.
# Entity: MCP Host
# Relationship: Starts shared services without opening a Windows console and validates the authenticated Streamable HTTP resource and challenge.

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit
from contextlib import contextmanager

import psutil
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'apps/python-models'
HOST = APP / 'app/mcp_host.py'
PYTHON = APP / ('.venv/Scripts/python.exe' if os.name == 'nt' else '.venv/bin/python')
STATE = Path(os.environ.get('CODEFOREST_CONNECTION_DIR') or
             Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local/share')/'CodeForest/connections')


@contextmanager
def single(name):
    STATE.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (STATE/name).open('a+b') as stream:
        if not stream.tell():
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def spawn(argv,cwd=ROOT,extra=None):
    options = {'start_new_session':True}
    if os.name=='nt':
        startup=subprocess.STARTUPINFO()
        startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow=subprocess.SW_HIDE
        options={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW,
                 'startupinfo':startup}
    return subprocess.Popen([str(arg) for arg in argv],cwd=str(cwd),env={**os.environ,**(extra or {})},
                            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                            close_fds=True,**options)


def request(port,path,method='GET',payload=None,token=None,timeout=3):
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=timeout)
    try:
        headers={'Connection':'close'}
        if token:
            headers['Authorization']='Bearer '+token
        if payload is not None:
            headers['Content-Type']='application/json'
        conn.request(method,path,json.dumps(payload).encode() if payload is not None else None,headers)
        response=conn.getresponse()
        data=response.read(524289)
        if len(data)>524288:
            return -1,{},{}
        parsed=json.loads(data) if data else {}
        return response.status,parsed if isinstance(parsed,dict) else {},response.headers
    except ConnectionRefusedError:
        return 0,{},{}
    except (ValueError, OSError, http.client.HTTPException):
        return -1,{},{}
    finally:
        conn.close()


def settings():
    env=dotenv_values(ROOT/'apps/backend/.env',interpolate=False)
    def value(key):
        return (os.environ.get(key,env.get(key)) or '').strip()
    oauth=value('MCP_OAUTH_ENFORCED').lower() in ('true','1','yes','on')
    resource=value('MCP_PUBLIC_RESOURCE_URL').rstrip('/')
    if not oauth and not resource:
        return {'resource':'','issuer':'','tunnel':False}
    address=urlsplit(resource)
    issuer=value('MCP_AUTH0_ISSUER_URL').rstrip('/')
    if not (oauth and issuer.startswith('https://') and address.scheme=='https' and address.hostname
            and not address.username and not address.password and address.path=='/mcp'
            and not address.query and not address.fragment and resource==value('MCP_AUTH0_AUDIENCE').rstrip('/')
            and value('MCP_AUTH0_CLIENT_ID')):
        raise ValueError('invalid_authenticated_connection_configuration')
    use_tunnel=value('MCP_NGROK_ENABLED').lower()
    enabled=use_tunnel in ('1','true','yes','on') if use_tunnel else address.hostname.endswith(('.ngrok-free.dev','.ngrok-free.app','.ngrok.dev','.ngrok.app','.ngrok.io'))
    return {'resource':resource,'issuer':issuer,'tunnel':enabled}


def verify_oauth(config):
    if not config['resource']:
        return request(8765,'/mcp','HEAD')[0]==403
    code,meta,_=request(8765,'/.well-known/oauth-protected-resource/mcp')
    challenge,_,headers=request(8765,'/mcp','HEAD')
    return (code==200 and meta.get('resource')==config['resource']
            and config['issuer'] in [v.rstrip('/') for v in meta.get('authorization_servers',[])]
            and challenge==401 and 'resource_metadata=' in headers.get('WWW-Authenticate',''))


def owned_process(health):
    try:
        pid=health.get('processId')
        if type(pid) is not int or not health.get('startupId') or not health.get('sourceSha256'):
            return None
        target=psutil.Process(pid)
        if target.username()!=psutil.Process().username() or Path(target.cwd()).resolve()!=ROOT:
            return None
        paths=[Path(target.exe()).resolve()]
        if os.name=='nt' and target.parent():
            paths.append(Path(target.parent().exe()).resolve())
        if PYTHON.resolve() not in paths:
            return None
        args=target.cmdline()
        if len(args)<2 or (ROOT/args[-1]).resolve()!=HOST:
            return None
        if not any(c.status=='LISTEN' and c.laddr.ip=='127.0.0.1' and c.laddr.port==8765
                   for c in target.net_connections(kind='tcp')):
            return None
        return target
    except (psutil.Error,OSError,ValueError):
        return None


def launch_host():
    if not PYTHON.is_file() or not HOST.is_file():
        raise RuntimeError('missing_mcp_installation')
    for file in (HOST,*HOST.parent.glob('mcp_*.py')):
        compile(file.read_bytes(),str(file),'exec')
    backend=request(4000,'/api/health',timeout=1)[1].get('status')=='ok'
    return spawn([PYTHON,'-B',HOST],extra={'MCP_TRANSPORT':'streamable-http','MCP_HTTP_PORT':'8765',
        'MCP_LOCAL_SUPERVISOR':str(STATE),'MCP_CONNECTION_ONLY':'0' if backend else '1'})


def reload_idle(info,config):
    proc=owned_process(info)
    if proc is None or not verify_oauth(config):
        return 'unverified'
    for _ in range(3):
        time.sleep(1)
        code,current,_=request(8765,'/health')
        if (code!=200 or current.get('startupId')!=info['startupId'] or current.get('sourceCurrent') is not False
                or current.get('currentSourceSha256')!=info.get('currentSourceSha256')):
            return 'changed'
        if current.get('activeRequests') or current.get('draining'):
            return 'busy'
        # A managed host checks its counter again on the event loop before draining.
        # Persistent ngrok sockets alone do not mean a request is being processed.
        managed = current.get('managedReload') is True and current.get('activeRequests') == 0
        if not managed and any(c.status=='ESTABLISHED' and c.laddr.port==8765 for c in proc.net_connections(kind='tcp')):
            return 'busy'
    if not proc.is_running() or owned_process(current)!=proc:
        return 'changed'
    if managed:
        (STATE/('reload-'+current['startupId'])).touch()
    else:
        # The pre-supervisor host has no drain channel. Only migrate the verified idle checkout above.
        if any(c.status=='ESTABLISHED' and c.laddr.port==8765 for c in proc.net_connections(kind='tcp')):
            return 'busy'
        proc.terminate()
    try:
        proc.wait(15)
    except psutil.TimeoutExpired:
        return 'draining'
    if request(8765,'/health')[0]!=0:
        return 'changed'
    return 'starting:'+str(launch_host().pid)
