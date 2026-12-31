import {
  Suspense,
  lazy,
  useEffect,
  useRef,
  useState,
  type ComponentType,
} from "react";
import {
  Moon,
  Plus,
  Search,
  Settings2,
  Sun,
  TriangleAlert,
  X,
} from "lucide-react";
import { AgentPanel } from "./components/agents/AgentPanel";
import { PeoplePanel } from "./components/agents/PeoplePanel";
import { Jobs, useJobs } from "./components/Jobs";
import { Mascot, Wordmark } from "./components/Logo";
import { Palette } from "./components/Palette";
import { Settings, Shortcuts } from "./components/Settings";
import { Side } from "./components/Side";
import { StudyPanel } from "./components/setup/StudyPanel";
import { ForkDialog } from "./components/timelines/ForkDialog";
import { RepeatDialog } from "./components/timelines/RepeatDialog";
import { Welcome } from "./components/Welcome";
import { loadAtlas } from "./components/map/style";
import { Guard, ICONS, Waiting } from "./components/ui";
import { openFile } from "./lib/files";
import { capital } from "./lib/format";
import { useKeys, useMedia } from "./lib/hooks";
import {
  VIEWS,
  ZellProvider,
  link,
  useDocked,
  useLive,
  useZell,
  type View,
} from "./lib/store";

const LOAD: Record<View, () => Promise<{ default: ComponentType }>> = {
  map: () => {
    // The map needs both, so they travel together.
    loadAtlas().catch(() => {});
    return import("./components/map/MapView");
  },
  graph: () => import("./components/graph/GraphView"),
  timelines: () => import("./components/timelines/TimelinesView"),
  workbench: () => import("./components/workbench/WorkbenchView"),
  dashboard: () => import("./components/dashboard/DashboardView"),
};
const SCREENS: Record<View, ComponentType> = {
  map: lazy(LOAD.map),
  graph: lazy(LOAD.graph),
  timelines: lazy(LOAD.timelines),
  workbench: lazy(LOAD.workbench),
  dashboard: lazy(LOAD.dashboard),
};

export default function App() {
  return (
    <ZellProvider>
      <Shell />
    </ZellProvider>
  );
}

function Shell() {
  const zell = useZell();
  const {
    route,
    go,
    run,
    runs,
    agents,
    cycle,
    drawer,
    setDrawer,
    open,
    online,
    ready,
    theme,
    setTheme,
    rail,
    setRail,
  } = zell;
  const { stats } = useLive();
  const jobs = useJobs();
  const phone = useMedia("(max-width: 767px)");
  const [visitor, setVisitor] = useState(0);
  const [dropping, setDropping] = useState(false);
  const clicks = useRef<number[]>([]);
  const typed = useRef("");

  const docked = useDocked();
  // Both of someone's stories are on the page already, so their panel stays away.
  const worlds = route.view === "timelines" && route.tab === "worlds";
  const nobody = ready && !runs.length && !agents.length;
  const Screen = SCREENS[route.view];

  useEffect(() => {
    const progress = jobs.status?.is_running
      ? `${Math.round(jobs.share * 100)}% · `
      : "";
    document.title = `${progress}${capital(route.view)} · ZELL`;
  }, [route.view, jobs.status?.is_running, jobs.share]);

  useKeys((key) => {
    typed.current = (typed.current + key.toLowerCase()).slice(-4);
    if (typed.current === "zell") setVisitor(Date.now());
    if (key >= "1" && key <= "5") go({ view: VIEWS[Number(key) - 1] });
    else if (key === "n") setDrawer("study");
    else if (key === "/") open("palette");
    else if (key === "?") open("keys");
    else if (key === "b" && run?.can_branch) open({ fork: run.run_id, cycle });
    else if (key === "Escape") go({ agent: undefined });
  });
  useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        open("palette");
      }
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, [open]);

  // A browser can't point at a wrong number in a closed section, and then does nothing at all.
  useEffect(() => {
    const show = ({ target }: Event) => {
      const section = (target as Element).closest("details");
      if (section) section.open = true;
    };
    window.addEventListener("invalid", show, true);
    return () => window.removeEventListener("invalid", show, true);
  }, []);

  // Drop a study or a panel of people anywhere.
  const latest = useRef(zell);
  latest.current = zell;
  useEffect(() => {
    const holdsFile = (e: DragEvent) =>
      !!e.dataTransfer?.types.includes("Files");
    const over = (e: DragEvent) => {
      if (!holdsFile(e)) return;
      e.preventDefault();
      setDropping(true);
    };
    const leave = (e: DragEvent) => !e.relatedTarget && setDropping(false);
    const drop = (e: DragEvent) => {
      if (!holdsFile(e)) return;
      e.preventDefault();
      setDropping(false);
      const file = e.dataTransfer!.files[0];
      if (file)
        openFile(latest.current, file).catch((p: Error) =>
          latest.current.notify(p.message, { bad: true }),
        );
    };
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, []);

  const knock = () => {
    const now = Date.now();
    clicks.current = [...clicks.current.filter((t) => now - t < 3000), now];
    if (clicks.current.length < 7) return;
    clicks.current = [];
    setTheme(theme === "blueprint" ? "dark" : "blueprint");
    zell.notify(
      theme === "blueprint"
        ? "Back to the usual colours."
        : "Blueprint. Seven more clicks to leave.",
    );
  };

  const views = (
    <nav className="views" aria-label="Views">
      {VIEWS.map((view) => {
        const Icon = ICONS[view];
        return (
          <a
            key={view}
            href={link({ ...route, view, tab: undefined })}
            aria-current={view === route.view ? "page" : undefined}
            onPointerEnter={() => void LOAD[view]().catch(() => {})}
          >
            <Icon />
            <span>{capital(view)}</span>
          </a>
        );
      })}
    </nav>
  );
  const closeAgent = () => go({ agent: undefined });
  const model = stats?.llm;

  return (
    <div className="app">
      <header className="topbar">
        <button
          type="button"
          className="brand"
          aria-label="ZELL, go to the map"
          onClick={() => (knock(), go({ view: "map" }))}
        >
          <Mascot size={30} walking={!!jobs.status?.is_running} />
          <Wordmark height={16} />
        </button>
        {!phone && views}
        <div className="flex-1" />
        <Jobs />
        {model && model.status !== "healthy" && !jobs.download && (
          <button
            type="button"
            className="tool text-destructive"
            title={model.detail ?? undefined}
            onClick={() => open("settings")}
          >
            <TriangleAlert />
            <span className="wide-only">Model not ready</span>
          </button>
        )}
        <button
          type="button"
          className="tool"
          aria-label="Search"
          title="Search (Ctrl K)"
          onClick={() => open("palette")}
        >
          <Search />
        </button>
        {!phone && (
          <button
            type="button"
            className="tool"
            aria-label={
              theme === "light" ? "Use the dark theme" : "Use the light theme"
            }
            title={theme === "light" ? "Dark theme" : "Light theme"}
            onClick={() => setTheme(theme === "light" ? "dark" : "light")}
          >
            {theme === "light" ? <Moon /> : <Sun />}
          </button>
        )}
        <button
          type="button"
          className="tool"
          aria-label="Settings"
          title="Settings"
          onClick={() => open("settings")}
        >
          <Settings2 />
        </button>
        <button
          type="button"
          className="button primary ml-1"
          title="New study (N)"
          onClick={() => setDrawer("study")}
        >
          <Plus />
          <span className="new-label">New study</span>
        </button>
      </header>

      <div className="stage">
        <Side
          side="left"
          title="New study"
          docked={docked}
          open={drawer === "study"}
          onClose={() => setDrawer(null)}
        >
          <StudyPanel />
        </Side>
        <main id="main">
          {!nobody && /^(map|graph)$/.test(route.view) && (
            <h1 className="sr-only">{capital(route.view)}</h1>
          )}
          <Guard key={route.view}>
            <Suspense
              fallback={<Waiting>{`Opening the ${route.view}`}</Waiting>}
            >
              {ready ? (
                <Screen />
              ) : (
                online && <Waiting>Loading your studies</Waiting>
              )}
            </Suspense>
          </Guard>
          {nobody && drawer !== "study" && <Welcome />}
          {!online && (
            <p role="alert" className="banner">
              Can’t reach the ZELL server. Trying again every few seconds.
            </p>
          )}
        </main>
        <Side
          side="right"
          title={route.agent ? "Agent" : "People"}
          docked={docked}
          open={
            !worlds &&
            (!!route.agent || (docked ? rail && !nobody : drawer === "people"))
          }
          onClose={() => {
            if (route.agent) closeAgent();
            else if (docked) setRail(false);
            else setDrawer(null);
          }}
        >
          {route.agent ? (
            <AgentPanel key={route.agent} id={route.agent} />
          ) : (
            <PeoplePanel />
          )}
        </Side>
      </div>
      {phone && views}

      <Windows />
      <Notices />
      {dropping && (
        <div className="dropping" aria-hidden="true">
          <p>Drop a .zell study or a CSV of people</p>
        </div>
      )}
      {!!visitor && (
        <div
          key={visitor}
          className="visitor"
          aria-hidden="true"
          onAnimationEnd={(e) => e.currentTarget === e.target && setVisitor(0)}
        >
          <Mascot size={72} walking />
        </div>
      )}
    </div>
  );
}

function Windows() {
  const { window: dialog, open } = useZell();
  const close = () => open(null);
  if (!dialog) return null;
  if (dialog === "palette") return <Palette onClose={close} />;
  if (dialog === "settings") return <Settings onClose={close} />;
  if (dialog === "keys") return <Shortcuts onClose={close} />;
  if ("repeat" in dialog)
    return <RepeatDialog runId={dialog.repeat} onClose={close} />;
  return <ForkDialog runId={dialog.fork} from={dialog.cycle} onClose={close} />;
}

function Notices() {
  const { notices, dismiss } = useZell();
  return (
    <div
      className="notices"
      role="region"
      aria-label="Notices"
      aria-live="polite"
    >
      {notices.map((n) => (
        <div key={n.id} className="notice" data-bad={n.bad || undefined}>
          <p className="flex-1 min-w-0">{n.text}</p>
          {n.action && (
            <button
              type="button"
              className="button small"
              onClick={() => {
                dismiss(n.id);
                n.action!.run();
              }}
            >
              {n.action.label}
            </button>
          )}
          <button
            type="button"
            className="tool"
            aria-label="Dismiss"
            onClick={() => dismiss(n.id)}
          >
            <X />
          </button>
        </div>
      ))}
    </div>
  );
}
