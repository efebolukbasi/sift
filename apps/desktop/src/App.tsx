import { AgentTree } from "./AgentTree";
import { ResearchHome, type Attachments } from "./ResearchHome";
import "./workbench.css";
import { ResearchPage } from "./Research";
import { marketProject } from "./researchTypes";
import { LiveActivity, LiveNotebook } from "./Live";
import { api, message, native, uploadProjectInput } from "./native";
import { useExperiment } from "./useExperiment";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import {
  AnimatePresence,
  MotionConfig,
  motion,
  useReducedMotion,
} from "framer-motion";
import { Command } from "cmdk";
import {
  Activity as ActivityIcon,
  ArrowDownToLine,
  BookOpen,
  Check,
  ChevronRight,
  Columns2,
  FileCode2,
  Folder,
  FolderPlus,
  GitCompareArrows,
  Home,
  LayoutGrid,
  PanelLeft,
  PanelRight,
  Plus,
  Pause,
  Play,
  Square,
  Search,
  Settings2,
  Terminal,
  ChevronsUpDown,
  X,
} from "lucide-react";
import { invoke, isTauri } from "@tauri-apps/api/core";
import {
  branches,
  downloadNotebook,
  readDrafts,
  type Branch,
  type Draft,
} from "./data";
import {
  Activity,
  Compare,
  Gallery,
  initialReplay,
  Notebook,
  Overview,
  Provenance,
  Settings,
  type Replay,
} from "./Workspace";
import {
  Button,
  Dialog,
  Drawer,
  IconButton,
  Mark,
  StatusDot,
  TooltipProvider,
  spring,
} from "./ui";
import { ResizeHandle } from "./resize";
function subscribeRoute(callback: () => void) {
  window.addEventListener("popstate", callback);
  return () => window.removeEventListener("popstate", callback);
}
const pathname = () => window.location.pathname.replace(/\/$/, "") || "/";
function go(path: string) {
  if (pathname() !== path || window.location.hash) {
    history.pushState(null, "", path);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }
}
function useNarrow(px: number) {
  const [n, setN] = useState(() => window.innerWidth < px);
  useEffect(() => {
    const q = matchMedia(`(max-width: ${px - 1}px)`);
    const check = () => setN(q.matches);
    q.addEventListener("change", check);
    check();
    return () => q.removeEventListener("change", check);
  }, [px]);
  return n;
}
function useEngine() {
  const [value, set] = useState(isTauri() ? "starting" : "browser");
  useEffect(() => {
    if (!isTauri()) return;
    let alive = true;
    async function check() {
      try {
        const status = await invoke<string>("engine_status");
        if (alive) set(status);
      } catch {
        if (alive) set("offline");
      }
    }
    void check();
    const timer = setInterval(check, 4000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);
  return value;
}
type Action = {
  name: string;
  run: () => void;
  icon: typeof Home;
  group?: string;
};
function Palette({
  open,
  close,
  actions,
}: {
  open: boolean;
  close: () => void;
  actions: Action[];
}) {
  const [search, setSearch] = useState("");
  const chosen = useRef<(() => void) | null>(null);
  useEffect(() => {
    if (!open) setSearch("");
  }, [open]);
  return (
    <Dialog
      open={open}
      onOpenChange={(v) => !v && close()}
      afterClose={() => {
        const run = chosen.current;
        chosen.current = null;
        if (run) requestAnimationFrame(run);
      }}
      title="Search commands"
      className="palette"
    >
      <Command loop label="Workspace commands">
        <div className="command-search">
          <Search />
          <Command.Input
            value={search}
            onValueChange={setSearch}
            placeholder="Search commands…"
            aria-label="Search commands"
          />
        </div>
        <Command.List className="commands-list">
          <Command.Empty>No matching commands.</Command.Empty>
          {[...new Set(actions.map((a) => a.group ?? "Workspace"))].map(
            (group) => (
              <Command.Group heading={group} key={group}>
                {actions
                  .filter((a) => (a.group ?? "Workspace") === group)
                  .map((a) => (
                    <Command.Item
                      key={a.name}
                      value={a.name}
                      onSelect={() => {
                        chosen.current = a.run;
                        close();
                      }}
                    >
                      <a.icon />
                      {a.name}
                    </Command.Item>
                  ))}
              </Command.Group>
            ),
          )}
        </Command.List>
        <div className="palette-keys">
          <span>
            <kbd>↑</kbd>
            <kbd>↓</kbd> Navigate
          </span>
          <span>
            <kbd>↵</kbd> Open
          </span>
          <span>
            <kbd>esc</kbd> Close
          </span>
        </div>
      </Command>
    </Dialog>
  );
}
function PanelPresence({
  floating,
  children,
}: {
  floating: boolean;
  children: ReactNode;
}) {
  return floating ? (
    <>{children}</>
  ) : (
    <AnimatePresence initial={false}>{children}</AnimatePresence>
  );
}
function Shell() {
  const route = useSyncExternalStore(subscribeRoute, pathname),
    engine = useEngine(),
    reduced = useReducedMotion(),
    tight = useNarrow(1120),
    mobile = useNarrow(800);
  const [drafts, setDrafts] = useState(readDrafts),
    [switcher, setSwitcher] = useState(false),
    [palette, setPalette] = useState(false),
    [source, setSource] = useState<Branch | null>(null),
    [notice, setNotice] = useState(""),
    [tab, setTab] = useState("notebook"),
    [expanded, setExpanded] = useState(true);
  const [sidebar, setSidebar] = useState(!mobile),
    [right, setRight] = useState(!tight),
    [leftWidth, setLeftWidth] = useState(224),
    [rightWidth, setRightWidth] = useState(336);
  const [replay, setReplay] = useState(initialReplay),
    timer = useRef(0);
  const book = route.startsWith("/notebook/") || route === "/commands",
    branch = branches.find((b) => b.id === route.split("/")[2]) ?? branches[0];
  const draft = drafts.find((d) => route === "/projects/" + d.id);
  const researchDraft = [marketProject, ...drafts].find(
    (d) => route === "/research/" + d.id,
  );
  const lab = useExperiment(researchDraft ?? draft, engine);
  const sample = book || route === "/overview" || route === "/compare";
  const openBranch = (b: Branch) => go("/notebook/" + b.id);
  const notify = useCallback((m: string) => {
    clearTimeout(timer.current);
    setNotice(m);
    timer.current = window.setTimeout(() => setNotice(""), 3200);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    setRight(!tight);
  }, [tight]);
  useEffect(() => {
    setSidebar(!mobile);
  }, [mobile]);
  useEffect(() => {
    setReplay(initialReplay);
    setTab("notebook");
    setExpanded(true);
    if (mobile) setSidebar(false);
    setSource(null);
    setPalette(route === "/commands");
  }, [route, mobile]);
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      }
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [mobile, tight]);
  useEffect(() => {
    if (replay.mode !== "playing") return;
    const id = setTimeout(() => {
      if (replay.count >= branch.cells.length + 3) {
        setReplay(initialReplay);
        notify("Example replay complete");
      } else setReplay((p) => ({ ...p, count: p.count + 1 }));
    }, 760);
    return () => clearTimeout(id);
  }, [replay, branch, notify]);
  const control = (what: "toggle" | "stop") => {
    if (what === "stop") {
      setReplay(initialReplay);
      notify("Replay stopped");
      return;
    }
    setReplay((p) =>
      p.mode === "playing"
        ? { ...p, mode: "paused" }
        : { mode: "playing", count: p.mode === "paused" ? p.count : 1 },
    );
  };
  function newResearch(starter = false) {
    go(starter ? "/new/sensor" : "/");
    setSwitcher(false);
    if (mobile) setSidebar(false);
    requestAnimationFrame(() =>
      document.getElementById("home-question")?.focus(),
    );
  }
  function openProject(d: Draft) {
    go("/research/" + d.id);
    setSwitcher(false);
  }
  async function save(d: Draft, attachments: Attachments) {
    if (native) {
      await api("/projects", d);
      for (const f of attachments.files) await uploadProjectInput(d.id, f);
      for (const url of attachments.urls)
        await api("/projects/" + d.id + "/sources", { url });
    }
    const next = [d, ...readDrafts().filter((old) => old.id !== d.id)];
    localStorage.setItem("sift.projects.v1", JSON.stringify(next));
    setDrafts(next);
    openProject(d);
  }
  useEffect(() => {
    if (!native || engine !== "ready") return;
    let active = true;
    void api<{ projects: Draft[] }>("/projects")
      .then((result) => {
        if (active && Array.isArray(result.projects)) {
          const merged = new Map(readDrafts().map((p) => [p.id, p]));
          for (const p of result.projects)
            if (p.id !== marketProject.id) merged.set(p.id, p);
          const ordered = [...merged.values()];
          setDrafts(ordered);
          try {
            localStorage.setItem("sift.projects.v1", JSON.stringify(ordered));
          } catch {
            /* Existing projects remain reachable in this session. */
          }
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [engine]);
  useEffect(() => {
    const sync = (e: StorageEvent) => {
      if (e.key === "sift.projects.v1") setDrafts(readDrafts());
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);
  const actions: Action[] = [
    {
      name: "Prediction market strategies",
      icon: GitCompareArrows,
      run: () => go("/research/" + marketProject.id),
    },
    { name: "New research", icon: FolderPlus, run: () => newResearch() },
    { name: "Switch project", icon: Folder, run: () => setSwitcher(true) },
    { name: "Branch overview", icon: LayoutGrid, run: () => go("/overview") },
    {
      name: "Compare branches",
      icon: GitCompareArrows,
      run: () => go("/compare"),
    },
    {
      name: "Open example notebook",
      icon: BookOpen,
      run: () => openBranch(branches[0]),
    },
    { name: "Provider settings", icon: Settings2, run: () => go("/settings") },
    {
      name: "Toggle sidebar",
      icon: PanelLeft,
      run: () => setSidebar((v) => !v),
    },
    { name: "Workspace home", icon: Home, run: () => go("/") },
    ...branches.map((b) => ({
      name: b.title,
      icon: FileCode2,
      group: "Branches",
      run: () => openBranch(b),
    })),
    ...drafts.map((d) => ({
      name: d.name + " · Project",
      icon: Folder,
      group: "Projects",
      run: () => void openProject(d),
    })),
    {
      name: "Interface library",
      icon: Columns2,
      run: () => go("/dev/ui"),
      group: "Developer",
    },
  ];
  if (draft)
    actions.push({
      name: "Open research graph",
      group: "Project",
      icon: GitCompareArrows,
      run: () => go("/research/" + draft.id),
    });
  if (researchDraft && researchDraft.id !== marketProject.id)
    actions.push({
      name: "Open project notebook",
      group: "Project",
      icon: BookOpen,
      run: () => go("/projects/" + researchDraft.id),
    });
  const agentActive =
    !!draft &&
    !!lab.snapshot &&
    ["running", "paused"].includes(lab.snapshot.state);
  const pauseAction = lab.snapshot?.state === "paused" ? "resume" : "pause";
  const compactControl = (act: string) => {
    if (draft && lab.connected)
      void api("/projects/" + draft.id + "/control/" + act, {}).catch((e) =>
        notify(message(e)),
      );
  };
  function focusSteering() {
    setRight(true);
    let frames = 0;
    function focus() {
      const el = document.getElementById("steer");
      if (el) {
        el.focus();
      } else if (++frames < 30) requestAnimationFrame(focus);
    }
    requestAnimationFrame(focus);
  }
  if (agentActive && lab.connected)
    actions.push(
      {
        name: pauseAction === "pause" ? "Pause agent" : "Resume agent",
        icon: Pause,
        group: "Experiment",
        run: () => compactControl(pauseAction),
      },
      {
        name: "Stop agent",
        icon: Square,
        group: "Experiment",
        run: () => compactControl("stop"),
      },
      {
        name: "Steer agent",
        icon: Terminal,
        group: "Experiment",
        run: focusSteering,
      },
    );
  if (draft) {
    actions.push({
      name: "Toggle activity",
      group: "Experiment",
      icon: PanelRight,
      run: () => setRight((v) => !v),
    });
  }
  if (palette)
    for (const el of document.querySelectorAll<HTMLElement>(
      "[data-command]:not(:disabled)",
    )) {
      actions.push({
        name: el.dataset.command!,
        group: draft ? "Experiment" : "Providers",
        icon: Terminal,
        run: () => {
          el.focus();
          if (el.tagName !== "INPUT") el.click();
        },
      });
    }
  if (book)
    actions.push(
      {
        name: "Toggle activity",
        icon: PanelRight,
        group: "Notebook",
        run: () => setRight((v) => !v),
      },
      {
        name: "View output source",
        icon: FileCode2,
        group: "Notebook",
        run: () => setSource(branch),
      },
      {
        name: "Download notebook",
        icon: ArrowDownToLine,
        group: "Notebook",
        run: () => downloadNotebook(branch),
      },
      {
        name: "Toggle output",
        icon: ActivityIcon,
        group: "Notebook",
        run: () => setExpanded((v) => !v),
      },
      {
        name: tab === "outputs" ? "Show notebook" : "Show outputs",
        icon: Terminal,
        group: "Notebook",
        run: () => setTab(tab === "outputs" ? "notebook" : "outputs"),
      },
      {
        name:
          replay.mode === "playing"
            ? "Pause replay"
            : replay.mode === "paused"
              ? "Resume replay"
              : "Replay activity",
        icon: ActivityIcon,
        group: "Notebook",
        run: () => control("toggle"),
      },
      ...(replay.mode !== "idle"
        ? [
            {
              name: "Stop replay",
              icon: ActivityIcon,
              group: "Notebook",
              run: () => control("stop"),
            },
          ]
        : []),
    );
  const nav = (
    label: string,
    Icon: typeof Home,
    path: string,
    active: boolean,
  ) => (
    <button
      className={"nav " + (active ? "selected" : "")}
      aria-current={active ? "page" : undefined}
      onClick={() => go(path)}
    >
      <Icon />
      {label}
    </button>
  );
  const engineText: Record<string, string> = {
    ready: "Engine ready",
    starting: "Starting engine",
    offline: "Engine offline",
    browser: "Local workspace",
  };
  const closePalette = () => {
    setPalette(false);
    if (route === "/commands") openBranch(branch);
  };
  const currentProject = researchDraft ?? draft;
  const isHome = route === "/" || route === "/new/sensor";
  const panelSpring = reduced ? { duration: 0 } : spring;
  return (
    <div className="app">
      <header className="bar" data-tauri-drag-region>
        <div className="brand-zone" data-tauri-drag-region>
          <span className="traffic-space" aria-hidden="true" />
          <Mark />
          <strong>Sift</strong>
          <IconButton
            id="toggle-sidebar"
            aria-expanded={sidebar}
            aria-controls="sidebar"
            label={sidebar ? "Collapse sidebar" : "Open sidebar"}
            onClick={() => setSidebar(!sidebar)}
          >
            <PanelLeft />
          </IconButton>
        </div>
        <div className="crumb" data-tauri-drag-region>
          <span>Workspace</span>
          <ChevronRight />
          {sample
            ? "Signal recovery"
            : (researchDraft?.name ??
              draft?.name ??
              (route === "/settings"
                ? "Settings"
                : route === "/dev/ui"
                  ? "Interface library"
                  : "Home"))}
        </div>
        <div className="bar-end">
          {agentActive && !right && (
            <div className="actions compact-agent-controls">
              <Button
                disabled={!lab.connected}
                onClick={() => compactControl(pauseAction)}
              >
                {pauseAction === "pause" ? <Pause /> : <Play />}
                {pauseAction === "pause" ? "Pause" : "Resume"}
              </Button>
              <Button
                disabled={!lab.connected}
                onClick={() => compactControl("stop")}
              >
                <Square />
                Stop
              </Button>
            </div>
          )}
          <button className="command-trigger" onClick={() => setPalette(true)}>
            <Search />
            <span>Commands</span>
            <kbd>{/Mac/.test(navigator.platform) ? "⌘" : "Ctrl"} K</kbd>
          </button>
          {(book || draft) && (
            <IconButton
              id="toggle-activity"
              label={right ? "Hide activity" : "Show activity"}
              onClick={() => setRight(!right)}
            >
              <PanelRight />
            </IconButton>
          )}
        </div>
      </header>
      <div className="workspace">
        <PanelPresence floating={mobile}>
          {sidebar && (
            <Drawer
              active={mobile}
              title="Workspace navigation"
              close={() => setSidebar(false)}
              trigger="#toggle-sidebar"
            >
              <motion.aside
                id="sidebar"
                aria-label="Workspace navigation"
                className={"sidebar tree-sidebar" + (mobile ? " floating" : "")}
                initial={{ width: reduced ? leftWidth : 0, opacity: 0 }}
                animate={{
                  width: researchDraft ? leftWidth + 60 : leftWidth,
                  opacity: 1,
                }}
                exit={{ width: reduced ? leftWidth : 0, opacity: 0 }}
                transition={panelSpring}
              >
                {mobile && (
                  <button
                    type="button"
                    className="icon-button"
                    aria-label="Close sidebar drawer"
                    onClick={() => setSidebar(false)}
                  >
                    <X />
                  </button>
                )}
                <div className="sidebar-body">
                  <button
                    className="project-switcher"
                    onClick={() => setSwitcher(true)}
                  >
                    <Folder />
                    <span>{currentProject?.name ?? "Projects"}</span>
                    <ChevronsUpDown />
                  </button>
                  <Button
                    className="new-research-button"
                    onClick={() => newResearch()}
                  >
                    <Plus />
                    New research
                  </Button>
                  {researchDraft && (
                    <AgentTree
                      run={lab.snapshot?.research ?? null}
                      onSelect={() => {
                        if (mobile) setSidebar(false);
                      }}
                    />
                  )}
                  <details
                    className="example-nav"
                    key={
                      sample || researchDraft?.id === marketProject.id
                        ? "active"
                        : "closed"
                    }
                    open={sample || researchDraft?.id === marketProject.id}
                  >
                    <summary>
                      <ChevronRight /> Examples
                    </summary>
                    <button
                      className="nav sample-project"
                      onClick={() => newResearch(true)}
                    >
                      <BookOpen />
                      <span>Sensor study</span>
                    </button>
                    <button
                      className={
                        "nav sample-project " +
                        (researchDraft?.id === marketProject.id
                          ? "selected"
                          : "")
                      }
                      aria-current={
                        researchDraft?.id === marketProject.id
                          ? "page"
                          : undefined
                      }
                      onClick={() => go("/research/" + marketProject.id)}
                      title="Prediction market strategies"
                    >
                      <GitCompareArrows />
                      <span>Prediction market strategies</span>
                    </button>
                    <button
                      className="nav project-title"
                      onClick={() => go("/overview")}
                    >
                      <Folder />
                      <span>Signal recovery</span>
                    </button>
                    {sample && (
                      <nav className="branches" aria-label="Example branches">
                        {" "}
                        {nav(
                          "Overview",
                          LayoutGrid,
                          "/overview",
                          route === "/overview",
                        )}
                        {nav(
                          "Compare",
                          GitCompareArrows,
                          "/compare",
                          route === "/compare",
                        )}
                        {branches.map((b) => (
                          <button
                            key={b.id}
                            className={
                              "nav " +
                              (book && b.id === branch.id ? "selected" : "")
                            }
                            onClick={() => openBranch(b)}
                            aria-current={
                              book && b.id === branch.id ? "page" : undefined
                            }
                          >
                            <StatusDot />
                            {b.title}
                          </button>
                        ))}
                      </nav>
                    )}
                  </details>
                </div>
                <div className="sidebar-foot">
                  {!isHome && nav("Research home", Home, "/", false)}
                  {nav(
                    "Settings",
                    Settings2,
                    "/settings",
                    route === "/settings",
                  )}
                  <div className="engine">
                    <StatusDot
                      status={
                        engine === "ready"
                          ? "success"
                          : engine === "offline"
                            ? "warning"
                            : engine === "starting"
                              ? "running"
                              : "idle"
                      }
                    />
                    {engineText[engine] ?? "Engine offline"}
                  </div>
                </div>
                {!mobile && (
                  <ResizeHandle
                    side="sidebar"
                    width={leftWidth + (researchDraft ? 60 : 0)}
                    min={196 + (researchDraft ? 60 : 0)}
                    max={296 + (researchDraft ? 60 : 0)}
                    change={(width) =>
                      setLeftWidth(width - (researchDraft ? 60 : 0))
                    }
                  />
                )}
              </motion.aside>
            </Drawer>
          )}
        </PanelPresence>
        <main id="workspace-main" key={route} tabIndex={-1}>
          {researchDraft ? (
            <ResearchPage
              key={researchDraft.id}
              notebook={() => go("/projects/" + researchDraft.id)}
              draft={researchDraft}
              lab={lab}
              settings={() => go("/settings")}
              notify={notify}
            />
          ) : book ? (
            <Notebook
              branch={branch}
              replay={replay}
              tab={tab}
              setTab={setTab}
              expanded={expanded}
              toggle={() => setExpanded((v) => !v)}
              onSource={() => setSource(branch)}
            />
          ) : route === "/overview" ? (
            <Overview open={openBranch} />
          ) : route === "/compare" ? (
            <Compare onSource={setSource} />
          ) : route === "/settings" ? (
            <Settings />
          ) : route === "/dev/ui" ? (
            <Gallery />
          ) : draft ? (
            <LiveNotebook
              research={() => go("/research/" + draft.id)}
              draft={draft}
              lab={lab}
              settings={() => go("/settings")}
              notify={notify}
            />
          ) : (
            <ResearchHome
              key={route}
              recent={drafts.filter((d) => d.id !== marketProject.id)}
              start={save}
              open={openProject}
              starter={route === "/new/sensor"}
            />
          )}
        </main>
        <PanelPresence floating={tight}>
          {(book || draft) && right && (
            <Drawer
              active={tight}
              title="Branch activity"
              close={() => setRight(false)}
              trigger="#toggle-activity"
            >
              <motion.aside
                id="activity"
                aria-label="Branch activity"
                className={"activity" + (tight ? " floating" : "")}
                initial={{ width: reduced ? rightWidth : 0, opacity: 0 }}
                animate={{ width: rightWidth, opacity: 1 }}
                exit={{ width: reduced ? rightWidth : 0, opacity: 0 }}
                transition={panelSpring}
              >
                {!tight && (
                  <ResizeHandle
                    side="activity"
                    width={rightWidth}
                    min={296}
                    max={440}
                    change={setRightWidth}
                  />
                )}
                {draft ? (
                  <LiveActivity
                    draft={draft}
                    lab={lab}
                    jump={(id) => {
                      lab.setSelected(id);
                      if (tight) setRight(false);
                      lab.reveal.current?.(
                        lab.snapshot?.cells.findIndex((c) => c.id === id) ?? 0,
                        () => {
                          const el = document.getElementById("live-cell-" + id);
                          el?.scrollIntoView({
                            block: "center",
                            behavior: reduced ? "instant" : "smooth",
                          });
                          el?.focus({ preventScroll: true });
                          return !!el;
                        },
                      );
                    }}
                  />
                ) : (
                  <Activity branch={branch} replay={replay} control={control} />
                )}
                {tight && (
                  <button
                    className="drawer-close icon-button"
                    aria-label="Hide activity drawer"
                    onClick={() => setRight(false)}
                  >
                    <X />
                  </button>
                )}
              </motion.aside>
            </Drawer>
          )}
        </PanelPresence>
      </div>
      <Palette open={palette} close={closePalette} actions={actions} />
      {switcher && (
        <Dialog open title="Switch project" onOpenChange={setSwitcher}>
          <div className="project-menu">
            <Button variant="ghost" onClick={() => newResearch()}>
              <Plus />
              New research
            </Button>
            {drafts
              .filter((d) => d.id !== marketProject.id)
              .map((p) => (
                <Button
                  key={p.id}
                  variant="ghost"
                  onClick={() => openProject(p)}
                >
                  <Folder />
                  {p.name}
                </Button>
              ))}
          </div>
        </Dialog>
      )}
      {source && <Provenance branch={source} onClose={() => setSource(null)} />}
      <div className="toast-region" role="status" aria-live="polite">
        <AnimatePresence>
          {notice && (
            <motion.div
              className="toast"
              key={notice}
              initial={{ opacity: 0, y: reduced ? 0 : 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.16 }}
            >
              <Check />
              {notice}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <TooltipProvider delayDuration={350}>
        <Shell />
      </TooltipProvider>
    </MotionConfig>
  );
}
