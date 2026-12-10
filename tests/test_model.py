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


if __name__ == "__main__":
    unittest.main()


class IntradayModelTests(unittest.TestCase):
    def test_intraday_and_daily_agree_when_nav_is_flat(self):
        from sim.model import fill_auction_intraday

        # Flat NAV after a one-step drop: both daily fill_auction and intraday 200-block auction must match
        flat_nav = [1.0, 0.85, 0.85, 0.85, 0.85, 0.85]
        p = PoolParams(steps_per_day=48, auction_blocks=200, block_seconds=5.0)
        s = Scenario(name="flat")
        for need in (0.60, 0.85, 0.95, 1.20):
            daily_lot, daily_bid = fill_auction(0.85, need)
            intra_lot, intra_bid, _ = fill_auction_intraday(flat_nav, 1, 1.0, need, p, s)
            self.assertAlmostEqual(intra_lot, daily_lot, places=9)
            self.assertAlmostEqual(intra_bid, daily_bid, places=9)

        # Full simulate() agreement on zero-drift, zero-noise flat NAV (no shock)
        base = PoolParams(nav_drift_per_day=0.0, nav_noise_per_day=0.0, n_borrowers=30)
        flat_scenario = Scenario(name="flat_zero")
        d = simulate(replace(base, steps_per_day=1), flat_scenario, paths=40, seed=11)
        i = simulate(replace(base, steps_per_day=24), flat_scenario, paths=40, seed=11)
        self.assertEqual(d.mean_bad_debt_pct, i.mean_bad_debt_pct)
        self.assertEqual(d.mean_liquidated_pct, i.mean_liquidated_pct)
        self.assertEqual(d.mean_keeper_loss_pct, i.mean_keeper_loss_pct)

    def test_intraday_auction_captures_mid_auction_nav_drop(self):
        from sim.model import fill_auction_intraday

        # 5-minute buckets (288/day): 400 blocks @ 5s = 2000s (~6.67 buckets).
        # Start NAV=0.80 (< need=0.95), then drops to 0.70 mid-auction before bid decays enough to fill.
        nav = [1.0, 0.80, 0.80, 0.70, 0.70, 0.70, 0.70, 0.70, 0.70]
        p = PoolParams(steps_per_day=288, auction_blocks=200, block_seconds=5.0)
        s = Scenario(name="mid_drop")
        lot, bid, fill_step = fill_auction_intraday(nav, 1, 1.0, 0.95, p, s)
        self.assertEqual(lot, 1.0)
        self.assertGreater(fill_step, 2)
        self.assertLess(bid, 0.80 / 0.95)
        self.assertAlmostEqual(bid, 0.70 / 0.95, places=6)

    def test_intraday_simulate_runs_for_stress_scenarios(self):
        p = PoolParams(steps_per_day=24, collateral_factor=0.92)
        r = simulate(p, NAV_SHOCK_12, paths=40, seed=3)
        self.assertGreater(r.mean_liquidated_pct, 0.0)
