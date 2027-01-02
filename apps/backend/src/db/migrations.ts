/**
 * Entity: Application Startup
 * Relationship: Applies the existing required schema ledger and independently attempts optional shared-record storage without making that optional capability a startup prerequisite.
 * Entity: Hermes
 * Relationship: Schedules the forward migration that grants every current saved Main Card the native agentgraph.recover operation.
 */

import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import type { PoolClient } from 'pg';
import { pool } from './pool';

const REQUIRED_MIGRATIONS = [
  '025_async_kanban_card_runs.sql',
  '026_explicit_card_deletion.sql',
  '027_verify_explicit_card_deletion_grants.sql',
  '028_agentgraph_materialized_read.sql',
  '029_child_model_receipt.sql',
  '030_card_script_run_receipt.sql',
  '031_graph_agent_continuity.sql',
  '032_paper_trade_jobs.sql',
  '033_trading_lifecycle_runs.sql',
  // These applied filenames are immutable migration-ledger identities. Their
  // historical wording is retained literally; current runtime fields are Hermes-specific.
  '034_hermes_native_session_authority.sql',
  '035_remove_provider_api_mode_constraint.sql',
  '036_remove_obsolete_card_tool_policy.sql',
  '037_magentic_hermes_execution.sql',
  '038_allow_cancelled_native_run_phase.sql',
  '039_remove_assistant_agent_capability.sql',
  '040_remove_main_script_experiment.sql',
  '041_native_hermes_task_status.sql',
  '047_retire_saved_card_kanban_mode.sql',
  '048_project_worldview_capabilities.sql',
  '049_grant_main_project_worldview_control.sql',
  '050_worldview_layer_origin.sql',
  '051_main_profile_and_hermes_terms.sql',
  '052_grant_main_message_agent.sql',
  '053_rename_hermes_run_fields.sql',
  '054_rename_remaining_hermes_run_aggregates.sql',
  '055_remove_bot_mode_card_tool_grant.sql',
  '056_rename_project_code_folder.sql',
  '057_card_run_selection_and_usage.sql',
  '058_apply_main_policy_and_remove_retired_card_controls.sql',
  '059_enforce_current_hermes_status_and_main_delivery.sql',
  '060_align_main_research_sequence_and_know_identity.sql',
  '061_add_connected_card_introductions.sql',
  '062_trading_forecasts.sql',
  '063_trading_hermes_evidence.sql',
  '064_trading_proposal_evidence.sql',
  '067_trading_position_decision_actions.sql',
  '068_trading_workbench_runs.sql',
  '069_broker_paper_closures.sql',
  '070_trading_workflow_links.sql',
  '071_worker_work_ownership.sql',
  '073_trading_bot_run_contracts.sql',
  '075_trading_pinned_bot_configurations.sql',
  '076_trading_ticker_mandates.sql',
  '077_ticker_qualification_provenance.sql',
  '078_creative_canvas.sql',
  '079_worker_storage.sql',
  '080_trading_saved_candle_lookup.sql',
  '081_grant_main_magnetic_recovery.sql',
] as const;
const OPTIONAL_MIGRATIONS: readonly string[] = [
  '065_optional_agentgraph_records.sql',
  '066_optional_forecast_comparisons.sql',
  '074_worker_artifact_relationships.sql',
];
export const MIGRATION_LOCK = 'liquidaity-backend-migrations';
const POSTGRES_RECOVERY_RETRY_DELAY_MS = 5_000;
const POSTGRES_RECOVERY_RETRY_LIMIT = 18;

type MigrationClient = Pick<PoolClient, 'query' | 'release'>;

export type AppliedBackendMigration = {
  filename: string;
  checksum: string;
  applied: boolean;
  unavailable?: boolean;
};

export type BackendMigrationOptions = {
  client?: MigrationClient;
  migrationsDirectory?: string;
  readMigration?: (filename: string) => Promise<string>;
  only?: readonly string[];
};

function migrationDirectory(): string {
  return path.resolve(process.cwd(), 'migrations');
}

export function migrationBody(filename: string, source: string): string {
  const trimmed = source.trim();
  const leadingEnvelope = /^\s*(?:(?:--[^\r\n]*)(?:\r?\n|$)\s*)*BEGIN;\s*/i;
  if (!leadingEnvelope.test(trimmed) || !/\s*COMMIT;$/i.test(trimmed)) {
    throw new Error(`backend_migration_transaction_envelope_invalid:${filename}`);
  }
  return trimmed.replace(leadingEnvelope, '').replace(/\s*COMMIT;$/i, '');
}

function migrationChecksum(source: string): string {
  return createHash('sha256').update(source, 'utf8').digest('hex');
}

export async function applyBackendMigrations(
  options: BackendMigrationOptions = {},
): Promise<AppliedBackendMigration[]> {
  const declared: readonly string[] = [...REQUIRED_MIGRATIONS, ...OPTIONAL_MIGRATIONS];
  if (options.only?.some(filename => !declared.includes(filename))) {
    throw new Error('backend_migration_not_declared');
  }
  const selected = options.only ? declared.filter(filename => options.only!.includes(filename)) : declared;
  const ownedClient = options.client ? null : await pool.connect();
  const client = options.client ?? ownedClient!;
  const directory = options.migrationsDirectory ?? migrationDirectory();
  const readMigration = options.readMigration
    ?? ((filename: string) => readFile(path.join(directory, filename), 'utf8'));
  const applied: AppliedBackendMigration[] = [];
  let locked = false;

  try {
    await client.query('SELECT pg_advisory_lock(hashtext($1))', [MIGRATION_LOCK]);
    locked = true;
    // PostgreSQL checks schema CREATE even for IF NOT EXISTS. After an owner
    // installs the ledger, the service only needs SELECT to verify its checksums.
    const ledger = await client.query("SELECT to_regclass('ag_catalog.backend_schema_migrations') IS NOT NULL AS present");
    if (!ledger.rows[0]?.present) {
      await client.query(`
        CREATE TABLE IF NOT EXISTS ag_catalog.backend_schema_migrations (
          filename TEXT PRIMARY KEY,
          checksum_sha256 TEXT NOT NULL,
          applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
      `);
    }

    for (const filename of selected) {
      let checksum = '';
      try {
        const source = await readMigration(filename);
        checksum = migrationChecksum(source);
        const existing = await client.query(
          'SELECT checksum_sha256 FROM ag_catalog.backend_schema_migrations WHERE filename=$1',
          [filename],
        );
        if (existing.rows.length > 0) {
          if (String(existing.rows[0]?.checksum_sha256 || '') !== checksum) {
            throw new Error(`backend_migration_checksum_mismatch:${filename}`);
          }
          applied.push({ filename, checksum, applied: false });
          continue;
        }

        await client.query('BEGIN');
        try {
          await client.query(migrationBody(filename, source));
          await client.query(
            'INSERT INTO ag_catalog.backend_schema_migrations (filename, checksum_sha256) VALUES ($1,$2)',
            [filename, checksum],
          );
          await client.query('COMMIT');
        } catch (error) {
          await client.query('ROLLBACK').catch(() => undefined);
          const message = error instanceof Error ? error.message : String(error);
          throw new Error(`backend_migration_failed:${filename}:${message}`, { cause: error });
        }
        applied.push({ filename, checksum, applied: true });
      } catch (error) {
        if (!OPTIONAL_MIGRATIONS.includes(filename)) throw error;
        console.warn(`[BOOT] Optional storage unavailable: ${filename}; ordinary application startup continues.`);
        applied.push({ filename, checksum, applied: false, unavailable: true });
      }
    }
    return applied;
  } finally {
    if (locked) {
      await client.query('SELECT pg_advisory_unlock(hashtext($1))', [MIGRATION_LOCK])
        .catch(() => undefined);
    }
    ownedClient?.release();
  }
}

export async function listenAfterRequiredMigrations<T>(
  listen: () => Promise<T>,
  migrate: () => Promise<unknown> = applyBackendMigrations,
  wait: (milliseconds: number) => Promise<void> = (milliseconds) => new Promise(
    (resolve) => setTimeout(resolve, milliseconds),
  ),
): Promise<T> {
  for (let attempt = 0; ; attempt += 1) {
    try {
      await migrate();
      break;
    } catch (error) {
      const code = String((error as { code?: unknown } | null)?.code || '');
      if (code !== '57P03' || attempt >= POSTGRES_RECOVERY_RETRY_LIMIT) {
        throw error;
      }
      console.warn(
        `[BOOT] PostgreSQL recovery in progress; migration retry ${attempt + 1}/${POSTGRES_RECOVERY_RETRY_LIMIT}`,
      );
      await wait(POSTGRES_RECOVERY_RETRY_DELAY_MS);
    }
  }
  return listen();
}
