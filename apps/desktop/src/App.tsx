import { ResearchPage } from "./Research";
import { marketProject, sensorStarter } from "./researchTypes";
import { LiveActivity, LiveNotebook } from "./Live";
import { api, message, native, profiles, openAIProfile } from "./native";
import { useExperiment } from "./useExperiment";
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
  Lightbulb,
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
function NewProject({
  open,
  setOpen,
  onCreate,
}: {
  open: boolean;
  setOpen: (b: boolean) => void;
  onCreate: (name: string, q: string, starter?: Draft["starter"]) => boolean;
}) {
  const [name, setName] = useState(""),
    [q, setQ] = useState(""),
    [useSensor, setUseSensor] = useState(false);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const words = q.trim().replace(/\s+/g, " ");
    const title =
      name.trim() ||
      (words.length <= 58
        ? words
        : (words.slice(0, 57).replace(/\s+\S*$/, "") || words.slice(0, 57)) +
          "…");
    if (
      q.trim() &&
      onCreate(title, q.trim(), useSensor ? "sensor" : undefined)
    ) {
      setName("");
      setQ("");
      setUseSensor(false);
      setOpen(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={setOpen} title="New project">
      <form onSubmit={submit} className="project-form">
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
        <label>
          Project name (optional)
          <Input
            maxLength={80}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Use the research question"
          />
        </label>
        <button
          className="starter-project"
          type="button"
          aria-pressed={useSensor}
          onClick={() => {
            if (useSensor) {
              if (name === sensorStarter.name) setName("");
              if (q === sensorStarter.question) setQ("");
            } else {
              if (!name.trim()) setName(sensorStarter.name);
              if (!q.trim()) setQ(sensorStarter.question);
            }
            setUseSensor(!useSensor);
          }}
        >
          <Lightbulb />
          <span>{useSensor ? "Sensor data included" : "Try a starter"}</span>
          {sensorStarter.name}
        </button>
        <p>Your notebook and activity stay on this device.</p>
        <Button type="submit" variant="primary" disabled={!q.trim()}>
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
  async function openProject(d: Draft) {
    let graph = false;
    if (native) {
      try {
        graph = (await profiles()).some(openAIProfile);
      } catch {
        graph = false;
      }
    }
    go((graph ? "/research/" : "/projects/") + d.id);
  }
  function save(name: string, q: string, starter?: Draft["starter"]) {
    const d: Draft = {
      id: crypto.randomUUID(),
      name,
      question: q,
      ...(starter ? { starter } : {}),
    };
    try {
      const next = [...readDrafts(), d];
      localStorage.setItem("sift.projects.v1", JSON.stringify(next));
      setDrafts(next);
      void openProject(d);
      notify("Project created");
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
    {
      name: "Prediction market strategies",
      icon: GitCompareArrows,
      run: () => go("/research/" + marketProject.id),
    },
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
                          "nav " +
                          ((draft?.id ?? researchDraft?.id) === d.id
                            ? "selected"
                            : "")
                        }
                        onClick={() => void openProject(d)}
                      >
                        <Folder />
                        {d.name}
                      </button>
                    ))}
                  </div>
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
            <div className="welcome">
              <div>
                <Mark />
                <Heading
                  title="Start a research project"
                  description="Ask a research question. Follow the experiments in notebooks and inspect the evidence behind each result."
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
