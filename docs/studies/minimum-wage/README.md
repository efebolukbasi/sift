# Minimum wage and teen employment

This study compares changes in the civilian employment-to-population ratio for residents ages 16–19 around a state's first qualifying minimum-wage increase. Other states supply the comparison trends. The local project contains the same public input for every approach. [Study question](question.txt) · [Event panel](panel.csv) · [Download URLs and SHA-256 checksums](source-manifest.json)

## Findings from the paid desktop run

Teen employment grew more slowly in the seven qualifying states than the comparison methods predicted. The estimates were sensitive to the choice of controls. All five methods made larger errors in pre-increase years than a simple prediction of no change. The evidence is insufficient to attribute the employment differences to the wage increases. [Paid report, notebooks, input and evidence receipts](paid-report.zip) · [Agent tree during the run](../../screenshots/wage-panel-paid-tree.png) · [Final report in Sift](../../screenshots/wage-panel-paid-report.png)

| Approach                                   | Pre-increase prediction error | Event-year difference | Difference through 2023 |
| ------------------------------------------ | ----------------------------: | --------------------: | ----------------------: |
| Pooled control change                      |                         1.450 |                −0.640 |                  −1.856 |
| Pretrend-matched adjacent controls         |                         1.733 |                −0.423 |                  −2.339 |
| Median neighboring change                  |                         1.824 |                −0.656 |                  −2.364 |
| Adjacent-control difference-in-differences |                         1.838 |                −0.832 |                  −2.517 |
| Trend-adjusted adjacent controls           |                         2.394 |                −1.260 |                  −6.567 |

All figures are percentage points. The first column measures mean absolute error over fourteen pre-increase observations. Pooled controls won the five-way comparison, but the no-change benchmark had a smaller error of **1.165**. The Critic rejected pooled controls for the primary interpretation because, on average, **88.6%** of their donors were outside the neighboring states the question specified. It also rejected the four neighbor-only methods because of their pre-increase errors. A fresh kernel reproduced the pooled estimator's pre-increase and post-increase observations. Follow-up through 2023 covers a different number of years for each cohort.

The desktop used the saved provider connection and default role assignments. Ten metered Responses API calls used 8,966 input tokens and 1,366 output tokens, for **$0.025268500** at the standard model tariffs. Each task's cost reconciled to the token counts on its model responses and the stored project total. The ledger captured 132 measurements from notebooks. [Per-node usage and costs](paid-full-node-costs.tsv)

## Population and exposure

The employment ratio is 100 times employed civilian teenagers divided by all civilian teenagers, including those outside the labor force. The numerator adds the male and female employed cells in American Community Survey one-year table B23001. The denominator adds the two age-group totals and subtracts the Armed Forces counts. The six estimate cells are 007, 093, 003, 089, 005 and 091. The regular 2020 one-year release is unavailable. The panel leaves that year missing. Each state-year uses the survey's published counts, rounded to six decimal places only after calculating the percentage. [ACS summary files](https://www.census.gov/programs-surveys/acs/data/summary-file.html) · [2020 data availability](https://www.census.gov/programs-surveys/acs/data/experimental-data/1-year.html)

The historical wage series uses the higher of the published state and federal general minimum. Through 2022 it uses the annual minimum and maximum from the dated Vaghul–Zipperer release. An increase during a calendar year counts in that year, so an event-year observation can include months before the increase. For 2023, the wage column uses the January rate. The January 2024 snapshot also screens donors for a rate change late in 2023. A missing state minimum uses the federal floor. Jurisdictions with ambiguous above-federal rate ranges in either snapshot fall outside the analysis. Local ordinances, tipped and youth rates, employer exemptions and enforcement can change a teenager's actual exposure. [Historical wage data, release 1.4.0](https://github.com/benzipperer/historicalminwage/releases/tag/v1.4.0) · [Wage and Hour Division tables and coverage notes](https://www.dol.gov/agencies/whd/state/minimum-wage/history)

The historical release supplies the event dates because a date check found a discrepancy in the federal retrospective table. For example, New Mexico's governor identifies January 2020 as the first effective increase since 2009. [State announcement](https://www.governor.state.nm.us/2019/04/02/gov-lujan-grisham-authorizes-first-statewide-minimum-wage-increase-since-2009/)

## Comparison design

Eligibility starts with the contiguous states. A treated state needs a first observed increase within 2015–2023, four consecutive observed years at a stable wage immediately beforehand, and at least one unchanged neighboring state. Controls must keep the same wage across the observed screening period. Neighbor status requires a shared boundary arc on the pinned map. It describes state adjacency, so it cannot identify local labor markets or workers who commute across a border. Repeated appearances of a control in different events refer to the same state. [State identifiers](https://www2.census.gov/geo/docs/reference/state.txt) · [Boundary data](https://github.com/vega/vega-datasets/blob/664c6e41292e9f0338f2f56f19c251e5766d0c3f/data/us-10m.json)

Seven treated states qualify: Arkansas, Maine, Maryland, Massachusetts, Nebraska, South Dakota and West Virginia. Twenty states meet the unchanged-control screen. This limits the result to these cohorts, with most onsets in 2015. State survey sampling error, local wage policies, spillovers, later increases and other economic changes all matter. There are too few independent treated states to read a small difference as a national causal effect.

Each method receives the same pre-event folds. The Critic can compare mean absolute errors against each other and against the prediction of no change. Only after recording the comparison does the engine measure the event-year contrast and the change through 2023. Methods use percentage points and give each qualifying treated state equal weight.

## Observed results in the local-model run

Lead commissioned three independent notebook branches. The Critic rejected pooled controls for primary interpretation and downgraded both neighbor methods. A fresh kernel reproduced the pooled result. Seven treated states supplied fourteen pre-event comparisons. [Branching tree](../../screenshots/wage-panel-local-tree.png) · [Completed report](../../screenshots/wage-panel-local-report.png) · [Download the report, evidence receipts, captured notebooks and inputs](local-report.zip)

| Approach                                   | Pre-event mean absolute error | Event-year difference | Difference through 2023 |
| ------------------------------------------ | ----------------------------: | --------------------: | ----------------------: |
| Pooled control change                      |                         1.450 |                −0.640 |                  −1.856 |
| Adjacent-control difference-in-differences |                         1.838 |                −0.832 |                  −2.517 |
| Pretrend-matched adjacent controls         |                         1.733 |                −0.423 |                  −2.339 |

All figures are percentage points. Pooled controls had the lowest error among the three competing methods. Simply predicting no change had a lower error still, **1.165**. The neighbor-only estimates suggest slower teen employment growth in the qualifying states, but none of these comparisons supported a confident causal conclusion. In particular, the comparison says little about states excluded by the stability or adjacency criteria.

The local model made eight calls across thirteen nodes and incurred **$0 in provider charges**. The node export includes each task's input tokens, output tokens and cost. The paid verifier uses a saved connection and reconciles each Responses API usage receipt against its task in the project. [Per-node cost export](local-node-costs.tsv) · [Paid verification instructions](../../openai-verification.md)

## Failure checks

- Killing a kernel during execution preserved the partial cell output and marked the branch failed. The incomplete cell produced no ledger entry. Resuming reran the cell in a fresh kernel. [Kernel failure](../../screenshots/study-kernel-failure.png)
- A dataset that returned HTTP 404 kept its retrieval error in Sources and the agent tree. Discovery could continue with another source. The screenshot uses a controlled HTTP endpoint so the case is repeatable. [Source failure](../../screenshots/study-source-failure.png)
- In a second **paid** run of the same wage project, the desktop kept the $3 cumulative project cap and set the run cap to $0.04. Seven billed calls used 4,562 input and 781 output tokens for **$0.013997250**. The Critic needed a new $0.046692500 reservation. Sift marked the Critic blocked before dispatch and finished with zero reserved or unconfirmed charges. Together the two paid runs used **$0.039265750** at the recorded model tariffs. [Budget failure in the paid study](../../screenshots/wage-panel-paid-budget.png) · [Per-node costs in the capped run](paid-capped-node-costs.tsv)
- A second run in the same verification project replayed a recorded API response. Its first call accounted for $0.001083 at the model tariff. The next call needed a reservation of $0.01125975 against a total run cap of $0.0111285. Sift stopped before dispatch, showed the reason on the affected node and released all reservations. This replay incurred $0 in provider charges. [Budget stop](../../screenshots/study-budget-replay.png)

## Reproduction

Open a new Sift project, enter the study question and attach the CSV. The general research workspace supports this panel without a study-specific screen. The opt-in local end-to-end test uses a configured loopback model and real Jupyter kernels.

```sh
npm test -- --grep @panel-study
```

To regenerate the public input and its manifest, pass an empty cache and output directory to the builder using Python 3.11 or newer. The cache makes subsequent builds repeatable without downloading the sources again. Compare the regenerated manifest with the published one to identify upstream revisions.

```sh
python3 docs/studies/minimum-wage/build_panel.py /tmp/sift-wage-cache /tmp/sift-wage-output
```
