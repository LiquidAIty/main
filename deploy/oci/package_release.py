# Entity: Oracle Deployment
# Relationship: Exports versioned application images, the Joomla extension and operator files and verifies their digests without including runtime volumes.
"""Create a private operator bundle after the release checks. Does not start or upload the application."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from xml.etree import ElementTree
import zipfile

from smoke import ROOT, verify_sources

IMAGES = ("product-api", "python-rails", "hermes-ui", "knowgraph", "worldview")
FILES = ("docker-compose.yml", "deploy/oci/compose.docker.yml", "deploy/oci/Caddyfile",
         "deploy/oci/health.py", "deploy/oci/env.example", "deploy/oci/README.md",
         "deploy/oci/check_gateway.py", "deploy/oci/check_projects.py", "deploy/oci/postgres-recovery.sh",
         "deploy/joomla/smoke.py")
PACKAGE = ROOT / "dist/packages/nx-joomla/workspace/pkg_projectsite.zip"


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect_images(tag):
    references = {}
    for image in IMAGES:
        if not verify_sources(image, tag):
            raise RuntimeError("Build and verify the current source before packaging")
        ref = f"local/{image}:{tag}"
        details, = json.loads(subprocess.check_output(["docker", "image", "inspect", ref], timeout=30))
        if (details["Os"], details["Architecture"]) != ("linux", "amd64"):
            raise RuntimeError(f"Unexpected platform for {ref}")
        for entry in details["Config"].get("Env", []):
            name, _, value = entry.partition("=")
            if value and re.search(r"(PASSWORD|TOKEN|SECRET|API_KEY|CREDENTIAL|DATABASE_URL)", name):
                raise RuntimeError(f"Refusing embedded credential setting in {ref}")
        references[ref] = {"id": details["Id"], "layers": details["RootFS"]["Layers"]}
    return references


def verify_archive(path, expected):
    with tarfile.open(path, "r:") as saved:
        manifest = json.load(saved.extractfile("manifest.json"))
        found = set()
        layers = set()
        for item in manifest:
            config = json.load(saved.extractfile(item["Config"]))
            hashes = config["rootfs"]["diff_ids"]
            if not hashes or len(hashes) != len(item["Layers"]):
                raise RuntimeError("Incomplete image layer list")
            for tag in item["RepoTags"] or []:
                ref = tag.removeprefix("docker.io/")
                if ref not in expected or ref in found or hashes != expected[ref]["layers"]:
                    raise RuntimeError("Unexpected image tag or changed image layers")
                found.add(ref)
            layers.update(item["Layers"])
        if found != set(expected):
            raise RuntimeError("Image archive does not match release inventory")
        blobs = {m.name: m for m in saved if m.isfile() and m.name.startswith("blobs/sha256/")}
        for layer in layers:
            if layer not in blobs:
                raise RuntimeError("Missing image layer")
        for name, member in blobs.items():
            with saved.extractfile(member) as stream:
                if digest(stream) != name.rsplit("/", 1)[1]:
                    raise RuntimeError("Corrupt content-addressed blob in image archive")
        return len(layers), len(blobs)


def check_runtime_paths(path):
    """Check every layer, including files removed from the final filesystem."""
    reviewed = set()
    flagged = set()
    total = 0
    private = re.compile(r'(^|/)(\.env|\.git|\.ssh|\.hermes|\.gev-logs|\.gev-cache|state\.db|'
                         r'auth\.json|credentials\.json|workspace\.local\.json|id_rsa|id_ed25519|\.netrc|\.pypirc)(/|$)')
    with tarfile.open(path, 'r:') as saved:
        for item in json.load(saved.extractfile('manifest.json')):
            config = json.load(saved.extractfile(item['Config']))
            history = [h for h in config['history'] if not h.get('empty_layer')]
            for layer, step in zip(item['Layers'], history, strict=True):
                if layer in reviewed:
                    continue
                reviewed.add(layer)
                command = step.get('created_by', '')
                with saved.extractfile(layer) as stream, tarfile.open(fileobj=stream, mode='r|*') as contents:
                    for member in contents:
                        contents.members.clear()
                        if not member.isfile():
                            continue
                        name = member.name.removeprefix('./').lstrip('/')
                        if member.size == 0 and name.rsplit('/', 1)[-1].startswith('.wh.'):
                            continue  # A layer deletion marker does not remove the earlier layer's contents.
                        if not name.startswith(('opt/hermes/', 'opt/liquidaity/', 'opt/data/', 'root/.hermes/', 'home/node/.hermes/')):
                            continue
                        total += 1
                        if name in {'opt/data/.bashrc', 'opt/data/.profile', 'opt/data/.bash_logout'} and 'useradd' in command:
                            continue
                        # uv puts an empty .git marker in both build-time source caches.
                        # A Git directory or any non-empty marker still requires review.
                        if name == 'opt/hermes/uv-cache/sdists-v10/.git' and member.size == 0 and 'pm.build_env' in command:
                            continue
                        if name.startswith(('root/.hermes/cache/', 'root/.hermes/installs/')) and (
                            'pm import ensure' in command or 'pm import stage_manager_runtime' in command
                        ):
                            name = name.removeprefix('root/.hermes/')
                            if name == 'cache/uv/sdists-v10/.git' and member.size == 0:
                                continue
                        if private.search(name) or name.startswith(('opt/data/', 'opt/liquidaity/db/users/',
                                                                   'opt/liquidaity/apps/python-models/logs/')):
                            flagged.add(layer)
    if flagged:
        raise RuntimeError('Review a private runtime path in layers ' + ', '.join(sorted(flagged)))
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    tag = parser.parse_args().tag
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", tag):
        parser.error("Invalid image tag")
    output = ROOT / "dist/release" / tag
    if output.exists():
        parser.error("Choose a fresh tag. Existing bundles are never replaced.")
    with zipfile.ZipFile(PACKAGE) as pkg:
        if pkg.testzip() is not None:
            raise RuntimeError("Invalid Joomla package")
        version = ElementTree.fromstring(pkg.read("pkg_projectsite.xml")).findtext("version")
    source = ROOT / "packages/nx-joomla/workspace/pkg_projectsite.xml"
    if not version or version != ElementTree.parse(source).findtext("version"):
        raise RuntimeError("Joomla package and workspace source versions differ")
    images = inspect_images(tag)
    output.mkdir(parents=True)
    archive = output / "application-images.tar"
    print("Saving five local application images without runtime volumes", flush=True)
    subprocess.run(["docker", "image", "save", "--platform", "linux/amd64", "--output", str(archive),
                    *images], check=True)
    print("Verifying image configurations and layer blobs", flush=True)
    layers, blobs = verify_archive(archive, images)
    print('Checked private paths in', check_runtime_paths(archive), 'runtime files', flush=True)
    shutil.copyfile(PACKAGE, output / PACKAGE.name)
    for filename in FILES:
        dest = output / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        if filename.endswith("env.example"):
            example = (ROOT / filename).read_text(encoding="utf-8")
            dest.write_text(example.replace("IMAGE_TAG=oracle-prep", "IMAGE_TAG=" + tag), encoding="utf-8")
        else:
            shutil.copyfile(ROOT / filename, dest)
    release = {"tag": tag, "platform": "linux/amd64", "status": "private engineering candidate",
               "joomlaExtension": version, "images": images, "layerCount": layers, "verifiedBlobCount": blobs}
    (output / "manifest.json").write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    (output / "INSTALL.md").write_text(f"""# Private engineering candidate {tag}

For isolated operator testing only. Keep this bundle private. The image archive includes the
Product API, Hermes UI, Python rails and MCP host, KnowGraph and WorldView. It contains no
runtime volumes. The separate Joomla installer is version {version}.

1. From this directory verify the received files with `sha256sum -c SHA256SUMS`.
2. On a separate Linux AMD64 test host, use `docker image load --input application-images.tar`.
   Check the image inventory in `manifest.json`. Preserve the previous images and backups.
3. Follow [the deployment guide](deploy/oci/README.md) for the independent Joomla site,
   private port 8087, installer, database owner setup, service identities and HTTPS routing.
   The build instructions and source comparison checks require the original checkout.
4. Copy the example environment outside the bundle and supply private operator settings.
   Use the two Compose files in this directory with the prebuilt images and `--no-build`.
   Validate the resolved configuration without printing secret values. Do not start a public service.
5. On the isolated host, after provisioning the required volumes and private Joomla site, run
   the following from the extracted directory. Keep ingress blocked during acceptance.

   ```sh
   docker compose --env-file /etc/liquidaity/liquidaity.env -f docker-compose.yml -f deploy/oci/compose.docker.yml config --quiet
   docker compose --env-file /etc/liquidaity/liquidaity.env -f docker-compose.yml -f deploy/oci/compose.docker.yml up -d --no-build --wait
   python3 deploy/oci/health.py --public https://YOUR_VERIFIED_DOMAIN
   ```

6. Confirm anonymous denial, sign in with the test owner's account and verify an authorized
   response with the configured provider. Reopen the same result after a service restart.
   Confirm a second owner cannot read it. Health alone does not verify those boundaries.
7. On failure, stop admission, reconcile outstanding work and retain the affected volumes.
   Follow [PostgreSQL recovery](deploy/oci/README.md#postgresql-and-age-recovery) into a fresh
   target. Recover the matching Joomla, Neo4j, Hermes, repository and file state separately.
   Verify access and pending orders before restoring traffic. Never replay broker requests blindly.

The operator must provide the private Joomla site and its database, PostgreSQL with AGE,
Neo4j, Caddy, storage, authentication configuration and provider access. The Python image
includes Linux Codebase Memory. Supply each authorized Project's own checkout and index
as described in [Project repositories](deploy/oci/README.md#project-repositories).
No subscription or provider grant comes with this package. Verify host isolation, account
routing and recovery before customer use.
""", encoding="utf-8")
    with (output / "SHA256SUMS").open("x", encoding="utf-8", newline="\n") as checksums:
        for item in sorted(output.rglob("*")):
            if item.is_file() and item.name != "SHA256SUMS":
                with item.open("rb") as stream:
                    checksums.write(f"{digest(stream)}  {item.relative_to(output).as_posix()}\n")
    print(output, archive.stat().st_size, "bytes,", layers, "unique layers,", blobs, "verified blobs")


if __name__ == "__main__":
    main()
