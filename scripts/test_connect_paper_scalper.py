"""Offline checks for the private paper-account helper. All keys and account IDs are fixtures."""
# Entity: Trading
# Relationship: Checks read-only paper credential verification and atomic, locally scoped dotenv updates with synthetic identities.

import codecs
import importlib.util
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import sys
import warnings

import pytest


SCRIPTS=Path(__file__).resolve().parent
sys.path.insert(0,str(SCRIPTS.parent/'apps/python-models'))
spec=importlib.util.spec_from_file_location('connect_scalper',SCRIPTS/'connect-paper-scalper.py')
helper=importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

CORE_ID='00000000-0000-4000-8000-000000001111'
SCALP_ID='00000000-0000-4000-8000-000000002222'
CORE=('fixture-core-key','fixture-core-secret')
SCALP=('fixture-scalp-key','fixture-scalp-secret')


@pytest.fixture
def local(tmp_path,monkeypatch):
    from alpaca.trading import client
    from app.python_models import provider_config

    monkeypatch.setattr(helper,'ROOT',tmp_path)
    monkeypatch.setattr(helper.sys,'stdin',SimpleNamespace(isatty=lambda:True))
    monkeypatch.delenv('LIQUIDAITY_ENV_FILE',raising=False)
    for name in helper.KEYS:
        monkeypatch.delenv(name,raising=False)
        monkeypatch.delenv(name+'_FILE',raising=False)
    path=tmp_path/'apps/backend/.env'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'# fixture\r\nOTHER="initial value"\r\n')
    checks=[]
    def git(args,**options):
        assert args==['git','check-ignore','-q','--','apps/backend/.env'] and options['cwd']==tmp_path
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(helper.subprocess,'run',git)
    monkeypatch.setattr(provider_config,'resolve_alpaca_credentials',lambda:provider_config.AlpacaCredentials(*CORE))
    monkeypatch.setattr(provider_config,'resolve_scalp_paper_credentials',lambda:provider_config.AlpacaCredentials(*SCALP))
    credentials=iter(SCALP)
    monkeypatch.setattr(helper,'getpass',lambda _:next(credentials))
    accounts={CORE:CORE_ID,SCALP:SCALP_ID}
    class PaperClient:
        def __init__(self,key,secret,*,paper,url_override):
            assert paper is True and url_override=='https://paper-api.alpaca.markets'
            self.pair=(key,secret)
        def get_account(self):
            checks.append(self.pair)
            identity=accounts[self.pair]
            if isinstance(identity,Exception):
                raise identity
            return SimpleNamespace(id=identity)
    monkeypatch.setattr(client,'TradingClient',PaperClient)
    return path,accounts,checks


def test_private_setup_changes_only_real_dotenv_bindings(local,capsys):
    path,_,reads=local
    original=(codecs.BOM_UTF8+b'# private file\r\nOTHER="a\r\nALPACA_SCALP_API_KEY_ID=literal\r\nb"\r\n'
              b"export 'ALPACA_SCALP_API_KEY_ID' = 'old'  # key comment\r\n"
              b"ALPACA_SCALP_API_SECRET_KEY='prior'\r\nALPACA_SCALP_API_SECRET_KEY=old-secret")
    path.write_bytes(original)
    assert helper.main([])==0
    assert path.read_bytes()==original.replace(b"'old'  # key",b"'fixture-scalp-key'  # key").replace(
        b"'prior'",b"'fixture-scalp-secret'").replace(b'=old-secret',b"='fixture-scalp-secret'")
    assert reads==[CORE,SCALP]
    output=capsys.readouterr().out
    assert '1111' in output and '2222' in output
    assert all(value not in output for value in (*CORE,*SCALP,CORE_ID,SCALP_ID))


def test_check_handles_noninteractive_terminal_without_any_write(local,monkeypatch):
    path,_,reads=local
    original=path.read_bytes()
    monkeypatch.setattr(helper.sys,'stdin',SimpleNamespace(isatty=lambda:False))
    monkeypatch.setattr(helper,'getpass',lambda _:pytest.fail('Unexpected credential prompt'))
    monkeypatch.setattr(helper,'_save',lambda *_:pytest.fail('Unexpected write'))
    assert helper.main(['--check'])==0 and reads==[CORE,SCALP]
    assert path.read_bytes()==original


@pytest.mark.parametrize('failure',[CORE_ID,RuntimeError('fixture-scalp-secret')])
def test_same_account_or_rejected_keys_never_change_settings(local,capsys,failure):
    path,accounts,reads=local
    original=path.read_bytes()
    accounts[SCALP]=failure
    with pytest.raises(helper.SetupError) as exc:
        helper.main([])
    assert reads==[CORE,SCALP] and path.read_bytes()==original
    captured=capsys.readouterr()
    assert all(v not in str(exc.value)+captured.out+captured.err for v in (*CORE,*SCALP))


def test_concurrent_edit_and_failed_rename_preserve_prior_contents(local,monkeypatch):
    path,_,_=local
    original=path.read_bytes()
    changed=original+b'OTHER_AGENT=legitimate\r\n'
    path.write_bytes(changed)
    with pytest.raises(helper.SetupError,match='changed during verification'):
        helper._save(path,original,SCALP)
    assert path.read_bytes()==changed
    def unavailable(*_):
        raise PermissionError('fixture resource busy')
    monkeypatch.setattr(helper.os,'replace',unavailable)
    with pytest.raises(PermissionError):
        helper._save(path,changed,SCALP)
    assert path.read_bytes()==changed and list(path.parent.iterdir())==[path]


@pytest.mark.parametrize('override',['','_FILE'])
def test_append_preserves_unrelated_text_and_detects_process_override(local,monkeypatch,override):
    path,_,reads=local
    assert helper._updated(b'UNCHANGED = x',SCALP).startswith(b'UNCHANGED = x')
    monkeypatch.setenv(helper.KEYS[0]+override,'fixture-override')
    before=path.read_bytes()
    with pytest.raises(helper.SetupError,match='overrides'):
        helper.main([])
    assert not reads and path.read_bytes()==before


def test_arguments_never_echo_a_supplied_secret(local):
    with pytest.raises(helper.SetupError) as exc:
        helper.main(['--key',SCALP[1]])
    assert SCALP[1] not in str(exc.value)


def test_bom_on_first_credential_survives_the_runtime_dotenv_reader():
    from dotenv import dotenv_values
    result=helper._updated(codecs.BOM_UTF8+b'ALPACA_SCALP_API_KEY_ID=prior\r\nOTHER=untouched',SCALP)
    values=dotenv_values(stream=StringIO(result.decode('utf-8')))
    assert result.startswith(codecs.BOM_UTF8) and values['OTHER']=='untouched'
    assert tuple(values[key] for key in helper.KEYS)==SCALP


def test_terminal_that_cannot_hide_input_stops_before_verification(local,monkeypatch):
    path,_,reads=local
    original=path.read_bytes()
    def echo_warning(_):
        warnings.warn('Echo could not be disabled',helper.GetPassWarning)
    monkeypatch.setattr(helper,'getpass',echo_warning)
    with pytest.raises(helper.GetPassWarning):
        helper.main([])
    assert not reads and path.read_bytes()==original
