/** Everything the interface asks the server, and the shapes it gets back. */

// The development server and the container both forward /api, so the default is this origin.
export const API_BASE: string = import.meta.env.VITE_API_BASE ?? "";

export async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  let reply: Response;
  try {
    reply = await fetch(API_BASE + path, options);
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new Error("Can’t reach the ZELL server. Check that it’s running.");
  }
  if (!reply.ok) throw new Error(await problem(reply));
  return reply.json();
}

async function problem(reply: Response): Promise<string> {
  const detail = (await reply.json().catch(() => null))?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((e) => `${String(e.loc?.[e.loc.length - 1] ?? "Input")}: ${e.msg}`)
      .join(" · ");
  return `The ZELL server isn’t answering (${reply.status}).`;
}

export function send<T>(
  method: "POST" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  return request(path, {
    method,
    signal,
    headers:
      body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export const runPath = (id: string) => `/api/runs/${encodeURIComponent(id)}`;
export const agentPath = (id: string) =>
  `/api/agents/${encodeURIComponent(id)}`;

/** Save a file the server builds, under the name the server gives it. */
export async function download(path: string): Promise<string> {
  const reply = await fetch(API_BASE + path).catch(() => {
    throw new Error("Can’t reach the ZELL server. Check that it’s running.");
  });
  if (!reply.ok) throw new Error(await problem(reply));
  const name =
    reply.headers
      .get("content-disposition")
      ?.match(/filename="([^"]+)"/)?.[1] ?? "zell";
  save(name, await reply.blob());
  return name;
}

export function save(
  name: string,
  content: Blob | string,
  type = "text/plain",
) {
  const url = URL.createObjectURL(
    typeof content === "string" ? new Blob([content], { type }) : content,
  );
  const link = Object.assign(document.createElement("a"), {
    href: url,
    download: name,
  });
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ─── People ──────────────────────────────────────────────────────────────────

export interface Agent {
  id: string;
  name: string;
  age: number | null;
  role: string;
  region: string;
  country: string | null;
  lat: number | null;
  lon: number | null;
  ethnicity: string | null;
  personality_archetype: string | null;
  traits: Record<string, string>;
  persona_status?: "none" | "queued" | "ready" | "failed" | null;
  persona?: Record<string, string>;
}

/** An agent as recorded in a run. The live population may have changed since. */
export interface Participant {
  agent_id: string;
  agent_name: string;
  agent_role: string;
  agent_region: string;
  country: string | null;
  lat: number | null;
  lon: number | null;
  age: number | null;
  ethnicity: string | null;
  personality_archetype: string | null;
  traits?: Record<string, string>;
}

export const asAgent = (p: Participant): Agent => ({
  ...p,
  id: p.agent_id,
  name: p.agent_name,
  role: p.agent_role,
  region: p.agent_region,
  traits: p.traits ?? {},
});

// ─── Runs ────────────────────────────────────────────────────────────────────

export interface Audience {
  countries?: string[];
  roles?: string[];
  share?: number;
}
export interface ScheduledEvent {
  cycle: number;
  event: string;
  audience?: Audience | null;
}
export interface Conditions {
  temperature?: number | null;
  wind?: number | null;
  rain?: number | null;
  conflict?: number | null;
  step?: string;
  news?: string;
  contacts?: boolean;
}
export type RunState =
  "queued" | "running" | "completed" | "stopped" | "failed" | "interrupted";
export interface Point {
  cycle: number;
  answers: number;
  leaving: number;
  trust_fell: number;
  mood: number | null;
}
export interface Run {
  run_id: string;
  event_name: string;
  label: string | null;
  notes: string | null;
  pinned: boolean;
  year: number;
  cycles: number;
  agent_count: number;
  status: RunState;
  error: string | null;
  started_at: string;
  completed_at: string | null;
  parent_run_id: string | null;
  fork_cycle: number | null;
  study_id: string | null;
  study_cycle: number | null;
  arm: "original" | "changed" | "unchanged" | null;
  /** The run or branch this one repeats with other people. */
  repeat_of: string | null;
  model: string | null;
  temperature: number | null;
  seed: number | null;
  schedule: ScheduledEvent[];
  conditions: Conditions;
  last_cycle: number;
  can_branch: boolean;
  points: Point[];
}
export interface CycleSummary {
  cycle: number;
  inherited: boolean;
  agent_count: number;
  migrating_count: number;
  less_trusting_count: number;
  more_trusting_count: number;
  mood: number | null;
  emotion_breakdown: Record<string, number>;
}
export interface RunDetail extends Run {
  checkpoints: number[];
  cycles_recorded: CycleSummary[];
  bulletins: { cycle: number; place: string; content: string }[];
}

export interface Answer {
  id: number;
  run_id: string;
  agent_id: string;
  agent_name: string;
  agent_role: string;
  agent_region: string;
  cycle: number;
  thoughts: string | null;
  emotion: string | null;
  emotional_state: string | null;
  mood: number | null;
  action: string | null;
  plan: string | null;
  said: string | null;
  is_migrating: number;
  migration_destination: string | null;
  migration_intent: string | null;
  trust_change: string | null;
  trust_target: string | null;
  trust_shift: string | null;
  is_less_trusting: number;
  timestamp: string;
  score?: number;
  snippet?: string;
}
export interface AnswerPage {
  total: number;
  page: number;
  pages: number;
  corrected?: string | null;
  responses: Answer[];
}

// ─── Comparison ──────────────────────────────────────────────────────────────

export type Metric = "leaving" | "trust_fell" | "trust_rose" | "mood";
export type Verdict =
  "clear" | "chance" | "unchecked" | "same" | "small" | "none";
export interface Effect {
  metric: Metric;
  label: string;
  changed: number | null;
  control: number | null;
  drift: number | null;
  n: number;
  effect: number | null;
  low: number | null;
  high: number | null;
  verdict: Verdict;
}
export interface Heard {
  cycle: number;
  via: "told" | "contact" | "news";
  from: string | null;
  words: string | null;
}
export type CurvePoint = { cycle: number; shared: boolean } & Record<
  Metric,
  {
    changed?: number | null;
    control: number | null;
    low?: number | null;
    high?: number | null;
  }
>;
interface Planned extends ScheduledEvent {
  /** Its place in the schedule, which the record of who heard what refers to. */
  index: number;
}
export interface Difference {
  added: Planned[];
  removed: Planned[];
  /** Events in both timelines that were first told to other people. */
  retold: (Planned & { before: Audience | null })[];
  conditions: Record<string, [unknown, unknown]>;
  model: [string, string] | null;
}
export interface Person {
  agent_id: string;
  name: string;
  role: string;
  region: string;
  country: string | null;
  impact: number;
  /** What they decided in only one of the timelines, and in which. */
  flips: Partial<Record<Metric, "changed" | "control">>;
  differs: boolean;
  heard: Heard | null;
}
export interface Comparison {
  parent: Pick<
    Run,
    "run_id" | "event_name" | "label" | "year" | "cycles" | "status"
  >;
  study_id: string;
  fork_cycle: number;
  horizon: number;
  cycle: number;
  window: "last" | "all";
  change: Difference | null;
  arms: {
    run_id: string;
    arm: "changed" | "unchanged";
    seed: number;
    status: RunState;
    label: string | null;
    last_cycle: number;
    error: string | null;
    original: boolean | null;
    model: string | null;
  }[];
  pairs: { changed_id: string; control_id: string; seed: number }[];
  agents: number;
  widened: number;
  /** The result in one sentence, once both timelines have answers. */
  finding: string | null;
  effects: Effect[];
  curve: CurvePoint[];
  groups: ({ by: string; value: string; n: number } & Record<
    Metric,
    number | null
  >)[];
  people: Person[];
  reach: {
    reached: number;
    of: number;
    via: Record<Heard["via"], number>;
    flipped_reached: number;
    flipped_rest: number;
  } | null;
  repeatable: number | null;
  notes: string[];
}

/** Every change tried on one run, all measured the same way. */
export interface Tried {
  /** The option the others are measured against, or none for the unchanged run. */
  against: string | null;
  finding: string | null;
  options: {
    run_id: string;
    label: string;
    status: RunState;
    cycle: number;
    agents: number;
    effects: Effect[];
  }[];
}

/** One change in every study that tried it, and over all their people at once. */
export interface Repeated {
  studies: {
    run_id: string;
    label: string;
    status: RunState;
    people: number;
    cycle: number;
    effects: Effect[];
  }[];
  together: {
    people: number;
    finding: string;
    /** `agree` counts the studies that move the same way as everyone together. */
    effects: (Effect & { agree: number })[];
  } | null;
}

export type Input = {
  kind: "broadcast" | "news" | "contact";
  from: string | null;
  from_id: string | null;
  text: string;
};
export type Step = Answer & { heard: Input[] };
export interface Story {
  agent_id: string;
  run_id: string;
  steps: Step[];
  agent: (Omit<Agent, "persona"> & { persona?: string }) | null;
}
export interface Worlds {
  agent_id: string;
  fork_cycle: number;
  changed_id: string;
  control_id: string;
  cycles: {
    cycle: number;
    shared: boolean;
    changed: Step | null;
    control: Step | null;
  }[];
}

// ─── Views of one run ────────────────────────────────────────────────────────

/** [emotion index, mood, leaving, trust, destination index]. See analysis.frames. */
export type State = [number, number | null, number, number, number];
export interface Frames {
  run_id: string;
  /** Where the same people live without the change, for a changed run. */
  twin: string | null;
  emotions: string[];
  agents: Participant[];
  places: { name: string; lat: number; lon: number }[];
  frames: { cycle: number; states: Record<string, State> }[];
}
export interface SpreadEvent {
  index: number;
  cycle: number;
  event: string;
  audience: Audience | null;
  reached: number;
  of: number;
  curve: ({ cycle: number } & Record<Heard["via"], number>)[];
  chain: ({ agent_id: string; name: string } & Partial<Heard>)[];
  links: ({ agent_id: string } & Heard)[];
}
export interface Spread {
  names: Record<string, string>;
  events: SpreadEvent[];
}
export interface Health {
  answers: number;
  checks: {
    key: string;
    label: string;
    value: number;
    ok: boolean;
    text: string;
    fix: string;
  }[];
}
export interface NetworkData {
  agents: Participant[];
  ties: [string, string][];
  talk: {
    from: string;
    to: string;
    cycle: number;
    event: number | null;
    words: string;
  }[];
  trust: {
    from: string;
    to: string;
    cycle: number;
    kind: string;
    words: string;
  }[];
}

// ─── Talking to agents ───────────────────────────────────────────────────────

export interface Interview {
  id: number;
  agent_id: string;
  agent_name: string;
  run_id: string | null;
  cycle: number | null;
  question: string;
  answer: string;
  model: string | null;
  created_at: string;
}
export interface Poll {
  id: string;
  run_id: string | null;
  cycle: number | null;
  question: string;
  options: string[];
  audience: { countries?: string[]; roles?: string[]; count?: number };
  status: "queued" | "running" | "completed" | "stopped" | "failed";
  error: string | null;
  asked: number;
  answered: number;
  model: string | null;
  created_at: string;
}
export interface PollResult extends Poll {
  results: {
    option: string;
    count: number;
    share: number;
    low: number;
    high: number;
  }[];
  groups: { by: string; value: string; n: number; counts: number[] }[];
  answers: {
    agent_id: string;
    agent_name: string;
    agent_role: string;
    agent_region: string;
    choice: number;
    reason: string;
  }[];
}
export interface Evidence {
  run_id: string;
  run: Run;
  agent_id: string | null;
  captured_at: string;
  method: "model" | "records";
  model: string | null;
  /** The records a model pointed at, best first, and the words in them that answer the question. */
  picked?: { ref: string; words: string }[];
  response: string;
  responses: number;
  respondents: number;
  link_count: number;
  limit: number;
  cycles: {
    cycle: number;
    responses: number;
    migrating: number;
    trust_fell: number;
  }[];
  changes: {
    cycle: number;
    paired: number;
    entered: number;
    exited: number;
    new_declines: number;
  }[];
  limitations: string[];
  sources: {
    ref: string;
    score: number | null;
    snippet: string;
    meta: {
      response_id: number;
      agent_id: string;
      agent_name: string;
      agent_region: string;
      cycle: number;
    };
  }[];
  related_edges: {
    ref: string;
    id: number;
    cycle: number;
    source: string;
    source_name?: string;
    target: string;
    target_name?: string;
    relation_type: string;
    context?: string;
  }[];
  /** For a branch: how it differs from the unchanged run. Findings kept earlier lack it. */
  comparison?: {
    cycle: number;
    finding: string;
    effects: (Effect & { ref: string })[];
    pairs: ({
      ref: string;
      agent_id: string;
      name: string;
      role: string;
    } & Record<
      "changed" | "control",
      { state: string; words: string } | null
    >)[];
  } | null;
}

/** One thing asked in the workbench, with everything needed to show it again. */
export type Entry = { key: string; question: string; created_at: string } & (
  | { kind: "ask"; evidence: Evidence }
  | { kind: "interview"; cycle: number | null; answers: Interview[] }
  | { kind: "poll"; cycle: number | null; polls: PollResult[] }
);

// ─── Server state ────────────────────────────────────────────────────────────

export interface Options {
  max_cycles: number;
  max_population: number;
  steps: string[];
  news: string[];
  emotions: string[];
  moods: Record<string, number>;
  countries: string[];
  roles: string[];
  characters: Record<string, string>;
  traits: Record<string, Record<string, string>>;
  sample_study: boolean;
}
export interface Status {
  is_running: boolean;
  stopping: boolean;
  queue: string[];
  run_id: string | null;
  current_event: string;
  label?: string | null;
  arm?: Run["arm"];
  current_cycle: number;
  total_cycles: number;
  completed_agents: number;
  total_agents: number;
  first_cycle?: number;
  missing?: number;
  phase?: "idle" | "people" | "news" | "answers";
  seconds_per_answer?: number | null;
  eta_seconds?: number | null;
  latest?: {
    agent_id: string;
    name: string;
    emotion: string;
    text: string;
    leaving: boolean;
  }[];
}
export interface PersonaStatus {
  total: number;
  completed: number;
  failed: number;
  pending: number;
  in_progress: number;
  estimated_time_remaining: number | null;
  current_agents: string[];
  recently_failed: { name: string; error: string }[];
}
export interface ModelHealth {
  provider: string;
  model: string;
  status: "healthy" | "missing_model" | "unhealthy";
  detail: string | null;
  download: {
    model: string;
    status: "downloading" | "done" | "failed";
    percent: number;
    error: string | null;
  } | null;
}
export interface Stats {
  llm: ModelHealth;
  hardware: { cpu_usage: number; ram_usage: number; ram_total_gb: number };
  backend: { memory_mb: number; uptime_seconds: number };
  agents: number;
}
export interface Settings {
  model: string;
  temperature: number;
  max_tokens: number;
  concurrency: number;
  provider: string;
  server: string;
  has_key: boolean;
  defaults: Pick<
    Settings,
    "model" | "temperature" | "max_tokens" | "concurrency"
  >;
  limits: Record<
    "temperature" | "max_tokens" | "concurrency",
    [min: number, max: number]
  >;
  calls: number;
  seconds_per_call: number | null;
  tokens_per_second: number | null;
}
