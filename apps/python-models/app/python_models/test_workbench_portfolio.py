# Entity: Trading
# Relationship: Verifies shared-capital reservations and symbol-local principal against deterministic overlapping fills.

from decimal import Decimal
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app.python_models.quant_study_policy import principal_balances
from app.python_models.workbench_portfolio import PortfolioBuyingPower


class PortfolioAccountingTests(TestCase):
    def test_simultaneous_reservations_and_partial_fills(self):
        funding=PortfolioBuyingPower({'SPY':Decimal(60000),'USO':Decimal(40000)},Decimal('.0005'))
        spy=SimpleNamespace(identifier='one',quantity=800,transactions=[],is_active=lambda:True)
        uso=SimpleNamespace(identifier='two',quantity=800,transactions=[],is_active=lambda:True)
        self.assertTrue(funding.reserve(spy,'SPY',100,funding.available('SPY',100000,0,100)))
        self.assertEqual(spy.quantity,599)
        self.assertTrue(funding.reserve(uso,'USO',100,funding.available('USO',100000,0,100)))
        self.assertEqual(uso.quantity,399)
        spy.transactions.append(SimpleNamespace(quantity=200))
        self.assertEqual(funding.available('SPY',79990,200,100,order_id='one'),Decimal(40000))
        self.assertEqual(funding.available('USO',79990,0,100,order_id='two'),Decimal(40000))

    def test_sale_releases_only_the_sold_symbols_lots(self):
        def fill(symbol,side,price):
            return dict(symbol=symbol,side=side,price=price,quantity=1,tradeCost=1.)
        fills=[fill('SPY','buy',750.),fill('USO','buy',150.),fill('USO','sell',170.)]
        balances=[(principal,cash_used) for _,principal,cash_used in principal_balances(fills)]
        self.assertEqual(balances,[(750.,751.),(900.,902.),(750.,733.)])

    def test_portfolio_breeds_training_receipts_under_one_hundred_percent(self):
        from app.python_models.quant_count_studies import DATA
        with patch.object(sys,'path',[str(DATA),*sys.path]):
            from evolve_frogtrader import next_portfolio_population
        definition=dict(weightPercents=[25,50,75],objectives={'pnl':'max','peak_commitment':'min'},limits={},
                        evolution=dict(seed=443,population=4,tournament=2,crossover=1.,mutation=1.))
        pinned=[dict(ticker=ticker,receiptId=ticker+'-receipt',phase='training',metrics={'pnl':100},
                     eligibility={'eligibleForValidation':True}) for ticker in ('SPY','GLD','USO')]
        seeds=next_portfolio_population(definition,pinned,0,[],4)
        self.assertEqual(len(seeds),4)
        for genome in seeds:
            self.assertGreaterEqual(len(genome['members']),2)
            self.assertLessEqual(sum(member['weight'] for member in genome['members']),1.)
        training=[dict(genome=g,status='completed',phase='training',metrics={'pnl':100,'peak_commitment':900}) for g in seeds]
        rejected=dict(training[0],phase='validation')
        self.assertEqual(next_portfolio_population(definition,pinned,1,[rejected],2),[])
        children=next_portfolio_population(definition,pinned,1,training,2)
        self.assertEqual(len(children),2)
        self.assertTrue(all(g['parents'] and g['id'] not in {s['id'] for s in seeds} for g in children))

    def test_portfolio_plan_rejects_holdout_seen_by_constituent(self):
        from app.python_models.quant_count_studies import PortfolioStudyPlan, portfolio_study_plan
        from app.python_models.trading_contract import TradingBoundaryError
        selection=PortfolioStudyPlan.model_validate(dict(
            receipts=[dict(studyId='d0e54365-c082-488d-9af6-a94dffc0d307',solution=key) for key in ('a','b')],
            first='2026-10-29',last='2026-11-02',validationStart='2026-11-02',weightPercents=[25,50],
            trainingBudget=8,generations=2,validationBudget=2))
        scope=dict(symbols=['SPY','USO'],scoredSessions=['2026-10-29','2026-10-30','2026-11-02'])
        receipts=[dict(ticker=ticker,trainedThrough='2026-10-30') for ticker in scope['symbols']]
        self.assertEqual(portfolio_study_plan(selection,scope,receipts)['startingCapital'],100000)
        receipts[1]['trainedThrough']='2026-11-02'
        with self.assertRaisesRegex(TradingBoundaryError,'optimized using part of the proposed portfolio holdout'):
            portfolio_study_plan(selection,scope,receipts)
