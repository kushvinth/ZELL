import { useMemo, useState } from "react";
import { Megaphone, Plus } from "lucide-react";
import {
  asAgent,
  runPath,
  send,
  type Conditions,
  type Frames,
  type ScheduledEvent,
  type Settings,
} from "@/lib/api";
import {
  CONDITIONS,
  brief,
  capital,
  condition,
  count,
  duration,
  smallest,
  stepName,
  stepWord,
  title,
  told,
} from "@/lib/format";
import { useAction, useRequest, useStored } from "@/lib/hooks";
import { useLive, useZell, versionOf } from "@/lib/store";
import { Dialog } from "../Dialog";
import { EventFields, Ideas, cleanAudience } from "../setup/EventFields";
import { Choices, ConditionFields, Problem } from "../ui";

type Change = "event" | "plan" | "conditions" | "model";
type Care = "quick" | "checked" | "thorough";
const MOST = 6; // Options branched in one go. More fit in a second round.
const CARE: Record<
  Care,
  { label: string; repeats: number; reruns: number; about: string }
> = {
  quick: {
    label: "Quick look",
    repeats: 1,
    reruns: 0,
    about:
      "One changed run against the original. It can’t tell an effect from chance.",
  },
  checked: {
    label: "Checked",
    repeats: 1,
    reruns: 1,
    about:
      "Also reruns the original unchanged, to see how much results move on their own.",
  },
  thorough: {
    label: "Thorough",
    repeats: 2,
    reruns: 3,
    about:
      "Repeats the change and reruns the original three times. Finds smaller effects.",
  },
};

/** Branch a run: pick a cycle, change one thing, and choose how carefully to check it. */
export function ForkDialog({
  runId,
  from,
  onClose,
}: {
  runId: string;
  from: number;
  onClose: () => void;
}) {
  const { runs, go, reload, notify, options } = useZell();
  const { poke } = useLive();
  const run = runs.find((r) => r.run_id === runId);
  const [cycle, setCycle] = useState(() =>
    Math.min(from, Math.max(0, (run?.last_cycle ?? 1) - 1)),
  );
  const [change, setChange] = useState<Change>("event");
  const [until, setUntil] = useState(run?.cycles ?? 1);
  const [drafts, setDrafts] = useState<ScheduledEvent[]>([
    { cycle: cycle + 1, event: "" },
  ]);
  const planned = useMemo(
    () =>
      (run?.schedule ?? []).filter((e) => e.cycle > cycle && e.cycle <= until),
    [run, cycle, until],
  );
  const [plan, setPlan] = useState<ScheduledEvent[] | null>(null);
  const [conditions, setConditions] = useState<Conditions>(
    run?.conditions ?? {},
  );
  const [model, setModel] = useState(run?.model ?? "");
  const [care, setCare] = useStored<Care>("zell-care", "checked");
  const [label, setLabel] = useState("");
  const act = useAction();
  const frames = useRequest<Frames>(
    run ? `${runPath(runId)}/frames` : null,
    versionOf(run),
  );
  const people = useMemo(
    () => frames.data?.agents.map(asAgent) ?? [],
    [frames.data],
  );
  const { data: settings } = useRequest<Settings>("/api/settings");
  const models = useRequest<{ models: { name: string }[] }>(
    change === "model" ? "/api/llm/models" : null,
  );

  if (!run) return null;
  const step = stepWord(run);
  const last = run.last_cycle;
  // Whatever the branch point and the end are moved to, events stay between them.
  const fit = (e: ScheduledEvent) => ({
    ...e,
    cycle: Math.max(cycle + 1, Math.min(e.cycle, until)),
  });
  const events = drafts.map(fit);
  const written = events.filter((e) => e.event.trim());
  const ways = change === "event" ? Math.max(1, written.length) : 1;
  const edited = plan?.map(fit) ?? planned;
  const altered = Object.keys(CONDITIONS).filter(
    (k) =>
      (conditions[k as keyof Conditions] ?? null) !==
      (run.conditions[k as keyof Conditions] ?? null),
  );
  const { repeats, reruns } = CARE[care];
  // The server reuses reruns it already has, and continues an original that ended too early.
  const kept = runs.filter(
    (r) =>
      r.parent_run_id === runId &&
      r.fork_cycle === cycle &&
      r.arm === "unchanged" &&
      r.cycles >= until &&
      ["queued", "running", "completed"].includes(r.status),
  ).length;
  const longer = until > run.last_cycle;
  const wanted = Math.max(reruns, repeats - 1) + Number(longer);
  const cycles = until - cycle;
  const answers =
    Math.max(0, cycles) *
    run.agent_count *
    (repeats * ways + Math.max(0, wanted - kept));
  const seconds =
    settings?.seconds_per_call != null
      ? (answers * settings.seconds_per_call) / settings.concurrency
      : null;
  const shows = (n: number) =>
    count(smallest(run, cycle, n * repeats), "point");
  const ready =
    change === "event"
      ? !!written.length
      : change === "plan"
        ? JSON.stringify(edited) !== JSON.stringify(planned) &&
          edited.every((e) => e.event.trim())
        : change === "conditions"
          ? altered.length > 0
          : !!model && model !== run.model;

  const pickCycle = (c: number) => {
    setCycle(c);
    setPlan(null);
    if (until <= c) setUntil(c + 1);
  };
  // An idea fills the first empty option, or else replaces the last one.
  const pick = (idea: string) => {
    const blank = drafts.findIndex((e) => !e.event.trim());
    const at = blank < 0 ? drafts.length - 1 : blank;
    setDrafts(drafts.map((e, i) => (i === at ? { ...e, event: idea } : e)));
  };
  const pickAll = (ideas: string[]) =>
    setDrafts(
      [
        ...drafts.filter((e) => e.event.trim()),
        ...ideas.map((event) => ({ cycle: cycle + 1, event })),
      ].slice(0, MOST),
    );
  // One event, told to more and more people, shows how many have to hear it.
  const vary = () =>
    setDrafts(
      [0.1, 0.3, 1].map((share) => ({
        ...written[0],
        audience: cleanAudience({ ...written[0].audience, share }) ?? null,
      })),
    );
  // The server names a branch after its event, which says too little when several share it.
  const named = (e: ScheduledEvent) =>
    written.some((x) => x !== e && x.event.trim() === e.event.trim())
      ? `${capital(told(cleanAudience(e.audience)))} told: ${brief(e.event.trim(), 80)}`
      : null;
  const start = () =>
    act.run(async () => {
      const strip = (e: ScheduledEvent) => ({
        cycle: e.cycle,
        event: e.event.trim(),
        audience: cleanAudience(e.audience),
      });
      const plans =
        change === "event"
          ? written.map((e) => [...planned, e])
          : [change === "plan" ? edited : null];
      const made: string[] = [];
      try {
        for (const [i, schedule] of plans.entries()) {
          const { run_ids } = await send<{ run_ids: string[] }>(
            "POST",
            `${runPath(runId)}/fork`,
            {
              cycle,
              until,
              schedule: schedule?.map(strip) ?? null,
              conditions:
                change === "conditions"
                  ? Object.fromEntries(
                      altered.map((k) => [
                        k,
                        conditions[k as keyof Conditions] ?? null,
                      ]),
                    )
                  : null,
              model: change === "model" ? model : null,
              label: plans.length > 1 ? named(written[i]) : label || null,
              repeats,
              reruns,
            },
          );
          made.push(run_ids[0]);
        }
      } catch (problem) {
        if (!made.length) throw problem;
        // Trying again carries on with the options that are left.
        setDrafts(written.slice(made.length));
        await reload();
        poke();
        throw new Error(
          `${made.length} of ${plans.length} options were branched. The next one failed: ${(problem as Error).message}`,
        );
      }
      await reload();
      poke();
      onClose();
      go({
        view: "timelines",
        run: plans.length > 1 ? runId : made[0],
        cycle: undefined,
        tab: plans.length > 1 ? "options" : undefined,
      });
      notify(
        `${plans.length > 1 ? `Branched ${plans.length} ways` : "Branched"}. The comparison fills in as answers arrive.`,
      );
    });

  return (
    <Dialog title="Branch this run" onClose={onClose} wide>
      <form
        className="space-y-6"
        onSubmit={(e) => {
          e.preventDefault();
          void start();
        }}
      >
        <section>
          <p>
            Everyone in “{brief(title(run))}” keeps their memories up to this
            point. From there,{" "}
            {ways > 1
              ? `${ways + 1} timelines: one as it was, and one for each option.`
              : "two timelines: one as it was, one with your change."}
          </p>
          <div className="fork-from">
            <label className="label" htmlFor="fork-cycle">
              Branch after
            </label>
            {last < 24 ? (
              <div
                className="strip-track"
                role="radiogroup"
                aria-label="Branch after"
              >
                {Array.from({ length: last + 1 }, (_, c) => c).map((c) => (
                  <button
                    key={c}
                    type="button"
                    role="radio"
                    className="dot"
                    aria-checked={c === cycle}
                    data-planned={c > cycle || undefined}
                    title={c ? stepName(run, c) : "Before anything happens"}
                    aria-label={
                      c ? stepName(run, c) : "Before anything happens"
                    }
                    onClick={() => pickCycle(c)}
                  />
                ))}
              </div>
            ) : (
              <input
                id="fork-cycle"
                type="range"
                min={0}
                max={last}
                value={cycle}
                onChange={(e) => pickCycle(e.target.valueAsNumber)}
              />
            )}
            <output className="font-medium whitespace-nowrap">
              {cycle ? stepName(run, cycle) : "The start"}
            </output>
          </div>
        </section>

        <section className="space-y-3">
          <span className="label">Change one thing</span>
          <Choices
            full
            label="What to change"
            value={change}
            onChange={setChange}
            options={[
              ["event", "Add an event"],
              ["plan", "Edit the plan"],
              ["conditions", "Conditions"],
              ["model", "Model"],
            ]}
          />
          {change === "event" && (
            <>
              {events.map((e, i) => (
                <EventFields
                  key={i}
                  label={
                    events.length > 1 ? `Option ${i + 1}` : "What else happens"
                  }
                  placeholder="The decision is reversed overnight."
                  value={e}
                  onChange={(next) =>
                    setDrafts(drafts.map((old, j) => (j === i ? next : old)))
                  }
                  people={people}
                  step={step}
                  first={cycle + 1}
                  last={until}
                  onRemove={
                    events.length > 1
                      ? () => setDrafts(drafts.filter((_, j) => j !== i))
                      : undefined
                  }
                />
              ))}
              <Ideas
                runId={runId}
                cycle={cycle}
                onPick={pick}
                onPickAll={pickAll}
              >
                <span className="row flex-wrap justify-end">
                  {written.length === 1 && people.length >= 10 && (
                    <button
                      type="button"
                      className="tool"
                      title="Tell 10%, 30% and everyone, and compare the three"
                      onClick={vary}
                    >
                      <Megaphone />
                      Vary how many hear it
                    </button>
                  )}
                  {events.length < MOST && (
                    <button
                      type="button"
                      className="tool"
                      onClick={() =>
                        setDrafts([...drafts, { cycle: cycle + 1, event: "" }])
                      }
                    >
                      <Plus />
                      Another option
                    </button>
                  )}
                </span>
              </Ideas>
              {!!planned.length && (
                <p className="meta">
                  Already planned for both:{" "}
                  {planned
                    .map((e) => `${stepName(run, e.cycle)}, “${e.event}”`)
                    .join("; ")}
                </p>
              )}
            </>
          )}
          {change === "plan" && (
            <>
              {!edited.length && (
                <p className="meta">
                  Nothing else was planned after{" "}
                  {stepName(run, cycle).toLowerCase()}. Add something, or branch
                  earlier.
                </p>
              )}
              {edited.map((e, i) => (
                <EventFields
                  key={i}
                  label={`Event ${i + 1}`}
                  value={e}
                  onChange={(next) =>
                    setPlan(edited.map((old, j) => (j === i ? next : old)))
                  }
                  people={people}
                  step={step}
                  first={cycle + 1}
                  last={until}
                  onRemove={() => setPlan(edited.filter((_, j) => j !== i))}
                />
              ))}
              <button
                type="button"
                className="button small"
                onClick={() =>
                  setPlan([...edited, { cycle: cycle + 1, event: "" }])
                }
              >
                <Plus />
                Add an event
              </button>
            </>
          )}
          {change === "conditions" && (
            <>
              <ConditionFields
                value={conditions}
                onChange={setConditions}
                fixedStep
              />
              {altered.length > 1 && (
                <p className="meta">
                  You’re changing {altered.length} things at once, so the result
                  won’t say which one mattered.
                </p>
              )}
              {!!altered.length && (
                <p className="meta">
                  {altered
                    .map(
                      (k) =>
                        `${CONDITIONS[k]}: ${condition(k, run.conditions[k as keyof Conditions])} → ${condition(k, conditions[k as keyof Conditions])}`,
                    )
                    .join(" · ")}
                </p>
              )}
            </>
          )}
          {change === "model" && (
            <>
              <select
                className="field"
                aria-label="Model"
                value={model}
                onChange={(e) => setModel(e.target.value)}
              >
                {[
                  ...new Set([
                    run.model ?? "",
                    ...(models.data?.models.map((m) => m.name) ?? []),
                  ]),
                ]
                  .filter(Boolean)
                  .map((m) => (
                    <option key={m} value={m}>
                      {m}
                      {m === run.model ? " (used by the original)" : ""}
                    </option>
                  ))}
              </select>
              <Problem text={models.error} retry={models.retry} />
              <p className="meta">
                Shows how far your findings depend on the model that plays the
                agents.
              </p>
            </>
          )}
        </section>

        <section className="grid gap-4 sm:grid-cols-2">
          <label>
            <span className="label">Run until {step}</span>
            <input
              className="field"
              type="number"
              inputMode="numeric"
              required
              min={cycle + 1}
              max={options?.max_cycles}
              value={until || ""}
              onChange={(e) => setUntil(e.target.valueAsNumber || 0)}
            />
          </label>
          <label>
            <span className="label">Name</span>
            <input
              className="field"
              maxLength={120}
              placeholder={
                ways > 1
                  ? "Each is named after its event"
                  : "Named after the change"
              }
              disabled={ways > 1}
              value={ways > 1 ? "" : label}
              onChange={(e) => setLabel(e.target.value)}
            />
          </label>
        </section>

        <section className="space-y-2">
          <span className="label">How sure do you need to be?</span>
          <Choices
            full
            label="How sure do you need to be?"
            value={care}
            onChange={setCare}
            options={(Object.keys(CARE) as Care[]).map(
              (c) => [c, CARE[c].label] as const,
            )}
          />
          <p className="meta">
            {CARE[care].about}
            {!!reruns &&
              ` With ${count(run.agent_count, "person", "people")}, a share has to move by roughly ${shows(run.agent_count)} to stand out from chance.${
                run.agent_count < 100
                  ? ` With 100 people, ${shows(100)} would do.`
                  : ""
              }`}
          </p>
        </section>

        <Problem text={act.error} />
        <div className="between flex-wrap">
          <p className="meta">
            {count(answers, "new answer")}
            {seconds && answers ? `, ${duration(seconds)}` : ""}
            {longer
              ? `. The original ends at ${stepName(run, last).toLowerCase()}, so ZELL also runs it on unchanged.`
              : ""}
          </p>
          <button
            className="button primary"
            disabled={!ready || act.busy || cycles < 1}
          >
            {act.busy ? "Branching" : "Branch"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
