import unittest
from contract58321_native import *

class TestContract58321Native(unittest.TestCase):
    def test_grid_tail_and_class_mass(self):
        d = score_distribution(1.35, 1.10, 15)
        q = validate_distribution(d, 1e-10)
        self.assertTrue(q['pass'])
        self.assertAlmostEqual(d.p1+d.px+d.p2, 1.0, places=12)
        self.assertAlmostEqual(sum(d.grid.values())+d.tail_mass, 1.0, places=10)
    def test_class_aggregation_matches_exact_score_cells(self):
        d = score_distribution(1.35, 1.10, 20)
        mass = sum(d.grid.values())
        p1 = sum(v for k,v in d.grid.items() if int(k.split('-')[0])>int(k.split('-')[1]))/mass
        px = sum(v for k,v in d.grid.items() if int(k.split('-')[0])==int(k.split('-')[1]))/mass
        p2 = sum(v for k,v in d.grid.items() if int(k.split('-')[0])<int(k.split('-')[1]))/mass
        self.assertAlmostEqual(d.p1,p1,places=12)
        self.assertAlmostEqual(d.px,px,places=12)
        self.assertAlmostEqual(d.p2,p2,places=12)
    def test_run2l_exact_survivor_tie_prefers_draw_when_available(self):
        # Run1=1 leaves X/2 tied; X wins the exact tie.
        draw_survivor_tie = Distribution({}, 0.0, 0.2, 0.4, 0.4, 1.0, 1.0)
        self.assertEqual(run2_hard_zero(draw_survivor_tie, "1")["selected"], "X")

        # Run1=X leaves 1/2 tied; with no draw available, stable class order picks 1.
        non_draw_survivor_tie = Distribution({}, 0.0, 0.4, 0.2, 0.4, 1.0, 1.0)
        self.assertEqual(run2_hard_zero(non_draw_survivor_tie, "X")["selected"], "1")

    def test_hard_zero_each_possible_class(self):
        d = score_distribution(1.4, 1.0, 15)
        for removed in CLASSES:
            out = run2_hard_zero(d, removed)
            self.assertEqual(out['conditional'][removed], 0.0)
            survivors = [c for c in CLASSES if c != removed]
            self.assertAlmostEqual(sum(out['conditional'][c] for c in survivors), 1.0, places=12)
            self.assertAlmostEqual(out['conditional'][survivors[0]], d.vector()[survivors[0]]/sum(d.vector()[c] for c in survivors), places=12)
    def test_run2_independent_namespace_and_inputs(self):
        a = RunConfig(1.4, 1.0, seed=10)
        b = RunConfig(1.2, 1.1, seed=20)
        out = execute_pair(a,b)
        self.assertEqual(out['run1']['manifest']['namespace'], 'RUN1')
        self.assertEqual(out['run2l']['manifest']['namespace'], 'RUN2L')
        self.assertNotEqual(out['run1']['manifest']['derived_fingerprint'], out['run2l']['manifest']['derived_fingerprint'])
        self.assertNotEqual(out['run1']['distribution']['p1'], out['run2l']['distribution']['p1'])
    def test_mc_reproducibility_and_mcse(self):
        c = RunConfig(1.2, 0.9, samples=5000, seed=123)
        a,b = monte_carlo(c),monte_carlo(c)
        self.assertEqual(a,b)
        for k in CLASSES:
            p=a['probabilities'][k]
            self.assertAlmostEqual(a['mcse'][k], (p*(1-p)/c.samples)**0.5, places=15)
    def test_log_effect_requires_valid_numbers(self):
        self.assertGreater(apply_log_effects(1.2, {'verified_press_effect':0.03}), 1.2)
        with self.assertRaises(ValueError): apply_log_effects(1.2, {'unknown':float('nan')})
    def test_invalid_inputs_fail_closed(self):
        with self.assertRaises(ValueError): score_distribution(-1,1)
        with self.assertRaises(ValueError): run2_hard_zero(score_distribution(1,1),'D')
    def test_run1_returns_exactly_one_valid_class(self):
        for lh,la in [(1.8,0.7),(1.0,1.0),(0.7,1.8)]:
            self.assertIn(select_run1(score_distribution(lh,la)), CLASSES)


    def test_adaptive_grid_expands_instead_of_blocking_run1(self):
        d=score_distribution(8.0,7.0,max_goals=3,tail_tolerance=1e-12)
        self.assertLessEqual(d.tail_mass,1e-12)
        self.assertGreater(max(int(k.split('-')[0]) for k in d.grid),3)
        self.assertIn(select_run1(d), CLASSES)
        self.assertAlmostEqual(sum(d.vector().values()),1.0,places=12)

    def test_1x2_uses_full_skellam_space_not_renormalized_grid(self):
        from scipy.stats import skellam
        d=score_distribution(8.0,7.0,max_goals=2,tail_tolerance=1e-12)
        self.assertAlmostEqual(d.p1,float(skellam.sf(0,8.0,7.0)),places=12)
        self.assertAlmostEqual(d.px,float(skellam.pmf(0,8.0,7.0)),places=12)
        self.assertAlmostEqual(d.p2,float(skellam.cdf(-1,8.0,7.0)),places=12)

    def test_high_rate_inputs_expand_support_without_fixed_cutoff(self):
        d=score_distribution(25.0,22.0,max_goals=15,tail_tolerance=1e-10)
        self.assertLessEqual(d.tail_mass,1e-10)
        self.assertGreater(max(int(k.split('-')[0]) for k in d.grid),15)
        self.assertAlmostEqual(sum(d.vector().values()),1.0,places=12)

    def test_run2l_preserves_independent_pick_before_hard_zero(self):
        cfg1 = RunConfig(2.0, 1.0)
        cfg2 = RunConfig(2.0, 1.0, seed=58322)
        pair = execute_pair(cfg1, cfg2)
        self.assertEqual(pair["run2l"]["independent_selected"], pair["run1"]["selected"])
        self.assertEqual(pair["run2l"]["hard_zero"]["removed_class"], pair["run1"]["selected"])
        self.assertNotEqual(pair["run2l"]["hard_zero"]["selected"], pair["run1"]["selected"])

if __name__ == '__main__': unittest.main()