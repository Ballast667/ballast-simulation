"""Agent-based stress model of a Blend-style pool with tokenized-fund collateral.

Simplifications (all deliberate, see README "Model limits"):
* One collateral asset (a money-market fund token), one debt asset worth 1.0.
* Daily time step for NAV; auctions resolve inside the day they start.
* Borrowers are static (no top-ups, no interest, no voluntary repayment).
* The liquidator is rational and risk-aware: it fills the first moment the
  *expected* recovery covers the debt plus a required margin.
* The whole position is auctioned. Blend v2 can auction only part of it, which
  does not change bad debt when the collateral still covers the debt.
"""

from __future__ import annotations

import bisect
import math
import random
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Scenario:
    """A stress scenario. Sizes are fractions (0.03 = 3%)."""

    name: str
    shock_size: float = 0.0  # total NAV decline
    shock_days: int = 1  # decline is spread over this many days
    jump_prob_per_day: float = 0.0  # random background jumps (baseline noise)
    jump_mean: float = 0.0
    redemption_delay_days: int = 0  # issuer settles redemption this many days later
    redemption_available: bool = True
    exit_slippage: float = 0.0  # DEX fallback haircut when redemption is unavailable
    oracle_freeze_days: int = 0  # oracle keeps the pre-shock price this long
    description: str = ""


@dataclass(frozen=True)
class PoolParams:
    collateral_factor: float = 0.90
    liability_factor: float = 1.0
    n_borrowers: int = 60
    h0_low: float = 1.01  # initial health factor range of borrowers
    h0_high: float = 1.30
    base_margin: float = 0.002  # keeper margin over debt
    risk_aversion: float = 2.0  # z-score on NAV variance during the redemption delay
    stress_daily_vol: float = 0.004  # vol the keeper assumes while holding inventory
    horizon_days: int = 30
    nav_drift_per_day: float = 0.00012
    nav_noise_per_day: float = 0.00002
    keeper_capital_fraction: float | None = None  # max keeper capital as fraction of total borrowed (None = unlimited)


@dataclass
class PathResult:
    borrowed: float = 0.0
    bad_debt: float = 0.0
    keeper_loss: float = 0.0
    liquidated: int = 0
    peak_capital_used: float = 0.0


def nav_path(p: PoolParams, s: Scenario, rng: random.Random) -> tuple[list[float], int]:
    """Daily NAV path (index 0 = origination) and the shock start day."""
    nav = [1.0]
    start = rng.randint(2, max(2, p.horizon_days // 2))
    for t in range(1, p.horizon_days + 1):
        r = p.nav_drift_per_day + rng.gauss(0.0, p.nav_noise_per_day)
        if s.jump_prob_per_day and rng.random() < s.jump_prob_per_day:
            r -= rng.expovariate(1.0 / s.jump_mean)
        if s.shock_size and start <= t < start + s.shock_days:
            r -= s.shock_size / s.shock_days
        nav.append(nav[-1] * (1.0 + r))
    return nav, start


def pool_view(nav: list[float], start: int, s: Scenario) -> list[float]:
    """NAV the pool oracle shows: frozen at the pre-shock value during an outage."""
    if not s.oracle_freeze_days:
        return nav
    frozen = nav[start - 1]
    out = list(nav)
    for t in range(start, min(len(nav), start + s.oracle_freeze_days)):
        out[t] = frozen
    return out


def keeper_margin(p: PoolParams, s: Scenario) -> float:
    margin = p.base_margin
    if s.redemption_available:
        margin += p.risk_aversion * p.stress_daily_vol * math.sqrt(s.redemption_delay_days)
    return margin


def fill_auction(expected: float, need: float) -> tuple[float, float]:
    """(lot, bid) fractions at which a keeper fills a Blend Dutch auction.

    The lot ramps from 0 to 1 first, then the bid decays from 1 to 0. The keeper
    fills as soon as `lot * expected >= bid * need`.
    """
    if expected >= need:
        return (need / expected if expected > 0 else 1.0), 1.0
    return 1.0, max(0.0, expected / need)


def run_path(p: PoolParams, s: Scenario, rng: random.Random) -> PathResult:
    nav, start = nav_path(p, s, rng)
    seen = pool_view(nav, start, s)
    # running minimum of the pool-visible NAV (non-increasing) lets us bisect the trigger day
    running = []
    m = float("inf")
    for v in seen[1:]:
        m = min(m, v)
        running.append(-m)  # non-decreasing
    margin = keeper_margin(p, s)
    res = PathResult()
    triggers: list[tuple[int, float, float]] = []
    for _ in range(p.n_borrowers):
        h0 = rng.uniform(p.h0_low, p.h0_high)
        coll = 1.0
        debt = coll * p.collateral_factor * p.liability_factor / h0
        res.borrowed += debt
        threshold = 1.0 / h0
        idx = bisect.bisect_right(running, -threshold)  # first day with seen < threshold
        if idx >= len(running):
            continue
        triggers.append((idx + 1, coll, debt))

    if not triggers:
        return res

    # Group triggered positions by trigger day and simulate keeper working-capital locking/release.
    by_day: dict[int, list[tuple[float, float]]] = {}
    for t_day, coll, debt in triggers:
        by_day.setdefault(t_day, []).append((coll, debt))

    cap_limit = (
        None
        if p.keeper_capital_fraction is None
        else max(0.0, p.keeper_capital_fraction * res.borrowed)
    )
    releases: dict[int, float] = {}
    in_use = 0.0
    queue: list[tuple[float, float]] = []

    for t in range(1, len(nav)):
        if t in releases:
            in_use = max(0.0, in_use - releases.pop(t))
        if t in by_day:
            queue.extend(by_day[t])

        if not queue:
            continue

        remaining_queue: list[tuple[float, float]] = []
        blocked = False
        for coll, debt in queue:
            if blocked:
                remaining_queue.append((coll, debt))
                continue
            true_nav = nav[t]
            if s.redemption_available:
                expected = coll * true_nav
                t_real = min(len(nav) - 1, t + s.redemption_delay_days)
                realized = coll * nav[t_real]
                lock_days = s.redemption_delay_days
            else:
                expected = coll * true_nav * (1.0 - s.exit_slippage)
                realized = expected
                lock_days = 0
            lot_mod, bid_mod = fill_auction(expected, debt * (1.0 + margin))
            paid = debt * bid_mod

            if cap_limit is not None and in_use + paid > cap_limit + 1e-12:
                blocked = True
                remaining_queue.append((coll, debt))
                continue

            res.liquidated += 1
            res.bad_debt += debt * (1.0 - bid_mod)
            res.keeper_loss += max(0.0, paid - lot_mod * realized)
            in_use += paid
            if in_use > res.peak_capital_used:
                res.peak_capital_used = in_use
            if lock_days > 0:
                rel_day = t + lock_days
                releases[rel_day] = releases.get(rel_day, 0.0) + paid
            else:
                in_use = max(0.0, in_use - paid)

        queue = remaining_queue

    # Any position still stuck in the liquidation queue at horizon end accrues unliquidated bad debt.
    for coll, debt in queue:
        final_val = coll * nav[-1] * (1.0 if s.redemption_available else (1.0 - s.exit_slippage))
        res.bad_debt += max(0.0, debt - final_val)

    return res


@dataclass
class Summary:
    scenario: str
    collateral_factor: float
    paths: int
    mean_bad_debt_pct: float
    p95_bad_debt_pct: float
    p99_bad_debt_pct: float
    prob_bad_debt: float
    mean_keeper_loss_pct: float
    mean_liquidated_pct: float
    p99_required_capital_pct: float = 0.0


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    k = min(len(v) - 1, max(0, math.ceil(q * len(v)) - 1))
    return v[k]


def simulate(p: PoolParams, s: Scenario, paths: int = 300, seed: int = 1) -> Summary:
    rng = random.Random(f"{seed}:{s.name}:{p.collateral_factor:.4f}")
    bad, loss, liq, nb, cap = [], [], [], [], []
    for _ in range(paths):
        r = run_path(p, s, rng)
        bad.append(r.bad_debt / r.borrowed)
        loss.append(r.keeper_loss / r.borrowed)
        liq.append(r.liquidated / p.n_borrowers)
        nb.append(r.bad_debt > 1e-12)
        cap.append(r.peak_capital_used / r.borrowed)
    n = float(paths)
    return Summary(
        scenario=s.name,
        collateral_factor=p.collateral_factor,
        paths=paths,
        mean_bad_debt_pct=100 * sum(bad) / n,
        p95_bad_debt_pct=100 * percentile(bad, 0.95),
        p99_bad_debt_pct=100 * percentile(bad, 0.99),
        prob_bad_debt=sum(nb) / n,
        mean_keeper_loss_pct=100 * sum(loss) / n,
        mean_liquidated_pct=100 * sum(liq) / n,
        p99_required_capital_pct=100 * percentile(cap, 0.99),
    )


def recommend_collateral_factor(
    p: PoolParams,
    scenarios: list[Scenario],
    cfs: list[float],
    paths: int = 300,
    seed: int = 1,
    max_p99_bad_debt_pct: float = 0.5,
) -> tuple[float | None, dict]:
    """Highest CF whose p99 bad debt stays under the cap in every scenario."""
    table = {}
    best = None
    for cf in sorted(cfs):
        row = [simulate(replace(p, collateral_factor=cf), s, paths, seed) for s in scenarios]
        table[cf] = row
        if all(r.p99_bad_debt_pct <= max_p99_bad_debt_pct for r in row):
            best = cf
    return best, table
