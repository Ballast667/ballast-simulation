"""Agent-based stress model of a Blend-style pool with tokenized-fund collateral.

Simplifications (all deliberate, see README "Model limits"):
* One collateral asset (a money-market fund token), one debt asset worth 1.0.
* Daily time step for NAV by default (`steps_per_day=1`), or sub-daily intraday
  clock (`steps_per_day > 1`) with explicit 200-block lot/bid auction decay.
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

SECONDS_PER_DAY = 86_400.0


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
    steps_per_day: int = 1  # 1 = daily mode; >1 = intraday clock (e.g. 24 hourly, 96 15-min)
    auction_blocks: int = 200  # Blend lot-ramp blocks (and bid-decay blocks)
    block_seconds: float = 5.0  # Stellar ledger close time (~5s)


@dataclass
class PathResult:
    borrowed: float = 0.0
    bad_debt: float = 0.0
    keeper_loss: float = 0.0
    liquidated: int = 0


def nav_path(p: PoolParams, s: Scenario, rng: random.Random) -> tuple[list[float], int]:
    """NAV path (index 0 = origination) and the shock start index (day or intraday step)."""
    steps_per_day = max(1, int(p.steps_per_day))
    total_steps = p.horizon_days * steps_per_day
    start_day = rng.randint(2, max(2, p.horizon_days // 2))
    start = start_day * steps_per_day
    shock_steps = s.shock_days * steps_per_day

    drift = p.nav_drift_per_day / steps_per_day
    noise = p.nav_noise_per_day / math.sqrt(steps_per_day)
    jump_prob = s.jump_prob_per_day / steps_per_day
    shock_per_step = (s.shock_size / shock_steps) if (s.shock_size and shock_steps > 0) else 0.0

    nav = [1.0]
    for t in range(1, total_steps + 1):
        r = drift + rng.gauss(0.0, noise)
        if jump_prob and rng.random() < jump_prob:
            r -= rng.expovariate(1.0 / s.jump_mean)
        if shock_per_step and start <= t < start + shock_steps:
            r -= shock_per_step
        nav.append(nav[-1] * (1.0 + r))
    return nav, start


def pool_view(nav: list[float], start: int, s: Scenario, steps_per_day: int = 1) -> list[float]:
    """NAV the pool oracle shows: frozen at the pre-shock value during an outage."""
    if not s.oracle_freeze_days:
        return nav
    freeze_steps = s.oracle_freeze_days * max(1, int(steps_per_day))
    frozen = nav[start - 1]
    out = list(nav)
    for t in range(start, min(len(nav), start + freeze_steps)):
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


def fill_auction_intraday(
    nav: list[float],
    start_step: int,
    coll: float,
    need: float,
    p: PoolParams,
    s: Scenario,
) -> tuple[float, float, int]:
    """Simulate Blend's 200-block lot ramp and 200-block bid decay along an intraday NAV path.

    Returns ``(lot_mod, bid_mod, fill_step)``. Within each intraday bucket, NAV is
    held at that bucket's value while the 200-block lot ramp (blocks 0..B) and
    200-block bid decay (blocks B..2B) advance at ``p.block_seconds`` per ledger.
    When NAV is constant across the auction window, this matches ``fill_auction``.
    """
    steps_per_day = max(1, int(p.steps_per_day))
    auction_blocks = max(1, int(p.auction_blocks))
    step_seconds = SECONDS_PER_DAY / steps_per_day
    blocks_per_step = step_seconds / p.block_seconds
    total_blocks = 2.0 * auction_blocks
    last_idx = len(nav) - 1

    def expected_at(step_idx: int) -> float:
        v = nav[min(last_idx, step_idx)]
        if s.redemption_available:
            return coll * v
        return coll * v * (1.0 - s.exit_slippage)

    b_lo = 0.0
    offset = 0
    while b_lo < total_blocks:
        step_idx = min(last_idx, start_step + offset)
        b_hi = min(total_blocks, (offset + 1) * blocks_per_step)
        exp = expected_at(step_idx)

        # Phase 1: lot ramps linearly from 0 to 1 over blocks [0, auction_blocks], bid = 1.0
        p1_lo = b_lo
        p1_hi = min(b_hi, float(auction_blocks))
        if p1_hi > p1_lo:
            lot_lo = p1_lo / auction_blocks
            lot_hi = p1_hi / auction_blocks
            if lot_hi * exp >= need:
                lot_fill = max(lot_lo, (need / exp) if exp > 0 else 1.0)
                return min(1.0, lot_fill), 1.0, step_idx

        # Phase 2: lot = 1.0, bid decays linearly from 1 to 0 over blocks [auction_blocks, 2*auction_blocks]
        p2_lo = max(b_lo, float(auction_blocks))
        p2_hi = b_hi
        if p2_hi > p2_lo:
            bid_lo = max(0.0, 1.0 - (p2_lo - auction_blocks) / auction_blocks)
            bid_hi = max(0.0, 1.0 - (p2_hi - auction_blocks) / auction_blocks)
            if exp >= bid_hi * need:
                bid_fill = min(bid_lo, max(0.0, exp / need) if need > 0 else 1.0)
                return 1.0, max(0.0, bid_fill), step_idx

        b_lo = b_hi
        offset += 1

    return 1.0, 0.0, min(last_idx, start_step + offset)


def run_path(p: PoolParams, s: Scenario, rng: random.Random) -> PathResult:
    steps_per_day = max(1, int(p.steps_per_day))
    nav, start = nav_path(p, s, rng)
    seen = pool_view(nav, start, s, steps_per_day=steps_per_day)
    # running minimum of the pool-visible NAV (non-increasing) lets us bisect the trigger step
    running = []
    m = float("inf")
    for v in seen[1:]:
        m = min(m, v)
        running.append(-m)  # non-decreasing
    margin = keeper_margin(p, s)
    res = PathResult()
    delay_steps = s.redemption_delay_days * steps_per_day
    for _ in range(p.n_borrowers):
        h0 = rng.uniform(p.h0_low, p.h0_high)
        coll = 1.0
        debt = coll * p.collateral_factor * p.liability_factor / h0
        res.borrowed += debt
        threshold = 1.0 / h0
        idx = bisect.bisect_right(running, -threshold)  # first step with seen < threshold
        if idx >= len(running):
            continue
        t = idx + 1
        res.liquidated += 1
        need = debt * (1.0 + margin)
        if steps_per_day == 1:
            true_nav = nav[t]
            if s.redemption_available:
                expected = coll * true_nav
                t_real = min(len(nav) - 1, t + delay_steps)
                realized = coll * nav[t_real]
            else:
                expected = coll * true_nav * (1.0 - s.exit_slippage)
                realized = expected
            lot_mod, bid_mod = fill_auction(expected, need)
        else:
            lot_mod, bid_mod, t_fill = fill_auction_intraday(nav, t, coll, need, p, s)
            if s.redemption_available:
                t_real = min(len(nav) - 1, t_fill + delay_steps)
                realized = coll * nav[t_real]
            else:
                realized = coll * nav[t_fill] * (1.0 - s.exit_slippage)
        res.bad_debt += debt * (1.0 - bid_mod)
        paid = debt * bid_mod
        res.keeper_loss += max(0.0, paid - lot_mod * realized)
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


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    k = min(len(v) - 1, max(0, math.ceil(q * len(v)) - 1))
    return v[k]


def simulate(p: PoolParams, s: Scenario, paths: int = 300, seed: int = 1) -> Summary:
    rng = random.Random(f"{seed}:{s.name}:{p.collateral_factor:.4f}")
    bad, loss, liq, nb = [], [], [], []
    for _ in range(paths):
        r = run_path(p, s, rng)
        bad.append(r.bad_debt / r.borrowed)
        loss.append(r.keeper_loss / r.borrowed)
        liq.append(r.liquidated / p.n_borrowers)
        nb.append(r.bad_debt > 1e-12)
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
