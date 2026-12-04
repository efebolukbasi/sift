# Sift

Sift is a free, open-source desktop lab for computational experiments. Ask a research question and follow agents as they plan competing hypotheses, write notebook cells, run the code and review the outputs. Select a number in a research report to open the cell that produced it. Your notebooks, activity and checkpoints stay on your machine.

![Three signal-recovery methods with their captured error measurements in Sift](docs/screenshots/overview.png)

## Quick start

Open Sift and choose **Settings → Add provider**. Save your connection and select **Test connection**. Credentials go into the system keychain. To run Sift from source, follow the local setup instructions. [Build and launch Sift](CONTRIBUTING.md)

1. Choose **New project** and enter a question that code and data can answer. A project name is optional. For example, ask how measurement noise affects the accuracy of a numerical estimate.
2. Choose **Create project**. If the question needs your data, use **Add data** in the project workspace to import local delimited tables, structured records or text.
3. Choose **Configure run**. Sift assigns models to the agent roles automatically. You can override a role under **Configure models**. The default spending limits are **$5 per run and $5 per project**.
4. Choose **Start paid run** when ready. Follow branches in **Graph**, open a task to inspect its notebook and activity, and visit **Report** for the findings.

For a single-agent experiment, open the notebook, select a supported connection and choose **Run experiment**. This workflow also supports local models. You can edit and rerun the cells as the experiment develops.

## Try a starter

In **New project**, select **Try a starter → Recover a noisy sensor signal**. Sift creates timestamped readings with noise and a known clean reference. Agents compare smoothing methods on earlier readings and evaluate them on later timestamps. Mean absolute error measures how closely each method recovers the clean signal.

To explore without a model connection, open **Examples → Signal recovery**. Its three executed notebooks show how a moving average, a rolling median and exponential smoothing respond to the same noise. [Compare the captured results](docs/screenshots/compare.png)

## How a research run works

1. The Principal Investigator defines hypotheses, success metrics and a budget split. The graph shows which branches depend on shared preparation.
2. Each branch works in a separate notebook and kernel. The Critic inspects code and evidence and can request another experiment. Shared project notes retain findings and failed ideas.
3. The scheduler uses development results to prune or fund follow-ups, records each decision and freezes candidates for final evaluation. The Replicator reruns a selected candidate in a fresh kernel with a different seed.
4. The Synthesizer selects evidence and caveats. Sift renders report numbers from a local results ledger. Each entry records the notebook capture, cell, run, execution time, code hash, data hash and seed.

Select a task to pause, redirect or stop it. Open **Run budget** to inspect the usage and cost of individual calls. Interrupted runs can resume from saved checkpoints. Use **Cmd/Ctrl+K** to open commands. [Explore the task graph](docs/screenshots/research-graph.png)

## Architecture

```mermaid
flowchart LR
  W[Desktop workspace] <--> E[Local research engine]
  E <--> M[Selected model connection]
  E --> T[Research task graph]
  T --> K[Branch kernels and notebooks]
  K --> C[Captured outputs]
  C --> L[Results ledger]
  L --> R[Cited report]
  T --> D[Local activity, costs and checkpoints]
```

## Advanced example · Prediction market strategies

Open **Examples → Prediction market strategies** to study historical returns after fees, spreads and slippage. Branches test favorite–longshot bias, short-term mean reversion, momentum near resolution, calibration against base rates and arbitrage between related contracts.

The simulator processes quotes and published outcomes in chronological order. It models adverse fills and fractional position sizing, counts the variants tried and reserves a final holdout for evaluation. The source lacks historical depth and the holdout is short. The bundled weather and baseball extracts adapt public records collected by Dinesh Gopalakrishnan. Sift filters and downsamples quotes, rounds prices and joins published outcomes. The extracts are licensed for reuse with attribution. [Study methods and source terms](docs/market-data.md) · [Data attribution](services/engine/sift_engine/market_sample/NOTICE.txt)

**Paper trading** is separate and off by default. Simulated fills use public quotes and update a local paper balance. Sift supports research and simulation only. Backtested results do not guarantee future returns. Prediction-market access depends on your jurisdiction. [Paper simulation](docs/paper-trading.md)

## Roadmap

Future work includes isolated kernels for additional desktop platforms, budgeted research with more model providers and additional reusable research examples.

## Contributing

[Contributing guide](CONTRIBUTING.md) · [Code license](LICENSE) · [Code of conduct](CODE_OF_CONDUCT.md) · [Security policy](SECURITY.md)
