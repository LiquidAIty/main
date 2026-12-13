// Entity: Application Startup
// Relationship: Initializes a named empty PostgreSQL/AGE database with Prisma and the existing backend migrations as a separate operator command.
// Entity: Projects
// Relationship: Installs the original Project and Card prerequisites without seeding accounts, Projects, Cards or external grants.

import { execFileSync } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { pool } from './pool';
import { applyBackendMigrations, migrationBody, MIGRATION_LOCK } from './migrations';

const prerequisites = [
  '000_empty_projects.sql',
  '003_create_agentgraph.sql',
  '003_external_identity_main_grant.sql',
  '004_conversation_and_agent_run_ledger.sql',
  '022_relational_agent_domain.sql',
  '024_explicit_card_runtime.sql',
];

// The backend never imports or invokes this command. The release operator
// supplies a separate owner connection for this step on an empty database.
async function initialize() {
  const [, , flag, target, ...extra] = process.argv;
  if (flag !== '--empty-database' || !target || extra.length || /^(postgres|template[01])$/i.test(target)) {
    throw new Error('Specify --empty-database and the exact new database name.');
  }
  const client = await pool.connect();
  try {
    await client.query('SELECT pg_advisory_lock(hashtext($1))', [MIGRATION_LOCK]);
    const { rows: [check] } = await client.query(`
      SELECT current_database() AS name,
        EXISTS (
          SELECT FROM pg_roles r JOIN pg_database d ON d.datname=current_database()
          WHERE r.rolname='liquidaity-user' AND r.rolcanlogin AND NOT r.rolsuper
            AND NOT r.rolcreaterole AND NOT r.rolcreatedb AND NOT r.rolbypassrls
            AND NOT r.rolreplication AND r.oid <> d.datdba AND r.rolname <> current_user
            AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid)
        ) AS separate_role,
        EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE left(n.nspname, 3) <> 'pg_' AND n.nspname <> 'information_schema'
            AND c.relkind IN ('r','p','v','m','f','S')
            AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_class'::regclass
                            AND d.objid=c.oid AND d.deptype='e')) AS occupied`);
    if (check.name !== target || check.occupied) throw new Error('Expected a matching empty database.');
    if (!check.separate_role) throw new Error('A separate unprivileged liquidaity-user login is required.');

    const modules = path.resolve('../../node_modules');
    const accounts = execFileSync(path.join(modules, '.bin/prisma'), [
      'migrate', 'diff', '--from-empty', '--to-schema-datamodel',
      path.join(modules, '.prisma/client/schema.prisma'), '--script',
    ], { encoding: 'utf8', timeout: 30000, stdio: ['ignore', 'pipe', 'pipe'],
      env: { PATH: process.env.PATH, CHECKPOINT_DISABLE: '1' } });
    await client.query('BEGIN');
    await client.query('SET LOCAL search_path = public');
    await client.query('CREATE EXTENSION IF NOT EXISTS age');
    const runtime = await client.query(`
      SELECT has_schema_privilege('liquidaity-user','ag_catalog','CREATE') AS can_create,
             EXISTS (SELECT FROM ag_catalog.ag_graph) AS has_graph`);
    if (runtime.rows[0].can_create || runtime.rows[0].has_graph) throw new Error('Expected an empty restricted AGE installation.');
    await client.query(accounts);
    for (const name of prerequisites) {
      const source = await readFile(path.join('migrations', name), 'utf8');
      await client.query(migrationBody(name, source));
    }
    await client.query('COMMIT');

    const entries = await applyBackendMigrations({ client });
    await client.query(`
      GRANT SELECT ON ag_catalog.backend_schema_migrations, ag_catalog.external_identity_main_grant TO "liquidaity-user";
      GRANT SELECT, INSERT, UPDATE ON ag_catalog.project_creative_canvas,
        ag_catalog.project_worldview_capabilities, ag_catalog.worker_work_ownership TO "liquidaity-user"`);
    console.log('Initialized empty database. Recorded migrations:', entries.filter(e => e.applied).length);
  } finally {
    // Release the outer lock and roll back any unfinished transaction.
    client.release(true);
  }
}

if (require.main === module) {
  initialize().catch((error: unknown) => {
    console.error(error instanceof Error ? error.message : 'Empty database initialization failed.');
    process.exitCode = 1;
  }).finally(() => pool.end());
}
