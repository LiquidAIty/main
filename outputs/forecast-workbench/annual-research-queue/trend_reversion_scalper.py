# Entity: Trading
# Relationship: Replays the Trend Reversion Scalper against dated Quant swing fills, keeping each hosted lot and its funding separate from the original investment.
"""Research-only event replay. Reads saved observations and never contacts a broker."""
from collections import Counter, defaultdict
from datetime import timedelta
from math import floor, fsum, isclose
from statistics import fmean
from session_inputs import HERE, ROOT, FIRST, HOLDOUT, LAST, FIVE, calendar, read, read_gzip, observed
from swing_reversion import at, FEE
from swing_alignment import records

OUT = HERE / "trend-reversion-scalper"
SIGNALS = ("hourly_recovery", "hourly_dip", "atr_then_5m", "selected_day", "day_then_5m",
           "session_mfi_divergence", "scalp_bollinger_reversion", "scalp_vwap_ema_pullback")
# No policy changes the parent's target share count. Only transfer can replace
# part of an authorized purchase with an existing, separately traceable lot.
POLICIES = {
    "C_target": ("target", "protect"),
    "C_trail": ("half_gain", "protect"),
    "D_recover": ("half_gain", "recover"),
    "D_follow": ("half_gain", "exit"),
    "D_distance": ("risk_distance", "recover"),
    "E_transfer": ("half_gain", "transfer"),
}
COSTS = (0., .0002)
EPS = .005


def build_signals(ticker, controls, selected):
    days = observed(ticker)["days"]
    market = sorted(read(ROOT/ticker/"market.json")["rows"], key=lambda b:b["session"])
    prices = {b["session"]:b for b in market}
    atr = {}
    for i in range(15, len(market)):
        atr[market[i]["session"]] = fmean(
            max(market[j]["high"],market[j-1]["close"])-min(market[j]["low"],market[j-1]["close"])
            for j in range(i-14,i))
    sources = {}
    audit = []
    for c in controls:
        saved = read_gzip(ROOT/ticker/(c["receipt"]+".json.gz"))
        assert saved["ticker"]==ticker and saved["bot"]==c["bot"]
        signals = {at(d["time"]) for d in saved["decisions"] if d.get("kind")=="market" and
                   d.get("approved") and d.get("side")==1 and at(d["knownAt"])<=at(d["time"])}
        sources[c["bot"]]=signals
        trades = saved["trades"]
        assert isclose(fsum(t["net"] for t in trades),float(c["pnl"]),abs_tol=.01)
        for t in trades:
            assert t["entry"]["quantity"]==t["exit"]["quantity"] and t["direction"]==1
            assert isclose(t["net"],t["gross"]-t["fees"],abs_tol=.001)
        for period,start,end in windows():
            active=[t for t in trades if start<=t["session"]<=end]
            net=fsum(t["net"] for t in active)
            turnover=fsum(t["entry"]["quantity"]*(t["entry"]["price"]+t["exit"]["price"]) for t in active)
            audit.append(dict(ticker=ticker,bot=c["bot"],category=c["category"],receipt=c["receipt"],
                period=period,admitted_sessions=sum(start<=s<=end for s in saved["sessions"]),
                trades=len(active),profit=net,fees=fsum(t["fees"] for t in active),
                loss=fsum(max(0,-t["net"]) for t in active),turnover=turnover,
                opened_long_signals=sum(start<=t.date().isoformat()<=end for t in signals),
                stressed_net=net-turnover*.0002))
    winner = selected.get(ticker)
    approved = sources[winner] if winner else set()
    tape = {}
    for day,info in sorted(days.items()):
        if day<FIRST or day>LAST:continue
        bars=info["bars"]
        if not bars:continue
        opening,close=calendar()[day]
        start=at(bars[0]["timestamp"])
        ref=bars[0]["open"] if start==opening else None
        signals=defaultdict(dict)
        hours=[]
        armed=None
        day_arm=None
        packed=[]
        for i,b in enumerate(bars):
            t,known=at(b["timestamp"]),at(b["availableAfter"])
            assert opening<=t<known<=close and known==t+FIVE
            assert not packed or packed[-1][1]<=t
            packed.append((t,known,b["open"],b["low"],b["high"],b["close"]))
            if ref is None or known>=close-FIVE:continue
            price=b["close"]
            below=price<ref
            confirmed=bool(i and packed[-2][1]==t and price>packed[-2][4])
            if not below:
                armed=day_arm=None
            def issue(method,base=ref):
                if price<base:
                    signals[method][i]=(known,price,base)
            if below and confirmed:
                if armed is not None and known>armed:issue("atr_then_5m")
                if day_arm is not None and known>day_arm:issue("day_then_5m")
            if below and known in approved:
                issue("selected_day")
                day_arm=known
            for method in SIGNALS[5:]:
                if below and known in sources[method]:issue(method)
            if (known-opening).total_seconds()%3600 or i<11:continue
            hour=packed[i-11:i+1]
            if hour[0][0]!=known-timedelta(hours=1):continue
            if below:
                issue("hourly_dip")
                if ref-price>=.25*atr[day]:armed=known
                if hours and hours[-1][0]+timedelta(hours=1)==known and hours[-1][1]<hours[-1][2] and price>hours[-1][1]:
                    issue("hourly_recovery")
            hours.append((known,price,hour[0][2]))
        assert packed[-1][1]==close, (ticker,day,"no closing observation")
        tape[day]=(packed,signals,not info["complete"])
    return prices,tape,audit


def windows():
    return (("development",FIRST,"2026-09-21"),("validation",HOLDOUT,LAST),("annual",FIRST,LAST))


def parent_history(host,prices,tape):
    decisions={r["session"]:r for r in host["decisions"]}
    by_date=defaultdict(list)
    for f in host["fills"]:by_date[f["session"]].append(f)
    cash=host["initial"]
    qty=0
    basis=realized=grossloss=fees=0.
    out=[]
    for mark in host["equity"]:
        day=mark["session"]
        d=decisions[day]
        bars,signals,gap=tape[day]
        assert at(d["cutoff"])<calendar()[day][0]
        prior_qty=qty
        add=exit_order=None
        stop_bar=None
        # Use only the prior decision and the first observed breach to locate an
        # intraday stop. Daily booking timestamps do not supply intraday times.
        stop=d.get("stop")
        if stop and prior_qty and d["action"]!="EXIT":
            stop_bar=next((i for i,b in enumerate(bars) if b[3]<=stop+1e-7),None)
        event_loss=None
        for f in by_date[day]:
            q=f["quantity"]
            principal=q*f["price"]
            fee=f["tradeCost"]
            fees+=fee
            if f["orderType"]=="market":
                assert isclose(f["price"],prices[day]["open"],abs_tol=.0001)
            else:
                assert f["orderType"]=="stop" and f["side"]=="sell" and stop_bar is not None,(host["ticker"],day,d,f)
            if f["side"]=="buy":
                if qty:
                    assert d["action"]=="ADD" and f["orderType"]=="market"
                    add=f
                qty+=q
                basis+=principal+fee
                cash-=principal+fee
            else:
                assert qty==q and exit_order is None
                exit_order=f
                closed=principal-fee-basis
                realized+=closed
                event_loss=max(-closed,0.)
                grossloss+=event_loss
                cash+=principal-fee
                qty=0
                basis=0.
        if exit_order is None or exit_order["orderType"]!="stop":
            assert stop_bar is None or not qty,(host["ticker"],day,"unmatched stop")
            stop_bar=None
        open_qty=qty if stop_bar is None else exit_order["quantity"]
        open_cash=cash if stop_bar is None else cash-open_qty*exit_order["price"]+exit_order["tradeCost"]
        quote=prices[day]["close"]
        assert cash>=-EPS and isclose(cash+qty*quote,mark["equity"],abs_tol=.01)
        assert isclose(realized+qty*quote-basis,mark["equity"]-host["initial"],abs_tol=.01)
        out.append(dict(day=day,bars=bars,signals=signals,gap=gap,quote=quote,open_qty=open_qty,
            open_cash=open_cash,add=add,exit_order=exit_order,stop_bar=stop_bar,prior_qty=prior_qty,
            allowed=bool(open_qty and host["support"][day]),cash=cash,qty=qty,
            equity=mark["equity"],realized=realized,open_mark=qty*quote-basis,
            loss=grossloss,event_loss=event_loss,fees=fees,principal=basis))
    assert len(out)==250 and [r["day"] for r in out]==sorted(tape)
    return out

def replay(host, history, cohort, timing, policy, slip, period, first, last, winner,*,budget=None):
    mode, treatment = POLICIES[policy]
    symbol=host["ticker"]
    # Every control carries the same cash reserve. No draw on parent cash,
    # whose future orders and fees remain fully funded on their original terms.
    cap=host["initial"]*.10
    limit_cash=cap if budget is None else budget
    assert 0<limit_cash<=cap
    risk=host["initial"]*.0025
    previous=next((s for s in reversed(history) if s["day"]<first),None)
    initial=(previous["equity"] if previous else host["initial"])+cap
    initial_real=previous["realized"] if previous else 0.
    initial_loss=previous["loss"] if previous else 0.
    initial_unreal=previous["open_mark"] if previous else 0.
    cashflow=realized=losses=extra_fees=avoided_fees=0.
    lot=None
    equity=[]
    events=[]
    trades=[]
    stats=Counter()
    occupied=peak_lot=peak_locked=lowest=0.
    min_cash=initial
    group=f"{cohort}|{symbol}|{timing}|{policy}|{round(10000*slip)}|{period}"
    if budget is not None:group+=f"|{int(budget)}"
    mult_buy=(1+slip)*(1+FEE)
    mult_sell=(1-slip)*(1-FEE)

    def log(kind,stamp,**parts):
        events.append(dict(id=group,kind=kind,when=stamp.isoformat(),lot=lot["lot"] if lot else None,**parts))

    def retain(stamp,px):
        if not lot.get("held"):
            lot["held"]=stamp.isoformat()
            stats["retained"]+=1
            log("retain",stamp,basis=lot["basis"],quantity=lot["q"],mark=lot["q"]*px-lot["basis"])

    def sell(stamp,price,reason,clock):
        nonlocal cashflow,realized,lot,losses,extra_fees
        q=lot["q"]
        assert not lot.get("transfer")
        executed=price*(1-slip)
        proceeds=q*executed*(1-FEE)
        gain=proceeds-lot["basis"]
        cashflow+=proceeds
        realized+=gain
        extra_fees+=q*executed*FEE
        losses+=max(-gain,0)
        stats["exits"]+=1
        stats["profitable"]+=int(gain>0)
        stats[reason]+=1
        if lot.get("held"):
            stats["retained_profitable"]+=int(gain>0)
        trades.append(dict(id=group,**lot,exit=stamp.isoformat(),exit_price=executed,
            reason=reason,exit_clock=clock,net=gain,increment=gain))
        lot=None

    for s in history:
        day=s["day"]
        if not first<=day<=last:continue
        tape=s["bars"]
        signal=s["signals"].get(timing,{})
        start=tape[0][0]
        pending=None
        busy=bool(lot)
        valid=s["allowed"]
        stop_bar=s["stop_bar"]
        add=s["add"]
        if add:stats["parent_adds"]+=1
        if lot and s["gap"]:lot["gap"]=True
        if lot and not lot.get("transfer") and treatment=="transfer" and add and lot.get("held") and valid:
            stats["add_overlap"]+=1
            # Net whole shares against a confirmed order; never add to the
            # parent's original share count or count its released cash twice.
            if lot["q"]<=add["quantity"] and lot["basis"]<=add["price"]*add["quantity"]+add["tradeCost"]+EPS:
                avoided=lot["q"]*(add["price"]+add["tradeCost"]/add["quantity"])
                cashflow+=avoided
                avoided_fees+=lot["q"]*add["tradeCost"]/add["quantity"]
                lot.update(transfer=start.isoformat(),replaced=avoided,order=add["orderId"])
                stats["transferred"]+=1
                log("transfer",start,quantity=lot["q"],basis=lot["basis"],order=add["orderId"],
                    original_order=add["quantity"],actual_purchase=add["quantity"]-lot["q"],
                    unrealized=lot["q"]*add["price"]-lot["basis"],realized_change=0)
            else:stats["add_too_small"]+=1
        if lot and not lot.get("transfer"):
            if not valid and treatment!="recover":
                sell(start,tape[0][2],"invalidation","open")
            elif not valid:
                lot["separate_recovery"]=True
                stats["post_exit_days"]+=1
        assert cap+cashflow>=-EPS,(group,day,"insufficient reserve")
        min_cash=min(min_cash,s["open_cash"]+cap+cashflow)
        if lot and lot.get("transfer") and s["exit_order"]:
            ex=s["exit_order"]
            stamp=tape[stop_bar][1] if stop_bar is not None else start
            net=lot["q"]*(ex["price"]-ex["tradeCost"]/ex["quantity"])-lot["basis"]
            delta=lot["replaced"]-lot["basis"]
            realized+=delta
            # The original exit already includes these shares.
            losses+=max(0,s["event_loss"]-delta)-s["event_loss"]
            stats["parent_exits"]+=1
            trades.append(dict(id=group,**lot,exit=stamp.isoformat(),exit_price=ex["price"],
                reason="parent_exit",exit_clock="within_bar" if stop_bar is not None else "open",
                net=net,increment=delta))
            lot=None
        if lot and lot.get("transfer"):
            assert s["qty"]>=lot["q"]
        if (lot and not lot.get("transfer")) or (not busy and valid and signal):
            for i,(t,end,op,lo,hi,price) in enumerate(tape):
                final=i==len(tape)-1
                if stop_bar is not None and (i>stop_bar or (i==stop_bar and op<=s["exit_order"]["price"]+1e-7)):
                    valid=False
                if pending:
                    expected,limit,target,q,ref,allocation=pending
                    pending=None
                    touch=s.get("touches",{}).get(timing,{}).get(i-1)
                    ceiling=touch.get("entry_ceiling",touch["high"]) if touch else None
                    inside=touch is None or (touch["low"]<op<ceiling and touch["low"]<op*(1+slip)<ceiling)
                    if touch is not None and not inside:stats["zone_rejects"]+=1
                    if valid and t==expected and op<=limit and inside:
                        assert s["open_qty"]>0 and t>start and not busy
                        cost=op*mult_buy*q
                        assert cost<=allocation+EPS and cost<=cap+cashflow+EPS
                        cashflow-=cost
                        extra_fees+=op*(1+slip)*q*FEE
                        min_cash=min(min_cash,s["open_cash"]+cap+cashflow)
                        peak_lot=max(peak_lot,cost)
                        stats["entries"]+=1
                        busy=True
                        lot=dict(lot=group+"|"+t.isoformat(),entry=t.isoformat(),entry_price=op*(1+slip),
                            entry_fee=op*(1+slip)*q*FEE,basis=cost,q=q,ref=ref,target=target,
                            high=op,low=op,stop=None,held=None,transfer=None,recovered=None,gap=s["gap"],
                            parent_shares=s["open_qty"],parent_cash=s["open_cash"],allocation=allocation,
                            cash_after=s["open_cash"]+cap+cashflow,remaining=min(limit_cash-cost,limit_cash+cashflow))
                        if touch is not None:
                            assert 1<=touch["number"]<=2 and at(touch["cutoff"])<=t
                            lot.update(touch=touch["number"],trade_low=touch["low"],trade_high=touch["high"],touch_time=touch["time"])
                        log("fill",t,quantity=q,basis=cost,parent_shares=s["open_qty"],remaining=lot["remaining"],
                            touch=lot.get("touch"),trade_low=lot.get("trade_low"),trade_high=lot.get("trade_high"))
                    else:
                        stats["cancelled"]+=1
                        log("expire",t,reserved=0)
                if lot:
                    floor_price=lot["basis"]/lot["q"]/mult_sell
                    protective=lot["entry_price"]*.98 if treatment=="protect" else None
                    stop=lot["stop"] or protective
                    if not valid and treatment!="recover":
                        # A daily stop is only observable after its containing
                        # five-minute bar, except for an opening breach.
                        if stop_bar==i and s["exit_order"] and op<=s["exit_order"]["price"]+1e-7:
                            sell(t,op,"invalidation","open")
                            break
                        if stop_bar is not None and i>stop_bar:
                            sell(t,op,"invalidation","open")
                            break
                    if not valid:lot["separate_recovery"]=True
                    if stop and op<=stop:
                        lot["low"]=min(lot["low"],op)
                        sell(t,op,"gap","open")
                        break
                    if mode=="target" and op>=lot["target"]:
                        sell(t,op,"target_exit","open")
                        break
                    lot["low"]=min(lot["low"],lo)
                    if stop and lo<=stop:
                        sell(end,stop,"trail_exit" if lot["stop"] else "hard_stop","within_bar")
                        break
                    if mode=="target" and hi>=lot["target"]:
                        sell(end,lot["target"],"target_exit","within_bar")
                        break
                    lot["high"]=max(lot["high"],hi)
                    if lot["high"]>=lot["target"] and lot["high"]>floor_price:
                        if not lot["recovered"]:
                            lot["recovered"]=end.isoformat()
                            log("arm",end,high=lot["high"],threshold=lot["target"])
                        candidate=(floor_price+lot["high"])/2 if mode=="half_gain" else lot["high"]-.01*lot["entry_price"]
                        if candidate>floor_price:
                            lot["stop"]=max(lot["stop"] or 0.,candidate)
                    # A stopped-out recovery is never credited before a fill.
                    if treatment!="protect" and not lot.get("held") and price<floor_price and (
                            final or (i and t>at(lot["entry"]) and price<tape[i-1][3])):
                        retain(end,price)
                    if final:
                        if treatment=="protect" or price>=floor_price or (not valid and treatment!="recover"):
                            sell(end,price,"scheduled_exit","close")
                        else:
                            retain(end,price)
                        break
                if i==stop_bar:valid=False
                if not busy and valid and not final and i in signal:
                    expected,prior,ref=signal[i]
                    rule=s.get("touches",{}).get(timing,{}).get(i,{})
                    target=rule.get("goal",(ref+prior)/2)
                    if prior*mult_buy>=target*mult_sell:continue
                    limit=min(prior*1.001,target*mult_sell/mult_buy)
                    allocation=min(limit_cash,limit_cash+cashflow,.25*s["open_qty"]*prior)
                    units=floor(min(allocation/(limit*mult_buy),risk/(limit*(mult_buy-.98*mult_sell))))
                    if units<1:continue
                    reserved=limit*mult_buy*units
                    assert reserved<=allocation+EPS and expected==end
                    pending=(expected,limit,target,units,ref,allocation)
                    stats["orders"]+=1
                    log("reserve",end,reserved=reserved,available=s["open_cash"]+cap+cashflow-reserved,
                        remaining=min(limit_cash,limit_cash+cashflow)-reserved,quantity=units)
        assert not pending
        assert cap+cashflow>=-EPS and s["cash"]>=-EPS
        market_value=lot["q"]*s["quote"] if lot else 0.
        extra_mark=market_value-lot["basis"] if lot else 0.
        transferred=bool(lot and lot.get("transfer"))
        delta=cashflow+(0. if transferred else market_value)
        outstanding=lot["basis"] if lot else 0.
        if lot:
            assert lot["held"] and not lot["basis"]>limit_cash+EPS
            occupied+=outstanding
            peak_locked=max(peak_locked,outstanding)
            lowest=min(lowest,extra_mark)
            stats["nights"]+=1
        if transferred:
            assert isclose(delta-realized,lot["replaced"]-lot["basis"],abs_tol=EPS)
        else:
            assert isclose(delta-realized,extra_mark,abs_tol=EPS)
        parent=s["equity"]+cap-initial
        parent_real=s["realized"]-initial_real
        assert isclose(parent,parent_real+s["open_mark"]-initial_unreal,abs_tol=.02)
        equity.append([day,parent,parent+delta,delta,parent_real,parent_real+realized,realized,
                       extra_mark,outstanding,s["open_mark"],market_value,s["cash"]+cap+cashflow,
                       s["qty"],lot["q"] if lot else 0,int(transferred),min(limit_cash+cashflow,limit_cash-(0 if transferred else outstanding))])
    assert stats["entries"]==len(trades)+int(bool(lot))
    assert stats["orders"]==stats["entries"]+stats["cancelled"]
    assert isclose(realized,fsum(t["increment"] for t in trades),abs_tol=EPS)
    last_s=next(s for s in reversed(history) if first<=s["day"]<=last)
    def drawdown(k):
        peak=initial
        worst=0.
        for row in equity:
            peak=max(peak,initial+row[k])
            worst=max(worst,1-(initial+row[k])/peak)
        return worst
    def hours(old,new):
        return (at(new)-at(old)).total_seconds()/3600
    recoveries=[hours(t["held"],t["exit"]) for t in trades if t["held"] and t["net"]>0]
    from statistics import median
    row=dict(id=group,ticker=symbol,host=host["bot"],parent_receipt=host["receipt"],cohort=cohort,method=timing,
        day_source=winner if timing in ("selected_day","day_then_5m") else timing if timing in SIGNALS[5:] else None,
        policy=policy,period=period,first=first,last=last,slippage_bp=round(slip*10000),
        capital=initial,host_realized=parent_real,host_marked=parent,host_open=last_s["open_mark"],
        host_open_start=initial_unreal,host_losses=last_s["loss"]-initial_loss,
        hosted_realized=parent_real+realized,hosted_marked=parent+delta,incremental_realized=realized,
        incremental_marked=delta,hosted_open=last_s["open_mark"]+delta-realized,
        hosted_losses=last_s["loss"]-initial_loss+losses,incremental_fees=extra_fees-avoided_fees,
        host_dd=drawdown(1),hosted_dd=drawdown(2),peak_scalp_basis=peak_lot,min_free_cash=min_cash,
        retained_basis=outstanding,retained_value=market_value,retained_open=extra_mark,
        retained_hours=hours(lot["held"],last_s["bars"][-1][1].isoformat()) if lot else None,
        worst_retained_mark=lowest,overnight_basis_sessions=occupied,peak_carry=peak_locked,
        per_1000=1000*delta/peak_lot if peak_lot else None,open_lots=int(bool(lot)),
        median_recovery_hours=median(recoveries) if recoveries else None,
        overlap_gap=sum(t["gap"] for t in trades)+int(bool(lot and lot["gap"])))
    for key in ("entries","exits","profitable","orders","cancelled","retained","transferred","parent_exits",
                "parent_adds","retained_profitable","trail_exit","gap","hard_stop","target_exit","invalidation",
                "cash_recall","post_exit_days","nights","add_overlap","add_too_small"):
        row[key]=stats[key]
    row["zone_rejects"]=stats["zone_rejects"]
    row["allocation"]=limit_cash
    return row,equity,trades,events,lot

def analyze():
    import csv,json,gzip
    OUT.mkdir(exist_ok=True)
    hosts=records("swing-hosts.csv")
    selected={r["ticker"]:r["bot"] for r in records("day-entry-sources.csv") if r["selected"]=="True"}
    controls=defaultdict(list)
    for row in records("session-backtests.csv"):controls[row["ticker"]].append(row)
    original=records("baseline-annual-results.csv")
    baseline={r["annual_receipt_id"]:r for r in original}
    assert len(hosts)==len(controls)==18 and len(baseline)==1872
    assert all(len(group)==20 for group in controls.values())
    assert len({r["receipt"] for group in controls.values() for r in group})==360
    scores=[]; trades=[]; events=[]; active=[]; audit=[]; parents=[]; chart=[]
    def write(name,rows):
        if not rows:return
        with (OUT/(name+".csv")).open("w",encoding="utf-8-sig",newline="") as stream:
            writer=csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            writer.writeheader()
            writer.writerows(rows)
    with gzip.open(OUT/"all-equity.jsonl.gz","wt",encoding="utf8",compresslevel=2) as curves:
        for ref in hosts:
            ticker=ref["ticker"]
            prices,tape,day_rows=build_signals(ticker,controls[ticker],selected)
            audit.extend(day_rows)
            parent_files=[("primary",ROOT/ticker/"host-evidence.json.gz")]
            if (OUT/(ticker+"-channel.json.gz")).exists():
                parent_files.append(("channel",OUT/(ticker+"-channel.json.gz")))
            for cohort,filename in parent_files:
                host=read_gzip(filename)
                origin=baseline[host["receipt"]]
                assert origin["ticker"]==ticker and origin["bot"]==host["bot"]
                assert float(origin["development_pnl"])>0 and int(origin["development_closed_trades"])>0
                if cohort=="primary":assert host["receipt"]==ref["receipt"]
                history=parent_history(host,prices,tape)
                assert isclose(history[-1]["equity"]-host["initial"],float(origin["annual_pnl"]),abs_tol=.01)
                assert isclose(history[-1]["realized"],float(origin["annual_realized"]),abs_tol=.01)
                parents.append(dict(ticker=ticker,cohort=cohort,bot=host["bot"],receipt=host["receipt"],
                    development=float(origin["development_pnl"]),annual=float(origin["annual_pnl"]),
                    validation_long_sessions=sum(r["allowed"] for r in history if r["day"]>=HOLDOUT),
                    actual_adds=sum(bool(r["add"]) for r in history if r["day"]>=HOLDOUT),
                    annual_adds=sum(bool(r["add"]) for r in history),
                    missing_sessions=sum(r["gap"] for r in history),
                    development_day_source=selected.get(ticker),config=origin["parameters"]))
                for period,first,last in windows():
                    for timing in SIGNALS:
                        for policy in POLICIES:
                            for slip in COSTS:
                                # The annual series is a continuous replay including development.
                                # Validation starts with the parent's actual carried account and no child.
                                summary,equity,lots,moves,position=replay(host,history,cohort,timing,policy,slip,
                                    period,first,last,selected.get(ticker))
                                if position:active.append(dict(id=summary["id"],**position,
                                    mark_value=summary["retained_value"],unrealized=summary["retained_open"],
                                    hours=summary["retained_hours"]))
                                scores.append(summary)
                                trades.extend(lots)
                                events.extend(moves)
                                curves.write(json.dumps([summary["id"],equity],allow_nan=False,separators=(",",":"))+"\n")
                                if period=="validation" and slip==.0002:
                                    chart.append(dict(**summary,curve=[[round(x,4) if type(x) is float else x for x in e] for e in equity]))
            print(ticker,len(scores),len(active),flush=True)
    assert len(parents)==25 and len(scores)==7200 and len(chart)==1200
    write("results",scores)
    write("closed-lots",trades)
    write("account-events",events)
    write("unrecovered",active)
    write("day-controls",audit)
    write("parents",parents)
    with (OUT/"quant-results.json").open("w",encoding="utf8") as stream:
        json.dump(dict(version=1,study="Trend Reversion Scalper",project="cc1deb71-d059-46b8-975d-e2473dacf132",
            deck="deck_builder",card="card_da2591b04e8e41e7",first=HOLDOUT,last=LAST,rows=chart),
            stream,separators=(",",":"),allow_nan=False)


if __name__=="__main__":
    analyze()
