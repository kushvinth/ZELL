import { Users } from "lucide-react";
import {
  runPath,
  type Effect,
  type Metric,
  type Repeated,
  type Run,
} from "@/lib/api";
import { METRICS, count, level } from "@/lib/format";
import { useRequest } from "@/lib/hooks";
import { useZell, versionOf } from "@/lib/store";
import { EffectRow, extent } from "../Charts";
import { Problem, Waiting } from "../ui";

/** Whether a result comes back when other people live through the same thing. */
export function Repeats({
  run,
  metric,
  span,
}: {
  run: Run;
  metric: Metric;
  span: "last" | "all";
}) {
  const { runs, go, open } = useZell();
  const first = run.repeat_of ?? run.run_id;
  const family = runs.filter(
    (r) => r.run_id === first || r.repeat_of === first,
  );
  const parents = new Set(family.map((r) => r.parent_run_id));
  const { data, error, loading, retry } = useRequest<Repeated>(
    family.length > 1 ? `${runPath(run.run_id)}/repeats?window=${span}` : null,
    runs
      .filter((r) => parents.has(r.run_id) || parents.has(r.parent_run_id))
      .map((r) => `${r.run_id}:${versionOf(r)}`)
      .join(),
  );
  const of = <E extends Effect>(effects: E[]) =>
    effects.find((e) => e.metric === metric);
  const rows =
    data?.studies.map((s) => ({ ...s, effect: of(s.effects) })) ?? [];
  const both = data?.together;
  const all = both && of(both.effects);
  const reach = extent(metric, [...rows.map((s) => s.effect), all]);
  const about = (people: number, e?: Effect) => {
    const who = count(people, "person", "people");
    if (e?.effect == null) return `${who}, no answers yet`;
    const [now, before] = [level(metric, e.changed), level(metric, e.control)];
    return `${who}, ${now === before ? `${now} in both` : `${now} instead of ${before}`}`;
  };

  return (
    <section>
      <div className="figure-head">
        <h2>Does it hold with other people?</h2>
        <button
          type="button"
          className="button small"
          onClick={() => open({ repeat: run.run_id })}
        >
          <Users />
          Repeat with other people
        </button>
      </div>
      <p className="max-w-[68ch]">
        {both && all ? (
          <>
            All {both.people.toLocaleString()} people together:{" "}
            {both.finding.charAt(0).toLowerCase() + both.finding.slice(1)}.
            {!!all.effect &&
              ` ${all.agree} of ${rows.length} studies ${all.agree === 1 ? "points" : "point"} the same way on ${METRICS[metric].label.toLowerCase()}.`}
          </>
        ) : family.length > 1 ? (
          "The studies are judged together once more than one of them has answers."
        ) : (
          "So far one group of people has lived through this. If another one like it decides the same way, the result doesn’t depend on who took part."
        )}
      </p>
      <Problem text={error} retry={retry} />
      {loading && <Waiting>Comparing the studies</Waiting>}
      {!!rows.length && (
        <div className="effects mt-4">
          {rows.map((s) => (
            <EffectRow
              key={s.run_id}
              name={s.label}
              about={about(s.people, s.effect)}
              metric={metric}
              effect={s.effect}
              reach={reach}
              selected={s.run_id === run.run_id}
              onSelect={() => go({ run: s.run_id })}
            />
          ))}
          {both && all && (
            <EffectRow
              name="Everyone together"
              about={about(both.people, all)}
              metric={metric}
              effect={all}
              reach={reach}
            />
          )}
        </div>
      )}
    </section>
  );
}
