# Sift

Sift is a local-first desktop lab for computational experiments. Ask a research question, watch an agent write and execute Python cells, and inspect the captured kernel output alongside its activity. The project is free and licensed under Apache-2.0.

![A live dice experiment with its model-written cell, kernel output and linked activity](docs/screenshots/live-experiment.png)

## In this milestone

- Configure model connections and test them with a real request. Credentials are stored in the system keychain.
- Run a question in a dedicated Jupyter kernel on macOS. Follow the agent from its first cell to the captured output. Pause, redirect or stop a run.
- Add, edit, run and export cells. Project notebooks are standard files, and each execution records its run, time and code hash.
- Inspect three executable example notebooks, fold code and output, replay saved activity and compare filter estimates.
- Open a metric’s source to check its notebook, cell ID, execution timestamp and code hash. Download the notebook and its helper to rerun locally.
- Resize the notebook and activity panes. Review components and interaction states at `/dev/ui`.

Live projects keep notebooks and activity locally. The bundled Signal recovery project is available for offline exploration.

[First run](docs/screenshots/empty.png) · [Example notebook](docs/screenshots/notebook.png) · [Branch overview](docs/screenshots/overview.png) · [Compare](docs/screenshots/compare.png) · [Providers](docs/screenshots/settings.png) · [Add provider](docs/screenshots/add-provider.png) · [Command palette](docs/screenshots/commands.png) · [Component library](docs/screenshots/components.png)

## Quick start

Install Node 22.12+, pnpm 10, uv, Python 3.11+, stable Rust and the native build tools for your platform. See the [desktop prerequisites](https://v2.tauri.app/start/prerequisites/).

```sh
pnpm dev
```

The development command installs the locked workspace dependencies, opens the desktop window and starts the loopback Python engine. In **Settings → Add provider**, select the interface, enter your endpoint and model identifier, and choose **Test connection**. Compatible endpoints use their API base URL (often ending in `/v1`). Then choose **New project**, type a research question, select the provider and choose **Run experiment**. Select a timeline cell link to inspect its source and output. Press **Cmd/Ctrl+K** to open commands.

Use `pnpm package` to build an application with a bundled engine. The macOS application has been launched and verified locally.

## Architecture

```mermaid
flowchart LR
  UI[React workspace] -->|Desktop IPC| T[Tauri]
  T -->|Launch and supervise| E[Local Python engine]
  N0[Bundled example notebooks] -->|Captured display outputs| UI
  T --> OS[System keychain]
  E --> P[Configured provider]
  E --> K[Isolated branch kernel]
  K -->|IOPub messages| E
  E --> N[Project notebooks]
  E --> A[SQLite activity and runs]
  E -->|WebSocket| UI
  E -.-> L[SQLite results ledger]
```

## Roadmap

1. Complete — desktop shell, example notebooks and design system.
2. Complete — provider configuration and keychain-backed credentials.
3. Complete on macOS — isolated Jupyter kernels, streamed outputs and a bounded single-agent loop.
4. Next — a results ledger for captured metrics and artifact provenance.
5. Parallel agent execution, branch comparison and reports linked to ledger entries.

## Contributing

Read the [contributing guide](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md) and [security policy](SECURITY.md).
