# Entity: Trading
# Relationship: Preserves the exact broker-observed option legs and pricing assumptions across the strategy picker and Quant review.

import base64
from datetime import date, datetime, timezone
from hashlib import sha256
import hmac
import json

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


def _seal(project_id, deck_id, kind, data):
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    encoded = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return f"{kind}.{encoded}.{_signature(project_id, deck_id, kind, encoded)}"


def _open(project_id, deck_id, kind, code):
    if not isinstance(code, str) or len(code) > 6500:
        raise TradingBoundaryError("Invalid option quote snapshot.")
    version, _, payload = code.partition(".")
    encoded, _, signature = payload.partition(".")
    if (version != kind or not encoded or len(signature) != 64 or not signature.isascii()
            or not hmac.compare_digest(signature, _signature(project_id, deck_id, kind, encoded))):
        raise TradingBoundaryError("Invalid option quote snapshot for this Project and deck.")
    return json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))


def attest_option_chain(project_id, deck_id, chain):
    if len(_key()) < 32:
        return chain
    symbol = chain.get("symbol")
    for row in chain["contracts"]:
        deliverables = row.get("deliverables")
        if not isinstance(deliverables, list) or len(deliverables) != 1:
            continue
        item = deliverables[0]
        if (not isinstance(item, dict) or item.get("type") != "equity" or item.get("symbol") != symbol
                or "bid" not in row or "ask" not in row or not row.get("latestQuoteAt")):
            continue
        try:
            shares = float(item["amount"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if shares != row["multiplier"]:
            continue
        terms = {field: row.get(field) for field in ("contract", "expiry", "strike", "right", "multiplier", "style",
                 "bid", "ask", "bidSize", "askSize", "latestQuoteAt", "bidExchange", "askExchange",
                 "optionVolume", "openInterest", "impliedVolatility", "delta", "gamma", "theta", "vega")}
        terms.update(symbol=symbol, deliverableShares=row["multiplier"], settlement=item.get("settlement_type"),
                     provider=chain.get("provider"), quoteFeed=chain.get("quoteFeed"),
                     retrievedAt=row.get("snapshotFetchedAt"), quoteStatus="indicative",
                     spot=chain.get("underlyingPrice"), underlyingAsOf=chain.get("underlyingAsOf"))
        row["quoteProof"] = _seal(project_id, deck_id, "oq1", terms)
    return chain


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


def seal_option_review(draft: ScenarioDraft):
    legs = [*draft.legs, draft.hedge] if draft.hedge else draft.legs
    if not draft.quoteBasis or len(draft.quoteProofs) != len(legs):
        raise TradingBoundaryError("A quote is needed for each strategy leg.")
    rows = [_open(draft.projectId, draft.deckId, "oq1", code) for code in draft.quoteProofs]
    if not draft.underlying or any(row["symbol"] != draft.underlying or row["expiry"] != draft.expiry
                                   or row["spot"] != draft.spot or row["underlyingAsOf"] != rows[0]["underlyingAsOf"]
                                   for row in rows):
        raise TradingBoundaryError("The quote snapshot does not match this strategy market.")
    for leg, row in zip(legs, rows):
        premium = (row["ask"] + row["bid"]) / 2 if draft.quoteBasis == "mid" else (
            row["ask"] if leg.side == "buy" else row["bid"])
        if (leg.contract != row["contract"] or leg.right != row["right"] or leg.strike != row["strike"]
                or leg.multiplier != row["multiplier"] or leg.style != row["style"] or leg.premium != premium):
            raise TradingBoundaryError("The scenario leg does not match its quote snapshot.")
    inputs = draft.model_dump(exclude={"projectId", "deckId", "cardId", "quoteProofs"})
    return _seal(draft.projectId, draft.deckId, "or1", {"rows": rows, "inputs": inputs})


def read_option_review(project_id, deck_id, card_id, code, *, include_chart=False):
    saved = _open(project_id, deck_id, "or1", code)
    draft = ScenarioDraft(projectId=project_id, deckId=deck_id, cardId=card_id, **saved["inputs"])
    result = option_scenarios(draft)
    if not include_chart:
        result = {k: result[k] for k in ("idea", "combined")}
    review = _review(draft, saved["rows"])
    if include_chart:
        for leg, quote in zip(review["legs"], saved["rows"]):
            leg["quoteProof"] = _seal(project_id, deck_id, "oq1", quote)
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
