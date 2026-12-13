"""Tests for literal runtime configuration and preservation in the Docker overlay."""
# Entity: Oracle Deployment
# Relationship: Tests deployment inputs, image contents, database ownership, public MCP OAuth routing and the Joomla workspace readiness probe.
from email.message import Message
from hashlib import sha256
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from preflight import ROOT, credential_presence, managed_input_present, read_environment
from health import local_readiness, workspace_ready
from patch_kronos_import import PATCHED, UPSTREAM, patch_import
from smoke import verify_sources
from package_release import check_runtime_paths, verify_archive


class DeploymentInputs(unittest.TestCase):
    def test_managed_binding_input_is_home_scoped_and_contents_are_not_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / '.env').write_text('unrelated', encoding='utf-8')
            self.assertFalse(managed_input_present(home))
            marker = home / 'managed' / '.env'
            marker.parent.mkdir()
            marker.touch()
            self.assertFalse(managed_input_present(home))
            marker.write_text('fixture', encoding='utf-8')
            with patch.object(Path, 'open', side_effect=AssertionError('must not open managed credentials')):
                self.assertTrue(managed_input_present(home))

    def test_release_checks_runtime_files_even_if_the_next_layer_hides_them(self):
        def add(archive, name, value):
            info = tarfile.TarInfo(name)
            info.size = len(value)
            archive.addfile(info, io.BytesIO(value))

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'example.tar'
            for entry, step, blocked in [
                ('opt/data/.profile', 'RUN useradd', False),
                ('opt/data/.profile', 'COPY', True),
                ('root/.hermes/cache/index', 'RUN from pm import ensure', False),
                ('root/.hermes/cache/uv/sdists-v10/.git', 'RUN from pm import ensure', False),
                ('opt/hermes/uv-cache/sdists-v10/.git', 'RUN python3 -m pm.build_env', False),
                ('opt/hermes/uv-cache/sdists-v10/.git', 'COPY', True),
                ('opt/hermes/uv-cache/sdists-v10/.git/config', 'RUN python3 -m pm.build_env', True),
                ('root/.hermes/cache/uv/sdists-v10/.git/config', 'RUN from pm import ensure', True),
                ('root/.hermes/cache/uv/sdists-v10/.git', 'RUN from pm import stage_manager_runtime', True),
                ('root/.hermes/cache/auth.json', 'RUN from pm import ensure', True),
                ('opt/liquidaity/agent-products/gods-eye-view/.gev-logs/chat.jsonl', 'COPY', True),
                ('opt/liquidaity/apps/backend/.env', 'COPY', True),
            ]:
                with tarfile.open(path, 'w') as archive:
                    add(archive, 'manifest.json', b'[{"Config":"config","Layers":["first","next"]}]')
                    add(archive, 'config', json.dumps({'history': [{'created_by': step}, {}]}).encode())
                    deleted = Path(entry).with_name('.wh.' + Path(entry).name).as_posix()
                    for layer, name in [('first', entry), ('next', deleted)]:
                        buffer = io.BytesIO()
                        with tarfile.open(fileobj=buffer, mode='w') as contents:
                            body = b'gitdir: private' if 'stage_manager_runtime' in step and layer == 'first' else b''
                            add(contents, name, body)
                        add(archive, layer, buffer.getvalue())
                if blocked:
                    with self.assertRaisesRegex(RuntimeError, 'private runtime path'):
                        check_runtime_paths(path)
                else:
                    self.assertEqual(check_runtime_paths(path), 1)

    def test_archive_requires_exact_inventory_and_intact_blobs(self):
        ref = 'local/product-api:test'
        layer = b'layer'
        hashes = ['sha256:' + sha256(layer).hexdigest()]
        config = json.dumps({'rootfs': {'diff_ids': hashes}}).encode()
        def blob(data):
            return 'blobs/sha256/' + sha256(data).hexdigest()
        manifest = json.dumps([{'Config': blob(config), 'RepoTags': [ref], 'Layers': [blob(layer)]}]).encode()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sample.tar'
            expected = {ref: {'layers': hashes}}
            for payload in (layer, b'wrong'):
                with tarfile.open(path, 'w') as archive:
                    for name, data in [('manifest.json', manifest), (blob(config), config), (blob(layer), payload)]:
                        member = tarfile.TarInfo(name)
                        member.size = len(data)
                        archive.addfile(member, io.BytesIO(data))
                if payload == layer:
                    self.assertEqual(verify_archive(path, expected), (1,2))
                    with self.assertRaisesRegex(RuntimeError, 'Unexpected image'):
                        verify_archive(path, {ref: {'layers': ['other']}})
                else:
                    with self.assertRaisesRegex(RuntimeError, 'Corrupt'):
                        verify_archive(path, expected)

    def parse(self, value):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runtime.env'
            path.write_text(value, encoding='utf-8')
            return read_environment(path)

    def test_environment_is_literal_and_duplicate_keys_fail(self):
        self.assertEqual(self.parse("KEY='$(touch never)'\nOTHER=literal\n"),
                         {'KEY': '$(touch never)', 'OTHER': 'literal'})
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            self.parse('KEY=first\nKEY=second')
        with self.assertRaisesRegex(ValueError, 'env_line_invalid'):
            self.parse('echo should-never-run')
        with self.assertRaisesRegex(ValueError, 'env_expansion_not_literal'):
            self.parse('KEY=$UNEXPECTED_EXPANSION')

    def test_root_authority_is_not_copied_into_application_overlay(self):
        overlay = (ROOT / 'deploy/oci/compose.docker.yml').read_text(encoding='utf-8')
        services = overlay.split('\nservices:\n', 1)[1].split('\nvolumes:\n', 1)[0]
        self.assertNotIn('\n  postgres:\n', services)
        self.assertNotIn('\n  neo4j:\n', services)
        self.assertEqual(overlay.count('external: true'), 3)
        self.assertIn('${HERMES_BASE_IMAGE:-local/hermes-controlled:${IMAGE_TAG:-oracle-prep}}', overlay)
        self.assertNotIn('\n    ports:', services)
        self.assertIn('create_host_path: false', services)

    def test_source_context_excludes_private_runtime_state(self):
        ignored = (ROOT / '.dockerignore').read_text(encoding='utf-8').splitlines()
        for rule in ('**/.env', '**/.hermes', '**/.ssh', '**/*.db', '**/*.sqlite',
                     '**/uploads', '**/.gev-cache', '**/.gev-logs', '**/workspace.local.json', 'apps/backend/env',
                     'apps/backend/.data'):
            self.assertIn(rule, ignored)
        self.assertNotIn('!agent-products/**', ignored)
        renderer = (ROOT / 'deploy/oci/Dockerfile').read_text(encoding='utf-8').split(
            'FROM backend-build AS app-build', 1)[1].split('RUN npm --workspace client run build', 1)[0]
        self.assertIn('COPY apps/python-models/app/personality_templates.json apps/python-models/app/', renderer)
        self.assertNotIn('COPY apps/python-models/ apps/python-models/', renderer)

    def test_release_build_keeps_runtime_map_credentials_out_of_images(self):
        dockerfile = (ROOT / 'deploy/oci/Dockerfile').read_text(encoding='utf-8')
        builder = (ROOT / 'deploy/oci/build.py').read_text(encoding='utf-8')
        overlay = (ROOT / 'deploy/oci/compose.docker.yml').read_text(encoding='utf-8')
        for key in ('CESIUM_ION_TOKEN', 'GOOGLE_MAPS_API_KEY'):
            self.assertNotIn(key, builder)
            self.assertNotIn(key, overlay.split('x-python-environment:', 1)[0])
            self.assertNotIn(key, dockerfile)
        worldview = overlay.split('\n  worldview:\n', 1)[1].split('\n  caddy:\n', 1)[0]
        self.assertIn('GOOGLE_MAPS_API_KEY: ${GOOGLE_MAPS_API_KEY:-}', worldview)

    @patch('smoke.subprocess.run')
    def test_image_check_requires_each_file_at_its_packaged_path(self, run):
        def digest(name):
            return sha256((ROOT / 'deploy/oci' / name).read_bytes()).hexdigest()

        config = digest('Caddyfile') + '  /test/Caddyfile\n'
        test = digest('test-proxy.mjs') + '  /test/test-proxy.mjs\n'
        run.return_value.returncode = 0
        run.return_value.stdout = config + test
        self.assertTrue(verify_sources('proxy-test', 'fixture'))
        command = run.call_args.args[0]
        self.assertIn('--pull=never', command)
        self.assertIn('--read-only', command)
        self.assertEqual(command[command.index('--network') + 1], 'none')
        with patch('builtins.print'):
            for mismatch in (test, config + test.replace('/test/', '/other/'), config + '0' * 64 + test[64:]):
                run.return_value.stdout = mismatch
                self.assertFalse(verify_sources('proxy-test', 'fixture'))
            run.return_value.stdout = config + test
            run.return_value.returncode = 125
            self.assertFalse(verify_sources('proxy-test', 'fixture'))

    def test_model_keys_reach_hermes_without_selecting_saved_models(self):
        overlay = (ROOT / 'deploy/oci/compose.docker.yml').read_text(encoding='utf-8')
        hermes = overlay.split('\n  hermes:\n', 1)[1].split('\n  worldview:\n', 1)[0]
        for key in ('OPENROUTER_API_KEY', 'OPENAI_API_KEY', 'FIRECRAWL_API_KEY'):
            self.assertIn(key + ': ${' + key + ':-}', hermes)
        self.assertNotIn('HERMES_MODEL', hermes)
        self.assertTrue(credential_presence('openrouter', {'OPENROUTER_API_KEY': 'fixture'}).startswith('PRESENT'))
        self.assertTrue(credential_presence('openai-api', {}).startswith('MISSING'))
        self.assertTrue(credential_presence('openai-codex', {'OPENAI_API_KEY': 'fixture'}).startswith('UNPROVEN'))

    def test_public_mcp_oauth_is_required_and_discovery_reaches_the_resource_server(self):
        overlay = (ROOT / 'deploy/oci/compose.docker.yml').read_text(encoding='utf-8')
        mcp = overlay.split('\n  mcp:\n', 1)[1].split('\n  knowgraph:\n', 1)[0]
        self.assertIn('MCP_OAUTH_ENFORCED: "true"', mcp)
        self.assertIn('MCP_AUTH0_ISSUER_URL:', mcp)
        self.assertIn('MCP_AUTH0_CLIENT_ID:', mcp)
        self.assertIn('MCP_AUTH0_AUDIENCE: https://${LIQUIDAITY_DOMAIN}/mcp', mcp)
        proxy = (ROOT / 'deploy/oci/Caddyfile').read_text(encoding='utf-8')
        self.assertIn('/.well-known/oauth-protected-resource', proxy)
        self.assertIn('reverse_proxy {$MCP_HTTP_ORIGIN:127.0.0.1:8765}', proxy)

    def test_workspace_check_rejects_another_app_redirects_and_cms_cookies(self):
        origin = 'https://workspace.example.invalid'
        response = MagicMock(status=200)
        response.geturl.return_value = origin + '/agentbuilder'
        response.headers = Message()
        response.headers['Content-Type'] = 'text/html; charset=utf-8'
        with patch('health.urllib.request.urlopen') as request:
            request.return_value.__enter__.return_value = response
            response.read.return_value = b'<div id="root"></div>'
            self.assertEqual(workspace_ready(origin), (False, 200))
            response.read.return_value = (b'<body class="workspacepaper"><div id="root"></div>'
                                          b'<script src="/media/com_projectapp/client/assets/index.js"></script>')
            self.assertEqual(workspace_ready(origin), (False, 200))
            response.headers['Content-Security-Policy'] = "frame-ancestors 'none'"
            self.assertEqual(workspace_ready(origin), (True, 200))
            response.headers['Set-Cookie'] = 'cms=fixture'
            self.assertEqual(workspace_ready(origin), (False, 200))
            del response.headers['Set-Cookie']
            response.geturl.return_value = origin + '/login'
            self.assertEqual(workspace_ready(origin), (False, 200))

    @patch('health.workspace_ready', return_value=(True, 200))
    def test_health_requires_auth_catalog_and_installed_providers_not_only_http_200(self, workspace):
        with patch('health.read', return_value=(200, {'ok': True})):
            results = dict((name, ok) for name, ok, _ in local_readiness())
        self.assertFalse(results['hermes-webapp'])
        self.assertFalse(results['mcp-catalog'])
        self.assertFalse(results['worldview-provider'])
        fixtures = [(200, {'status': 'ok'})] * 3 + [
            (200, {'ok': True, 'catalogReady': True, 'sourceCurrent': True,
                   'completedCatalogFamilies': ['liquidaity', 'cbm', 'graphiti'], 'unavailableCatalogFamilies': []}),
            (200, {'ok': True, 'auth_required': True}),
            (200, {'ok': True, 'service': 'worldview', 'providers': ['celestrak-proxy', 'rocket-launches-proxy']}),
        ]
        with patch('health.read', side_effect=fixtures):
            self.assertTrue(all(ok for _, ok, _ in local_readiness()))
        partial = [*fixtures]
        partial[3] = (200, {**fixtures[3][1], 'sourceCurrent': None, 'unavailableCatalogFamilies': ['cbm'],
                            'completedCatalogFamilies': ['liquidaity', 'cbm']})
        with patch('health.read', side_effect=partial):
            flags = {name: ok for name, ok, _ in local_readiness()}
        self.assertTrue(flags['mcp-catalog'])
        self.assertFalse(flags['mcp-source'])
        self.assertFalse(flags['mcp-cbm'])
        self.assertFalse(flags['mcp-graphiti'])
        workspace.return_value = (False, 200)
        with patch('health.read', side_effect=fixtures):
            self.assertIn(('joomla-workspace', False, 200), local_readiness())

    def test_kronos_patch_accepts_upstream_and_current_without_changing_math(self):
        body = '\nclass Model:\n    unchanged_math = 1 + 2\n'
        self.assertEqual(patch_import(UPSTREAM + body), PATCHED + body)
        self.assertEqual(patch_import(PATCHED + body), PATCHED + body)
        current = (ROOT / 'agent-products/kronos/model/kronos.py').read_text(encoding='utf-8')
        expected = PATCHED + current[len(UPSTREAM):] if current.startswith(UPSTREAM) else current
        self.assertEqual(patch_import(current), expected)
        with self.assertRaisesRegex(ValueError, 'Unexpected Kronos'):
            patch_import(UPSTREAM.replace('from model.module import *', 'from unknown import *') + body)


if __name__ == '__main__':
    unittest.main()
