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

## Minimum-wage panel and cap refusal

To repeat the published study in the desktop app, test the saved provider in Settings, start a project with the published question, and attach the public panel. In **Configure run**, choose that provider, a $2.91 run limit and a $3 project limit. Once the report is complete, choose **New run** in the same project and set a $0.04 run limit. Both desktop runs in the published study used the default role models. The exact call at which the budget stops depends on the usage and reservations in that run. If macOS requests access to the saved provider, respond in its Keychain dialog. [Study inputs, findings and screenshots](studies/minimum-wage/README.md)

The wage-panel verifier runs the checked-in study twice in a single project. The full study has a $2.91 run limit. The second run uses a smaller limit derived from the first Lead reservation and the project's shared memory, up to $0.09. Both runs share a $3.00 project limit. The second run assigns a mini model to the Lead and a full model to branch agents so the exported trace can show a paid call followed by a pre-dispatch refusal.

Build the current macOS app, save an official OpenAI keychain profile with access to both models, and choose an absolute private output directory. The driver creates its `wage-panel` child exclusively. Repeating the command for the same directory stops before another project starts.

```sh
SIFT_OPENAI_PROFILE_ID=PROFILE_UUID \
SIFT_OPENAI_REVIEW_DIR=/absolute/private/review-directory \
cargo test --locked --manifest-path apps/desktop/src-tauri/Cargo.toml \
  openai_live_test::live_openai_wage_panel -- --ignored --exact --nocapture
```

The verifier attaches the public panel through the project inputs API. It requires the checked-in question, panel and source manifest and runs with attachment-only source access. The OS-keychain test passes the provider key to the driver through an anonymous pipe.

Each of `full/` and `capped/` contains the terminal project snapshot, full trace, `calls.tsv`, `nodes.tsv` and `cost.json`. The per-call table records the Responses ID, task, model, input, cached and output tokens, applied standard rates, reservation, recomputed cost and recorded cost. The per-task table includes zero-spend nodes. The verifier checks these figures against the terminal Responses usage events and the cumulative project commitment. They represent token usage priced at Sift's tariff. An account invoice may also reflect credits, taxes or other pricing. Keep response IDs and local workspace files private when preparing public examples.

The frozen `full/lab/` can reopen the completed report. The shared `lab/` reopens the capped run. The driver also saves a live full-run snapshot if it observes a branch executing. A failed or interrupted verification retains its workspace for inspection.
