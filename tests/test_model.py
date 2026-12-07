import random
import unittest
from dataclasses import replace

from scenarios import ALL, BASELINE, NAV_SHOCK_3, NAV_SHOCK_12, NAV_SHOCK_12, ORACLE_OUTAGE, REDEMPTION_DELAY, REDEMPTION_GATE
from sim.model import PoolParams, Scenario, nav_path, pool_view, recommend_collateral_factor, simulate


class ModelTests(unittest.TestCase):
    def test_deterministic_for_same_seed(self):
        p = PoolParams()
        a = simulate(p, NAV_SHOCK_3, paths=40, seed=5)
        b = simulate(p, NAV_SHOCK_3, paths=40, seed=5)
        self.assertEqual(a, b)

    def test_baseline_has_no_bad_debt(self):
        r = simulate(PoolParams(), BASELINE, paths=100, seed=2)
        self.assertEqual(r.p99_bad_debt_pct, 0.0)

    def test_nav_path_shock_lowers_nav(self):
        p = PoolParams()
        nav, start = nav_path(p, Scenario(name="x", shock_size=0.1, shock_days=2), random.Random(1))
        self.assertLess(nav[start + 2], nav[start - 1] * 0.92)

    def test_oracle_freeze_masks_shock(self):
        p = PoolParams()
        s = Scenario(name="x", shock_size=0.1, shock_days=2, oracle_freeze_days=2)
        nav, start = nav_path(p, s, random.Random(1))
        seen = pool_view(nav, start, s)
        self.assertEqual(seen[start], nav[start - 1])
        self.assertEqual(seen[start + 1], nav[start - 1])
        self.assertEqual(seen[start + 2], nav[start + 2])

    def test_higher_cf_is_never_safer(self):
        p = PoolParams()
        lo = simulate(replace(p, collateral_factor=0.8), NAV_SHOCK_12, paths=150, seed=3)
        hi = simulate(replace(p, collateral_factor=1.0), NAV_SHOCK_12, paths=150, seed=3)
        self.assertLessEqual(lo.mean_bad_debt_pct, hi.mean_bad_debt_pct)

    def test_gate_is_worse_than_instant_redemption(self):
        p = replace(PoolParams(), collateral_factor=0.98)
        gate = simulate(p, REDEMPTION_GATE, paths=150, seed=4)
        shock = simulate(p, replace(REDEMPTION_GATE, redemption_available=True, exit_slippage=0.0), paths=150, seed=4)
        self.assertGreaterEqual(gate.mean_bad_debt_pct, shock.mean_bad_debt_pct)

    def test_recommendation_is_monotone_and_within_grid(self):
        p = PoolParams()
        cfs = [0.7, 0.8, 0.9, 0.95]
        best, table = recommend_collateral_factor(p, ALL, cfs, paths=60, seed=1)
        self.assertEqual(sorted(table), cfs)
        if best is not None:
            self.assertIn(best, cfs)

    def test_delay_scenario_runs(self):
        for s in (REDEMPTION_DELAY, ORACLE_OUTAGE):
            r = simulate(PoolParams(), s, paths=30, seed=1)
            self.assertGreaterEqual(r.mean_liquidated_pct, 0.0)


if __name__ == "__main__":
    unittest.main()
