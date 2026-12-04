import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  ArrowUp,
  ArrowUpRight,
  BookOpen,
  ChevronRight,
  Database,
  ExternalLink,
  File,
  GitBranch,
  History,
  Link,
  MessageSquare,
  PanelRight,
  Pause,
  Play,
  Square,
  Check,
  X,
} from "lucide-react";
import { Button, Dialog, IconButton, StatusDot, Tabs } from "./ui";
import { api, downloadSource, message, native } from "./native";
import { RoleIcon } from "./ResearchGraph";
import { agentState, leadNode, selectAgent } from "./AgentTree";
import { NodeNotebook, Report } from "./ResearchEvidence";
import { ProjectInputs } from "./ProjectInputs";
import type { Draft } from "./data";
import {
  activitySummary,
  displayName,
  displayTime,
  labelRole,
  taskProblem,
  terminal,
  tone,
  type Evidence,
  type Research,
  type ResearchControl,
  type ResearchNode,
  type ResearchSource,
  type TraceEntry,
} from "./researchTypes";
type Control = (
  act: ResearchControl,
  id?: string,
  direction?: string,
  scope?: "task" | "branch",
) => Promise<boolean>;
const readable = (v: unknown) =>
  typeof v === "string" ? v : JSON.stringify(v, null, 2);
const isHttp = (s?: string) => !!s && /^https?:\/\//i.test(s);
function useHistory(
  base: string,
  node: ResearchNode | undefined,
  run: Research | null,
  connected: boolean,
) {
  const [older, setOlder] = useState<TraceEntry[]>([]),
    [error, setError] = useState("");
  const nodeId = node?.id,
    runId = run?.id;
  useEffect(() => {
    let active = true;
    setOlder([]);
    setError("");
    if (connected && nodeId)
      void api<{ trace: TraceEntry[] }>(
        base + "/trace?node=" + encodeURIComponent(nodeId),
      )
        .then((r) => {
          if (active) setOlder(r.trace ?? []);
        })
        .catch((e) => {
          if (active) setError(message(e));
        });
    return () => {
      active = false;
    };
  }, [base, nodeId, runId, connected]);
  return {
    events: [
      ...new Map(
        [...older, ...(run?.trace ?? [])]
          .filter((e) => e.node === nodeId)
          .map((e) => [e.seq, e]),
      ).values(),
    ].sort((a, b) => a.seq - b.seq),
    error,
  };
}
function verdict(node: ResearchNode, events: TraceEntry[]) {
  let decision = node.verdict;
  if (!decision) {
    for (const event of [...events].reverse()) {
      if (event.kind !== "tool") continue;
      try {
        const data =
          typeof event.detail === "string"
            ? JSON.parse(event.detail)
            : event.detail;
        if (typeof data?.arguments?.decision === "string") {
          decision = data.arguments.decision;
          break;
        }
      } catch {
        /* Earlier trace windows may contain a shortened message. */
      }
    }
  }
  const names: Record<string, string> = {
    accept: "Accepted",
    accepted: "Accepted",
    approve: "Approved",
    revise: "Changes requested",
    reject: "Rejected",
    rejected: "Rejected",
    reproduced: "Reproduced",
    disagreed: "Disagreed",
    inconclusive: "Inconclusive",
    supported: "Supported",
  };
  return decision ? names[decision] || displayName(decision) : "";
}
function Entries({
  events,
  error,
  full,
}: {
  events: TraceEntry[];
  error: string;
  full: () => void;
}) {
  return (
    <div className="context-entries">
      {!events.length ? (
        <p className="pane-empty">
          {error || "Activity appears as this agent works."}
        </p>
      ) : (
        <ol>
          {events
            .slice(-12)
            .reverse()
            .map((e) => (
              <li key={e.seq}>
                <i />
                <div>
                  <header>
                    <strong>{displayName(e.kind)}</strong>
                    <time>{displayTime(e.at)}</time>
                  </header>
                  <p>{activitySummary(e)}</p>
                </div>
              </li>
            ))}
        </ol>
      )}
      <Button variant="ghost" onClick={full}>
        <History />
        Full trace
      </Button>
    </div>
  );
}
export function SourceDetail({
  source,
  base,
  close,
}: {
  base: string;
  source: ResearchSource;
  close: () => void;
}) {
  const [downloading, setDownloading] = useState(false),
    [downloadError, setDownloadError] = useState("");
  async function download() {
    setDownloading(true);
    setDownloadError("");
    try {
      await downloadSource(
        base,
        source.id,
        source.filename || source.path?.split("/").at(-1) || "source",
      );
    } catch (e) {
      setDownloadError(message(e));
    } finally {
      setDownloading(false);
    }
  }
  const rows = [
    ["Kind", source.kind],
    ["Provider", source.publisher],
    ["License", source.license],
    ["Retrieved", source.retrieved_at],
    ["Local file", source.path || source.filename],
    ["SHA-256", source.sha256],
    ["Bytes", source.bytes],
    ["Quality", source.quality ? readable(source.quality) : ""],
    ["Citation", source.citation],
    ["Identifier", source.id],
  ];
  return (
    <Dialog
      open
      title={source.title || source.filename || "Source"}
      onOpenChange={(v) => {
        if (!v) close();
      }}
      className="research-dialog"
    >
      <p>{source.description || source.reason}</p>
      <dl className="evidence-provenance">
        {rows
          .filter((a) => a[1] !== undefined && a[1] !== "")
          .map(([k, v]) => (
            <div key={String(k)}>
              <dt>{k}</dt>
              <dd>{String(v)}</dd>
            </div>
          ))}
      </dl>
      {source.sha256 && source.path && (
        <Button onClick={download} disabled={downloading}>
          {downloading ? "Preparing download…" : "Download study copy"}
        </Button>
      )}
      {downloadError && (
        <p role="alert" className="form-error">
          {downloadError}
        </p>
      )}
      {isHttp(source.url) && (
        <a
          className="source-external"
          href={source.url}
          target="_blank"
          rel="noreferrer"
        >
          Open original source <ExternalLink />
        </a>
      )}
    </Dialog>
  );
}
function SourceRows({
  sources,
  open,
}: {
  sources: ResearchSource[];
  open: (s: ResearchSource) => void;
}) {
  if (!sources.length)
    return (
      <p className="pane-empty">
        Sources appear when you attach data or an agent records a candidate.
      </p>
    );
  return (
    <ul className="receipt-list">
      {sources.map((s) => (
        <li key={s.id}>
          <button onClick={() => open(s)}>
            <span className="receipt-icon">
              {s.kind === "dataset" ? (
                <Database />
              ) : s.kind === "attachment" ? (
                <File />
              ) : (
                <Link />
              )}
            </span>
            <span>
              <strong>{s.title || s.filename || s.url}</strong>
              <small>
                {[s.publisher, s.status || s.license || displayName(s.kind)]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
              {s.reason && <p>{s.reason}</p>}
            </span>
            <ChevronRight />
          </button>
        </li>
      ))}
    </ul>
  );
}
function Steering({
  label,
  value,
  setValue,
  disabled,
  send,
}: {
  label: string;
  value: string;
  setValue: (v: string) => void;
  disabled: boolean;
  send: () => Promise<boolean>;
}) {
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!disabled && value.trim() && (await send())) setValue("");
  }
  return (
    <form className="thread-composer" onSubmit={submit}>
      <textarea
        rows={1}
        maxLength={1200}
        aria-label={label}
        placeholder={label + "…"}
        disabled={disabled}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            e.currentTarget.form?.requestSubmit();
          }
        }}
      />
      <IconButton
        label={"Send " + label.toLowerCase()}
        type="submit"
        disabled={disabled || !value.trim()}
      >
        <ArrowUp />
      </IconButton>
    </form>
  );
}
export function AgentWorkspace({
  draft,
  run,
  node,
  base,
  connected,
  locked,
  control,
  configure,
  budget,
  notebook,
  graph,
  full,
  evidence,
  cell,
  source,
  paper,
}: {
  draft: Draft;
  run: Research | null;
  node: ResearchNode | undefined;
  base: string;
  connected: boolean;
  locked: boolean;
  control: Control;
  configure: ReactNode;
  budget: ReactNode;
  notebook: () => void;
  graph: () => void;
  full: (n: string) => void;
  evidence: (e: Evidence) => void;
  cell: (e: Evidence) => void;
  source: (s: ResearchSource) => void;
  paper?: () => void;
}) {
  const lead = leadNode(run),
    isLead = !node || node.id === lead?.id,
    problem = node && taskProblem(node),
    description = problem || node?.progress || node?.detail,
    name = isLead ? "Lead" : node.label,
    project = "/projects/" + draft.id;
  const [ctx, setCtx] = useState("ledger"),
    [compact, setCompact] = useState(() => window.innerWidth < 1120),
    [contextOpen, setContextOpen] = useState(() => window.innerWidth >= 1120),
    [registered, setRegistered] = useState<ResearchSource[]>([]),
    [files, setFiles] = useState<ResearchSource[]>([]),
    [dataVersion, setDataVersion] = useState(0),
    [scope, setScope] = useState<"task" | "branch">("task"),
    [directions, setDirections] = useState<Record<string, string>>({}),
    [redirect, setRedirect] = useState(false),
    [sourceError, setSourceError] = useState("");
  const report = useRef<HTMLDivElement>(null);
  const workScroll = useRef<HTMLDivElement>(null);
  const contextScroll = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (workScroll.current) workScroll.current.scrollTop = 0;
    if (contextScroll.current) contextScroll.current.scrollTop = 0;
  }, [node?.id]);
  useEffect(() => {
    const q = matchMedia("(max-width:1119px)"),
      change = () => {
        setCompact(q.matches);
        setContextOpen(!q.matches);
      };
    q.addEventListener("change", change);
    return () => q.removeEventListener("change", change);
  }, []);
  useEffect(() => {
    setRedirect(false);
    setScope("task");
    setCtx(
      node?.role === "discovery" || node?.role === "literature"
        ? "sources"
        : node?.role === "critic" || node?.role === "replicator"
          ? "activity"
          : "ledger",
    );
  }, [node?.id]);
  useEffect(() => {
    let active = true;
    if (connected) {
      setSourceError("");
      void Promise.allSettled([
        api<{ sources: ResearchSource[] }>(project + "/sources"),
        api<{ files: { name: string; bytes: number }[] }>(project + "/inputs"),
      ]).then(([registered, inputs]) => {
        if (!active) return;
        if (registered.status === "fulfilled")
          setRegistered(registered.value.sources ?? []);
        else setSourceError(message(registered.reason));
        if (inputs.status === "fulfilled")
          setFiles(
            (inputs.value.files ?? []).map((f) => ({
              id: "file:" + f.name,
              kind: "attachment",
              title: f.name,
              filename: f.name,
              path: "files/" + f.name,
              bytes: f.bytes,
            })),
          );
        else setSourceError(message(inputs.reason));
      });
    }
    return () => {
      active = false;
    };
  }, [project, connected, dataVersion, run?.sources?.length]);
  const { events, error } = useHistory(base, node, run, connected),
    allSources = [
      ...new Map(
        [...files, ...registered, ...(run?.sources ?? [])].map((s) => [
          s.id,
          s,
        ]),
      ).values(),
    ];
  const directSources = allSources.filter((s) => node?.sources?.includes(s.id)),
    sources = isLead ? allSources : directSources;
  const directMetrics = (run?.ledger ?? []).filter(
      (e) => isLead || e.node === node?.id,
    ),
    related = (run?.ledger ?? []).filter((e) => node?.deps.includes(e.node));
  const runInactive =
      !!run &&
      (terminal(run.state) ||
        ["interrupted", "budget_limited"].includes(run.state)),
    canSteer =
      !!run && !runInactive && (isLead || (!!node && !terminal(node.state))),
    draftKey = (run?.id ?? "draft") + ":" + (node?.id ?? "lead"),
    direction = directions[draftKey] ?? "",
    setDirection = (v: string) =>
      setDirections((d) => ({ ...d, [draftKey]: v }));
  const thread = run?.thread?.length
    ? run.thread
    : [...(run?.trace ?? [])]
        .filter(
          (e) =>
            e.node === lead?.id &&
            [
              "plan",
              "decision",
              "allocation",
              "direction",
              "report",
              "observation",
            ].includes(e.kind),
        )
        .map((e) => ({
          role: "lead" as const,
          text: readable(e.detail),
          at: e.at,
        }));
  function toggleContext(open: boolean) {
    setContextOpen(open);
    if (!compact)
      requestAnimationFrame(() =>
        document
          .getElementById(open ? "collapse-context" : "expand-context")
          ?.focus(),
      );
  }
  const context = (
    <>
      {!compact && (
        <div className="context-title">
          <h2>Context</h2>
          {
            <IconButton
              id="collapse-context"
              aria-controls="agent-context-region"
              aria-expanded={true}
              label="Hide context"
              onClick={() => toggleContext(false)}
            >
              <PanelRight />
            </IconButton>
          }
        </div>
      )}
      <Tabs
        label="Agent context"
        indicator="static"
        value={ctx}
        onChange={setCtx}
        items={[
          {
            id: "ledger",
            name: "Ledger",
            content: directMetrics.length ? (
              <ul className="context-ledger">
                {directMetrics.map((e) => (
                  <li key={e.id}>
                    <button onClick={() => evidence(e)}>
                      <span>
                        <strong>{displayName(e.metric)}</strong>
                        <small>
                          {[
                            e.phase,
                            run?.nodes.find((n) => n.id === e.node)?.label ??
                              e.node,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </small>
                      </span>
                      <b title={e.value === null ? undefined : String(e.value)}>
                        {e.value !== null && Number.isFinite(e.value)
                          ? e.value.toLocaleString("en-US", {
                              maximumSignificantDigits: 7,
                            })
                          : "—"}
                      </b>
                      <ArrowUpRight />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="pane-empty">
                Captured metrics will link to their producing cells.
              </p>
            ),
          },
          {
            id: "sources",
            name: "Sources",
            content: (
              <>
                {sourceError && (
                  <p role="alert" className="form-error">
                    {sourceError}
                  </p>
                )}
                <SourceRows sources={sources} open={source} />
                {!isLead && !sources.length && allSources.length > 0 && (
                  <details>
                    <summary>Project sources</summary>
                    <SourceRows sources={allSources} open={source} />
                  </details>
                )}
              </>
            ),
          },
          {
            id: "activity",
            name: "Activity",
            content: (
              <Entries
                events={events}
                error={error}
                full={() => full(node?.id ?? "")}
              />
            ),
          },
        ]}
      />
    </>
  );
  const approval = node?.approval,
    decision = node?.state === "approval",
    discovery = node?.role === "discovery" || node?.role === "literature",
    review = node?.role === "critic" || node?.role === "replicator";
  return (
    <section
      className={
        "agent-desk" + (contextOpen && !compact ? " with-context" : "")
      }
    >
      <section className="agent-main" aria-label="Selected agent work">
        <header className="desk-header">
          <span className="desk-identity">
            <RoleIcon role={node?.role ?? "pi"} />
            <h1>{name}</h1>
          </span>
          <div className="desk-tools">
            {budget}
            <Button
              variant="ghost"
              aria-label="Graph view"
              className="graph-toggle"
              onClick={graph}
            >
              <GitBranch />
              <span>Graph view</span>
            </Button>
            {(!contextOpen || compact) && (
              <IconButton
                id="expand-context"
                aria-controls="agent-context-region"
                aria-expanded={contextOpen}
                label="Show context"
                onClick={() => toggleContext(true)}
              >
                <PanelRight />
              </IconButton>
            )}
          </div>
        </header>
        <div className="agent-scroll" ref={workScroll}>
          {isLead ? (
            <>
              <div className="thread-question">
                <span className="section-caption">Research question</span>
                <h2>{draft.question}</h2>
                <div className="lead-actions">
                  {configure}
                  <Button variant="ghost" onClick={notebook}>
                    <BookOpen />
                    Notebook
                  </Button>
                  {paper && (
                    <Button variant="ghost" onClick={paper}>
                      Paper trading
                    </Button>
                  )}
                  {run?.report && (
                    <Button
                      variant="ghost"
                      onClick={() => {
                        report.current?.scrollIntoView({ block: "start" });
                        report.current?.focus({ preventScroll: true });
                      }}
                    >
                      Jump to report
                    </Button>
                  )}
                </div>
              </div>
              {!run && (
                <ProjectInputs
                  project={draft.id}
                  connected={connected}
                  onAdded={() => setDataVersion((v) => v + 1)}
                />
              )}
              {thread.length > 0 && (
                <ol className="lead-thread" aria-label="Conversation with Lead">
                  {thread
                    .filter(
                      (m, i) =>
                        !(
                          i === 0 &&
                          m.role === "user" &&
                          m.text.trim() === draft.question.trim()
                        ),
                    )
                    .map((m, i) => (
                      <li key={m.at + ":" + i}>
                        <div className="thread-entry-head">
                          <span className="thread-person">
                            {m.role === "user" ? (
                              <MessageSquare />
                            ) : (
                              <RoleIcon role="pi" />
                            )}
                          </span>
                          <strong>{m.role === "user" ? "You" : "Lead"}</strong>
                          {m.at && <time>{displayTime(m.at)}</time>}
                        </div>
                        <p>{m.text}</p>
                      </li>
                    ))}
                </ol>
              )}
              {problem && <p className="task-diagnostic">{problem}</p>}
              {run && !thread.length && !problem && (
                <p className="pane-empty">
                  {lead?.progress ||
                    lead?.detail ||
                    "Waiting for the research plan."}
                </p>
              )}
              {run?.report && (
                <div className="thread-report" ref={report} tabIndex={-1}>
                  <Report
                    run={run}
                    select={evidence}
                    source={source}
                    openTask={selectAgent}
                    graph={graph}
                  />
                </div>
              )}
              {!run && !native && (
                <p className="pane-empty">
                  Open Sift on your desktop to run the research.
                </p>
              )}
            </>
          ) : node && run ? (
            <>
              <div className="agent-subheader">
                <div className="node-status">
                  <StatusDot status={tone(node.state)} />
                  {agentState(node)}
                  <span>·</span>
                  {labelRole(node.role)}
                  {node.interpretation && (
                    <>
                      <span aria-hidden="true">·</span>
                      {displayName(node.interpretation)}{" "}
                      {node.role === "replicator" ? "replication" : "analysis"}
                    </>
                  )}
                </div>
                {node.hypothesis && <h2>{node.hypothesis}</h2>}
                {description &&
                  (problem ||
                    !(review && node.findings?.includes(description))) &&
                  !/^(work saved|complete|done)[.!]?$/i.test(description) && (
                    <p className={problem ? "task-diagnostic" : undefined}>
                      {description}
                    </p>
                  )}
                {!runInactive && !terminal(node.state) && (
                  <div className="actions agent-actions">
                    {node.branch && (
                      <label className="sr-only-scope">
                        <span className="sr-only">Control scope</span>
                        <select
                          aria-label="Control scope"
                          value={scope}
                          onChange={(e) =>
                            setScope(e.target.value as typeof scope)
                          }
                        >
                          <option value="task">This task</option>
                          <option value="branch">Entire branch</option>
                        </select>
                      </label>
                    )}
                    {!decision && (
                      <Button
                        disabled={locked}
                        onClick={() =>
                          control(
                            node.state === "paused" ? "resume" : "pause",
                            node.id,
                            "",
                            scope,
                          )
                        }
                      >
                        {node.state === "paused" ? <Play /> : <Pause />}
                        {node.state === "paused" ? "Resume" : "Pause"}
                      </Button>
                    )}
                    <Button
                      onClick={() => setRedirect(!redirect)}
                      disabled={locked}
                    >
                      <MessageSquare />
                      Redirect
                    </Button>
                    <Button
                      onClick={() => control("stop", node.id, "", scope)}
                      disabled={locked}
                    >
                      <Square />
                      Stop {scope}
                    </Button>
                  </div>
                )}
              </div>
              {decision && (
                <section className="approval-block">
                  <h2>
                    {approval?.kind === "source_network"
                      ? "Public source request"
                      : "Approval needed"}
                  </h2>
                  <p>{approval?.description || node.detail}</p>
                  {approval?.requests?.length && (
                    <ul>
                      {approval.requests.map((r, i) => (
                        <li key={i}>
                          <code>{r.url}</code>
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="actions">
                    <Button
                      variant="primary"
                      disabled={locked}
                      onClick={() => control("approve", node.id)}
                    >
                      <Check />
                      {approval?.kind === "source_network"
                        ? "Approve request"
                        : "Approve this task"}
                    </Button>
                    {approval?.kind === "source_network" && (
                      <Button
                        disabled={locked}
                        onClick={() => control("decline", node.id)}
                      >
                        <X />
                        Decline
                      </Button>
                    )}
                  </div>
                </section>
              )}
              {!review &&
                !!node.findings?.filter((f) => f !== node.progress).length && (
                  <section className="agent-findings">
                    <h2>Findings</h2>
                    <ul>
                      {node.findings
                        .filter((f) => f !== node.progress)
                        .map((f, i) => (
                          <li key={i}>{f}</li>
                        ))}
                    </ul>
                  </section>
                )}
              {discovery && (
                <section className="agent-sources">
                  <h2>
                    {node.role === "literature"
                      ? "References"
                      : "Source candidates"}
                  </h2>
                  <SourceRows sources={sources} open={source} />
                  <h2>Search history</h2>
                  <Entries
                    events={events.filter((e) =>
                      /source|search|candidate|fetch|acqui|approval/.test(
                        e.kind,
                      ),
                    )}
                    error={error}
                    full={() => full(node.id)}
                  />
                </section>
              )}
              {review && (
                <section className="review-thread">
                  <h2>
                    {node.role === "replicator"
                      ? "Replication thread"
                      : "Review thread"}
                  </h2>
                  {verdict(node, events) && (
                    <strong className="review-verdict">
                      {verdict(node, events)}
                    </strong>
                  )}
                  {(node.findings ?? []).map((finding, i) => (
                    <p key={i}>{finding}</p>
                  ))}
                  {Array.from(
                    new Map(related.map((e) => [e.cell, e])).values(),
                  ).map((e) => (
                    <button
                      className="text-control reviewed-cell"
                      key={e.cell}
                      onClick={() => cell(e)}
                    >
                      <BookOpen />
                      Open reviewed cell<span>{e.cell.slice(0, 8)}</span>
                      <ArrowUpRight />
                    </button>
                  ))}
                  {!related.length &&
                    run.nodes
                      .filter(
                        (n) =>
                          n.notebook &&
                          (node.reviewed_node === n.id ||
                            node.deps.includes(n.id)),
                      )
                      .map((n) => (
                        <button
                          className="text-control"
                          key={n.id}
                          onClick={() => selectAgent(n.id)}
                        >
                          <BookOpen />
                          {n.label} notebook
                          <ArrowUpRight />
                        </button>
                      ))}
                  <details className="raw-review">
                    <summary>Review activity</summary>
                    <Entries
                      events={events}
                      error={error}
                      full={() => full(node.id)}
                    />
                  </details>
                </section>
              )}
              {node.notebook && (
                <NodeNotebook
                  key={node.id}
                  inline
                  refresh={events.at(-1)?.seq ?? 0}
                  base={base}
                  node={node.id}
                  close={() => {}}
                />
              )}
              {!discovery && !review && !node.notebook && (
                <p className="pane-empty">
                  The notebook appears when this agent saves its first cell.
                </p>
              )}
            </>
          ) : null}
        </div>
        {canSteer && (isLead || redirect) && (
          <Steering
            label={isLead ? "Message Lead" : "Direction"}
            value={direction}
            setValue={setDirection}
            disabled={locked}
            send={() =>
              control(
                "redirect",
                node?.id ?? "plan",
                direction.trim(),
                isLead ? "task" : scope,
              )
            }
          />
        )}
      </section>
      {contextOpen &&
        (compact ? (
          <Dialog
            open
            title="Agent context"
            className="context-dialog"
            onOpenChange={setContextOpen}
          >
            <div id="agent-context-region">{context}</div>
          </Dialog>
        ) : (
          <aside
            ref={contextScroll}
            id="agent-context-region"
            className="research-context"
            aria-label="Research context"
          >
            {context}
          </aside>
        ))}
    </section>
  );
}
