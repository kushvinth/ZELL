import { useMemo, useState } from "react";
import { Plus } from "lucide-react";
import {
  runPath,
  send,
  type Comparison as Data,
  type Metric,
  type Run,
  type Spread,
} from "@/lib/api";
import {
  CONDITIONS,
  METRICS,
  METRIC_KEYS,
  capital,
  condition,
  count,
  gap,
  level,
  place,
  stepName,
  stepWord,
  title,
  told,
} from "@/lib/format";
import { useAction, useRequest } from "@/lib/hooks";
import { useLive, useZell } from "@/lib/store";
import { Effects, Figure, Lines } from "../Charts";
import { Chain } from "../graph/Chain";
import { Portrait } from "../Portrait";
import { ExportMenu } from "../ExportMenu";
import { Choices, Empty, Problem, Status, Waiting } from "../ui";
import { Repeats } from "./Repeats";

export function changeText(
  data: Data,
  run: Run,
): { what: string; when: string }[] {
  const c = data.change;
  if (!c) return [];
  return [
    ...c.added.map((e) => ({
      what: e.event,
      when: `Added in ${stepName(run, e.cycle).toLowerCase()}${e.audience ? `, told to ${told(e.audience)}` : ""}`,
    })),
    ...c.removed.map((e) => ({
      what: e.event,
      when: `Removed from ${stepName(run, e.cycle).toLowerCase()}`,
    })),
    ...c.retold.map((e) => ({
      what: e.event,
      when: `Told to ${told(e.audience)} instead of ${told(e.before)}`,
    })),
    ...Object.entries(c.conditions).map(([k, [from, to]]) => ({
      what: `${CONDITIONS[k] ?? capital(k)}: ${condition(k, from)} → ${condition(k, to)}`,
      when: `From ${stepName(run, data.fork_cycle + 1).toLowerCase()}`,
    })),
    ...(c.model
      ? [{ what: `${c.model[0]} → ${c.model[1]}`, when: "Another model" }]
      : []),
  ];
}

export function Comparison({ run }: { run: Run }) {
  const { runs, go, reload, notify } = useZell();
  const { poke } = useLive();
  const [span, setSpan] = useState<"last" | "all">("last");
  const [metric, setMetric] = useState<Metric>("leaving");
  const family = runs.filter(
    (r) =>
      r.parent_run_id === run.parent_run_id && r.fork_cycle === run.fork_cycle,
  );
  const version = family
    .map((r) => `${r.run_id}:${r.last_cycle}:${r.status}`)
    .join();
  const { data, error, loading, retry } = useRequest<Data>(
    `${runPath(run.run_id)}/compare?window=${span}`,
    version,
  );
  const spread = useRequest<Spread>(
    data?.reach ? `${runPath(run.run_id)}/spread` : null,
    version,
  );
  const [allPeople, setAllPeople] = useState(false);
  const act = useAction();

  const changes = useMemo(
    () => (data ? changeText(data, run) : []),
    [data, run],
  );
  if (loading) return <Waiting>Comparing the timelines</Waiting>;
  if (error && !data) return <Problem text={error} retry={retry} />;
  if (!data) return null;

  const step = stepWord(run);
  const going = data.arms.some(
    (a) => a.status === "running" || a.status === "queued",
  );
  const reruns = data.arms.filter(
    (a) => a.arm === "unchanged" && !a.original,
  ).length;
  const more = () =>
    act.run(async () => {
      await send("POST", `${runPath(data.parent.run_id)}/fork`, {
        cycle: data.fork_cycle,
        until: data.horizon,
        repeats: 0,
        reruns: Math.min(3, reruns + 1),
      });
      await reload();
      poke();
      notify(
        "Rerunning the original unchanged. The comparison updates when it finishes.",
      );
    });
  const turned = data.people.filter((p) => Object.keys(p.flips).length);
  const differ = data.people.filter((p) => p.differs || turned.includes(p));
  const listed = allPeople
    ? differ
    : (turned.length ? turned : differ).slice(0, 8);
  const curve = data.curve;
  const read = (key: "changed" | "control" | "low" | "high") =>
    curve.map((p) => p[metric]?.[key] ?? null);
  // The shared past belongs to both, so it is drawn once and the change starts where they part.
  const joined = read("changed").map((v, i) =>
    curve[i].cycle === data.fork_cycle ? read("control")[i] : v,
  );

  return (
    <div className="comparison">
      <header className="space-y-2">
        <p className="meta">
          “{data.parent.label || data.parent.event_name}”, branched after{" "}
          {stepName(run, data.fork_cycle).toLowerCase()}
        </p>
        {data.effects.length ? (
          <h1>{data.finding}</h1>
        ) : (
          <h1>
            {going ? "Waiting for the first answers" : "Nothing to compare yet"}
          </h1>
        )}
        <ul className="space-y-1">
          {changes.map((c) => (
            <li key={c.what}>
              <span className="text-muted-foreground">{c.when}: </span>
              {c.what}
            </li>
          ))}
        </ul>
      </header>

      {going && !data.effects.length && (
        <Waiting>{`Both timelines need to finish ${stepName(run, data.fork_cycle + 1).toLowerCase()}`}</Waiting>
      )}

      {!!data.effects.length && (
        <section>
          <div className="figure-head">
            <div>
              <h2>What the change did</h2>
              <p className="meta">
                {count(data.agents, "person", "people")} in both timelines
                {span === "last"
                  ? `, at ${stepName(run, data.cycle).toLowerCase()}`
                  : `, averaged from ${stepName(run, data.fork_cycle + 1).toLowerCase()} to ${stepName(run, data.cycle).toLowerCase()}`}
              </p>
            </div>
            {data.cycle > data.fork_cycle + 1 && (
              <Choices
                label="Period"
                value={span}
                onChange={setSpan}
                options={[
                  ["last", stepName(run, data.cycle)],
                  ["all", "Since the branch"],
                ]}
              />
            )}
          </div>
          <Effects
            effects={data.effects}
            selected={metric}
            onSelect={setMetric}
          />
        </section>
      )}

      {!!data.effects.length && curve.length > 1 && (
        <Figure
          title={METRICS[metric].label}
          about={
            metric === "mood"
              ? `Average, compared with an ordinary ${step}`
              : "Share of people"
          }
          actions={
            <select
              className="field w-auto"
              aria-label="Measure"
              value={metric}
              onChange={(e) => setMetric(e.target.value as Metric)}
            >
              {METRIC_KEYS.map((m) => (
                <option key={m} value={m}>
                  {METRICS[m].label}
                </option>
              ))}
            </select>
          }
          legend={[
            { label: "With the change", color: "var(--changed)" },
            { label: "Without it", color: "var(--unchanged)" },
            ...(read("low").some((v) => v != null)
              ? [
                  {
                    label: "Range of unchanged runs",
                    color: "hsl(var(--muted-foreground))",
                    kind: "area" as const,
                  },
                ]
              : []),
          ]}
          table={{
            head: [capital(step), "With", "Without", "Unchanged runs"],
            rows: curve.map((p) => [
              stepName(run, p.cycle),
              level(metric, p[metric]?.changed),
              level(metric, p[metric]?.control),
              p[metric]?.low != null
                ? `${level(metric, p[metric].low)} to ${level(metric, p[metric].high)}`
                : "–",
            ]),
          }}
        >
          <Lines
            metric={metric}
            names={curve.map((p) => stepName(run, p.cycle))}
            series={[
              {
                label: "Without it",
                color: "var(--unchanged)",
                values: read("control"),
              },
              {
                label: "With the change",
                color: "var(--changed)",
                values: joined,
              },
            ]}
            band={{
              label: "Unchanged runs",
              low: read("low"),
              high: read("high"),
            }}
            split={data.fork_cycle ? data.fork_cycle - 1 : undefined}
            height={260}
            describe={`${METRICS[metric].label} in both timelines, by ${step}`}
          />
        </Figure>
      )}

      {!!data.effects.length && (
        <Repeats run={run} metric={metric} span={span} />
      )}

      {!!listed.length && (
        <section>
          <div className="figure-head">
            <div>
              <h2>
                {turned.length
                  ? "Who decided differently"
                  : "Who acted differently"}
              </h2>
              <p className="meta">
                {turned.length
                  ? `${turned.length} of ${data.people.length} left, stayed or changed their trust in only one timeline`
                  : `Nobody turned around, but ${differ.length} of ${data.people.length} did something else`}
              </p>
            </div>
          </div>
          <ul className="flips">
            {listed.map((p) => (
              <li key={p.agent_id}>
                <button
                  type="button"
                  className="person"
                  onClick={() =>
                    go({ tab: "worlds", run: run.run_id, agent: p.agent_id })
                  }
                >
                  <Portrait id={p.agent_id} size={40} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{p.name}</span>
                    <span className="meta block truncate">
                      {[p.role, place(p)].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                  <span className="meta turned">
                    {turned.includes(p)
                      ? Object.entries(p.flips).map(([key, arm]) => (
                          <span key={key} className="block">
                            {METRICS[key as Metric].label}{" "}
                            {arm === "changed"
                              ? "with the change"
                              : "without it"}
                          </span>
                        ))
                      : "Another action"}
                    {p.heard && (
                      <span className="block">
                        {
                          {
                            told: "Was told",
                            contact: "Heard from a contact",
                            news: "Read the news",
                          }[p.heard.via]
                        }
                      </span>
                    )}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {differ.length > listed.length && (
            <button
              type="button"
              className="button mt-3"
              onClick={() => setAllPeople(true)}
            >
              Show all {differ.length}
            </button>
          )}
        </section>
      )}

      {data.reach && spread.data && (
        <section>
          <h2>How word of it spread</h2>
          <p className="mb-4">
            {data.reach.flipped_reached} of the {data.reach.reached} who heard
            decided differently
            {data.reach.of > data.reach.reached
              ? `, against ${data.reach.flipped_rest} of the ${data.reach.of - data.reach.reached} who didn’t`
              : ""}
            .
          </p>
          <Chain
            spread={{
              ...spread.data,
              events: spread.data.events.filter((e) =>
                [...data.change!.added, ...data.change!.retold].some(
                  (a) => a.index === e.index,
                ),
              ),
            }}
            run={run}
          />
        </section>
      )}

      {!!data.groups.length && (
        <details>
          <summary>
            <h2 className="inline">Differences by group</h2>
          </summary>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th>Group</th>
                  <th>People</th>
                  {METRIC_KEYS.map((m) => (
                    <th key={m}>{METRICS[m].label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.groups.map((g) => (
                  <tr key={`${g.by}${g.value}`}>
                    <td>
                      <span className="text-muted-foreground">{g.by}: </span>
                      {capital(g.value)}
                    </td>
                    <td>{g.n}</td>
                    {METRIC_KEYS.map((m) => (
                      <td key={m}>{gap(m, g[m], false)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="meta mt-2">
            Points of a percentage, or steps of mood. Small groups swing widely,
            so treat these as leads.
          </p>
        </details>
      )}

      <section>
        <div className="figure-head">
          <h2>Runs compared</h2>
          <div className="row flex-wrap">
            {reruns < 3 && !going && (
              <button
                type="button"
                className="button small"
                disabled={act.busy}
                title="Rerun the original with another seed to see how much results move by chance"
                onClick={more}
              >
                <Plus />
                Unchanged rerun
              </button>
            )}
            <ExportMenu run={run} />
          </div>
        </div>
        <Problem text={act.error} />
        <ul className="arms">
          {data.arms.map((a) => {
            const r = runs.find((x) => x.run_id === a.run_id);
            return (
              <li key={a.run_id}>
                <button type="button" onClick={() => go({ run: a.run_id })}>
                  <i
                    style={{
                      background:
                        a.arm === "changed"
                          ? "var(--changed)"
                          : "var(--unchanged)",
                    }}
                  />
                  <span className="min-w-0 flex-1 truncate">
                    {a.original
                      ? `${r ? title(r) : "Original"} (original)`
                      : a.arm === "changed"
                        ? (a.label ?? "Changed")
                        : "Unchanged rerun"}
                  </span>
                  <span className="meta">seed {a.seed}</span>
                  <Status run={a} />
                </button>
                {a.error && <Problem text={a.error} />}
              </li>
            );
          })}
        </ul>
        <ul className="notes">
          {data.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      </section>
    </div>
  );
}

export function NothingToCompare({ run }: { run: Run }) {
  const { open, cycle } = useZell();
  return (
    <Empty
      title="One timeline so far"
      action={
        run.can_branch ? (
          <button
            type="button"
            className="button primary"
            onClick={() => open({ fork: run.run_id, cycle })}
          >
            Branch this run
          </button>
        ) : undefined
      }
    >
      {run.can_branch
        ? `Choose a ${stepWord(run)}, change one thing, and the same people carry on in a second timeline. You’ll see who decided differently, and whether it’s more than chance.`
        : "This run was recorded before ZELL saved checkpoints, so it can be read but not branched. New runs can."}
    </Empty>
  );
}
