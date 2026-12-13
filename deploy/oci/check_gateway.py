# Entity: Oracle Deployment
# Relationship: Boots the packaged Gateway in isolation and checks sign-in, ticket issuance and logout across a native service restart.
"""Exercise the native s6 entrypoint with a disposable home. No outside network or workstation credentials."""
import argparse
import io
import json
import os
import re
import secrets
import subprocess
import tarfile
import time

from deploy.joomla.smoke import docker

WEBAPP = b"""webapp:
  enabled: true
  host: 127.0.0.1
  port: 9120
  public_url: https://release.example.invalid
"""

PROBE = """
import json, urllib.request as http
from urllib.error import HTTPError, URLError
def check(path):
    try:
        with http.urlopen('http://127.0.0.1:9120' + path, timeout=4) as response:
            if path == '/api/health':
                health = json.load(response)
                return [response.status, health.get('ok'), health.get('auth_required')]
            return response.status
    except HTTPError as error:
        return error.code
try:
    print(json.dumps([check('/api/health'), check('/api/profiles'), check('/api/auth/me')]))
except (URLError, OSError, ValueError):
    print('null')
"""

# The password and session exist only inside this disposable, offline test.
# Keep the cookie across the container restart to verify the same browser session.
SESSION = """
import http.client,json,os,sys
from http.cookies import SimpleCookie
from pathlib import Path

saved = Path('/tmp/check-browser-session')
headers = {'Host':'release.example.invalid','Origin':'https://release.example.invalid',
           'Content-Type':'application/json','X-Forwarded-Proto':'https'}
def request(path, expected, method='GET', payload=None):
    conn = http.client.HTTPConnection('127.0.0.1',9120,timeout=12)
    try:
        conn.request(method,path,body=json.dumps(payload) if payload else None,headers=headers)
        response = conn.getresponse()
        raw = response.read()
        if response.status != expected:
            raise RuntimeError(f'{path} returned {response.status}, expected {expected}')
        if path == '/auth/password-login':
            jar = SimpleCookie()
            for cookie in response.headers.get_all('Set-Cookie', []):
                jar.load(cookie)
            if not jar or not json.loads(raw).get('ok'):
                raise RuntimeError('Login did not establish a browser session')
            with os.fdopen(os.open(saved,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w') as f:
                f.write('; '.join(item.OutputString(attrs=[]) for item in jar.values() if item.value))
        if 'ticket' in path and not json.loads(raw).get('ticket'):
            raise RuntimeError('Missing socket ticket')
    finally:
        conn.close()

if sys.argv[1] == 'first':
    request('/auth/password-login',200,'POST',{'provider':'basic','username':'fixture',
                                               'password':os.environ['TEST_PASSWORD']})
headers['Cookie'] = saved.read_text()
request('/api/profiles',200)
request('/api/auth/me',200)
request('/api/auth/ws-ticket',200,'POST')
request('/api/webapp/socket-ticket?socket=gateway',200,'POST')
if sys.argv[1] == 'again':
    request('/auth/logout',302,'POST')
    request('/api/profiles',401)
"""


def boot(container, phase):
    start = time.monotonic()
    docker("start", container)
    last = None
    # Use the same readiness window as the packaged Webapp health check.
    while time.monotonic() - start < 180:
        if docker("inspect", "--format", "{{.State.Running}}", container) != "true":
            raise RuntimeError("Disposable Gateway exited during startup")
        if "s6-rc-compile: fatal" in subprocess.run(
            ["docker", "logs", "--tail", "12", container], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=10,
        ).stderr:
            raise RuntimeError("Gateway supervisor could not compile the packaged service files")
        result = json.loads(docker("exec", container, "/opt/hermes/.venv/bin/python", "-B", "-c", PROBE, timeout=22))
        if result is not None:
            if result != last:
                print("Health, anonymous profiles, anonymous session:", result, flush=True)
                last = result
            if result[0] == 503 and 200 not in result[1:]:
                time.sleep(2)
                continue
            if result != [[200, True, True], 401, 401]:
                raise RuntimeError(f"Unexpected Webapp health or anonymous response status: {result}")
            print(f"Gateway ready after {time.monotonic() - start:.1f}s. Anonymous profiles and session denied.", flush=True)
            login = subprocess.run(["docker","exec",container,"/opt/hermes/.venv/bin/python","-B","-c",SESSION,phase],
                                   capture_output=True, text=True, timeout=70)
            if login.returncode:
                # Avoid printing credentials or headers from an exception.
                reason = re.search(r"RuntimeError: (/[a-zA-Z0-9/?=-]+ returned \d+, expected \d+)", login.stderr)
                raise RuntimeError(reason.group(1) if reason else "Synthetic Gateway sign-in check failed")
            print("Verified login and both socket tickets" if phase == "first" else
                  "Verified browser session after restart, fresh tickets and logout", flush=True)
            return
        time.sleep(2)
    raise RuntimeError(f"Gateway did not become ready. Last health statuses: {last}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    tag = parser.parse_args().tag
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", tag):
        parser.error("Invalid image tag")
    test_env = {**os.environ, "TEST_PASSWORD": secrets.token_urlsafe(32)}
    password_hash = docker("run", "--pull=never", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
                           "--memory=384m", "--cpus=1", "--env", "TEST_PASSWORD",
                           "--entrypoint", "/opt/hermes/.venv/bin/python", "local/hermes-ui:" + tag, "-B", "-c",
                           "from plugins.dashboard_auth.basic import hash_password;import os;print(hash_password(os.environ['TEST_PASSWORD']))",
                           env=test_env)
    if not password_hash.startswith("scrypt$") or "\n" in password_hash:
        raise RuntimeError("Unexpected temporary password hash format")
    settings = WEBAPP + ("dashboard:\n  basic_auth:\n    username: fixture\n    password_hash: "
                          + password_hash + "\n    secret: " + secrets.token_hex(32) + "\n").encode()
    container = docker("create", "--pull=never", "--network", "none", "--cpus=2", "--memory=1536m",
                       "--pids-limit", "220", "--volume", "/opt/data", "--env", "HERMES_HOME=/opt/data",
                       "--env", "HERMES_UID=10000", "--env", "HERMES_GID=10000",
                       "--env", "TEST_PASSWORD", "--env", "HERMES_DASHBOARD_HOST=127.0.0.1",
                       "local/hermes-ui:" + tag, "gateway", "run", env=test_env)
    if not re.fullmatch(r"[0-9a-f]{64}", container):
        raise RuntimeError("Docker did not return a container ID")
    try:
        config = io.BytesIO()
        with tarfile.open(fileobj=config, mode="w") as files:
            info = tarfile.TarInfo("config.yaml")
            info.uid = info.gid = 10000
            info.mode = 0o600
            info.size = len(settings)
            files.addfile(info, io.BytesIO(settings))
        subprocess.run(["docker", "cp", "-", container + ":/opt/data"], input=config.getvalue(),
                       capture_output=True, timeout=20, check=True)
        boot(container, "first")
        docker("stop", "--time", "15", container)
        boot(container, "again")
    finally:
        if docker("inspect", "--format", "{{.State.Running}}", container) == "true":
            docker("stop", "--time", "15", container)
        docker("rm", "--volumes", container)


if __name__ == "__main__":
    main()
