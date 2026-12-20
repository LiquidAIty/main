"""Exercise the startup decisions without interrupting an owner's live tunnel."""
# Entity: Application Startup
# Relationship: Checks service reuse, configuration isolation, stale process handling and tunnel recovery order.
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import shared_connection as boot
import shared_host as host

REMOTE={'tunnel':True,'resource':'https://owner.ngrok-free.dev/mcp','issuer':'https://identity.example'}
LOCAL={'tunnel':False,'resource':'','issuer':''}
TUNNEL={'tunnels':[{'public_url':'https://owner.ngrok-free.dev','config':{'addr':'http://127.0.0.1:8765'}}]}


@pytest.fixture
def services(tmp_path,monkeypatch):
    for key,file in [('SETUP','gateway.json'),('WAKE','wake'),('SNAPSHOT','status.json')]:
        monkeypatch.setattr(boot,key,tmp_path/file)
    monkeypatch.setattr(boot,'STATE',tmp_path)
    monkeypatch.setattr(host,'STATE',tmp_path)
    monkeypatch.setattr(boot,'settings',lambda:REMOTE)
    monkeypatch.setattr(boot,'installation',lambda:tmp_path)
    boot.store(tmp_path/'repositories.json',[{'enabled':True}])
    fixture=SimpleNamespace(backend=False,host=False,provider=False,tunnel=False,starts=[],stale=False,busy=False)
    def probe(port,path,*args,**kwargs):
        if port==4000 and fixture.backend:return 200,{'status':'ok'},{}
        if port==8765 and fixture.host:return 200,dict(startupId='static',processId=10,catalogReady=True,
            toolCount=8,uniqueToolCount=8,sourceCurrent=not fixture.stale,currentSourceSha256='sha'),{}
        if port==5292 and fixture.provider:return 403,{},{}
        if port==4040 and fixture.tunnel:return 200,TUNNEL,{}
        return 0,{},{}
    def launch(name):
        fixture.starts.append(name)
        setattr(fixture,name,True)
        return SimpleNamespace(poll=lambda:0)
    monkeypatch.setattr(boot,'request',probe)
    monkeypatch.setattr(boot,'public_probe',lambda c:'ready')
    monkeypatch.setattr(boot,'owned_process',lambda d:True)
    monkeypatch.setattr(boot,'loopback_process',lambda *a:True)
    monkeypatch.setattr(boot,'launch_host',lambda:launch('host'))
    monkeypatch.setattr(boot,'verify_oauth',lambda c:True)
    monkeypatch.setattr(boot,'provider_check',lambda *a:{'provider':'ready','connectedCoders':2})
    monkeypatch.setattr(boot,'spawn',lambda args,*a:launch('provider' if args[-1]=='serve' else 'tunnel'))
    monkeypatch.setattr(boot.psutil,'process_iter',lambda *a:[])
    monkeypatch.setattr(boot.shutil,'which',lambda name:name)
    return fixture


@pytest.mark.parametrize('liquid_first',[True,False])
def test_first_second_and_independent_shutdown(services,liquid_first):
    c=boot.Controller()
    services.backend=liquid_first
    c.tick()
    assert services.starts==['host','provider']
    c.tick()
    services.backend=True
    assert c.tick()['chatgpt']=='ready'
    services.backend=False
    assert c.tick()['provider']=='ready'
    services.backend=True
    assert c.tick()['host']=='ready'
    assert services.starts==['host','provider','tunnel']


def test_healthy_services_reused_and_tunnel_recovered(services):
    services.host=services.provider=services.tunnel=True
    c=boot.Controller()
    assert c.tick()['host']=='ready'
    assert not services.starts
    services.tunnel=False
    assert c.tick()['tunnel']=='starting'
    assert c.tick()['tunnel']=='ready'
    assert services.starts==['tunnel']


def test_unrelated_port_occupant_never_replaced(services,monkeypatch):
    services.host=services.provider=True
    monkeypatch.setattr(boot,'owned_process',lambda _:None)
    assert boot.Controller().tick()['host']=='unverified'
    assert not services.starts


def test_no_tunnel_for_local_only_or_failed_auth(services,monkeypatch):
    services.host=True
    monkeypatch.setattr(boot,'settings',lambda:LOCAL)
    monkeypatch.setattr(boot,'installation',lambda:None)
    c=boot.Controller()
    assert c.tick()['chatgpt']=='local only'
    assert c.tick()['provider']=='not configured'
    monkeypatch.setattr(boot,'settings',lambda:REMOTE)
    monkeypatch.setattr(boot,'verify_oauth',lambda _:False)
    assert c.tick()['host']=='configuration mismatch'
    assert not services.starts


def test_stale_requires_stable_source_and_defers_active_work(services,monkeypatch):
    services.host=services.provider=services.tunnel=services.stale=True
    reload=Mock(side_effect=['busy','starting:22'])
    monkeypatch.setattr(boot,'reload_idle',reload)
    c=boot.Controller()
    assert c.tick()['host']=='stale'
    assert c.tick()['host']=='stale · busy'
    assert c.tick()['host']=='reloading'
    services.stale=False
    assert c.tick()['host']=='ready'
    assert reload.call_count==2 and not services.starts


def test_managed_busy_instance_is_never_terminated(services,monkeypatch):
    proc=Mock()
    monkeypatch.setattr(host,'owned_process',lambda info:proc)
    monkeypatch.setattr(host,'verify_oauth',lambda config:True)
    monkeypatch.setattr(host.time,'sleep',lambda n:None)
    info={'startupId':'same','sourceCurrent':False,'currentSourceSha256':'updated','activeRequests':1}
    monkeypatch.setattr(host,'request',lambda *args:(200,info,{}))
    assert host.reload_idle(info,REMOTE)=='busy'
    proc.terminate.assert_not_called()


@pytest.mark.parametrize('target',['http://127.0.0.1:5288','http://localhost:5292','http://elsewhere:8765','http://127.0.0.1:8765/admin'])
def test_wrong_forward_is_rejected(target):
    tunnels={'tunnels':[{'public_url':'https://owner.ngrok-free.dev','config':{'addr':target}}]}
    assert boot.endpoint_state(tunnels,REMOTE['resource'])=='wrong target'


def test_duplicate_target_is_not_a_single_tunnel():
    assert boot.endpoint_state({'tunnels':TUNNEL['tunnels']*2},REMOTE['resource'])=='wrong target'


def test_bootstrap_serialization(services,monkeypatch):
    start=Mock()
    monkeypatch.setattr(boot,'spawn',start)
    with host.single('monitor.lock') as owner:
        assert owner
        boot.start()
        start.assert_not_called()
    boot.start()
    start.assert_called_once()


def test_backoff_is_bounded(services,monkeypatch):
    cold=Mock(side_effect=OSError)
    c=boot.Controller()
    clock=[1.]
    monkeypatch.setattr(boot.time,'monotonic',lambda:clock[0])
    for expected in (3,8,20,45,90,180,180):
        assert c.attempt('host',cold)=='start failed'
        clock[0]+=expected-1
        assert c.attempt('host',cold)=='retry pending'
        clock[0]+=1


def test_managed_replacement_has_time_to_bind_before_a_second_start(services):
    c=boot.Controller()
    c.replacing=SimpleNamespace(is_running=lambda:True)
    assert c.host(REMOTE)['host']=='starting'
    assert not services.starts
    services.host=True
    assert c.host(REMOTE)['host']=='ready'
    assert c.replacing is None


def test_closing_the_workspace_keeps_the_live_provider_and_tunnel(services, monkeypatch):
    services.backend=services.host=services.provider=services.tunnel=True
    probe=boot.request
    c=boot.Controller()
    def open_workspace(port,*a,**kw):
        if port==5288:
            return 200,{'product':'CodeForest'},{}
        return probe(port,*a,**kw)
    monkeypatch.setattr(boot,'request',open_workspace)
    assert c.tick()['workspace']=='ready'
    monkeypatch.setattr(boot,'request',probe)
    status=c.tick()
    assert status['workspace']=='closed'
    assert status['tunnel']==status['provider']==status['host']=='ready'
    assert services.starts==[]


def test_slow_refusal_and_unresponsive_listener_are_distinct(monkeypatch):
    monkeypatch.setattr(boot.psutil, 'net_connections', lambda **kw: [])
    assert boot.absent(5292, -1)
    monkeypatch.setattr(boot.psutil, 'net_connections', lambda **kw: [
        SimpleNamespace(status='LISTEN', laddr=SimpleNamespace(port=5292))])
    assert not boot.absent(5292, -1)
    assert not boot.absent(5292, 403)
    monkeypatch.setattr(boot.psutil, 'net_connections', Mock(side_effect=OSError()))
    assert not boot.absent(5292, -1)


def test_managed_drain_checks_in_flight_requests_instead_of_idle_http_connections(services,monkeypatch):
    proc=Mock()
    proc.net_connections.return_value=[SimpleNamespace(status='ESTABLISHED',laddr=SimpleNamespace(port=8765))]
    monkeypatch.setattr(host,'owned_process',lambda info:proc)
    monkeypatch.setattr(host,'verify_oauth',lambda config:True)
    monkeypatch.setattr(host.time,'sleep',lambda n:None)
    state={'startupId':'verified','sourceCurrent':False,'currentSourceSha256':'b','managedReload':True,'activeRequests':0}
    monkeypatch.setattr(host,'request',lambda *args:(200,state,{}))
    assert host.reload_idle(state,REMOTE)=='changed'
    assert (host.STATE/'reload-verified').exists()
    proc.terminate.assert_not_called()
    state['activeRequests']=1
    assert host.reload_idle(state,REMOTE)=='busy'
