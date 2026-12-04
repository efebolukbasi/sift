import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  ArrowUp,
  ArrowLeft,
  BookOpen,
  Check,
  ChevronRight,
  CircleDollarSign,
  History,
  ListTree,
  MessageSquare,
  Pause,
  Play,
  Plug,
  Square,
} from "lucide-react";
import {
  Button,
  Dialog,
  Heading,
  IconButton,
  Input,
  Panel,
  StatusDot,
  Tabs,
} from "./ui";
import { api, message, native, researchProfile } from "./native";
import type { Experiment } from "./useExperiment";
import type { Draft } from "./data";
import {
  activitySummary,
  displayName,
  displayTime,
  labelRole,
  marketProject,
  money,
  exactMoney,
  terminal,
  tone,
  type Evidence,
  type Research,
  type ResearchControl,
  type ResearchNode,
  type TraceEntry,
  type ResearchSource,
} from "./researchTypes";
import { Graph, ResearchIntro, RoleIcon } from "./ResearchGraph";
import { ResearchSetup } from "./ResearchSetup";
import {
  EvidenceDetail,
  Ledger,
  NodeNotebook,
  Report,
} from "./ResearchEvidence";
import { ProjectInputs } from "./ProjectInputs";
import { AgentWorkspace, SourceDetail } from "./AgentWorkspace";
import { useSelectedAgent, selectAgent, leadNode } from "./AgentTree";
import { PaperTrading } from "./PaperTrading";
import "./research.css";

const detailText = (d: unknown) =>
  typeof d === "string" ? d : JSON.stringify(d, null, 2);
function RunBudget({ run, open }: { run: Research; open: () => void }) {
  const committed = run.spent + run.reserved + (run.unconfirmed ?? 0);
  return (
    <button
      type="button"
      className="research-cost"
      aria-label="View run cost and model calls"
      onClick={open}
    >
      <span>
        Run budget <ChevronRight />
      </span>
      <strong>
        {money(committed)} <small>/ {money(run.run_cap)}</small>
      </strong>
      {run.calls.some((c) => c.status === "reserved" && c.streamed_chars) && (
        <small className="stream-usage">
          {run.calls
            .reduce(
              (sum, c) =>
                sum + (c.status === "reserved" ? (c.streamed_chars ?? 0) : 0),
              0,
            )
            .toLocaleString()}{" "}
          characters received
        </small>
      )}
      <small className="budget-confirmed">{money(run.spent)} confirmed</small>
      <progress
        aria-label="Committed run budget"
        value={Math.min(committed, run.run_cap)}
        max={run.run_cap || 1}
      />
    </button>
  );
}
function Costs({ run, close }: { run: Research; close: () => void }) {
  return (
    <Dialog
      open
      onOpenChange={(v) => !v && close()}
      title="Run costs"
      className="research-dialog"
    >
      <dl className="evidence-provenance">
        {[
          ["Confirmed spend", run.spent],
          ["Reserved", run.reserved],
          ["Unconfirmed", run.unconfirmed ?? 0],
          ["Run limit", run.run_cap],
          ["Project committed", run.project_spent],
          ["Project limit", run.project_cap],
        ].map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{exactMoney(Number(v))}</dd>
          </div>
        ))}
      </dl>
      <h3>Provider calls</h3>
      {run.calls.length ? (
        <div className="research-table-scroll">
          <table>
            <thead>
              <tr>
                <th>Agent / model</th>
                <th>Input</th>
                <th>Cached</th>
                <th>Output</th>
                <th>Confirmed cost</th>
              </tr>
            </thead>
            <tbody>
              {run.calls.map((c, i) => (
                <tr key={i}>
                  <td>
                    {run.nodes.find((n) => n.id === c.node)?.label ?? c.node}
                    <small>
                      {c.model} · {displayName(c.status)}
                    </small>
                  </td>
                  <td>{c.input_tokens ?? "—"}</td>
                  <td>{c.cached_tokens ?? "—"}</td>
                  <td>
                    {c.status === "reserved" && c.streamed_chars
                      ? c.streamed_chars.toLocaleString() + " chars…"
                      : (c.output_tokens ?? "—")}
                  </td>
                  <td>
                    {c.status === "reserved" || c.status === "unconfirmed" ? (
                      <>
                        —
                        <small>
                          {exactMoney(c.maximum)} {c.status}
                        </small>
                      </>
                    ) : (
                      exactMoney(c.cost)
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>Calls appear as the run requests model output.</p>
      )}
    </Dialog>
  );
}
function TraceDialog({
  run,
  base,
  node,
  close,
}: {
  run: Research;
  base: string;
  node: string;
  close: () => void;
}) {
  const [filter, setFilter] = useState(node),
    [page, setPage] = useState<TraceEntry[]>([]),
    [cursors, setCursors] = useState<number[]>([]),
    [end, setEnd] = useState(false),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  const before = cursors.at(-1);
  const visible = page;
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    const query = new URLSearchParams();
    if (before) query.set("before", String(before));
    if (filter) query.set("node", filter);
    void api<{ trace: TraceEntry[] }>(base + "/trace?" + query)
      .then((result) => {
        if (active) {
          setPage(result.trace);
          setEnd(result.trace.length < 100);
        }
      })
      .catch((e) => {
        if (active) setError(message(e));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [base, before, filter]);
  return (
    <Dialog
      open
      onOpenChange={(v) => !v && close()}
      title="Activity trace"
      className="research-dialog trace-dialog"
    >
      <label className="trace-filter">
        Agent
        <select
          className="input"
          value={filter}
          onChange={(e) => {
            setPage([]);
            setCursors([]);
            setFilter(e.target.value);
          }}
        >
          <option value="">Entire run</option>
          {run.nodes.map((n) => (
            <option key={n.id} value={n.id}>
              {n.label}
            </option>
          ))}
        </select>
      </label>
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      <div className="trace-history">
        {visible.map((e) => (
          <details key={e.seq}>
            <summary>
              <span>{displayName(e.kind)}</span>
              <time dateTime={e.at}>{displayTime(e.at)}</time>
            </summary>
            <small>
              {run.nodes.find((n) => n.id === e.node)?.label ?? "Run"}
            </small>
            <pre>{detailText(e.detail)}</pre>
          </details>
        ))}
        {!visible.length && (
          <p role="status">
            {loading ? "Loading trace…" : "No matching entries on this page."}
          </p>
        )}
      </div>
      <div className="actions">
        {cursors.length > 0 && (
          <Button
            disabled={loading}
            onClick={() => setCursors((all) => all.slice(0, -1))}
          >
            Newer entries
          </Button>
        )}
        {!end && page.length > 0 && (
          <Button
            disabled={loading}
            onClick={() =>
              setCursors((all) => [...all, page[page.length - 1].seq])
            }
          >
            Earlier entries
          </Button>
        )}
      </div>
    </Dialog>
  );
}
function Inspector({
  base,
  back,
  direction,
  setDirection,
  node,
  run,
  locked,
  control,
  openTrace,
  openNotebook,
}: {
  base: string;
  back: () => void;
  direction: string;
  setDirection: (s: string) => void;
  node: ResearchNode;
  run: Research;
  locked: boolean;
  control: (
    action: ResearchControl,
    node?: string,
    message?: string,
    scope?: "branch" | "task",
  ) => Promise<boolean>;
  openTrace: () => void;
  openNotebook: () => void;
}) {
  const [scope, setScope] = useState<"branch" | "task">("task");
  const deps = node.deps.map(
    (id) => run.nodes.find((n) => n.id === id)?.label ?? id,
  );
  const recent = run.trace.filter((e) => e.node === node.id);
  const needsHistory = recent.length < 5;
  const [history, setHistory] = useState<TraceEntry[]>([]),
    [historyError, setHistoryError] = useState(""),
    [loadingHistory, setLoadingHistory] = useState(needsHistory);
  useEffect(() => {
    let mounted = true;
    if (!needsHistory || !native) {
      setLoadingHistory(false);
      return;
    }
    setLoadingHistory(true);
    void api<{ trace: TraceEntry[] }>(
      base + "/trace?node=" + encodeURIComponent(node.id),
    )
      .then((r) => {
        if (mounted) {
          setHistory(r.trace);
          setHistoryError("");
        }
      })
      .catch((e) => {
        if (mounted) setHistoryError(message(e));
      })
      .finally(() => {
        if (mounted) setLoadingHistory(false);
      });
    return () => {
      mounted = false;
    };
  }, [base, node.id, needsHistory]);
  const events = [
    ...new Map(
      [...history, ...recent]
        .filter((e) => e.node === node.id)
        .map((e) => [e.seq, e]),
    ).values(),
  ]
    .sort((a, b) => b.seq - a.seq)
    .slice(0, 5);
  const ended =
      terminal(node.state) ||
      terminal(run.state) ||
      ["paused", "interrupted", "budget_limited"].includes(run.state),
    paused = node.state === "paused",
    approval = /approv/.test(node.state);
  async function steer(e: FormEvent) {
    e.preventDefault();
    if (
      direction.trim() &&
      (await control("redirect", node.id, direction.trim(), scope))
    )
      setDirection("");
  }
  return (
    <Panel className="agent-inspector" aria-label="Selected agent">
      <button className="text-control back-graph" onClick={back}>
        <ArrowLeft />
        Back to graph
      </button>
      <div className="inspector-role">
        <RoleIcon role={node.role} />
        {labelRole(node.role)}
      </div>
      <h3 tabIndex={-1}>{node.label}</h3>
      <span className="node-status">
        <StatusDot status={tone(node.state)} />
        {displayName(node.state)}
      </span>
      {node.detail && <p className="inspector-detail">{node.detail}</p>}
      {!ended && node.branch && (
        <label className="control-scope">
          Control scope
          <select
            className="input"
            value={scope}
            onChange={(e) => setScope(e.target.value as typeof scope)}
          >
            <option value="task">Selected task</option>
            <option value="branch">Entire branch</option>
          </select>
        </label>
      )}
      {!ended && (
        <div className="actions inspector-controls">
          {approval ? (
            <Button
              variant="primary"
              disabled={locked}
              onClick={() => control("approve", node.id)}
            >
              <Check />
              Approve this task
            </Button>
          ) : (
            <Button
              disabled={locked}
              onClick={() =>
                control(paused ? "resume" : "pause", node.id, "", scope)
              }
            >
              {paused ? <Play /> : <Pause />}
              {paused ? "Resume" : "Pause"}
            </Button>
          )}
          <Button
            disabled={locked}
            onClick={() => control("stop", node.id, "", scope)}
          >
            <Square />
            Stop {scope}
          </Button>
        </div>
      )}
      {deps.length > 0 && (
        <p className="dependency-note">
          <ListTree />
          Depends on {deps.join(", ")}
        </p>
      )}
      {node.budget > 0 && (
        <p className="dependency-note">
          <CircleDollarSign />
          Allocation {money(node.budget)}
        </p>
      )}
      {node.notebook && (
        <Button className="inspector-notebook" onClick={openNotebook}>
          <BookOpen />
          Open notebook
        </Button>
      )}
      {!ended && (
        <form className="node-steering" onSubmit={steer}>
          <label htmlFor="node-direction">Direction</label>
          <div className="steering-field">
            <Input
              id="node-direction"
              placeholder="Steer this agent…"
              value={direction}
              onChange={(e) => setDirection(e.target.value)}
              maxLength={600}
              disabled={locked}
            />
            <IconButton
              type="submit"
              label="Send agent direction"
              disabled={locked || !direction.trim()}
            >
              <ArrowUp />
            </IconButton>
          </div>
        </form>
      )}
      <div className="inspector-subhead">
        <h4>Activity</h4>
        <IconButton label={"View trace for " + node.label} onClick={openTrace}>
          <History />
        </IconButton>
      </div>
      {events.length ? (
        <ol className="node-events">
          {events.map((e) => (
            <li key={e.seq}>
              <span className="event-pin" />
              <div>
                <strong>{displayName(e.kind)}</strong>
                <p>{activitySummary(e)}</p>
              </div>
              <time>{displayTime(e.at)}</time>
            </li>
          ))}
        </ol>
      ) : (
        <p className="secondary">
          {historyError
            ? "Activity history could not be loaded."
            : loadingHistory
              ? "Loading activity…"
              : "No recorded events for this task."}
        </p>
      )}
    </Panel>
  );
}
export function ResearchPage({
  draft,
  notebook,
  lab,
  settings,
  notify,
}: {
  draft: Draft;
  notebook: () => void;
  lab: Experiment;
  settings: () => void;
  notify: (s: string) => void;
}) {
  const snapshot = lab.snapshot?.id === draft.id ? lab.snapshot : null,
    run = snapshot?.research ?? null,
    sample = draft.id === marketProject.id,
    base = "/projects/" + draft.id + "/research";
  const selected = useSelectedAgent();
  const [view, setView] = useState("agent"),
    [receipt, setReceipt] = useState<ResearchSource | null>(null),
    [drafts, setDrafts] = useState<Record<string, string>>({}),
    [stopRequest, setStopRequest] = useState<{
      node: string;
      scope: "task" | "branch";
      label: string;
    } | null>(null),
    [setup, setSetup] = useState<"start" | "resume" | null>(null),
    [costs, setCosts] = useState(false),
    [trace, setTrace] = useState<string | null>(null),
    [evidence, setEvidence] = useState<Evidence | null>(null),
    [source, setSource] = useState<{ node: string; entry?: string } | null>(
      null,
    ),
    [active, setActive] = useState(false),
    [error, setError] = useState("");
  const profiles = lab.items.filter(researchProfile);
  const node = run?.nodes.find((n) => n.id === selected) ?? leadNode(run);
  const citationTrigger = useRef<HTMLElement | null>(null);
  function inspectEvidence(e: Evidence) {
    citationTrigger.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    setEvidence(e);
  }
  const insp = useRef<HTMLDivElement>(null),
    last = useRef("");
  useEffect(() => {
    if (
      run &&
      last.current &&
      run.state !== last.current &&
      terminal(run.state)
    )
      notify("Research run " + displayName(run.state).toLowerCase());
    last.current = run?.state ?? "";
  }, [run?.state, notify]);
  const locked = active || !lab.connected;
  async function sendControl(
    action: ResearchControl,
    node = "",
    direction = "",
    scope: "task" | "branch" = "task",
  ) {
    setActive(true);
    setError("");
    try {
      const approval = ["approve", "decline"].includes(action)
        ? run?.nodes.find((n) => n.id === node)?.approval?.id
        : undefined;
      await api(base + "/control", {
        node,
        action,
        message: direction,
        scope,
        ...(approval ? { request_id: approval } : {}),
      });
      return true;
    } catch (e) {
      setError(message(e));
      return false;
    } finally {
      setActive(false);
    }
  }
  async function control(
    action: ResearchControl,
    id = "",
    direction = "",
    scope: "task" | "branch" = "task",
  ) {
    if (action === "stop") {
      const n = run?.nodes.find((n) => n.id === id);
      setStopRequest({
        node: id,
        scope,
        label: n ? (scope === "branch" ? n.branch : n.label) : draft.name,
      });
      return false;
    }
    return sendControl(action, id, direction, scope);
  }
  const pendingInspectorFocus = useRef<string | null>(null);
  function focusInspector() {
    const heading = insp.current?.querySelector("h3");
    if (!heading) return;
    pendingInspectorFocus.current = null;
    insp.current?.scrollIntoView({ block: "start" });
    heading.focus({ preventScroll: true });
  }
  useLayoutEffect(() => {
    if (node && view === "graph" && pendingInspectorFocus.current === node.id) {
      focusInspector();
    }
  }, [node?.id, view]);
  function choose(id: string) {
    const split = insp.current?.parentElement;
    const stacked =
      !!split &&
      (matchMedia("(max-width: 960px)").matches ||
        getComputedStyle(split).gridTemplateColumns.split(" ").length === 1);
    pendingInspectorFocus.current = stacked ? id : null;
    selectAgent(id);
    if (stacked && node?.id === id) focusInspector();
  }
  useEffect(() => {
    const switchToAgent = () => setView("agent");
    window.addEventListener("sift:agent-picked", switchToAgent);
    return () => window.removeEventListener("sift:agent-picked", switchToAgent);
  }, []);
  const resumeNeeded =
    !!run &&
    ["interrupted", "paused", "failed", "budget_limited"].includes(run.state);
  const activeRun = !!run && !terminal(run.state) && !resumeNeeded;
  const openSetup = (v: "start" | "resume") => {
    if (!profiles.length) {
      settings();
      return;
    }
    setSetup(v);
  };
  const runActions = activeRun ? (
    <>
      <Button
        disabled={locked}
        onClick={() => control(run.state === "paused" ? "resume" : "pause")}
      >
        {run.state === "paused" ? <Play /> : <Pause />}
        {run.state === "paused" ? "Resume run" : "Pause run"}
      </Button>
      <Button disabled={locked} onClick={() => control("stop")}>
        <Square />
        Stop run
      </Button>
    </>
  ) : (
    <Button
      variant="primary"
      data-command={
        resumeNeeded ? "Resume research run" : "Configure research run"
      }
      disabled={!native || !lab.connected}
      onClick={() => openSetup(resumeNeeded ? "resume" : "start")}
    >
      {profiles.length ? <Play /> : <Plug />}
      {!profiles.length
        ? "Connect a provider"
        : resumeNeeded
          ? "Resume run"
          : run
            ? "New run"
            : "Configure run"}
    </Button>
  );
  const graph = (
    <section className="research-section">
      <div className="research-section-head">
        <div className="graph-heading">
          <h2>Task graph</h2>{" "}
          {run && (
            <div className="run-context">
              <span className="node-status">
                <StatusDot status={tone(run.state)} />
                {displayName(run.state)}
              </span>
              <button
                type="button"
                className="text-control"
                onClick={() => setTrace("")}
              >
                <History />
                Full trace
              </button>
            </div>
          )}
        </div>
        <div className="actions graph-actions">
          {!sample && (
            <Button variant="ghost" onClick={notebook}>
              <BookOpen />
              Notebook
            </Button>
          )}
          {runActions}
        </div>
      </div>
      {!sample && (!run || terminal(run.state)) && (
        <ProjectInputs project={draft.id} connected={lab.connected} />
      )}
      {run?.nodes.length ? (
        <div className="research-split">
          <Graph nodes={run.nodes} selected={node?.id ?? ""} select={choose} />
          <div ref={insp}>
            {node && (
              <Inspector
                base={base}
                back={() => {
                  const el = document.querySelector<HTMLButtonElement>(
                    '[data-task="' + CSS.escape(node.id) + '"]',
                  );
                  el?.scrollIntoView({ block: "center", inline: "nearest" });
                  el?.focus({ preventScroll: true });
                }}
                key={run.id + node.id}
                direction={drafts[run.id + ":" + node.id] ?? ""}
                setDirection={(v) =>
                  setDrafts((old) => ({ ...old, [run.id + ":" + node.id]: v }))
                }
                run={run}
                node={node}
                locked={locked}
                control={control}
                openTrace={() => setTrace(node.id)}
                openNotebook={() => setSource({ node: node.id })}
              />
            )}
          </div>
        </div>
      ) : (
        <Panel className="research-blank">
          <ResearchIntro sample={sample} />
          {!native && <p>Open Sift on your desktop to configure a run.</p>}
        </Panel>
      )}
      {run && (
        <details className="shared-memory">
          <summary>
            <MessageSquare />
            Project knowledge <span>{run.memory.length}</span>
          </summary>
          {run.memory.length ? (
            <ul>
              {run.memory.map((m, i) => (
                <li key={i}>
                  <strong>{displayName(m.kind)}</strong>
                  <p>{m.text}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p>Findings and dataset notes appear here as agents work.</p>
          )}
        </details>
      )}
    </section>
  );
  return (
    <section
      className={view === "agent" ? "research-shell" : "page research-page"}
    >
      {(lab.error || error) && (
        <p className="form-error" role="alert">
          {error || lab.error}
        </p>
      )}
      {!lab.connected && native && (
        <p role="status" className="research-connection">
          {lab.snapshot
            ? "Reconnecting to the local engine…"
            : "Connecting to the local engine…"}
        </p>
      )}
      {view === "agent" ? (
        <AgentWorkspace
          draft={draft}
          base={base}
          run={run}
          node={node}
          connected={lab.connected}
          locked={locked}
          control={control}
          configure={runActions}
          budget={
            run ? <RunBudget run={run} open={() => setCosts(true)} /> : null
          }
          notebook={notebook}
          graph={() => setView("graph")}
          full={setTrace}
          evidence={inspectEvidence}
          cell={(entry) => {
            citationTrigger.current =
              document.activeElement instanceof HTMLElement
                ? document.activeElement
                : null;
            setSource({ node: entry.node, entry: entry.id });
          }}
          source={setReceipt}
          paper={sample ? () => setView("paper") : undefined}
        />
      ) : (
        <>
          <div className="research-heading">
            <Heading title={draft.name} description={draft.question} />
            {run && <RunBudget run={run} open={() => setCosts(true)} />}
          </div>
          <Button className="return-work" onClick={() => setView("agent")}>
            Return to{" "}
            {node?.id === leadNode(run)?.id ? "Lead" : node?.label || "Lead"}
          </Button>
          <Tabs
            label="Research views"
            value={view}
            onChange={setView}
            items={[
              { id: "graph", name: "Graph", content: graph },
              {
                id: "results",
                name: "Results",
                content: (
                  <Ledger
                    run={run}
                    select={inspectEvidence}
                    graph={() => setView("graph")}
                  />
                ),
              },
              {
                id: "report",
                name: "Report",
                content: (
                  <Report
                    source={setReceipt}
                    openTask={(id) => {
                      selectAgent(id);
                      setView("agent");
                    }}
                    run={run}
                    select={inspectEvidence}
                    graph={() => setView("graph")}
                  />
                ),
              },
              ...(sample
                ? [
                    {
                      id: "paper",
                      name: "Paper trading",
                      content: (
                        <PaperTrading
                          project={draft.id}
                          connected={lab.connected}
                        />
                      ),
                    },
                  ]
                : []),
            ]}
          />
        </>
      )}
      {receipt && (
        <SourceDetail
          base={base}
          source={receipt}
          close={() => setReceipt(null)}
        />
      )}
      {stopRequest && (
        <Dialog
          open
          title={"Stop " + (stopRequest.node ? stopRequest.scope : "run") + "?"}
          onOpenChange={(v) => {
            if (!v) setStopRequest(null);
          }}
        >
          <p>
            Stop unfinished work in {stopRequest.label}? Completed notebooks and
            results stay available.
          </p>
          <div className="actions">
            <Button onClick={() => setStopRequest(null)}>Keep running</Button>
            <Button
              variant="primary"
              disabled={locked}
              onClick={async () => {
                if (
                  await sendControl(
                    "stop",
                    stopRequest.node,
                    "",
                    stopRequest.scope,
                  )
                )
                  setStopRequest(null);
              }}
            >
              Stop {stopRequest.node ? stopRequest.scope : "run"}
            </Button>
          </div>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
        </Dialog>
      )}
      {setup && (
        <ResearchSetup
          key={draft.id + ":" + setup}
          project={draft.id}
          preference={snapshot?.model_selection}
          sample={sample}
          run={run}
          resuming={setup === "resume"}
          profiles={profiles}
          connected={lab.connected}
          close={() => setSetup(null)}
        />
      )}
      {run && costs && <Costs run={run} close={() => setCosts(false)} />}
      {run && trace !== null && (
        <TraceDialog
          run={run}
          base={base}
          node={trace}
          close={() => setTrace(null)}
        />
      )}
      {evidence && (
        <EvidenceDetail
          evidence={evidence}
          close={() => setEvidence(null)}
          openSource={() => {
            setSource({ node: evidence.node, entry: evidence.id });
            setEvidence(null);
          }}
        />
      )}
      {source && (
        <NodeNotebook
          base={base}
          node={source.node}
          entry={source.entry}
          afterClose={
            source.entry
              ? () => citationTrigger.current?.focus({ preventScroll: true })
              : undefined
          }
          close={() => setSource(null)}
        />
      )}
    </section>
  );
}
