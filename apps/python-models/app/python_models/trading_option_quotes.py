# Entity: Trading
# Relationship: Reads retained options reviews for historical positions and validates timestamps for position management.

import base64
from datetime import date, datetime, timezone
from hashlib import sha256
import hmac
import json
from zoneinfo import ZoneInfo

from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_option_scenarios import ScenarioDraft, option_scenarios


def _key() -> bytes:
    from app.mcp_auth import INTERNAL_MCP_SECRET

    return INTERNAL_MCP_SECRET.encode()


def _signature(project_id, deck_id, kind, encoded):
    key = _key()
    if len(key) < 32:
        raise TradingBoundaryError("Option quote review is unavailable.")
    scope = json.dumps([project_id, deck_id, kind, encoded], separators=(",", ":")).encode()
    return hmac.new(key, scope, sha256).hexdigest()


def _open(project_id, deck_id, kind, code):
    if not isinstance(code, str) or len(code) > 6500:
        raise TradingBoundaryError("Invalid option quote snapshot.")
    version, _, payload = code.partition(".")
    encoded, _, signature = payload.partition(".")
    if (version != kind or not encoded or len(signature) != 64 or not signature.isascii()
            or not hmac.compare_digest(signature, _signature(project_id, deck_id, kind, encoded))):
        raise TradingBoundaryError("Invalid option quote snapshot for this Project and deck.")
    return json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))


def _review(draft, rows):
    legs = [*draft.legs, draft.hedge] if draft.hedge else draft.legs
    return {
        "symbol": rows[0]["symbol"], "expiry": draft.expiry, "spot": draft.spot,
        "underlyingAsOf": rows[0]["underlyingAsOf"], "basis": draft.quoteBasis,
        "feesPerContract": draft.feesPerContract,
        "assumptions": {"asOf": draft.asOf, "rate": draft.rate, "dividendYield": draft.dividendYield},
        "legs": [
            {**{key: value for key, value in row.items() if key not in {"spot", "underlyingAsOf"}},
             "side": leg.side, "quantity": leg.quantity, "premium": leg.premium, "volatility": leg.volatility,
             "hedge": index >= len(draft.legs)}
            for index, (leg, row) in enumerate(zip(legs, rows))
        ],
        "purpose": "Historical or indicative research only. This snapshot does not represent an order or fill.",
    }


def read_option_review(project_id, deck_id, card_id, code, *, include_chart=False):
    saved = _open(project_id, deck_id, "or1", code)
    draft = ScenarioDraft(projectId=project_id, deckId=deck_id, cardId=card_id, **saved["inputs"])
    result = option_scenarios(draft)
    if not include_chart:
        result = {k: result[k] for k in ("idea", "combined")}
    review = _review(draft, saved["rows"])
    return {"reference": sha256(code.encode()).hexdigest()[:12], **review, "scenario": result}


def option_quote_preflight(review, stale_seconds, *, now=None):
    """Apply the Portfolio's existing freshness policy before sizing an entry."""
    now = now or datetime.now(timezone.utc)
    from zoneinfo import ZoneInfo

    if date.fromisoformat(review["expiry"]) < now.astimezone(ZoneInfo("America/New_York")).date():
        return {"status": "expired", "reason": "The saved option expiry has passed."}
    for leg in review["legs"]:
        check = quote_time_preflight(leg["contract"], leg.get("latestQuoteAt"), stale_seconds, now=now)
        if check["status"] != "within_policy":
            return check
    return {"status": "indicative", "reason": "Two-sided research quotes; broker submission capability is separate."}


def quote_time_preflight(instrument, timestamp, stale_seconds, *, now=None):
    try:
        observed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        age = ((now or datetime.now(timezone.utc)) - observed).total_seconds()
    except (AttributeError, TypeError, ValueError):
        return {"status": "unavailable", "reason": f"{instrument} has no verified quote time."}
    if age < 0:
        return {"status": "unavailable", "reason": f"{instrument} has a future quote time."}
    if age > stale_seconds:
        return {"status": "stale", "reason": f"{instrument} exceeds the Portfolio quote-age limit. Refresh or choose a priced alternative."}
    return {"status": "within_policy", "reason": "The observation time is within the Portfolio freshness limit."}
