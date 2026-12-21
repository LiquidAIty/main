"""PostgreSQL Trade Job, decision, and readback ownership."""

# Entity: Trading
# Relationship: Reads historical Trade Jobs and simulations, records position-management decisions as evidence, and projects actual broker observations.
# Entity: Projects
# Relationship: Checks each paper reader's saved grant and serves the active Trader's snapshot only within the same installed Project and deck.

from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.trading_broker_observation import (
    _unavailable_broker_state,
    lumibot_readiness,
    market_observations,
    read_lumibot_paper_snapshot,
)
from app.python_models.trading_contract import (
    TRADE_ACTIONS,
    TradingBoundaryError,
    normalize_trading_configuration,
    required_trade_text,
    utc_now_text,
)


def require_trading_card(
    cursor: Any,
    project_id: str,
    deck_id: str,
    card_id: str,
) -> dict[str, Any]:
    if not str(card_id or "").strip():
        raise TradingBoundaryError("trading_card_identity_required")
    cursor.execute(
        """
        SELECT card.current_revision_id, revision.runtime_kind, revision.runtime_mode,
               revision.runtime_profile, revision.runtime_extension_config
        FROM ag_catalog.agent_cards AS card
        JOIN ag_catalog.agent_card_revisions AS revision
          ON revision.revision_id = card.current_revision_id
        WHERE card.project_id=%s AND card.deck_id=%s AND card.card_id=%s
        """,
        (project_id, deck_id, card_id),
    )
    row = cursor.fetchone()
    if not row:
        raise TradingBoundaryError("trading_card_not_found")
    if (
        row["runtime_kind"] != "hermes"
        or row["runtime_mode"] != "delegate"
        or not str(row["runtime_profile"] or "").strip()
    ):
        raise TradingBoundaryError("trading_card_hermes_runtime_required")
    result = dict(row)
    extensions = result.get("runtime_extension_config")
    if not isinstance(extensions, dict):
        raise TradingBoundaryError("trading_card_extensions_required")
    configuration = extensions.get("configuration") if isinstance(extensions, dict) else None
    result["configuration"] = normalize_trading_configuration(configuration)
    return result


def record_trade_decision(
    *, project_id: str, deck_id: str, card_id: str, source_execution: dict[str, Any],
    action: str, rationale: str, confidence: Any,
    evidence: Any, missing_terms: Any, idempotency_key: str,
    job_id: str | None = None, subject: str | None = None,
) -> dict[str, Any]:
    normalized_action = str(action or "").strip().upper()
    if normalized_action not in TRADE_ACTIONS:
        raise TradingBoundaryError("trading_decision_action_invalid")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise TradingBoundaryError("trading_decision_confidence_invalid")
    if not isinstance(evidence, list) or len(evidence) > 64 or any(not isinstance(item, dict) for item in evidence):
        raise TradingBoundaryError("trading_decision_evidence_invalid")
    if not isinstance(missing_terms, list) or len(missing_terms) > 32 or any(
        not isinstance(item, str) or not item.strip() for item in missing_terms
    ):
        raise TradingBoundaryError("trading_decision_missing_terms_invalid")
    if job_id is not None and subject is not None:
        raise TradingBoundaryError("trading_decision_choose_job_or_research_subject")
    try:
        normalized_job_id = str(UUID(required_trade_text(job_id, "job_id", 64))) if job_id is not None else None
    except ValueError:
        raise TradingBoundaryError("trading_job_id_invalid") from None
    normalized_subject = required_trade_text(subject, "research_subject", 500) if not normalized_job_id else None
    normalized_rationale = required_trade_text(rationale, "rationale", 8_000)
    normalized_missing = [item.strip() for item in missing_terms]
    try:
        evidence_json = json.dumps(evidence, allow_nan=False)
    except (TypeError, ValueError):
        raise TradingBoundaryError("trading_decision_evidence_invalid") from None
    decision_id = str(uuid4())
    key = required_trade_text(idempotency_key, "idempotency_key", 160)
    with connect_postgres(autocommit=False) as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            card = require_trading_card(cursor, project_id, deck_id, card_id)
            execution = _execution_reference(source_execution, card["runtime_profile"])
            _lock_card(cursor, project_id, deck_id, card_id)
            job = None
            if normalized_job_id:
                cursor.execute(
                    """SELECT * FROM ag_catalog.trading_jobs
                       WHERE job_id=%s AND project_id=%s AND deck_id=%s AND card_id=%s""",
                    (normalized_job_id, project_id, deck_id, card_id),
                )
                job = cursor.fetchone()
                if job is None:
                    raise TradingBoundaryError("trading_job_not_found")
                normalized_subject = job["symbol"]
            cursor.execute(
                """SELECT * FROM ag_catalog.trading_decisions
                   WHERE project_id=%s AND deck_id=%s AND card_id=%s
                     AND job_id IS NOT DISTINCT FROM %s::uuid AND idempotency_key=%s""",
                (project_id, deck_id, card_id, normalized_job_id, key),
            )
            existing = cursor.fetchone()
            if existing:
                expected = {"action": normalized_action, "rationale": normalized_rationale,
                            "confidence": float(confidence), "evidence": evidence,
                            "missing_terms": normalized_missing, "subject": normalized_subject}
                if any(existing[field] != value for field, value in expected.items()):
                    raise TradingBoundaryError("trading_decision_idempotency_conflict")
                return {"job": _public_job(dict(job)) if job else None,
                        "decision": _public_decision(dict(existing))}
            for item in evidence:
                if item.get("backtestId"):
                    try:
                        backtest_id = str(UUID(str(item["backtestId"])))
                    except ValueError:
                        raise TradingBoundaryError("trading_backtest_reference_invalid") from None
                    cursor.execute(
                        """SELECT lifecycle_run_id FROM ag_catalog.trading_lifecycle_runs
                           WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s AND status='completed' AND mode='local_backtest'""",
                        (backtest_id, project_id, deck_id),
                    )
                    if cursor.fetchone() is None:
                        raise TradingBoundaryError("trading_backtest_reference_not_found")
            from app.python_models.trading_evidence import validate_receipt_references
            validate_receipt_references(cursor, project_id, deck_id,
                [item for item in evidence if any(field in item for field in
                 ("forecastId", "proposalId", "assessmentId", "workbenchRunId"))])
            cursor.execute(
                """
                INSERT INTO ag_catalog.trading_decisions (
                  decision_id, job_id, project_id, deck_id, card_id, card_revision_id,
                  source_execution, idempotency_key, action, subject,
                  rationale, confidence, evidence, missing_terms, execution_requested
                ) VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,FALSE)
                RETURNING *
                """,
                (
                    decision_id, normalized_job_id, project_id, deck_id, card_id, card["current_revision_id"],
                    json.dumps(execution), key, normalized_action, normalized_subject,
                    normalized_rationale, float(confidence), evidence_json, json.dumps(normalized_missing),
                ),
            )
            decision = dict(cursor.fetchone())
        connection.commit()
    return {"job": _public_job(job) if job else None, "decision": _public_decision(decision)}


def _lock_card(cursor: Any, project_id: str, deck_id: str, card_id: str) -> None:
    # Serialize evidence writes with the same Card-scoped idempotency key.
    cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                   (json.dumps([project_id, deck_id, card_id]),))


def _execution_reference(value: Any, profile: str) -> dict[str, str]:
    fields = {"runtime", "profile", "sessionId", "turnId", "toolCallId"}
    if (not isinstance(value, dict) or set(value) != fields or value.get("runtime") != "hermes"
            or value.get("profile") != profile or any(not isinstance(value.get(key), str)
                or not value[key].strip() or value[key] != value[key].strip()
                or len(value[key]) > 256 or any(ord(char) < 32 for char in value[key]) for key in fields)):
        raise TradingBoundaryError("trading_hermes_execution_reference_invalid")
    return dict(value)


def _allocation_context(cursor, project_id: str, deck_id: str, card_id: str) -> dict:
    card = require_trading_card(cursor, project_id, deck_id, card_id)
    return {"configuration": card["configuration"],
            "cardRevisionId": str(card["current_revision_id"]),
            "reservedCapitalUsd": 0.}


def read_saved_portfolio_policy(project_id: str, deck_id: str, card_id: str) -> dict:
    from app.python_models.portfolio_policy import normalize_allocation_policy
    from app.python_models.trading_evidence import require_evidence_card

    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        require_evidence_card(cursor, project_id, deck_id, card_id, 'trading.get_state')
        context = _allocation_context(cursor, project_id, deck_id, card_id)
    trading = context['configuration']['trading']
    policy = trading.get('allocationPolicy')
    return {'cardId': card_id, 'cardRevisionId': context['cardRevisionId'], 'policySaved': policy is not None,
            'allocationPolicy': normalize_allocation_policy(policy), 'configuredPaperBudgetUsd': trading.get('paperBudgetUsd'),
            'optionsSizingPercent': trading.get('optionsSizingPercent')}


def _project_paper_snapshot(project_id, deck_id, card_id):
    from app.team_operations import installed_project_scope
    from app.python_models.saved_cards import runtime_matches_project

    # The process-level observer, including its cache, belongs to one installation.
    # Recheck the current owner and grant even when a template reuses a profile.
    scope = installed_project_scope()
    if scope.get("projectId") == project_id and scope.get("deckId") == deck_id:
        with connect_postgres() as db, db.cursor(row_factory=dict_row) as cursor:
            cursor.execute("""SELECT p.owner_user_id FROM ag_catalog.projects p
                JOIN ag_catalog.agent_cards c ON c.project_id=p.id
                JOIN ag_catalog.deck_card_memberships m USING (project_id,deck_id,card_id)
                JOIN ag_catalog.agent_card_revisions r ON r.revision_id=c.current_revision_id
                JOIN ag_catalog.card_capability_grants g ON g.revision_id=r.revision_id
                WHERE p.id=%s AND c.deck_id=%s AND c.card_id=%s AND r.enabled
                  AND r.runtime_profile='trading' AND g.grant_kind='tool' AND g.grant_id='trading.get_state'""",
                (project_id, deck_id, card_id))
            row = cursor.fetchone()
        if row and runtime_matches_project(scope, project_id, deck_id, row["owner_user_id"]):
            return read_lumibot_paper_snapshot()
    return _unavailable_broker_state("provider_unconfigured", "No paper account connected to this Project.")


def _account_summaries(project_id, broker):
    from app.python_models.trading_broker_observation import paper_accounts
    from app.python_models.trading_paper_orders import paper_order_enabled
    if broker["connection"]["status"] != "available":
        return {}
    accounts = broker.get("paperAccounts") if paper_order_enabled(project_id) else None
    return {"paperAccounts": accounts or paper_accounts()}


def read_portfolio_context(*, project_id: str, deck_id: str, card_id: str, include_broker_state: bool = False,
                           shared_reader: bool = False) -> dict:
    """The same saved allocation policy and broker reader, without fetching job charts."""
    from app.python_models.portfolio_policy import allocation_view
    from app.python_models.trading_ticker_lifecycle import portfolio_reserved_capital

    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        if shared_reader:
            from app.python_models.trading_bot_contracts import _trader
            cursor.execute("""SELECT 1 FROM ag_catalog.agent_cards c
                JOIN ag_catalog.deck_card_memberships m USING(project_id,deck_id,card_id)
                JOIN ag_catalog.agent_card_revisions r ON r.revision_id=c.current_revision_id
                JOIN ag_catalog.card_capability_grants g ON g.revision_id=r.revision_id
                WHERE c.project_id=%s AND c.deck_id=%s AND c.card_id=%s AND r.enabled
                  AND r.runtime_kind='hermes' AND g.grant_kind='tool' AND g.grant_id='trading.get_state'""",
                (project_id,deck_id,card_id))
            if not cursor.fetchone():
                raise TradingBoundaryError('portfolio_saved_reader_required')
            card_id=_trader(cursor,project_id,deck_id)
        context = _allocation_context(cursor, project_id, deck_id, card_id)
        cursor.execute("""SELECT r.enabled FROM ag_catalog.agent_cards c
            JOIN ag_catalog.agent_card_revisions r ON r.revision_id=c.current_revision_id
            WHERE c.project_id=%s AND c.deck_id=%s AND c.card_id=%s AND r.revision_id=%s
              AND EXISTS (SELECT 1 FROM ag_catalog.card_capability_grants g
                WHERE g.revision_id=r.revision_id AND g.grant_kind='tool' AND g.grant_id='trading.get_state')""",
            (project_id, deck_id, card_id, context["cardRevisionId"]))
        enabled_card = cursor.fetchone()
        if not enabled_card or enabled_card["enabled"] is not True:
            raise TradingBoundaryError("portfolio_current_enabled_owner_required")
    broker = _project_paper_snapshot(project_id, deck_id, card_id)
    policy = context["configuration"]["trading"].get("allocationPolicy")
    allocation = allocation_view(policy, broker, reserved_capital=portfolio_reserved_capital(project_id,broker))
    allocation["policySaved"] = policy is not None
    result = {"cardId": card_id, "cardRevisionId": context["cardRevisionId"],
            "allocation": allocation, "positions": broker["positions"],
            "connection": broker["connection"], "observedAt": utc_now_text(),
            "executionAuthorized": False}
    if include_broker_state:
        result["portfolio"] = broker["account"]
        result.update(_account_summaries(project_id, broker))
        result["workingOrders"] = _working_orders(broker)
        result["managedExecutions"] = _current_paper_execution_refs(
            project_id, deck_id, card_id, broker["positions"], result["workingOrders"])
    return result


def _working_orders(broker):
    if broker["connection"]["status"] != "available" or "orders" not in broker:
        return None
    terminal = {"filled", "rejected", "canceled", "cancelled", "expired", "replaced"}
    return [order for order in broker["orders"] if str(order.get("status") or "").lower() not in terminal]


def _current_paper_execution_refs(project_id, deck_id, card_id, positions, orders):
    order_keys = [row["clientOrderId"] for row in orders or [] if row.get("clientOrderId")]
    symbols = [row["symbol"] for row in positions if row.get("symbol")]
    if not order_keys and not symbols:
        return []
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT idempotency_key AS "clientOrderId",
            source_execution->>'entryOrderId' AS "entryOrderId",
            lifecycle_run_id::text AS "executionId",
            COALESCE(workflow_id::text, data_provenance->'executedPlan'->>'runId') AS "runId", symbols
          FROM ag_catalog.trading_lifecycle_runs
          WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='broker_paper' AND status='running'
            AND (workflow_id IS NOT NULL OR data_provenance ? 'executedPlan' OR data_provenance ? 'planId'
                 OR lifecycle_events @> '[{"kind":"broker_order_acknowledged","action":"open","entryTerms":{}}]'::jsonb)
            AND (idempotency_key=ANY(%s::text[]) OR symbols ?| %s::text[])
          ORDER BY started_at DESC""", (project_id, deck_id, card_id, order_keys, symbols))
        return cursor.fetchall()


def _read_trading_history(
    project_id: str, deck_id: str, card_id: str,
) -> tuple[
    list[dict[str, Any]], dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]], list[dict[str, Any]], dict[str, Any],
]:
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        allocation_context = _allocation_context(cursor, project_id, deck_id, card_id)
        cursor.execute(
            """
            SELECT * FROM ag_catalog.trading_jobs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s
            ORDER BY updated_at DESC, created_at DESC
            LIMIT 100
            """,
            (project_id, deck_id, card_id),
        )
        jobs = [dict(row) for row in cursor.fetchall()]
        decisions: dict[str, list[dict[str, Any]]] = {str(row["job_id"]): [] for row in jobs}
        interventions: dict[str, list[dict[str, Any]]] = {
            str(row["job_id"]): [] for row in jobs
        }
        cursor.execute(
            """SELECT * FROM ag_catalog.trading_decisions
               WHERE project_id=%s AND deck_id=%s AND card_id=%s AND job_id IS NULL
               ORDER BY created_at DESC LIMIT 100""",
            (project_id, deck_id, card_id),
        )
        research = [_public_decision(dict(row)) for row in cursor.fetchall()]
        if jobs:
            job_ids = [str(row["job_id"]) for row in jobs]
            cursor.execute(
                """
                SELECT decision.* FROM ag_catalog.trading_decisions AS decision
                WHERE decision.job_id = ANY(%s::uuid[])
                ORDER BY decision.created_at DESC
                """,
                (job_ids,),
            )
            for row in cursor.fetchall():
                decisions[str(row["job_id"])].append(_public_decision(dict(row)))
            cursor.execute(
                """
                SELECT * FROM ag_catalog.trading_interventions
                WHERE job_id = ANY(%s::uuid[])
                ORDER BY created_at DESC
                """,
                (job_ids,),
            )
            for row in cursor.fetchall():
                interventions[str(row["job_id"])].append(_public_intervention(dict(row)))
    return jobs, decisions, interventions, research, allocation_context


def _project_public_trading_jobs(
    jobs: list[dict[str, Any]],
    decisions: dict[str, list[dict[str, Any]]],
    interventions: dict[str, list[dict[str, Any]]],
    broker_state: dict[str, Any],
    market_by_symbol: dict[str, dict[str, Any]],
    timeframe: str,
) -> list[dict[str, Any]]:
    account_orders = broker_state["orders"]
    account_positions = broker_state["positions"]
    public_jobs: list[dict[str, Any]] = []
    for row in jobs:
        job_id = str(row["job_id"])
        job_decisions = decisions.get(job_id, [])
        linked_client_order_ids = {
            deterministic_client_order_id(job_id, decision["decisionId"])
            for decision in job_decisions
        }
        linked_orders = [
            order for order in account_orders
            if order.get("clientOrderId") in linked_client_order_ids
        ]
        linked_position = next((
            position for position in account_positions
            if linked_orders and position.get("symbol") == str(row.get("symbol") or "").upper()
        ), None)
        fills = [
            {
                "fillId": f"{order['orderId']}:{order.get('filledAt') or order.get('updatedAt')}",
                "orderId": order["orderId"],
                "side": order.get("side"),
                "quantity": order.get("filledQuantity"),
                "price": order.get("averageFillPrice"),
                "timestamp": order.get("filledAt") or order.get("updatedAt"),
            }
            for order in linked_orders
            if (order.get("filledQuantity") or 0) > 0
            and order.get("averageFillPrice") is not None
        ]
        job_events = [
            {
                "eventId": decision["decisionId"],
                "kind": "decision",
                "source": "hermes",
                "action": decision["action"],
                "summary": decision["rationale"],
                "createdAt": decision["createdAt"],
            }
            for decision in job_decisions
        ] + [
            {
                "eventId": item["interventionId"],
                "kind": "intervention",
                "source": "user",
                "action": item["action"],
                "summary": item["reason"],
                "createdAt": item["createdAt"],
            }
            for item in interventions.get(job_id, [])
        ]
        job_events.sort(key=lambda item: str(item.get("createdAt") or ""), reverse=True)
        symbol = str(row.get("symbol") or "").upper()
        market = market_by_symbol.get(symbol, {
            "status": "not_requested",
            "provider": "alpaca",
            "feed": None,
            "timeframe": timeframe,
            "fetchedAt": None,
            "observedAt": None,
            "freshness": None,
            "currentPrice": None,
            "bars": [],
            "diagnostics": "market evidence is loaded for active and selected jobs only",
        })
        public_jobs.append({
            **_public_job(row),
            "decisions": job_decisions,
            "interventions": interventions.get(job_id, []),
            "market": market,
            "position": linked_position,
            "orders": linked_orders,
            "fills": fills,
            "events": job_events,
            "lifecycle": {
                "status": "broker_observed" if linked_orders else "not_attached",
                "diagnostics": None if linked_orders else (
                    "No deterministic broker order identity is linked to this Trade Job."
                ),
            },
        })
    return public_jobs


def read_trading_state(
    *, project_id: str, deck_id: str, card_id: str,
    timeframe: str = "5Min", selected_job_id: str | None = None,
) -> dict[str, Any]:
    jobs, decisions, interventions, research, allocation_context = (
        _read_trading_history(project_id, deck_id, card_id)
    )
    broker_state = _project_paper_snapshot(project_id, deck_id, card_id)
    market_by_symbol = market_observations(jobs, timeframe, selected_job_id)
    public_jobs = _project_public_trading_jobs(
        jobs, decisions, interventions,
        broker_state, market_by_symbol, timeframe,
    )
    realized = [
        float(row["realized_pnl_usd"])
        for row in jobs
        if row.get("realized_pnl_usd") is not None
    ]
    recorded_realized = sum(realized)
    from app.python_models.portfolio_policy import allocation_view, options_sizing_guidance
    from app.python_models.trading_ticker_lifecycle import portfolio_reserved_capital
    policy = allocation_context["configuration"]["trading"].get("allocationPolicy")
    allocation = allocation_view(policy, broker_state, reserved_capital=portfolio_reserved_capital(project_id,broker_state))
    allocation["policySaved"] = policy is not None
    from app.python_models.trading_paper_orders import reconcile_paper_closures
    closed_trade_ids = reconcile_paper_closures(project_id, deck_id, card_id) if broker_state['connection']['status'] == 'available' else []
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT sum((snapshot->>'realizedPnlBeforeFeesUsd')::numeric) AS realized
            FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='broker_paper' AND status='completed'
              AND jsonb_typeof(snapshot->'realizedPnlBeforeFeesUsd')='number'""", (project_id, deck_id, card_id))
        paper_realized = (cursor.fetchone() or {}).get("realized")
    working_orders = _working_orders(broker_state)
    executions = _current_paper_execution_refs(project_id, deck_id, card_id, broker_state["positions"], working_orders)
    execution_ids = {row["clientOrderId"]: row["executionId"] for row in executions if row.get("executionId")}
    return {
        "cardId": card_id,
        **_account_summaries(project_id, broker_state),
        "paperOnly": True,
        "executionApproved": False,
        "timeframe": timeframe,
        "jobs": public_jobs,
        "researchDecisions": research,
        "allocation": allocation,
        "managedExecutions": executions,
        "newlyClosedPaperTradeIds": closed_trade_ids,
        "optionsSizing": options_sizing_guidance(allocation_context["configuration"]["trading"], broker_state),
        "portfolio": {
            **broker_state["account"],
            "realizedPnlUsd": recorded_realized,
            "recordedRealizedPnlUsd": recorded_realized,
            "paperRealizedBeforeFeesUsd": float(paper_realized) if paper_realized is not None else None,
            "wins": len([value for value in realized if value > 0]),
            "losses": len([value for value in realized if value < 0]),
            "flat": len([value for value in realized if value == 0]),
            "closedTrades": len(realized),
            "equityCurve": broker_state["equityCurve"],
        },
        "positions": broker_state["positions"],
        "workingOrders": [
            {**order, "executionId": execution_ids.get(order["clientOrderId"])} for order in working_orders
        ] if working_orders is not None else None,
        "connection": broker_state["connection"],
        "commands": {
            "exit": {
                "available": False,
                "reason": "Open the paper execution for the exact broker-confirmed position.",
            },
            "cancel": {
                "available": False,
                "reason": "No approved broker cancellation command is registered for this Card.",
            },
        },
        "engine": lumibot_readiness(),
        "observedAt": utc_now_text(),
    }


def _public_job(row: dict[str, Any]) -> dict[str, Any]:
    plan = row.get("plan") if isinstance(row.get("plan"), dict) else json.loads(row.get("plan") or "{}")
    return {
        "jobId": str(row.get("job_id") or ""),
        "symbol": str(row.get("symbol") or ""),
        "assetClass": str(row.get("asset_class") or ""),
        "state": str(row.get("state") or ""),
        "action": row["current_action"] if row.get("current_action") in TRADE_ACTIONS else None,
        "executionState": str(row.get("execution_state") or ""),
        "budgetCeilingUsd": float(row.get("budget_ceiling_usd") or 0),
        "maxLossUsd": float(row.get("max_loss_usd") or 0),
        "realizedPnlUsd": (
            float(row["realized_pnl_usd"]) if row.get("realized_pnl_usd") is not None else None
        ),
        "plan": plan,
        "sourceExecution": row["source_execution"],
        "createdAt": str(row.get("created_at") or ""),
        "updatedAt": str(row.get("updated_at") or ""),
    }


def _public_decision(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "decisionId": str(row.get("decision_id") or ""),
        "jobId": str(row["job_id"]) if row.get("job_id") else None,
        "kind": "trade_job" if row.get("job_id") else "research",
        "subject": str(row.get("subject") or ""),
        "producerCardId": str(row.get("card_id") or ""),
        "cardRevisionId": str(row.get("card_revision_id") or ""),
        "action": row["action"] if row.get("action") in TRADE_ACTIONS else None,
        "rationale": str(row.get("rationale") or ""),
        "confidence": float(row.get("confidence") or 0),
        "evidence": row.get("evidence") or [],
        "missingTerms": row.get("missing_terms") or [],
        "executionRequested": row.get("execution_requested") is True,
        "sourceExecution": row["source_execution"],
        "createdAt": str(row.get("created_at") or ""),
    }


def _public_intervention(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "interventionId": str(row.get("intervention_id") or ""),
        "action": str(row.get("action") or ""),
        "reason": str(row.get("reason") or ""),
        "actor": str(row.get("actor") or ""),
        "createdAt": str(row.get("created_at") or ""),
    }
