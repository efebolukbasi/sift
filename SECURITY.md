# Security

Report vulnerabilities privately using the repository’s **Security → Report a vulnerability** form. If the form is unavailable, contact a maintainer privately through their profile and request a reporting channel. Never include secrets or private notebooks in a public issue.

The engine listens on an ephemeral loopback port. The desktop receives a random session credential through a private pipe. Project requests and live subscriptions require that credential. Model requests go to the configured provider. Credentials stay in the OS keychain and are supplied to the trusted engine for the duration of a request or run. Provider traffic uses HTTPS or loopback HTTP.

On macOS, Sift applies an OS sandbox before the Jupyter kernel accepts cells. A kernel can read its branch’s files, its private runtime and the libraries needed to run Python. Cells cannot change project files, start processes or initiate network requests. The engine writes notebook cells, captured outputs and notes. File deletion and external network access have no approval flow in this milestone and are denied. Other operating systems can use the shell; live execution requires a supported isolation backend.

One agent owns a branch at a time. Runs have step, token and wall-clock budgets. Cells have execution and output limits. Rich output shown in the desktop is restricted to text, JSON and PNG. Editing a cell clears its previous output and provenance. Killing the engine closes the kernel’s parent pipe.
