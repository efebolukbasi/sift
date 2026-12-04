import { lazy, Suspense, useEffect, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import {
  ArrowDownToLine,
  ArrowUpRight,
  BookOpen,
  Braces,
  Cable,
  Check,
  ChevronDown,
  ChevronRight,
  Code2,
  FileCode2,
  Fingerprint,
  GitBranch,
  Link2,
  NotebookText,
  Pause,
  Play,
  Square,
  Terminal,
} from "lucide-react";
import {
  branches,
  codeOf,
  downloadNotebook,
  metric,
  question,
  sampleSource,
  type Branch,
  type Cell,
} from "./data";
import {
  Badge,
  Button,
  Card,
  Dialog,
  Heading,
  IconButton,
  Panel,
  StatusDot,
  Tabs,
  spring,
} from "./ui";
import { WindowedRows } from "./WindowedRows";
import { Chart, Legend, type Trace } from "./chart";
const Code = lazy(() => import("./Code"));
const traceStyles = ["bright", "soft", "dashed"] as const;
const cellTitle = (c: Cell) =>
  c.id === "reconstruct"
    ? "Reconstruct the signal"
    : c.id === "measure"
      ? "Measure the error"
      : c.id;
export type Replay = { mode: "idle" | "playing" | "paused"; count: number };
export const initialReplay: Replay = { mode: "idle", count: 5 };
export function Activity({
  replay,
  control,
  branch,
}: {
  replay: Replay;
  control: (v: "toggle" | "stop") => void;
  branch: Branch;
}) {
  const reduced = useReducedMotion();
  const events = [
    {
      icon: BookOpen,
      title: "Notebook opened",
      text: "Loaded the saved notebook.",
    },
    { icon: Code2, title: "Source loaded", text: cellTitle(branch.cells[0]) },
    ...branch.cells.map((c) => ({
      icon: Terminal,
      title: "Cell executed",
      text: `Kernel completed cell [${c.execution_count}].`,
    })),
    {
      icon: Check,
      title: "Output captured",
      text: "Signal trace and error metrics.",
    },
  ];
  return (
    <>
      <section className="activity-head">
        <h2>Activity</h2>
        <p>Example replay</p>
        <div className="actions">
          <Button onClick={() => control("toggle")}>
            {replay.mode === "playing" ? <Pause /> : <Play />}
            {replay.mode === "playing"
              ? "Pause"
              : replay.mode === "paused"
                ? "Resume"
                : "Replay"}
          </Button>
          <Button
            disabled={replay.mode === "idle"}
            onClick={() => control("stop")}
          >
            <Square />
            Stop
          </Button>
        </div>
      </section>
      <WindowedRows
        className="events"
        label="Recorded activity"
        estimate={82}
        items={replay.mode === "idle" ? events : events.slice(0, replay.count)}
        itemKey={(_, i) => branch.id + i}
        render={(ev, i) => (
          <motion.div
            className="event-row"
            key={branch.id + i}
            initial={{ opacity: 0, y: reduced ? 0 : 5 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.16 }}
          >
            <span className="event-icon">
              <ev.icon />
            </span>
            <div>
              <strong>{ev.title}</strong>
              <p>{ev.text}</p>
            </div>
          </motion.div>
        )}
      />
      <footer className="steering">
        <label htmlFor="steer">Steering</label>
        <input
          id="steer"
          className="input"
          disabled
          placeholder="Available with a live agent"
        />
      </footer>
    </>
  );
}
export function Provenance({
  branch,
  onClose,
}: {
  branch: Branch;
  onClose: () => void;
}) {
  const [hash, setHash] = useState("");
  const c = branch.measurement;
  useEffect(() => {
    let active = true;
    crypto.subtle
      .digest("SHA-256", new TextEncoder().encode(codeOf(c)))
      .then((buffer) => {
        if (active)
          setHash(
            Array.from(new Uint8Array(buffer), (b) =>
              b.toString(16).padStart(2, "0"),
            ).join(""),
          );
      })
      .catch(() => {
        if (active) setHash("Unavailable in this browser");
      });
    return () => {
      active = false;
    };
  }, [c]);
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()} title="Output source">
      <div className="source-values">
        <dl>
          {[
            ["Notebook", branch.file],
            ["Cell", c.id + "  [" + c.execution_count + "]"],
            ["Output", branch.output.output_type],
            ["Completed", c.metadata.execution?.finished ?? "Unavailable"],
            ["Code SHA-256", hash || "Computing…"],
          ].map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        <p>
          Open the notebook with its helper file in the same folder to rerun
          this example.
        </p>
        <div className="actions">
          <Button variant="primary" onClick={() => downloadNotebook(branch)}>
            <ArrowDownToLine />
            Notebook
          </Button>
          <a
            className="button secondary"
            href={sampleSource}
            download="signal_lab.py"
          >
            Helper file
          </a>
        </div>
      </div>
    </Dialog>
  );
}
function CellView({ cell, active }: { cell: Cell; active: boolean }) {
  const [open, setOpen] = useState(true);
  return (
    <Card className={"cell" + (active ? " is-running" : "")}>
      <button
        type="button"
        className="cell-head"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <Code2 />
        <strong>{cellTitle(cell)}</strong>
        <span className="cell-no">[{cell.execution_count}]</span>
        {open ? <ChevronDown /> : <ChevronRight />}
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            className="fold"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.16 }}
          >
            <Suspense
              fallback={<pre className="code-fallback">{codeOf(cell)}</pre>}
            >
              <Code source={codeOf(cell)} label={cellTitle(cell) + " source"} />
            </Suspense>
          </motion.div>
        )}
      </AnimatePresence>
    </Card>
  );
}
function Output({
  branch,
  onSource,
  expanded,
  toggle,
}: {
  branch: Branch;
  onSource: () => void;
  expanded: boolean;
  toggle: () => void;
}) {
  const series: Trace[] = [
    { name: "Observed", style: "soft", values: branch.data.observed },
    { name: "Estimate", style: "bright", values: branch.data.estimate },
  ];
  return (
    <Panel className="capture">
      <div className="capture-head">
        <h2>
          <button
            className="output-toggle"
            type="button"
            onClick={toggle}
            aria-expanded={expanded}
          >
            {expanded ? <ChevronDown /> : <ChevronRight />}
            Signal reconstruction
          </button>
        </h2>
        <Legend series={series} />
      </div>
      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div
            className="fold chart-space"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.18 }}
          >
            <Chart
              series={series}
              label="Observed signal and reconstructed estimate"
            />
          </motion.div>
        )}
      </AnimatePresence>
      <footer className="capture-foot">
        <div>
          Mean absolute error <b>{metric(branch.data.mae)}</b>
        </div>
        <button onClick={onSource}>
          <Link2 />
          Cell [{branch.measurement.execution_count}] ·{" "}
          {branch.output.output_type}
          <ArrowUpRight />
        </button>
      </footer>
    </Panel>
  );
}
export function Notebook({
  branch,
  onSource,
  replay,
  tab,
  setTab,
  expanded,
  toggle,
}: {
  branch: Branch;
  onSource: () => void;
  replay: Replay;
  tab: string;
  setTab: (s: string) => void;
  expanded: boolean;
  toggle: () => void;
}) {
  const reduced = useReducedMotion();
  const out = (
    <Output
      branch={branch}
      onSource={onSource}
      expanded={expanded}
      toggle={toggle}
    />
  );
  return (
    <section className="page notebook">
      <motion.div
        layoutId={reduced ? undefined : "branch-title-" + branch.id}
        transition={spring}
      >
        <Heading title={branch.title} description={branch.description} />
      </motion.div>
      <div className="details">
        <Badge>
          <StatusDot
            status={replay.mode === "playing" ? "running" : "success"}
          />
          {replay.mode === "playing" ? "Replaying" : "Captured run"}
        </Badge>
        <span>
          <FileCode2 />
          {branch.file}
        </span>
      </div>
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          {
            id: "notebook",
            name: "Notebook",
            content: (
              <div className="cell-stack">
                <WindowedRows
                  className="notebook-cells"
                  label="Notebook cells"
                  estimate={140}
                  items={branch.cells}
                  itemKey={(c) => c.id}
                  render={(c, i) => (
                    <CellView
                      key={branch.id + c.id}
                      cell={c}
                      active={
                        replay.mode === "playing" && replay.count === i + 2
                      }
                    />
                  )}
                />
                {out}
              </div>
            ),
          },
          {
            id: "outputs",
            name: "Outputs",
            content: <div className="cell-stack">{out}</div>,
          },
        ]}
      />
    </section>
  );
}
export function Overview({ open }: { open: (b: Branch) => void }) {
  const reduced = useReducedMotion();
  return (
    <section className="page">
      <Heading title="Branch overview" description={question} />
      <div className="project-detail">
        <GitBranch />
        Signal recovery <span aria-hidden="true">/</span> {branches.length}{" "}
        branches
      </div>
      <div className="branch-grid">
        {branches.map((b) => (
          <motion.button
            layout={!reduced}
            key={b.id}
            className="branch-card card"
            onClick={() => open(b)}
          >
            <div className="row spread">
              <GitBranch />
              <span className="state-label">
                <StatusDot />
                Captured
              </span>
            </div>
            <motion.h2
              layoutId={reduced ? undefined : "branch-title-" + b.id}
              transition={spring}
            >
              {b.title}
            </motion.h2>
            <p>{b.description}</p>
            <div className="spark-label">Estimate</div>
            <Chart
              compact
              label={b.title + " estimate"}
              series={[
                { name: "Estimate", style: "bright", values: b.data.estimate },
              ]}
            />
            <div className="branch-foot">
              <div>
                <small>Mean absolute error</small>
                <b>{metric(b.data.mae)}</b>
              </div>
              <span>
                {b.cells.length} cells <ArrowUpRight />
              </span>
            </div>
          </motion.button>
        ))}
      </div>
    </section>
  );
}
export function Compare({ onSource }: { onSource: (b: Branch) => void }) {
  const series = branches.map((b, i) => ({
    name: b.title,
    values: b.data.estimate,
    style: traceStyles[i],
  }));
  return (
    <section className="page compare">
      <Heading title="Compare branches" description={question} />
      <Panel className="compare-plot">
        <div className="capture-head">
          <h2>Reconstructed signals</h2>
          <Legend series={series} />
        </div>
        <Chart
          label="Filter estimates for the same observed signal"
          series={series}
        />
      </Panel>
      <h2 className="table-heading">Captured metrics</h2>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              {[
                "Branch",
                "Mean absolute error",
                "Root mean square error",
                "Samples",
              ].map((t) => (
                <th key={t} scope="col">
                  {t}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {branches.map((b) => (
              <tr key={b.id}>
                <th scope="row">
                  <button className="source-name" onClick={() => onSource(b)}>
                    {b.title}
                    <ArrowUpRight />
                  </button>
                </th>
                <td>{metric(b.data.mae)}</td>
                <td>{metric(b.data.rmse)}</td>
                <td>{b.data.samples}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
export function Settings() {
  return (
    <section className="page settings">
      <Heading
        title="Settings"
        description="Manage the model connections available to this workspace."
      />
      <div className="settings-content">
        <h2>Providers</h2>
        <p>
          Provider setup arrives in the next milestone. Credentials will use
          your system keychain.
        </p>
        {[
          ["Compatible endpoint", "Hosted or local model endpoint."],
          ["Anthropic", "Native messages interface."],
          ["Google Gemini", "Native content generation interface."],
        ].map(([a, b]) => (
          <div className="provider" key={a}>
            <Cable />
            <div>
              <h3>{a}</h3>
              <p>{b}</p>
            </div>
            <span>Planned</span>
          </div>
        ))}
      </div>
    </section>
  );
}
export function Gallery() {
  const [open, setOpen] = useState(false),
    [tab, setTab] = useState("a");
  return (
    <section className="page gallery">
      <Heading
        title="Interface library"
        description="Workspace components and interaction states."
      />
      <h2>Actions</h2>
      <div className="sample-row">
        <Button variant="primary" onClick={() => setOpen(true)}>
          Open dialog
        </Button>
        <Button onClick={() => setOpen(true)}>Secondary</Button>
        <Button disabled>Disabled</Button>
        <IconButton label="Inspect component" onClick={() => setOpen(true)}>
          <Fingerprint />
        </IconButton>
      </div>
      <h2>Inputs</h2>
      <div className="sample-row">
        <input
          className="input"
          aria-label="Sample question"
          placeholder="Research question"
        />
        <input
          className="input"
          disabled
          aria-label="Disabled input"
          placeholder="Unavailable"
        />
      </div>
      <h2>Status</h2>
      <div className="sample-row">
        {(["idle", "running", "success", "warning", "error"] as const).map(
          (s) => (
            <Badge key={s}>
              <StatusDot status={s} />
              {s}
            </Badge>
          ),
        )}
      </div>
      <h2>Surfaces</h2>
      <div className="sample-row">
        <Panel className="swatch-card">
          <NotebookText />
          Panel
        </Panel>
        <Card className="swatch-card">
          <Braces />
          Card
        </Card>
      </div>
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          {
            id: "a",
            name: "Source",
            content: <CellView cell={branches[0].cells[0]} active={false} />,
          },
          {
            id: "b",
            name: "Loading",
            content: <div className="skeleton" aria-label="Loading cell" />,
          },
        ]}
      />
      <Dialog open={open} onOpenChange={setOpen} title="Component preview">
        <p>Keyboard focus stays inside this dialog until you close it.</p>
        <Button onClick={() => setOpen(false)}>Done</Button>
      </Dialog>
    </section>
  );
}
