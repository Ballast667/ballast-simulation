import random
import unittest
from dataclasses import replace

from scenarios import (
    ALL,
    BASELINE,
    NAV_SHOCK_3,
    NAV_SHOCK_12,
    ORACLE_OUTAGE,
    REDEMPTION_DELAY,
    REDEMPTION_GATE,
)
from sim.model import (
    PoolParams,
    Scenario,
    fill_auction,
    nav_path,
    pool_view,
    recommend_collateral_factor,
    simulate,
)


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
        shock = simulate(
            p, replace(REDEMPTION_GATE, redemption_available=True, exit_slippage=0.0), paths=150, seed=4
        )
        self.assertGreaterEqual(gate.mean_bad_debt_pct, shock.mean_bad_debt_pct)

    def test_recommendation_is_monotone_and_within_grid(self):
        p = PoolParams()
        cfs = [0.7, 0.8, 0.9, 0.95]
        best, table = recommend_collateral_factor(p, ALL, cfs, paths=60, seed=1)
        self.assertEqual(sorted(table), cfs)
        if best is not None:
            self.assertIn(best, cfs)

    def test_auction_fill_takes_part_of_the_lot_or_part_of_the_bid(self):
        self.assertEqual(fill_auction(1.0, 0.8), (0.8, 1.0))
        self.assertEqual(fill_auction(0.6, 0.8), (1.0, 0.6 / 0.8))
        self.assertEqual(fill_auction(0.0, 0.8), (1.0, 0.0))

    def test_stress_scenarios_liquidate_borrowers(self):
        for s in (REDEMPTION_DELAY, ORACLE_OUTAGE):
            r = simulate(PoolParams(), s, paths=30, seed=1)
            self.assertGreater(r.mean_liquidated_pct, 0.0)

    def test_only_delayed_redemption_leaves_keepers_with_losses(self):
        p = replace(PoolParams(), collateral_factor=0.98)
        delayed = simulate(p, REDEMPTION_DELAY, paths=150, seed=6)
        instant = simulate(p, replace(REDEMPTION_DELAY, redemption_delay_days=0), paths=150, seed=6)
        self.assertGreater(delayed.mean_keeper_loss_pct, 0.0)
        self.assertEqual(instant.mean_keeper_loss_pct, 0.0)



    def test_deleveraging_default_is_unchanged(self) -> None:
        from pathlib import Path
        from sim.report import build

        checked_in = Path("reports/mmf-collateral-factor.md")
        if checked_in.exists():
            self.assertEqual(build(paths=300, seed=1), checked_in.read_text(encoding="utf-8"))

    def test_borrower_deleveraging_reduces_liquidations_and_bad_debt(self) -> None:
        s = Scenario(
            name="slow_shock",
            shock_size=0.06,
            shock_days=5,
            redemption_delay_days=2,
        )
        static_p = PoolParams(collateral_factor=0.96, repay_prob_per_day=0.0)
        active_p = PoolParams(
            collateral_factor=0.96,
            repay_prob_per_day=0.8,
            repay_health_trigger=1.20,
            repay_fraction=0.35,
        )
        static_res = simulate(static_p, s, paths=120, seed=7)
        active_res = simulate(active_p, s, paths=120, seed=7)
        self.assertLess(active_res.mean_liquidated_pct, static_res.mean_liquidated_pct)
        self.assertLessEqual(active_res.mean_bad_debt_pct, static_res.mean_bad_debt_pct)


if __name__ == "__main__":
    unittest.main()
