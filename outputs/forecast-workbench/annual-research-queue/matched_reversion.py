# Entity: Trading
# Relationship: Reconciles saved day signals and isolates the incremental effect of holding unrecovered entries against a matching same-day exit.
"""Offline, fixed-policy analysis. Does not acquire data or submit a backtest."""
import csv
from collections import defaultdict
from math import fsum, isclose
from statistics import median

from swing_alignment import HERE, ROOT, HOLDOUT, LAST, records, read_gzip
from swing_reversion import at, prepare, run

OUTPUT = HERE / "matched-reversion"
PAIRS = (
    ("full", False, "close_today", "retained"),
    ("half", False, "close_half", "retained_half"),
    ("full", True, "close_trail", "retained_trail"),
    ("half", True, "close_half_trail", "retained_half_trail"),
)


def write_csv(name, rows):
    assert rows, name
    with (OUTPUT / name).open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        writer.writeheader()
        writer.writerows(rows)


def drawdown(start, series):
    peak = start
    largest = 0.
    for equity in series:
        peak = max(peak, equity)
        largest = max(largest, 1 - equity / peak)
    return largest


def audit_source(symbol, source, controls, bars):
    # Keep the saved choice frozen. Verify it still wins if only the qualifying
    # trade's own market signal can count towards the five-trade requirement.
    prior = {}
    for day, item in bars.items():
        tape = item["bars"]
        if day >= HOLDOUT or not tape or at(tape[0]["timestamp"]).strftime("%H:%M") != "09:30":
            continue
        for bar in tape:
            prior[at(bar["availableAfter"])] = bar["close"] < tape[0]["open"]
    scores = []
    for control in controls:
        saved = read_gzip(ROOT / symbol / (control["receipt"] + ".json.gz"))
        assert (saved["ticker"], saved["bot"]) == (symbol, control["bot"])
        signals = {at(d["time"]) for d in saved["decisions"]
                   if d.get("approved") and d.get("kind") == "market" and d.get("side") == 1
                   and at(d["knownAt"]) <= at(d["time"])}
        if source and control["receipt"] == source["receipt"]:
            archived = read_gzip(ROOT / symbol / "pullback-signals.json.gz")
            assert {at(t) for t in archived["signals"]} == {
                t for t in signals if t.date().isoformat() >= HOLDOUT}
        dips = [trade for trade in saved["trades"] if trade["session"] < HOLDOUT
                and trade["direction"] == 1 and at(trade["entry"]["time"]) in signals
                and prior.get(at(trade["entry"]["time"]))]
        net = fsum(t["net"] for t in dips)
        principal = fsum(t["entry"]["price"] * t["entry"]["quantity"] for t in dips)
        scores.append(dict(ticker=symbol, bot=control["bot"], receipt=control["receipt"],
                           dips=len(dips), net=net, principal=principal,
                           per_10000=net * 10000 / principal if principal else None,
                           selected=bool(source and source["receipt"] == control["receipt"])))
    qualified = sorted((a for a in scores if a["dips"] >= 5 and a["net"] > 0),
                       key=lambda a: (-a["per_10000"], a["bot"]))
    assert (qualified[0]["receipt"] if qualified else None) == (source["receipt"] if source else None)
    return scores


def study():
    from session_inputs import observed
    OUTPUT.mkdir(exist_ok=True)
    hosts = records("swing-hosts.csv")
    sources = {r["ticker"]: r for r in records("day-entry-sources.csv") if r["selected"] == "True"}
    controls = defaultdict(list)
    for r in records("session-backtests.csv"):
        controls[r["ticker"]].append(r)
    reference = {(r["ticker"], r["policy"]): r for r in records("hosted-results.csv")
                 if r["timing"] == "day_signal"}
    aligned = {(r["ticker"], r["control_receipt"]): r for r in records("day-trading-gated-comparison.csv")}
    assert len(hosts) == len(controls) == 18 and len(aligned) == 360
    scores, ledger, transfers, marks, audit, intake = [], [], [], [], [], []
    for h in hosts:
        symbol = h["ticker"]
        host = read_gzip(ROOT / symbol / "host-evidence.json.gz")
        assert host["receipt"] == h["receipt"] and len(controls[symbol]) == 20
        source = sources.get(symbol)
        start, sessions = prepare(host, source)
        assert len(sessions) == 58 and sessions[0]["day"] == HOLDOUT and sessions[-1]["day"] == LAST
        assert all(a["day"] < b["day"] for a, b in zip(sessions, sessions[1:]))
        audit.extend(audit_source(symbol, source, controls[symbol], observed(symbol)["days"]))
        host_dd = drawdown(start, [s["equity"] for s in sessions])
        host_peak = max(s["basis"] for s in sessions)
        base = aligned[(symbol, source["receipt"])] if source else {}
        if base:
            assert base["provider_receipt"] == h["receipt"]
            assert (base["first"], base["last"]) == (HOLDOUT, LAST)
        explicit_add = sum(s["action"] == "ADD" for s in sessions)
        intake.append(dict(ticker=symbol, host=h["bot"], host_receipt=h["receipt"],
                           source=source["bot"] if source else None, source_receipt=source["receipt"] if source else None,
                           supported_days=sum(s["allowed"] for s in sessions), explicit_add_days=explicit_add,
                           evaluation_start=start, host_net=sessions[-1]["equity"] - start, host_peak_principal=host_peak,
                           host_drawdown=host_dd,
                           **{key: base.get(key) for key in ("original_net", "aligned_net", "original_trades",
                               "aligned_trades", "original_fees", "aligned_fees", "original_gross_losses",
                               "aligned_gross_losses", "original_peak_commitment", "aligned_peak_commitment")}))
        for target, trail, same, retain in PAIRS:
            for policy in [same, retain]:
                summary, trades, moved, equity = run(symbol, host, start, sessions, "day_signal", policy, source)
                if (symbol, policy) in reference:
                    baseline = reference[symbol, policy]
                    for field in ("host_net", "incremental_net", "realized", "gross_losses", "fees",
                                  "closed", "retained", "open_positions", "unrealized"):
                        assert isclose(summary[field], float(baseline[field]), abs_tol=.005), (symbol, policy, field)
                assert not moved or policy == retain
                by_entry = {t["entry"]: t for t in trades}
                for event in moved:
                    entry = by_entry.get(event["entry"])
                    if entry:
                        assert event["shares"] == entry["quantity"] and event["basis"] == entry["basis"]
                        assert at(entry["exit"]).date() > at(event["entry"]).date()
                    else:
                        assert summary["open_positions"] == 1 and event["basis"] == summary["still_open_basis"]
                    assert event["host_cash_after_reservation"] >= -.005
                book = 0.
                for m in equity:
                    book += fsum(t["net"] for t in trades if at(t["exit"]).date().isoformat() == m["session"])
                    assert isclose(book + m["open_mark"], m["combined"] - m["host_equity"], abs_tol=.005)
                    assert isclose(m["child_cash_change"] + m["held_basis"], book, abs_tol=.005)
                summary.update(target=target, trailing=trail, retention=policy == retain,
                    beginning_equity=start, host_drawdown=host_dd,
                    drawdown_change_pp=100*(summary["maximum_combined_close_drawdown"] - host_dd),
                    host_peak_principal=host_peak, peak_principal_delta=summary["peak_combined_basis"] - host_peak,
                    overnight_account_sessions=sum(m["retained_quantity"] > 0 for m in equity),
                    occupied_dollar_nights=fsum(m["held_basis"] for m in equity),
                    worst_open_mark=min(m["open_mark"] for m in equity),
                    max_carry_basis=max(m["held_basis"] for m in equity))
                scores.append(summary)
                ledger.extend(trades)
                transfers.extend(moved)
                marks.extend(equity)
        print(symbol, "reconciled", flush=True)
    assert len(audit) == 360 and len(scores) == 144 and len(marks) == 144 * 58
    assert all(i["explicit_add_days"] == 0 for i in intake), "Reassess the explicit-add comparison"
    write_csv("host-and-day-controls.csv", intake)
    write_csv("screen-verification.csv", audit)
    write_csv("by-ticker.csv", scores)
    write_csv("trades.csv", ledger)
    write_csv("transfers.csv", transfers)
    write_csv("daily-ledger.csv", marks)
    return scores, ledger, transfers, marks

def compare(scores, ledger, transfers, marks):
    by_key = {(r["ticker"],r["policy"]):r for r in scores}
    results, contrasts = [], []
    for target, trail, same, retain in PAIRS:
        group = {}
        for policy in (same, retain):
            rows = [r for r in scores if r["policy"] == policy]
            daily = defaultdict(float)
            host_curve = defaultdict(float)
            for m in marks:
                if m["policy"] == policy:
                    daily[m["session"]] += m["combined"]
                    host_curve[m["session"]] += m["host_equity"]
            initial = fsum(r["beginning_equity"] for r in rows)
            active = [r for r in rows if r["closed"] or r["open_positions"]]
            data = dict(policy=policy,target=target,trailing=trail,retention=policy==retain,
                        active_tickers=len(active),positive_tickers=sum(r["incremental_net"] > .005 for r in active),
                        starting_equity=initial,host_close_drawdown=drawdown(initial,host_curve.values()),
                        combined_close_drawdown=drawdown(initial,daily.values()),
                        median_per_1000=median(r["capital_efficiency"]*1000 for r in active),
                        worst_open_mark=min(r["worst_open_mark"] for r in rows),
                        peak_held_basis=max(r["max_carry_basis"] for r in rows))
            for field in ("host_net","combined_net","incremental_net","realized","fees","gross_losses",
                          "unrealized","closed","profitable","retained","profitable_after_transfer",
                          "target_exits","trailing_exits","invalidations","open_positions","still_open_basis",
                          "overnight_account_sessions","occupied_dollar_nights","trades_with_gap"):
                data[field]=fsum(r[field] for r in rows)
            best=max(rows,key=lambda r:r["incremental_net"])
            data.update(best=best["ticker"],without_best=data["incremental_net"]-best["incremental_net"])
            group[policy]=data
            results.append(data)
        differences = {r["ticker"]:r["incremental_net"]-by_key[r["ticker"],same]["incremental_net"]
                       for r in scores if r["policy"]==retain}
        best = max(differences,key=differences.get)
        delta = fsum(differences.values())
        assert isclose(delta,group[retain]["combined_net"]-group[same]["combined_net"],abs_tol=.005)
        same_trades = {(r["ticker"],r["entry"]):r for r in ledger if r["policy"]==same}
        same_entries = {(r["ticker"],r["entry"]):r for r in ledger if r["policy"]==retain}
        paired=same_trades.keys() & same_entries.keys()
        paired_net=fsum(same_entries[k]["net"]-same_trades[k]["net"] for k in paired)
        contrasts.append(dict(target=target,trailing=trail,flat=same,carry=retain,increment=delta,
            improved=sum(v>.005 for v in differences.values()),worse=sum(v<-.005 for v in differences.values()),
            unchanged=sum(abs(v)<=.005 for v in differences.values()),largest=best,without_largest=delta-differences[best],
            common_entries=len(paired),common_entry_delta=paired_net,
            only_same_day=len(same_trades)-len(paired),only_carry=len(same_entries)-len(paired),
            different_entry_delta=delta-paired_net,
            gross_loss_change=group[retain]["gross_losses"]-group[same]["gross_losses"],
            drawdown_change_pp=100*(group[retain]["combined_close_drawdown"]-group[same]["combined_close_drawdown"])))
    assert len(transfers)==sum(r["retained"] for r in scores)
    write_csv("policies.csv",results)
    write_csv("matched-differences.csv",contrasts)
    for r in contrasts:
        print(r["target"], r["trailing"], round(r["increment"],2), r["improved"], r["worse"], round(r["without_largest"],2))


if __name__ == "__main__":
    compare(*study())
