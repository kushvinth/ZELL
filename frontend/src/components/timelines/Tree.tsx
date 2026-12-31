import { useEffect, useMemo, type KeyboardEvent } from "react";
import type { Run } from "@/lib/api";
import { ARMS, capital, stepName, stepWord, title } from "@/lib/format";
import { useMedia, useWidth } from "@/lib/hooks";
import { useZell } from "@/lib/store";
import { families } from "../RunBar";
import { Status } from "../ui";

const INK = {
  original: "hsl(var(--foreground))",
  changed: "var(--changed)",
  unchanged: "var(--unchanged)",
};
const ink = (run: Run) => INK[run.arm ?? "original"];

/** A study as it grew: one row per run, one column per cycle, and a curve where each branch left. */
export function Tree() {
  const { runs, run, cycle, go } = useZell();
  const phone = useMedia("(max-width: 767px)");
  const [grid, width] = useWidth<HTMLDivElement>();
  const rows = useMemo(
    () =>
      families(runs).find((family) =>
        family.some((f) => f.run.run_id === run?.run_id),
      ) ?? [],
    [runs, run?.run_id],
  );
  // Keep the cycle on screen in view when the study is wider than the window.
  useEffect(() => {
    const box = grid.current;
    const dot = box?.querySelector<HTMLElement>("[aria-current=step]");
    if (box && dot) box.scrollLeft = dot.offsetLeft - box.clientWidth / 2 - 40;
  }, [grid, run?.run_id, cycle, width]);
  if (!run || !rows.length) return null;
  const last = Math.max(
    ...rows.map((r) => Math.max(r.run.cycles, r.run.last_cycle)),
  );
  // As wide as the results below it, and wider only when a long run needs it.
  const room = Math.min(width, 904);
  // Names take the room the cycles leave.
  const spare = room - 24 - last * 88;
  const label = Math.max(phone ? 132 : 260, Math.min(340, spare));
  const col = Math.max(44, Math.min(120, (room - label - 24) / last));
  const short = col < 64;
  // Studies with many branches get one line of text per row, so the results stay in sight.
  const dense = rows.length > 5;
  const line = dense ? 44 : 60;
  const X = (c: number) => (c - 0.5) * col;
  const Y = (i: number) => i * line + line / 2;
  const row = new Map(rows.map((r, i) => [r.run.run_id, i]));
  const first = (r: Run) => (r.fork_cycle ?? 0) + 1;

  const move = (e: KeyboardEvent) => {
    const [dx, dy] = {
      ArrowLeft: [-1, 0],
      ArrowRight: [1, 0],
      ArrowUp: [0, -1],
      ArrowDown: [0, 1],
    }[e.key] ?? [0, 0];
    if (!dx && !dy) return;
    e.preventDefault();
    e.stopPropagation();
    let i = row.get(run.run_id)!;
    let c = cycle + dx;
    // Stepping back past the branch point lands on the run it came from.
    if (c < first(rows[i].run) && rows[i].run.parent_run_id)
      i = row.get(rows[i].run.parent_run_id!) ?? i;
    for (i += dy; rows[i]; i += dy) {
      const r = rows[i].run;
      if (!dy || r.last_cycle >= first(r)) break;
    }
    const target = rows[i]?.run;
    if (!target) return;
    c = Math.max(first(target), Math.min(c, target.last_cycle));
    if (c > target.last_cycle || c < 1) return;
    go({ run: target.run_id, cycle: c }, true);
    requestAnimationFrame(() =>
      grid.current?.querySelector<HTMLElement>("[aria-current=step]")?.focus(),
    );
  };

  return (
    <div
      className="tree"
      ref={grid}
      role="group"
      aria-label="Timelines of this study"
      onKeyDown={move}
    >
      <div
        className="tree-inner"
        style={{ width: Math.max(room, label + last * col + 24) }}
      >
        <div className="tree-head">
          <span className="tree-corner" style={{ width: label }}>
            {short && capital(stepWord(run))}
          </span>
          {Array.from({ length: last }, (_, i) => (
            <span key={i} style={{ width: col }}>
              {short ? i + 1 : stepName(run, i + 1)}
            </span>
          ))}
        </div>
        <div className="relative">
          <svg
            className="tree-lines"
            style={{ left: label }}
            width={last * col}
            height={rows.length * line}
            aria-hidden="true"
          >
            {rows.map(({ run: r }, i) => {
              const y = Y(i);
              const from = row.get(r.parent_run_id ?? "");
              const start = first(r);
              const end = Math.max(r.last_cycle, start - 1);
              return (
                <g
                  key={r.run_id}
                  stroke={ink(r)}
                  fill="none"
                  strokeWidth={r.run_id === run.run_id ? 3 : 2}
                >
                  {from != null && r.fork_cycle ? (
                    <path
                      d={`M${X(r.fork_cycle)} ${Y(from)}C${X(r.fork_cycle) + col * 0.6} ${Y(from)} ${X(start) - col * 0.6} ${y} ${X(start)} ${y}`}
                    />
                  ) : from != null ? (
                    <path
                      d={`M0 ${Y(from)}C${col * 0.4} ${Y(from)} 0 ${y} ${X(start)} ${y}`}
                    />
                  ) : null}
                  {end > start && <path d={`M${X(start)} ${y}H${X(end)}`} />}
                  {r.cycles > end && (
                    <path
                      d={`M${X(Math.max(end, start))} ${y}H${X(r.cycles)}`}
                      strokeDasharray="2 6"
                      opacity={0.6}
                    />
                  )}
                </g>
              );
            })}
          </svg>
          {rows.map(({ run: r, depth }) => {
            const events = new Set(r.schedule.map((e) => e.cycle));
            const active = r.run_id === run.run_id;
            return (
              <div
                key={r.run_id}
                className="tree-row"
                data-active={active || undefined}
                style={{ height: line }}
              >
                <button
                  type="button"
                  className="tree-name"
                  style={{
                    width: label,
                    paddingLeft: 12 + (phone ? 0 : Math.min(depth, 3) * 12),
                  }}
                  aria-pressed={active}
                  title={title(r)}
                  onClick={() => go({ run: r.run_id })}
                >
                  {dense ? (
                    <span className="row min-w-0">
                      <i style={{ background: ink(r) }} />
                      <span className="truncate font-medium">
                        {r.arm === "unchanged" ? ARMS.unchanged : title(r)}
                      </span>
                      {r.status !== "completed" && <Status run={r} />}
                    </span>
                  ) : (
                    <>
                      <span className="truncate font-medium">{title(r)}</span>
                      <span className="meta row gap-1.5">
                        <i style={{ background: ink(r) }} />
                        <span className="truncate">
                          {ARMS[r.arm ?? "original"]}
                        </span>
                        {r.status !== "completed" && <Status run={r} />}
                      </span>
                    </>
                  )}
                </button>
                {Array.from({ length: last }, (_, i) => i + 1).map((c) => {
                  const there = c >= first(r) && c <= r.cycles;
                  const done = c <= r.last_cycle;
                  const here = active && c === cycle && there;
                  return (
                    <span key={c} className="tree-cell" style={{ width: col }}>
                      {there && (
                        <button
                          type="button"
                          className="tree-dot"
                          style={{ color: ink(r) }}
                          disabled={!done}
                          data-planned={!done || undefined}
                          data-event={events.has(c) || undefined}
                          aria-current={here ? "step" : undefined}
                          tabIndex={here ? 0 : -1}
                          aria-label={`${stepName(r, c)}, ${title(r)}`}
                          title={[
                            stepName(r, c),
                            ...r.schedule
                              .filter((e) => e.cycle === c)
                              .map((e) => e.event),
                          ].join("\n")}
                          onClick={() => go({ run: r.run_id, cycle: c })}
                        />
                      )}
                    </span>
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
