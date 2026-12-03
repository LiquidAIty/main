# Entity: Project Knowledge Graph
# Relationship: Resolves exact provider-owned subjects for deliberate Work submissions and bounded Project reads.
# Entity: Worker Records
# Relationship: Coordinates subject-linked Work publication with exact subject removal using the existing application database.
"""Project-scoped references to subjects. The providers retain their own identities."""

from contextlib import contextmanager

from app.application_tool_error import ApplicationToolError
from .postgres import connect_postgres


def subject_reference(value):
    if (not isinstance(value, dict) or set(value) != {"authority", "entityId"}
            or value.get("authority") not in {"thinkgraph", "knowgraph"}
            or not isinstance(value.get("entityId"), str) or not 0 < len(value["entityId"]) <= 200
            or value["entityId"].strip() != value["entityId"]):
        raise ApplicationToolError("exact_project_subject_required")
    return value["authority"], value["entityId"]


def read_project_subject(project, reference):
    authority, identifier = subject_reference(reference)
    if authority == "thinkgraph":
        from .engraphis import SERVICE_LOCK
        from .thinkgraph_projection import projection
        with SERVICE_LOCK:
            view = projection(project, identifier)
        edges, start, end, relation = view["edges"], "source", "target", "predicate"
    else:
        from .knowgraph_projection_reads import read_knowgraph_neighborhood
        view = read_knowgraph_neighborhood(project, identifier, 6)
        edges, start, end, relation = view["relationships"], "from", "to", "type"
    subject = next((node for node in view["nodes"] if node["id"] == identifier), None)
    if subject is None:
        raise ApplicationToolError("subject_not_found_in_project")
    incident = [edge for edge in edges if identifier in (edge[start], edge[end])]
    return {"type": "SUBJECT", "id": identifier, "authority": authority, "name": subject["label"],
            "relationships": [{"id": edge["id"], "from": edge[start], "to": edge[end],
                               "relation": edge[relation]} for edge in incident[:3]],
            "relationshipLimit": 3, "coverage": "bounded"}


def lock_subjects(connection, project, authority, *, removing=False):
    # Shared additions can proceed together. Removal waits for published Work
    # and property-linked Knows even when their writers run in different processes.
    sql = ("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))" if removing
           else "SELECT pg_advisory_xact_lock_shared(hashtextextended(%s, 0))")
    connection.execute(sql, ("project-subject:" + authority + ":" + project,))


def require_no_work(connection, project, authority, identifier):
    if connection.execute("""SELECT 1 FROM ag_catalog.agent_records
            WHERE project_id=%s AND record_kind='subject_work' AND details->'subjectRef'->>'authority'=%s
              AND details->'subjectRef'->>'entityId'=%s LIMIT 1""", (project, authority, identifier)).fetchone():
        raise ValueError("entity_has_published_work")


@contextmanager
def removing_subject(project, authority, identifier):
    with connect_postgres(autocommit=False) as connection:
        lock_subjects(connection, project, authority, removing=True)
        require_no_work(connection, project, authority, identifier)
        yield
