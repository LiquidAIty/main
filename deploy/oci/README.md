# Oracle Docker package

This package prepares the current LiquidAIty owners for one Linux AMD64 host. It does not
provision Oracle, change DNS, log in over SSH, restore data, start a stack or change saved models.
The reported E5.Flex / 1 OCPU / 12 GB host is historical information until the owner audits it.
Build images on the development machine; do not assume that host can efficiently build Hermes,
the UI and the numerical Python dependencies while also serving the application.

## Source save versus runtime data

Keep the existing ThinkGraph demo data. Saving the reviewed source changes to Git is separate
from moving or backing up live runtime state, and no Git staging or commit is performed by this
package. Do not commit live `db/users` SQLite databases or their WAL/SHM siblings, `.env` files,
profile credentials, uploads, caches or generated outputs. Excluding them from a source image
or source save does not delete them. A later, explicitly authorized deployment needs a consistent
backup/restore through each existing owner's supported process, preserving the complete retained
state and identity. No backup, checkpoint, reset, deletion or database migration is performed here.

ShadowBroker, WorldMonitor and Trading-agent activation are deferred. Their source/state is not
deleted. Existing numerical dependencies are retained where the current application imports them.

## Runtime ownership

| Service | Image/command | Private endpoint |
| --- | --- | --- |
| Joomla workspace | Existing private Joomla site with `pkg_projectsite.zip` installed | `127.0.0.1:8087` |
| Hermes Webapp and runtime | Controlled `HermesLatest/Dockerfile` base, inherited s6 entrypoint, `gateway run` | `127.0.0.1:9120` |
| Product API | `backend` target, `node dist/src/main.js` | `127.0.0.1:4000` |
| Python rails | `application-python` target, existing FastAPI app | `127.0.0.1:8003` |
| MCP | Same Python image, existing `app/mcp_host.py` | `127.0.0.1:8765` |
| KnowGraph | Existing service Dockerfile with root build context | `127.0.0.1:8001` |
| WorldView providers | `worldview` target, `worldview-server.mjs` | `127.0.0.1:4174` |
| PostgreSQL/AGE and Neo4j | Existing root `docker-compose.yml` only | Existing loopback mappings |
| Caddy | Caddy image and this `Caddyfile` | Public TCP 80/443 only |

The application containers use Linux host networking to preserve existing loopback-only contracts.
They publish no additional ports. Administrative SSH is a separate, owner-restricted host rule.
Port 9119 is Hermes Dashboard, not the LiquidAIty Webapp. No duplicate Gateway is started.

Hermes keeps its sealed managed interpreter at `/opt/hermes/.venv`. Python rails has its own
CPython 3.11 at `/opt/python311` and its own venv. The build verifies the relocated interpreter's
prefix, shared-library loading, SSL and SQLite inside the actual Hermes Debian base. It never
installs application packages into Hermes's sealed environment. The image preserves
`/opt/liquidaity/HermesLatest -> /opt/hermes` and `/opt/hermes/.hermes -> /opt/data` for the current
automatic ThinkGraph bridge. Rails and Hermes must have matching numeric UID/GID and the same
short native-Linux home mount for the existing authenticated Unix control socket.

The observed base has two SQLite implementations: relocated Python 3.11 uses the pinned shared
SQLite 3.53.4; sealed Hermes CPython 3.14.9 embeds SQLite 3.53.1. The latter is built-in and does
not use `LD_LIBRARY_PATH`. The build checks exact shared 3.53.4, while preserving Hermes's actual
upstream minimum 3.51.3 plus an in-memory FTS5 trigram test. The initial stricter sealed-version
parity assertion failed and was corrected to the upstream contract, not bypassed by modifying
Hermes. SQLite documents the WAL-reset fix in [3.51.3 and later](https://sqlite.org/wal.html#walresetbug);
the observed version difference is not evidence of that vulnerability.

## Build without saved state

From the repository root, with Docker's Linux AMD64 engine:

```sh
python deploy/oci/preflight.py
python deploy/oci/build.py --tag oracle-prep
python deploy/oci/smoke.py --tag oracle-prep
python -m deploy.oci.check_gateway --tag oracle-prep
python -m deploy.oci.check_projects --tag oracle-prep --with-rails
python -m deploy.oci.check_projects --tag oracle-prep --workers --recovery
python deploy/oci/package_release.py --tag oracle-prep
```

`build.py` builds sequentially. It first builds the unchanged controlled Hermes Dockerfile,
then the application targets. It does not start Compose or mount any saved directory. Resume a
completed base with `--skip-hermes-base`, or select one image with `--target backend`,
`application-python`, `hermes-ui`, `worldview`, `knowgraph`, or `proxy-test`.

Use a fresh immutable tag for each candidate. Set `IMAGE_TAG` to that tag for Compose.
The controlled Hermes base follows that choice unless explicitly pinned by the operator.
The Gateway test boots the actual supervisor and configures the built-in sign-in provider
using an ephemeral test credential. It tests anonymous denial, sign-in, both WebSocket ticket
routes, session continuity across restart and logout. It uses an isolated network, a synthetic
public URL and no personal login. The Project test uses a separate temporary PostgreSQL/AGE database.

The private packager writes to a fresh `dist/release/<tag>` directory. It saves just the five
local application images, the Joomla extension ZIP and operator files. It verifies the archived
layer inventory and blob digests, then writes `SHA256SUMS`. Keep partial directories out of use.
Test the bundle on a clean host before distribution. The test image, build base, public
infrastructure images, independent sites and private volumes are outside this archive.
For a staged check, run
`python deploy/oci/smoke.py --tag YOUR_TAG --image knowgraph` or substitute the image
name from the service table. The full check compares selected files in each local image
with this checkout before running the offline import and routing checks. A missing or
different file fails the check. Matching files cover only the listed boundaries.
They do not establish complete reproducibility, live compatibility or tenant isolation.

The canonical LumiBot compatibility artifact is generated by
`python agent-products/lumibot/build.py` inside the image before pip reads the shared requirements.
That script verifies the official input wheel hash and applies the reviewed MCP-2 patch. The
image verifies `lumibot==4.6.48+mcp2.1`, MCP major 2, dependency consistency and core imports.
The same requirements remain the Windows and container authority; there is no Docker-only fallback.

Kronos is a Git submodule: saving root source alone does not capture its existing dirty import
compatibility edit. `patch_kronos_import.py` reproduces only that reviewed three-line import change
inside the copied image source. It accepts the pinned upstream header or the already-patched
working checkout, fails on another header, and leaves all model math unchanged. The helper and
its tests belong to the root source save; no host vendor rewrite or Git mutation is performed.

For the owner-approved CPU-only AMD64 Oracle target, that same venv first installs the official
PyTorch `2.14.0+cpu` CPython 3.11 wheel, with SHA-256
`673dbf5c9bbadfffab7a386b6dd7a0c219f1408a328b7b4e86d0ae551cdafa42`, then the canonical requirements.
This satisfies the unchanged `torch==2.14.0` release constraint. It uses an exact wheel URL, not
a broad extra package index; Windows requirements, LumiBot, API versions and model math remain
unchanged. Build and smoke checks assert the CPU suffix, no CUDA runtime and a CPU tensor operator,
plus `pip check`. The initial standard Linux PyPI build was stopped after it demonstrably selected
multi-gigabyte CUDA dependencies that this CPU host does not need. No production state was touched.

### Build and verify the Joomla workspace

Use the existing workspace dependencies and the reviewed source revision for the release.
The Docker overlay expects a separately managed local Joomla 6.2 site on loopback port 8087.
Preserve its CMS database, site volume and administrator login independently. The overlay does
not provision these. Never use the ephemeral test site for persistent content.

```sh
NX_DAEMON=false NX_ISOLATE_PLUGINS=false npx --no-install nx run nx-joomla:workspace --skip-nx-cache
python deploy/joomla/smoke.py --proxy-tag oracle-prep
sha256sum dist/packages/nx-joomla/workspace/pkg_projectsite.zip
```

Use the proxy test tag built above. The check requires the Joomla 6.2.0 PHP 8.4 Apache and
MariaDB 11.4 images at the digests in the script. It runs entirely on isolated loopback with
temporary filesystems and generated fixture accounts. It checks a fresh install and a repeat
install, compares all package media by hash, then tests the current Caddyfile with the real CMS.
The test covers HTTP delivery. It has no provider accounts, public listener or TLS certificate.

For an authorized rollout, back up the site files and database as a pair, preserve the current ZIP
and proxy configuration, and install the reviewed package through Joomla's extension installer.
Check the direct private workspace before switching Caddy. Verify the public origin afterward.
If verification fails, revert the release routing and recover the matching site snapshot and
extension package. Avoid uninstalling the extension or deleting a site volume during recovery.

The HTTPS Joomla client uses `/product` and `/worldview-native/`. Release builds exclude the local
conversation logs and map credentials. WorldView's server can receive a Google Maps key at runtime.
Browser features that require a separate public map key remain unavailable in these bundles.
Keep the runtime environment file out of Docker build.

Provider code is served by a real Express/Node HTTP server. It uses the existing God’s Eye
handlers and caches and serves only the vendor public assets; there is no Vite source doorway
or production `vite preview`.

## Public routing and authentication

| Browser path | Owner |
| --- | --- |
| `/`, `/agentbuilder`, `/login`, `/signup`, `/tradingui` | Joomla's fixed workspace view for GET and HEAD. The React router reads the original URL in the browser. |
| `/media/com_projectapp/client/…`, `/templates/workspacepaper/shell.css` | Packaged static resources through the same private CMS |
| `/administrator`, `/installation`, `/index.php`, `/configuration.php` | Excluded from the public gateway |
| `/product/*` | Strip `/product`, then Product API; its existing Project/session authorization remains |
| `/worldview-native/*` | Hermes authentication first, then strip the prefix and reach WorldView |
| `/mcp` and `/mcp/*` | OAuth 2.1-protected public MCP resource plus retained signed internal runtime access |
| `/.well-known/oauth-protected-resource*` | MCP protected-resource metadata from the same MCP host |
| Other paths including `/api/ws`, `/api/pty`, `/api/webapp/*`, `/api/auth/ws-ticket` and `/auth/*` | Hermes Webapp |

The Joomla document and asset routes discard the request query and browser credentials.
They suppress CMS cookies on the response. See Caddy's [URI rewrite](https://caddyserver.com/docs/caddyfile/directives/rewrite)
and [proxy header](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#headers)
directives. Only the workspace document is public. The installed Project still requires its own
authorization and the Hermes runtime still requires browser authentication.

**Hosted sign-in in Joomla 1.1.27** uses two existing, independent sessions. First
sign in to the private Webapp with its username. If the Project session is missing,
the same page presents the Project email login and a link to account creation.
Successful sign-in returns to the requested view. A valid empty Project list lets
a new owner enter the workspace. A refusal or outage keeps the workspace closed.
The Project drawer's Sign Out action attempts both revocations. The Project login
also offers a way to leave the Webapp.

These checks do not link the two identities or provision a runtime. A customer
must have their own isolated agent installation and private state. Never distribute
shared Webapp credentials, infer an owner from a username or enable development
bootstrap on a hosted service. Keep the candidate private pending server-side
account mapping, installation routing and full customer isolation tests.

WorldView auth uses Hermes's existing `GET /api/auth/me`. Anonymous/expired logins are refused;
authentication outages fail closed. Successful cookie refresh forwards every `Set-Cookie`
response to the browser. Browser credentials are removed before forwarding to the provider.
The isolated `proxy-test` container verifies routing, anonymous/outage rejection, original POST
bodies and rotated cookies without a model, provider account, Gateway or database.

The retained Hermes configuration must enable its existing public sign-in provider and contain
the intended Webapp settings, for example:

```yaml
webapp:
  enabled: true
  host: 127.0.0.1
  port: 9120
  public_url: https://YOUR_VERIFIED_DOMAIN
```

An external `public_url` engages Hermes authentication even on loopback. Its existing Nous/OIDC
registration and callback must match that URL. Do not inject a static session token into Caddy,
disable authentication, or choose a new identity provider implicitly. Verify authenticated HTTP,
socket tickets, WebSocket upgrades, sign-out and refresh through the final HTTPS origin.

LiquidAIty's public MCP OAuth is a separate Auth0 authorization-server contract. Set the verified HTTPS
resource to `https://<LIQUIDAITY_DOMAIN>/mcp`, use that exact value as the Auth0 audience, require
`liquidaity.main`, and configure the provided client ID declared by the public plugin package. Never place
a client secret in source, the plugin ZIP, or browser code. Hermes browser sign-in tokens are not MCP tokens.

## Runtime inputs and preservation

Copy `env.example` outside the checkout, for example `/etc/liquidaity/liquidaity.env`, mode 0600.
It is a literal Compose interpolation file, not a shell script. Keep the existing database
passwords and MCP signing secret; changing them can invalidate retained identity. Public MCP Auth0
issuer/client settings are required only by the MCP service and remain distinct from Hermes Webapp
authentication. Each service receives an explicit environment allowlist in Compose.
Single-quote credentials containing `$` to prevent Compose interpolation; preflight rejects
unquoted/double-quoted dollar expansion and checks owner-only file permissions on Linux.
Hermes itself receives configured OpenRouter, OpenAI, Anthropic, Gemini and Firecrawl credentials;
passing a key only to Python rails would not authenticate Hermes model/tool calls. The host-path
preflight reads each retained profile's parent/subagent provider and model identifiers and reports
runtime-key presence separately from actual API success. Use the existing Hermes Python for this
optional YAML inspection; it never imports or changes Hermes authentication state. Retained OAuth,
Codex/local-process providers, custom endpoints and profile-local credentials require their own
Linux verification. No key presence authorizes a provider/model switch, and no automatic fallback
is configured by this package.

### Project installation and profile access

The Webapp image reads the same managed directory as Python rails. Supply the
installation's existing `managed/.env` under its private `HERMES_STATE_DIR`. Inside the
containers the path is `/opt/data/managed/.env`. Keep the directory administrator-controlled
and private. Never include it in the source tree, Joomla assets or release archive.
The host-path preflight checks that a nonempty file exists. It does not read the
credential or verify a signature. Confirm the authenticated deck reports
`meta.hermesBound` for the intended owner, Project and deck before testing profile access.

Use a separate installation with an isolated home and provider account for each
customer workload. A profile name alone provides no isolation from its root.
On an explicit profile creation, the default profile creates a missing Main.
Main creates ordinary workers. Both check absence through Hermes before requesting
creation. Opening a Project performs no such writes.

Treat the saved tool selection and the live connection as separate checks. An
operator must supply the profile's existing application MCP connection, including
its profile header and a reference to the managed Project credential. Use Hermes
to test discovery in that exact profile. A disconnected profile can save its Card
and have zero reachable application tools. Webapp readiness alone cannot certify
MCP, the observation hooks or the availability of the selected model.

On fresh profile creation, check the live registration before publishing the team.
Hermes may cache an inactive plugin even if the profile file says it is enabled.
The Card client uses Hermes's native activation for a new selection and checks the
profile socket's live tools and hooks. A request for restart or a missing toolset
is an incomplete installation. Never force a refresh when a Project opens.

**Observation delivery remains a deployment gate.** The native observer requires
both the managed Project credential and the internal process credential. The
default Webapp container does not receive the latter. Registration and a working
MCP tool list can both succeed while graph observation is unavailable. The plugin
already recognizes an operator-provided `LIQUIDAITY_ENV_FILE` in its trusted process.
Keep the internal signing secret out of profile environments, agent-visible files,
browser settings and images. Do not mount the full backend environment. Before
exposure, verify a protected delivery path, a completed turn and scoped graph
readback without letting customer tools read the signing key.

**Memory provider prerequisite.** The Hermes base contains the Holographic catalog
entry. A new home still needs the external provider and its compatible dependencies.
The [catalog revision's package declaration](https://github.com/itpartypattaya/hermes-plugin-holographic/blob/ed73195df846913d34f4aea54335718e56d841fb/pyproject.toml)
lists NumPy and SnowballStemmer. Verify the approved installation through the
[native plugin manager](https://hermesagent.com/docs/user-guide/features/plugins)
and verify a private fact write and read after restart on a test profile. Stop on
a scanner refusal. Do not disable scanning, alter the sealed environment by hand
or copy another person's memory store. A saved provider name proves configuration only.
The clean 1.1.29 test home had no installed Holographic provider and its sealed
interpreter lacked NumPy. The native installer refused the community catalog
release 0.30.0 during its security scan. Keep installation and storage migration
on hold until that review is resolved.

### Project repositories

The packaged Python rails and MCP processes use the same `BUILDER_PROJECT_CODE_ROOT` as the
Product API. The operator prepares **one** authorized checkout under the shared state volume at
`project-code/<canonical Project ID>/<saved projectCodeFolder>` for the signed installation.
The default folder is `workspace`. Keep this mount isolated per installation. Do not mount the
workstation, other customers' repositories or credentials inside it. Opening a Project grants no
checkout, indexing, command execution or write access. Missing bindings and owner mismatches
leave repository reads unavailable. The application source tree is never a substitute.

Git supplies tracked and unignored names from an ordinary checkout with its own `.git` directory.
Python, TypeScript and JavaScript source can supply authored Feature descriptions even when
structural coverage is unverified. Hidden paths, dependency and build directories, symbolic
links and multiply linked files are unsuitable for source previews. The release does not
automatically import a repository or provision an index.

The Python image contains the official [Linux AMD64 portable CBM 0.13.0 release](https://github.com/DeusData/codebase-memory-mcp/releases/tag/v0.13.0).
The build pins the archive digest and copies the license and third-party notices to
`/usr/local/share/doc/codebase-memory-mcp`. The application MCP host uses the existing SDK
connection. It resolves one exact checkout root from a complete provider inventory and rejects
an ambiguous match. The Card receives neither the inventory nor a repository selector.

The provider child receives the authorized checkout as `CBM_ALLOWED_ROOT`. Its native cache
belongs to the same installation's workspace volume at
`.cache/codebase-memory-mcp/<canonical Project ID>/<saved projectCodeFolder>`. Keep that state
private, outside Git and separate from the workstation. The child uses two workers and a
384 MiB in-memory graph budget. This budget does not limit the entire process or guarantee
that a large project will fit. Use host resource controls and measure the target repository.

**Operator prerequisite.** Before starting the MCP host, prepare an authorized Git checkout,
its signed installation and an approved native index under the same service identity. For a
new index use the [official provider procedure](https://github.com/DeusData/codebase-memory-mcp/blob/v0.13.0/README.md)
inside the isolated installation with the exact allowed root, cache and resource environment
returned by `app.python_models.codegraph_repository.provider_environment` for the installed
checkout. Allow the long-lived MCP session to own subsequent Git watching. The release does
not distribute an index, a general indexing grant or a background indexing service.
Verify scoped File records, coverage generation and caller and dependency changes through the
Project before customer use. A ready catalog alone cannot verify those relationships.

Set the audited existing PostgreSQL and Neo4j volume names. The overlay marks them external and
refuses missing volumes. Keep the existing Compose project and identity. Never run `down -v`
or import test fixtures into a retained installation. Restoring production data requires the
owner's authorization. Keep the database owner's credentials separate from the runtime login.

All bind mounts must already exist; `create_host_path: false` prevents a typo from silently
creating an empty replacement. Preserve these authorities and their ownership:

| Variable | Contents |
| --- | --- |
| `HERMES_STATE_DIR` | Entire retained Hermes home, including profiles, sessions, skills, auth, Holographic, plugins and credentials |
| `THINKGRAPH_STATE_DIR` | Current `db/users`, each owner's `engraphis.sqlite` and WAL/SHM siblings |
| `KNOWGRAPH_UPLOAD_DIR` | Retained KnowGraph uploads |
| `WORKSPACE_STATE_DIR` | Existing workspaces, project-code and run-inputs directories under one retained state root |
| `MODEL_CACHE_DIR` | Existing/new model download cache, separate from source and images |
| `WORLDVIEW_CACHE_DIR` | Existing God’s Eye `.gev-cache` |

Hermes and Python services use `HERMES_UID/HERMES_GID` (default 10000). Product API and WorldView
must be able to read/write their mounted workspace/cache paths as the configured service UID.
The image includes current application plugin source in Hermes's existing bundled plugin directory.
An existing profile-installed copy can override that directory: inspect effective plugin paths and
publish only the requested plugin update through its existing owner; never rewrite saved profiles
or delete their plugin state at container startup.

On Docker Desktop, use disposable native Docker volumes for any SQLite runtime test, not writable
Windows/macOS bind mounts of live profiles. The upstream Hermes Docker guide explains the WAL
shared-memory limitation. This package does not mount production state during local tests.

### Main capture host

Run this once for a new private Main after the authorized Card setup has created the
profile and selected the LiquidAIty plugin. Stop that installation's Gateway first.
Use the verified Webapp tag, its own mounted Linux home and the same numeric user
as the service. Keep the existing home backup. No changes are made on workspace open.

```sh
docker run --rm --pull=never --network none --read-only --tmpfs /tmp \
  --user "${HERMES_UID:-10000}:${HERMES_GID:-10000}" --env HOME=/opt/data \
  --mount "type=bind,source=${HERMES_STATE_DIR:?},target=/opt/data" \
  --entrypoint /opt/hermes/.venv/bin/python "local/hermes-ui:${IMAGE_TAG:?}" \
  -B /opt/liquidaity/deploy/oci/main_capture.py --prepare-new-main
```

Run the same command without `--prepare-new-main` for a read-only configuration check.
The command selects `plugins.isolation=host` through Hermes and links the enabled
application plugin from Main's own plugin directory to its image files. The link
tracks the mounted image across upgrades. Existing profile-local copies, conflicting
links and disabled selections are preserved and reported. Inspect existing copies
under their current installation procedure. Do not overwrite a customer plugin.

Hermes keeps [bundled plugins in process](https://hermesagent.com/docs/user-guide/features/plugins#running-plugins-out-of-process-pluginsisolation).
In the bounded session-end worker a bundled Main can list the expected hooks
while failing to schedule capture. Verify the loaded Main uses the separate host
after starting the Gateway. Then check observation authorization, exact source
storage, delivery to the enabled ThinkGraph profile and final settlement separately.
The command does not install providers, create credentials, replay chat or restart
the Gateway. A successful configuration check alone does not establish delivery.

## New database installation

The Product API image includes an explicit command for a new dedicated PostgreSQL 16 database
with Apache AGE 1.6. It has no automatic startup path. The name must match the connected database.
It refuses application tables, existing graphs and a missing or privileged application role.
Use a new database with the existing `postgres` owner and a separate, non-owner
`liquidaity-user` login without administrative rights, role memberships or schema creation
rights. The latter name is referenced by the existing SQL grants. Do not initialize the cluster
with that application login as the PostgreSQL image's initial superuser.

For an authorized first install, supply the owner's temporary connection via the existing
`DATABASE_URL` secret mechanism to this command only. Run it once inside the Product API image
from its default working directory, replacing `NEW_DATABASE_NAME` with the intended name.

```sh
node dist/src/db/initializeEmpty.js --empty-database NEW_DATABASE_NAME
```

The command generates account tables from the packaged Prisma schema. It installs the original
Project structure and prerequisite migrations, then applies the existing backend ledger starting
at 025. It seeds no people, Projects, conversations, graphs of user data or external grants.
The foundation is transactional. Later migrations have their existing individual transactions.
If setup fails, keep the incomplete database offline for diagnosis. Never point this command at
an existing customer's database or retry it as an upgrade. Restore a known-good database or
prepare a new empty target after addressing the failure.

For new installations the installer [sets login defaults for this database only](https://www.postgresql.org/docs/16/sql-alterrole.html).
It asks PostgreSQL to [preload AGE when opening a session](https://www.postgresql.org/docs/16/runtime-config-client.html#GUC-SESSION-PRELOAD-LIBRARIES)
and uses `ag_catalog, public` as the schema search path. The service login cannot create objects
in `ag_catalog`. A restricted login cannot issue a bare [LOAD](https://www.postgresql.org/docs/16/sql-load.html)
even when the module is active. Python rails checks the server-reported connection status before
issuing that command on existing administrator connections. The check does not grant permission
or change any login settings. The new installer never runs against a retained installation.

Supply the restricted application connection to ordinary services. On a migrated database,
startup verifies existing checksums without asking for schema creation privileges. Future
changes that require elevated database rights need a separate owner migration before starting
restricted services. A successful API restart does not verify all Python worker privileges.

Run the following from the checkout root to verify a local image. Replace `YOUR_TAG` with its
exact tag. The test uses the cached AGE image by digest, no host ports and no live volumes.

```sh
python -m deploy.oci.check_projects --tag YOUR_TAG
```

This checks a rolled-back Card operation through the restricted AGE connection, plus actual
signup, login, session expiry, logout, layout persistence and Project authorization
over HTTP. API-only mode creates synthetic Project records and empty deck fixtures.
Add `--with-rails` to create Projects through the real HTTP endpoint, verify the six default Cards
and two wires per Project, edit a deck, reject stale saves and check persistence after restarting
both service containers against the same database. These checks do not establish an isolated
Hermes installation per customer, Joomla identity mapping or a restricted reviewer role.

### Fresh Trading Team

Use the matching Product API, Python rails and Joomla 1.1.29 or matching Hermes Webapp
assets for this chooser. Older APIs can ignore the template field. Keep the existing
installation offline during a coordinated upgrade and verify the returned template,
revision and roster before opening it to users. An older R6 database also needs the
worker storage upgrade below.

In **Projects → New Project**, **Core team** is the default. **Trading Team** creates
13 Cards with five direct Main connections and seven Magnetic worker memberships.
It uses source prompts and new revisions. It copies no saved conversations, customer
settings, credentials, positions or order history. Trader starts with a zero paper
budget, execution disabled and no order permission. A shared profile name does not
authorize reading an installation's portfolio. An unbound Project should show an
unconfigured provider and no account totals.

Run this separate fresh-install rehearsal for the current images. R6 predates the
template, so exercise its upgrade separately.

```sh
python -m deploy.oci.check_projects --tag YOUR_TAG --trading-team --workers --recovery
```

The check creates four synthetic Projects for two owners, verifies the saved Cards and
wires, edits one prompt per Project, denies foreign portfolio reads, checks empty
portfolios and adds a test worker to each team. It repeats readback after restart and
physical restore. It does not provision Hermes profiles, exercise live sessions or
connect to a broker. Keep customers on separate installations until runtime and
session isolation are independently verified. Never share a broker configuration
between customer installations.

### R6 to R7 worker storage upgrade

Under the restricted service login an R6 Project could save the default Cards but failed when
its first ordinary worker needed a table. Migration `079_worker_storage.sql` makes creation
part of registering the worker in the same save transaction. Run this migration under the
existing database owner. Keep the application role separate. Do not give the application
permission to create objects in `ag_catalog`.

Before an authorized upgrade, verify the backup and the R6 ledger, stop writes and keep the
previous application images and matching database together for rollback. Verify the target
connection independently. Use the new Product API image's default working directory with
the temporary owner connection for this step alone. The following invokes the existing
migration runner for 079 on a verified R6 database.

```sh
node -e "const m=require('./dist/src/db/migrations.js'); const {pool}=require('./dist/src/db/pool.js'); m.applyBackendMigrations({only:['079_worker_storage.sql']}).then(rows=>console.log(rows.map(r=>[r.filename,r.applied]))).catch(()=>{process.exitCode=1}).finally(()=>pool.end())"
```

Switch the Product API and Python rails together before resuming writes. Use the service
connection again for normal startup. Never mix the old Python table creator with the new
registration trigger. Existing worker tables remain in place. If an older installation used
a different login, audit existing ownership and permissions separately. The trigger grants
access only to a table that it just created.

Use `python -m deploy.oci.check_projects --tag YOUR_TAG --upgrade-from workspace-1.1.25-r6 --recovery`
to rehearse with local images and synthetic data. The fixture creates the initial Projects on
R6, tests the denied service migration, uses the database owner to upgrade and checks the
new runtime with independent worker records. `--workers` also works on a fresh installation.
Worker writes in this test use synthetic execution identifiers. No live agent runs.

## PostgreSQL and AGE recovery

Use the private release host and the same PostgreSQL 16 / AGE image as the source.
The recovery script uses [PostgreSQL base backups](https://www.postgresql.org/docs/16/app-pgbasebackup.html)
to preserve the cluster, including role definitions, login records, the AGE catalog, graph tables,
access grants and migration checksums. Treat the entire backup as sensitive. Keep it encrypted
on protected storage outside the source and release bundles. The script neither encrypts nor uploads it.

For an authorized backup on a primary with built-in tablespaces, first quiesce application writes
across the services and choose a consistent recovery point for the independent stores. Use a
non-root PostgreSQL OS user. Supply the source through libpq settings including `PGHOST`,
`PGPORT`, `PGUSER`, `PGDATABASE` and private password-file or equivalent authentication.
The account needs a normal connection for the preflight and permission for two replication
connections for the streamed write-ahead log. A fast checkpoint can increase disk activity.
Use a fresh absolute directory with a private parent.

```sh
sh deploy/oci/postgres-recovery.sh backup "$NEW_BACKUP"
sh deploy/oci/postgres-recovery.sh verify "$NEW_BACKUP" "$TRUSTED_DIGEST"
sh deploy/oci/postgres-recovery.sh restore "$NEW_BACKUP" "$TRUSTED_DIGEST" "$NEW_CLUSTER"
```

After the first command, record the returned SHA-256 of the manifest in a separate trusted
location. Supply that value as `TRUSTED_DIGEST` when verifying and restoring. Only recover a
trusted backup. [pg_verifybackup](https://www.postgresql.org/docs/16/app-pgverifybackup.html)
checks files and the required WAL. Its success still requires an actual startup and readback test.
The restore checks both the input and the copy, rejects existing targets and links, and leaves
the original backup untouched. Never start a partially copied directory. The script does not
start a service, change the source volume, or select a new production target.

Keep the restored cluster isolated. A backup can reintroduce authentication sessions or external
grants revoked after capture. Compare revocations against current identity records before routing
traffic. For the tested recovery policy the operator invalidates copied Product API login grants in
`public."Session"` on the isolated restore and requires fresh sign-in. This requires explicit
authorization on real data. Never apply this step to the source. Preserve the backup, user
identities, Hermes conversation history and saved work. Check independent Hermes, Joomla and
external OAuth sessions separately. Reopen each owner's Projects and verify aliases, deck
revisions, permissions, graph relationships and canvas content. Keep the old deployment intact
until the replacement passes. If validation fails, keep the replacement offline and use the
previous known-good deployment only after reconciling writes made since the recovery point.

For the repeatable test, run `python -m deploy.oci.check_projects --tag YOUR_TAG --recovery`
from the repository root. This enables Python rails and exercises normal restart and a separate
restore, using disposable storage and synthetic identities. The test compares 15 table digests
for the default decks and includes worker storage and AGE artifacts when present. It
checks old cookies and fresh logins, rejects a damaged copy and a mismatched manifest, and
verifies the original backup again. The PostgreSQL recovery procedure does not capture Neo4j,
Joomla files or MariaDB, the Wiki, external media, ThinkGraph SQLite files, Hermes homes,
provider accounts, workspace files or repository indexes. Those stores need coordinated backups
and separate recovery checks before a customer deployment.

## Preflight and later deployment

```sh
python deploy/oci/preflight.py --env /etc/liquidaity/liquidaity.env --host-paths
docker compose --env-file /etc/liquidaity/liquidaity.env -f docker-compose.yml -f deploy/oci/compose.docker.yml config --quiet
```

These commands inspect only; they do not deploy. Avoid unredacted `docker compose config`,
`docker inspect` environment dumps and shell tracing because they can expose secrets.
After the owner has audited the host, verified backups/restores and explicitly approved deployment,
the same two Compose files are the start/update definition. Retire the old host services only as
an explicit, exact-target deployment action; do not run both managers on the same ports.
`install.sh` and `update.sh` now refuse the retired host/systemd path without making changes.
The old `systemd/` files are retained historical packaging, not installed by this Docker workflow.

After an authorized startup, run `python deploy/oci/health.py --public https://YOUR_VERIFIED_DOMAIN`.
This checks private HTTP readiness, the public workspace document, CMS isolation and anonymous
denial. The release probe reports MCP source, CBM and Graphiti separately. An isolated
credential-free smoke run can demonstrate OAuth discovery and anonymous denial while reporting
unavailable provider families. It cannot prove a complete production catalog or a model turn.
Required acceptance still includes actual provider access, paid-provider quota, saved-Card prompt,
model and tools, Holographic persistence, graph writes/readback, restart persistence, and remote
browser visual acceptance. OpenRouter was reported present and HTTP-200 locally and is paid;
that does not prove any saved Card model. OpenAI was missing during preparation, so OpenAI-only
features remain unavailable until configured. Never substitute or silently switch saved models.

Before exposing Caddy, verify current Oracle shape/OS/disk/memory, existing listeners and service
owners, volume names, DNS and firewall rules. Historical 1 OCPU/12 GB capacity is not a runtime
capacity result. Keep existing DNS/state unchanged until that audit. Export/import or registry
publication of reviewed images, SSH, database migration and production startup are separate actions.
