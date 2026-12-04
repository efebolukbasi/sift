import { useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  CheckCheck,
  Database,
  FileText,
  FlaskConical,
  GitBranch,
  ListTree,
  Microscope,
  ScanSearch,
} from "lucide-react";
import { StatusDot } from "./ui";
import {
  displayName,
  labelRole,
  tone,
  type ResearchNode,
} from "./researchTypes";

const icons: Record<string, typeof GitBranch> = {
  pi: ListTree,
  branch: GitBranch,
  critic: ScanSearch,
  replicator: CheckCheck,
  synthesizer: FileText,
  prep: Database,
  data: Database,
  discovery: Database,
  literature: ScanSearch,
};
export const RoleIcon = ({ role }: { role: string }) => {
  const Icon = icons[role] ?? FlaskConical;
  return <Icon aria-hidden="true" />;
};

function layers(nodes: ResearchNode[]) {
  const ranks = new Map<string, number>(),
    byId = new Map(nodes.map((n) => [n.id, n]));
  function rank(id: string, visiting: Set<string>): number {
    const known = ranks.get(id);
    if (known !== undefined) return known;
    const node = byId.get(id);
    if (!node || visiting.has(id)) return 0;
    const path = new Set(visiting).add(id),
      parents = node.deps.filter((dep) => byId.has(dep));
    const depth = parents.length
      ? 1 + Math.max(...parents.map((dep) => rank(dep, path)))
      : 0;
    ranks.set(id, depth);
    return depth;
  }
  const rows: ResearchNode[][] = [];
  for (const n of nodes) {
    const depth = rank(n.id, new Set());
    (rows[depth] ??= []).push(n);
  }
  return rows.filter(Boolean);
}

export function Graph({
  nodes,
  selected,
  select,
}: {
  nodes: ResearchNode[];
  selected: string;
  select: (id: string) => void;
}) {
  const board = useRef<HTMLDivElement>(null),
    viewport = useRef<HTMLDivElement>(null),
    lastCentered = useRef("");
  const structure = JSON.stringify(
    nodes.map((n) => [n.id, n.deps, n.label, n.role]),
  );
  const rows = useMemo(() => layers(nodes), [nodes]);
  const [paths, setPaths] = useState<
    { key: string; from: string; to: string; d: string }[]
  >([]);
  useLayoutEffect(() => {
    const container = board.current;
    if (!container) return;
    function measure() {
      if (!container) return;
      const outer = container.getBoundingClientRect();
      const rects = new Map(
        Array.from(
          container.querySelectorAll<HTMLButtonElement>("[data-task]"),
        ).map((el) => [el.dataset.task, el.getBoundingClientRect()]),
      );
      const result = [];
      for (const n of nodes) {
        const end = rects.get(n.id);
        if (!end) continue;
        for (const dep of n.deps) {
          const start = rects.get(dep);
          if (!start) continue;
          const x = start.left + start.width / 2 - outer.left,
            y = start.bottom - outer.top;
          const tx = end.left + end.width / 2 - outer.left,
            ty = end.top - outer.top,
            mid = (y + ty) / 2;
          result.push({
            key: dep + ":" + n.id,
            from: dep,
            to: n.id,
            d: `M ${x} ${y} C ${x} ${mid}, ${tx} ${mid}, ${tx} ${ty}`,
          });
        }
      }
      setPaths(result);
    }
    const ro = new ResizeObserver(measure);
    ro.observe(container);
    for (const el of container.querySelectorAll("[data-task]")) ro.observe(el);
    measure();
    return () => ro.disconnect();
  }, [structure]);
  useLayoutEffect(() => {
    const area = viewport.current,
      canvas = board.current;
    if (!area || !canvas || !selected || lastCentered.current === selected)
      return;
    const el = Array.from(
      canvas.querySelectorAll<HTMLButtonElement>("[data-task]"),
    ).find((t) => t.dataset.task === selected);
    if (!el) return;
    const boundary = area.getBoundingClientRect(),
      box = el.getBoundingClientRect();
    if (box.left < boundary.left || box.right > boundary.right)
      area.scrollLeft +=
        box.left - boundary.left - (area.clientWidth - box.width) / 2;
    if (box.top < boundary.top || box.bottom > boundary.bottom)
      area.scrollTop +=
        box.top - boundary.top - (area.clientHeight - box.height) / 2;
    lastCentered.current = selected;
  }, [selected, structure]);
  return (
    <div className="graph-viewport" ref={viewport}>
      <div
        className="graph-canvas"
        ref={board}
        role="group"
        aria-label="Task dependency graph"
      >
        <svg className="graph-edges" aria-hidden="true">
          {paths.map((p) => (
            <path
              key={p.key}
              d={p.d}
              className={
                p.from === selected || p.to === selected ? "edge-linked" : ""
              }
            />
          ))}
        </svg>
        {rows.map((row, i) => (
          <div className="node-level" key={i}>
            {row.map((n) => (
              <button
                type="button"
                data-task={n.id}
                key={n.id}
                aria-label={
                  labelRole(n.role) +
                  " " +
                  n.label +
                  " · " +
                  displayName(n.state)
                }
                title={labelRole(n.role) + " · " + displayName(n.state)}
                aria-pressed={selected === n.id}
                onClick={() => select(n.id)}
                className="task-node"
              >
                <strong className="node-title">
                  <RoleIcon role={n.role} />
                  {n.label}
                </strong>
                <span className="node-status">
                  <StatusDot status={tone(n.state)} />
                  {displayName(n.state)}
                </span>
              </button>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
export function ResearchIntro({ sample }: { sample: boolean }) {
  return (
    <div className="research-intro">
      <div className="research-intro-icon">
        <Microscope aria-hidden="true" />
      </div>
      <h3>{sample ? "Five hypotheses, one holdout" : "Plan a research run"}</h3>
      <p>
        {sample
          ? "The investigator assigns independent strategy tests. A critic reviews their evidence before replication and the final holdout."
          : "The investigator plans the work. Branch agents test hypotheses in separate notebooks and the reviewer checks the evidence."}
      </p>
      {sample && (
        <ul className="hypotheses">
          {[
            "Favorite–longshot bias",
            "Mean reversion",
            "Momentum near resolution",
            "Calibration vs. base rates",
            "Cross-market arbitrage",
          ].map((v) => (
            <li key={v}>
              <GitBranch />
              {v}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
