/** Shared state: what is open, who and what exists, and what is running right now. */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  request,
  type Agent,
  type Options,
  type PersonaStatus,
  type Run,
  type Stats,
  type Status,
} from "./api";
import { brief, count, stepWord, title } from "./format";
import { keep, recall, useMedia, useStored } from "./hooks";

export const VIEWS = [
  "map",
  "graph",
  "timelines",
  "workbench",
  "dashboard",
] as const;
export type View = (typeof VIEWS)[number];

/** Where someone is. It lives in the address, so any screen can be linked to. */
export interface Route {
  view: View;
  /** A run ID, or “none” for today's population. */
  run?: string;
  cycle?: number;
  agent?: string;
  tab?: string;
}

function readRoute(): Route {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const q = new URLSearchParams(query);
  const cycle = q.get("cycle");
  return {
    view:
      VIEWS.find((v) => v === path) ??
      VIEWS.find((v) => v === recall("zell-view")) ??
      "map",
    run: q.get("run") ?? undefined,
    cycle: cycle && /^\d+$/.test(cycle) ? Number(cycle) : undefined,
    agent: q.get("agent") ?? undefined,
    tab: q.get("tab") ?? undefined,
  };
}
export function link({ view, ...rest }: Route) {
  const q = new URLSearchParams(
    Object.entries(rest).flatMap(([k, v]) =>
      v == null ? [] : [[k, String(v)]],
    ),
  );
  return `#/${view}${q.size ? `?${q}` : ""}`;
}

export type Theme = "light" | "dark" | "blueprint";
export interface Notice {
  id: number;
  text: string;
  bad?: boolean;
  action?: { label: string; run: () => void };
}
export type Drawer = "study" | "people" | null;
export type Window =
  | "palette"
  | "settings"
  | "keys"
  | { fork: string; cycle: number }
  | { repeat: string }
  | null;

interface Zell {
  options?: Options;
  agents: Agent[];
  runs: Run[];
  ready: boolean;
  online: boolean;
  route: Route;
  go: (patch: Partial<Route>, replace?: boolean) => void;
  /** The run on screen, or none when looking at today's population. */
  run?: Run;
  /** The cycle on screen. 0 when the run hasn't finished one. */
  cycle: number;
  reload: () => Promise<void>;
  notices: Notice[];
  notify: (text: string, more?: Pick<Notice, "bad" | "action">) => void;
  dismiss: (id: number) => void;
  drawer: Drawer;
  setDrawer: (drawer: Drawer) => void;
  /** Whether people stay listed beside the map and graph on wide screens. */
  rail: boolean;
  setRail: (rail: boolean) => void;
  window: Window;
  open: (window: Window) => void;
  theme: Theme;
  setTheme: (theme: Theme) => void;
  favourites: string[];
  toggleFavourite: (id: string) => void;
}
interface Live {
  status?: Status;
  personas?: PersonaStatus;
  stats?: Stats;
  /** Ask for fresh figures now, after starting or stopping something. */
  poke: () => void;
}

const ZellContext = createContext<Zell>(null!);
const LiveContext = createContext<Live>(null!);
export const useZell = () => useContext(ZellContext);
export const useLive = () => useContext(LiveContext);

/** Whether panels sit beside the view, which only the map and graph have room for. */
export function useDocked() {
  const wide = useMedia("(min-width: 1100px)");
  const { view } = useZell().route;
  return wide && (view === "map" || view === "graph");
}

/** The original that a run and all its branches go back to. */
const rootOf = (runs: Run[], run?: Run): Run | undefined => {
  const parent = runs.find((r) => r.run_id === run?.parent_run_id);
  return parent ? rootOf(runs, parent) : run;
};
/** Changes whenever a run has something new to show. */
export const versionOf = (run?: Run) =>
  run ? `${run.last_cycle}:${run.status}:${run.cycles}` : "";

export function ZellProvider({ children }: { children: ReactNode }) {
  const [options, setOptions] = useState<Options>();
  const [agents, setAgents] = useState<Agent[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [ready, setReady] = useState(false);
  const [online, setOnline] = useState(true);
  const [route, setRoute] = useState(readRoute);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [drawer, setDrawer] = useState<Drawer>(null);
  const [dialog, open] = useState<Window>(null);
  const [rail, setRail] = useStored("zell-rail", true);
  const [theme, setTheme] = useStored<Theme>(
    "zell-look",
    document.documentElement.classList.contains("dark") ? "dark" : "light",
  );
  const [favourites, setFavourites] = useStored<string[]>(
    "zell-favourites",
    [],
  );
  const [status, setStatus] = useState<Status>();
  const [personas, setPersonas] = useState<PersonaStatus>();
  const [stats, setStats] = useState<Stats>();

  // ── Where we are ──
  const current = useRef(route);
  current.current = route;
  const go = useCallback((patch: Partial<Route>, replace = false) => {
    const before = current.current;
    const next = { ...before, ...patch };
    // Another run has its own cycles and options, and another view its own tabs.
    const another = patch.run !== undefined && patch.run !== before.run;
    if (another && !("cycle" in patch)) delete next.cycle;
    if (
      !("tab" in patch) &&
      ((patch.view && patch.view !== before.view) ||
        (another && before.tab === "options"))
    )
      delete next.tab;
    if (link(next) === link(before)) return;
    history[replace ? "replaceState" : "pushState"](null, "", link(next));
    current.current = next;
    setRoute(next);
  }, []);
  useEffect(() => {
    const read = () => setRoute(readRoute());
    window.addEventListener("hashchange", read);
    window.addEventListener("popstate", read);
    return () => {
      window.removeEventListener("hashchange", read);
      window.removeEventListener("popstate", read);
    };
  }, []);
  useEffect(() => keep("zell-view", route.view), [route.view]);

  useEffect(() => {
    const { classList } = document.documentElement;
    classList.toggle("dark", theme !== "light");
    classList.toggle("blueprint", theme === "blueprint");
  }, [theme]);

  // ── Notices ──
  const dismiss = useCallback(
    (id: number) => setNotices((all) => all.filter((n) => n.id !== id)),
    [],
  );
  const notify = useCallback<Zell["notify"]>(
    (text, more) => {
      const id = Date.now() + Math.random();
      setNotices((all) => [
        ...all.filter((n) => n.text !== text).slice(-2),
        { id, text, ...more },
      ]);
      // Problems stay until someone has read them.
      if (!more?.bad)
        setTimeout(() => dismiss(id), more?.action ? 12000 : 6000);
    },
    [dismiss],
  );

  // ── People and runs ──
  const reload = useCallback(async () => {
    const [people, history] = await Promise.all([
      request<{ agents: Agent[] }>("/api/agents"),
      request<{ runs: Run[] }>("/api/runs"),
    ]);
    setAgents(people.agents);
    setRuns(history.runs);
    setReady(true);
    setOnline(true);
  }, []);

  const poke = useRef<() => void>(() => {});
  useEffect(() => {
    let alive = true;
    let timer: number;
    let before = "";
    let round = 0;
    let failed = false;
    async function look() {
      clearTimeout(timer);
      let pause = 4000;
      try {
        const [now, writing] = await Promise.all([
          request<Status>("/api/runs/status"),
          request<PersonaStatus>("/api/personas/status"),
        ]);
        if (round++ % 6 === 0 || failed)
          request<Stats>("/api/system/stats")
            .then((s) => alive && setStats(s))
            .catch(() => {});
        if (!alive) return;
        setStatus(now);
        setPersonas(writing);
        const active =
          now.is_running ||
          !!now.queue.length ||
          !!(writing.pending || writing.in_progress);
        if (active) pause = 1300;
        const mark = JSON.stringify([
          now.run_id,
          now.queue,
          now.current_cycle,
          writing.total,
          !!(writing.pending || writing.in_progress),
        ]);
        if (mark !== before || failed) await reload();
        before = mark;
        failed = false;
        setOnline(true);
      } catch {
        failed = true;
        if (alive) setOnline(false);
      }
      if (alive)
        timer = window.setTimeout(
          look,
          document.hidden ? Math.max(pause, 3000) : pause,
        );
    }
    poke.current = () => void look();
    void look();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [reload]);
  useEffect(() => {
    if (!options && online)
      request<Options>("/api/options")
        .then(setOptions)
        .catch(() => {});
  }, [options, online]);

  // ── The run and cycle on screen ──
  // An unchanged rerun is only ever read next to its branch, so it never opens by itself.
  const run =
    route.run === "none"
      ? undefined
      : (runs.find((r) => r.run_id === route.run) ??
        runs.find((r) => r.arm !== "unchanged") ??
        runs[0]);
  const cycle = run
    ? Math.min(route.cycle ?? run.last_cycle, run.last_cycle)
    : 0;

  const lost =
    ready && !!route.run && route.run !== "none" && run?.run_id !== route.run;
  useEffect(() => {
    if (!lost) return;
    notify("That run isn’t on this server any more.");
    go({ run: undefined, cycle: undefined, agent: undefined }, true);
  }, [lost, notify, go]);

  // Tell people when a run they are waiting for ends, wherever they are.
  const known = useRef(new Map<string, Run["status"]>());
  useEffect(() => {
    for (const r of runs) {
      const was = known.current.get(r.run_id);
      known.current.set(r.run_id, r.status);
      if (was !== "running" || r.status === "running" || r.status === "queued")
        continue;
      // An unchanged rerun only fills in the comparison, so it speaks up when it can't.
      const rerun = r.arm === "unchanged";
      if (rerun && r.status !== "failed") continue;
      // Branches finish in batches: the last one speaks for all, unless they are on screen.
      const kin = runs.filter((x) => rootOf(runs, x) === rootOf(runs, r));
      const more = kin.some(
        (x) => x.arm === "changed" && ["queued", "running"].includes(x.status),
      );
      const seen = route.view === "timelines" && !!run && kin.includes(run);
      if (r.status === "completed" && (more || seen)) continue;
      const branch = !!r.arm && r.arm !== "original";
      const name = `${rerun ? "The unchanged rerun of " : ""}“${brief(title(r))}”`;
      notify(
        r.status === "completed"
          ? `${name} finished ${count(r.cycles, stepWord(r))}.`
          : r.status === "stopped"
            ? `${name} stopped. Its finished cycles are saved.`
            : `${name} failed. ${r.error ?? ""}`,
        {
          bad: r.status === "failed",
          action: {
            label: branch ? "Compare" : "Open",
            run: () =>
              go({ view: branch ? "timelines" : "dashboard", run: r.run_id }),
          },
        },
      );
    }
  }, [runs, notify, go, route.view, run]);

  const zell = useMemo<Zell>(
    () => ({
      options,
      agents,
      runs,
      ready,
      online,
      route,
      go,
      run,
      cycle,
      reload,
      notices,
      notify,
      dismiss,
      drawer,
      setDrawer,
      rail,
      setRail,
      window: dialog,
      open,
      theme,
      setTheme,
      favourites,
      toggleFavourite: (id) =>
        setFavourites((all) =>
          all.includes(id) ? all.filter((f) => f !== id) : [...all, id],
        ),
    }),
    // prettier-ignore
    [options, agents, runs, ready, online, route, go, run, cycle, reload, notices, notify,
      dismiss, drawer, rail, setRail, dialog, theme, setTheme, favourites, setFavourites],
  );
  const live = useMemo<Live>(
    () => ({ status, personas, stats, poke: () => poke.current() }),
    [status, personas, stats],
  );
  return (
    <ZellContext.Provider value={zell}>
      <LiveContext.Provider value={live}>{children}</LiveContext.Provider>
    </ZellContext.Provider>
  );
}
