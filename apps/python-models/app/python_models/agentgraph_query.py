"""Fixed-query Apache AGE execution for AgentGraph owners."""

# Entity: AgentGraph
# Relationship: Prepares AGE transactions for the connected role and converts fixed parameterized Cypher query results into AgentGraph records.

from __future__ import annotations

import json
from typing import Any

from app.python_models.saved_card_contract import canonical_json


def prepare_agentgraph(cursor: Any) -> None:
    # A restricted service login uses the database owner's session preload.
    # PostgreSQL rejects an explicit LOAD even when the module is already active.
    if cursor.connection.info.parameter_status("is_superuser") == "on":
        cursor.execute("LOAD 'age'")
    cursor.execute("SET LOCAL search_path=ag_catalog,public")


def execute_fixed_agentgraph_query(
    cursor: Any,
    query: str,
    params: dict[str, Any],
    columns: str,
) -> list[dict[str, Any]]:
    # AGE requires the Cypher source to be a SQL literal. Callers select from
    # fixed queries only; runtime values travel through the agtype parameter.
    statement = (
        "SELECT * FROM ag_catalog.cypher('agentgraph', $age$"
        + query
        + "$age$, %s::agtype) AS ("
        + columns
        + ")"
    )
    cursor.execute(statement, (canonical_json(params),))
    rows: list[dict[str, Any]] = []
    for row in cursor.fetchall():
        converted: dict[str, Any] = {}
        for key, value in dict(row).items():
            if value is None:
                converted[key] = None
                continue
            raw = str(value)
            try:
                converted[key] = json.loads(raw)
            except json.JSONDecodeError:
                converted[key] = raw
        rows.append(converted)
    return rows
