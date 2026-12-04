# Entity: Trading
# Relationship: Pins Quant’s qualified strategy or portfolio and retains Trader’s dated paper allocation and renewal in one versioned contract.

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from uuid import uuid4
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_evidence import identity, require_evidence_card


READ = "trading.read_bot_contracts"
WRITE = "trading.manage_bot_contract"


def _role(cursor, project, deck, card, tool):
    authority = require_evidence_card(cursor, project, deck, card, tool)
    if authority["runtime_profile"] not in {"quant-analyst", "trading"}:
        raise TradingBoundaryError("bot_contract_requires_quant_or_trader")
    return authority


def _trader(cursor, project, deck):
    cursor.execute("""SELECT c.card_id FROM ag_catalog.agent_cards c
        JOIN ag_catalog.agent_card_revisions r ON r.revision_id=c.current_revision_id
        JOIN ag_catalog.deck_card_memberships m
          ON (m.project_id,m.deck_id,m.card_id)=(c.project_id,c.deck_id,c.card_id)
        WHERE c.project_id=%s AND c.deck_id=%s AND r.enabled AND r.runtime_kind='hermes'
          AND r.runtime_mode='delegate' AND r.runtime_profile='trading'""", (project, deck))
    cards = cursor.fetchall()
    if len(cards) != 1:
        raise TradingBoundaryError("bot_contract_trader_unavailable")
    return cards[0]["card_id"]


def _evidence(cursor, project, deck, run_id):
    from app.python_models.trading_workbench_runs import read_run

    run = read_run(cursor, project, deck, run_id)
    config = run["configuration"]
    if (run["status"] != "completed" or config.get("bot") != "rsi_mean_reversion"
            or config.get("timeframe") != "1Day"):
        raise TradingBoundaryError("bot_contract_completed_rsi_workbench_run_required")
    windows = []
    for slot in run["slots"]:
        if not slot["slot"].startswith("bot@"):
            continue
        simulation = slot["simulationSummary"]
        if simulation.get("brokerOrdersSubmitted") is not False:
            raise TradingBoundaryError("bot_contract_backtest_receipt_invalid")
        replay = simulation["baseline"]
        windows.append({
            "start": simulation["start"], "endExclusive": simulation["endExclusive"],
            "fills": replay["fills"], "metrics": replay["metrics"], "costs": replay["costs"],
            "orderTypes": replay["orderTypes"],
        })
    if not windows:
        raise TradingBoundaryError("bot_contract_no_backtest_windows")
    return {"workbenchRunId": run["workbenchRunId"], "symbol": config["symbol"],
            "bot": config["bot"], "windows": windows}


def pinned_validation(study, events, solution_id):
    from app.python_models.forecast_components import active_forecast_model
    from app.python_models.indicator_bot_rules import archived_daily_strategy
    from app.python_models.quant_study_policy import study_comparisons

    receipt = next((item for item in events if item['id'] == solution_id), None)
    definition = study['definition']
    holdout = (definition.get('evolution') or {}).get('validationStart')
    search = study.get('search', {})
    genome = (receipt or {}).get('genome') or {}
    clock=(receipt or {}).get('clock',{})
    def session(stamp):
        return datetime.fromisoformat(stamp).astimezone(ZoneInfo('America/New_York')).date().isoformat() if stamp else None
    if (not receipt or definition.get('countProfile') != 'profit16' or not holdout
            or receipt.get('status') != 'completed' or receipt.get('phase') != 'validation'
            or genome.get('id') not in search.get('frozen', ())
            or session(clock.get('start')) != holdout
            or session(clock.get('end')) != definition['last']
            or not search.get('generations') or search['generations'][-1]['train_end'] >= holdout
            or not study_comparisons(study, events)[solution_id]['eligibleForValidation']):
        raise TradingBoundaryError('bot_contract_requires_profitable_frozen_validation_receipt')
    portfolio = bool(study.get('portfolio'))
    if portfolio:
        members = [dict(constituentId=member['receiptId'], symbol=member['ticker'], weight=member['weight'],
                        strategy=member['config'], policy=member['policy'], sourceStudy=member.get('sourceStudy'))
                   for member in genome['members']]
    else:
        members = [dict(constituentId=receipt['id'], symbol=definition['ticker'], weight=1.,
                        strategy=genome['strategy'], policy=genome['policy'])]
    if (any(archived_daily_strategy(member['strategy'].get('bot'),member['strategy'].get('settings',{}).get('strategy')) for member in members)
            or any(not active_forecast_model(model) for roster in study['models'].values() for model in roster)):
        raise TradingBoundaryError('bot_contract_archived_component')
    profile=study.get('studiedProfile',{})
    reference_period=profile.get('period')
    reference_markets={account['ticker'] for account in profile.get('accounts',())}
    symbols=sorted({member['symbol'] for member in members})
    previously_used=bool(reference_period and holdout<=reference_period[-1] and reference_markets.intersection(symbols))
    return dict(solutionId=solution_id, configurationId=genome['id'],
                kind='portfolio' if portfolio else 'frogtrader', timeframe=definition['timeframe'],
                symbols=symbols,constituents=members,
                models=study['models'], recipes=profile.get('recipes',{}),
                evidenceReference=study.get('forecastInputReference',study['reference']),
                riskLimits=definition['limits'], execution=study['strategy'],
                validation=dict(first=holdout,last=definition['last'],metrics=receipt['metrics'],
                                previouslyUsedForProfit16=previously_used))


def _optimized_evidence(cursor, project, deck, quant, run_id, solution_id):
    from app.python_models.quant_count_studies import FORMAT

    cursor.execute("""SELECT data_provenance,lifecycle_events FROM ag_catalog.trading_lifecycle_runs
        WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s AND card_id=%s AND mode='workbench'
          AND status='completed' AND data_provenance->>'format'=%s""", (run_id, project, deck, quant, FORMAT))
    row = cursor.fetchone()
    if not row:
        raise TradingBoundaryError('bot_contract_completed_quant_study_required')
    return pinned_validation(row['data_provenance'], row['lifecycle_events'], solution_id)


def pinned_count_fit(configuration, member, handoff):
    policy=member['policy']
    required=set(configuration['models']['directional'])-set(policy.get('omit',()))
    supplied={row['component']:row for row in handoff['forecastConfigurations']}
    if set(supplied)!=required or len(supplied)!=len(handoff['forecastConfigurations']):
        raise TradingBoundaryError('paper_fit_does_not_match_pinned_roster')
    for model,row in supplied.items():
        criterion=row['initialFit']['criterion']
        if (row['modelRecipe']!=configuration['recipes'].get(model) or row['timeframe']!=configuration['timeframe']
                or row['horizon']!=1 or criterion.get('fitWindow')!=policy.get('fit_window',30)
                or criterion.get('fitHalfLife')!=policy.get('half_life',15.)):
            raise TradingBoundaryError('paper_fit_does_not_match_pinned_forecast_settings')
    thresholds=handoff['countThresholdSettings']
    if thresholds['pyramid']['mode']!='raw':
        raise TradingBoundaryError('paper_fit_does_not_match_raw_pyramid_policy')
    return {**handoff,'countManagement':dict(entry=False,exit=False,pyramid=policy.get('pyramid_strength',1.)>0)}


def _contract_evidence(cursor, project, deck, row):
    pinned = row.get('pinned_configuration')
    if pinned is not None:
        return {'workbenchRunId': str(row['workbench_run_id']), 'configuration': pinned}
    return _evidence(cursor, project, deck, str(row['workbench_run_id']))


def contract_constituent(contract, symbol, constituent_id=None):
    pinned = contract.get('pinned_configuration')
    if pinned is None:
        if constituent_id is not None:
            raise TradingBoundaryError('bot_contract_constituent_mismatch')
        return None
    matches = [member for member in pinned['constituents'] if member['symbol'] == symbol
               and (constituent_id is None or member['constituentId'] == constituent_id)]
    if len(matches) != 1:
        raise TradingBoundaryError('bot_contract_exact_constituent_required')
    return matches[0]


def _latest(cursor, project, deck, contract_id):
    cursor.execute("""SELECT * FROM ag_catalog.trading_bot_run_contracts
        WHERE project_id=%s AND deck_id=%s AND contract_id=%s ORDER BY revision DESC LIMIT 1""",
        (project, deck, identity(contract_id)))
    row = cursor.fetchone()
    if row is None:
        raise TradingBoundaryError("bot_contract_not_found")
    return row


def _public(row):
    now = datetime.now(timezone.utc)
    result = {
        "contractId": str(row["contract_id"]), "revision": row["revision"],
        "workbenchRunId": str(row["workbench_run_id"]), "traderCardId": row["trader_card_id"],
        "decisionCardId": row["decision_card_id"], "decision": row["decision"], "criteria": row["criteria"],
        "qualification": row["qualification"], "activationMode": row["activation_mode"], "state": row["state"],
        "capitalPercent": float(row["capital_percent"]) if row["capital_percent"] is not None else None,
        "reviewAt": row["review_at"].isoformat() if row["review_at"] else None,
        "expiresAt": row["expires_at"].isoformat() if row["expires_at"] else None,
        "reviewDue": bool(row["review_at"] and row["review_at"] <= now),
        "paperOnly": True,
    }
    if row.get('pinned_configuration') is not None:
        result['pinnedConfiguration'] = row['pinned_configuration']
    return result


def read_bot_contracts(project, deck, card, contract_id=None):
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _role(cursor, project, deck, card, READ)
        trader = card if authority["runtime_profile"] == "trading" else _trader(cursor, project, deck)
        if contract_id:
            row = _latest(cursor, project, deck, contract_id)
            if row["trader_card_id"] != trader:
                raise TradingBoundaryError("bot_contract_trader_scope_mismatch")
            return {"contract": _public(row),
                    "backtest": _contract_evidence(cursor, project, deck, row)}
        cursor.execute("""SELECT DISTINCT ON (contract_id) * FROM ag_catalog.trading_bot_run_contracts
            WHERE project_id=%s AND deck_id=%s AND trader_card_id=%s
            ORDER BY contract_id,revision DESC""", (project, deck, trader))
        contracts = [_public(row) for row in cursor.fetchall()]
        cursor.execute("""SELECT lifecycle_run_id, data_provenance->>'symbol' AS symbol, finished_at
            FROM ag_catalog.trading_lifecycle_runs WHERE project_id=%s AND deck_id=%s AND mode='workbench'
              AND status='completed' AND data_provenance->>'bot'='rsi_mean_reversion'
            ORDER BY finished_at DESC NULLS LAST LIMIT 12""", (project, deck))
        recent = [
            {"workbenchRunId": str(row["lifecycle_run_id"]), "symbol": row["symbol"],
             "completedAt": row["finished_at"].isoformat() if row["finished_at"] else None}
            for row in cursor.fetchall()]
        cursor.execute("""SELECT selected.value AS candidate FROM ag_catalog.trading_lifecycle_runs run
            JOIN ag_catalog.agent_card_revisions revision ON revision.revision_id=run.card_revision_id
            CROSS JOIN LATERAL jsonb_each(coalesce(run.data_provenance->'savedSolutions','{}')) selected
            WHERE run.project_id=%s AND run.deck_id=%s AND run.mode='workbench' AND run.status='completed'
              AND revision.runtime_profile='quant-analyst' AND selected.value->>'status'='selected_for_validation'
            ORDER BY run.finished_at DESC NULLS LAST, selected.key LIMIT 12""", (project, deck))
        return {"contracts": contracts, "recentBacktests": recent,
                "forwardCandidates": [row['candidate'] for row in cursor.fetchall()]}


def _future(value):
    try:
        when = datetime.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise TradingBoundaryError("bot_contract_future_datetime_required") from error
    if when.tzinfo is None or when <= datetime.now(timezone.utc):
        raise TradingBoundaryError("bot_contract_future_datetime_required")
    return when


def _allocation(value):
    try:
        percent = Decimal(str(value))
        if not percent.is_finite() or not 0 < percent <= 3:
            raise InvalidOperation()
        if percent != percent.quantize(Decimal("0.0001")):
            raise InvalidOperation()
    except InvalidOperation as error:
        raise TradingBoundaryError("bot_contract_capital_percent_invalid") from error
    return percent


def manage_bot_contract(project, deck, card, action, decision, *, contract_id=None, workbench_run_id=None,
                        expected_revision=None, qualification=None, activation_mode=None, capital_percent=None,
                        review_at=None, expires_at=None, criteria=None, solution_id=None):
    if not isinstance(decision, str) or not 1 <= len(decision.strip()) <= 2000:
        raise TradingBoundaryError("bot_contract_explain_decision")
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _role(cursor, project, deck, card, WRITE)
        quant = authority["runtime_profile"] == "quant-analyst"
        # Serialize contract decisions with the existing paper submission path.
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"paper-order/{project}",))
        prior = _latest(cursor, project, deck, contract_id) if contract_id else None
        if prior and prior["revision"] != expected_revision:
            raise TradingBoundaryError("bot_contract_revision_changed")

        if action == "qualify":
            if not quant or qualification not in {"qualified", "declined"}:
                raise TradingBoundaryError("bot_contract_quant_qualification_required")
            trader = _trader(cursor, project, deck)
            evidence_id = identity(workbench_run_id) if workbench_run_id else str(prior['workbench_run_id']) if prior else None
            pinned = (prior or {}).get('pinned_configuration')
            if prior and solution_id is not None and (not pinned or pinned['solutionId'] != solution_id):
                raise TradingBoundaryError('bot_contract_pinned_configuration_changed')
            if solution_id is not None and not prior:
                pinned = _optimized_evidence(cursor, project, deck, card, evidence_id, solution_id)
            if (pinned and qualification=='qualified' and pinned['validation'].get('previouslyUsedForProfit16')):
                raise TradingBoundaryError('paper_qualification_needs_an_independent_period_after_profit16_research')
            evidence = _contract_evidence(cursor, project, deck, dict(workbench_run_id=evidence_id,pinned_configuration=pinned))
            if prior and (prior["trader_card_id"] != trader or str(prior["workbench_run_id"]) != evidence_id):
                raise TradingBoundaryError("bot_contract_backtest_scope_mismatch")
            if prior is None:
                cursor.execute("""SELECT contract_id FROM ag_catalog.trading_bot_run_contracts
                    WHERE project_id=%s AND deck_id=%s AND trader_card_id=%s AND workbench_run_id=%s
                      AND revision=1""", (project, deck, trader, evidence_id))
                if existing := cursor.fetchone():
                    saved = _latest(cursor, project, deck, str(existing['contract_id']))
                    if (saved.get('pinned_configuration') or {}).get('solutionId') != solution_id:
                        raise TradingBoundaryError('bot_contract_pinned_configuration_changed')
                    return {"contract": _public(saved), "backtest": _contract_evidence(cursor, project, deck, saved)}
            criteria = criteria or (prior or {}).get("criteria")
            if not isinstance(criteria, str) or not 1 <= len(criteria.strip()) <= 2000:
                raise TradingBoundaryError("bot_contract_qualification_criteria_required")
            mode = activation_mode or (prior or {}).get("activation_mode", "desk")
            if mode not in {"desk", "preauthorized"}:
                raise TradingBoundaryError("bot_contract_activation_mode_invalid")
            state = dict(trader_card_id=trader, workbench_run_id=evidence_id, qualification=qualification,
                         activation_mode=mode, criteria=criteria.strip(),
                         state=(prior["state"] if qualification == "qualified" else "paused") if prior else "draft",
                         capital_percent=(prior or {}).get("capital_percent"),
                         review_at=(prior or {}).get("review_at"), expires_at=(prior or {}).get("expires_at"),
                         pinned_configuration=pinned)
            if qualification == "qualified" and capital_percent is not None:
                state.update(state="active", capital_percent=_allocation(capital_percent),
                             review_at=_future(review_at), expires_at=_future(expires_at))
        else:
            if quant or not prior or prior["trader_card_id"] != card:
                raise TradingBoundaryError("bot_contract_saved_trader_required")
            state = {key: prior[key] for key in ("trader_card_id", "workbench_run_id", "qualification",
                     "activation_mode", "state", "capital_percent", "review_at", "expires_at", "criteria")}
            state['pinned_configuration'] = prior.get('pinned_configuration')
            if action == "renew":
                if prior["qualification"] != "qualified":
                    raise TradingBoundaryError("bot_contract_quant_qualification_required")
                if prior["expires_at"] is None:
                    raise TradingBoundaryError("bot_contract_activation_required")
                state.update(state="active", review_at=_future(review_at), expires_at=_future(expires_at))
            elif action == "schedule_review":
                state["review_at"] = _future(review_at)
            elif action == "pause":
                state["state"] = "paused"
            else:
                raise TradingBoundaryError("bot_contract_action_invalid")
            evidence = _contract_evidence(cursor, project, deck, state)

        if state["expires_at"] and state["review_at"] and state["review_at"] > state["expires_at"]:
            raise TradingBoundaryError("bot_contract_review_after_expiry")
        cursor.execute("""INSERT INTO ag_catalog.trading_bot_run_contracts
            (contract_id,revision,project_id,deck_id,trader_card_id,decision_card_id,decision_revision_id,workbench_run_id,
             qualification,activation_mode,state,capital_percent,review_at,expires_at,criteria,decision,pinned_configuration)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (prior["contract_id"] if prior else uuid4(), prior["revision"] + 1 if prior else 1, project, deck,
             state["trader_card_id"], card, authority["current_revision_id"], state["workbench_run_id"],
             state["qualification"], state["activation_mode"], state["state"], state["capital_percent"],
             state["review_at"], state["expires_at"], state["criteria"], decision.strip(),
             Jsonb(state['pinned_configuration']) if state['pinned_configuration'] is not None else None))
        saved = _public(cursor.fetchone())
        connection.commit()
    return {"contract": saved, "backtest": evidence}


def active_bot_contract(cursor, project, deck, trader, contract_id, symbol, constituent_id=None):
    row = _latest(cursor, project, deck, contract_id)
    if (row["trader_card_id"] != trader or row["state"] != "active"
            or row["expires_at"] <= datetime.now(timezone.utc)):
        raise TradingBoundaryError("bot_contract_active_trader_allocation_required")
    if contract_constituent(row, symbol, constituent_id):
        return row
    cursor.execute("""SELECT data_provenance->>'symbol' AS symbol FROM ag_catalog.trading_lifecycle_runs
        WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s AND mode='workbench'
          AND status='completed' AND data_provenance->>'bot'='rsi_mean_reversion'""",
        (row["workbench_run_id"], project, deck))
    evidence = cursor.fetchone()
    if not evidence or evidence["symbol"] != symbol:
        raise TradingBoundaryError("bot_contract_symbol_mismatch")
    return row


def require_bot_capacity(contract, account, order_notional, position_value=0, *, weight=1):
    try:
        equity = Decimal(str(account.equity))
        exposure = abs(Decimal(str(position_value))) + order_notional
        if not equity.is_finite() or not exposure.is_finite() or equity <= 0:
            raise InvalidOperation()
    except (AttributeError, InvalidOperation, TypeError) as error:
        raise TradingBoundaryError("bot_contract_account_exposure_unverified") from error
    if exposure > equity * contract["capital_percent"] * Decimal(str(weight)) / 100:
        raise TradingBoundaryError("bot_contract_capital_exceeded")
