r"""Local setup and read-only verification from the repository root

    .\apps\python-models\.venv\Scripts\python.exe .\scripts\connect-paper-scalper.py
    .\apps\python-models\.venv\Scripts\python.exe .\scripts\connect-paper-scalper.py --check

The first command prompts privately for the newly rotated paper key pair.
The second verifies the effective configuration without changing it.
"""
# Entity: Trading
# Relationship: Verifies two distinct Alpaca paper accounts before saving the short account's keys in the existing local configuration.

from getpass import GetPassWarning, getpass
from io import StringIO
from pathlib import Path
from uuid import UUID
import codecs
import os
import re
import stat
import subprocess
import sys
import tempfile
import warnings


ROOT = Path(__file__).resolve().parents[1]
KEYS = ('ALPACA_SCALP_API_KEY_ID', 'ALPACA_SCALP_API_SECRET_KEY')
PAPER_URL = 'https://paper-api.alpaca.markets'


class SetupError(Exception):
    """A diagnostic safe to print without credentials or provider response bodies."""


def _read_account(key, secret):
    from alpaca.trading.client import TradingClient
    try:
        account = TradingClient(key, secret, paper=True, url_override=PAPER_URL).get_account()
        return str(UUID(str(account.id)))
    except Exception:
        raise SetupError('The paper account read failed. Check the paper credentials and connectivity.') from None


def _updated(source, pair):
    from dotenv.parser import parse_stream

    bom = codecs.BOM_UTF8 if source.startswith(codecs.BOM_UTF8) else b''
    contents = source[len(bom):].decode('utf-8')
    newline = next(iter(re.findall(r'\r\n|\r|\n', contents)), os.linesep)
    replacements = dict(zip(KEYS, pair))
    missing = dict(replacements)
    pieces = []
    for binding in parse_stream(StringIO(contents, newline='')):
        original = binding.original.string
        if binding.key in replacements:
            key = binding.key
            # Keep the parser's original whitespace, export spelling, inline comment and line ending.
            name = re.escape(key)
            match = re.fullmatch(rf"(\s*(?:export[^\S\r\n]+)?(?:'{name}'|{name})[^\S\r\n]*)"
                                 r"(=[ \t]*)?(?:'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|[^\r\n]*?)?"
                                 r"((?:[ \t]+\#[^\r\n]*)?[ \t]*(?:\r\n|\n|\r)?)", original, re.S)
            if not match:
                raise SetupError('Cannot safely update the existing scalp credential assignment.')
            value = replacements[key].replace('\\', '\\\\').replace("'", "\\'")
            original = match[1] + (match[2] or '=') + "'" + value + "'" + match[3]
            if bom and not pieces and not any(c in match[1] for c in '\r\n'):
                # The runtime uses dotenv's UTF-8 reader, so isolate the BOM from a first-line credential.
                original = newline + original
            missing.pop(key, None)
        pieces.append(original)
    text = ''.join(pieces)
    if missing and text and not text.endswith(('\n','\r')):
        text += newline
    for key,value in missing.items():
        escaped = value.replace('\\', '\\\\').replace("'", "\\'")
        text += f"{key}='{escaped}'{newline}"
    return bom + text.encode('utf-8')


def _stage_permissions(source, target):
    if os.name != 'nt':
        target.chmod(stat.S_IMODE(source.stat().st_mode))
        return
    # Keep the source file's Windows access list on the empty stage before writing any private data.
    import ctypes
    from ctypes import wintypes
    security = ctypes.WinDLL('advapi32', use_last_error=True)
    size = wintypes.DWORD()
    security.GetFileSecurityW(str(source), 4, None, 0, ctypes.byref(size))
    if not size.value:
        raise OSError('Could not read local file permissions.')
    descriptor = ctypes.create_string_buffer(size.value)
    if not security.GetFileSecurityW(str(source), 4, descriptor, size.value, ctypes.byref(size)):
        raise OSError('Could not read local file permissions.')
    control, revision = wintypes.WORD(), wintypes.DWORD()
    if not security.GetSecurityDescriptorControl(descriptor, ctypes.byref(control), ctypes.byref(revision)):
        raise OSError('Could not read local file permissions.')
    protection = 0x80000000 if control.value & 0x1000 else 0x20000000
    if not security.SetFileSecurityW(str(target), wintypes.DWORD(4 | protection), descriptor):
        raise OSError('Could not preserve local file permissions.')


def _save(path, original, pair):
    data = _updated(original, pair)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.env.scalp-') as folder:
        pending = Path(folder)/'.env'
        with pending.open('xb') as file:
            _stage_permissions(path, pending)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if path.read_bytes() != original:
            raise SetupError('Local settings changed during verification. Run the helper again.')
        os.replace(pending, path)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv in (['--help'], ['-h']):
        print(__doc__)
        return 0
    if argv not in ([], ['--check']):
        raise SetupError('Use the helper without arguments to connect, or use --check to verify.')
    sys.path.insert(0, str(ROOT/'apps/python-models'))
    from app.python_models.provider_config import resolve_alpaca_credentials, resolve_scalp_paper_credentials

    check = bool(argv)
    path = ROOT/'apps/backend/.env'
    if not check:
        if not sys.stdin.isatty():
            raise SetupError('Run setup in a private interactive terminal.')
        override = os.environ.get('LIQUIDAITY_ENV_FILE')
        if ((override and Path(override).resolve()!=path) or not path.is_file() or path.resolve()!=path
                or subprocess.run(['git','check-ignore','-q','--','apps/backend/.env'],cwd=ROOT,
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode != 0):
            raise SetupError('Setup requires the existing Git-ignored local apps/backend/.env.')
        original = path.read_bytes()
        overrides = {name for name in KEYS if os.environ.get(name) or os.environ.get(name+'_FILE')}
    core = resolve_alpaca_credentials()
    if not core or core.mode != 'paper':
        raise SetupError('Configure the main paper account first.')
    if check:
        scalp = resolve_scalp_paper_credentials()
        if not scalp:
            raise SetupError('The separate paper key pair is not configured.')
        pair = (scalp.key_id, scalp.secret_key)
    else:
        print('Enter the newly rotated credentials for the separate paper account. Both entries are hidden.')
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            pair = (getpass('Paper API key ID: ').strip(), getpass('Paper secret key: ').strip())
        if any(not value or not value.isascii() or not value.isprintable() or any(c.isspace() for c in value)
               or '${' in value for value in pair):
            raise SetupError('Each credential must be a single nonempty key.')
        if any(name in overrides and os.environ.get(name)!=value for name,value in zip(KEYS,pair)):
            raise SetupError('An existing process environment setting overrides the local scalp credentials.')
    primary_id = _read_account(core.key_id, core.secret_key)
    scalp_id = _read_account(*pair)
    if primary_id == scalp_id:
        raise SetupError('Use the separately authorized paper account. The two account IDs match.')
    if not check:
        _save(path, original, pair)
    print(f'Verified main paper account ending {primary_id[-4:]} and separate paper account ending {scalp_id[-4:]}.')
    if not check:
        print('Saved the local scalp credentials. Reload Python rails to use them.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except SetupError as error:
        sys.exit(str(error))
    except (Exception, KeyboardInterrupt):
        sys.exit('Setup did not finish. Check the private terminal and local file permissions.')
