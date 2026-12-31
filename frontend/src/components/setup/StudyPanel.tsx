import { useMemo, useState } from "react";
import { Plus } from "lucide-react";
import {
  send,
  type Conditions,
  type ScheduledEvent,
  type Settings,
} from "@/lib/api";
import { count, duration } from "@/lib/format";
import { useAction, useRequest, useStored } from "@/lib/hooks";
import { useDocked, useLive, useZell } from "@/lib/store";
import { Portrait } from "../Portrait";
import { ConditionFields, Confirm, Problem } from "../ui";
import { AddPeople } from "./AddPeople";
import { EventFields, Ideas, cleanAudience } from "./EventFields";

interface Draft {
  events: ScheduledEvent[];
  cycles: number;
  year: number;
  conditions: Conditions;
  seed: string;
  sample: string;
  label: string;
}
const BLANK: Draft = {
  events: [{ cycle: 1, event: "" }],
  cycles: 4,
  year: new Date().getFullYear(),
  conditions: { step: "week", news: "neutral", contacts: true },
  seed: "",
  sample: "",
  label: "",
};

export function StudyPanel() {
  const { agents, options, route, go, reload, setDrawer, notify } = useZell();
  const docked = useDocked();
  const { poke, status } = useLive();
  const [draft, setDraft] = useStored<Draft>("zell-draft", BLANK);
  const [adding, setAdding] = useState(false);
  const act = useAction();
  const { data: settings } = useRequest<Settings>(
    "/api/settings",
    status?.run_id ?? "",
  );
  const set = (patch: Partial<Draft>) => setDraft({ ...draft, ...patch });
  const setEvent = (i: number, event: ScheduledEvent) =>
    set({ events: draft.events.map((e, j) => (j === i ? event : e)) });

  const step = draft.conditions.step ?? "week";
  const countries = useMemo(
    () => new Set(agents.map((a) => a.country).filter(Boolean)).size,
    [agents],
  );
  const taking = Math.min(agents.length, Number(draft.sample) || agents.length);
  const answers = taking * draft.cycles;
  const seconds =
    settings?.seconds_per_call != null
      ? (answers * settings.seconds_per_call) / settings.concurrency
      : null;
  const written = draft.events.filter((e) => e.event.trim());
  const late = written.filter((e) => e.cycle > draft.cycles);
  const missing = !agents.length
    ? "Add people first."
    : !written.length
      ? "Write what happens first."
      : "";
  const open = adding || !agents.length;

  const start = () =>
    act.run(async () => {
      const [first] = written;
      const { run_id } = await send<{ run_id: string }>("POST", "/api/runs", {
        event:
          first.cycle === 1 && !cleanAudience(first.audience)
            ? first.event
            : "",
        cycles: draft.cycles,
        year: draft.year,
        seed: draft.seed === "" ? null : Number(draft.seed),
        sample: draft.sample === "" ? null : Number(draft.sample),
        label: draft.label || null,
        conditions: draft.conditions,
        schedule: written
          .filter(
            (e) =>
              e !== first || first.cycle !== 1 || cleanAudience(first.audience),
          )
          .map((e) => ({
            cycle: e.cycle,
            event: e.event,
            audience: cleanAudience(e.audience),
          })),
      });
      await reload();
      poke();
      setDraft({
        ...BLANK,
        conditions: draft.conditions,
        cycles: draft.cycles,
      });
      setDrawer(null);
      go({
        view: route.view === "graph" ? "graph" : "map",
        run: run_id,
        cycle: undefined,
        agent: undefined,
      });
      notify("Your study has started. Answers appear as people give them.");
    });

  return (
    <>
      <div className="rail-body">
        <section className="section">
          <div className="between">
            <h3>People</h3>
            {!!agents.length && (
              <span className="row gap-1">
                <Confirm
                  action="Remove everyone"
                  question={
                    <>
                      <strong>
                        Remove all {agents.length.toLocaleString()} people?
                      </strong>
                      <p className="meta">
                        Finished runs keep their own copy of everyone who took
                        part.
                      </p>
                    </>
                  }
                  onConfirm={() =>
                    void act.run(async () => {
                      await send("POST", "/api/agents/delete", { ids: null });
                      await reload();
                      poke();
                    })
                  }
                >
                  <button type="button" className="tool">
                    Clear
                  </button>
                </Confirm>
                <button
                  type="button"
                  className="button small"
                  aria-expanded={open}
                  onClick={() => setAdding(!adding)}
                >
                  {adding ? "Done" : "Add more"}
                </button>
              </span>
            )}
          </div>
          {!!agents.length && (
            <button
              type="button"
              className="crowd"
              onClick={() => {
                go({
                  run: "none",
                  ...(docked ? {} : { view: "map" as const }),
                });
                if (!docked) setDrawer("people");
              }}
            >
              <span className="crowd-faces" aria-hidden="true">
                {agents.slice(-7).map((a) => (
                  <Portrait key={a.id} id={a.id} size={32} />
                ))}
              </span>
              <span>
                {count(agents.length, "person", "people")}
                {countries
                  ? ` in ${count(countries, "country", "countries")}`
                  : ""}
              </span>
            </button>
          )}
          {open && <AddPeople onAdded={() => setAdding(false)} />}
        </section>

        {/* Adding people is a form of its own, and browsers break one form inside another. */}
        <form
          id="study"
          onSubmit={(e) => {
            e.preventDefault();
            void start();
          }}
        >
          <section className="section">
            <h3>What happens</h3>
            {draft.events.map((event, i) => (
              <EventFields
                key={i}
                label={i ? `Event ${i + 1}` : "First event"}
                placeholder="From Friday, savings accounts are frozen for 30 days. Cards still work up to a small daily limit."
                value={event}
                onChange={(e) => setEvent(i, e)}
                people={agents}
                step={step}
                first={1}
                last={draft.cycles}
                onRemove={
                  i
                    ? () =>
                        set({ events: draft.events.filter((_, j) => j !== i) })
                    : undefined
                }
              />
            ))}
            <Ideas
              year={draft.year}
              onPick={(idea) => {
                const empty = draft.events.findIndex((e) => !e.event.trim());
                const at = empty < 0 ? 0 : empty;
                setEvent(at, { ...draft.events[at], event: idea });
              }}
            >
              <button
                type="button"
                className="tool"
                onClick={() =>
                  set({
                    events: [
                      ...draft.events,
                      {
                        cycle: Math.min(
                          draft.cycles,
                          draft.events[draft.events.length - 1].cycle + 1,
                        ),
                        event: "",
                      },
                    ],
                  })
                }
              >
                <Plus />
                Another event
              </button>
            </Ideas>
          </section>

          <section className="section">
            <h3>Time</h3>
            <div className="grid grid-cols-2 gap-3">
              <label>
                <span className="label">Number of {step}s</span>
                <input
                  className="field"
                  type="number"
                  inputMode="numeric"
                  required
                  min={1}
                  max={options?.max_cycles}
                  value={draft.cycles || ""}
                  onChange={(e) => set({ cycles: e.target.valueAsNumber || 0 })}
                />
              </label>
              <label>
                <span className="label">Year</span>
                <input
                  className="field"
                  type="number"
                  inputMode="numeric"
                  required
                  min={1}
                  max={9999}
                  value={draft.year || ""}
                  onChange={(e) => set({ year: e.target.valueAsNumber || 0 })}
                />
              </label>
            </div>
            <details>
              <summary>Conditions</summary>
              <div className="pt-2">
                <ConditionFields
                  value={draft.conditions}
                  onChange={(conditions) => set({ conditions })}
                />
              </div>
            </details>
            <details>
              <summary>Name, sample and seed</summary>
              <div className="space-y-3 pt-2">
                <label className="block">
                  <span className="label">Name</span>
                  <input
                    className="field"
                    maxLength={120}
                    placeholder="Uses the first event"
                    value={draft.label}
                    onChange={(e) => set({ label: e.target.value })}
                  />
                </label>
                <div className="grid grid-cols-2 gap-3">
                  <label>
                    <span className="label">Take part</span>
                    <input
                      className="field"
                      type="number"
                      inputMode="numeric"
                      min={1}
                      max={agents.length || undefined}
                      placeholder="Everyone"
                      value={draft.sample}
                      onChange={(e) => set({ sample: e.target.value })}
                    />
                  </label>
                  <label>
                    <span className="label">Seed</span>
                    <input
                      className="field"
                      type="number"
                      inputMode="numeric"
                      min={0}
                      max={2147483647}
                      placeholder="Random"
                      value={draft.seed}
                      onChange={(e) => set({ seed: e.target.value })}
                    />
                  </label>
                </div>
                <p className="meta">
                  The same seed keeps who knows whom and who hears what. A
                  model’s wording can still vary.
                </p>
              </div>
            </details>
          </section>
        </form>
      </div>
      <div className="rail-foot">
        <Problem text={act.error} />
        <p className="meta" role="status">
          {missing ||
            (late.length
              ? `${count(late.length, "event")} would happen after the last ${step}. Add ${step}s or move it.`
              : [
                  `${count(taking, "person", "people")} × ${count(draft.cycles, step)} = ${count(answers, "answer")}`,
                  seconds ? `${duration(seconds)} at this model’s pace` : "",
                ]
                  .filter(Boolean)
                  .join(". "))}
        </p>
        <button
          form="study"
          className="button primary w-full"
          disabled={!!missing || !!late.length || act.busy}
        >
          {act.busy
            ? "Starting"
            : status?.is_running
              ? "Queue this study"
              : `Run ${count(draft.cycles || 0, step)}`}
        </button>
      </div>
    </>
  );
}
