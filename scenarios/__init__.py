"""Stress scenario catalogue. Each module-level constant is a `sim.model.Scenario`."""

from sim.model import Scenario

BASELINE = Scenario(
    name="baseline",
    jump_prob_per_day=0.0005,
    jump_mean=0.004,
    description="Normal operation: accrual drift plus rare small NAV jumps, instant redemption.",
)

NAV_SHOCK_3 = Scenario(
    name="nav_shock_3pct",
    shock_size=0.03,
    shock_days=2,
    description="Fund loses 3% of NAV over two days (credit or custody event).",
)

NAV_SHOCK_12 = Scenario(
    name="nav_shock_12pct",
    shock_size=0.12,
    shock_days=3,
    description="Fund loses 12% of NAV over three days (severe, well past a broken buck).",
)

REDEMPTION_DELAY = Scenario(
    name="redemption_delay_t2",
    shock_size=0.10,
    shock_days=3,
    redemption_delay_days=2,
    description="10% NAV decline while redemptions settle T+2; the keeper carries NAV risk.",
)

ORACLE_OUTAGE = Scenario(
    name="oracle_outage_2d",
    shock_size=0.10,
    shock_days=3,
    oracle_freeze_days=2,
    description="10% NAV decline while the pool cannot act on it for two days: the NAV feed is late, "
    "or the old value keeps being re-signed. (Blend rejects prices older than 24 hours, so a silent feed "
    "blocks liquidations too.)",
)

REDEMPTION_GATE = Scenario(
    name="redemption_gate_dex",
    shock_size=0.10,
    shock_days=3,
    redemption_available=False,
    exit_slippage=0.03,
    description="10% decline, issuer gates redemptions, keeper exits on a thin DEX at 3% slippage "
    "(models mass redemptions exhausting issuer capacity).",
)

ALL = [BASELINE, NAV_SHOCK_3, NAV_SHOCK_12, REDEMPTION_DELAY, ORACLE_OUTAGE, REDEMPTION_GATE]
