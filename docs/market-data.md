# Prediction market strategies

The example asks which systematic strategies would have produced positive risk-adjusted returns on resolved prediction markets after fees, spreads and slippage. Each branch receives the same historical book events and starts with $1,000 in simulated cash. The experiment records losing, inactive and unresolved positions alongside profitable ones. Backtested results do not guarantee future returns. Prediction-market access depends on the user's jurisdiction.

## Data and terms

The two bundled extracts adapt the **Polymarket Order Book Dataset (2026), Dinesh Gopalakrishnan**, an independent recording of public prices licensed under Creative Commons Attribution 4.0 International. Sift selects instruments, downsamples quotes, rounds prices and timestamps, and attaches authoritative outcome publication events. Credit the collector and retain the attribution notice when redistributing the extracts. The bundled code uses the project's Apache license. [Source archive](https://huggingface.co/datasets/DineshKumar8399/polymarket-orderbook-dataset/tree/3030329b2a7a58fdf93c9b2aa3c68a0848d63137) · [Collector's notice](https://github.com/DineshKumar8399/polymarket-orderbook-dataset/blob/main/NOTICE) · [Data license](https://creativecommons.org/licenses/by/4.0/)

Book events come from the archive's broad sweep. Each event contains a timestamp and the best displayed YES bid and ask. The source has no queue position, available size or transaction confirmation for these observations. Its late-period volume field is missing. The sample skips the collector's July outage and uses the first observed poll in each contract's half-hour UTC bucket. A missing, one-sided or crossed book invalidates its previous mark. [Collector's data quality notes](https://github.com/DineshKumar8399/polymarket-orderbook-dataset#known-issues)

The universe includes the source's five U.S. daily-high temperature locations and about one third of full-game baseball spread matchups. A fixed hash of the matchup identifier selects baseball games, retaining all recognized spreads for each selected game. A contract becomes available on its first quote. Resolution, price, future activity and returns play no part in membership. Dates encoded in contracts give the risk cutoff at 00:00 UTC on the event day. This conservative proxy excludes same-day entry, including intraday information about eventual results.

## Research clocks

| Phase      | New positions in UTC | Last valuation in UTC | Available outcome releases |
| ---------- | -------------------- | --------------------- | -------------------------- |
| Validation | August 6–18, 2026    | August 22, 2026       | Through August 22          |
| Holdout    | August 24–27, 2026   | September 13, 2026    | Through September 13       |

Warmup quotes begin July 28. Each eligible contract's event date must fall within the current phase's entry window. The simulator walks forward through events. Calibration saves the first usable reference midpoint within a day of each event date. A historical contract contributes its YES outcome to the corresponding category and probability bin only when the outcome first appears in a selected public archive release. Fills, training and cash settlement all use this same clock. Sift disregards convergence-inferred outcomes. Publication can lag the actual resolution by days.

The validation workspace contains contract names, quotes and releases for its permitted horizon. After selection the holdout receives a fresh cash account and retains the earlier public history for training. Only pre-frozen strategies should be scored on the holdout. The short period gives a replication check with considerable sampling uncertainty.

## Hypotheses

| Branch                    | Rule                                                                                                                                                                                                                |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Favorite–longshot bias    | Give the favorite an eight-point probability premium once its midpoint reaches 65%, 70% or 75%.                                                                                                                     |
| Mean reversion            | Fade three quarters of a midpoint move of at least 5, 8 or 12 points since the previous observed poll within one hour.                                                                                              |
| Momentum near resolution  | Follow three quarters of a move of at least 2.5, 5 or 8 points within 24 hours of the event-date cutoff.                                                                                                            |
| Calibration vs. base rate | Within a day of the cutoff, compare the market with its expanding category and probability-decile rate. Require 4, 8 or 16 published examples. Six pseudo-observations shrink the rate toward the current midpoint. |
| Cross-market arbitrage    | Look for two disjoint temperature bands in the same location and date, or nested spreads for the same dated matchup. Require a combined ask below 99, 98 or 96 cents.                                               |

The ordered thresholds define variants zero through two. The Critic needs the count of specifications actually tried across the graph, including extra branches. Predeclared candidates can still overfit a small validation sample.

For two nonoverlapping temperature intervals, buying NO on both gives at least one winning leg under ordinary settlement. For nested baseball spreads, the paired positions are YES on the easier threshold and NO on the harder one. Both legs must be quoted on the signal poll and fill poll. Slug grouping assumes consistent settlement rules and a single game per dated matchup. Cancellations, rescoring, void rules and legging risk can invalidate the apparent edge.

## Execution and accounting

An order must wait for a later poll within one hour. A multi-leg order requires all its books to refresh at the same timestamp. The simulator pays the observed ask for YES and infers the NO ask as one minus the YES bid. Conditional on a fill, each leg receives an adverse price adjustment between 0.25 and 0.75 cents per share from a deterministic draw keyed to its contract, time, side and run seed. The fill check includes the fee and rejects a cost above the signal's fair value. The stress test doubles slippage and reduces the cap from five contracts per leg to two.

The fee scenario uses the documented taker-curve form of quantity times price times one minus price times a fee coefficient. The assumed coefficients are 0.05 for sports and 0.01 for weather. Fees round up to the next cent on each leg. Historical per-market fees, depth and actual fills are unavailable. Price impact, missing size, conversion of the opposite side and simultaneous multi-leg execution remain assumptions. [Venue fee documentation](https://docs.polymarket.com/trading/fees)

Each directional order uses one-quarter Kelly, with net entry cost in the denominator calculation. A positive edge is required after costs. Gross capital per trade is limited to 2% of the last daily net asset value, available cash and the common depth cap. A discrete quantity and per-leg fee rounding determine the actual debit. The simulator admits at most one position per contract. It carries the position until all legs have published settlements. Cash is locked until that point.

| Metric                         | Interpretation                                                                                                                                                                                                                          |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Total return                   | End-of-window cash plus marked positions, divided by initial capital, less one.                                                                                                                                                         |
| Sharpe and Sortino             | Mean daily simple return divided by sample standard deviation or root-mean-square downside, annualized with 365 days and a zero risk-free rate. The clock includes idle days through the last valuation. Undefined ratios remain empty. |
| Maximum drawdown               | Largest positive peak-to-trough decline in daily net asset value.                                                                                                                                                                       |
| Hit rate                       | Fraction of completed baskets that earned positive net profit. Open baskets do not enter the denominator.                                                                                                                               |
| Trades                         | Count of filled directional positions or filled multi-leg baskets.                                                                                                                                                                      |
| Turnover                       | Gross entry notional divided by initial capital. Held-to-settlement redemptions incur no additional trade.                                                                                                                              |
| Settled profit on initial cash | Net profit from fully resolved positions divided by the original cash account.                                                                                                                                                          |
| Terminal return bounds         | Terminal returns if unknown legs pay zero or one. Confirmed legs retain their observed payout in both bounds.                                                                                                                           |
| Coverage                       | Eligible contracts, eligible contracts without published outcomes, settled and open baskets, open cost share, fees and scored days.                                                                                                     |

An available book gives the liquidation-side mark. A missing book or an observation older than a day marks that leg to zero until a fresh book or authoritative outcome arrives. This conservative convention can create deep transient drawdowns and a rebound at publication. Compare the settled-only profit and terminal bounds before interpreting an attractive risk ratio. Selective archive coverage, selective publication, correlated contracts and the very short holdout sharply limit generalization.

## Reproduction

Each run copies its phase extract, simulator and attribution notice alongside the notebook. The cell checks the data and simulator digests before replaying the events, then emits a JSON mapping that the results ledger captures with its run provenance. The normal example runs entirely from the bundled extracts.

To rebuild the extracts, run the command below from the repository root. It downloads only fixed public URLs in the source manifest. Each cached archive is verified by SHA-256 and reused across rebuilds. Supply a cache directory outside the repository. Omit the download flag to require an entirely offline rebuild.

```sh
uv run --no-project --with duckdb==1.4.3 python examples/prediction-markets/build_sample.py \
  --cache ~/.cache/sift/market-source --download
```

The manifest pins each quote partition's source revision, plus the chosen public revision and UTC publication timestamp for each label release. Data are downsampled at the first poll, rounded to integer ten-thousandths and ordered by time and instrument. The simulator uses only the Python standard library. [Source manifest](../examples/prediction-markets/sources.json) · [Extract builder](../examples/prediction-markets/build_sample.py)
