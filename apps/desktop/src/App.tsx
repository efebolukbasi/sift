import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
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
  ArrowUpRight,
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
  Search,
  Settings2,
  SquareTerminal,
  Terminal,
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
  Badge,
  Button,
  Dialog,
  Drawer,
  Heading,
  IconButton,
  Input,
  Mark,
  Panel,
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
  if (pathname() !== path) {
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
  useEffect(() => {
    if (!open) setSearch("");
  }, [open]);
  return (
    <Dialog
      open={open}
      onOpenChange={(v) => !v && close()}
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
                        close();
                        requestAnimationFrame(a.run);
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
function NewProject({
  open,
  setOpen,
  onCreate,
}: {
  open: boolean;
  setOpen: (b: boolean) => void;
  onCreate: (name: string, q: string) => boolean;
}) {
  const [name, setName] = useState(""),
    [q, setQ] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim() && q.trim() && onCreate(name.trim(), q.trim())) {
      setName("");
      setQ("");
      setOpen(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={setOpen} title="New project">
      <form onSubmit={submit} className="project-form">
        <label>
          Project name
          <Input
            maxLength={80}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Signal recovery"
            required
          />
        </label>
        <label>
          Research question
          <textarea
            maxLength={2000}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="What would you like to investigate?"
            required
          />
        </label>
        <p>Your question is saved as a draft on this device.</p>
        <Button
          type="submit"
          variant="primary"
          disabled={!name.trim() || !q.trim()}
        >
          Create project
        </Button>
      </form>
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
    [create, setCreate] = useState(false),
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
  function save(name: string, q: string) {
    const d = { id: crypto.randomUUID(), name, question: q };
    try {
      const next = [...readDrafts(), d];
      localStorage.setItem("sift.projects.v1", JSON.stringify(next));
      setDrafts(next);
      go("/projects/" + d.id);
      notify("Project draft saved");
      return true;
    } catch {
      notify("Local storage is unavailable. Your draft is still open.");
      return false;
    }
  }
  useEffect(() => {
    const sync = (e: StorageEvent) => {
      if (e.key === "sift.projects.v1") setDrafts(readDrafts());
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);
  const actions: Action[] = [
    { name: "New project", icon: FolderPlus, run: () => setCreate(true) },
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
      run: () => go("/projects/" + d.id),
    })),
    {
      name: "Interface library",
      icon: Columns2,
      run: () => go("/dev/ui"),
      group: "Developer",
    },
  ];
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
            : (draft?.name ??
              (route === "/settings"
                ? "Settings"
                : route === "/dev/ui"
                  ? "Interface library"
                  : "Home"))}
        </div>
        <div className="bar-end">
          <button className="command-trigger" onClick={() => setPalette(true)}>
            <Search />
            <span>Commands</span>
            <kbd>{/Mac/.test(navigator.platform) ? "⌘" : "Ctrl"} K</kbd>
          </button>
          {book && (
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
                className={"sidebar" + (mobile ? " floating" : "")}
                initial={{ width: reduced ? leftWidth : 0, opacity: 0 }}
                animate={{ width: leftWidth, opacity: 1 }}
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
                  <div className="side-caption">Workspace</div>
                  <nav aria-label="Workspace">
                    {nav("Home", Home, "/", route === "/")}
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
                  </nav>
                  <div className="project-nav">
                    <div className="side-caption spread">
                      <span>Projects</span>
                      <IconButton
                        label="New project"
                        onClick={() => setCreate(true)}
                      >
                        <Plus />
                      </IconButton>
                    </div>
                    {drafts.map((d) => (
                      <button
                        key={d.id}
                        className={
                          "nav " + (draft?.id === d.id ? "selected" : "")
                        }
                        onClick={() => go("/projects/" + d.id)}
                      >
                        <Folder />
                        {d.name}
                      </button>
                    ))}
                    <button
                      className="nav project-title"
                      onClick={() => go("/overview")}
                    >
                      <Folder />
                      <span>Signal recovery</span>
                      <small>Example</small>
                    </button>
                    {sample && (
                      <nav className="branches" aria-label="Example branches">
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
                  </div>
                </div>
                <div className="sidebar-foot">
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
                    width={leftWidth}
                    min={196}
                    max={296}
                    change={setLeftWidth}
                  />
                )}
              </motion.aside>
            </Drawer>
          )}
        </PanelPresence>
        <main id="workspace-main" key={route} tabIndex={-1}>
          {book ? (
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
            <section className="page">
              <Heading title={draft.name} description={draft.question} />
              <Panel className="draft-state">
                <SquareTerminal />
                <h2>Project draft</h2>
                <p>
                  Your question is saved. Provider connections and experiment
                  runs arrive in the next milestones.
                </p>
                <Button onClick={() => openBranch(branches[0])}>
                  Explore the example <ArrowUpRight />
                </Button>
              </Panel>
            </section>
          ) : (
            <div className="welcome">
              <div>
                <Mark />
                <Heading
                  title="Start a research project"
                  description="Give your question a place to live. Each branch keeps its own notebook."
                />
                <Button variant="primary" onClick={() => setCreate(true)}>
                  <Plus />
                  New project
                </Button>
              </div>
            </div>
          )}
        </main>
        <PanelPresence floating={tight}>
          {book && right && (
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
                <Activity branch={branch} replay={replay} control={control} />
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
      <NewProject open={create} setOpen={setCreate} onCreate={save} />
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
