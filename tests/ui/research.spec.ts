import { tmpdir } from "node:os";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import {
  marketProject,
  defaultModels,
  type Research,
  type ModelSelection,
  type PaperAccount,
} from "../../apps/desktop/src/researchTypes";
const origin = "http://127.0.0.1:19382";
const path = "/projects/" + marketProject.id;
const nativeCalls: { action: string; scope?: string }[] = [];
const evidenceId = "7518aff1-51dd-48a6-940b-191787ff8245";
const roles = [
  "pi",
  "data",
  "branch",
  "branch",
  "critic",
  "replicator",
  "synthesizer",
];
const labels = [
  "Plan hypotheses",
  "Prepare event history",
  "Mean reversion",
  "Calibration",
  "Review fills",
  "Replicate result",
  "Write report",
];
const deps = [[], ["0"], ["1"], ["1"], ["2", "3"], ["4"], ["5"]];
const fixture: Research = {
  id: "ui-run",
  state: "running",
  run_cap: 5,
  project_cap: 5,
  spent: 0.042,
  reserved: 0.01,
  project_spent: 0.052,
  nodes: roles.map((role, i) => ({
    id: String(i),
    label: labels[i],
    role,
    branch: i === 2 || i === 4 ? "reversion" : "",
    deps: deps[i],
    state:
      i < 2
        ? "complete"
        : i === 2
          ? "running"
          : i === 4
            ? "approval"
            : "pending",
    detail:
      i === 4
        ? "Review the next model call before spending."
        : "Checking event-time trade eligibility.",
    notebook: i === 2 ? "strategy.ipynb" : null,
    budget: i === 2 ? 0.9 : 0,
  })),
  ledger: [
    {
      id: evidenceId,
      node: "2",
      metric: "trade_count",
      value: 3,
      phase: "validation",
      cell: "cell-alpha",
      notebook: "evidence.ipynb",
      run: "ui-run",
      code_hash: "a".repeat(64),
      data_hash: "b".repeat(64),
      seed: 7,
    },
  ],
  trace: [
    {
      seq: 103,
      node: "2",
      kind: "observation",
      at: "2026-01-20T10:00:00Z",
      detail: "Kernel returned a metric.",
    },
  ],
  memory: [{ node: "2", kind: "dataset_note", text: "Require a prior quote." }],
  report:
    "# Research notes\nObserved trades [" + "3](ledger/" + evidenceId + ".md).",
  calls: [
    {
      node: "2",
      model: "gpt-5.4-mini",
      input_tokens: 200,
      cached_tokens: 50,
      output_tokens: 150,
      cost: 0.042,
      maximum: 0.05,
      status: "billed",
    },
  ],
  roles: defaultModels,
};
async function workspace(
  page: Page,
  initial: Research | null,
  preference?: ModelSelection,
) {
  nativeCalls.length = 0;
  const snapshot = {
    ...marketProject,
    state: "idle",
    kernel: "stopped",
    run: null,
    active_cell: null,
    cells: [],
    events: [],
    research: initial,
    model_selection: preference,
  };
  let socket: ((s: typeof snapshot) => void) | undefined;
  await page.exposeFunction(
    "captureAction",
    (data: { action: string; scope?: string }) => nativeCalls.push(data),
  );
  await page.addInitScript(
    ({ origin }) => {
      Object.assign(window, {
        isTauri: true,
        __TAURI_INTERNALS__: {
          invoke: async (cmd: string, payload: Record<string, unknown>) => {
            if (cmd === "engine_status") return "ready";
            if (cmd === "provider_list")
              return [
                {
                  id: "openai",
                  name: "Research connection",
                  kind: "compatible",
                  endpoint: "https://api.openai.com/v1",
                  model: "gpt-5.4-mini",
                  has_key: true,
                },
              ];
            if (cmd === "provider_action")
              return (
                window as unknown as { captureAction: (r: unknown) => void }
              ).captureAction(payload.research);
            return { url: origin, token: "" };
          },
        },
      });
    },
    { origin },
  );
  await page.route(origin + "/projects", (r) =>
    r.fulfill({
      json: r.request().method() === "GET" ? { projects: [] } : snapshot,
    }),
  );
  await page.route(origin + "/projects/*/inputs", (r) =>
    r.fulfill({ json: { files: [] } }),
  );
  await page.route(origin + "/projects/*/sources", (r) =>
    r.fulfill({ json: { sources: [] } }),
  );
  await page.route(origin + path + "/research/notebook/2", (r) =>
    r.fulfill({
      json: {
        cells: [
          {
            id: "cell-alpha",
            cell_type: "code",
            source: "print(trades)",
            outputs: [{ output_type: "stream", text: "3\n" }],
          },
        ],
      },
    }),
  );

  await page.routeWebSocket("ws://127.0.0.1:19382/**", (ws) => {
    socket = (s) => ws.send(JSON.stringify(s));
    ws.onMessage(() => socket?.(snapshot));
  });
  await page.route(origin + path + "/research/control", (r) => {
    nativeCalls.push(r.request().postDataJSON());
    return r.fulfill({ json: {} });
  });
  await page.route(origin + path + "/research/trace**", (r) => {
    const id = new URL(r.request().url()).searchParams.get("node");
    return r.fulfill({
      json: {
        trace: (initial?.trace ?? [])
          .filter((e) => !id || e.node === id)
          .reverse(),
      },
    });
  });
  await page.goto("/research/" + marketProject.id);
  await expect(
    page.getByRole("heading", { name: marketProject.question }),
  ).toBeVisible();
  return (run: Research) => socket?.({ ...snapshot, research: run });
}
const screenshot = async (page: Page, name: string) => {
  await page.evaluate(() => document.fonts.ready);
  if (
    process.env.SIFT_RESEARCH_REVIEW === "1" ||
    test.info().config.updateSnapshots === "all"
  )
    await page.screenshot({
      path: join(
        process.env.SIFT_SCREENSHOT_DIR ?? tmpdir(),
        "sift-research-" + name + ".png",
      ),
      animations: "disabled",
    });
};
test("paid research uses explicit limits and per-role models", async ({
  page,
}) => {
  await workspace(page, null);
  await page
    .getByRole("button", { name: "Configure run", exact: true })
    .click();
  await expect(page.getByLabel("Run limit (USD)")).toHaveValue("5");
  await expect(
    page.getByRole("combobox", { name: "Critic", exact: true }),
  ).toHaveCount(0);
  await screenshot(page, "setup");
  await expect(
    page.getByRole("combobox", { name: "Project model", exact: true }),
  ).toHaveValue("gpt-5.4-mini");
  await page.getByText("Role overrides", { exact: true }).click();
  await expect(
    page.getByRole("combobox", { name: "Critic", exact: true }),
  ).toHaveValue("");
  await page
    .getByRole("combobox", { name: "Workers", exact: true })
    .selectOption("gpt-5.4");
  await page.getByLabel("Run limit (USD)").fill("6");
  await expect(page.getByLabel("Run limit (USD)")).toHaveAttribute(
    "aria-describedby",
    "budget-error",
  );
  await expect(
    page.getByRole("button", { name: "Start paid run" }),
  ).toBeDisabled();
  await page.getByLabel("Run limit (USD)").fill("4");
  await screenshot(page, "models");
  expect(nativeCalls).toHaveLength(0);
  await page.getByRole("button", { name: "Start paid run" }).click();
  await expect
    .poll(() => nativeCalls)
    .toMatchObject([
      {
        action: "start",
        sample: true,
        run_cap: 4,
        project_cap: 5,
        model_selection: {
          model: "gpt-5.4-mini",
          overrides: { workers: "gpt-5.4" },
        },
        roles: {
          pi: "gpt-5.4-mini",
          critic: "gpt-5.4-mini",
          branch: "gpt-5.4",
          discovery: "gpt-5.4",
          literature: "gpt-5.4",
          replicator: "gpt-5.4",
          synthesizer: "gpt-5.4",
        },
      },
    ]);
});
test("project selections reopen from the snapshot and legacy resumes keep every saved role", async ({
  page,
}) => {
  const saved = { model: "gpt-5.4", overrides: { lead: "gpt-5.4-mini" } };
  const update = await workspace(page, null, saved);
  await page
    .getByRole("button", { name: "Configure run", exact: true })
    .click();
  await expect(
    page.getByRole("combobox", { name: "Project model", exact: true }),
  ).toHaveValue("gpt-5.4");
  await expect(page.getByText("1 active", { exact: true })).toBeVisible();
  await page.getByText("Role overrides", { exact: true }).click();
  await expect(
    page.getByRole("combobox", { name: "Lead", exact: true }),
  ).toHaveValue("gpt-5.4-mini");
  await page
    .getByRole("combobox", { name: "Lead", exact: true })
    .selectOption("");
  await page.getByRole("button", { name: "Start paid run" }).click();
  await expect
    .poll(() => nativeCalls)
    .toMatchObject([
      {
        model_selection: { model: "gpt-5.4", overrides: {} },
        roles: { pi: "gpt-5.4", branch: "gpt-5.4", critic: "gpt-5.4" },
      },
    ]);
  const roles = {
    ...defaultModels,
    discovery: "gpt-5.4",
    literature: "gpt-5.4-mini",
  };
  update({ ...fixture, state: "interrupted", roles });
  await page.getByRole("button", { name: "Resume run", exact: true }).click();
  await expect(
    page.getByRole("combobox", { name: "Project model", exact: true }),
  ).toHaveCount(0);
  await page.getByText("Models used in this run", { exact: true }).click();
  await expect(
    page.locator(".saved-model").filter({ hasText: "Data researcher" }),
  ).toHaveText("Data researchergpt-5.4");
  await page.getByRole("button", { name: "Resume paid run" }).click();
  await expect
    .poll(() => nativeCalls.at(-1))
    .toMatchObject({ action: "resume", roles });
  expect(nativeCalls.at(-1)).not.toHaveProperty("model_selection");
});

test("an inconclusive verdict links the supporting measurement and preserves the report body", async ({
  page,
}) => {
  const reason =
    "No approach passed the pre-event validation check. The replication is diagnostic.";
  const fixtureReport = {
    ...fixture,
    state: "complete",
    nodes: fixture.nodes.map((node) =>
      node.role === "branch" || node.role === "replicator"
        ? { ...node, interpretation: "diagnostic" as const }
        : node,
    ),
    report:
      "# Research findings\n## Evidence verdict\nInconclusive\n" +
      reason +
      "\n## Findings\nNo primary estimator was selected.",
    conclusion: {
      verdict: "Inconclusive" as const,
      reason,
      evidence: [evidenceId],
    },
  };
  await workspace(page, fixtureReport);
  const region = page.getByRole("region", { name: "Evidence verdict" });
  await expect(
    region.getByRole("heading", { name: "Inconclusive" }),
  ).toBeVisible();
  await expect(page.getByText(reason, { exact: true })).toHaveCount(1);
  await expect(
    page.getByText("No primary estimator was selected.", { exact: true }),
  ).toBeVisible();
  const receipt = region.getByRole("button", {
    name: /Trade count.*Mean reversion/,
  });
  await receipt.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Trade count" })).toContainText(
    evidenceId,
  );
  await page.keyboard.press("Escape");
  await expect(receipt).toBeFocused();
  await region.scrollIntoViewIfNeeded();
  await screenshot(page, "evidence-verdict");
  await page.getByRole("treeitem", { name: /Mean reversion/ }).click();
  await expect(page.locator(".node-status")).toContainText(
    "Diagnostic analysis",
  );
});
test("live graph controls, costs, full trace and report provenance", async ({
  page,
}) => {
  const update = await workspace(page, fixture);
  await expect(
    page.getByRole("tree", { name: "Research agents" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Graph view" }).click();
  await page
    .getByRole("button", { name: /Branch agent Mean reversion/ })
    .click();
  await expect(page.locator(".graph-edges path")).toHaveCount(7);
  await expect(
    page.getByRole("button", { name: "Pause run", exact: true }),
  ).toBeEnabled();
  await screenshot(page, "graph");
  await page
    .getByRole("button", { name: "View run cost and model calls" })
    .click();
  await expect(page.getByRole("dialog")).toContainText("gpt-5.4-mini");
  await page.keyboard.press("Escape");
  update({ ...fixture, spent: 0.05795 });
  await expect(
    page.getByRole("button", { name: "View run cost and model calls" }),
  ).toContainText("0.05795");
  await page.getByRole("button", { name: "Stop run", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Stop run?" })).toBeVisible();
  await page.getByRole("button", { name: "Keep running" }).click();
  expect(nativeCalls.some((c) => c.action === "stop")).toBe(false);
  await page
    .getByRole("textbox", { name: "Direction", exact: true })
    .fill("Recheck the split");
  await page.getByRole("button", { name: /Critic Review fills/ }).click();
  await page
    .getByRole("button", { name: /Branch agent Mean reversion/ })
    .click();
  await expect(
    page.getByRole("textbox", { name: "Direction", exact: true }),
  ).toHaveValue("Recheck the split");
  await page
    .getByRole("combobox", { name: "Control scope" })
    .selectOption("branch");
  await page.getByRole("button", { name: "Send agent direction" }).click();
  await expect
    .poll(() => nativeCalls)
    .toContainEqual(
      expect.objectContaining({
        node: "2",
        action: "redirect",
        scope: "branch",
      }),
    );
  await page.getByRole("button", { name: /Critic Review fills/ }).click();
  await page.getByRole("button", { name: "Approve this task" }).click();
  await expect
    .poll(() => nativeCalls)
    .toContainEqual(expect.objectContaining({ node: "4", action: "approve" }));
  const notebook = {
    cells: [
      {
        id: "cell-alpha",
        cell_type: "code",
        source: ["print(trades)"],
        outputs: [{ output_type: "stream", text: ["3\n"] }],
      },
    ],
  };
  await page.route(origin + path + "/research/evidence/" + evidenceId, (r) =>
    r.fulfill({ json: { entry: fixture.ledger[0], cell: notebook.cells[0] } }),
  );
  await page.route(origin + path + "/research/trace**", (r) =>
    r.fulfill({
      json: {
        trace: [{ ...fixture.trace[0], detail: "Complete kernel message." }],
      },
    }),
  );
  await page.getByRole("button", { name: "Full trace" }).click();
  await page.getByText("Observation", { exact: true }).last().click();
  await expect(page.getByRole("dialog")).toContainText(
    "Complete kernel message.",
  );
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "Results" }).click();
  await screenshot(page, "ledger");
  await page.getByRole("tab", { name: "Report" }).click();
  await screenshot(page, "report");
  await page.getByRole("button", { name: "Inspect Trade count 3" }).click();
  await expect(page.getByRole("dialog")).toContainText("a".repeat(64));
  await page.getByRole("button", { name: "Open producing cell" }).click();
  await expect(
    page.getByRole("dialog", { name: "Producing cell" }),
  ).toContainText("print(trades)");
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("button", { name: "Inspect Trade count 3" }),
  ).toBeFocused();
  await page.getByRole("tab", { name: "Graph", exact: true }).click();
  await page.setViewportSize({ width: 800, height: 600 });
  const task = page.getByRole("button", {
    name: /Branch agent Mean reversion/,
  });
  await task.focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Mean reversion", exact: true }),
  ).toBeFocused();
  await screenshot(page, "narrow");
  await page.getByRole("button", { name: "Back to graph" }).click();
  await expect(task).toBeFocused();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("pending saved-key invocations identify the system dialog for run setup and connection tests", async ({
  page,
}) => {
  await workspace(page, null);
  let finish: () => void;
  await page.exposeFunction(
    "waitForProvider",
    () =>
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
  );
  await page.evaluate(() => {
    const target = window as unknown as {
      waitForProvider: () => Promise<void>;
      __TAURI_INTERNALS__: {
        invoke: (cmd: string, args?: unknown) => Promise<unknown>;
      };
    };
    const invoke = target.__TAURI_INTERNALS__.invoke;
    target.__TAURI_INTERNALS__.invoke = async (cmd, args) => {
      if (cmd === "provider_action") return target.waitForProvider();
      if (cmd === "provider_list")
        return [
          ...((await invoke(cmd, args)) as object[]),
          {
            id: "local",
            name: "Local connection",
            kind: "compatible",
            endpoint: "http://127.0.0.1:8080/v1",
            model: "local",
            has_key: false,
          },
        ];
      return invoke(cmd, args);
    };
  });
  const guidance = /respond in the keychain dialog/;
  await page
    .getByRole("button", { name: "Configure run", exact: true })
    .click();
  const setup = page.getByRole("dialog", { name: "Start research run" });
  await expect(setup.getByRole("status")).toBeEmpty();
  await setup.getByRole("button", { name: "Start paid run" }).click();
  await expect(setup.getByRole("status")).toHaveText(guidance);
  await expect(
    setup.getByRole("button", { name: "Connecting…" }),
  ).toHaveAccessibleDescription(guidance);
  await screenshot(page, "keychain-start");
  finish!();
  await expect(setup).toBeHidden();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  const remote = page
    .locator(".provider")
    .filter({ hasText: "Research connection" });
  const local = page
    .locator(".provider")
    .filter({ hasText: "Local connection" });
  await remote.getByRole("button", { name: "Test connection" }).click();
  await expect(
    remote.getByRole("button", { name: "Testing…" }),
  ).toHaveAccessibleDescription(guidance);
  await expect(remote.getByRole("status")).toHaveText(guidance);
  await screenshot(page, "keychain-test");
  finish!();
  await expect(remote.getByRole("status")).toBeEmpty();
  await local.getByRole("button", { name: "Test connection" }).click();
  await expect(local.getByRole("button", { name: "Testing…" })).toBeDisabled();
  await expect(local.getByRole("status")).toBeEmpty();
  finish!();
  await expect(local.getByText("Connected", { exact: true })).toBeVisible();
});
test("paper account and public quote require separate user actions", async ({
  page,
}) => {
  const paper: PaperAccount = {
    enabled: false,
    cash: 1000,
    positions: [],
    quote: null,
    fills: [],
  };
  const requests: string[] = [];
  await page.route(origin + path + "/paper", (r) => {
    if (r.request().method() === "POST") {
      const data = r.request().postDataJSON();
      requests.push(data.action);
      if (data.action === "enable") paper.enabled = true;
      if (data.action === "quote")
        paper.quote = {
          id: "public-book",
          market: "example",
          title: "Example public book",
          bid: 0.4,
          ask: 0.42,
          bid_size: 100,
          ask_size: 100,
          min_quantity: 5,
          used: false,
          observed_at: new Date().toISOString(),
          expires_at: new Date(Date.now() + 60000).toISOString(),
        };
      if (data.action === "buy") {
        expect(data).toMatchObject({
          quantity: 5,
          market: "example",
          quote_id: "public-book",
        });
        paper.quote!.used = true;
      }
    }
    return r.fulfill({ json: paper });
  });
  await workspace(page, null);
  await page.getByRole("button", { name: "Paper trading" }).click();
  await expect(page.getByText("Simulation is off")).toBeVisible();
  await screenshot(page, "paper-off");
  expect(requests).toEqual([]);
  await page.getByRole("button", { name: "Enable paper trading" }).click();
  await expect(page.getByText("$1,000.00")).toBeVisible();
  expect(requests).toEqual(["enable"]);
  await page.getByRole("button", { name: "Fetch public quote" }).click();
  await expect(
    page.getByRole("button", { name: "Simulate sell" }),
  ).toBeDisabled();
  await screenshot(page, "paper-on");
  await page.getByRole("button", { name: "Simulate buy" }).click();
  await expect(
    page.getByText("Fetch a fresh quote to simulate another fill."),
  ).toBeVisible();
  expect(requests).toEqual(["enable", "quote", "buy"]);
});

test("question-first home, optional starter, local inputs and generic run consent", async ({
  page,
}) => {
  await workspace(page, null);
  let loaded: string[] = [];
  await page.route(origin + "/projects/*/inputs**", (r) => {
    if (r.request().method() === "POST") {
      expect(r.request().headers()["content-type"]).toBe(
        "application/octet-stream",
      );
      expect(r.request().postData()).toBe("x,y\n1,2");
      loaded.push(new URL(r.request().url()).searchParams.get("name")!);
    }
    return r.fulfill({
      json: { files: loaded.map((name) => ({ name, bytes: 7 })) },
    });
  });
  await page.goto("/");
  await expect(
    page.getByRole("button", {
      name: "Prediction market strategies",
      exact: true,
    }),
  ).toHaveCount(0);
  await screenshot(page, "home");
  await page.locator("summary").filter({ hasText: "Examples" }).click();
  await page.getByRole("button", { name: "Sensor study" }).click();
  await expect(page.getByLabel("What do you want to research?")).toHaveValue(
    "Which smoothing method best recovers the clean sensor signal on held-out timestamps?",
  );
  await screenshot(page, "starter");
  await page
    .getByLabel("What do you want to research?")
    .fill("How stable is the sensor filter?");
  await page.getByRole("button", { name: "Start research" }).click();
  await expect(
    page.getByRole("button", { name: "Configure run" }),
  ).toBeEnabled();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(nativeCalls).toHaveLength(0);
  expect(
    await page.evaluate(
      () => JSON.parse(localStorage.getItem("sift.projects.v1")!)[0].starter,
    ),
  ).toBe("sensor");
  await expect(page.getByRole("tab", { name: "Paper trading" })).toHaveCount(0);
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Add data" }).click();
  await (
    await chooser
  ).setFiles({
    name: "observations.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("x,y\n1,2"),
  });
  await expect(page.getByRole("list", { name: "Project data" })).toContainText(
    "observations.csv",
  );
  expect(loaded).toEqual(["observations.csv"]);
  await expect(
    page.getByRole("status").filter({ hasText: "Added observations.csv." }),
  ).toBeAttached();
  await screenshot(page, "generic-workspace");
  await page.getByRole("button", { name: "Notebook", exact: true }).click();
  await expect(page).toHaveURL(/\/projects\//);
  expect(nativeCalls).toHaveLength(0);
});
test("a question alone creates a general project with a readable title", async ({
  page,
}) => {
  await page.goto("/");
  const q = "How does noise affect phase estimation?";
  await page.getByLabel("What do you want to research?").fill(q);
  await page.getByRole("button", { name: "Start research" }).click();
  await expect(page.getByRole("heading", { name: q })).toBeVisible();
  const draft = await page.evaluate(
    () => JSON.parse(localStorage.getItem("sift.projects.v1")!)[0],
  );
  expect(draft.name).toBe(q);
  expect(draft.starter).toBeUndefined();
});
test("an archived task loads its node-specific activity", async ({ page }) => {
  await workspace(page, { ...fixture, state: "complete", trace: [] });
  const entry = {
    seq: 1,
    node: "2",
    kind: "observation",
    at: "2026-01-20T10:00:00Z",
    detail: "The kernel evaluated the earlier slice.",
  };
  await page.route(origin + path + "/research/trace?node=2", (r) =>
    r.fulfill({ json: { trace: [entry] } }),
  );
  await page.getByRole("treeitem", { name: /Mean reversion/ }).click();
  await expect(
    page.getByRole("heading", { name: "Mean reversion" }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Activity" }).click();
  await expect(page.locator(".context-entries")).toContainText(entry.detail);
  await page.getByRole("button", { name: "Full trace" }).click();
  const dialog = page.getByRole("dialog", { name: "Activity trace" });
  await dialog.getByText("Observation", { exact: true }).click();
  await expect(dialog).toContainText(entry.detail);
});

test("live agent hierarchy connects steering, source approval and immutable findings", async ({
  page,
}) => {
  const source = {
    id: "src-public",
    title: "Public source record",
    kind: "dataset",
    url: "https://example.org/data",
    path: "files/data.csv",
    filename: "data.csv",
    sha256: "1".repeat(64),
  };
  const run: Research = {
    ...fixture,
    nodes: fixture.nodes.map((n, i) =>
      i === 1
        ? {
            ...n,
            role: "discovery",
            state: "approval",
            sources: [source.id],
            approval: {
              id: "read-public",
              kind: "source_network",
              description: "Read a public dataset",
              requests: [{ url: "https://example.org/data" }],
            },
          }
        : n,
    ),
    sources: [source],
    thread: [
      {
        at: "2026-01-20T10:00:00Z",
        role: "lead",
        text: "Inspect the public observations.",
      },
    ],
    report:
      "# Research findings\n> Data&#58; measured.\n[Public source](sources/src-public.md)\n[Analysis notebook](tasks/2/notebook.ipynb)\n[3](ledger/" +
      evidenceId +
      ".md)",
  };
  await workspace(page, run);
  const tree = page.getByRole("tree", { name: "Research agents" }),
    lead = tree.locator('[data-agent="0"]');
  await expect(tree.locator('[tabindex="0"][role=treeitem]')).toHaveCount(1);
  await expect(lead).toHaveAttribute("aria-selected", "true");
  await page.getByLabel("Hide context").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Show context")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Hide context")).toBeFocused();
  await page
    .getByRole("textbox", { name: "Message Lead", exact: true })
    .fill("Check the source period");
  await page
    .getByRole("textbox", { name: "Message Lead", exact: true })
    .press("Enter");
  await expect
    .poll(() => nativeCalls)
    .toContainEqual(
      expect.objectContaining({
        action: "redirect",
        node: "0",
        message: "Check the source period",
      }),
    );
  await lead.focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Public source request" }),
  ).toBeVisible();
  await expect(page.getByRole("tab", { name: "Sources" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(
    page.getByText("https://example.org/data", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Decline", exact: true }).click();
  await expect
    .poll(() => nativeCalls)
    .toContainEqual(
      expect.objectContaining({
        node: "1",
        action: "decline",
        request_id: "read-public",
      }),
    );
  await lead.click();
  await page.getByRole("button", { name: "Jump to report" }).click();
  await expect(page.locator(".thread-report blockquote")).toHaveText(
    "Data: measured.",
  );
  await expect(
    page.getByRole("heading", { name: "Research findings" }),
  ).toHaveCount(0);
  await page
    .getByRole("button", { name: "Inspect source Public source record" })
    .click();
  await expect(page.getByRole("dialog")).toContainText("files/data.csv");
  await page.route(origin + path + "/research/source/src-public/file", (r) =>
    r.fulfill({ body: "x,y\n1,2", contentType: "application/octet-stream" }),
  );
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download study copy" }).click();
  expect((await download).suggestedFilename()).toBe("data.csv");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Analysis notebook" }).click();
  await expect(page.locator('[aria-label="Agent notebook"]')).toContainText(
    "Kernel output",
  );
  await expect(page).toHaveURL(/#agent=2$/);
  await page.getByRole("button", { name: "Redirect", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Control scope" })
    .selectOption("branch");
  await page
    .getByLabel("Direction", { exact: true })
    .fill("Review the validation split");
  await page.getByLabel("Direction", { exact: true }).press("Enter");
  await expect
    .poll(() => nativeCalls)
    .toContainEqual(
      expect.objectContaining({
        node: "2",
        action: "redirect",
        scope: "branch",
      }),
    );
  await page.setViewportSize({ width: 800, height: 600 });
  await page.getByLabel("Show context").click();
  await expect(
    page.getByRole("dialog", { name: "Agent context" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByLabel("Show context")).toBeFocused();
});

test("tree keeps confirmed task spend separate from holds and explains failures as they arrive", async ({
  page,
}) => {
  const update = await workspace(page, fixture);
  const tree = page.getByRole("tree", { name: "Research agents" }),
    branch = tree.locator('[data-agent="2"]'),
    source = tree.locator('[data-agent="1"]'),
    lead = tree.locator('[data-agent="0"]');
  await expect(branch).toContainText("$0.042");
  const kernel = "Kernel exited while executing the notebook cell.",
    deadUrl = "HTTP 404 while reading the attached source.",
    cap =
      "Run cap of $0.05 would be exceeded. $0.04 committed, $0.02 needed for this call.";
  const calls = [
    { ...fixture.calls[0], cost: 0.000000075, maximum: 0.02 },
    { ...fixture.calls[0], cost: 0.0004, maximum: 0.02 },
    { ...fixture.calls[0], status: "unconfirmed", cost: 0.03, maximum: 0.03 },
    {
      ...fixture.calls[0],
      node: "1",
      status: "reserved",
      cost: 0,
      maximum: 0.012,
    },
  ];
  update({
    ...fixture,
    state: "budget_limited",
    calls,
    spent: 0.000400075,
    reserved: 0.012,
    unconfirmed: 0.03,
    nodes: fixture.nodes.map((node, i) =>
      i > 2
        ? node
        : {
            ...node,
            state: ["blocked", "rejected", "error"][i],
            detail: [cap, deadUrl, kernel][i],
            progress: "Preparing evidence.",
            findings: ["Earlier observation."],
          },
    ),
    thread: [
      {
        role: "user",
        text: "Count the observations.",
        at: "2026-01-20T10:00:00Z",
      },
    ],
  });
  await expect(branch).toHaveAccessibleName(
    /\$0\.000400075 confirmed, \$0\.03 unconfirmed/,
  );
  await expect(branch).toHaveAccessibleDescription(kernel);
  await expect(source).toContainText("$0.012 reserved");
  await expect(source).toHaveAccessibleDescription(deadUrl);
  await expect(lead).toHaveAccessibleDescription(cap);
  await expect(page.locator(".task-diagnostic")).toHaveText(cap);
  await expect(page.getByRole("textbox", { name: "Message Lead" })).toHaveCount(
    0,
  );
  await branch.click();
  await expect(page.locator(".task-diagnostic")).toHaveText(kernel);
  await expect(branch.locator(".agent-cost")).toHaveText("$0.000400075");
  await screenshot(page, "tree-failures");
  await page
    .getByRole("button", { name: "View run cost and model calls" })
    .click();
  const dialog = page.getByRole("dialog", { name: "Run costs" });
  await expect(
    dialog.getByRole("cell", { name: "$0.000000075", exact: true }),
  ).toBeVisible();
  await expect(
    dialog.getByRole("cell", { name: /\$0\.03 unconfirmed/ }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 1120, height: 700 });
  await branch.scrollIntoViewIfNeeded();
  await expect(branch).toBeInViewport();
  expect(await tree.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true,
  );
  await screenshot(page, "tree-failures-narrow");
});

test("binary files and public URLs stay local until a research request is approved", async ({
  page,
}) => {
  await workspace(page, null);
  const inputs: string[] = [],
    urls: string[] = [];
  await page.route(origin + "/projects/*/inputs**", (r) => {
    if (r.request().method() === "POST")
      inputs.push(new URL(r.request().url()).searchParams.get("name")!);
    return r.fulfill({
      json: { files: inputs.map((name) => ({ name, bytes: 3 })) },
    });
  });
  await page.route(origin + "/projects/*/sources", (r) => {
    if (r.request().method() === "POST")
      urls.push(r.request().postDataJSON().url);
    return r.fulfill({ json: { sources: [] } });
  });
  await page.goto("/");
  await page
    .getByLabel("What do you want to research?")
    .fill("Inspect the attached document");
  await page.getByLabel("Add attachments").click();
  const choose = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Files", exact: true }).click();
  await (
    await choose
  ).setFiles({
    name: "study.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("pdf"),
  });
  const upload = await mkdtemp(join(tmpdir(), "sift-folder-"));
  try {
    const dir = join(upload, "observations");
    await mkdir(join(dir, "region"), { recursive: true });
    await writeFile(
      join(dir, "region", "table.tsv"),
      "season\tvalue\nsummer\t4",
    );
    await page.getByLabel("Add attachments").click();
    const folder = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "Folder", exact: true }).click();
    await (await folder).setFiles(dir);
    await expect(
      page.getByRole("list", { name: "Attached sources" }),
    ).toContainText("observations/region/table.tsv");
    await page.getByLabel("Add attachments").click();
    await page.getByRole("button", { name: "URL", exact: true }).click();
    await page.getByLabel("Public URL").fill("https://example.org/data");
    await page.getByRole("button", { name: "Attach URL", exact: true }).click();
    await expect(
      page.getByRole("list", { name: "Attached sources" }),
    ).toContainText("study.pdf");
    expect(inputs).toEqual([]);
    expect(urls).toEqual([]);
    await page.getByRole("button", { name: "Start research" }).click();
    await expect(
      page.getByRole("heading", { name: "Inspect the attached document" }),
    ).toBeVisible();
    expect(inputs).toEqual(["study.pdf", "observations/region/table.tsv"]);
    expect(urls).toEqual(["https://example.org/data"]);
    expect(nativeCalls).toEqual([]);
  } finally {
    await rm(upload, { recursive: true, force: true });
  }
});
