# Entity: Projects
# Relationship: Verifies the workspace package and optional release proxy on a clean, offline Joomla installation with a disposable database.
"""Run after nx-joomla:workspace. Requires only the two cached Docker images and Python 3.11+."""
import argparse
import io
import json
import os
import re
import secrets
import subprocess
import time
import zipfile
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "dist/packages/nx-joomla/workspace/pkg_projectsite.zip"
SITE = "joomla@sha256:b1c5995c21d4e9b2ff8fc51d68dd25d05d674d8f9ed23b173cc199fc35ccc3b6"
DATABASE = "mariadb@sha256:d1891ede5a559f1086f55053bb8cc1569b0298338c4d72d71725a7f74f6ba620"
WORKSPACE = "http://127.0.0.1/index.php?option=com_projectapp&view=workspace"


def docker(*args, env=None, timeout=60):
    return subprocess.run(["docker", *args], env=env, capture_output=True, check=True,
                          text=True, encoding="utf-8", timeout=timeout).stdout.strip()


@contextmanager
def fixture(image, network, storage, *, options=(), command=(), **settings):
    # Share only the database's loopback. No Docker networks, ports or host data mounts.
    flags = [flag for key in settings for flag in ("--env", key)]
    container = docker("run", "--rm", "--detach", "--pull=never", "--network", network,
                       "--memory=768m", "--cpus=1", "--pids-limit=160",
                       "--tmpfs", storage + ":size=512m", *flags, *options, image, *command,
                       env={**os.environ, **settings})
    if not re.fullmatch("[0-9a-f]{64}", container):
        raise RuntimeError("Docker did not return a container ID")
    try:
        yield container
    finally:
        # Only the ID returned by this run. --rm also handles a failed entrypoint.
        if docker("ps", "--quiet", "--filter", "id=" + container):
            docker("stop", "--time", "8", container)


def ready(container, *command):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            docker("exec", container, *command, timeout=10)
            return
        except subprocess.CalledProcessError:
            if docker("inspect", "--format", "{{.State.Running}}", container) != "true":
                break
            time.sleep(1)
    raise RuntimeError("Temporary Joomla or database startup failed")


def install(site):
    docker("cp", str(PACKAGE), site + ":/tmp/pkg_projectsite.zip")
    docker("exec", site, "php", "-d", "memory_limit=512M", "cli/joomla.php",
           "extension:install", "--path=/tmp/pkg_projectsite.zip", "--no-interaction")


def verify(site, version, expected, entry, *, origin="http://127.0.0.1"):
    raw = docker("exec", site, "find", "media/com_projectapp", "-type", "f", "-exec", "sha256sum", "{}", "+")
    files = {name.removeprefix("media/com_projectapp/"): digest
             for digest, name in (line.split(None, 1) for line in raw.splitlines())}
    if files != expected:
        raise RuntimeError(f"Installed media differs from the package ({len(files)} vs {len(expected)})")
    started = time.monotonic()
    direct = origin == "http://127.0.0.1"
    url = WORKSPACE if direct else origin + "/agentbuilder?projectId=fixture&option=com_users&tmpl=component"
    html = docker("exec", site, "curl", "-fsS", "--max-time", "12", url)
    elapsed = time.monotonic() - started
    for marker in ('class="workspacepaper"', 'id="root"', 'data-film="approved"', entry):
        if marker not in html:
            raise RuntimeError("Missing workspace marker " + marker)
    for asset in [entry, "templates/workspacepaper/shell.css"]:
        mime = docker("exec", site, "curl", "-fsS", "--max-time", "10", "-o", "/dev/null",
                      "-w", "%{content_type}", origin + "/" + asset)
        if ("css" if asset.endswith(".css") else "javascript") not in mime:
            raise RuntimeError("Unexpected MIME type for " + asset)
    print(f"Workspace {version} via {'Joomla' if direct else 'Caddy'}, {len(files)} exact media matches, "
          f"HTML in {elapsed:.2f}s including Docker exec")


def verify_proxy(tag, db, site, version, media, entry):
    origin = "http://127.0.0.1:8090"
    config = ROOT / "deploy/oci/Caddyfile"
    with fixture("local/proxy-test:" + tag, "container:" + db, "/tmp",
                 options=("--mount", f"type=bind,source={config},target=/test/Caddyfile,readonly",
                          "--entrypoint", "caddy"),
                 command=("run", "--config", "/test/Caddyfile", "--adapter", "caddyfile"),
                 LIQUIDAITY_DOMAIN=origin, JOOMLA_HTTP_PORT="80"):
        ready(site, "curl", "-fsS", "-o", "/dev/null", origin + "/login")
        verify(site, version, media, entry, origin=origin)
        headers = docker("exec", site, "curl", "-fsSI", origin + "/login").lower()
        if "set-cookie:" in headers or "frame-ancestors 'none'" not in headers:
            raise RuntimeError("Unexpected session or missing workspace frame restriction")
        for path in ["/administrator/", "/installation/", "/index.php"]:
            status = docker("exec", site, "curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", origin + path)
            if status != "404":
                raise RuntimeError("Unexpected CMS access through the release proxy")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy-tag", help="Also exercise the Caddyfile using this cached local/proxy-test tag")
    args = parser.parse_args()
    if args.proxy_tag is not None and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", args.proxy_tag):
        parser.error("Invalid proxy test image tag")
    with zipfile.ZipFile(PACKAGE) as package:
        version = ElementTree.fromstring(package.read("pkg_projectsite.xml")).findtext("version")
        with zipfile.ZipFile(io.BytesIO(package.read("packages/com_projectapp.zip"))) as component:
            media = {name.removeprefix("media/"): sha256(component.read(name)).hexdigest()
                     for name in component.namelist() if name.startswith("media/") and not name.endswith("/")}
            registry = json.loads(component.read("media/joomla.asset.json"))
            entry = next(asset["uri"] for asset in registry["assets"] if asset["type"] == "script")
    if not version or version != registry["version"] or not entry.startswith("media/com_projectapp/client/assets/"):
        raise RuntimeError("Invalid workspace version or asset registry")
    started = time.monotonic()
    password = secrets.token_hex(24)
    with fixture(DATABASE, "none", "/var/lib/mysql", MARIADB_RANDOM_ROOT_PASSWORD="1",
                 MARIADB_USER="fixture", MARIADB_DATABASE="workspace", MARIADB_PASSWORD=password) as db:
        ready(db, "healthcheck.sh", "--connect", "--innodb_initialized")
        with fixture(SITE, "container:" + db, "/var/www/html", JOOMLA_DB_HOST="127.0.0.1",
                     JOOMLA_DB_USER="fixture", JOOMLA_DB_NAME="workspace", JOOMLA_DB_PASSWORD=password,
                     JOOMLA_ADMIN_USER="Test Operator", JOOMLA_ADMIN_USERNAME="testoperator",
                     JOOMLA_ADMIN_EMAIL="operator@example.invalid", JOOMLA_SITE_NAME="Package check",
                     JOOMLA_ADMIN_PASSWORD=secrets.token_urlsafe(24)) as site:
            ready(site, "curl", "-fsS", "--max-time", "5", "-o", "/dev/null", "http://127.0.0.1/")
            install(site)
            print(f"Fresh install in {time.monotonic() - started:.1f}s", flush=True)
            verify(site, version, media, entry)
            install(site)
            verify(site, version, media, entry)
            if args.proxy_tag:
                verify_proxy(args.proxy_tag, db, site, version, media, entry)
            for name, container in [("database", db), ("site", site)]:
                print(name, docker("stats", "--no-stream", "--format", "{{.CPUPerc}} {{.MemUsage}}", container))


if __name__ == "__main__":
    main()
