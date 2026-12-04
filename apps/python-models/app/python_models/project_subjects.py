# Entity: Project Knowledge Graph
# Relationship: Guards exact empty-Entity removal against concurrent evidence writes and existing record references.
from contextlib import contextmanager

from .postgres import connect_postgres


def lock_subjects(connection, project, authority, *, removing=False):
    # Shared additions can proceed together. Removal waits for published Work
    # and property-linked Knows even when their writers run in different processes.
    sql = ("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))" if removing
           else "SELECT pg_advisory_xact_lock_shared(hashtextextended(%s, 0))")
    connection.execute(sql, ("project-subject:" + authority + ":" + project,))


def require_no_work(connection, project, authority, identifier):
    if connection.execute("""SELECT 1 FROM ag_catalog.agent_records
            WHERE project_id=%s AND details->'subjectRef'->>'authority'=%s
              AND details->'subjectRef'->>'entityId'=%s LIMIT 1""", (project, authority, identifier)).fetchone():
        raise ValueError("entity_has_published_work")


@contextmanager
def removing_subject(project, authority, identifier):
    with connect_postgres(autocommit=False) as connection:
        lock_subjects(connection, project, authority, removing=True)
        require_no_work(connection, project, authority, identifier)
        yield
