import { useState } from "react";
import { GitBranch, Users } from "lucide-react";
import {
  runPath,
  type Effect,
  type Metric,
  type Run,
  type Tried,
} from "@/lib/api";
import {
  METRICS,
  METRIC_KEYS,
  STATES,
  brief,
  capital,
  gap,
  level,
  stepName,
  stepWord,
  title,
  told,
} from "@/lib/format";
import { useRequest } from "@/lib/hooks";
import { useZell, versionOf } from "@/lib/store";
import { EffectKey, EffectRow, Figure, extent } from "../Charts";
import { ExportMenu } from "../ExportMenu";
import { Choices, Problem, Waiting } from "../ui";

/** Everything tried on one run, measured against the unchanged run or one another. */
export function SideBySide({ run, tried }: { run: Run; tried: Run[] }) {
  const { runs, go, open } = useZell();
  const [picked, setPicked] = useState<Metric>();
  const [span, setSpan] = useState<"last" | "all">("last");
  const [against, setAgainst] = useState("");
  const { data, error, loading, retry } = useRequest<Tried>(
    `${runPath(run.run_id)}/options?window=${span}${against ? `&against=${against}` : ""}`,
    runs
      .filter((r) => r === run || r.parent_run_id === run.run_id)
      .map((r) => `${r.run_id}:${versionOf(r)}`)
      .join(),
  );
  if (loading) return <Waiting>Comparing the options</Waiting>;
  if (error && !data) return <Problem text={error} retry={retry} />;
  if (!data) return null;

  const step = stepWord(run);
  const clear = (m: Metric) =>
    data.options.filter((o) =>
      o.effects.some((e) => e.metric === m && e.verdict === "clear"),
    ).length;
  // Start on the measure that says the most.
  const metric =
    picked ?? METRIC_KEYS.reduce((a, b) => (clear(b) > clear(a) ? b : a));
  // What each option added. One event told to different shares reads best in that order.
  const added = new Map(
    tried.map((r) => [
      r.run_id,
      r.schedule.find(
        (e) =>
          !run.schedule.some((x) => x.cycle === e.cycle && x.event === e.event),
      ),
    ]),
  );
  const [one, ...others] = [...added.values()];
  const doses = !!one && others.every((e) => e?.event === one.event);
  // Otherwise from the largest fall to the largest rise, then those without answers.
  const place = (o: (typeof data.options)[number], e?: Effect) =>
    doses ? (added.get(o.run_id)?.audience?.share ?? 1) : (e?.effect ?? 9);
  const rows = data.options
    .map((o) => ({
      ...o,
      effect: o.effects.find((e) => e.metric === metric),
    }))
    .sort((a, b) => place(a, a.effect) - place(b, b.effect));
  const reach = extent(
    metric,
    rows.map((o) => o.effect),
  );
  const cycles = new Set(
    rows.filter((o) => o.effects.length).map((o) => o.cycle),
  );
  const rival = tried.find((r) => r.run_id === data.against);
  const going = rows.some((o) => ["queued", "running"].includes(o.status));
  const about = ({ effect: e, status, cycle }: (typeof rows)[number]) => {
    if (e?.effect == null)
      return ["queued", "running"].includes(status)
        ? STATES[status]
        : "No answers yet";
    const [now, before] = [level(metric, e.changed), level(metric, e.control)];
    return (
      (now === before ? `${now} in both` : `${now} instead of ${before}`) +
      (cycles.size > 1 ? `, ${stepName(run, cycle).toLowerCase()}` : "")
    );
  };
  const tests =
    rows.filter((o) => o.effects.length).length * METRIC_KEYS.length;

  return (
    <div className="comparison">
      <header className="space-y-2">
        <p className="meta">
          {tried.length} options tried on “{title(run)}”
        </p>
        <h1>
          {data.finding ??
            (going
              ? "Waiting for the first answers"
              : "Nothing to compare yet")}
        </h1>
        {doses && (
          <p>
            <span className="text-muted-foreground">
              Told to more and more people:{" "}
            </span>
            {one.event}
          </p>
        )}
      </header>

      <section>
        <h2 className="sr-only">The options side by side</h2>
        <div className="options-bar">
          <label>
            Measure
            <select
              className="field"
              value={metric}
              onChange={(e) => setPicked(e.target.value as Metric)}
            >
              {METRIC_KEYS.map((m) => (
                <option key={m} value={m}>
                  {METRICS[m].label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Compared with
            <select
              className="field"
              value={against}
              onChange={(e) => setAgainst(e.target.value)}
            >
              <option value="">the unchanged run</option>
              {tried.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  “{brief(title(r))}”
                </option>
              ))}
            </select>
          </label>
          {tried.some((r) => r.last_cycle > (r.fork_cycle ?? 0) + 1) && (
            <Choices
              label="Period"
              value={span}
              onChange={setSpan}
              options={[
                [
                  "last",
                  cycles.size === 1
                    ? stepName(run, [...cycles][0])
                    : `Final ${step}`,
                ],
                ["all", "Since the branch"],
              ]}
            />
          )}
        </div>
        <Figure
          title={METRICS[metric].label}
          about={`Difference from ${rival ? `“${title(rival)}”` : "the unchanged run"}, ${doses ? "by who was told" : "for the same people"}`}
          table={{
            head: ["Option", ...METRIC_KEYS.map((m) => METRICS[m].label)],
            rows: rows.map((o) => [
              o.label,
              ...METRIC_KEYS.map((m) => {
                const e = o.effects.find((x) => x.metric === m);
                if (e?.effect == null) return "–";
                const text = `${gap(m, e.effect, false)}${e.low != null ? ` (${gap(m, e.low, false)} to ${gap(m, e.high, false)})` : ""}`;
                return e.verdict === "clear" ? (
                  <strong key={m} title="Clear difference">
                    {text}
                  </strong>
                ) : (
                  text
                );
              }),
            ]),
          }}
        >
          <div className="effects">
            {rows.map((o) => (
              <EffectRow
                key={o.run_id}
                name={
                  doses ? capital(told(added.get(o.run_id)?.audience)) : o.label
                }
                about={about(o)}
                metric={metric}
                effect={o.effect}
                reach={reach}
                onSelect={() => go({ run: o.run_id, tab: undefined })}
              />
            ))}
          </div>
          <EffectKey />
        </Figure>
        <ul className="notes mt-6">
          {!!tests && (
            <li>
              {tests} differences are tested here, so one may look clear by
              luck. Repeat the best option with more people before you rely on
              it.
            </li>
          )}
          {cycles.size > 1 && (
            <li>
              The options have got to different {step}s. Each is measured at its
              own last {step}.
            </li>
          )}
        </ul>
      </section>

      <div className="row flex-wrap">
        {run.can_branch && (
          <button
            type="button"
            className="button small"
            onClick={() =>
              open({ fork: run.run_id, cycle: tried[0].fork_cycle ?? 0 })
            }
          >
            <GitBranch />
            Try another option
          </button>
        )}
        {run.can_branch && !going && (
          <button
            type="button"
            className="button small"
            onClick={() => open({ repeat: run.run_id })}
          >
            <Users />
            Repeat with other people
          </button>
        )}
        <ExportMenu run={run} />
      </div>
    </div>
  );
}
