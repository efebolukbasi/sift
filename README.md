# Sift

Sift is a local-first desktop lab for computational experiments. Its goal is to let you ask a research question, direct agents working in standard Jupyter notebooks, and trace each reported result to the code and kernel output behind it. The project is free and licensed under Apache-2.0.

## Quick start

Install Node 22.12+, pnpm 10, uv, Python 3.11+, stable Rust and the native build tools for your platform. See the [desktop prerequisites](https://v2.tauri.app/start/prerequisites/).

```sh
pnpm install
pnpm dev
```

The desktop shell starts the Python engine and closes it on exit.

## Architecture

```mermaid
flowchart LR
  UI[React workspace] -->|Desktop IPC| T[Tauri]
  T -->|Launch and supervise| E[Local Python engine]
  E -. planned .-> K[Branch kernels]
  K -.-> N[Project notebooks]
  E -.-> L[SQLite results ledger]
```

## Roadmap

1. Desktop shell and design system.
2. Provider configuration and keychain-backed credentials.
3. Isolated Jupyter kernels, bounded agent tools and an output ledger.
4. Parallel execution, steering and reports linked to captured results.

## Contributing

Read the [contributing guide](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md) and [security policy](SECURITY.md).
