"""Stress your own fund parameters: `python -m examples.custom_scenario`."""

from sim.model import PoolParams, Scenario, simulate


def main() -> None:
    scenario = Scenario(
        name="my_fund_t1",
        shock_size=0.07,
        shock_days=2,
        redemption_delay_days=1,
        description="7% decline with T+1 redemption.",
    )
    for cf in (0.90, 0.95, 0.98):
        r = simulate(PoolParams(collateral_factor=cf), scenario, paths=200, seed=7)
        print(
            f"cf={cf:.2f} p99_bad_debt={r.p99_bad_debt_pct:.2f}% "
            f"p_any={r.prob_bad_debt:.2f} liquidated={r.mean_liquidated_pct:.1f}%"
        )


if __name__ == "__main__":
    main()
