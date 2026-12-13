-- Only the explicit empty-database installer runs this foundation.
-- Prisma owns the account tables. The current Project table predates 001.
BEGIN;

CREATE TABLE ag_catalog.projects (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_user_id text NOT NULL,
  name text NOT NULL,
  code text,
  description text,
  status text NOT NULL DEFAULT 'active',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  agent_model text,
  agent_prompt_template text,
  agent_tools jsonb NOT NULL DEFAULT '[]',
  agent_io_schema jsonb NOT NULL DEFAULT '{}',
  agent_temperature real,
  agent_permissions jsonb NOT NULL DEFAULT '{}',
  assist_main_agent_id uuid,
  assist_kg_ingest_agent_id uuid,
  project_type varchar(20) DEFAULT 'agent' CHECK (project_type IN ('assist','agent')),
  active_deck_version_id uuid,
  slug varchar(100),
  runtime_active boolean NOT NULL DEFAULT false
);
CREATE INDEX idx_projects_owner ON ag_catalog.projects(owner_user_id);
CREATE INDEX idx_projects_type ON ag_catalog.projects(project_type);
CREATE INDEX idx_projects_deck_version ON ag_catalog.projects(active_deck_version_id);
CREATE UNIQUE INDEX idx_projects_slug ON ag_catalog.projects(slug);
CREATE UNIQUE INDEX projects_one_runtime_active_per_owner_uidx ON ag_catalog.projects(owner_user_id) WHERE runtime_active = true;
GRANT USAGE ON SCHEMA ag_catalog TO "liquidaity-user";
GRANT SELECT, INSERT, UPDATE, DELETE ON ag_catalog.projects TO "liquidaity-user";
GRANT SELECT, INSERT, UPDATE ON public."User" TO "liquidaity-user";
GRANT SELECT, INSERT, DELETE ON public."Session" TO "liquidaity-user";
GRANT SELECT ON ag_catalog.ag_graph, ag_catalog.ag_label TO "liquidaity-user";

-- The runtime role cannot LOAD libraries. Only future connections for this
-- login and this new database get these settings. No role-wide defaults change.
DO $setup$
BEGIN
  EXECUTE format('ALTER ROLE "liquidaity-user" IN DATABASE %I SET session_preload_libraries = %L',
                 current_database(), 'age');
  EXECUTE format('ALTER ROLE "liquidaity-user" IN DATABASE %I SET search_path = ag_catalog, public',
                 current_database());
END
$setup$;

COMMIT;
