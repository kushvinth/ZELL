/** The people on screen and what each of them is going through in the cycle on screen. */
import { useMemo } from "react";
import { asAgent, runPath, type Agent, type Frames, type State } from "./api";
import { capital } from "./format";
import { useRequest, useStored } from "./hooks";
import { useZell, versionOf } from "./store";

export interface Condition {
  emotion: string | null;
  mood: number | null;
  leaving: boolean;
  /** −1 lost trust, 1 gained trust, 0 neither. */
  trust: number;
  /** Where they want to go, when ZELL could place it. */
  to: { name: string; lat: number; lon: number } | null;
}

export function useScene() {
  const { run, runs, agents, cycle } = useZell();
  const { data, error, loading, retry } = useRequest<Frames>(
    run ? `${runPath(run.run_id)}/frames` : null,
    versionOf(run),
  );
  const people = useMemo<Agent[]>(
    () => (run ? (data?.agents.map(asAgent) ?? []) : agents),
    [run, data, agents],
  );
  const twin = runs.find((r) => r.run_id === data?.twin);
  const there = useRequest<Frames>(
    twin ? `${runPath(twin.run_id)}/frames` : null,
    versionOf(twin),
  ).data;
  const [now, before] = useMemo(
    () => [read(data, cycle), read(data, cycle - 1)],
    [data, cycle],
  );
  const parted = !!twin && cycle > (run?.fork_cycle ?? 0);
  const without = useMemo(
    () => read(parted ? there : undefined, cycle),
    [parted, there, cycle],
  );
  return {
    run,
    cycle,
    people,
    now,
    before,
    /** The run that shows this moment without the change, once it has got there. */
    twin: without.size ? twin : undefined,
    /** The same moment without the change. Empty unless this run has a twin and they have parted. */
    without,
    frames: data,
    error,
    loading,
    retry,
  };
}

function read(data: Frames | undefined, cycle: number) {
  const states = data?.frames.find((f) => f.cycle === cycle)?.states ?? {};
  return new Map(
    Object.entries(states).map(([id, s]) => [id, decode(s, data!)]),
  );
}

function decode(
  [emotion, mood, leaving, trust, place]: State,
  data: Frames,
): Condition {
  return {
    emotion: data.emotions[emotion] ?? null,
    mood,
    leaving: !!leaving,
    trust,
    to: data.places[place] ?? null,
  };
}

/** Another decision about leaving or trust, compared with last cycle or the other timeline. */
export const differs = (a?: Condition, b?: Condition) =>
  !!a && !!b && (a.leaving !== b.leaving || a.trust !== b.trust);

/** “Worried · leaving for Lisbon · lost trust” */
export function describe(c: Condition | undefined) {
  if (!c) return "No answer";
  return [
    c.emotion ? capital(c.emotion) : "",
    c.leaving ? (c.to ? `leaving for ${c.to.name}` : "leaving") : "",
    c.trust < 0 ? "lost trust" : c.trust > 0 ? "gained trust" : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

// ─── Colouring people ────────────────────────────────────────────────────────

export type Shade = "change" | "mood" | "leaving" | "trust";
export const SHADES: [Shade, string][] = [
  ["change", "Change"],
  ["mood", "Mood"],
  ["leaving", "Leaving"],
  ["trust", "Trust"],
];
/** `o` is the same person at the same moment without the change. */
export type Test = (c: Condition, o?: Condition) => boolean;
export const KEY: Record<Shade, [string, string, Test][]> = {
  change: [
    [
      "Leaving only with the change",
      "--changed",
      (c, o) => !!o && c.leaving && !o.leaving,
    ],
    [
      "Leaving only without it",
      "--unchanged",
      (c, o) => !!o && !c.leaving && o.leaving,
    ],
    [
      "Trust moved another way",
      "--third",
      (c, o) => differs(c, o) && c.leaving === o!.leaving,
    ],
    ["The same in both", "--mid", (c, o) => !differs(c, o)],
  ],
  mood: [
    ["Worse than usual", "--changed", (c) => c.mood != null && c.mood < 0],
    ["As usual", "--mid", (c) => c.mood == null || c.mood === 0],
    ["Better than usual", "--unchanged", (c) => c.mood != null && c.mood > 0],
  ],
  leaving: [
    ["Leaving", "--changed", (c) => c.leaving],
    ["Staying", "--mid", (c) => !c.leaving],
  ],
  trust: [
    ["Lost trust", "--changed", (c) => c.trust < 0],
    ["No change", "--mid", (c) => !c.trust],
    ["Gained trust", "--unchanged", (c) => c.trust > 0],
  ],
};
/** Orange and blue lines mean with and without the change, so what one run measures has its own two. */
export const MEASURES = [
  { label: "Leaving home", color: "hsl(var(--foreground))" },
  { label: "Lost trust", color: "var(--third)" },
];
export const shadeOf = (shade: Shade, c?: Condition, o?: Condition) =>
  (c && KEY[shade].find(([, , test]) => test(c, o))?.[1]) || "--mid";

/** What the colours stand for, kept between the map and the graph. */
export function useShade(without: Map<string, Condition>) {
  const [shade, setShade] = useStored<Shade>("zell-shade", "change");
  // Until the timelines part, there is no change to show.
  return [
    shade === "change" && !without.size ? "mood" : shade,
    setShade,
  ] as const;
}
