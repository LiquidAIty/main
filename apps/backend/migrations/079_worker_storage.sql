-- Provision the existing per-worker table in the ownership transaction.
-- Only a new registered worker can cause DDL. The service cannot create
-- arbitrary objects or call this trigger function as a regular function.
BEGIN;

CREATE FUNCTION ag_catalog.provision_worker_table() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $body$
BEGIN
  IF TG_RELID <> 'ag_catalog.worker_work_ownership'::regclass
     OR NEW.table_name::text !~ '^worker_[0-9a-f]{40}$'
     OR NOT NEW.active OR NEW.schema_version <> 1
     OR NOT EXISTS (
       SELECT FROM ag_catalog.agent_cards c
       JOIN ag_catalog.deck_card_memberships m USING (project_id, deck_id, card_id)
       JOIN ag_catalog.agent_card_revisions r ON r.revision_id = c.current_revision_id
       WHERE c.project_id = NEW.project_id AND c.deck_id = NEW.deck_id AND c.card_id = NEW.card_id
         AND r.enabled AND r.runtime_kind = 'hermes' AND r.runtime_mode = 'delegate'
     ) THEN
    RAISE EXCEPTION 'worker_storage_identity_invalid';
  END IF;

  -- Never reuse or grant access to an object that predated this registration.
  EXECUTE format($ddl$
    CREATE TABLE ag_catalog.%I (
      record_id UUID NOT NULL, version INTEGER NOT NULL CHECK (version > 0),
      project_id UUID NOT NULL CHECK (project_id = %L::uuid),
      deck_id TEXT NOT NULL CHECK (deck_id = %L),
      card_id TEXT NOT NULL CHECK (card_id = %L),
      card_revision_id UUID NOT NULL,
      workflow_id UUID NOT NULL, record_type TEXT NOT NULL CHECK (length(record_type) BETWEEN 1 AND 80),
      status TEXT NOT NULL CHECK (status IN ('working', 'completed', 'failed')),
      source_card_id TEXT, source_record_id UUID, source_version INTEGER,
      source_execution JSONB NOT NULL CHECK (jsonb_typeof(source_execution) = 'object'),
      payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object' AND octet_length(payload::text) <= 32768),
      operation_key TEXT NOT NULL UNIQUE,
      created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      PRIMARY KEY (record_id, version),
      CHECK ((source_card_id IS NULL AND source_record_id IS NULL AND source_version IS NULL)
          OR (source_card_id IS NOT NULL AND source_record_id IS NOT NULL AND source_version IS NOT NULL AND source_version > 0))
    )
  $ddl$, NEW.table_name, NEW.project_id, NEW.deck_id, NEW.card_id);
  EXECUTE format('CREATE INDEX %I ON ag_catalog.%I (workflow_id, updated_at DESC)',
                 NEW.table_name::text || '_workflow', NEW.table_name);
  EXECUTE format('REVOKE ALL ON ag_catalog.%I FROM PUBLIC, "liquidaity-user"', NEW.table_name);
  EXECUTE format('GRANT SELECT, INSERT ON ag_catalog.%I TO "liquidaity-user"', NEW.table_name);
  RETURN NEW;
END
$body$;

REVOKE ALL ON FUNCTION ag_catalog.provision_worker_table() FROM PUBLIC;
CREATE TRIGGER worker_table_on_registration
  AFTER INSERT ON ag_catalog.worker_work_ownership
  FOR EACH ROW WHEN (NEW.storage_kind = 'worker')
  EXECUTE FUNCTION ag_catalog.provision_worker_table();

COMMIT;
