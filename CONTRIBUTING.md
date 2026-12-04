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

## Live research acceptance

On macOS, start a local model server with a compatible chat endpoint, streaming and JSON-schema output. Set `SIFT_TEST_LOCAL_ENDPOINT` and `SIFT_TEST_LOCAL_MODEL` to your loopback endpoint and model ID. They default to `http://127.0.0.1:18341/v1` and `sift-local`.

```sh
npm test -- --grep @live-study
```

This opt-in suite submits three questions through the desktop renderer. Each test starts a real engine in a separate temporary workspace, supplies the native session and a keyless local connection, and runs the notebooks in isolated kernels. The test operator approves the catalog reads needed for the named public-data and literature questions. The attachment study runs offline. CI skips live inference and external catalog access.

The suite checks report citations against notebook outputs, compares the demographic results to the downloaded rows, and independently calculates the answer to the attached-CSV question. Reports and screenshots are written to `.sift/acceptance/`. Temporary workspaces retain the notebooks and source receipts for inspection.

## Packaging a macOS release

On an Apple silicon Mac, use `pnpm package --bundles app` to build the application and Python sidecar. Then package the built bundle using the signing identity selected for that release.

```sh
bash apps/desktop/scripts/package-release-macos.sh \
  apps/desktop/src-tauri/target/release/bundle/macos/Sift.app \
  dist/release "$APPLE_SIGNING_IDENTITY"
```

A Developer ID build uses the same `APPLE_SIGNING_IDENTITY` for the build and packaging steps, including Python's embedded native libraries. For an explicitly ad-hoc build, pass `-` as the identity. The packaging script checks both executables' architectures, signs the sidecar and app, verifies the extracted ZIP, and writes `SHA256SUMS`. State the signature type and notarization status in the release notes.
