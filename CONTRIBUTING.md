# Contributing

Install Node 22.12 or later, pnpm 10, uv, Python 3.11 or later, stable Rust and the desktop build prerequisites for your platform. Install pre-commit with `uv tool install pre-commit`.

```sh
pnpm install
uv sync --project services/engine
pre-commit install
pnpm dev
```

Install the UI test browser once with `pnpm exec playwright install chromium`.

Run `pnpm lint`, `pnpm typecheck`, `pnpm test` and `pnpm build` before opening a pull request. Run `pre-commit run --all-files` to check for secrets and formatting. Before each commit, inspect `git status` and `git diff --cached`. Keep local workspace data, keys, notebooks from private experiments, and tool settings out of commits.

Use a descriptive conventional commit. Explain user-visible behavior and provide a screenshot for UI changes. Security concerns belong in the private reporting channel.

Regenerate the screen captures from the browser entry points using `pnpm test --update-snapshots=all`. The [desktop design](DESIGN.md) lists the Figma source and reference dimensions.
