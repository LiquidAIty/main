-- Existing AgentGraph relationship names used by the worker artifact index.
BEGIN;
SET LOCAL search_path = ag_catalog, public;
DO $migration$
DECLARE label_name text;
BEGIN
  FOREACH label_name IN ARRAY ARRAY['AUTHORED', 'REFERENCES'] LOOP
    IF NOT EXISTS (SELECT 1 FROM ag_catalog.ag_label l JOIN ag_catalog.ag_graph g ON g.graphid=l.graph
                   WHERE g.name='agentgraph' AND l.name=label_name AND l.kind='e') THEN
      PERFORM ag_catalog.create_elabel('agentgraph'::cstring, label_name::cstring);
    END IF;
    IF NOT (has_table_privilege('liquidaity-user', format('agentgraph.%I',label_name), 'SELECT')
        AND has_table_privilege('liquidaity-user', format('agentgraph.%I',label_name), 'INSERT')
        AND has_table_privilege('liquidaity-user', format('agentgraph.%I',label_name), 'UPDATE')) THEN
      EXECUTE format('GRANT SELECT, INSERT, UPDATE ON agentgraph.%I TO "liquidaity-user"', label_name);
    END IF;
    IF NOT has_sequence_privilege('liquidaity-user', format('agentgraph.%I',label_name || '_id_seq'), 'USAGE') THEN
      EXECUTE format('GRANT USAGE ON SEQUENCE agentgraph.%I TO "liquidaity-user"', label_name || '_id_seq');
    END IF;
  END LOOP;
END
$migration$;
COMMIT;
