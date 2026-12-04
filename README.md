# Sift

Sift is a local-first desktop lab for computational experiments. Its goal is to let you ask a research question, direct agents working in standard Jupyter notebooks, and trace each reported result to the code and kernel output behind it. The project is free and licensed under Apache-2.0.

![Sift showing an example notebook, its captured signal and the activity timeline](docs/screenshots/notebook.png)

## In this milestone

- Create local project drafts and navigate with the keyboard or command palette.
- Inspect three executable example notebooks, fold code and output, replay saved activity and compare filter estimates.
- Open a metric’s source to check its notebook, cell ID, execution timestamp and code hash. Download the notebook and its helper to rerun locally.
- Resize the notebook and activity panes. Review components and interaction states at `/dev/ui`.

The example runs are bundled with the app. Live agent execution and provider connections are on the roadmap.

[First run](docs/screenshots/empty.png) · [Branch overview](docs/screenshots/overview.png) · [Compare](docs/screenshots/compare.png) · [Providers](docs/screenshots/settings.png) · [Command palette](docs/screenshots/commands.png) · [Component library](docs/screenshots/components.png)

## Quick start

Install Node 22.12+, pnpm 10, uv, Python 3.11+, stable Rust and the native build tools for your platform. See the [desktop prerequisites](https://v2.tauri.app/start/prerequisites/).

```sh
pnpm dev
```

The development command installs the locked workspace dependencies, opens the desktop window and starts the loopback Python engine. Select **Signal recovery** in the sidebar to explore the example. Press **Cmd/Ctrl+K** to open commands.

Use `pnpm package` to build an application with a bundled engine. The macOS application has been launched and verified locally.

## Architecture

```mermaid
flowchart LR
  UI[React workspace] -->|Desktop IPC| T[Tauri]
  T -->|Launch and supervise| E[Local Python engine]
  N0[Bundled example notebooks] -->|Captured display outputs| UI
  E -. planned .-> K[Branch kernels]
  K -.-> N[Project notebooks]
  E -.-> L[SQLite results ledger]
```

## Roadmap

1. Complete — desktop shell, example notebooks and design system.
2. Provider configuration and keychain-backed credentials.
3. Isolated Jupyter kernels, bounded agent tools and an output ledger.
4. Parallel execution, steering and reports linked to captured results.

## Contributing

Read the [contributing guide](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md) and [security policy](SECURITY.md).
