"""Tests for --liability-factor support in sim.report."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sim.report import build, main


class TestReportLiabilityFactor(unittest.TestCase):
    def test_default_output_is_byte_identical_to_checked_in_report(self) -> None:
        checked_in = Path("reports/mmf-collateral-factor.md")
        if checked_in.exists():
            expected = checked_in.read_text(encoding="utf-8")
            actual = build(paths=300, seed=1)
            self.assertEqual(actual, expected)
        else:
            actual = build(paths=20, seed=1)
            self.assertIn("(paths per cell = 20, seed = 1).", actual)
            self.assertIn("with a liability factor of 1.0,", actual)

    def test_non_default_liability_factor_in_header_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "lf-085.md"
            main(["--paths", "20", "--seed", "1", "--liability-factor", "0.85", "--out", str(out_path)])
            text = out_path.read_text(encoding="utf-8")
            self.assertIn("liability factor = 0.85", text)
            self.assertIn("with a liability factor of 0.85", text)

    def test_invalid_liability_factor_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "bad.md"
            with self.assertRaises(SystemExit):
                main(["--paths", "10", "--seed", "1", "--liability-factor", "0", "--out", str(out_path)])


if __name__ == "__main__":
    unittest.main()
