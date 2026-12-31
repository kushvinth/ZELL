import { useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  Ellipsis,
  Pencil,
  Pin,
  Play,
  Square,
  Trash2,
  TriangleAlert,
  Users,
} from "lucide-react";
import { DropdownMenu } from "radix-ui";
import {
  runPath,
  send,
  type Health,
  type Run,
  type RunDetail,
  type Spread,
} from "@/lib/api";
import {
  ARMS,
  CONDITIONS,
  ago,
  brief,
  capital,
  condition,
  count,
  level,
  stepName,
  stepWord,
  title,
} from "@/lib/format";
import { useAction, useRequest } from "@/lib/hooks";
import { MEASURES, useScene } from "@/lib/scene";
import { useLive, useZell, versionOf } from "@/lib/store";
import { Bars, Columns, Figure, Lines } from "../Charts";
import { Dialog } from "../Dialog";
import { RunBar } from "../RunBar";
import { Empty, Problem, Status, Waiting } from "../ui";
import { Answers } from "./Answers";
import { ExportMenu } from "../ExportMenu";

export default function DashboardView() {
  const { run, runs, agents, setDrawer } = useZell();
  return (
    <div className="view">
      <RunBar />
      <div className="scroll">
        {run ? (
          <div className="page">
            <RunPage key={run.run_id} run={run} />
          </div>
        ) : (
          (!!runs.length || !!agents.length) && (
            <Empty
              title="No run open"
              action={
                <button
                  type="button"
                  className="button primary"
                  onClick={() => setDrawer("study")}
                >
                  New study
                </button>
              }
            >
              {runs.length
                ? "Choose a run above to read its results."
                : "Give your people an event, and their answers are summed up here."}
            </Empty>
          )
        )}
      </div>
    </div>
  );
}

function RunPage({ run }: { run: Run }) {
  const { cycle, go } = useZell();
  const version = versionOf(run);
  const path = runPath(run.run_id);
  const detail = useRequest<RunDetail>(path, `${version}${run.notes ?? ""}`);
  const health = useRequest<Health>(
    run.last_cycle ? `${path}/health` : null,
    version,
  );
  const spread = useRequest<Spread>(
    run.last_cycle && run.can_branch ? `${path}/spread` : null,
    version,
  );
  const { now } = useScene();
  const step = stepWord(run);
  const points = run.points;
  const names = points.map((p) => stepName(run, p.cycle));
  const here = points.findIndex((p) => p.cycle === cycle);
  const at = points[here];
  const before = points[here - 1];
  const delta = (key: "leaving" | "trust_fell") => {
    if (!at || !before?.answers || !at.answers) return "";
    const d = Math.round(
      100 * (at[key] / at.answers - before[key] / before.answers),
    );
    return d
      ? `${d > 0 ? "+" : "−"}${Math.abs(d)} points since ${stepName(run, before.cycle).toLowerCase()}`
      : `Same as ${stepName(run, before.cycle).toLowerCase()}`;
  };
  const feelings = useMemo(() => {
    const n = new Map<string, number>();
    for (const { emotion } of now.values())
      if (emotion) n.set(emotion, (n.get(emotion) ?? 0) + 1);
    return [...n].sort((a, b) => b[1] - a[1]);
  }, [now]);
  const goals = useMemo(() => {
    const n = new Map<string, number>();
    for (const { leaving, to } of now.values())
      if (leaving)
        n.set(
          to?.name ?? "Somewhere else",
          (n.get(to?.name ?? "Somewhere else") ?? 0) + 1,
        );
    return [...n].sort((a, b) => b[1] - a[1]);
  }, [now]);
  const answered = now.size;
  const news = detail.data?.bulletins.filter((b) => b.cycle === cycle) ?? [];
  const share = (key: "leaving" | "trust_fell") =>
    points.map((p) => (p.answers ? p[key] / p.answers : null));

  return (
    <div className="dashboard">
      <Head run={run} />
      {!run.last_cycle ? (
        run.status === "running" || run.status === "queued" ? (
          <Waiting>
            {run.status === "queued"
              ? "Waiting for its turn"
              : `Results appear when the first ${step} has finished`}
          </Waiting>
        ) : (
          <p className="text-muted-foreground">
            No {step} was finished, so there are no results.
          </p>
        )
      ) : (
        <>
          <h2 className="sr-only">{stepName(run, cycle)} in numbers</h2>
          {at && (
            <dl className="stats">
              <div>
                <dt>Leaving home</dt>
                <dd>
                  {at.leaving} <span>of {at.answers}</span>
                </dd>
                <dd className="meta">
                  {delta("leaving") || `In the first ${step}`}
                </dd>
              </div>
              <div>
                <dt>Lost trust</dt>
                <dd>
                  {at.trust_fell} <span>of {at.answers}</span>
                </dd>
                <dd className="meta">
                  {delta("trust_fell") || `In the first ${step}`}
                </dd>
              </div>
              <div>
                <dt>Mood</dt>
                <dd>{level("mood", at.mood)}</dd>
                <dd className="meta">
                  From −2, much worse than usual, to 2, much better
                </dd>
              </div>
              <div>
                <dt>Most common feeling</dt>
                <dd>{feelings[0] ? capital(feelings[0][0]) : "–"}</dd>
                <dd className="meta">
                  {feelings[0]
                    ? `${feelings[0][1]} of ${count(answered, "person", "people")}`
                    : ""}
                </dd>
              </div>
            </dl>
          )}

          <Figure
            title="Leaving and losing trust"
            about={`Share of people, by ${step}`}
            legend={MEASURES}
            table={{
              head: [capital(step), "Answers", "Leaving", "Lost trust", "Mood"],
              rows: points.map((p) => [
                stepName(run, p.cycle),
                p.answers,
                p.leaving,
                p.trust_fell,
                level("mood", p.mood),
              ]),
            }}
          >
            <Lines
              metric="leaving"
              names={names}
              active={here < 0 ? undefined : here}
              split={
                run.fork_cycle && run.fork_cycle <= points.length
                  ? run.fork_cycle - 1
                  : undefined
              }
              series={[
                { ...MEASURES[0], values: share("leaving") },
                { ...MEASURES[1], values: share("trust_fell") },
              ]}
              height={250}
              describe={`Share of people leaving home and losing trust, by ${step}`}
            />
          </Figure>

          <div className="pair">
            {points.some((p) => p.mood != null) && (
              <Figure
                title="Mood"
                about={`Average, compared with an ordinary ${step}`}
                table={{
                  head: [capital(step), "Mood"],
                  rows: points.map((p) => [
                    stepName(run, p.cycle),
                    level("mood", p.mood),
                  ]),
                }}
              >
                <Lines
                  metric="mood"
                  names={names}
                  active={here < 0 ? undefined : here}
                  series={[
                    {
                      label: "Mood",
                      color: "hsl(var(--foreground))",
                      values: points.map((p) => p.mood),
                    },
                  ]}
                  height={190}
                  describe={`Average mood by ${step}`}
                />
              </Figure>
            )}
            {!!feelings.length && (
              <section>
                <h3>How people feel in {stepName(run, cycle).toLowerCase()}</h3>
                <div className="mt-4">
                  <Bars
                    max={feelings[0][1] / answered}
                    rows={feelings.slice(0, 6).map(([name, n]) => ({
                      label: capital(name),
                      parts: [{ share: n / answered, note: String(n) }],
                    }))}
                  />
                </div>
              </section>
            )}
          </div>

          <div className="pair">
            {!!goals.length && (
              <section>
                <h3>Where they want to go</h3>
                <div className="mt-4">
                  <Bars
                    max={goals[0][1] / answered}
                    rows={goals.slice(0, 6).map(([name, n]) => ({
                      label: name,
                      parts: [{ share: n / answered, note: String(n) }],
                    }))}
                  />
                </div>
              </section>
            )}
            {!!news.length && (
              <section>
                <h3>In the news</h3>
                <ul className="mt-3 space-y-3">
                  {news.map((b, i) => (
                    <li key={i}>
                      <p>{b.content}</p>
                      <p className="meta">
                        {b.place === "World"
                          ? "Read everywhere"
                          : `Read in ${b.place}`}
                      </p>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </div>

          {!!spread.data?.events.length && (
            <Reach run={run} spread={spread.data} />
          )}
          <Checks
            health={health.data}
            error={health.error}
            retry={health.retry}
          />
          <Answers run={run} />
        </>
      )}
      <Notes run={run} />
      {run.arm === "changed" && (
        <button
          type="button"
          className="link"
          onClick={() => go({ view: "timelines" })}
        >
          Compare this branch with its unchanged timeline
        </button>
      )}
    </div>
  );
}

function Head({ run }: { run: Run }) {
  const { runs, go, open, reload, notify, options } = useZell();
  const { poke, status } = useLive();
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [resuming, setResuming] = useState(false);
  const [name, setName] = useState(title(run));
  const [cycles, setCycles] = useState(run.cycles);
  const act = useAction();
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => void field.current?.select(), [editing]);
  const step = stepWord(run);
  const active = run.status === "running" || run.status === "queued";
  const below = useMemo(() => {
    const ids = new Set([run.run_id]);
    // The list is newest first, so parents come after their branches.
    for (const r of [...runs].reverse())
      if (r.parent_run_id && ids.has(r.parent_run_id)) ids.add(r.run_id);
    return ids.size - 1;
  }, [runs, run.run_id]);
  const change = (body: object) =>
    act.run(async () => {
      await send("PATCH", runPath(run.run_id), body);
      await reload();
    });
  const parent = runs.find((r) => r.run_id === run.parent_run_id);
  const earlier = runs.find((r) => r.run_id === run.repeat_of);
  const conditions = Object.entries(run.conditions).filter(
    ([k, v]) =>
      v != null &&
      k !== "step" &&
      !(k === "news" && v === "neutral") &&
      !(k === "contacts" && v === true),
  );
  return (
    <header className="space-y-3">
      <div className="run-title">
        {editing ? (
          <form
            className="row flex-1"
            onSubmit={(e) => {
              e.preventDefault();
              void change({ label: name.trim() || null }).then(
                (ok) => ok && setEditing(false),
              );
            }}
          >
            <input
              ref={field}
              className="field"
              aria-label="Name of this run"
              maxLength={120}
              value={name}
              onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => e.key === "Escape" && setEditing(false)}
            />
            <button className="button primary" disabled={act.busy}>
              Save
            </button>
          </form>
        ) : (
          <h1 className="flex-1">{title(run)}</h1>
        )}
        <div className="row">
          {active ? (
            <button
              type="button"
              className="button small"
              disabled={
                act.busy || (status?.run_id === run.run_id && status.stopping)
              }
              onClick={() =>
                act
                  .run(() => send("POST", `${runPath(run.run_id)}/stop`))
                  .then(poke)
              }
            >
              <Square />
              {status?.run_id === run.run_id && status.stopping
                ? "Stopping"
                : "Stop"}
            </button>
          ) : (
            run.can_branch && (
              <button
                type="button"
                className="button small"
                onClick={() => {
                  setCycles(
                    Math.max(
                      run.cycles,
                      run.last_cycle + (run.last_cycle >= run.cycles ? 2 : 0),
                    ),
                  );
                  setResuming(true);
                }}
              >
                <Play />
                {run.last_cycle < run.cycles ? "Resume" : "Run longer"}
              </button>
            )
          )}
          {!!run.last_cycle && <ExportMenu run={run} />}
          <DropdownMenu.Root>
            <DropdownMenu.Trigger className="tool" aria-label="More">
              <Ellipsis />
            </DropdownMenu.Trigger>
            <DropdownMenu.Content
              className="floating menu"
              align="end"
              sideOffset={4}
              collisionPadding={12}
            >
              <DropdownMenu.Item
                onSelect={() => {
                  setName(title(run));
                  setEditing(true);
                }}
              >
                <Pencil />
                Rename
              </DropdownMenu.Item>
              <DropdownMenu.Item
                onSelect={() => void change({ pinned: !run.pinned })}
              >
                <Pin />
                {run.pinned ? "Unpin" : "Pin to the top"}
              </DropdownMenu.Item>
              {run.can_branch && run.arm !== "unchanged" && (
                <DropdownMenu.Item
                  onSelect={() => open({ repeat: run.run_id })}
                >
                  <Users />
                  Repeat with other people
                </DropdownMenu.Item>
              )}
              <DropdownMenu.Item
                className="text-destructive"
                disabled={active}
                onSelect={() => setDeleting(true)}
              >
                <Trash2 />
                Delete
              </DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Root>
        </div>
      </div>
      <p className="meta row flex-wrap gap-x-3">
        <Status run={run} />
        {run.arm && run.arm !== "original" && <span>{ARMS[run.arm]}</span>}
        <span>{count(run.agent_count, "person", "people")}</span>
        <span>
          {run.last_cycle} of {count(run.cycles, step)}
        </span>
        <span>Year {run.year}</span>
        {run.model && <span>{run.model}</span>}
        {run.seed != null && <span>Seed {run.seed}</span>}
        <span>{capital(ago(run.started_at))}</span>
      </p>
      {parent && (
        <p className="meta">
          Branched from{" "}
          <button
            type="button"
            className="link"
            onClick={() => go({ run: parent.run_id })}
          >
            {title(parent)}
          </button>{" "}
          after {stepName(run, run.fork_cycle ?? 0).toLowerCase()}
        </p>
      )}
      {earlier && (
        <p className="meta">
          Repeats{" "}
          <button
            type="button"
            className="link"
            onClick={() => go({ run: earlier.run_id })}
          >
            {title(earlier)}
          </button>{" "}
          with other people
        </p>
      )}
      <ol className="schedule">
        {run.schedule.map((e, i) => (
          <li key={i}>
            <span className="meta">{stepName(run, e.cycle)}</span>
            <span>{e.event}</span>
          </li>
        ))}
        {!!conditions.length && (
          <li>
            <span className="meta">Conditions</span>
            <span>
              {conditions
                .map(
                  ([k, v]) =>
                    `${CONDITIONS[k] ?? capital(k)} ${condition(k, v)}`,
                )
                .join(", ")}
            </span>
          </li>
        )}
      </ol>
      <Problem
        text={
          run.status === "failed" || run.status === "interrupted"
            ? (run.error ?? "")
            : ""
        }
      />
      <Problem text={act.error} />
      {deleting && (
        <Dialog title="Delete this run?" onClose={() => setDeleting(false)}>
          <p>
            “{title(run)}” and its answers
            {below
              ? `, along with ${count(below, "branch", "branches")} made from it,`
              : ""}{" "}
            will be deleted. This can’t be undone. Export a study file first if
            you might want it back.
          </p>
          <Problem text={act.error} />
          <div className="row justify-end mt-5">
            <button
              type="button"
              className="button"
              onClick={() => setDeleting(false)}
            >
              Keep it
            </button>
            <button
              type="button"
              className="button danger"
              disabled={act.busy}
              onClick={() =>
                void act.run(async () => {
                  const { deleted } = await send<{ deleted: string[] }>(
                    "DELETE",
                    runPath(run.run_id),
                  );
                  setDeleting(false);
                  go(
                    { run: parent?.run_id, cycle: undefined, agent: undefined },
                    true,
                  );
                  await reload();
                  notify(`Deleted ${count(deleted.length, "run")}.`);
                })
              }
            >
              Delete
            </button>
          </div>
        </Dialog>
      )}
      {resuming && (
        <Dialog
          title={
            run.last_cycle < run.cycles ? "Resume this run" : "Run for longer"
          }
          onClose={() => setResuming(false)}
        >
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              void act.run(async () => {
                await send("POST", `${runPath(run.run_id)}/resume`, { cycles });
                await reload();
                poke();
                setResuming(false);
              });
            }}
          >
            <p>
              Everyone carries on from{" "}
              {stepName(run, run.last_cycle).toLowerCase()} with their memories
              intact.
            </p>
            <label className="block">
              <span className="label">Run until {step}</span>
              <input
                className="field"
                type="number"
                inputMode="numeric"
                required
                min={run.last_cycle + 1}
                max={options?.max_cycles}
                value={cycles || ""}
                onChange={(e) => setCycles(e.target.valueAsNumber || 0)}
              />
            </label>
            <Problem text={act.error} />
            <div className="row justify-end">
              <button
                className="button primary"
                disabled={act.busy || cycles <= run.last_cycle}
              >
                {act.busy
                  ? "Starting"
                  : `Run ${count(Math.max(0, cycles - run.last_cycle), `more ${step}`)}`}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </header>
  );
}

function Reach({ run, spread }: { run: Run; spread: Spread }) {
  const [chosen, setChosen] = useState<number>();
  // An event everyone was told at once has little to show, so one that travelled comes first.
  const at =
    chosen ??
    Math.max(
      0,
      spread.events.findIndex((e) => e.curve.some((c) => c.contact || c.news)),
    );
  const event = spread.events[at] ?? spread.events[0];
  if (!event?.curve.length) return null;
  const { curve } = event;
  const parts = [
    ["Told directly", "told", "var(--mid)"],
    ["From someone they know", "contact", "hsl(var(--foreground))"],
    ["From the news", "news", "var(--third)"],
  ] as const;
  return (
    <Figure
      title="When people first heard"
      about={`${event.reached} of ${count(event.of, "person", "people")} know about it`}
      actions={
        spread.events.length > 1 && (
          <select
            className="field w-auto max-w-[240px]"
            aria-label="Event"
            value={at}
            onChange={(e) => setChosen(Number(e.target.value))}
          >
            {spread.events.map((e, i) => (
              <option key={e.index} value={i}>
                {stepName(run, e.cycle)}: {brief(e.event, 48)}
              </option>
            ))}
          </select>
        )
      }
      legend={parts.map(([label, , color]) => ({
        label,
        color,
        kind: "block" as const,
      }))}
      table={{
        head: [capital(stepWord(run)), ...parts.map(([label]) => label)],
        rows: curve.map((c) => [
          stepName(run, c.cycle),
          ...parts.map(([, key]) => c[key]),
        ]),
      }}
    >
      <Columns
        names={curve.map((c) => stepName(run, c.cycle))}
        series={parts.map(([label, key, color]) => ({
          label,
          color,
          values: curve.map((c) => c[key]),
        }))}
        describe="How many people first heard of the event in each cycle, and how"
      />
    </Figure>
  );
}

function Checks({
  health,
  error,
  retry,
}: {
  health?: Health;
  error: string;
  retry: () => void;
}) {
  if (error) return <Problem text={error} retry={retry} />;
  if (!health?.checks.length) return null;
  const bad = health.checks.filter((c) => !c.ok);
  return (
    <section>
      <h2>Can you trust this run?</h2>
      <p className="meta mb-3">
        {bad.length
          ? `${bad.length} of ${health.checks.length} checks need a look`
          : "No warning signs in the checks below"}
      </p>
      <ul className="checks">
        {health.checks.map((c) => (
          <li key={c.key}>
            <strong>
              {c.ok ? (
                <Check className="text-positive" aria-label="Fine" />
              ) : (
                <TriangleAlert
                  className="text-destructive"
                  aria-label="Needs a look"
                />
              )}
              {c.label}
            </strong>
            <p>{c.text}</p>
            {!c.ok && <p className="text-muted-foreground">{c.fix}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Notes({ run }: { run: Run }) {
  const { reload, notify } = useZell();
  const [text, setText] = useState(run.notes ?? "");
  const saved = useRef(run.notes ?? "");
  const act = useAction();
  const keep = () => {
    if (text === saved.current) return;
    void act.run(async () => {
      await send("PATCH", runPath(run.run_id), { notes: text });
      saved.current = text;
      await reload();
      notify("Notes saved. They’re part of every report you export.");
    });
  };
  return (
    <section>
      <label className="label" htmlFor="notes">
        Notes
      </label>
      <textarea
        id="notes"
        className="field"
        rows={4}
        maxLength={20000}
        placeholder="What you were testing, and what you make of it"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={keep}
      />
      <Problem text={act.error} retry={keep} />
    </section>
  );
}
