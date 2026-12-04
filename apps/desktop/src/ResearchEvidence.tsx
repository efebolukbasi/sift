import { lazy, Suspense, useEffect, useState } from "react";
import { ArrowUpRight, BookOpen, Layers, FileText } from "lucide-react";
import { api, message } from "./native";
import { Button, Dialog, Panel } from "./ui";
import {
  displayName,
  terminal,
  type Evidence,
  type Research,
} from "./researchTypes";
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
}: {
  base: string;
  node: string;
  entry?: string;
  afterClose?: () => void;
  close: () => void;
}) {
  const [notebook, setNotebook] = useState<Notebook | null>(null),
    [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    setNotebook(null);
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
  }, [base, node, entry]);
  const shown = notebook?.cells ?? [];
  return (
    <Dialog
      open
      onOpenChange={(v) => !v && close()}
      title={entry ? "Producing cell" : "Agent notebook"}
      afterClose={afterClose}
      className="research-dialog notebook-dialog"
    >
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
      {shown.map((c, i) => (
        <article className="source-cell" key={c.id ?? i}>
          <header>
            <BookOpen />
            <strong>{c.cell_type === "code" ? "Code cell" : "Note"}</strong>
            <code>{c.id}</code>
          </header>
          {c.cell_type === "code" ? (
            <Suspense fallback={<pre>{sourceText(c.source)}</pre>}>
              <Code
                label={"Source for " + c.id}
                source={sourceText(c.source)}
              />
            </Suspense>
          ) : (
            <p>{sourceText(c.source)}</p>
          )}
          {c.outputs?.map((out, j) => (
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
          ))}
        </article>
      ))}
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

export function Report({
  run,
  select,
  graph,
}: {
  graph: () => void;
  run: Research | null;
  select: (e: Evidence) => void;
}) {
  const byId = new Map(run?.ledger.map((e) => [e.id, e]));
  const report = run?.report;
  function cites(line: string) {
    return line.split(/(\[[^\]]+\]\(ledger\/[^)]+\.md\))/g).map((part, i) => {
      const match = /^\[([^\]]+)\]\(ledger\/([\w-]+)\.md\)$/.exec(part);
      const e = match && byId.get(match[2]);
      return e && match ? (
        <button
          key={i}
          className="report-citation"
          aria-label={"Inspect " + displayName(e.metric) + " " + match[1]}
          onClick={() => select(e)}
        >
          {match[1]}
          <ArrowUpRight />
        </button>
      ) : (
        part
      );
    });
  }
  return (
    <div className="research-section">
      <header className="research-section-head">
        <h2>Research report</h2>
      </header>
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
          {report
            .split(/\r?\n/)
            .filter((l) => l.trim())
            .map((line, i) => {
              const heading = /^(#{1,6})\s+(.+)$/.exec(line);
              if (heading) {
                const Heading =
                  heading[1].length === 1
                    ? "h3"
                    : heading[1].length === 2
                      ? "h4"
                      : "h5";
                return <Heading key={i}>{cites(heading[2])}</Heading>;
              }
              return <p key={i}>{cites(line.replace(/^[-*]\s+/, "• "))}</p>;
            })}
        </article>
      )}
    </div>
  );
}
