# Entity: Trading
# Relationship: Verifies shared-capital reservations and constituent-local positions against deterministic overlapping fills.

from datetime import datetime
from decimal import Decimal
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app.python_models.quant_study_policy import principal_balances
from app.python_models.workbench_portfolio import PortfolioBuyingPower, portfolio_strategy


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

    def test_two_constituents_in_same_symbol_keep_separate_positions_and_lots(self):
        class Account:
            broker=None
            cash=100000

            def get_cash(self): return self.cash
            def get_datetime(self): return datetime(2026,11,2)

        def same_symbol_strategy(host,*_args,**_options):
            class Bot(host):
                def initialize(self): pass
                def on_filled_order(self,position,*_args): self.last_quantity=position.quantity
                on_partially_filled_order=on_filled_order
            return Bot

        members={key:dict(bot='buy_and_hold',symbol='SPY',weight=.5,settings={}) for key in ('a','b')}
        history={'SPY':[dict(session='2026-10-30',close=100)]}
        with patch('app.python_models.workbench_portfolio.strategy_for',side_effect=same_symbol_strategy):
            book=portfolio_strategy(Account,members,history,100000,0,[])()
            book.initialize()
        fills=[]
        for identifier,constituent,side,price,quantity in [('open-a','a','buy',100,3),('open-b','b','buy',105,2),('exit-b','b','sell',110,2)]:
            order=SimpleNamespace(identifier=identifier,side=side)
            book.order_owners[identifier]=constituent
            book.on_filled_order(None,order,price,quantity,1)
            fills.append(dict(symbol='SPY',constituentId=constituent,side=side,price=price,quantity=quantity,tradeCost=0))
        self.assertEqual(book.components['a'].get_position('SPY').quantity,3)
        self.assertEqual(book.components['b'].get_position('SPY').quantity,0)
        self.assertEqual(book.constituent_quantity(order),0)
        self.assertEqual(book.components['a'].last_quantity,3)
        self.assertEqual(list(principal_balances(fills))[-1][1],300)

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

    def test_paper_contract_pins_frozen_portfolio_without_losing_constituent_identity(self):
        from app.python_models.trading_bot_contracts import contract_constituent, pinned_validation
        from app.python_models.trading_contract import TradingBoundaryError

        members=[dict(receiptId=key,ticker='SPY',weight=weight,config={'settings':{'length':length}},
                      policy={'authorization':'raw','pyramid_strength':strength})
                 for key,weight,length,strength in [('a',.2,8,.5),('b',.3,13,1.5)]]
        study=dict(candidates=[],definition=dict(timeframe='1Day',countProfile='profit16',limits={},last='2026-11-25',
                                  evolution=dict(validationStart='2026-11-23')),
                   strategy={'startingCapital':100000},portfolio={'selection':{}},models={'directional':[],'volatility':[]},
                   reference='original-inputs',search={'frozen':['winner'],'generations':[{'train_end':'2026-11-20'}]})
        result=dict(id='holdout',phase='validation',status='completed',genome={'id':'winner','members':members},
                    metrics={'pnl':10.,'fees':2.,'drawdown':.01,'peak_commitment':1000.},
                    equity=[{'equity':100010.}],fills=[{'tradeCost':2.}],
                    clock={'start':'2026-11-23T05:00:00Z','end':'2026-11-26T01:00:00Z'})
        stored=pinned_validation(study,[result],'holdout')
        contract={'pinned_configuration':stored}
        self.assertEqual(contract_constituent(contract,'SPY','b')['strategy'],members[1]['config'])
        self.assertEqual(contract_constituent(contract,'SPY','a')['policy']['pyramid_strength'],.5)
        with self.assertRaisesRegex(TradingBoundaryError,'exact_constituent_required'):
            contract_constituent(contract,'SPY')
        with self.assertRaisesRegex(TradingBoundaryError,'frozen_validation_receipt'):
            pinned_validation(study,[dict(result,phase='training')],'holdout')
