# Oracle Deployment

Builds application images and checks the packaged gateway and deployment prerequisites.

## Source

- [`deploy/oci/build.py`](../../deploy/oci/build.py)

  Builds the unchanged Hermes base and first-party image targets in dependency order without deploying or copying private runtime state.

- [`deploy/oci/check_gateway.py`](../../deploy/oci/check_gateway.py)

  Boots the packaged Gateway in isolation and checks sign-in, ticket issuance and logout across a native service restart.

- [`deploy/oci/check_projects.py`](../../deploy/oci/check_projects.py)

  Verifies fresh installation, the R6 worker storage upgrade, restart and physical recovery against isolated PostgreSQL/AGE clusters.

## Associated tests

- [`deploy/oci/test_preflight.py`](../../deploy/oci/test_preflight.py)

## Additional implementation files

- [`deploy/oci/health.py`](../../deploy/oci/health.py)
- [`deploy/oci/main_capture.py`](../../deploy/oci/main_capture.py)
- [`deploy/oci/package_release.py`](../../deploy/oci/package_release.py)
- [`deploy/oci/patch_kronos_import.py`](../../deploy/oci/patch_kronos_import.py)
- [`deploy/oci/postgres-recovery.sh`](../../deploy/oci/postgres-recovery.sh)
- [`deploy/oci/preflight.py`](../../deploy/oci/preflight.py)
- [`deploy/oci/smoke.py`](../../deploy/oci/smoke.py)
- [`deploy/oci/test-proxy.mjs`](../../deploy/oci/test-proxy.mjs)

## Related Entities

- [Projects](projects.md) shares [`check_projects.py`](../../deploy/oci/check_projects.py).
- [ThinkGraph](thinkgraph.md) shares [`main_capture.py`](../../deploy/oci/main_capture.py).
- [Trading](trading.md) shares [`check_projects.py`](../../deploy/oci/check_projects.py).
- [Worker Records](worker-records.md) shares [`check_projects.py`](../../deploy/oci/check_projects.py).
