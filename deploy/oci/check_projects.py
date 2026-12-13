# Entity: Oracle Deployment
# Relationship: Verifies fresh installation, the R6 worker storage upgrade, restart and physical recovery against isolated PostgreSQL/AGE clusters.
# Entity: Projects
# Relationship: Tests independent Project, deck and canvas saves, cross-owner denials, and expired or revoked sessions through the production API.
# Entity: Worker Records
# Relationship: Verifies isolated append-only worker storage and indexed version readback across disconnection, restart and physical recovery.
# Entity: Trading
# Relationship: Checks fresh Trading Team readback, independent revisions and private portfolio access across synthetic owners.
"""From the repository root run python -m deploy.oci.check_projects --tag TAG."""
import argparse
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import re
import secrets
import subprocess
import time

from deploy.joomla.smoke import docker, fixture, ready

AGE = "apache/age@sha256:16aa423d20a31aed36a3313244bf7aa00731325862f20ed584510e381f2feaed"


def sql(database, query):
    result = subprocess.run(["docker", "exec", "-i", database, "psql", "-X", "-v", "ON_ERROR_STOP=1",
                             "-qAt", "-U", "postgres", "-d", "workspace"], input=query,
                            text=True, capture_output=True, timeout=20, check=True)
    return result.stdout.strip()


def install(image, network, owner, target, rejection=None):
    result = subprocess.run(["docker", "run", "--rm", "--pull=never", "--network", network,
                             "--memory=512m", "--cpus=1", "--read-only", "--tmpfs", "/tmp",
                             "--env", "DATABASE_URL", image, "node", "dist/src/db/initializeEmpty.js",
                             "--empty-database", target], env={**os.environ, "DATABASE_URL": owner},
                            capture_output=True, text=True, timeout=90)
    if rejection:
        if result.returncode != 1 or rejection not in result.stderr:
            raise RuntimeError("Initialization should have refused the fixture: " + rejection)
    elif result.returncode or "Initialized empty database" not in result.stdout:
        raise RuntimeError("Could not initialize fixture: " + result.stderr[:250])
    else:
        print(result.stdout.strip())


# API-only mode uses empty deck fixtures. --with-rails uses the real public
# Project creation endpoint and verifies the saved default Card roster and wires.
EXERCISE = r"""
const assert = require('node:assert/strict');
const {createProject} = require('./dist/src/services/projectStore.js');
const {DEFAULT_PROJECT_DECK_ID, isDefaultProjectDeckReadback} = require('./dist/src/decks/defaultProjectDeck.js');
const {pool} = require('./dist/src/db/pool.js');
const first = process.argv[1] === 'first';
const integrated = process.argv[2] === 'integrated';
const withWorkers = process.argv[3] === 'workers';
const workerTables = new Set();
const tradingTeam = process.argv[4] === 'trading';
const freshRevisionIds = new Set(), freshWireIds = new Set();
function checkSeed(deck) {
  if (!tradingTeam) return assert.ok(isDefaultProjectDeckReadback(deck));
  const expected = require('./dist/src/decks/tradingTeam.js').createTradingTeamDeck();
  assert.equal(deck.edges.length,12);
  for (const [i,edge] of deck.edges.entries()) {
    assert.match(edge.id,/^[a-f0-9-]{36}$/);
    expected.edges[i].id = edge.id;
  }
  assert.ok(isDefaultProjectDeckReadback(deck, expected));
}
async function checkTrading(project, deck, cookie, foreign, marker) {
  const team = deck.nodes.filter(n=>n.id!=='card_observer');
  assert.equal(team.length,13);
  for (const node of team) {
    assert.ok(node._cardRevisionId);
    freshRevisionIds.add(node._cardRevisionId);
    assert.equal(node.runtimeOptions.accessMode,'openrouter-api');
    assert.equal(node.runtimeOptions.script,undefined);
    assert.equal(node.runtimeOptions.mcpConnectionIds?.length ?? 0,0);
  }
  for (const edge of deck.edges) if (edge.id!=='observer-link') freshWireIds.add(edge.id);
  const analyst = team.find(n=>n.title==='Analyst');
  assert.ok(analyst.prompt.endsWith('Fixture '+marker));
  const trader = team.find(n=>n.title==='Trader');
  assert.equal(trader.runtimeOptions.configuration.trading.paperBudgetUsd,0);
  assert.equal(trader.runtimeOptions.configuration.trading.executionApproved,false);
  assert.ok(!trader.runtimeOptions.tools.includes('trading.open_paper_order'));
  const path = 'trading/state?' + new URLSearchParams({projectId:project,deckId:deck.id,cardId:trader.id});
  for (const other of foreign) await request(path,404,other.cookie);
  const state = await (await request(path,200,cookie)).json();
  assert.equal(state.connection.status,'provider_unconfigured');
  assert.equal(state.portfolio.cashUsd,null);
  assert.deepEqual(state.jobs,[]);
  assert.deepEqual(state.positions,[]);
  assert.ok(!state.paperAccounts);
  const ownership = await pool.query("SELECT storage_kind FROM ag_catalog.worker_work_ownership " +
    "WHERE project_id=$1 AND deck_id=$2 AND active AND card_id<>'card_observer'",[project,deck.id]);
  assert.deepEqual(ownership.rows.map(r=>r.storage_kind).sort(),
    ['analyst','designer','hedger','quant','trader','worker','worker']);
}
async function checkWorker(project, deckPath, actor, read, marker) {
  const workerId = 'card_observer';
  const wire = {id:'observer-link', source:workerId, target:'card_magentic',
                targetHandle:'bus-in-6', edgeType:'magentic_option'};
  async function write(next) {
    const saved = await read();
    await request(deckPath,200,actor.cookie,'PUT',
      {document:next(saved.deck),expectedRevision:saved.meta.deckRevision});
  }
  async function table(active) {
    const {rows} = await pool.query(
      "SELECT w.active, w.table_name, t.oid, " +
      "has_table_privilege(t.oid, 'SELECT') AND has_table_privilege(t.oid, 'INSERT') AS can_append, " +
      "has_table_privilege(t.oid, 'UPDATE, DELETE, TRUNCATE') AS can_rewrite, " +
      "has_schema_privilege('ag_catalog','CREATE') AS can_create, " +
      "has_function_privilege('ag_catalog.provision_worker_table()', 'EXECUTE') AS can_call " +
      "FROM ag_catalog.worker_work_ownership w JOIN pg_class t ON t.relname=w.table_name " +
      "AND t.relnamespace='ag_catalog'::regnamespace WHERE w.project_id=$1 AND w.deck_id=$2 AND w.card_id=$3",
      [project,DEFAULT_PROJECT_DECK_ID,workerId]);
    assert.equal(rows.length,1);
    const item=rows[0];
    assert.equal(item.active,active);
    assert.ok(item.can_append && !item.can_rewrite && !item.can_create && !item.can_call);
    assert.match(item.table_name,/^worker_[0-9a-f]{40}$/);
    return item;
  }
  if (first || process.argv[1] === 'upgrade') {
    await write(deck => {
      const {provider,accessMode,modelKey,providerModelId} = deck.nodes.find(n=>n.id==='builder').runtimeOptions;
      const worker = {id:workerId,kind:'agent',templateId:'template_assist',title:'Observer',prompt:marker,
        runtime:{kind:'hermes',mode:'delegate',profile:'sample-observer'},
        runtimeOptions:{provider,accessMode,modelKey,providerModelId,tools:['worker.read','worker.write'],skills:[]},
        parentGraphId:null,position:{x:200,y:900}};
      return {...deck,nodes:[...deck.nodes,worker],edges:[...deck.edges,wire]};
    });
    const original = await table(true);
    await write(deck=>({...deck,edges:deck.edges.filter(e=>e.id!==wire.id)}));
    assert.equal((await table(false)).oid,original.oid);
    await write(deck=>({...deck,edges:[...deck.edges,wire]}));
    assert.equal((await table(true)).oid,original.oid);
  }
  const {deck}=await read();
  assert.equal(deck.nodes.length,tradingTeam ? 14 : 7);
  assert.equal(deck.edges.length,tradingTeam ? 13 : 3);
  assert.equal(deck.nodes.find(n=>n.id===workerId).prompt,marker);
  assert.equal(deck.edges.find(e=>e.id===wire.id).source,workerId);
  workerTables.add((await table(true)).table_name);
}
async function request(path, status, cookie, method='GET', body) {
  const headers = {'Content-Type':'application/json'};
  if (cookie) headers.Cookie = cookie;
  const response = await fetch('http://127.0.0.1:4000/api/' + path,
    {method, headers, body: JSON.stringify(body), signal: AbortSignal.timeout(20000)});
  assert.equal(response.status, status, method + ' ' + path + ' returned ' + response.status);
  return response;
}
async function check() {
  await request('auth/start', 403, null, 'POST', {});
  await request('projects', 401);
  if (!first) {
    const [expired,active,revoked] = JSON.parse(process.env.PREVIOUS_SESSIONS);
    await request('projects',401,expired);
    await request('projects',401,revoked);
    await request('projects',process.argv[1] === 'restored' ? 401 : 200,active);
  }
  const accounts = [];
  for (const label of ['alpha','beta','reviewer']) {
    const session = await request(first ? 'auth/signup' : 'auth/login', 200, null, 'POST',
      {email: label + '@example.invalid', password: process.env.TEST_PASSWORD + label});
    const {userId} = await session.json();
    const header = session.headers.getSetCookie()[0];
    for (const flag of ['HttpOnly', 'Secure', 'SameSite=Lax']) assert.ok(header.includes(flag));
    const cookie = header.split(';')[0];
    assert.match(cookie, /^sid=.+/);
    accounts.push({userId,cookie,label});
  }
  assert.equal(new Set(accounts.map(a=>a.userId)).size,3);
  const reviewer = accounts[2];
  assert.deepEqual((await (await request('projects',200,reviewer.cookie)).json()).projects, []);
  for (const [i,actor] of accounts.slice(0,2).entries()) {
    for (const code of ['left','right']) {
      if (first && integrated) {
        const created = await (await request('projects',200,actor.cookie,'POST',
          {name:code, code, ...(tradingTeam ? {template:'trading'} : {})})).json();
        if (tradingTeam) assert.equal(created.template,'trading');
        checkSeed(created.deck);
        assert.ok(created.meta.deckRevision);
      } else if (first) {
        const created = await createProject(code, code, actor.userId);
        await request('projects/'+created.id+'/creative-canvas',404,actor.cookie);
        await pool.query('INSERT INTO ag_catalog.agent_decks ' +
          '(project_id,deck_id,name,document_version,revision,saved_at) VALUES ($1,$2,$3,7,$4,now())',
          [created.id, DEFAULT_PROJECT_DECK_ID, 'Authorization fixture', crypto.randomUUID()]);
      }
      const {rows:[project]} = await pool.query(
        'SELECT id FROM ag_catalog.projects WHERE code=$1 AND owner_user_id=$2', [code,actor.userId]);
      const path = 'projects/' + project.id + '/creative-canvas';
      const name = actor.label+'-'+code;
      if (integrated) {
        const deckPath = 'projects/'+project.id+'/decks/'+DEFAULT_PROJECT_DECK_ID;
        const read = async () => (await request(deckPath,200,actor.cookie)).json();
        const saved = await read();
        assert.equal(saved.meta.hermesBound, false);
        assert.equal(saved.projectId,project.id);
        assert.equal(saved.deck.nodes.filter(n=>!withWorkers || n.id!=='card_observer').length,tradingTeam ? 13 : 6);
        assert.deepEqual(saved.deck.edges.filter(e=>!withWorkers || e.id!=='observer-link')
          .map(e=>e.edgeType).sort(),tradingTeam
            ? [...Array(5).fill('flow'), ...Array(7).fill('magentic_option')] : ['flow','magentic_option']);
        const nodes = saved.deck.nodes.map(n=>tradingTeam && n.title==='Analyst'
          ? {...n,prompt:n.prompt+'\nFixture '+name} : n);
        const change = {document:{...saved.deck, name, nodes},expectedRevision:saved.meta.deckRevision};
        if (first) {
          checkSeed(saved.deck);
          await request(deckPath,200,actor.cookie,'PUT',change);
          await request(deckPath,409,actor.cookie,'PUT',change);
        }
        for (const foreign of [accounts[1-i],reviewer]) {
          await request(deckPath,404,foreign.cookie);
          await request(deckPath,404,foreign.cookie,'PUT',change);
        }
        const reopened = (await read()).deck;
        assert.equal(reopened.name,name);
        if (tradingTeam) await checkTrading(project.id,reopened,actor.cookie,[accounts[1-i],reviewer],name);
        if (withWorkers) await checkWorker(project.id, deckPath, actor, read, name);
      }
      const layout = {frames:[{id:'frame',name,x:0,y:0,width:20,height:20,rotation:0,parentId:null}],
                      wires:[],objects:[]};
      if (first) {
        await request(path,200,actor.cookie,'PUT',{revision:0,layout});
        await request(path,409,actor.cookie,'PUT',{revision:0,layout});
      }
      for (const foreign of [accounts[1-i],reviewer]) {
        await request(path,404,foreign.cookie);
        await request(path,404,foreign.cookie,'PUT',{revision:1,layout});
      }
      for (const ref of [project.id,code]) {
        const saved = await (await request('projects/'+ref+'/creative-canvas',200,actor.cookie)).json();
        assert.equal(saved.revision,1);
        assert.deepEqual(saved.layout, layout);
      }
    }
    const listed = (await (await request('projects',200,actor.cookie)).json()).projects;
    const {rows} = await pool.query('SELECT id FROM ag_catalog.projects WHERE owner_user_id=$1',[actor.userId]);
    assert.equal(listed.length, 2);
    assert.deepEqual(listed.map(p=>p.id).sort(),rows.map(p=>p.id).sort());
  }
  await request('auth/logout',200,reviewer.cookie,'POST',{});
  await request('projects',401,reviewer.cookie);
  require('node:fs').writeFileSync('/tmp/session-test',JSON.stringify(accounts.map(a=>a.cookie)),{mode:0o600});
  console.log(first ? 'Four isolated layouts saved' : 'Four layouts verified, phase ' + process.argv[1]);
  if (tradingTeam) {
    assert.equal(freshRevisionIds.size,52);
    assert.equal(freshWireIds.size,48);
    console.log('Four Trading Teams, 52 distinct Card revisions, 48 wires and four empty portfolios verified');
  } else if (integrated) console.log('Four HTTP Projects, 24 default Cards and eight default wires verified via Python rails');
  if (withWorkers) {
    assert.equal(workerTables.size,4);
    console.log('Verified four independent worker tables, four additional Cards and four additional wires');
  }
}
check().catch(error => {console.error(error.message);process.exitCode=1;}).finally(()=>pool.end());
"""


# Synthetic inputs exercise the granted Python storage functions directly in
# the disposable service. They are not evidence of a model or Hermes turn.
WORKER_RECORDS = r"""
from uuid import UUID
from app.application_tool_error import ApplicationToolError
from app.python_models.postgres import connect_postgres
from app.python_models.worker_records import write_worker_record, read_worker_record, worker_work_page

with connect_postgres() as db:
    owners = db.execute("SELECT project_id::text, deck_id, card_id FROM ag_catalog.worker_work_ownership "
                        "WHERE active AND storage_kind='worker' AND card_id='card_observer' ORDER BY project_id").fetchall()
assert len(owners) == 4
saved = []
for project, deck, card in owners:
    def store(version, previous=None):
        execution = dict(runtime='hermes', profile='sample-observer', sessionId='fixture',
                         turnId='synthetic-test', toolCallId='check-'+str(version))
        return write_worker_record(project, deck, card, execution, str(UUID(project)), 'fixture', 'completed',
                                   {'title': 'Test version '+str(version), 'scope': project},
                                   record=previous, previous_version=version-1 if previous else None)
    if __import__('sys').argv[1] == 'write':
        first = str(store(1)['record_id'])
        assert str(store(1)['record_id']) == first
        assert str(store(2, first)['record_id']) == first
    page = worker_work_page(project, deck, card=card, reader=card)
    revisions = page['records']
    assert sorted(r['version'] for r in revisions) == [1,2]
    assert len({r['recordId'] for r in revisions}) == 1
    record = revisions[0]['recordId']
    saved.append((project, deck, card, record))
    for version in (1,2):
        result = read_worker_record(project, deck, card, record, version=version)
        assert result['payload'] == {'title':'Test version '+str(version),'scope':project}
assert len({s[3] for s in saved}) == 4
for project, deck, card, record in saved:
    for other, _, _, _ in saved:
        if other == project:
            continue
        try:
            read_worker_record(other, deck, card, record, version=1)
        except ApplicationToolError as exc:
            assert str(exc) == 'worker_record_not_found'
        else:
            raise AssertionError('A worker record crossed Projects')
print('Eight versions reopened through AGE, 12 cross-Project record reads rejected')
"""


def fingerprint(db):
    # Use the same quiesced snapshot for every table. Only counts and digests
    # cross the container boundary, including for login and credential records.
    tables = ('public."User"', 'public."Session"', 'ag_catalog.projects', 'ag_catalog.agent_decks',
              'ag_catalog.agent_cards', 'ag_catalog.agent_card_revisions', 'ag_catalog.deck_card_memberships',
              'ag_catalog.deck_prompt_templates', 'ag_catalog.card_capability_grants',
              'ag_catalog.project_creative_canvas', 'ag_catalog.backend_schema_migrations',
              'ag_catalog.worker_work_ownership',
              'agentgraph."Card"', 'agentgraph."FLOW"', 'agentgraph."MAGENTIC_OPTION"')
    workers = sql(db, "SELECT table_name FROM ag_catalog.worker_work_ownership WHERE storage_kind='worker' ORDER BY 1")
    for table in workers.splitlines():
        if not re.fullmatch(r"worker_[0-9a-f]{40}", table):
            raise RuntimeError("Invalid worker relation in fixture")
        tables += ("ag_catalog." + table,)
    if workers:
        tables += ('agentgraph."Artifact"', 'agentgraph."AUTHORED"', 'agentgraph."PRODUCED_ARTIFACT"',
                   'agentgraph."NativeReference"')
    checks = [
        f"""SELECT '{name}', count(*),
            encode(sha256(convert_to(coalesce(string_agg(body, E'\\n' ORDER BY body), ''), 'UTF8')), 'hex')
            FROM (SELECT to_jsonb(t)::text AS body FROM {name} t) rows"""
        for name in tables
    ]
    return sql(db, "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL TIME ZONE 'UTC';\n"
               + " UNION ALL ".join(checks) + " ORDER BY 1; COMMIT;")


@contextmanager
def recovered_cluster(source, password):
    """Run only on the isolated database created below. Do not accept a live container name."""
    if docker("inspect", "--format", "{{.HostConfig.NetworkMode}} {{.HostConfig.AutoRemove}} "
              "{{index .HostConfig.Tmpfs \"/var/lib/postgresql/data\"}}", source) != "none true size=512m":
        raise RuntimeError("Expected an isolated temporary source on tmpfs")
    script = Path(__file__).with_name("postgres-recovery.sh").resolve()
    mount = f"type=bind,source={script},target=/recovery.sh,readonly"
    archive = "/var/lib/postgresql/data/backup"
    before = fingerprint(source)
    started = time.monotonic()
    with fixture(AGE, "container:" + source, "/tmp", PGUSER="postgres", PGHOST="127.0.0.1",
                 PGPASSWORD=password, options=("--user", "postgres", "--mount", mount, "--entrypoint", "sleep"),
                 command=("900",)) as holder:
        def run(*args, reject=None):
            try:
                result = docker("exec", holder, "sh", "/recovery.sh", *args)
            except subprocess.CalledProcessError as error:
                if reject and reject in error.stderr:
                    return
                raise
            if reject:
                raise RuntimeError("Expected backup rejection: " + reject)
            return result

        digest = run("backup", archive)
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise RuntimeError("Missing PostgreSQL backup manifest digest")
        size = docker("exec", holder, "du", "-sb", archive).split()[0]
        print(f"Verified physical backup, {size} bytes in {time.monotonic() - started:.1f}s", flush=True)
        run("backup", archive, reject="must be new")
        run("restore", archive, digest, "/tmp", reject="must be new")
        run("verify", archive, "0"*64, reject="digest mismatch")
        docker("exec", holder, "cp", "-a", archive, "/tmp/damaged")
        docker("exec", holder, "sh", "-ec", "printf '\\n# test change\\n' >> /tmp/damaged/postgresql.conf")
        run("restore", "/tmp/damaged", digest, "/tmp/rejected", reject="postgresql.conf")
        docker("exec", holder, "test", "!", "-e", "/tmp/rejected")
        print("Rejected existing targets, untrusted manifest and damaged copy", flush=True)

        # Revoke the remaining synthetic login after capture. Restoring the earlier
        # point in time must never put its copy of a bearer back into service.
        sql(source, 'DELETE FROM public."Session";')
        if fingerprint(source) == before:
            raise RuntimeError("Missing post-backup revocation control")
        started = time.monotonic()
        options = ("--entrypoint", "sh", "--user", "postgres", "--volumes-from", holder + ":ro")
        command = ("-ec", 'sh /recovery.sh restore "$1" "$2" /tmp/recovered; '
                   'exec postgres -D /tmp/recovered -k /tmp', "sh", archive, digest)
        with fixture(AGE, "none", "/tmp", PGHOST="/tmp", options=options, command=command) as copy:
            ready(copy, "pg_isready", "-q", "-h", "127.0.0.1", "-U", "postgres", "-d", "workspace")
            if fingerprint(copy) != before:
                raise RuntimeError("Restored account, Project, canvas, migration or AGE rows differ")
            print(f"Restored {len(before.splitlines())} matching table digests in {time.monotonic() - started:.1f}s", flush=True)
            # Only the fresh fixture is connected. The offline source and backup
            # still have independent histories. Invalidate copied login grants
            # before any API starts; this leaves the identities and data intact.
            sql(copy, 'DELETE FROM public."Session";')
            yield copy
        run("verify", archive, digest)
        if sql(source, 'SELECT count(*) FROM public."Session"') != "0":
            raise RuntimeError("Restored login traffic reached the source database")


def upgrade_worker_storage(db, image, network, owner, service, ledger):
    # Use the packaged migration owner. An unprivileged service must fail closed
    # on the outstanding migration and must not mark it applied.
    migrate = """
    const {applyBackendMigrations} = require('./dist/src/db/migrations.js');
    const {pool} = require('./dist/src/db/pool.js');
    applyBackendMigrations().then(entries => {
      console.log(entries.filter(entry=>entry.applied).map(entry=>entry.filename).join(','));
    }).catch(err=>{
      console.error(err.cause?.code || err.code || 'migration_error');
      process.exitCode=1;
    }).finally(()=>pool.end());
    """
    def run(url):
        return subprocess.run(["docker","run","--rm","--pull=never","--network",network,
                               "--memory=512m","--cpus=1","--read-only","--tmpfs","/tmp",
                               "--env","DATABASE_URL",image,"node","-e",migrate], text=True, capture_output=True,
                              env={**os.environ,"DATABASE_URL":url}, timeout=60)

    before = fingerprint(db)
    previous = sql(db, ledger)
    denied = run(service)
    if not denied.returncode or '42501' not in denied.stderr or fingerprint(db) != before:
        raise RuntimeError("The service must not install database owner changes")
    update = run(owner)
    if update.returncode or update.stdout.strip() != "079_worker_storage.sql":
        raise RuntimeError("Expected the R6 baseline and only the worker storage migration")
    migrated = sql(db, ledger)
    additions = set(migrated.splitlines()) - set(previous.splitlines())
    if len(additions) != 1 or len(migrated.splitlines()) != len(previous.splitlines()) + 1:
        raise RuntimeError("Upgrade changed earlier migration history")
    def business_rows(data):
        return [line for line in data.splitlines() if not line.startswith('ag_catalog.backend_schema_migrations|')]
    if business_rows(fingerprint(db)) != business_rows(before):
        raise RuntimeError("Upgrade changed existing data")
    repeat = run(service)
    if repeat.returncode or repeat.stdout.strip() or sql(db, ledger) != migrated:
        raise RuntimeError("Service could not read back the upgrade without writing")
    print("Upgraded only 079 under the owner, prior migration checksums and application rows unchanged", flush=True)
    return migrated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--with-rails", action="store_true", help="Create Projects through the installed API and Python images")
    parser.add_argument("--recovery", action="store_true", help="Also restore the integrated Projects in a second cluster")
    parser.add_argument("--workers", action="store_true", help="Exercise ordinary blue worker storage in each Project")
    creation = parser.add_mutually_exclusive_group()
    creation.add_argument("--trading-team", action="store_true", help="Use the research template for the four Projects")
    creation.add_argument("--upgrade-from", help="First create the four Projects using this older R6 image tag")
    args = parser.parse_args()
    if args.upgrade_from is not None:
        args.workers = True
    if args.recovery or args.workers or args.trading_team:
        args.with_rails = True
    tag = args.tag
    if args.upgrade_from == "" or not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", value)
                                         for value in (tag, args.upgrade_from or tag)):
        parser.error("Invalid image tag")
    image = "local/product-api:" + tag
    initial = "local/product-api:" + (args.upgrade_from or tag)
    admin, password, account = (secrets.token_hex(24) for _ in range(3))
    with fixture(AGE, "none", "/var/lib/postgresql/data", POSTGRES_DB="workspace",
                 POSTGRES_USER="postgres", POSTGRES_PASSWORD=admin) as db:
        ready(db, "pg_isready", "-q", "-h", "127.0.0.1", "-U", "postgres", "-d", "workspace")
        net = "container:" + db
        owner = f"postgresql://postgres:{admin}@127.0.0.1:5432/workspace"
        service = f"postgresql://liquidaity-user:{password}@127.0.0.1:5432/workspace"
        install(initial, net, owner, "another", "matching empty database")
        install(initial, net, owner, "workspace", "separate unprivileged")
        sql(db, f"""CREATE ROLE "liquidaity-user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD '{password}';""")
        install(initial, net, owner, "workspace")
        if sql(db, "SELECT has_schema_privilege('liquidaity-user','ag_catalog','CREATE')") != "f":
            raise RuntimeError("Runtime has schema creation access")
        graph = docker("exec", db, "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-U", "liquidaity-user",
                       "-d", "workspace", "-c", """BEGIN;
                       SELECT * FROM ag_catalog.cypher('agentgraph',
                         $$ MERGE (c:Card {cardId:'probe'}) RETURN count(c) $$) AS (n agtype);
                       ROLLBACK;""")
        if graph != "1":
            raise RuntimeError("The restricted service account could not use AGE")
        ledger = "SELECT filename, checksum_sha256, applied_at FROM ag_catalog.backend_schema_migrations ORDER BY 1"
        installed = sql(db, ledger)
        if not installed:
            raise RuntimeError("No migrations recorded")
        def exercise(database, phase, previous=""):
            net = "container:" + database
            baseline = phase == "first" and bool(args.upgrade_from)
            with_workers = args.workers and not baseline
            active_tag = args.upgrade_from if baseline else tag
            with ExitStack() as stack:
                settings = dict(DATABASE_URL=service, LIQUIDAITY_INTERNAL_MCP_SECRET=secrets.token_hex(32),
                                PYTHON_RAILS_URL="http://127.0.0.1:8003", MAIN_BACKEND_URL="http://127.0.0.1:4000")
                app = stack.enter_context(fixture(initial if baseline else image, net, "/tmp", TEST_PASSWORD=account, PREVIOUS_SESSIONS=previous, **settings,
                                                  options=("--read-only",), CORS_ALLOWED_ORIGINS="https://test.invalid"))
                ready(app, "node", "-e", "fetch('http://127.0.0.1:4000/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))")
                if args.with_rails:
                    rails = stack.enter_context(fixture("local/python-rails:" + active_tag, net, "/tmp", **settings,
                                                options=("--read-only", "--tmpfs", "/opt/data:uid=10000,gid=10000,mode=0700"),
                                                HOME="/tmp", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
                                                LUMIBOT_PAPER_RSI_ENABLED="0"))
                    ready(app, "node", "-e", "fetch('http://127.0.0.1:8003/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))")
                checked = subprocess.run(["docker", "exec", app, "node", "-e", EXERCISE, phase,
                                          "integrated" if args.with_rails else "api-only",
                                          "workers" if with_workers else "default",
                                          "trading" if args.trading_team else "core"],
                                         text=True, capture_output=True, timeout=120)
                if checked.returncode:
                    raise RuntimeError("Project check failed: " + checked.stderr[:240])
                print(checked.stdout.strip(), flush=True)
                if with_workers:
                    worker = subprocess.run(["docker","exec","--workdir","/opt/liquidaity/apps/python-models",rails,
                                             "/opt/liquidaity/apps/python-models/.venv/bin/python","-B","-c",
                                             WORKER_RECORDS, "write" if phase in ("first","upgrade") else "read"],
                                            text=True, capture_output=True, timeout=45)
                    if worker.returncode:
                        raise RuntimeError("Worker storage check failed: " + worker.stderr[-680:])
                    print(worker.stdout.strip(), flush=True)
                sessions = docker("exec", app, "cat", "/tmp/session-test")
                sql(database, """UPDATE public."Session" SET "createdAt"=now()-interval '31 days'
                           WHERE "userId"=(SELECT id FROM public."User" WHERE email='alpha@example.invalid');""")
                docker("exec", app, "node", "-e", """
                  const cookie = require('node:fs').readFileSync('/tmp/session-test','utf8');
                  const expired = JSON.parse(cookie)[0];
                  fetch('http://127.0.0.1:4000/api/projects',{headers:{cookie:expired}})
                    .then(response => require('node:assert/strict').equal(response.status,401));
                """)
            if sql(database, ledger) != installed:
                raise RuntimeError("Restart changed migration history")
            return sessions

        previous = exercise(db, "first")
        install(image, net, owner, "workspace", "matching empty database")
        if args.upgrade_from:
            installed = upgrade_worker_storage(db, image, net, owner, service, ledger)
            previous = exercise(db, "upgrade", previous)
        saved = exercise(db, "second", previous)
        if args.recovery:
            with recovered_cluster(db, admin) as recovered:
                exercise(recovered, "restored", saved)
                print("Previous cookies rejected and all restored accounts reauthenticated")
        print("Verified unchanged ledger:", len(installed.splitlines()), "migrations")


if __name__ == "__main__":
    main()
