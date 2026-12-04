import { expect, test, type Page } from "@playwright/test";
import { spawn, execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";

const panelFolder = path.resolve("docs/studies/minimum-wage");
const studies = [
  {
    slug: "wage-panel",
    title: "Minimum wage and teen employment",
    question: readFileSync(
      path.join(panelFolder, "question.txt"),
      "utf8",
    ).trim(),
    role: "branch",
  },
  {
    slug: "demography",
    title: "Life expectancy in Brazil and Mexico",
    question:
      "How did life expectancy at birth change in Brazil and Mexico between 2015 and 2023? Discover World Development Indicators data for SP.DYN.LE00.IN. Report the observed change in years for each country.",
    role: "discovery",
  },
  {
    slug: "cool-roofs",
    title: "Community acceptance of cool roofs",
    question:
      "Which factors affect community acceptance of cool roofs in Nouna, Burkina Faso? Conduct a focused literature review of open-access field research. Search for cool roofs in Burkina Faso, read the study and cite participants’ reported views and its limits.",
    role: "literature",
  },
  {
    slug: "code-size",
    title: "Size of the research engine modules",
    question:
      "In the attached table of engine modules, which has the most physical source lines? How many lines separate the largest and smallest modules? Describe the observed modules using only the supplied CSV.",
    role: "branch",
  },
];

function moduleInventory() {
  const revision = execFileSync("git", ["rev-parse", "HEAD"], {
    encoding: "utf8",
  }).trim();
  const rows = ["agent", "api", "kernel", "lab", "security", "worker"].map(
    (name) => {
      const source = execFileSync(
        "git",
        ["show", revision + ":services/engine/sift_engine/" + name + ".py"],
        { encoding: "utf8" },
      );
      return [name, source.trimEnd().split("\n").length, revision].join(",");
    },
  );
  return ["module,lines,revision", ...rows, ""].join("\n");
}

type Agent = {
  id: string;
  role: string;
  state: string;
  label: string;
  notebook?: string;
  approval?: { id: string; kind?: string; requests: { url: string }[] };
};
type Study = {
  state: string;
  report: string;
  spent: number;
  reserved: number;
  nodes: Agent[];
  calls: { status: string }[];
  ledger: { id: string; metric: string; value: number; node: string }[];
  sources: { id: string; title: string; path?: string; sha256?: string }[];
  trace: { kind: string; detail: string }[];
};

function checkedStudyCopy(root: string, receipt: Study["sources"][number]) {
  const file = path.resolve(root, receipt.path!);
  expect(file.startsWith(root + path.sep)).toBeTruthy();
  const bytes = readFileSync(file);
  expect(createHash("sha256").update(bytes).digest("hex")).toBe(receipt.sha256);
  return bytes.toString("utf8");
}

function verifyFinding(
  slug: string,
  run: Study,
  projectFolder: string,
  inventory: string,
) {
  const cited = run.ledger.filter((e) =>
    run.report.includes("ledger/" + e.id + ".md"),
  );
  if (slug === "wage-panel") {
    const branches = run.nodes.filter(
      (n) => n.role === "branch" && n.id.startsWith("branch-"),
    );
    expect(branches.length).toBeGreaterThanOrEqual(3);
    const placebos = run.ledger.filter(
      (e) =>
        e.metric === "placebo MAE" && branches.some((n) => n.id === e.node),
    );
    expect(placebos).toHaveLength(branches.length);
    expect(
      placebos.every((e) => e.value >= 0 && Number.isFinite(e.value)),
    ).toBe(true);
    expect(run.report).toMatch(/placebo/i);
    expect(run.report).toMatch(/downgrad|reject|lower confidence/i);
    expect(cited.some((e) => e.metric === "end-year contrast")).toBe(true);
    expect(
      run.nodes.some((n) => n.role === "replicator" && n.state === "complete"),
    ).toBe(true);
    return;
  }
  if (slug === "cool-roofs") {
    const paper = run.sources.find(
      (s) => s.sha256 && /cool roofs/i.test(s.title) && /Nouna/i.test(s.title),
    );
    expect(paper).toBeTruthy();
    const original = checkedStudyCopy(projectFolder, paper!).replace(
      /\s+/g,
      " ",
    );
    const citedPassages = [
      ...run.report.matchAll(
        /^> ([^\n]+)\n\n\[[^\n]+\]\(sources\/([\w-]+)\.md\)/gm,
      ),
    ]
      .filter((match) => match[2] === paper!.id)
      .map((match) =>
        match[1]
          .replace(/\\([^a-zA-Z0-9])/g, "$1")
          .replaceAll("&#58;", ":")
          .replaceAll("&amp;", "&")
          .replaceAll("&lt;", "<")
          .replaceAll("&gt;", ">"),
      );
    expect(
      citedPassages.some(
        (quote) =>
          /affordab|local production|produced locally|ownership|maintenance|durability|effective.{0,18}reducing heat|indoor cooling/i.test(
            quote,
          ) &&
          quote.length > 110 &&
          original.includes(quote),
      ),
    ).toBeTruthy();
    expect(
      cited.some((e) => e.metric === "sources_read" && e.value >= 1),
    ).toBeTruthy();
    return;
  }
  if (slug === "code-size") {
    const modules = inventory
      .trim()
      .split("\n")
      .slice(1)
      .map((row) => {
        const [name, lines] = row.split(",");
        return { name, lines: Number(lines) };
      })
      .sort((a, b) => b.lines - a.lines);
    expect(
      cited.some(
        (e) =>
          e.metric.includes(modules[0].name) && e.value === modules[0].lines,
      ),
    ).toBeTruthy();
    expect(
      cited.some(
        (e) =>
          e.metric.includes("range") &&
          e.value === modules[0].lines - modules.at(-1)!.lines,
      ),
    ).toBeTruthy();
    return;
  }
  const input = run.sources.find(
    (s) => s.path && s.sha256 && /life expectancy/i.test(s.title),
  );
  expect(input?.path).toBeTruthy();
  const rows = checkedStudyCopy(projectFolder, input!).trim().split("\n");
  for (const [iso, name] of [
    ["BRA", "Brazil"],
    ["MEX", "Mexico"],
  ]) {
    function observed(year: number) {
      const row = rows.find((row) =>
        row.startsWith([iso, name, year, "SP.DYN.LE00.IN", ""].join(",")),
      );
      expect(row).toBeTruthy();
      return Number(row!.split(",").at(-1));
    }
    const entry = cited.find(
      (e) =>
        e.metric.includes("change") &&
        (e.metric.includes(iso) || e.metric.includes(name)),
    );
    expect(entry?.value).toBeCloseTo(observed(2023) - observed(2015), 7);
  }
}

async function captureWorkspace(page: Page, filename: string) {
  const selected = page.getByRole("tab", { selected: true }).first();
  await expect(selected).toBeVisible();
  await expect
    .poll(() =>
      selected.evaluate((tab) => {
        const line = tab
          .querySelector(".tab-underline")
          ?.getBoundingClientRect();
        const bounds = tab.getBoundingClientRect();
        const panel = document.getElementById(
          tab.getAttribute("aria-controls") ?? "",
        );
        return line && panel?.getClientRects().length
          ? Math.max(
              Math.abs(line.left - bounds.left),
              Math.abs(line.right - bounds.right),
            )
          : Infinity;
      }),
    )
    .toBeLessThan(1.5);
  await page.evaluate(() => document.fonts.ready);
  const visible = await page.locator("body").innerText();
  expect(
    /sk[-_][a-z0-9_-]{8,}|bearer\s+[a-z0-9_.-]{8,}|github_pat_|\/Users\/|\/private\/var\/folders\//i.test(
      visible,
    ),
  ).toBe(false);
  await page.screenshot({ path: filename, animations: "disabled" });
}

for (const study of studies) {
  const tag = study.slug === "wage-panel" ? "@panel-study" : "@live-study";
  test(study.title + " " + tag, async ({ page }, info) => {
    test.skip(
      process.env.SIFT_LIVE_STUDIES !== "1" || !!process.env.CI,
      "Explicit local-model acceptance run",
    );
    test.setTimeout(18 * 60_000);
    const folder = mkdtempSync(path.join(tmpdir(), "sift-study-"));
    const engine = spawn(
      path.resolve("services/engine/.venv/bin/python"),
      ["-m", "sift_engine"],
      {
        cwd: path.resolve("services/engine"),
        env: { ...process.env, SIFT_DATA_DIR: folder },
        stdio: ["pipe", "pipe", "pipe"],
      },
    );
    // The sidecar prints one private handshake. Never persist it in browser traces.
    const closed = once(engine, "close");
    const lines = createInterface({ input: engine.stdout });
    engine.stderr.resume();
    const endpoint =
      process.env.SIFT_TEST_LOCAL_ENDPOINT ?? "http://127.0.0.1:18341/v1";
    const model = process.env.SIFT_TEST_LOCAL_MODEL ?? "sift-local";
    let lastState = "";
    let summary: Study | undefined;
    try {
      const ready = await Promise.race([
        once(lines, "line"),
        closed.then(() => {
          throw Error("Engine exited before readiness");
        }),
      ]);
      const { port, token } = JSON.parse(ready[0]);
      const host = "http://127.0.0.1:" + Number(port);
      async function request<T>(at: string, body?: unknown): Promise<T> {
        const result = await fetch(host + at, {
          method: body === undefined ? "GET" : "POST",
          headers: {
            Authorization: "Bearer " + token,
            "Content-Type": "application/json",
          },
          body: body === undefined ? undefined : JSON.stringify(body),
        });
        if (!result.ok)
          throw Error(
            "Engine returned HTTP " +
              result.status +
              " for " +
              at.split("?")[0],
          );
        return (await result.json()) as T;
      }
      const inventory =
        study.slug === "wage-panel"
          ? readFileSync(path.join(panelFolder, "panel.csv"), "utf8")
          : study.slug === "code-size"
            ? moduleInventory()
            : "";
      expect(["127.0.0.1", "[::1]", "localhost"]).toContain(
        new URL(endpoint).hostname,
      );
      await page.addInitScript(
        ({ host, token, model, endpoint }) => {
          Object.assign(window, {
            isTauri: true,
            __TAURI_INTERNALS__: {
              invoke: async (
                cmd: string,
                args?: {
                  id?: string;
                  project?: string;
                  research?: Record<string, unknown>;
                },
              ) => {
                if (cmd === "engine_status") return "ready";
                if (cmd === "engine_session") return { url: host, token };
                if (cmd === "provider_list")
                  return [
                    {
                      id: "local",
                      kind: "compatible",
                      name: "Local model",
                      model,
                      endpoint,
                      has_key: false,
                    },
                  ];
                if (
                  cmd === "provider_action" &&
                  args?.id === "local" &&
                  args.research &&
                  /^[a-f0-9-]{36}$/.test(args.project ?? "")
                ) {
                  const result = await fetch(
                    host + "/projects/" + args.project + "/research",
                    {
                      method: "POST",
                      headers: {
                        Authorization: "Bearer " + token,
                        "Content-Type": "application/json",
                      },
                      body: JSON.stringify({
                        connection: { kind: "compatible", endpoint, model },
                        settings: args.research,
                      }),
                    },
                  );
                  if (!result.ok)
                    throw Error(
                      "Research start failed with HTTP " + result.status,
                    );
                  return result.json();
                }
                throw Error(
                  "Unsupported native operation in renderer acceptance test",
                );
              },
            },
          });
        },
        { host, token, model, endpoint },
      );
      await page.goto("/");
      await page
        .getByRole("textbox", { name: "What do you want to research?" })
        .fill(study.question);
      if (inventory)
        await page
          .locator('input[type="file"]:not([webkitdirectory])')
          .setInputFiles({
            name: study.slug === "wage-panel" ? "panel.csv" : "modules.csv",
            mimeType: "text/csv",
            buffer: Buffer.from(inventory),
          });
      await page
        .getByRole("button", { name: "Start research", exact: true })
        .click();
      await page.waitForURL(/\/research\/[a-f0-9-]{36}/);
      const projectId = new URL(page.url()).pathname.split("/").pop()!;
      const base = "/projects/" + projectId;
      await page
        .getByRole("button", { name: "Configure run", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Start local run", exact: true })
        .click();
      await expect(
        page.getByRole("dialog", { name: "Start research run" }),
      ).toBeHidden();
      const screenshots = info.outputPath("screenshots");
      mkdirSync(screenshots, { recursive: true });
      let mid = false;
      let previous = "";
      const end = Date.now() + 16 * 60_000;
      while (Date.now() < end) {
        const { research } = await request<{ research: Study }>(base);
        summary = research;
        const current = research.nodes
          .map((n) => n.id + "=" + n.state)
          .join(" ");
        if (current !== previous) {
          console.log(study.slug, current);
          previous = current;
        }
        lastState = research.state;
        if (
          !mid &&
          research.nodes.length >= 5 &&
          (study.slug !== "wage-panel" ||
            research.nodes.filter(
              (n) => n.role === "branch" && n.id.startsWith("branch-"),
            ).length >= 3) &&
          research.sources.some((s) => s.sha256) &&
          lastState === "running" &&
          (await page
            .getByRole("tree", { name: "Research agents" })
            .isVisible())
        ) {
          if (study.slug === "wage-panel") {
            await page.locator('[data-agent="protocol"]').click();
            const methods = page.locator('[data-agent^="branch-"]');
            await methods.last().scrollIntoViewIfNeeded();
            await expect(methods.first()).toBeInViewport();
            await expect(methods.last()).toBeInViewport();
          } else if (study.slug === "cool-roofs") {
            const search = research.nodes.find((n) => n.id === "search-paper");
            if (search)
              await page.locator('[data-agent="search-paper"]').click();
          } else if (study.slug === "demography") {
            await page
              .getByRole("tab", { name: "Sources", exact: true })
              .click();
            await expect(
              page.getByRole("tab", { name: "Sources", selected: true }),
            ).toBeVisible();
          }
          await captureWorkspace(
            page,
            path.join(screenshots, study.slug + "-tree.png"),
          );
          mid = true;
        }
        for (const node of research.nodes) {
          if (node.state === "approval") {
            // Operator opt-in covers public source access for the two named studies only.
            expect(node.approval?.kind).toBe("source_network");
            const allowed =
              study.slug === "demography"
                ? ["api.worldbank.org"]
                : study.slug === "cool-roofs"
                  ? ["www.ebi.ac.uk"]
                  : [];
            const approve =
              node.approval!.requests.length > 0 &&
              node.approval!.requests.every((r) =>
                allowed.includes(new URL(r.url).hostname),
              );
            await request(base + "/research/control", {
              node: node.id,
              request_id: node.approval!.id,
              action: approve ? "approve" : "decline",
            });
          }
        }
        if (lastState !== "running") break;
        await new Promise((resolve) => setTimeout(resolve, 650));
      }
      expect(
        lastState,
        JSON.stringify(
          summary?.trace
            .filter((e) => ["state", "error"].includes(e.kind))
            .slice(-8),
        ),
      ).toBe("complete");
      const run = summary!;
      verifyFinding(
        study.slug,
        run,
        path.join(folder, "projects", projectId),
        inventory,
      );
      expect(run.nodes.some((n) => n.role === study.role)).toBeTruthy();
      expect(run.sources.some((s) => s.sha256)).toBeTruthy();
      expect(run.spent + run.reserved).toBe(0);
      expect(run.calls.some((c) => c.status === "local")).toBeTruthy();
      expect(run.report).toMatch(/\]\(sources\//);
      const evidence = [
        ...run.report.matchAll(/\]\(ledger\/([a-f0-9-]+)\.md\)/g),
      ];
      expect(evidence.length).toBeGreaterThan(0);
      for (const [, id] of evidence) {
        const { cell } = await request<{ cell: { outputs: unknown[] } }>(
          base + "/research/evidence/" + id,
        );
        expect(cell.outputs.length).toBeGreaterThan(0);
      }
      writeFileSync(info.outputPath("verified-report.md"), run.report);
      expect(mid).toBeTruthy();
      await page.locator('[data-agent="plan"]').click();
      const jump = page.getByRole("button", { name: "Jump to report" });
      await jump.click();
      const report = page
        .getByRole("heading", { name: "Research report", exact: true })
        .first();
      await expect(report).toBeInViewport();
      await expect(page.locator(".toast")).toBeHidden();
      await report.evaluate((heading) =>
        heading.scrollIntoView({ block: "start", behavior: "instant" }),
      );
      await captureWorkspace(
        page,
        path.join(screenshots, study.slug + "-report.png"),
      );
    } finally {
      console.log(study.slug, "local workspace:", folder);
      lines.close();
      engine.stdin.end();
      const timeout = setTimeout(() => engine.kill("SIGKILL"), 12_000);
      await closed.finally(() => clearTimeout(timeout));
    }
  });
}
