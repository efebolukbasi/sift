# Sift

Sift is a free, open-source desktop lab for research. Ask a question, attach data if you have it, and follow Lead as it commissions agents to find sources, read papers or run experiments in notebooks. Each agent appears in a live tree with its current work, findings and cost. Open a report citation to inspect the source or the executed cell behind it. Projects and checkpoints stay on your machine.

![Sift follows a research question from the agent tree to a notebook output and the report’s evidence verdict](docs/sift-research-demo.gif)

A local model compared three ways to estimate how teen employment changed after a minimum-wage increase. All three predicted pre-increase trends less accurately than assuming no change. The report explains its **Inconclusive** verdict and links to the measurements behind it. [Study question and data](docs/studies/minimum-wage/README.md)

## Install

**macOS on Apple silicon.** Download `Sift-0.1.0-macOS-arm64.zip` and `SHA256SUMS` from the release. The release notes identify the signature type and archive checksum. In the download folder, run the command below to verify the archive. Double-click the ZIP in Finder, move **Sift.app** to **Applications**, then open it. The app includes the research engine and Python notebook runtime. [Sift releases](https://github.com/efebolukbasi/sift/releases)

```sh
shasum -a 256 -c SHA256SUMS
```

**From source.** Install Node.js 22.12 or later, pnpm 10, uv, Python 3.11 or later, and stable Rust. On macOS, install the Xcode Command Line Tools. Start the desktop app from a checkout with these commands.

```sh
git clone https://github.com/efebolukbasi/sift.git
cd sift
pnpm install --frozen-lockfile
uv sync --project services/engine --locked
pnpm dev
```

Live Jupyter kernels currently require macOS. [Development and test instructions](CONTRIBUTING.md)

## Quick start

Open **Settings → Add provider**, save a connection and choose **Test connection**. Sift stores credentials in the system keychain. A local research model needs a loopback endpoint with streaming and structured-output support.

1. Choose **New research** and enter your question. You can attach local files, a folder or public URLs before starting.
2. Choose **Configure run** and select a saved connection. A local run uses your installed model. For a paid run, choose a default model for the project and optionally override it for the Lead, Workers or Critic. The initial limits are **$5 per run and $5 per project**.
3. Follow **Lead** in the tree. Select an agent to open its notebook, source decisions or review. The right panel shows its ledger, sources and activity. Each external search or download asks for approval.
4. Send a message to redirect the research. Open **Graph view** for task dependencies or jump to the report when it is ready. Select linked measurements and passages to inspect their evidence.

## How research works

- Lead uses your question and attachments to choose an approach. It can commission a dataset search, a literature review, a descriptive analysis or a comparison of experimental methods.
- Agents record the catalog results they considered and why they selected a source. Downloads are cached with their retrieval details and content hashes. Literature findings cite passages from the retrieved documents.
- Approach agents execute code in project notebooks. A Critic reviews the evidence. For numerical studies, the Replicator can repeat measurements in a fresh kernel. The results ledger records the notebook, cell, run, code hash and data hash behind a number.
- The report gives the research conclusion an evidence verdict of **Supported**, **Weak**, **Inconclusive** or **Contradicted**. Read its reasoning and open the linked receipts to see what justified the verdict.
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

[Changelog](CHANGELOG.md) · [Contributing guide](CONTRIBUTING.md) · [Code license](LICENSE) · [Code of conduct](CODE_OF_CONDUCT.md) · [Security policy](SECURITY.md)
