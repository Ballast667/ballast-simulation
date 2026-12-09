# ballast-simulation

**Documentation:** <https://joseph-6.gitbook.io/ballast-documentation/>

Stress tests that help pick a collateral factor for tokenized-fund collateral (money-market fund tokens) in a
Blend-style lending pool on Stellar.

## Why it matters for Stellar

Stellar holds billions in tokenized real-world assets, but very little of it is used as DeFi collateral. Before a
lending pool lists a fund token, someone has to answer "what collateral factor survives a NAV shock, a slow
redemption or a frozen price feed?". This repo is a small, readable, reproducible model for that question. It is
the risk companion of [ballast-contracts](https://github.com/Ballast667/ballast-contracts) and
[ballast-sdk](https://github.com/Ballast667/ballast-sdk).

## Install

Python 3.11 or later. No third-party packages are needed to run it (contributors use `ruff==0.17.6` for lint).

```sh
git clone https://github.com/Ballast667/ballast-simulation
cd ballast-simulation
```

## 5-minute quick start

```sh
python -m unittest discover -s tests -t .   # tests
python -m sim.report                        # regenerate reports/mmf-collateral-factor.md (about 30 s)
python -m examples.custom_scenario          # try your own scenario
```

The current result is in [reports/mmf-collateral-factor.md](reports/mmf-collateral-factor.md).

## How the model works

1. A daily NAV path is generated: accrual drift, small noise, optional random jumps and an optional shock spread
   over a few days.
2. Borrowers open positions with a random starting health factor. Health factor follows Blend's shape:
   `collateral value * collateral factor / (debt / liability factor)`.
3. When the *oracle-visible* NAV pushes health below 1, the position is auctioned. A risk-aware keeper fills when
   the expected recovery (redemption, or DEX exit when gated) covers the debt plus a margin; longer redemption
   delays raise the margin. If recovery cannot cover the debt, the Blend bid decays and the gap is bad debt.

## API reference

| Symbol | Purpose |
|---|---|
| `sim.model.Scenario` | Shock size and length, redemption delay or gate, DEX slippage, oracle freeze |
| `sim.model.PoolParams` | Collateral and liability factor, borrower mix, keeper risk settings, horizon |
| `sim.model.simulate(params, scenario, paths, seed)` | Monte Carlo run returning a `Summary` |
| `sim.model.recommend_collateral_factor(params, scenarios, cfs, ...)` | Highest CF within the bad-debt cap |
| `scenarios` | Built-in scenario catalogue |

## Configuration

| Option | Default | Meaning |
|---|---|---|
| `--paths` | 300 | Monte Carlo paths per table cell |
| `--seed` | 1 | Random seed; same seed gives the same report |
| `--out` | `reports/mmf-collateral-factor.md` | Output file |

## Model limits

The model is a simplified one. Shock sizes are assumptions, not fitted to any real fund; borrowers never top up; time
steps are daily; debt is assumed stable; keepers always have capital. See the end of the report. It is not an
audit and not financial advice.

## Compatibility

Auction behaviour is modelled on Blend v2 (200-block lot and bid modifiers). It does not call any Stellar network.

## Security

See [SECURITY.md](SECURITY.md). No keys or network access are needed.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) and the starter backlog in [docs/wave-issues.md](docs/wave-issues.md).
Licensed under [Apache-2.0](LICENSE).

## Maintainers

| Name | GitHub |
| --- | --- |
| Adeniyi Eniola | [Ennyblack](https://github.com/Ennyblack) |

## Contributors

[![Contributors](https://contrib.rocks/image?repo=Ballast667/ballast-simulation)](https://github.com/Ballast667/ballast-simulation/graphs/contributors)
