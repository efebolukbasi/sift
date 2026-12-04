# Verify a real OpenAI research run

This macOS integration test launches the packaged Sift engine, runs the prediction-market sample in isolated Jupyter kernels, and pays for actual Responses API calls. Each invocation starts a fresh project with a $5 run cap and a $5 project cap. An interrupted run can incur charges. Check its saved spend before starting another.

1. Save a provider in Sift Settings for the official OpenAI endpoint. The default role selection requires access to `gpt-5.4` and `gpt-5.4-mini`.
2. Find the profile's public UUID. In Keychain Access, search for the service `org.siftlab.desktop.providers` and read the item's **Account** field. The UUID also appears in the filenames of the public provider profiles in the app's configuration folder.
3. From the repository root, build the bundle and explicitly select the ignored test. Replace `PROFILE_UUID` with that public identifier.

```sh
pnpm package --bundles app
SIFT_OPENAI_PROFILE_ID=PROFILE_UUID cargo test --locked \
  --manifest-path apps/desktop/src-tauri/Cargo.toml \
  openai_live_test::live_openai_sample -- --ignored --exact --nocapture
```

The test reads the selected credential through the system keychain. The driver receives it through a private pipe and connects directly to the sidecar over authenticated loopback. Regular test runs skip this test. The live entry point refuses to run under CI.

The driver prints a private workspace path and retains it after success or failure. Set `SIFT_OPENAI_REVIEW_DIR` to a directory outside the repository to keep the workspace beyond temporary-directory cleanup. Each workspace contains these artifacts.

| Artifact                                          | Contents                                                     |
| ------------------------------------------------- | ------------------------------------------------------------ |
| `verification.json`                               | Run state, spend, reservations, billed calls and ledger size |
| `lab/lab.sqlite`                                  | Task graph, activity trace, per-call usage and checkpoints   |
| `lab/projects/<project>/research/<run>/report.md` | Final report with links to captured results                  |
| `lab/projects/<project>/research/<run>/tasks/`    | Agent notebooks, kernel outputs and their capture history    |

Verification checks overlapping branch execution, a Critic send-back, a Replicator check, usage billed to each role and both spending caps. It resolves each report number to its ledger entry and checks every ledger value against the saved kernel output, source hash and data provenance. It also scans retained artifacts for the exact provider credential. A call that requires separate spend approval stops the unattended test.
