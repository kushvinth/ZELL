import { useState } from "react";
import { runPath, send, type Run, type Settings } from "@/lib/api";
import { brief, count, duration, smallest, title } from "@/lib/format";
import { useAction, useRequest } from "@/lib/hooks";
import { useLive, useZell } from "@/lib/store";
import { Dialog } from "../Dialog";
import { Problem } from "../ui";

const MIN = 5; // Fewer than this, and no difference can be judged.

/** Run a study, or one branch of it, again with other people like the first. */
export function RepeatDialog({
  runId,
  onClose,
}: {
  runId: string;
  onClose: () => void;
}) {
  const { runs, options, go, reload, notify } = useZell();
  const { poke } = useLive();
  const run = runs.find((r) => r.run_id === runId);
  const [people, setPeople] = useState(run?.agent_count ?? 0);
  const act = useAction();
  const { data: settings } = useRequest<Settings>("/api/settings");
  if (!run) return null;

  const above: Run[] = [];
  for (let r: Run | undefined = run; r;) {
    const up: string | null = r.parent_run_id;
    if (r !== run) above.push(r);
    r = up ? runs.find((x) => x.run_id === up) : undefined;
  }
  const branch = above.length > 0;
  // What runs again: every run above, and this branch with its reruns or the whole study.
  const below = new Set([run.run_id]);
  for (const r of [...runs].reverse())
    if (!branch && r.parent_run_id && below.has(r.parent_run_id))
      below.add(r.run_id);
  const again = runs.filter(
    (r) =>
      below.has(r.run_id) ||
      above.includes(r) ||
      (branch &&
        r.parent_run_id === run.parent_run_id &&
        r.fork_cycle === run.fork_cycle &&
        (r.study_id === run.study_id || r.arm === "unchanged")),
  );
  const tried = new Set(
    again.filter((r) => r.arm === "changed").map((r) => r.study_id),
  ).size;
  // One more round than there are cycles, to write everyone’s persona.
  const rounds = again.reduce((n, r) => n + r.cycles - (r.fork_cycle ?? 0), 1);
  const calls = rounds * people;
  const seconds =
    settings?.seconds_per_call != null
      ? (calls * settings.seconds_per_call) / settings.concurrency
      : null;
  const cycle = run.fork_cycle ?? run.last_cycle;
  const shows = (n: number) => count(smallest(run, cycle, n), "point");
  const root = above[above.length - 1] ?? run;
  const quoted = (r: Run) => `“${brief(title(r))}”`;

  const start = () =>
    act.run(async () => {
      const { run_ids } = await send<{ run_ids: string[] }>(
        "POST",
        `${runPath(runId)}/repeat`,
        { people },
      );
      await reload();
      poke();
      onClose();
      go({
        view: "timelines",
        run: run_ids[0],
        cycle: undefined,
        agent: undefined,
        tab: undefined,
      });
      notify(
        "The new group is on its way. Their personas come first, then the answers.",
      );
    });

  return (
    <Dialog title="Repeat with other people" onClose={onClose}>
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          void start();
        }}
      >
        <p>
          ZELL draws a new group with the same mix of countries, ages and
          occupations, and runs {quoted(root)}
          {branch
            ? ` and ${quoted(run)}`
            : tried
              ? ` and its ${count(tried, "option")}`
              : ""}{" "}
          again. Nothing else changes, so a result that comes back doesn’t
          depend on who took part.
        </p>
        <label className="block">
          <span className="label">People in the new group</span>
          <input
            className="field"
            type="number"
            inputMode="numeric"
            required
            min={MIN}
            max={options?.max_population}
            value={people || ""}
            onChange={(e) => setPeople(e.target.valueAsNumber || 0)}
          />
          {people >= MIN && !!tried && (
            <span className="meta mt-2 block">
              With {people.toLocaleString()}, a share has to move by roughly{" "}
              {shows(people)} to stand out from chance. Together with the first{" "}
              {run.agent_count.toLocaleString()},{" "}
              {shows(people + run.agent_count)} would do.
            </span>
          )}
        </label>
        <Problem text={act.error} />
        <div className="between flex-wrap">
          <p className="meta">
            About {count(calls, "call")} to {run.model ?? "the model"}
            {seconds && calls ? `, ${duration(seconds)}` : ""}
          </p>
          <button
            className="button primary"
            disabled={act.busy || people < MIN}
          >
            {act.busy ? "Starting" : "Repeat"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
