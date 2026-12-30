/** Numbers, times and names, worded the same way everywhere. */
import type { Audience, Conditions, Metric, Run, Verdict } from "./api";

export const METRICS: Record<
  Metric,
  { label: string; range: [number, number] }
> = {
  leaving: { label: "Leaving home", range: [0, 1] },
  trust_fell: { label: "Lost trust", range: [0, 1] },
  trust_rose: { label: "Gained trust", range: [0, 1] },
  mood: { label: "Mood", range: [-2, 2] },
};
export const METRIC_KEYS = Object.keys(METRICS) as Metric[];

export const VERDICTS: Record<Verdict, { label: string; about: string }> = {
  clear: {
    label: "Clear difference",
    about:
      "Larger than any gap between unchanged runs, and the interval leaves out zero.",
  },
  chance: {
    label: "Could be chance",
    about:
      "Unchanged runs differ by about as much, or the interval includes zero.",
  },
  unchecked: {
    label: "Not checked",
    about: "Add an unchanged rerun to see how much results move on their own.",
  },
  same: {
    label: "No difference",
    about: "Every agent gave the same result in both timelines.",
  },
  small: {
    label: "Too few people",
    about: "At least five agents have to answer in both timelines.",
  },
  none: {
    label: "No answers yet",
    about: "Nobody has answered in both timelines.",
  },
};

export const capital = (text: string) =>
  text.charAt(0).toUpperCase() + text.slice(1);
export const count = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString()} ${n === 1 ? one : many}`;
export const percent = (share: number) => `${Math.round(share * 100)}%`;
const signed = (n: number, digits = 0) => {
  const size = Math.abs(n).toFixed(digits);
  return `${!Number(size) ? "" : n > 0 ? "+" : "−"}${size}`;
};

/** A level, such as 42% or a mood of +0.3. */
export function level(
  metric: Metric,
  value: number | null | undefined,
): string {
  if (value == null) return "–";
  return metric === "mood" ? signed(value, 1) : percent(value);
}
/** A difference, in points of a percentage or steps of mood. */
export function gap(
  metric: Metric,
  value: number | null | undefined,
  unit = true,
): string {
  if (value == null) return "–";
  if (metric === "mood") return signed(value, 2);
  // Halves round away from zero, so an interval stays symmetrical.
  const points = Math.sign(value) * Math.round(Math.abs(value) * 100);
  return (
    signed(points) +
    (unit ? (Math.abs(points) === 1 ? " point" : " points") : "")
  );
}

/**
 * Roughly the smallest difference, in points, that can stand out from chance when the same
 * `n` people live through both timelines, judging by how this run stood at a cycle.
 */
export function smallest(run: Run, cycle: number, n: number) {
  const at = run.points.find((p) => p.cycle === (cycle || 1));
  // Chance moves a share the most when it is close to a half.
  const share = Math.max(
    0.1,
    ...[at?.leaving, at?.trust_fell].map((k) => {
      const p = (k ?? 0) / (at?.answers || 1);
      return Math.min(p, 1 - p);
    }),
  );
  const t = 1.96 + 2.4 / Math.max(1, n - 1);
  return Math.ceil(100 * t * Math.sqrt((2 * share * (1 - share)) / n));
}

export function duration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return "";
  if (seconds < 50) return "under a minute";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `about ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours >= 48) return `about ${Math.round(hours / 24)} days`;
  return `about ${hours} h${minutes % 60 >= 5 ? ` ${minutes % 60} min` : ""}`;
}

const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
export function ago(iso: string): string {
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000;
  for (const [unit, size] of [
    ["day", 86400],
    ["hour", 3600],
    ["minute", 60],
  ] as const)
    if (Math.abs(seconds) >= size)
      return relative.format(Math.round(seconds / size), unit);
  return "just now";
}

/** Long texts, where only a line of them fits. */
export const brief = (text: string, most = 64) =>
  text.length > most ? `${text.slice(0, most - 1).trim()}…` : text;
export const title = (run: Pick<Run, "label" | "event_name">) =>
  run.label || run.event_name;
export const stepWord = (run?: { conditions: Conditions } | null) =>
  run?.conditions.step ?? "week";
/** “Week 3”, in whatever a cycle of this run stands for. */
export const stepName = (
  run: { conditions: Conditions } | null | undefined,
  cycle: number,
) => (cycle ? `${capital(stepWord(run))} ${cycle}` : "The start");
export const place = (a: { region?: string | null; country?: string | null }) =>
  [...new Set([a.region, a.country].filter(Boolean))].join(", ");

/** Who hears an event first, such as “everyone” or “Nurse in Japan (50%)”. */
export function told(audience?: Audience | null): string {
  const who = [audience?.roles, audience?.countries]
    .filter((names) => names?.length)
    .map((names) => names!.join(", "))
    .join(" in ");
  const share = audience?.share ?? 1;
  if (share === 1) return who || "everyone";
  return who ? `${who} (${percent(share)})` : `${percent(share)} of people`;
}

export const ARMS = {
  original: "Original",
  changed: "Changed",
  unchanged: "Unchanged rerun",
} as const;
export const STATES: Record<Run["status"], string> = {
  queued: "Waiting",
  running: "Running",
  completed: "Finished",
  stopped: "Stopped",
  failed: "Failed",
  interrupted: "Interrupted",
};

export const CONDITIONS: Record<string, string> = {
  temperature: "Temperature",
  wind: "Wind",
  rain: "Rain",
  conflict: "Conflict",
  step: "Cycle length",
  news: "News",
  contacts: "Word of mouth",
};
const UNITS: Record<string, string> = {
  temperature: " °C",
  wind: " km/h",
  rain: "%",
  conflict: "%",
};
export function condition(key: string, value: unknown): string {
  if (value == null) return "not set";
  if (typeof value === "boolean") return value ? "on" : "off";
  return `${value}${UNITS[key] ?? ""}`;
}
