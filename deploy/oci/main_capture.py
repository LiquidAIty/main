# Entity: Oracle Deployment
# Relationship: Checks or explicitly prepares the packaged native plugin for one existing Main home while the Gateway is stopped.
# Entity: ThinkGraph
# Relationship: Uses Hermes's profile-local plugin host so synchronous completion hooks can schedule supervised capture.
"""Offline operator command inside the release Webapp image. Default behavior is read-only."""
import argparse
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-new-main', action='store_true',
                        help='Link the packaged plugin and select host isolation on a new Main before first use.')
    args = parser.parse_args()
    profile = Path('/opt/data/profiles/main')
    source = Path('/opt/hermes/plugins/liquidaity')
    plugins = profile / 'plugins'
    target = plugins / source.name
    config = profile / 'config.yaml'
    if (not config.is_file() or config.resolve() != config or plugins.resolve() != plugins
            or not (source / 'plugin.yaml').is_file() or not (source / '__init__.py').is_file()):
        parser.error('Expected the packaged plugin and the existing Main configuration in the mounted home.')
    if target.is_symlink() and target.readlink() != source:
        parser.error('Main has a different plugin link. Preserving the existing installation.')
    if target.exists() and not target.is_symlink():
        parser.error('Main has a profile-installed copy. Inspect it separately. No files replaced.')

    os.environ['HERMES_HOME'] = str(profile)
    sys.path.insert(0, '/opt/hermes')
    from hermes_cli.config import get_config_path, load_config_readonly, require_parseable_user_config, set_config_value
    from hermes_cli.plugin_isolation import isolation_mode

    if get_config_path() != config:
        parser.error('Hermes did not select the mounted Main profile.')
    require_parseable_user_config()
    selected = load_config_readonly().get('plugins') or {}
    if source.name not in (selected.get('enabled') or []) or source.name in (selected.get('disabled') or []):
        parser.error('Main must already select the application plugin through the authorized Card setup.')
    if args.prepare_new_main:
        if isolation_mode() != 'host':
            if plugins.exists() and any(child != target for child in plugins.iterdir()):
                parser.error('Other user plugins are installed. Review their isolation before switching Main.')
            set_config_value('plugins.isolation', 'host')
        if isolation_mode() != 'host':
            parser.error('Hermes did not confirm host isolation. No link created.')
        if not target.is_symlink():
            plugins.mkdir(mode=0o700, exist_ok=True)
            target.symlink_to(source, target_is_directory=True)
    if isolation_mode() != 'host' or not target.is_symlink() or target.resolve() != source:
        parser.error('Main needs a profile-local plugin and host isolation before capture can run.')
    print('Main plugin link and host setting verified. Delivery and model execution remain untested.')


if __name__ == '__main__':
    main()
