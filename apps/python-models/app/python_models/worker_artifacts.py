"""AgentGraph references to originals in the existing worker tables."""
# Entity: AgentGraph
# Relationship: Indexes worker versions, subjects and inputs in AGE and separates historical and active evidence reads from authored contributions.
# Entity: Worker Records
# Relationship: Resolves subject membership and lists original worker record references without storing their payloads.

from hashlib import sha256
from app.application_tool_error import ApplicationToolError
from .agentgraph_query import execute_fixed_agentgraph_query, prepare_agentgraph as _age
from .canonical_entity_directory import build_canonical_entity_directory
from .postgres import connect_postgres
from psycopg.rows import dict_row


def subject_members(project, subject):
    fields = {"thinkgraph": "engraphisEntityId", "knowgraph": "graphitiEntityId"}
    if not isinstance(subject, dict) or set(subject) != {"authority", "id"}:
        raise ApplicationToolError("worker_exact_subject_required")
    field = fields.get(subject["authority"]) if isinstance(subject["authority"], str) else None
    if not field or not isinstance(subject["id"], str) or not subject["id"]:
        raise ApplicationToolError("worker_exact_subject_required")
    for entry in build_canonical_entity_directory(project)["entities"]:
        if entry.get(field) == subject["id"]:
            return [{"authority": owner, "id": entry[key]} for owner, key in fields.items() if entry.get(key)]
    raise ApplicationToolError("worker_subject_not_in_project")


def _artifact_id(project, deck, card, record, version):
    parts = (project, deck, card, str(record), str(version))
    return "worker:" + sha256("\0".join(parts).encode()).hexdigest()


def index_worker_version(cursor, project, deck, card, row, subject):
    # Two authors can use the same native subject or upstream version concurrently.
    cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"worker-index:{project}:{deck}",))
    _age(cursor)
    execution = row["source_execution"]
    title = row["payload"].get("title")
    args = {
        "project": project, "deck": deck, "card": card, "record": str(row["record_id"]), "version": row["version"],
        "artifact": _artifact_id(project, deck, card, row["record_id"], row["version"]),
        "session": execution["sessionId"], "turn": execution["turnId"], "call": execution["toolCallId"],
        "status": row["status"], "kind": row["record_type"], "date": row["updated_at"].isoformat(),
        "title": title.strip()[:180] if isinstance(title, str) and title.strip() else row["record_type"],
    }
    rows = execute_fixed_agentgraph_query(cursor, """
        MATCH (c:Card {projectId:$project,deckId:$deck,cardId:$card})
        MERGE (a:Artifact {projectId:$project,deckId:$deck,artifactId:$artifact})
        SET a.artifactKind='worker_record', a.ownerCardId=$card,a.recordId=$record,a.version=$version,
            a.recordType=$kind,a.title=$title,a.status=$status,a.recordedAt=$date
        MERGE (c)-[:AUTHORED]->(a)
        MERGE (turn:NativeReference {projectId:$project,deckId:$deck,authority:'hermes',
              cardId:$card,sessionId:$session,turnId:$turn})
        MERGE (turn)-[:PRODUCED_ARTIFACT {toolCallId:$call}]->(a)
        RETURN a.artifactId""", args, "id agtype")
    if len(rows) != 1:
        raise ApplicationToolError("worker_artifact_card_unavailable")
    if subject:
        execute_fixed_agentgraph_query(cursor, """
            MATCH (a:Artifact {projectId:$project,deckId:$deck,artifactId:$artifact})
            MERGE (s:NativeReference {projectId:$project,deckId:$deck,authority:$authority,nativeId:$subject})
            MERGE (a)-[:REFERENCES {role:'subject'}]->(s) RETURN a.artifactId""",
            {**args, "authority":subject["authority"], "subject":subject["id"]}, "id agtype")
    elif row["version"] > 1:
        execute_fixed_agentgraph_query(cursor, """
            MATCH (old:Artifact {projectId:$project,deckId:$deck,artifactId:$previous})-[:REFERENCES {role:'subject'}]->(s:NativeReference)
            MATCH (a:Artifact {projectId:$project,deckId:$deck,artifactId:$artifact})
            MERGE (a)-[:REFERENCES {role:'subject'}]->(s) RETURN a.artifactId""",
            {**args, "previous": _artifact_id(project, deck, card, row["record_id"], row["version"] - 1)}, "id agtype")
    if row.get("source_record_id"):
        # worker.write already resolved the exact upstream record and workflow.
        execute_fixed_agentgraph_query(cursor, """
            MATCH (a:Artifact {projectId:$project,deckId:$deck,artifactId:$artifact})
            MERGE (src:Artifact {projectId:$project,deckId:$deck,artifactId:$input})
            SET src.artifactKind='worker_record',src.ownerCardId=$owner,src.recordId=$source,src.version=$upstream
            MERGE (a)-[:USED]->(src) RETURN a.artifactId""", {**args,
                "input":_artifact_id(project,deck,row["source_card_id"],row["source_record_id"],row["source_version"]),
                "owner":row["source_card_id"],"source":str(row["source_record_id"]),"upstream":row["source_version"]}, "id agtype")


def version_subjects(cursor, project, deck, card, row):
    _age(cursor)
    return execute_fixed_agentgraph_query(cursor, """
        MATCH (a:Artifact {projectId:$project,deckId:$deck,artifactId:$artifact})
              -[:REFERENCES {role:'subject'}]->(s:NativeReference {projectId:$project,deckId:$deck})
        RETURN s.authority,s.nativeId""", {"project":project,"deck":deck,
            "artifact":_artifact_id(project,deck,card,row["record_id"],row["version"])}, "authority agtype, id agtype")


def contribution_activity(project, deck):
    """Current native execution receipts and explicit subject links, without loading Work bodies."""
    params = {"project": project, "deck": deck}
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        _age(cursor)
        latest = execute_fixed_agentgraph_query(cursor, """
            MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes'})
            WHERE t.finishedAt IS NOT NULL
            WITH t ORDER BY t.finishedAt DESC, t.turnId
            WITH t.cardId AS card, collect(t)[0] AS terminal
            RETURN card,terminal.sessionId,terminal.turnId,terminal.outcome""", params,
            "card agtype, session agtype, turn agtype, outcome agtype")
        running = execute_fixed_agentgraph_query(cursor, """
            MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes'})
            WHERE t.startedAt IS NOT NULL AND t.finishedAt IS NULL
            RETURN DISTINCT t.cardId,t.sessionId,t.turnId""", params, "card agtype, session agtype, turn agtype")
        reads = execute_fixed_agentgraph_query(cursor, """
            MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes'})
              -[:USED]->(r:NativeReference {projectId:$project,deckId:$deck,kind:'knowledge_record'})
            WHERE t.startedAt IS NOT NULL
            RETURN DISTINCT t.cardId,t.sessionId,t.turnId,r.authority,r.nativeId""", params,
            "card agtype, session agtype, turn agtype, authority agtype, record agtype")
        works = execute_fixed_agentgraph_query(cursor, """
            MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes'})
              -[:PRODUCED_ARTIFACT]->(a:Artifact {projectId:$project,deckId:$deck,status:'completed'})
              -[:REFERENCES {role:'subject'}]->(s:NativeReference {projectId:$project,deckId:$deck})
            WHERE t.cardId=a.ownerCardId RETURN DISTINCT t.cardId,t.sessionId,t.turnId,s.authority,s.nativeId""",
            params, "card agtype, session agtype, turn agtype, authority agtype, entity agtype")
        files = execute_fixed_agentgraph_query(cursor, """
            MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes'})
              -[:PRODUCED_ARTIFACT]->(f:NativeReference {projectId:$project,deckId:$deck,authority:'codegraph'})
            RETURN DISTINCT t.cardId,t.sessionId,t.turnId,f.nativeId""", params,
            "card agtype, session agtype, turn agtype, file agtype")
        knowledge = execute_fixed_agentgraph_query(cursor, """
            MATCH (t:NativeReference {projectId:$project,deckId:$deck,authority:'hermes'})
              -[e:PRODUCED_ARTIFACT]->(r:NativeReference {projectId:$project,deckId:$deck,kind:'knowledge_record'})
            RETURN DISTINCT t.cardId,t.sessionId,t.turnId,r.authority,r.nativeId,e.role""", params,
            "card agtype, session agtype, turn agtype, authority agtype, record agtype, role agtype")
    active = {(r["card"], r["session"], r["turn"]) for r in running}
    active_reads = [r for r in reads if (r["card"], r["session"], r["turn"]) in active]
    return {"latest": latest, "activeSessions": running, "activeReads": active_reads, "reads": reads, "workSubjects": works,
            "codeFiles": files, "knowledge":knowledge}


def indexed_versions(cursor, project, deck, members, offset, limit, *, card=None, roster=None):
    _age(cursor)
    args = {"project": project, "deck": deck, "card": card, "roster": roster or []}
    # Scope filters precede pagination. A joined subject can match either pointer.
    match = """MATCH (c:Card {projectId:$project,deckId:$deck})-[:AUTHORED]->(a:Artifact {projectId:$project,deckId:$deck,artifactKind:'worker_record',status:'completed'})"""
    conditions = []
    if card:
        conditions.append("c.cardId=$card")
    if roster is not None:
        conditions.append("c.cardId IN $roster")
    if conditions:
        match += " WHERE " + " AND ".join(conditions)
    if members:
        args.update({m["authority"]: m["id"] for m in members})
        match += " MATCH (a)-[:REFERENCES {role:'subject'}]->(m:NativeReference {projectId:$project,deckId:$deck}) WHERE "
        match += " OR ".join(f"(m.authority='{authority}' AND m.nativeId=${authority})"
                             for authority in ("thinkgraph", "knowgraph") if authority in args)
        match += " WITH DISTINCT c,a"
    rows = execute_fixed_agentgraph_query(cursor, match + """
        OPTIONAL MATCH (a)-[:REFERENCES {role:'subject'}]->(s:NativeReference {projectId:$project,deckId:$deck})
        WITH c,a,collect(s.authority+':'+s.nativeId) AS subjects
        RETURN a.recordId,c.cardId,a.version,a.title,a.recordedAt,subjects
        ORDER BY a.recordedAt DESC,a.artifactId""" + f" SKIP {int(offset)} LIMIT {int(limit)}", args,
        "record_id agtype, owner_card_id agtype, version agtype, title agtype, recorded_at agtype, subjects agtype")
    return [{
        "recordId": row["record_id"], "ownerCardId": row["owner_card_id"], "version": row["version"],
        "title": row["title"], "recordedAt": row["recorded_at"],
        "subjects": [dict(zip(("authority", "id"), member.split(":", 1)))
                     for member in row["subjects"] if isinstance(member, str)],
    } for row in rows]
