# Entity: Trading
# Relationship: Checks decision-time harvest warnings and profitable Count inventory on the previously flipped original winners.

from decimal import Decimal
from collections import Counter

from dynamic_policy import SYSTEM, load, permission
from research_strategy import BASE, profit_limit
from run import ANNUAL, INPUTS, replay, series, write_csv


def diagnose(bundle):
    policy=load(bundle)
    sessions={ticker:{row['availableAfter']:row['session'] for row in replay.read(
                  ANNUAL/'market'/f'{ticker}-daily.json')['rows']} for ticker in policy}
    for case in bundle['cases']:
        if not replay.eligible(case) or not case['fills']:
            continue
        ticker,bot=case['ticker'],case['bot']
        original={(r['open']['session'],r['open']['side']):r for r in case['positions'] if r['pnl']>0}
        if not original:
            continue
        baseline=replay.read(series(case,BASE))
        ids=set(baseline['countAddOrderIds'])
        for position in baseline['positions']:
            opened=position['open']
            key=opened['session'],opened['side']
            if position['pnl']>=0 or key not in original:
                continue
            first_exit=min(r['session'] for r in position['closes'])
            adds=[f for f in position['adds'] if f['orderId'] in ids]
            side=1 if opened['side']=='buy' else -1
            earliest={}
            for cut,row in sorted(policy[ticker].items()):
                day=sessions[ticker][cut]
                if not opened['session']<=day<first_exit:
                    continue
                warning=permission(SYSTEM,policy[ticker],cut,side,1.)
                held=[f for f in adds if f['session']<=day]
                if not warning['warningReasons'] or not held:
                    continue
                rates=[Decimal(str(f['tradeCost']))/(Decimal(str(f['price']))*Decimal(str(f['quantity'])))
                       for f in held]
                if max(rates)-min(rates)>Decimal('0.00000001'):
                    raise ValueError(f'Mixed execution fee rates for {ticker}/{bot}/{opened["session"]}')
                lots=[(Decimal(str(f['quantity'])),Decimal(str(f['price']))) for f in held]
                quantity,limit=profit_limit(lots,side,Decimal(str(row['mark'])),max(rates))
                if quantity:
                    for reason in (*warning['warningReasons'],'any-warning'):
                        earliest.setdefault(reason,(day,float(quantity),float(limit)))
            result=dict(ticker=ticker,bot=bot,entry=opened['session'],side=opened['side'],exit=first_exit,
                        originalPnl=original[key]['pnl'],baselinePnl=position['pnl'],countAdds=len(adds))
            for reason in ('negative-immediate','observed-pre-zone','consensus-contact','any-warning'):
                day,quantity,price=earliest.get(reason,(None,0.,None))
                result.update({f'{reason}Day':day,f'{reason}PotentialShares':quantity,f'{reason}ProfitLimit':price})
            yield result


def main():
    rows=list(diagnose(replay.read(INPUTS)))
    assert len(rows)==57
    write_csv('consolidated-previous-winner-loss-warning-diagnostics.csv',rows)
    eligible=Counter()
    for r in rows:
        for warning in ('negative-immediate','observed-pre-zone','consensus-contact','any-warning'):
            eligible[warning]+=bool(r[f'{warning}Day'])
    print('profitable Count lots at a pre-exit warning',dict(eligible),flush=True)


if __name__=='__main__':
    main()
