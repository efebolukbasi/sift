# Security

Report vulnerabilities privately using the repository’s **Security → Report a vulnerability** form. If the form is unavailable, contact a maintainer privately through their profile to request a reporting channel. Describe the affected version and how the issue surfaced. Keep credentials and private notebooks out of public issues.

## Local processes and credentials

Tauri launches the Python engine on an ephemeral loopback port. A private pipe carries the port and a random session credential back to the desktop. Project requests and live subscriptions require that credential. Sift has no service account or telemetry backend.

Enter provider keys in **Settings**. The desktop stores credentials in the OS keychain. Local profile files contain public connection settings, the profile identifier and whether a key exists. Tauri checks the saved provider interface and endpoint before passing the secret to the trusted local engine in memory. Provider requests use HTTPS or loopback HTTP. Paid research requires the official OpenAI endpoint. Kernel processes receive an isolated environment.

Creating a project or selecting a starter prepares local data. Sift selects role models automatically, and you can override them before authorizing a paid run. Starting a hosted research run sends the question, relevant notebook or dataset context, role instructions, findings and user directions to the selected provider. The OpenAI adapter requests standard processing with response storage disabled. Its tool calls select Sift-owned functions. The engine limits response sizes, redacts key-shaped text and records a local trace containing prompts, tool arguments and usage. Treat traces, reports and notebooks as research data when sharing them.

## Code execution and evidence

On macOS, Sift applies an OS sandbox before Jupyter accepts notebook cells. Kernels can read their branch inputs, private runtime and required Python libraries. The sandbox blocks network clients, child processes and changes to project files. The engine owns notebook writes, capture files and SQLite updates. Closing the engine’s control pipe ends its kernels. Live execution on other platforms requires an isolation backend.

The **Add data** action imports explicitly selected UTF-8 datasets into the local project. The engine bounds input size, rejects files containing recognized credential patterns and checks for filename conflicts. Imported data can appear in notebook outputs and model context.

Research tasks use separate kernels and checkpoints. A completed measurement captures a notebook snapshot with raw kernel output. The ledger references the snapshot, cell, run, code hash, data hash, execution time and seed. The report renderer resolves numeric citations from these records. Anyone with write access to the workspace can modify its files. Provenance supports inspection and reproduction.

## Public research sources

A search can disclose its query to the named catalog. The Sources view shows the exact destination of each proposed search or download. Approval is tied to that request and agent. The engine connects over HTTPS to a validated public address and checks the server certificate. Redirects need a separate destination approval. The source transport sends no provider keys, account cookies or authorization headers.

Source records distinguish catalog descriptions from downloaded evidence. The project stores the publisher URL, license information when available, retrieval time and content hash. Study-copy downloads verify the hash against the saved receipt. The originating notebook kernel continues to run inside its existing sandbox. [Source coverage and limits](docs/research-sources.md)

## Spending and interruption

The engine reserves a conservative upper bound for a model call under a SQLite write lock before dispatch. Per-run and per-project limits both default to $5. An individual call reserving at least $0.25 requires a separate approval. Completed calls use provider-reported token counts and the supported model’s standard processing rates. If the response ends before usage arrives, the full reservation counts against the cap as an unconfirmed charge. Pausing or stopping a run can leave a previously dispatched call billable. The live integration test reads a previously saved credential from the system keychain after a local opt-in. [Verification guide](docs/openai-verification.md)

## Example data and paper trading

The sensor starter generates its readings locally. The optional prediction-market example reads bundled public extracts. Its rebuild command downloads pinned archives on explicit request. The separate, off-by-default paper mode fetches public metadata and order books when the user requests a quote. The engine records simulated cash and fills in the local project database. Sift has no exchange login, wallet-key handling or route for submitting real-money orders. Backtested results do not guarantee future returns. Prediction-market access depends on jurisdiction. [Data sources](docs/market-data.md) · [Paper-mode behavior](docs/paper-trading.md)
