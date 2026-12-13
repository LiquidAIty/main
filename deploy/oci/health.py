"""Read-only HTTP readiness checks; health never substitutes for a saved-Card turn."""
# Entity: Oracle Deployment
# Relationship: Checks the Joomla document, private processes, MCP source and provider readiness, and public authentication boundaries without invoking models or printing credentials.
from __future__ import annotations
import argparse
import json
import urllib.error
import urllib.request


def read(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=8) as response:
            data = response.read(65536)
            return response.status, json.loads(data) if data[:1] == b'{' else {}
    except urllib.error.HTTPError as error:
        return error.code, {}
    except (OSError, ValueError):
        return 0, {}


def workspace_ready(origin: str | None = None) -> tuple[bool, int]:
    url = (origin + '/agentbuilder' if origin else
           'http://127.0.0.1:8087/index.php?option=com_projectapp&view=workspace')
    try:
        with urllib.request.urlopen(url, timeout=8) as response:
            html = response.read(65536)
            valid = (response.status == 200 and response.geturl() == url
                     and response.headers.get_content_type() == 'text/html'
                     and b'class="workspacepaper"' in html and b'id="root"' in html
                     and b'media/com_projectapp/client/assets/' in html)
            if origin:
                valid = (valid and not response.headers.get('Set-Cookie')
                         and "frame-ancestors 'none'" in response.headers.get('Content-Security-Policy', ''))
            return valid, response.status
    except urllib.error.HTTPError as error:
        return False, error.code
    except (OSError, ValueError):
        return False, 0


def local_readiness() -> list[tuple[str, bool, int]]:
    results = []
    for name, url in (
        ('backend', 'http://127.0.0.1:4000/api/health'),
        ('python-rails', 'http://127.0.0.1:8003/health'),
        ('knowgraph', 'http://127.0.0.1:8001/health'),
        ('mcp-catalog', 'http://127.0.0.1:8765/health/ready'),
        ('hermes-webapp', 'http://127.0.0.1:9120/api/health'),
        ('worldview-provider', 'http://127.0.0.1:4174/health'),
    ):
        status, body = read(url)
        ok = status == 200 and bool(body)
        if name in {'backend', 'python-rails', 'knowgraph'}:
            ok = ok and body.get('status') == 'ok'
        elif name == 'mcp-catalog':
            ok = ok and body.get('ok') is True and body.get('catalogReady') is True
            # Core catalog readiness can be true before all release providers are usable.
            completed = body.get('completedCatalogFamilies')
            missing = body.get('unavailableCatalogFamilies')
            results.append(('mcp-source', ok and body.get('sourceCurrent') is True, status))
            for family in ('cbm', 'graphiti'):
                registered = (ok and isinstance(completed, list) and family in completed
                              and isinstance(missing, list) and family not in missing)
                results.append(('mcp-' + family, registered, status))
        elif name == 'hermes-webapp':
            ok = ok and body.get('ok') is True and body.get('auth_required') is True
        elif name == 'worldview-provider':
            ok = ok and body.get('ok') is True and body.get('service') == 'worldview' and {'celestrak-proxy', 'rocket-launches-proxy'} <= set(body.get('providers') or [])
        results.append((name, ok, status))
    results.append(('joomla-workspace', *workspace_ready()))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--public', help='Explicit HTTPS origin to check, without credentials')
    args = parser.parse_args()
    checks = []
    for name, ok, status in local_readiness():
        checks.append(ok)
        print(f'{"READY" if ok else "FAIL"} {name} HTTP={status}; process contract only')
    if args.public:
        from urllib.parse import urlsplit
        origin = args.public.rstrip('/')
        parsed = urlsplit(origin)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
            parser.error('--public must be an HTTPS origin without path or credentials')
        ready, status = workspace_ready(origin)
        checks.append(ready)
        print(f'{"PASS" if ready else "FAIL"} public-workspace HTTP={status}')
        for name, path, expected in (
            ('private-cms-denied', '/administrator/', 404),
            ('public-hermes', '/api/health', 200),
            ('public-product', '/product/api/health', 200),
            ('anonymous-worldview-denied', '/worldview-native/api/launches', 401),
            ('anonymous-hermes-denied', '/api/auth/me', 401),
        ):
            status, body = read(origin + path)
            ok = status == expected
            if name == 'public-hermes':
                ok = ok and body.get('ok') is True and body.get('auth_required') is True
            elif name == 'public-product':
                ok = ok and body.get('status') == 'ok'
            checks.append(ok)
            print(f'{"PASS" if ok else "FAIL"} {name} HTTP={status}')
    print('UNPROVEN provider/model access, paid-provider quota, valid-cookie refresh, saved-Card tools, Holographic, graph persistence and visual acceptance')
    return 0 if all(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
