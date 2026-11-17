"""Focused offline protocol checks; these are not claims of predictive skill."""
# Entity: Trading
# Relationship: Verifies research cutoff isolation, window identity, task loss conventions and gap handling independently of model usefulness.

import importlib.util
from pathlib import Path
import unittest
import numpy as np

HERE=Path(__file__).parent
spec=importlib.util.spec_from_file_location('discovery',HERE/'trading-model-discovery.py')
study=importlib.util.module_from_spec(spec);spec.loader.exec_module(study)


class ProtocolTests(unittest.TestCase):
    def test_manifest_has_100_distinct_concepts(self):
        rows=study.specification()
        self.assertEqual(len(rows),100)
        self.assertEqual(len({r['id'] for r in rows}),100)
        self.assertGreaterEqual(len({r['method'] for r in rows}),12)

    def test_future_perturbation_leaves_features_unchanged(self):
        d=study.data()['SPY/1Hour'];i=len(d['close'])-30
        before=study.make_example('SPY','1Hour',i,12)
        originals={k:d[k].copy() for k in ['close','high','low','open','volume']}
        try:
            for k in originals:d[k][i+1:]*=2
            after=study.make_example('SPY','1Hour',i,12)
            for key in before['features']:np.testing.assert_array_equal(before['features'][key],after['features'][key])
            self.assertEqual(before['threshold'],after['threshold'])
            self.assertNotEqual(before['targets']['return_'],after['targets']['return_'])
        finally:
            for key,values in originals.items():d[key][:]=values

    def test_all_training_targets_complete_at_cutoff(self):
        windows=study.read(study.OUT/'windows.json')
        candidate=next(c for c in study.specification() if c['id']=='ridge-return-returns-pooled')
        for tf in study.FRAMES:
            d=study.data()[f'SPY/{tf}'];window=windows[tf][9]
            i=d['index'][study.pd.Timestamp(window['origin']).isoformat()]
            q=study.make_example('SPY',tf,i,study.HORIZONS[tf])
            rows=study.train_set(candidate,q,study.HORIZONS[tf])
            self.assertTrue(all(r['labelEnd']<=q['cutoff'] for r in rows))
            self.assertTrue(all(r['cutoff']<q['cutoff'] for r in rows))

    def test_calendar_gap_is_not_a_return(self):
        d={'close':np.array([10.,11.,90.,91.]),'slot':np.array([0,1,8,9])}
        np.testing.assert_array_equal(study.predictors().contiguous(d),[90.,91.])

    def test_paired_forecast_target_timestamps(self):
        windows=study.read(study.OUT/'windows.json')
        for tf in study.FRAMES:
            d=study.data()[f'SPY/{tf}'];w=windows[tf][9];i=d['index'][study.pd.Timestamp(w['origin']).isoformat()]
            self.assertEqual([r['timestamp'] for r in d['rows'][i+1:i+1+study.HORIZONS[tf]]],
                [study.pd.Timestamp(t).isoformat() for t in w['targets']])

    def test_losses_and_censoring(self):
        self.assertEqual(study.loss('direction',[0,1,0],1,1),0)
        self.assertEqual(study.loss('quantiles',[1,2,3],2,1),(0.1+0.1)/3)
        self.assertEqual(study.loss('time_event',[1,1,1],4,3),0)
        self.assertAlmostEqual(study.loss('variance',2,2,1),np.log(2)+1)

    def test_selected_source_identity_changes_with_candidate(self):
        self.assertNotEqual(study.recipe_hash('ridge-return-returns-single'),study.recipe_hash('ridge-return-returns-pooled'))


if __name__=='__main__':unittest.main()
