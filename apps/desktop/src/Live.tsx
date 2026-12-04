import { lazy, Suspense, useEffect, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import {
  ArrowDownToLine,
  ArrowUp,
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  Code2,
  CornerDownRight,
  FileText,
  GitBranch,
  Link2,
  ListChecks,
  MessageSquare,
  Pause,
  Pencil,
  Play,
  Plus,
  RotateCcw,
  Square,
  Terminal,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  Dialog,
  Heading,
  IconButton,
  Input,
  Panel,
  StatusDot,
} from "./ui";
import { WindowedRows } from "./WindowedRows";
import { api, message, native, useProvider } from "./native";
import type { Draft } from "./data";
import type { Entry, Experiment, LiveCell, CellOutput } from "./useExperiment";
const Code = lazy(() => import("./Code"));
const busyState = (s?: string) => s === "running" || s === "paused";
const stateName: Record<string, string> = {
  idle: "Ready",
  running: "Running",
  paused: "Paused",
  complete: "Completed",
  failed: "Failed",
  stopped: "Stopped",
  interrupted: "Interrupted",
};
const iconFor: Record<string, typeof BookOpen> = {
  plan: ListChecks,
  write: Code2,
  run: Play,
  output: Terminal,
  read: BookOpen,
  finish: Check,
  error: CircleAlert,
  note: FileText,
  redirect: MessageSquare,
  decision: CornerDownRight,
  kernel: Terminal,
};

function Output({ out }: { out: CellOutput }) {
  if (out.data?.["image/png"])
    return (
      <img
        className="kernel-image"
        alt="Kernel-generated figure"
        src={"data:image/png;base64," + out.data["image/png"]}
      />
    );
  const value =
    out.output_type === "error"
      ? out.ename + ": " + out.evalue
      : (out.text ??
        out.data?.["text/plain"] ??
        JSON.stringify(out.data?.["application/json"]));
  return (
    <pre
      className={
        "kernel-output " + (out.output_type === "error" ? "form-error" : "")
      }
    >
      {String(value ?? "").trimEnd()}
    </pre>
  );
}
function Cell({
  cell,
  index,
  active,
  selected,
  onRun,
  onEdit,
  locked,
}: {
  cell: LiveCell;
  index: number;
  active: boolean;
  selected: boolean;
  onRun: () => void;
  onEdit: () => void;
  locked: boolean;
}) {
  const [fold, setFold] = useState(false);
  return (
    <article
      id={"live-cell-" + cell.id}
      tabIndex={-1}
      aria-label={"Cell " + (index + 1)}
      className={
        "live-cell " +
        (selected ? "linked " : "") +
        (active ? "is-running" : "")
      }
    >
      <Card className="cell">
        <header className="live-cell-head">
          <span>
            <Code2 />
            Cell {index + 1}
          </span>
          <div className="actions">
            <IconButton
              data-command={"Edit cell " + (index + 1)}
              label={"Edit cell " + (index + 1)}
              onClick={onEdit}
              disabled={locked || cell.cell_type !== "code"}
            >
              <Pencil />
            </IconButton>
            <IconButton
              data-command={"Run cell " + (index + 1)}
              label={"Run cell " + (index + 1)}
              onClick={onRun}
              disabled={locked || cell.cell_type !== "code"}
            >
              <Play />
            </IconButton>
          </div>
        </header>
        {cell.cell_type === "code" ? (
          <Suspense fallback={<pre>{cell.source}</pre>}>
            <Code
              source={cell.source}
              label={"Python in cell " + (index + 1)}
            />
          </Suspense>
        ) : (
          <p className="note-text">{cell.source}</p>
        )}
        {(!!cell.outputs?.length || active) && (
          <div className="live-output">
            <button aria-expanded={!fold} onClick={() => setFold(!fold)}>
              {fold ? <ChevronRight /> : <ChevronDown />}Kernel output{" "}
              {cell.execution_count !== null && (
                <code>[{cell.execution_count}]</code>
              )}
            </button>
            {!fold &&
              (cell.outputs?.length ? (
                cell.outputs.map((out, i) => <Output key={i} out={out} />)
              ) : (
                <p>Waiting for kernel output…</p>
              ))}
          </div>
        )}
      </Card>
    </article>
  );
}
export function LiveNotebook({
  research,
  draft,
  lab,
  settings,
  notify,
}: {
  draft: Draft;
  lab: Experiment;
  settings: () => void;
  research: () => void;
  notify: (s: string) => void;
}) {
  const { snapshot: s } = lab,
    [pending, setPending] = useState(false),
    [editing, setEditing] = useState<LiveCell | "new" | null>(null),
    [source, setSource] = useState(""),
    [error, setError] = useState("");
  const base = "/projects/" + draft.id,
    locked =
      pending || !lab.connected || busyState(s?.state) || !!s?.active_cell;
  async function action(fn: () => Promise<unknown>) {
    setPending(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(message(e));
    } finally {
      setPending(false);
    }
  }
  function edit(cell: LiveCell | "new") {
    setEditing(cell);
    setSource(cell === "new" ? "" : cell.source);
  }
  function save() {
    void action(async () => {
      await api(
        base +
          (editing === "new"
            ? "/cells"
            : "/cells/" + (editing as LiveCell).id + "/edit"),
        { source },
      );
      setEditing(null);
    });
  }
  function download() {
    if (!s) return;
    const blob = new Blob(
      [
        JSON.stringify(
          {
            nbformat: 4,
            nbformat_minor: 5,
            metadata: {
              kernelspec: {
                name: "python3",
                language: "python",
                display_name: "Python 3",
              },
            },
            cells: s.cells,
          },
          null,
          2,
        ),
      ],
      { type: "application/x-ipynb+json" },
    );
    const a = document.createElement("a"),
      url = URL.createObjectURL(blob);
    a.href = url;
    a.download = "experiment.ipynb";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    notify("Notebook exported");
  }
  return (
    <section className="page notebook live-notebook">
      <Heading title={draft.name} description={draft.question} />
      <div className="live-meta">
        <button className="text-control" onClick={research}>
          <GitBranch />
          Research graph
        </button>
        <span>
          <GitBranch /> Main branch
        </span>
        <i />
        <span role="status">
          <StatusDot
            status={lab.connected && s?.kernel === "ready" ? "success" : "idle"}
          />{" "}
          {!lab.connected && native
            ? s
              ? "Reconnecting…"
              : "Connecting…"
            : s?.kernel === "ready"
              ? "Kernel ready"
              : "Kernel offline"}
        </span>
      </div>
      <div className="live-toolbar">
        <h2>
          <BookOpen />
          Notebook
        </h2>
        <div className="actions">
          <IconButton
            disabled={locked}
            data-command="Add code cell"
            label="Add code cell"
            onClick={() => edit("new")}
          >
            <Plus />
          </IconButton>
          <IconButton
            disabled={!s?.cells.length}
            data-command="Export notebook"
            label="Export notebook"
            onClick={download}
          >
            <ArrowDownToLine />
          </IconButton>
        </div>
      </div>
      <div className="run-bar">
        {lab.items.length > 0 ? (
          <>
            <select
              className="input model-select"
              aria-label="Experiment provider"
              value={lab.profile}
              onChange={(e) => lab.setProfile(e.target.value)}
              disabled={locked}
            >
              {lab.items.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <Button
              variant="primary"
              data-command="Run experiment"
              disabled={locked || !lab.profile}
              onClick={() => {
                const p = lab.items.find((x) => x.id === lab.profile);
                if (
                  p &&
                  (p.kind === "openai" ||
                    p.endpoint.replace(/\/+$/, "") ===
                      "https://api.openai.com/v1")
                )
                  research();
                else void action(() => useProvider(lab.profile, draft.id));
              }}
            >
              <Play />
              {busyState(s?.state) ? "Run in progress" : "Run experiment"}
            </Button>
          </>
        ) : (
          <>
            <span>
              {native
                ? "Choose a provider for this experiment."
                : "Open this project in the desktop app to run cells."}
            </span>
            {native && (
              <Button onClick={settings}>
                Connect provider <ArrowUpRight />
              </Button>
            )}
          </>
        )}
      </div>
      {(error || lab.error) && (
        <p className="form-error" role="alert">
          {error || lab.error}
        </p>
      )}
      {s?.cells.length ? (
        <WindowedRows
          className="notebook-cells live-cells"
          label="Experiment cells"
          reveal={lab.reveal}
          items={s.cells}
          estimate={200}
          itemKey={(c) => c.id}
          render={(c, i) => (
            <Cell
              cell={c}
              index={i}
              locked={locked}
              active={s.active_cell === c.id}
              selected={lab.selected === c.id}
              onRun={() =>
                action(() => api(base + "/cells/" + c.id + "/run", {}))
              }
              onEdit={() => edit(c)}
            />
          )}
        />
      ) : (
        <Panel className="live-empty">
          <FileText />
          <h3>Your notebook is ready</h3>
          <p>The first cell will appear here when you run the experiment.</p>
        </Panel>
      )}
      {s && (
        <div className="kernel-tools">
          <span>
            <Terminal />
            Python kernel
          </span>
          <Button
            data-command={
              s.kernel === "ready" ? "Restart kernel" : "Start kernel"
            }
            disabled={locked}
            onClick={() =>
              action(() =>
                api(
                  base +
                    "/kernel/" +
                    (s.kernel === "ready" ? "restart" : "start"),
                  {},
                ),
              )
            }
          >
            {s.kernel === "ready" ? <RotateCcw /> : <Play />}
            {s.kernel === "ready" ? "Restart" : "Start"}
          </Button>
          {s.kernel === "ready" && (
            <Button
              disabled={locked}
              data-command="Stop kernel"
              onClick={() => action(() => api(base + "/kernel/stop", {}))}
            >
              <Square />
              Stop kernel
            </Button>
          )}
        </div>
      )}
      <Dialog
        open={!!editing}
        onOpenChange={(o) => !o && setEditing(null)}
        title={editing === "new" ? "Add code cell" : "Edit code cell"}
      >
        <form
          className="project-form"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <label>
            Python source
            <textarea
              className="source-input"
              maxLength={12000}
              value={source}
              onChange={(e) => setSource(e.target.value)}
              required
            />
          </label>
          {error && <p role="alert">{error}</p>}
          <Button
            variant="primary"
            type="submit"
            disabled={pending || !source.trim()}
          >
            Save cell
          </Button>
        </form>
      </Dialog>
    </section>
  );
}
export function LiveActivity({
  lab,
  draft,
  jump,
}: {
  lab: Experiment;
  draft: Draft;
  jump: (cell: string) => void;
}) {
  const { snapshot: s } = lab,
    [msg, setMsg] = useState(""),
    [error, setError] = useState(""),
    [sending, setSending] = useState(false),
    reduced = useReducedMotion();
  const live = busyState(s?.state) && lab.connected,
    state = s?.state ?? "idle",
    entries = s?.events ?? [];
  useEffect(() => {
    setMsg("");
    setError("");
  }, [draft.id]);
  async function control(action: string) {
    setError("");
    setSending(true);
    try {
      await api("/projects/" + draft.id + "/control/" + action, {
        message: msg,
      });
      if (action === "redirect") setMsg("");
    } catch (e) {
      setError(message(e));
    } finally {
      setSending(false);
    }
  }
  function row(e: Entry) {
    const Icon = iconFor[e.kind] ?? GitBranch,
      idx = s?.cells.findIndex((c) => c.id === e.cell) ?? -1;
    return (
      <motion.div
        className={
          "event-row live-event " +
          (e.cell && e.cell === lab.selected ? "linked" : "")
        }
        initial={{ opacity: 0, y: reduced ? 0 : 4 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.16 }}
      >
        <span className="event-icon">
          <Icon />
        </span>
        <div className="event-body">
          <div className="event-line">
            <strong>{e.title}</strong>
            <time dateTime={e.at}>
              {new Date(e.at).toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
              })}
            </time>
          </div>
          {e.detail && <p>{e.detail}</p>}
          {e.cell && idx >= 0 && (
            <button className="cell-link" onClick={() => jump(e.cell!)}>
              <Link2 />
              Cell {idx + 1}
              <ArrowUpRight />
            </button>
          )}
        </div>
      </motion.div>
    );
  }
  return (
    <>
      <header className="activity-head live-agent-head">
        <div className="row spread">
          <h2>Agent activity</h2>
          <span role="status">
            <Badge>
              <StatusDot
                status={
                  state === "running"
                    ? "running"
                    : state === "failed"
                      ? "error"
                      : state === "complete"
                        ? "success"
                        : state === "paused"
                          ? "warning"
                          : "idle"
                }
              />
              {!lab.connected && s
                ? "Disconnected"
                : (stateName[state] ?? state)}
            </Badge>
          </span>
        </div>
        <p className="agent-branch">
          <GitBranch />
          Main branch
        </p>
        <div className="actions">
          <Button
            disabled={!live || sending}
            onClick={() => control(state === "paused" ? "resume" : "pause")}
          >
            {state === "paused" ? <Play /> : <Pause />}
            {state === "paused" ? "Resume" : "Pause"}
          </Button>
          <Button disabled={!live || sending} onClick={() => control("stop")}>
            <Square />
            Stop
          </Button>
        </div>
      </header>
      {entries.length ? (
        <WindowedRows
          className="events"
          items={entries}
          itemKey={(e) => String(e.seq)}
          estimate={80}
          label="Live agent activity"
          render={row}
        />
      ) : (
        <div className="activity-wait">
          <ListChecks />
          <strong>Awaiting the first run</strong>
          <p>Follow the plan, cells, and captured outputs here.</p>
        </div>
      )}
      <footer className="steering">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void control("redirect");
          }}
        >
          <label htmlFor="steer">Steer agent</label>
          <div className="steering-field">
            <Input
              id="steer"
              placeholder="Give the agent a direction…"
              value={msg}
              maxLength={600}
              onChange={(e) => setMsg(e.target.value)}
              disabled={!live}
            />
            <IconButton
              type="submit"
              label="Send direction"
              disabled={!live || sending || !msg.trim()}
            >
              <ArrowUp />
            </IconButton>
          </div>
          {error && (
            <p role="alert" className="form-error">
              {error}
            </p>
          )}
        </form>
      </footer>
    </>
  );
}
