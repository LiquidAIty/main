# Entity: Trading
# Relationship: Identifies Analyst opportunities and reads the retained plans attached to accepted broker orders.

import json
from uuid import NAMESPACE_URL, uuid5

from app.python_models.trading_contract import TradingBoundaryError


def opportunity_id(project, deck, symbol):
    return str(uuid5(NAMESPACE_URL, json.dumps(["analyst-opportunity", project, deck, symbol.upper()])))


def read_executed_plan(cursor, project, deck, workflow_id, evaluation_id):
    cursor.execute("""SELECT a.*, row_to_json(p) AS "primary", row_to_json(h) AS "alternative"
        FROM ag_catalog.trading_assessments a
        JOIN ag_catalog.trading_proposals p ON p.project_id=a.project_id AND p.deck_id=a.deck_id
          AND p.workflow_id=a.workflow_id AND p.proposal_id=a.designer_contribution_id
        JOIN ag_catalog.trading_proposals h ON h.project_id=a.project_id AND h.deck_id=a.deck_id
          AND h.workflow_id=a.workflow_id AND h.proposal_id=a.hedger_contribution_id
        WHERE a.project_id=%s AND a.deck_id=%s AND a.workflow_id=%s AND a.assessment_id=%s""",
        (project, deck, workflow_id, evaluation_id))
    row = cursor.fetchone()
    if not row:
        raise TradingBoundaryError("paper_execution_workflow_unavailable")
    selection = {key: value for key, value in row["content"].items() if key not in {"signedHandoff", "requestHash"}}
    choice = row[selection["choice"]]["proposal"]
    selection.update(runId=str(workflow_id), attemptId=str(evaluation_id), quantExecution=row["source_execution"],
        quantCardId=row["card_id"], quantRevisionId=str(row["card_revision_id"]), evaluatedAt=row["created_at"].isoformat(),
        quantity=int(row["selected_quantity"]), allocationUsd=float(row["allocation_usd"]), riskBudgetUsd=float(row["risk_budget_usd"]),
        instrument=choice["instrument_identifier"], underlying=choice["underlying"], assetClass=choice["asset_class"],
        side="buy" if choice["side"] == "long" else "sell", entryConditions=choice["entry_conditions"],
        exitConditions=choice["exit_conditions"], invalidation=choice["invalidation"], thesis=choice["thesis"],
        candidateBookId=choice["analystForecastId"], sourceReferences=choice["source_references"],
        expiresAt=choice["horizon_end"], proposals={
            stage: {"contributionId": item["proposal_id"], "producerCardId": item["card_id"],
                    "producerRevisionId": item["card_revision_id"], "author": item["source_execution"],
                    "terms": item["proposal"], "contributedAt": item["created_at"], "opportunityId": item["opportunity_id"]}
            for stage in ("primary", "alternative") if (item := row[stage])
        })
    if choice.get("quoteSnapshot") and not selection.get("quoteSnapshot"):
        selection["quoteSnapshot"] = choice["quoteSnapshot"]
    return selection
