"""Fit PoolParams and Scenario shock assumptions from a CSV of daily NAV values."""

from __future__ import annotations

import csv
import math
import statistics
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Sequence

from sim.model import PoolParams, Scenario

_DATE_CANDIDATES = ("date", "day", "timestamp", "time")
_NAV_CANDIDATES = ("nav", "price", "close", "value", "share_price")


@dataclass(frozen=True)
class NavObservation:
    """Single daily NAV observation."""

    date: str
    nav: float


@dataclass(frozen=True)
class NavHistoryStats:
    """Summary statistics derived from a daily NAV series."""

    n_obs: int
    drift_per_day: float
    noise_per_day: float
    max_drawdown: float
    max_drawdown_days: int
    jump_prob_per_day: float
    jump_mean: float


def _resolve_column(
    fieldnames: Sequence[str],
    explicit: str | None,
    candidates: tuple[str, ...],
    label: str,
) -> str:
    lower_map = {name.strip().lower(): name for name in fieldnames if name is not None}
    if explicit is not None:
        if explicit in fieldnames:
            return explicit
        key = explicit.strip().lower()
        if key in lower_map:
            return lower_map[key]
        raise ValueError(f"{label} column {explicit!r} not found in CSV header {list(fieldnames)}")
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    raise ValueError(
        f"Could not detect {label} column from CSV header {list(fieldnames)}; "
        f"expected one of {candidates}"
    )


def load_nav_csv(
    path: str | Path,
    *,
    date_column: str | None = None,
    nav_column: str | None = None,
) -> list[NavObservation]:
    """Load daily NAV observations from a user-supplied CSV file."""
    csv_path = Path(path)
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"CSV file {csv_path} is missing a header row")
        date_col = _resolve_column(reader.fieldnames, date_column, _DATE_CANDIDATES, "date")
        nav_col = _resolve_column(reader.fieldnames, nav_column, _NAV_CANDIDATES, "NAV")

        observations: list[NavObservation] = []
        for row_num, row in enumerate(reader, start=2):
            raw_date = (row.get(date_col) or "").strip()
            raw_nav = (row.get(nav_col) or "").strip()
            if not raw_date and not raw_nav:
                continue
            if not raw_nav:
                raise ValueError(f"Missing NAV value on line {row_num} of {csv_path}")
            try:
                nav_val = float(raw_nav)
            except ValueError as exc:
                raise ValueError(
                    f"Invalid NAV value {raw_nav!r} on line {row_num} of {csv_path}"
                ) from exc
            if not math.isfinite(nav_val) or nav_val <= 0.0:
                raise ValueError(
                    f"NAV must be finite and positive on line {row_num} of {csv_path}, got {nav_val}"
                )
            observations.append(NavObservation(date=raw_date, nav=nav_val))

    if len(observations) < 2:
        raise ValueError(f"Need at least 2 NAV observations to compute returns, got {len(observations)}")

    observations.sort(key=lambda obs: obs.date)
    return observations


def fit_nav_history(
    observations: Sequence[NavObservation],
    *,
    jump_sigma: float = 3.0,
) -> NavHistoryStats:
    """Derive daily drift, noise, drawdown, and negative-jump statistics from NAV observations."""
    if len(observations) < 2:
        raise ValueError(f"Need at least 2 NAV observations, got {len(observations)}")
    if jump_sigma <= 0.0 or not math.isfinite(jump_sigma):
        raise ValueError(f"jump_sigma must be positive and finite, got {jump_sigma}")

    navs = [obs.nav for obs in observations]
    if any(not math.isfinite(v) or v <= 0.0 for v in navs):
        raise ValueError("All NAV values must be finite and positive")

    returns = [(navs[i] - navs[i - 1]) / navs[i - 1] for i in range(1, len(navs))]
    drift = statistics.fmean(returns)
    noise = statistics.stdev(returns) if len(returns) >= 2 else 0.0

    # Peak-to-trough maximum drawdown and its duration in trading/calendar steps
    peak = navs[0]
    peak_idx = 0
    max_dd = 0.0
    max_dd_days = 1
    for i, val in enumerate(navs):
        if val >= peak:
            peak = val
            peak_idx = i
        else:
            dd = (peak - val) / peak
            if dd > max_dd:
                max_dd = dd
                max_dd_days = max(1, i - peak_idx)

    # Downward tail jumps beyond jump_sigma standard deviations below drift
    if noise > 0.0:
        threshold = drift - jump_sigma * noise
        neg_jumps = [-r for r in returns if r < threshold and r < 0.0]
    else:
        neg_jumps = []
    jump_prob = len(neg_jumps) / len(returns)
    jump_mean = statistics.fmean(neg_jumps) if neg_jumps else 0.0

    return NavHistoryStats(
        n_obs=len(observations),
        drift_per_day=drift,
        noise_per_day=noise,
        max_drawdown=max_dd,
        max_drawdown_days=max_dd_days,
        jump_prob_per_day=jump_prob,
        jump_mean=jump_mean,
    )


def pool_params_from_csv(
    path: str | Path,
    *,
    base: PoolParams | None = None,
    date_column: str | None = None,
    nav_column: str | None = None,
    jump_sigma: float = 3.0,
) -> PoolParams:
    """Build PoolParams with drift and noise calibrated from a daily NAV CSV."""
    obs = load_nav_csv(path, date_column=date_column, nav_column=nav_column)
    stats = fit_nav_history(obs, jump_sigma=jump_sigma)
    template = base if base is not None else PoolParams()
    return replace(
        template,
        nav_drift_per_day=stats.drift_per_day,
        nav_noise_per_day=stats.noise_per_day,
    )


def scenario_from_csv(
    path: str | Path,
    *,
    name: str = "historical_nav_drawdown",
    date_column: str | None = None,
    nav_column: str | None = None,
    jump_sigma: float = 3.0,
    redemption_delay_days: int = 0,
    redemption_available: bool = True,
    exit_slippage: float = 0.0,
    oracle_freeze_days: int = 0,
    description: str | None = None,
) -> Scenario:
    """Build a stress Scenario calibrated to the worst drawdown and tail jumps in a NAV CSV."""
    obs = load_nav_csv(path, date_column=date_column, nav_column=nav_column)
    stats = fit_nav_history(obs, jump_sigma=jump_sigma)
    desc = description or (
        f"Calibrated from {stats.n_obs} daily NAV observations: "
        f"{stats.max_drawdown * 100:.2f}% max drawdown over {stats.max_drawdown_days}d."
    )
    return Scenario(
        name=name,
        shock_size=stats.max_drawdown,
        shock_days=stats.max_drawdown_days,
        jump_prob_per_day=stats.jump_prob_per_day,
        jump_mean=stats.jump_mean,
        redemption_delay_days=redemption_delay_days,
        redemption_available=redemption_available,
        exit_slippage=exit_slippage,
        oracle_freeze_days=oracle_freeze_days,
        description=desc,
    )
