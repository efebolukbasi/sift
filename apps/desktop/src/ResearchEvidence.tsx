import { lazy, Suspense, useEffect, useState } from "react";
import { ArrowUpRight, BookOpen, Layers, FileText } from "lucide-react";
import { api, message } from "./native";
import { Button, Dialog, Panel } from "./ui";
import {
  displayName,
  terminal,
  type Evidence,
  type Research,
  type ResearchSource,
} from "./researchTypes";
import { WindowedRows } from "./WindowedRows";
const Code = lazy(() => import("./Code"));
type Notebook = {
  cells: {
    id?: string;
    cell_type: string;
    source: string | string[];
    outputs?: {
      output_type: string;
      text?: string | string[];
      evalue?: string;
      ename?: string;
      data?: Record<string, unknown>;
    }[];
  }[];
};
const sourceText = (v: unknown) =>
  Array.isArray(v)
    ? v.join("")
    : typeof v === "string"
      ? v
      : (JSON.stringify(v, null, 2) ?? "");
export function NodeNotebook({
  base,
  node,
  entry,
  close,
  afterClose,
  inline = false,
  refresh = 0,
}: {
  base: string;
  node: string;
  entry?: string;
  afterClose?: () => void;
  inline?: boolean;
  refresh?: number;
  close: () => void;
}) {
  const [notebook, setNotebook] = useState<Notebook | null>(null),
    [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    if (!inline) setNotebook(null);
    setError("");
    const request = entry
      ? api<{ cell: Notebook["cells"][number] }>(
          base + "/evidence/" + encodeURIComponent(entry),
        ).then((r) => ({ cells: [r.cell] }))
      : api<Notebook>(base + "/notebook/" + encodeURIComponent(node));
    void request
      .then((v) => {
        if (alive) setNotebook(v);
      })
      .catch((e) => {
        if (alive) setError(message(e));
      });
    return () => {
      alive = false;
    };
  }, [base, node, entry, refresh, inline]);
  const shown = notebook?.cells ?? [];
  function renderCell(c: Notebook["cells"][number], i: number) {
    const note = sourceText(c.source);
    const tool = /^\*\*([^*]+)\*\*\s*\n\s*(?:\{|\[)/.exec(note);
    return (
      <article className="source-cell" key={c.id ?? i}>
        <header>
          <BookOpen />
          <strong>{c.cell_type === "code" ? "Code cell" : "Note"}</strong>
          <code>{c.id}</code>
        </header>
        {c.cell_type === "code" ? (
          <Suspense fallback={<pre>{sourceText(c.source)}</pre>}>
            <Code label={"Source for " + c.id} source={sourceText(c.source)} />
          </Suspense>
        ) : tool && inline ? (
          <details className="recorded-tool">
            <summary>{tool[1]}</summary>
            <pre>{note.slice(tool[0].indexOf("**", 2) + 2).trim()}</pre>
          </details>
        ) : (
          <p>{note}</p>
        )}
        {!!c.outputs?.length && (
          <details className="inline-output" open>
            <summary>Kernel output</summary>
            {c.outputs.map((out, j) => {
              const mime = ["image/png", "image/jpeg"].find(
                (type) => typeof out.data?.[type] === "string",
              );
              if (mime)
                return (
                  <img
                    key={j}
                    className="kernel-chart"
                    alt={"Captured chart from cell " + (c.id ?? i + 1)}
                    src={"data:" + mime + ";base64," + out.data![mime]}
                  />
                );
              return (
                <pre className="kernel-output" key={j}>
                  {out.output_type === "error"
                    ? [out.ename, out.evalue].filter(Boolean).join(" — ")
                    : sourceText(
                        out.text ??
                          out.data?.["text/plain"] ??
                          out.data?.["application/json"] ??
                          "",
                      )}
                </pre>
              );
            })}
          </details>
        )}
      </article>
    );
  }
  const body = (
    <>
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      {!notebook && !error && <p role="status">Loading notebook…</p>}
      {notebook && !shown.length && (
        <p>
          {entry
            ? "The producing cell could not be found."
            : "This notebook has no cells yet."}
        </p>
      )}
      {shown.length > 40 ? (
        <WindowedRows
          items={shown}
          itemKey={(c, i) => c.id ?? String(i)}
          className="notebook-source-rows"
          label="Notebook cells"
          estimate={280}
          render={renderCell}
        />
      ) : (
        shown.map(renderCell)
      )}
    </>
  );
  if (inline)
    return (
      <section className="inline-notebook" aria-label="Agent notebook">
        {body}
      </section>
    );
  return (
    <Dialog
      open
      onOpenChange={(v) => !v && close()}
      title={entry ? "Producing cell" : "Agent notebook"}
      afterClose={afterClose}
      className="research-dialog notebook-dialog"
    >
      {body}
    </Dialog>
  );
}
export function EvidenceDetail({
  evidence,
  close,
  openSource,
}: {
  evidence: Evidence;
  close: () => void;
  openSource: () => void;
}) {
  const rows = [
    ["Value", evidence.value ?? "Undefined"],
    ["Phase", evidence.phase],
    ["Notebook", evidence.notebook],
    ["Cell", evidence.cell],
    ["Run", evidence.run],
    ...(evidence.at ? [["Captured", evidence.at]] : []),
    ["Code hash", evidence.code_hash],
    ["Data hash", evidence.data_hash],
    ["Seed", evidence.seed],
    ["Ledger ID", evidence.id],
  ];
  return (
    <Dialog
      open
      onOpenChange={(v) => !v && close()}
      title={displayName(evidence.metric)}
      className="research-dialog"
    >
      <dl className="evidence-provenance">
        {rows.map(([key, v]) => (
          <div key={key}>
            <dt>{key}</dt>
            <dd>{String(v ?? "—")}</dd>
          </div>
        ))}
      </dl>
      <Button onClick={openSource}>
        <BookOpen />
        Open producing cell
      </Button>
    </Dialog>
  );
}
export function Ledger({
  run,
  select,
  graph,
}: {
  graph: () => void;
  run: Research | null;
  select: (e: Evidence) => void;
}) {
  const [phase, setPhase] = useState("all"),
    [branch, setBranch] = useState("all");
  const entries = run?.ledger ?? [],
    nodes = run?.nodes ?? [],
    labels = new Map(nodes.map((n) => [n.id, n.label]));
  const filtered = entries.filter(
    (e) =>
      (phase === "all" || e.phase === phase) &&
      (branch === "all" || e.node === branch),
  );
  return (
    <div className="research-section">
      <header className="research-section-head">
        <h2>Results ledger</h2>
        {entries.length > 0 && (
          <small>
            {entries.length} {entries.length === 1 ? "entry" : "entries"}
          </small>
        )}
      </header>
      {!entries.length ? (
        <Panel className="research-blank">
          <Layers />
          <h3>
            {!run
              ? "No research run yet"
              : terminal(run.state) || run.state === "budget_limited"
                ? "No metrics captured"
                : "Awaiting kernel results"}
          </h3>
          <p>
            {!run
              ? "Start a run to capture the first metrics."
              : terminal(run.state) || run.state === "budget_limited"
                ? "Open the graph to inspect how the run ended."
                : "Captured metrics appear with their notebook, cell, run, and data hashes."}
          </p>
          <Button onClick={graph}>Open graph</Button>
        </Panel>
      ) : (
        <>
          <div className="evidence-filters">
            <label>
              Phase
              <select
                className="input"
                value={phase}
                onChange={(e) => setPhase(e.target.value)}
              >
                <option value="all">All phases</option>
                {[...new Set(entries.map((e) => e.phase))].map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
            </label>
            <label>
              Source
              <select
                className="input"
                value={branch}
                onChange={(e) => setBranch(e.target.value)}
              >
                <option value="all">All agents</option>
                {[...new Set(entries.map((e) => e.node))].map((n) => (
                  <option key={n} value={n}>
                    {labels.get(n) ?? n}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="research-table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Metric</th>
                  <th>Phase</th>
                  <th>Source</th>
                  <th>Value</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((e) => (
                  <tr key={e.id}>
                    <td>
                      <button className="ledger-link" onClick={() => select(e)}>
                        {displayName(e.metric)}
                        <ArrowUpRight />
                      </button>
                    </td>
                    <td>{displayName(e.phase)}</td>
                    <td>{labels.get(e.node) ?? e.node}</td>
                    <td className="research-number">
                      {e.value === null
                        ? "Undefined"
                        : Number(e.value).toLocaleString("en-US", {
                            maximumSignificantDigits: 7,
                          })}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!filtered.length && <p>No entries match these filters.</p>}
          </div>
        </>
      )}
    </div>
  );
}

function reportText(value: string) {
  const named: Record<string, string> = {
    amp: "&",
    lt: "<",
    gt: ">",
    quot: '"',
    apos: "'",
    nbsp: " ",
  };
  return value
    .replace(
      /&(#x[0-9a-f]+|#\d+|amp|lt|gt|quot|apos|nbsp);/gi,
      (whole, code: string) => {
        if (!code.startsWith("#")) return named[code.toLowerCase()] ?? whole;
        const hex = code[1].toLowerCase() === "x";
        const n = Number.parseInt(code.slice(hex ? 2 : 1), hex ? 16 : 10);
        return n > 0 && n <= 0x10ffff && !(n >= 0xd800 && n <= 0xdfff)
          ? String.fromCodePoint(n)
          : whole;
      },
    )
    .replace(/\\([\\`*_{}[\]()#+.!>—|~-])/g, "$1");
}

export function Report({
  run,
  select,
  graph,
  source,
  openTask,
}: {
  openTask?: (id: string) => void;
  graph: () => void;
  source?: (s: ResearchSource) => void;
  run: Research | null;
  select: (e: Evidence) => void;
}) {
  const byId = new Map(run?.ledger.map((e) => [e.id, e]));
  const report = run?.report;
  const conclusion = report && run?.conclusion;
  const receipts = conclusion
    ? [...new Set(conclusion.evidence)].flatMap((id) => {
        const entry = byId.get(id);
        return entry ? [entry] : [];
      })
    : [];
  const body = conclusion
    ? report.replace(
        /^## Evidence verdict[ \t]*\r?\n[\s\S]*?(?=^#{1,2} |(?![\s\S]))/m,
        "",
      )
    : report;
  function cites(line: string) {
    return line
      .split(
        /(\[[^\]]+\]\((?:(?:ledger|sources)\/[^)]+\.md|tasks\/[\w.-]+\/notebook\.ipynb)\))/g,
      )
      .map((part, i) => {
        const taskRef =
          /^\[([^\]]+)\]\(tasks\/([\w.-]+)\/notebook\.ipynb\)$/.exec(part);
        if (taskRef && openTask && run?.nodes.some((n) => n.id === taskRef[2]))
          return (
            <button
              key={i}
              className="report-citation source-citation"
              onClick={() => openTask(taskRef[2])}
            >
              {reportText(taskRef[1])}
              <ArrowUpRight />
            </button>
          );
        const ref = /^\[([^\]]+)\]\(sources\/([\w.-]+)\.md\)$/.exec(part);
        const found = ref && run?.sources?.find((s) => s.id === ref[2]);
        if (ref && found && source)
          return (
            <button
              key={i}
              className="report-citation source-citation"
              aria-label={"Inspect source " + found.title}
              onClick={() => source(found)}
            >
              {reportText(ref[1])}
              <ArrowUpRight />
            </button>
          );
        const match = /^\[([^\]]+)\]\(ledger\/([\w-]+)\.md\)$/.exec(part);
        const e = match && byId.get(match[2]);
        return e && match ? (
          <button
            key={i}
            className="report-citation"
            aria-label={
              "Inspect " + displayName(e.metric) + " " + reportText(match[1])
            }
            onClick={() => select(e)}
          >
            {reportText(match[1])}
            <ArrowUpRight />
          </button>
        ) : (
          reportText(part)
        );
      });
  }
  return (
    <div className="research-section">
      <header className="research-section-head">
        <h2>Research report</h2>
      </header>
      {conclusion && (
        <section aria-label="Evidence verdict" className="evidence-verdict">
          <p className="verdict-label">Evidence verdict</p>
          <h3>{conclusion.verdict}</h3>
          <p>{conclusion.reason}</p>
          {receipts.length > 0 && (
            <div className="verdict-evidence">
              <h4>Supporting evidence</h4>
              <ul>
                {receipts.map((entry) => (
                  <li key={entry.id}>
                    <button
                      type="button"
                      className="report-citation"
                      onClick={() => select(entry)}
                    >
                      {displayName(entry.metric)} ·{" "}
                      {run?.nodes.find((n) => n.id === entry.node)?.label ??
                        entry.node}
                      <ArrowUpRight aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}
      {!report ? (
        <Panel className="research-blank">
          <FileText />
          <h3>
            {!run
              ? "No research run yet"
              : terminal(run.state) || run.state === "budget_limited"
                ? "No report generated"
                : "Awaiting synthesis"}
          </h3>
          <p>
            {!run
              ? "Start a run to produce a research report."
              : terminal(run.state) || run.state === "budget_limited"
                ? "Inspect the graph and ledger for the work completed."
                : "The synthesizer cites captured results after review and replication."}
          </p>
          <Button onClick={graph}>Open graph</Button>
        </Panel>
      ) : (
        <article className="report-body">
          {body!
            .split(/\r?\n/)
            .filter((l) => l.trim())
            .map((line, i) => {
              const heading = /^(#{1,6})\s+(.+)$/.exec(line);
              if (
                heading &&
                heading[1] === "#" &&
                /^(?:research )?(?:report|findings)$/i.test(heading[2].trim())
              )
                return null;
              if (heading) {
                const Heading =
                  heading[1].length === 1
                    ? "h3"
                    : heading[1].length === 2
                      ? "h4"
                      : "h5";
                return <Heading key={i}>{cites(heading[2])}</Heading>;
              }
              if (/^\s*>/.test(line))
                return (
                  <blockquote key={i}>
                    {cites(line.replace(/^\s*>\s?/, ""))}
                  </blockquote>
                );
              if (/^[-*]\s+/.test(line))
                return (
                  <p className="report-list-line" key={i}>
                    {cites(line.replace(/^[-*]\s+/, ""))}
                  </p>
                );
              return <p key={i}>{cites(line)}</p>;
            })}
        </article>
      )}
    </div>
  );
}
