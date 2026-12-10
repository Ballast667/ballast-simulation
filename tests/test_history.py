import tempfile
import unittest
from pathlib import Path

from sim.history import (
    NavObservation,
    fit_nav_history,
    load_nav_csv,
    pool_params_from_csv,
    scenario_from_csv,
)
from sim.model import PoolParams, simulate

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_nav.csv"


class HistoryTests(unittest.TestCase):
    def test_load_synthetic_fixture(self):
        obs = load_nav_csv(FIXTURE)
        self.assertEqual(len(obs), 25)
        self.assertEqual(obs[0], NavObservation(date="2026-01-01", nav=1.0))
        self.assertEqual(obs[-1].date, "2026-01-25")

    def test_fit_derives_drift_noise_and_drawdown(self):
        obs = load_nav_csv(FIXTURE)
        stats = fit_nav_history(obs)
        self.assertEqual(stats.n_obs, 25)
        self.assertGreater(stats.noise_per_day, 0.0)
        # Peak is 1.0020 on 2026-01-13, trough is 0.95190 on 2026-01-15 (2 days, 5.0% drawdown)
        self.assertAlmostEqual(stats.max_drawdown, 0.05, places=4)
        self.assertEqual(stats.max_drawdown_days, 2)
        self.assertGreater(stats.jump_prob_per_day, 0.0)
        self.assertGreater(stats.jump_mean, 0.02)

    def test_pool_params_and_scenario_from_csv_run_in_simulate(self):
        base = PoolParams(collateral_factor=0.92, n_borrowers=30)
        params = pool_params_from_csv(FIXTURE, base=base)
        scenario = scenario_from_csv(FIXTURE, name="synthetic_stress", redemption_delay_days=1)

        self.assertEqual(params.collateral_factor, 0.92)
        self.assertEqual(params.n_borrowers, 30)
        self.assertGreater(params.nav_noise_per_day, 0.0)
        self.assertEqual(scenario.name, "synthetic_stress")
        self.assertAlmostEqual(scenario.shock_size, 0.05, places=4)
        self.assertEqual(scenario.shock_days, 2)
        self.assertEqual(scenario.redemption_delay_days, 1)

        summary = simulate(params, scenario, paths=40, seed=7)
        self.assertEqual(summary.scenario, "synthetic_stress")
        self.assertGreater(summary.mean_liquidated_pct, 0.0)

    def test_custom_column_names_and_unsorted_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "custom.csv"
            p.write_text(
                "day,share_price\n2026-02-03,1.02\n2026-02-01,1.00\n2026-02-02,1.01\n",
                encoding="utf-8",
            )
            obs = load_nav_csv(p, date_column="day", nav_column="share_price")
            self.assertEqual([o.date for o in obs], ["2026-02-01", "2026-02-02", "2026-02-03"])
            stats = fit_nav_history(obs)
            self.assertGreater(stats.drift_per_day, 0.0)
            self.assertEqual(stats.max_drawdown, 0.0)

    def test_rejects_invalid_csv_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.csv"
            bad.write_text("date,nav\n2026-01-01,1.0\n2026-01-02,-0.5\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_nav_csv(bad)

            short = Path(tmp) / "short.csv"
            short.write_text("date,nav\n2026-01-01,1.0\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_nav_csv(short)


if __name__ == "__main__":
    unittest.main()
