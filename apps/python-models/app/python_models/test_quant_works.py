"""Focused, network-independent Quant Work invariants."""
# Entity: AgentGraph
# Relationship: Checks exact ticker and bot ownership, eligibility, shared Work references and isolation for historical research.
# Entity: Trading
# Relationship: Checks representative execution choice, missing values, percentiles, losses and deterministic metric ties.
# Entity: Automated Trading Bots
# Relationship: Checks that recorded bot settings and the shared implementation map stay traceable.

from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from app.application_tool_error import ApplicationToolError
from . import quant_works as works
from .quant_work_view import ranked, select_work


def row(n, value, *, extra=None):
    return dict(ticker=f"T{n:03}", bot=f"b{n:03}", eligible=value is not None and value > 0,
                metrics={"pnl":value,"realized":value,"gross_losses":value},
                submitted="2026-12-19", study="one", solution=str(n), **(extra or {}))


@pytest.mark.parametrize("size,reverse,top,expected", [
    (104,False,"winner",1),(104,False,"5",6),(104,False,"10",11),(104,False,"25",26),
    (104,False,"all",104),(19,True,"10",2),(19,True,"custom",19),
])
def test_ceiling_applies_to_distinct_pairs(size,reverse,top,expected):
    rows = [row(i, i - 3) for i in range(size)]
    first = {**rows[0], "submitted":"2026-12-01","study":"older","metrics":{"realized":1e9,"pnl":1e9}}
    result = ranked([first,*rows],by_bot=reverse,top=top)
    assert result["population"] == size and result["count"] == expected
    assert result["groups"][0]["value"] == size - 4
    assert result["profitable"] == size - 4
    assert result["eligible"] == size - 4
    if top in {"all","custom"}:
        assert [r["study"] for r in result["groups"][-1]["works"]] == ["one","older"]


def test_manual_representative_has_priority_and_missing_values_never_rank_as_zero():
    older = row(2, 3, extra={"selectedInStudy":True})
    older["submitted"] = "2026-11-01"
    values = [row(2, 500),row(1, 3),row(3,None),older]
    result = ranked(values,by_bot=False,metric="gross_losses",top="all")
    assert [(r["key"],r["value"]) for r in result["groups"]] == [("b001",3),("b002",3),("b003",None)]
    assert result["measured"] == 2
    assert ranked([row(1,-2),row(2,-3)],by_bot=False)["eligible"] == 0
    with pytest.raises(ApplicationToolError):
        ranked(values,by_bot=False,metric="invented")


def test_receipt_uses_stored_bot_config_and_never_relabels_failed_or_foreign_results():
    stamp = datetime(2026,12,1,tzinfo=timezone.utc)
    study = dict(study="saved",symbols=["SPY"],engine="pinewasm.daily.v1",submitted=stamp,finished=stamp,
                 definition=dict(first="2025-12-15",last="2026-12-11",ticker="SPY",timeframe="1Day",periodMode="bot_only"),
                 feed="sip",sessions=250,configurations={},saved={},strategy={})
    event = dict(id="result",status="completed",metrics=dict(pnl=1,gross_losses=2),phase="training",
                 genome=dict(category="original",genes=dict(baseBot="kaufman_gap_momentum"),
                             strategy=dict(engine="kaufman_gap_momentum",settings={},feeBps=5,startingCapital=100000)),
                 eligibility=dict(baselineEligible=True))
    result = works._result(study,event)
    assert result["bot"] == "kaufman_gap_momentum" and result["eligible"]
    assert result["metrics"]["realized"] is None and result["metrics"]["gross_losses"] == 2
    assert result["configuration"]["feeBps"] == 5
    assert works._result({**study,"symbols":["GLD"]},event) is None
    for status in ("failed","running","cancelled","excluded"):
        assert works._result(study,{**event,"status":status}) is None
    files,tests = works._source(result["bot"],result["rule"],result["engine"])
    assert works.ROOT+"daily_strategy_rules.py" in files and works.ROOT+"test_quant_pine.py" in tests
    assert works._source("unknown","unknown","unknown") == ([],[])


def test_exact_subject_preserves_both_pointers_and_selection_rejects_non_boolean():
    assert works._subject({"engraphisEntityId":"t","graphitiEntityId":"k"}) == [
        {"authority":"thinkgraph","entityId":"t"},{"authority":"knowgraph","entityId":"k"}]
    with pytest.raises(ApplicationToolError):
        select_work("p","deck","w",1)


def test_association_failure_cannot_reclassify_completed_execution(monkeypatch):
    reconcile = Mock(side_effect=ApplicationToolError("catalog_offline"))
    monkeypatch.setattr(works,"reconcile",reconcile)
    assert works.completed_study("project","deck","study") is None
    reconcile.assert_called_once_with("project","deck",study_id="study",apply=True)
