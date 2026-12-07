# Starter Wave backlog

Complexity: Trivial 100, Medium 150, High 200 points. Each task is open work, not yet implemented.

## 1. Intraday time steps and auction timing (High, 200)

**Context:** The model resolves auctions inside one day, so it cannot show NAV moving while the Dutch auction runs
or while many auctions compete for keeper capital.
**Files:** `sim/model.py`, `sim/report.py`, `tests/test_model.py`.
**Scope:** Add a sub-daily clock (5-second ledgers can be bucketed) and simulate the 200-block lot/bid decay
explicitly. Keep the daily mode.
**Hints:** `sim/model.py::run_path`; performance matters, keep the full report under a few minutes.
**Done when:** a new parameter switches modes, a test shows both modes agree when NAV is flat, report regenerated.
**Test:** `python -m unittest discover -s tests -t .`

## 2. Keeper capital limits and liquidation queue (High, 200)

**Context:** Keepers are assumed to have unlimited working capital. With T+2 redemption, capital stays locked.
**Files:** `sim/model.py`, `sim/report.py`, `tests/test_model.py`.
**Scope:** Add a keeper capital pool; positions beyond it wait and may accrue bad debt.
**Hints:** Track capital released after `redemption_delay_days`.
**Done when:** tests show bad debt rises as capital shrinks, and a report table shows required capital as a
fraction of borrowed value.
**Test:** `python -m unittest discover -s tests -t .`

## 3. Fit shock assumptions to published NAV history (Medium, 150)

**Context:** Shock sizes are assumptions.
**Files:** new `sim/history.py`, `tests/`.
**Scope:** Add a loader for a CSV of daily NAV values (user supplied; do not commit data without a license) and
derive drift, noise and drawdowns.
**Hints:** Standard library `csv`; add a tiny synthetic fixture under `tests/`.
**Done when:** `PoolParams` and a scenario can be built from a CSV, with tests.
**Test:** `python -m unittest discover -s tests -t .`

## 4. Borrower behaviour: top-ups and deleveraging (Medium, 150)

**Context:** Static borrowers overstate bad debt.
**Files:** `sim/model.py`, `tests/test_model.py`.
**Scope:** Optional probability per day that a borrower near the threshold repays part of the debt.
**Hints:** `run_path` currently bisects the trigger day; this needs a per-day loop for affected borrowers.
**Done when:** default behaviour is unchanged (same report), new tests cover the option.
**Test:** `python -m unittest discover -s tests -t .`

## 5. Liability factor and debt asset sweep (Trivial, 100)

**Context:** The report fixes the liability factor at 1.0.
**Files:** `sim/report.py`, `tests/`.
**Scope:** Add `--liability-factor` to `sim.report` and print it in the header.
**Hints:** `sim/report.py::build`.
**Done when:** default output is byte-identical, a test covers a non-default value.
**Test:** `python -m unittest discover -s tests -t .`

## 6. JSON output for the SDK (Trivial, 100)

**Context:** Tools may want machine-readable results.
**Files:** `sim/report.py`, `tests/`.
**Scope:** `--json PATH` writes the table and the recommendation.
**Hints:** `dataclasses.asdict` on `Summary`.
**Done when:** a test parses the JSON and checks the recommended value matches the Markdown.
**Test:** `python -m unittest discover -s tests -t .`
