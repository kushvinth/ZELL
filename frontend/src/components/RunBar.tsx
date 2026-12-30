/** The ruler above every view: which run is open and which of its cycles is on screen. */
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ChevronsUpDown,
  GitBranch,
  Pause,
  Pin,
  Play,
  Users,
} from "lucide-react";
import { Popover } from "radix-ui";
import type { Run } from "@/lib/api";
import { ARMS, ago, count, stepName, stepWord, title } from "@/lib/format";
import { useKeys } from "@/lib/hooks";
import { useZell } from "@/lib/store";
import { Status } from "./ui";

/** Runs in the order they grew: every study, then its branches. */
export function families(runs: Run[]) {
  const children = new Map<string, Run[]>();
  const ids = new Set(runs.map((r) => r.run_id));
  const roots: Run[] = [];
  for (const r of runs) {
    const parent = r.parent_run_id;
    if (parent && ids.has(parent))
      children.set(parent, [...(children.get(parent) ?? []), r]);
    else roots.push(r);
  }
  // Later branches come first, so no line crosses another, and reruns follow the changes they check.
  const order = (a: Run, b: Run) =>
    (b.fork_cycle ?? 0) - (a.fork_cycle ?? 0) ||
    Number(a.arm === "unchanged") - Number(b.arm === "unchanged");
  const walk = (run: Run, depth: number): { run: Run; depth: number }[] => [
    { run, depth },
    ...[...(children.get(run.run_id) ?? [])]
      .reverse()
      .sort(order)
      .flatMap((c) => walk(c, depth + 1)),
  ];
  return roots
    .sort((a, b) => Number(b.pinned) - Number(a.pinned))
    .map((root) => walk(root, 0));
}

export function RunPicker() {
  const { runs, run, agents, go, setDrawer } = useZell();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return families(runs)
      .flat()
      .filter(({ run: r }) =>
        `${title(r)} ${r.event_name}`.toLowerCase().includes(q),
      )
      .slice(0, 60);
  }, [runs, query]);
  const choose = (id: string) => {
    setOpen(false);
    go({ run: id });
  };
  return (
    <Popover.Root
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        setQuery("");
      }}
    >
      <Popover.Trigger className="run-picker" type="button">
        {run ? (
          <span className="truncate">{title(run)}</span>
        ) : (
          <span className="truncate">Today’s population</span>
        )}
        <ChevronsUpDown className="text-muted-foreground" />
      </Popover.Trigger>
      <Popover.Content
        className="floating run-list"
        align="start"
        sideOffset={6}
        collisionPadding={12}
      >
        {runs.length > 6 && (
          <input
            className="field"
            type="search"
            aria-label="Find a run"
            placeholder="Find a run"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        )}
        <div className="run-options">
          {!query && (
            <button
              type="button"
              aria-pressed={!run}
              onClick={() => choose("none")}
            >
              <Users className="text-muted-foreground" />
              <span className="min-w-0 flex-1">
                <span className="block truncate">Today’s population</span>
                <span className="meta">
                  {count(agents.length, "person", "people")}
                </span>
              </span>
            </button>
          )}
          {shown.map(({ run: r, depth }) => (
            <button
              key={r.run_id}
              type="button"
              aria-pressed={r.run_id === run?.run_id}
              style={{ paddingLeft: 10 + Math.min(depth, 3) * 16 }}
              onClick={() => choose(r.run_id)}
            >
              {depth ? (
                <GitBranch className="text-muted-foreground" />
              ) : r.pinned ? (
                <Pin className="text-primary" />
              ) : null}
              <span className="min-w-0 flex-1">
                <span className="block truncate">{title(r)}</span>
                <span className="meta">
                  {r.arm && r.arm !== "original" ? `${ARMS[r.arm]} · ` : ""}
                  {count(r.cycles, stepWord(r))} ·{" "}
                  {count(r.agent_count, "person", "people")} ·{" "}
                  {ago(r.started_at)}
                </span>
              </span>
              {r.status !== "completed" && <Status run={r} />}
            </button>
          ))}
          {!shown.length && (
            <p className="meta p-3">
              {query ? `Nothing matches “${query}”.` : "No runs yet."}
            </p>
          )}
        </div>
        <button
          type="button"
          className="button w-full mt-2"
          onClick={() => {
            setOpen(false);
            setDrawer("study");
          }}
        >
          New study
        </button>
      </Popover.Content>
    </Popover.Root>
  );
}

/** One dot per cycle. Dots are filled once a cycle has finished. */
export function CycleStrip({ run }: { run: Run }) {
  const { cycle, go } = useZell();
  const [playing, setPlaying] = useState(false);
  const track = useRef<HTMLDivElement>(null);
  const last = run.last_cycle;
  const total = Math.max(run.cycles, last);
  // Without a cycle in the address the view keeps up with a run that is still going.
  const show = (c: number) => go({ cycle: c >= last ? undefined : c }, true);
  const events = useMemo(() => {
    const map = new Map<number, string[]>();
    for (const e of run.schedule)
      map.set(e.cycle, [...(map.get(e.cycle) ?? []), e.event]);
    return map;
  }, [run.schedule]);

  useEffect(() => {
    if (!playing) return;
    if (cycle >= last) {
      setPlaying(false);
      return;
    }
    const timer = setTimeout(() => show(cycle + 1), 1300);
    return () => clearTimeout(timer);
  });
  const toggle = () => {
    if (!playing && cycle >= last) go({ cycle: 1 }, true);
    setPlaying(!playing);
  };
  useKeys((key, event) => {
    if (last < 1) return;
    if (key === "ArrowLeft" && cycle > 1) show(cycle - 1);
    else if (key === "ArrowRight" && cycle < last) show(cycle + 1);
    else if (
      key === " " &&
      !(event.target as HTMLElement).closest("button,a,summary,[tabindex]")
    ) {
      event.preventDefault();
      toggle();
    }
  });
  useEffect(() => {
    const box = track.current;
    const dot = box?.querySelector<HTMLElement>("[aria-current]");
    if (box && dot) box.scrollLeft = dot.offsetLeft - box.clientWidth / 2;
  }, [cycle, run.run_id]);

  if (!last)
    return (
      <p className="meta truncate">
        {run.status === "running"
          ? "First answers are on their way"
          : "No finished cycles"}
      </p>
    );
  return (
    <div className="strip" role="group" aria-label={`Cycles of ${title(run)}`}>
      {last > 1 && (
        <button
          type="button"
          className="tool"
          aria-label={playing ? "Pause" : "Play through the cycles"}
          title={playing ? "Pause" : "Play (space)"}
          onClick={toggle}
        >
          {playing ? <Pause /> : <Play />}
        </button>
      )}
      {total > 30 ? (
        <input
          type="range"
          className="strip-range"
          aria-label={`${stepWord(run)} on screen`}
          aria-valuetext={stepName(run, cycle)}
          min={1}
          max={last}
          value={cycle}
          onChange={(e) => show(e.target.valueAsNumber)}
        />
      ) : (
        <div className="strip-track" ref={track}>
          {Array.from({ length: total }, (_, i) => i + 1).map((c) => (
            <button
              key={c}
              type="button"
              className="dot"
              data-planned={c > last || undefined}
              data-shared={(run.fork_cycle ?? 0) >= c || undefined}
              data-event={events.has(c) || undefined}
              aria-current={c === cycle ? "step" : undefined}
              disabled={c > last}
              aria-label={[stepName(run, c), ...(events.get(c) ?? [])].join(
                ": ",
              )}
              title={[stepName(run, c), ...(events.get(c) ?? [])].join("\n")}
              onClick={() => show(c)}
            />
          ))}
        </div>
      )}
      <output className="strip-name">
        {stepName(run, cycle)}{" "}
        <span className="text-muted-foreground">of {total}</span>
      </output>
    </div>
  );
}

export function RunBar({ children }: { children?: ReactNode }) {
  const { run, cycle, open } = useZell();
  return (
    <div className="runbar">
      <RunPicker />
      {run && <CycleStrip run={run} />}
      <div className="runbar-tools">
        {children}
        {run?.can_branch && (
          <button
            type="button"
            className="button small"
            title="Try something different from this point (B)"
            onClick={() => open({ fork: run.run_id, cycle })}
          >
            <GitBranch />
            <span className="wide-only">Branch</span>
          </button>
        )}
      </div>
    </div>
  );
}
