# Entity: Trading
# Relationship: Runs pinned upstream Calibrain validation, calibration and evaluation on exact saved forecast outcomes and retains the result in Trading evidence.

from collections import Counter
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZipFile


REVISION = "201ef492aa8c32ffe1a35f2b310d80477dc6c56a"
ARCHIVE_SHA256 = "cf3431efb0a6b60f174c541bd2c50cfa785408a23295c5cbfee56b4da5a18473"
SOURCE = "https://github.com/zadescoxp/calibrain-harness"
ROOT = f"calibrain-harness-{REVISION}"
ARCHIVE = Path(__file__).resolve().parents[4] / "agent-products" / "calibrain-harness" / f"{ROOT}.zip"
OPERATION = "trading.calibrain_evaluate"


def _readonly_audit(event, arguments):
    if event.startswith(("socket.", "subprocess.")) or event in (
        "os.system", "os.spawn", "sqlite3.connect", "os.mkdir", "os.remove", "os.rename",
    ):
        raise PermissionError("Calibrain evaluation has no network, process or database access.")
    if event == "open":
        flags = arguments[2]
        if isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError("Calibrain evaluation is read-only.")


def _offline_checkout(directory, request):
    root = Path(directory).resolve()
    sys.path.insert(0, str(root))
    sys.addaudithook(_readonly_audit)
    from ctb import calibration
    from ctb.evaluation import metrics
    from ctb.kairos import parse

    for module, relative in ((calibration, "ctb/calibration.py"), (metrics, "ctb/evaluation/metrics.py"),
                             (parse, "ctb/kairos/parse.py")):
        if Path(module.__file__).resolve() != root / relative:
            raise RuntimeError("Unverified Calibrain module origin.")

    classes = request["classes"]
    question = request["question"]
    questions = {question: {"type": "choice", "criteria": dict.fromkeys(classes)}}
    validated, rejected = [], []
    for case in request["cases"]:
        parsed, issues = parse.validate({question: case["answer"]}, questions)
        if issues or question not in parsed:
            rejected.append({"forecastId": case["forecastId"], "issues": issues})
            continue
        validated.append({**case, "vector": [parsed[question]["probs"][label] for label in classes]})

    independent = calibration.independent(validated)
    fit_rows = []
    for row in independent:
        # Adapt completed Project labels to Calibrain's pre-origin base-rate input.
        previous = [case["actual"] for case in independent if case["labelAvailableAt"] <= row["ts"]]
        if previous:
            counts = Counter(previous)
            base = [counts[i] / len(previous) for i in range(len(classes))]
            fit_rows.append((row["vector"], base, row["actual"]))
    evaluation = metrics.multiclass_block(question, [(row["vector"], row["actual"]) for row in independent], len(classes))
    return {
        "questionValidation": {"accepted": len(validated), "rejected": rejected},
        "independentForecastIds": [row["forecastId"] for row in independent],
        "evaluation": evaluation, "calibration": calibration.fit(fit_rows, sources=("jev",)),
        "minimumFitCases": calibration.MIN_FIT,
        "qualification": "INSUFFICIENT_DATA" if len(fit_rows) < calibration.MIN_FIT else "NOT_EVALUATED",
        "basis": "In-sample diagnostic. No held-out qualification was performed by this tool.",
        "callables": ["ctb.kairos.parse.validate", "ctb.calibration.independent", "ctb.calibration.fit",
                      "ctb.evaluation.metrics.multiclass_block"],
    }


def _run_pinned_source(request):
    from app.python_models.trading_contract import TradingBoundaryError

    try:
        with ARCHIVE.open("rb") as source:
            if file_digest(source, "sha256").hexdigest() != ARCHIVE_SHA256:
                raise TradingBoundaryError("calibrain_archive_digest_mismatch")
            source.seek(0)
            with TemporaryDirectory(prefix="calibrain-eval-") as staging, ZipFile(source) as archive:
                archive.extractall(staging)  # Only the exact digest-verified upstream archive.
                root = Path(staging) / ROOT
                runtime_env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
                result = subprocess.run(
                    [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(Path(__file__).resolve()), str(root)],
                    input=json.dumps(request, allow_nan=False), capture_output=True, encoding="utf-8", cwd=staging,
                    env=runtime_env, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
    except FileNotFoundError:
        raise TradingBoundaryError("calibrain_pinned_archive_unavailable") from None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise TradingBoundaryError("calibrain_offline_runner_unavailable") from None
    if result.returncode != 0:
        raise TradingBoundaryError("calibrain_upstream_execution_failed")
    return json.loads(result.stdout)


def _epoch(stamp):
    instant = datetime.fromisoformat(stamp)
    if instant.tzinfo is None:
        raise ValueError("Receipt timestamp needs a time zone.")
    return instant.timestamp()


def _observed_request(receipts, ids):
    from app.python_models.trading_contract import TradingBoundaryError

    cases = []
    signature = None
    try:
        for forecast_id in ids:
            payload = receipts[forecast_id]
            detail = payload["native"]["detail"]
            recipe = payload["modelRecipe"]["marketQuestion"]
            classes = recipe["classes"]
            current_signature = [payload[key] for key in ("symbol", "timeframe", "horizon", "component", "marketData", "modelRecipe")]
            current_signature.append(detail["resolvedModel"])
            if signature is None:
                signature = current_signature
            if signature != current_signature:
                raise TradingBoundaryError("calibrain_requires_one_exact_forecast_recipe_and_market")
            if (payload["kind"] != "workbench" or payload["status"] != "complete" or payload["phase"] != "backtest"
                    or payload["evidenceMode"] != "reconstructed" or len(payload["actual"]) != payload["horizon"]
                    or not detail["resolvedModel"] or len(classes) < 2 or len(set(classes)) != len(classes)):
                raise ValueError("Incomplete historical forecast")
            cutoff = _epoch(payload["cutoff"])
            outcome_at = _epoch(payload["actual"][-1]["availableAfter"])
            actual = payload["questionOutcome"]["actual"]
            if not cutoff < outcome_at <= datetime.now(timezone.utc).timestamp() or type(actual) is not int or actual not in range(len(classes)):
                raise ValueError("Missing or unavailable historical label")
            cases.append({
                "forecastId": forecast_id, "symbol": payload["symbol"], "actual": actual,
                "labelAvailableAt": outcome_at, "ts": cutoff, "horizon_min": (outcome_at - cutoff) / 60,
                "answer": detail["response"],
            })
    except (KeyError, TypeError, ValueError, IndexError):
        raise TradingBoundaryError("calibrain_requires_completed_labeled_jev_workbench_forecasts") from None
    return {"classes": classes, "question": payload["component"], "cases": cases}, signature


def evaluate_forecasts(*, project_id, deck_id, card_id, execution, forecast_ids):
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_contract import TradingBoundaryError
    from app.python_models.trading_evidence import identity, require_evidence_card
    from app.python_models.trading_forecast_store import save_forecast
    from app.python_models.trading_jobs import _execution_reference

    if not isinstance(forecast_ids, list) or not 2 <= len(forecast_ids) <= 60:
        raise TradingBoundaryError("calibrain_requires_between_two_and_sixty_forecast_ids")
    ids = sorted(identity(item) for item in forecast_ids)
    if len(set(ids)) != len(ids):
        raise TradingBoundaryError("calibrain_forecast_ids_must_be_distinct")
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        card = require_evidence_card(cursor, project_id, deck_id, card_id, OPERATION)
        require_evidence_card(cursor, project_id, deck_id, card_id, "trading.read_evidence")
        execution = _execution_reference(execution, card["runtime_profile"])
        receipt_id = str(uuid5(NAMESPACE_URL, json.dumps([project_id, deck_id, card_id,
            str(card["current_revision_id"]), REVISION, "eval-v1", ids], separators=(",", ":"))))
        cursor.execute("""SELECT payload FROM ag_catalog.trading_forecasts
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND forecast_id=%s""",
            (project_id, deck_id, card_id, receipt_id))
        retained = cursor.fetchone()
        if retained:
            return retained["payload"]
        cursor.execute("""SELECT forecast_id, payload FROM ag_catalog.trading_forecasts
            WHERE project_id=%s AND deck_id=%s AND forecast_id=ANY(%s::uuid[])""", (project_id, deck_id, ids))
        receipts = {str(row["forecast_id"]): row["payload"] for row in cursor.fetchall()}
    request, scope = _observed_request(receipts, ids)
    output = _run_pinned_source(request)
    report = {
        "forecastId": receipt_id, "kind": "calibrain_evaluation", "status": "complete",
        "source": {"repository": SOURCE, "revision": REVISION, "archiveSha256": ARCHIVE_SHA256, "license": "MIT"},
        "sourceExecution": execution, "inputForecastIds": ids, "classes": request["classes"],
        "scope": dict(zip(("symbol", "timeframe", "horizon", "component", "marketData", "modelRecipe", "resolvedModel"), scope)),
        **output,
    }
    save_forecast(project_id, deck_id, card_id, report, str(card["current_revision_id"]), immutable_cache=True)
    return report


if __name__ == "__main__":
    print(json.dumps(_offline_checkout(sys.argv[1], json.load(sys.stdin)), allow_nan=False))
