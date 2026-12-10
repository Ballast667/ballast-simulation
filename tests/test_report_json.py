"""Tests for JSON report export (`--json PATH`)."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from scenarios import ALL
from sim.report import CFS, build, build_json, main


class TestReportJson(unittest.TestCase):
    def test_json_recommendation_matches_markdown(self) -> None:
        paths, seed = 20, 7
        md = build(paths=paths, seed=seed)
        data = build_json(paths=paths, seed=seed)

        rec = data["recommendation"]["collateral_factor"]
        m = re.search(r"\*\*Collateral factor (\d+\.\d{3})\*\*", md)
        if rec is None:
            self.assertIsNone(m)
            self.assertIn("No tested collateral factor met the risk budget", md)
        else:
            self.assertIsNotNone(m)
            self.assertAlmostEqual(rec, float(m.group(1)), places=3)

        cons = data["recommendation"]["conservative_collateral_factor"]
        m_cons = re.search(r"For a first pilot pool, \*\*(\d+\.\d{3})\*\*", md)
        if cons is None:
            self.assertIsNone(m_cons)
        else:
            self.assertIsNotNone(m_cons)
            self.assertAlmostEqual(cons, float(m_cons.group(1)), places=3)

    def test_cli_json_flag_writes_valid_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            md_path = Path(tmp) / "report.md"
            json_path = Path(tmp) / "nested" / "report.json"

            main(["--paths", "15", "--seed", "3", "--out", str(md_path), "--json", str(json_path)])

            self.assertTrue(md_path.exists())
            self.assertTrue(json_path.exists())

            md = md_path.read_text(encoding="utf-8")
            parsed = json.loads(json_path.read_text(encoding="utf-8"))

            self.assertEqual(parsed["paths"], 15)
            self.assertEqual(parsed["seed"], 3)
            self.assertEqual(parsed["scenarios"], [s.name for s in ALL])
            self.assertEqual(len(parsed["table"]), len(CFS))

            first_cf = f"{CFS[0]:.2f}"
            self.assertIn(first_cf, parsed["table"])
            self.assertEqual(len(parsed["table"][first_cf]), len(ALL))
            entry = parsed["table"][first_cf][0]
            for field in ("p99_bad_debt_pct", "prob_bad_debt", "mean_keeper_loss_pct"):
                self.assertIn(field, entry)

            rec = parsed["recommendation"]["collateral_factor"]
            if rec is not None:
                self.assertIn(f"**Collateral factor {rec:.3f}**", md)


if __name__ == "__main__":
    unittest.main()
