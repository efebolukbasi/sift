import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent,
} from "react";
import { motion, useReducedMotion } from "framer-motion";
import { ChevronRight, GitBranch } from "lucide-react";
import { RoleIcon } from "./ResearchGraph";
import { StatusDot } from "./ui";
import {
  displayName,
  labelRole,
  exactMoney,
  taskProblem,
  tone,
  type Research,
  type ResearchNode,
} from "./researchTypes";
const onHash = (fn: () => void) => {
  window.addEventListener("hashchange", fn);
  return () => window.removeEventListener("hashchange", fn);
};
export const useSelectedAgent = () =>
  useSyncExternalStore(
    onHash,
    () => new URLSearchParams(location.hash.slice(1)).get("agent") ?? "",
  );
export function selectAgent(id: string) {
  const params = new URLSearchParams(location.hash.slice(1));
  params.set("agent", id);
  location.hash = params.toString();
}
export function leadNode(run: Research | null) {
  return (
    run?.nodes.find((n) => n.id === "plan") ??
    run?.nodes.find((n) => n.role === "pi") ??
    run?.nodes[0]
  );
}
export const nodeName = (node: ResearchNode, lead?: string) =>
  node.id === lead ? "Lead" : node.label;
export function agentState(n: ResearchNode) {
  if (n.state === "complete" || n.state === "completed") return "Done";
  if (n.state === "approval") return "Needs approval";
  if (
    n.state === "running" &&
    /kernel|execut|cell/i.test(n.progress ?? n.detail)
  )
    return "Running code";
  if (n.state === "running") return "Thinking";
  if (n.state === "pending" && n.role === "critic") return "Awaiting review";
  return displayName(n.state);
}
export function AgentTree({
  run,
  onSelect,
}: {
  run: Research | null;
  onSelect: () => void;
}) {
  const selected = useSelectedAgent(),
    root = leadNode(run),
    current = run?.nodes.some((n) => n.id === selected)
      ? selected
      : root?.id || "plan",
    reduced = useReducedMotion();
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});
  const [focusId, setFocusId] = useState("");
  const container = useRef<HTMLDivElement>(null);
  const { children, parents, costs } = useMemo(() => {
    const children = new Map<string, ResearchNode[]>(),
      parents = new Map<string, string>(),
      costs = new Map<
        string,
        { spent: number; reserved: number; unconfirmed: number }
      >();
    const nodes = run?.nodes ?? [],
      indexed = new Map(nodes.map((n) => [n.id, n]));
    for (const n of nodes) {
      if (n.id === root?.id) continue;
      const explicit = n.parent && indexed.has(n.parent) ? n.parent : null;
      const dependency = n.branch
        ? n.deps.find(
            (id) => indexed.get(id)?.branch === n.branch && id !== n.id,
          )
        : null;
      const parent = explicit ?? dependency ?? root?.id;
      if (!parent) continue;
      let ancestor: string | undefined = parent;
      let cycle = false;
      while (ancestor) {
        if (ancestor === n.id) {
          cycle = true;
          break;
        }
        ancestor = parents.get(ancestor);
      }
      const safe = cycle ? root!.id : parent;
      parents.set(n.id, safe);
      children.set(safe, [...(children.get(safe) ?? []), n]);
    }
    for (const c of run?.calls ?? []) {
      const totals = costs.get(c.node) ?? {
        spent: 0,
        reserved: 0,
        unconfirmed: 0,
      };
      if (c.status === "billed") totals.spent += c.cost;
      if (c.status === "reserved") totals.reserved += c.maximum;
      if (c.status === "unconfirmed") totals.unconfirmed += c.cost;
      costs.set(c.node, totals);
    }
    return { children, parents, costs };
  }, [run?.nodes, run?.calls, root?.id]);
  const path = new Set([current]);
  for (let p = parents.get(current); p && !path.has(p); p = parents.get(p))
    path.add(p);
  const expanded = (n: ResearchNode) =>
    overrides[n.id] ??
    (!["pruned", "killed", "rejected", "failed", "error"].includes(n.state) ||
      path.has(n.id));
  let tabStop = run?.nodes.some((n) => n.id === focusId) ? focusId : current;
  for (
    let parent = parents.get(tabStop);
    parent;
    parent = parents.get(parent)
  ) {
    const ancestor = run?.nodes.find((n) => n.id === parent);
    if (ancestor && !expanded(ancestor)) tabStop = parent;
  }
  useEffect(() => {
    setFocusId(current);
  }, [current]);
  useEffect(() => {
    setOverrides({});
  }, [run?.id]);
  function pick(id: string) {
    selectAgent(id);
    window.dispatchEvent(new Event("sift:agent-picked"));
    onSelect();
  }
  function keys(
    e: KeyboardEvent<HTMLButtonElement>,
    n: ResearchNode,
    open: boolean,
    has: boolean,
  ) {
    const visible = Array.from(
        container.current?.querySelectorAll<HTMLButtonElement>(
          "[role=treeitem]",
        ) ?? [],
      ),
      idx = visible.indexOf(e.currentTarget);
    let next: HTMLButtonElement | undefined;
    if (e.key === "ArrowDown") next = visible[idx + 1];
    else if (e.key === "ArrowUp") next = visible[idx - 1];
    else if (e.key === "Home") next = visible[0];
    else if (e.key === "End") next = visible.at(-1);
    else if (e.key === "ArrowLeft") {
      if (has && open) setOverrides((v) => ({ ...v, [n.id]: false }));
      else next = visible.find((b) => b.dataset.agent === parents.get(n.id));
    } else if (e.key === "ArrowRight") {
      if (has && !open) setOverrides((v) => ({ ...v, [n.id]: true }));
      else if (has) next = visible[idx + 1];
    } else return;
    e.preventDefault();
    next?.focus();
  }
  function row(n: ResearchNode, depth: number): React.ReactNode {
    const kids = children.get(n.id) ?? [],
      quiet = ["pruned", "killed", "rejected", "failed", "error"].includes(
        n.state,
      ),
      open = expanded(n),
      active = n.id === current,
      following =
        n.id === root?.id &&
        ["complete", "completed"].includes(n.state) &&
        run?.state === "running",
      visibleState = following ? "Following agents" : agentState(n),
      problem = taskProblem(n),
      latest = problem || n.findings?.at(-1) || n.progress || n.detail,
      summary = /^(?:work saved|done|complete|completed)[.!]?$/i.test(
        latest?.trim() ?? "",
      )
        ? ""
        : latest;
    const totals = costs.get(n.id),
      spent = exactMoney(totals?.spent ?? 0),
      held = [
        totals?.reserved ? exactMoney(totals.reserved) + " reserved" : "",
        totals?.unconfirmed
          ? exactMoney(totals.unconfirmed) + " unconfirmed"
          : "",
      ]
        .filter(Boolean)
        .join(" · ");
    return (
      <motion.li
        key={n.id}
        role="none"
        initial={reduced ? false : { opacity: 0, y: -4 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.16 }}
        className={[
          "agent-limb",
          path.has(n.id) ? "in-path" : "",
          "state-" + n.state,
        ].join(" ")}
      >
        <div
          className={
            "tree-row" + (active ? " chosen" : "") + (quiet ? " quiet" : "")
          }
        >
          {kids.length > 0 && (
            <button
              className="tree-twisty"
              type="button"
              tabIndex={-1}
              aria-label={
                (open ? "Collapse " : "Expand ") + nodeName(n, root?.id)
              }
              aria-expanded={open}
              onClick={() => setOverrides((v) => ({ ...v, [n.id]: !open }))}
            >
              <ChevronRight />
            </button>
          )}
          <button
            type="button"
            role="treeitem"
            aria-level={depth}
            aria-selected={active}
            aria-expanded={kids.length ? open : undefined}
            tabIndex={tabStop === n.id ? 0 : -1}
            onFocus={() => setFocusId(n.id)}
            aria-label={[
              labelRole(n.role),
              nodeName(n, root?.id),
              visibleState,
              spent + " confirmed",
              ...(held ? [held] : []),
            ]
              .filter((v, i, a) => a.indexOf(v) === i)
              .join(", ")}
            aria-describedby={summary ? "agent-finding-" + n.id : undefined}
            data-agent={n.id}
            onKeyDown={(e) => keys(e, n, open, !!kids.length)}
            onClick={() => pick(n.id)}
            className="agent-row"
          >
            <span className="agent-name">
              <RoleIcon role={n.role} />
              <strong title={nodeName(n, root?.id)}>
                {nodeName(n, root?.id)}
              </strong>
            </span>
            <span className="agent-stats">
              <StatusDot status={tone(following ? "running" : n.state)} />
              {visibleState}
              <span
                className="agent-cost"
                title={"Confirmed model spend for " + nodeName(n, root?.id)}
              >
                {spent}
              </span>
            </span>
            {summary && (
              <span
                className={
                  problem ? "agent-finding agent-problem" : "agent-finding"
                }
                id={"agent-finding-" + n.id}
                title={summary}
              >
                {summary}
              </span>
            )}
            {held && <span className="agent-holds">{held}</span>}
          </button>
        </div>
        {open && kids.length > 0 && (
          <ul role="group">{kids.map((k) => row(k, depth + 1))}</ul>
        )}
      </motion.li>
    );
  }
  return (
    <div ref={container} className="tree-navigation">
      <div className="tree-heading">
        <GitBranch />
        <h2>Agents</h2>
        {run && <span>{run.nodes.length}</span>}
      </div>
      <ul role="tree" aria-label="Research agents">
        {root ? (
          row(root, 1)
        ) : (
          <li role="none">
            <button
              type="button"
              role="treeitem"
              aria-selected="true"
              className="agent-row tree-idle"
              onClick={() => pick("plan")}
            >
              <span className="agent-name">
                <RoleIcon role="pi" />
                <strong>Lead</strong>
              </span>
              <span className="agent-stats">
                <StatusDot />
                Ready
              </span>
            </button>
          </li>
        )}
      </ul>
    </div>
  );
}
