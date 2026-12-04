# Sift

Sift is a free, open-source desktop lab for research. Ask a question, attach data if you have it, and follow Lead as it commissions agents to find sources, read papers or run experiments in notebooks. Each agent appears in a live tree with its current work, findings and cost. Open a report citation to inspect the source or the executed cell behind it. Projects and checkpoints stay on your machine.

![A live Sift research tree alongside the Lead conversation and evidence panel](docs/screenshots/demography-tree.png)

## Quick start

Open Sift and choose **Settings → Add provider**. Save your connection and select **Test connection**. Credentials go into the system keychain. To run Sift from source, follow the local setup instructions. [Build and launch Sift](CONTRIBUTING.md)

1. Choose **New research** and enter your question. You can attach local files, a folder or public URLs before starting.
2. Select a saved research connection. A local connection uses your installed model. For metered inference, the default limits are **$5 per run and $5 per project**. Sift assigns roles automatically.
3. Follow **Lead** in the tree. Select an agent to open its notebook, source decisions or review. The right panel shows its ledger, sources and activity. Each external search or download asks for approval.
4. Send a message to redirect the research. Open **Graph view** for task dependencies or jump to the report when it is ready. Select linked measurements and passages to inspect their evidence.

## How research works

- Lead uses your question and attachments to choose an approach. It can commission a dataset search, a literature review, a descriptive analysis or a comparison of experimental methods.
- Agents record the catalog results they considered and why they selected a source. Downloads are cached with their retrieval details and content hashes. Literature findings cite passages from the retrieved documents.
- Approach agents execute code in project notebooks. A Critic reviews the evidence. For numerical studies, the Replicator can repeat measurements in a fresh kernel. The results ledger records the notebook, cell, run, code hash and data hash behind a number.
- Pause, redirect or stop work from the selected node. The activity history records actions and decisions. Spending limits and checkpoints persist across restarts.

Use **Cmd/Ctrl+K** to open the command palette. [Source catalogs and terms](docs/research-sources.md)

Verified runs cover public data discovery, a literature review, a local file analysis and a five-method study of teen employment. The employment study includes the Critic's decisions, a replicated notebook and per-agent costs from two paid runs. [Findings and screenshots](docs/research-verification.md) · [Employment study](docs/studies/minimum-wage/README.md)

## Architecture

```mermaid
flowchart LR
  W[Desktop workspace] <--> E[Local research engine]
  E <--> M[Selected model connection]
  E --> T[Research task graph]
  T --> S[Approved searches and cached sources]
  T --> K[Branch kernels and notebooks]
  K --> C[Captured outputs]
  C --> L[Results ledger]
  L --> R[Cited report]
  S --> R
  T --> D[Local activity, costs and checkpoints]
```

## Optional examples

- **Signal recovery** compares smoothing methods against a known signal. Open a branch to inspect its executed cells, then compare the captured errors.
- **Prediction market strategies** studies historical quotes with modeled fees, spread and slippage. The weather and baseball extracts adapt public data collected by Dinesh Gopalakrishnan. Their limited market coverage and short holdout constrain the conclusions. [Methods and source terms](docs/market-data.md) · [Data attribution](services/engine/sift_engine/market_sample/NOTICE.txt)

Both are available from **Examples**. Paper trading is separate and off by default. Sift supports research and simulation only. Backtested results do not guarantee future returns. Prediction-market access depends on your jurisdiction. [Paper simulation](docs/paper-trading.md)

## Roadmap

Future work includes isolated kernels for additional desktop platforms, budgeted research with more model providers and additional reusable research examples.

## Contributing

[Contributing guide](CONTRIBUTING.md) · [Code license](LICENSE) · [Code of conduct](CODE_OF_CONDUCT.md) · [Security policy](SECURITY.md)
