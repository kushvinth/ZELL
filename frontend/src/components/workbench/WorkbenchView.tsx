import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Plus, X } from "lucide-react";
import {
  agentPath,
  send,
  type Agent,
  type Entry,
  type Interview,
  type Run,
  type Settings,
} from "@/lib/api";
import { brief, count, duration, stepName, stepWord } from "@/lib/format";
import { useAction, useRequest, useStored } from "@/lib/hooks";
import { differs, useScene, type Condition } from "@/lib/scene";
import { useLive, useZell } from "@/lib/store";
import { SaveMenu } from "../ExportMenu";
import { Portrait } from "../Portrait";
import { RunBar } from "../RunBar";
import { Choices, Empty, Problem, Waiting } from "../ui";
import { EntryCard } from "./Entries";

type Mode = "ask" | "poll" | "interview";
const MOST_PEOPLE = 8;
const SETS = [
  ["Yes", "No", "Not sure"],
  ["Strongly agree", "Agree", "Disagree", "Strongly disagree"],
  ["Better", "The same", "Worse"],
];

export default function WorkbenchView() {
  const { run, runs, agents, setDrawer } = useZell();
  const [scope, setScope] = useStored<"study" | "all">(
    "zell-notebook",
    "study",
  );
  const [round, setRound] = useState(0);
  const here =
    run && scope === "study" ? `?run_id=${encodeURIComponent(run.run_id)}` : "";
  const { data, error, loading, retry } = useRequest<{ entries: Entry[] }>(
    `/api/workbench${here}`,
    round,
  );
  const refresh = () => setRound((n) => n + 1);
  const entries = data?.entries ?? [];
  const waiting = entries.some(
    (e) =>
      e.kind === "poll" &&
      e.polls.some((p) => p.status === "queued" || p.status === "running"),
  );
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(refresh, 2000);
    return () => clearInterval(timer);
  }, [waiting]);

  if (!runs.length && !agents.length)
    return (
      <div className="view">
        <RunBar />
      </div>
    );
  return (
    <div className="view">
      <RunBar />
      <div className="scroll">
        <div className="page notebook">
          {run || agents.length ? (
            <Composer key={run?.run_id ?? "today"} run={run} onDone={refresh} />
          ) : (
            <Empty
              title="Nobody to ask"
              action={
                <button
                  type="button"
                  className="button primary"
                  onClick={() => setDrawer("study")}
                >
                  Add people
                </button>
              }
            >
              Choose a run above, or add people to question them as they are
              today.
            </Empty>
          )}
          <header className="figure-head notebook-head">
            <h1>Notebook</h1>
            <div className="row flex-wrap">
              {run && (
                <Choices
                  label="Entries to show"
                  value={scope}
                  onChange={setScope}
                  options={[
                    ["study", "This study"],
                    ["all", "Everything"],
                  ]}
                />
              )}
              {!!entries.length && (
                <SaveMenu
                  path={`/api/workbench/export${here ? `${here}&` : "?"}`}
                  data={[["json", "As data"]]}
                />
              )}
            </div>
          </header>
          <Problem text={error} retry={retry} />
          {loading && <Waiting>Opening the notebook</Waiting>}
          {data && !entries.length && (
            <p className="text-muted-foreground">
              Every question, interview and poll is kept here with its evidence.
              Export one, or all of them, as a report.
            </p>
          )}
          {entries.map((e) => (
            <EntryCard key={e.key} entry={e} onChange={refresh} />
          ))}
        </div>
      </div>
    </div>
  );
}

/** Questions this run's own figures raise. */
function starters(
  run: Run,
  cycle: number,
  now: Map<string, Condition>,
  parted: boolean,
) {
  const states = [...now.values()];
  const leaving = states.filter((c) => c.leaving).length;
  const lost = states.filter((c) => c.trust < 0).length;
  const feelings = new Map<string, number>();
  for (const { emotion } of states)
    if (emotion) feelings.set(emotion, (feelings.get(emotion) ?? 0) + 1);
  const [common] = [...feelings].sort((a, b) => b[1] - a[1]);
  const news = run.schedule
    .filter((e) => e.cycle <= cycle && e.cycle > 1)
    .pop();
  const when = stepName(run, cycle).toLowerCase();
  return [
    parted ? "What did the change do, and why?" : "",
    leaving
      ? `Why ${leaving === 1 ? "is one person" : `are ${leaving} people`} leaving in ${when}?`
      : `What keeps people at home in ${when}?`,
    lost ? "Who lost trust, and in whom?" : "",
    common ? `What makes people ${common[0]}?` : "",
    news
      ? `What did people make of “${brief(news.event.replace(/\.$/, ""))}”?`
      : "",
  ]
    .filter(Boolean)
    .slice(0, 3);
}

const PLACEHOLDER: Record<Mode, string> = {
  ask: "What are people afraid of losing?",
  poll: "Would you move if your neighbours did?",
  interview: "What would make you change your mind?",
};

function Composer({ run, onDone }: { run?: Run; onDone: () => void }) {
  const { cycle, agents, route, favourites } = useZell();
  const { status } = useLive();
  const { people, now, without, twin } = useScene();
  const [mode, setMode] = useState<Mode>(run ? "ask" : "poll");
  const [text, setText] = useState("");
  const [read, setRead] = useStored("zell-interpret", true);
  const [alone, setAlone] = useState(true);
  const [options, setOptions] = useState<string[]>(SETS[0]);
  const [size, setSize] = useState("");
  const [both, setBoth] = useState(true);
  const [chosen, setChosen] = useState<string[]>([]);
  const [answered, setAnswered] = useState<number | null>(null);
  const act = useAction();
  const { data: settings } = useRequest<Settings>(
    "/api/settings",
    status?.run_id ?? "",
  );

  const everyone = run ? people : agents;
  const single =
    run && route.agent ? everyone.find((p) => p.id === route.agent) : undefined;
  const ideas = useMemo(
    () => (run ? starters(run, cycle, now, !!twin) : []),
    [run, cycle, now, twin],
  );
  const twice = twin && both ? 2 : 1;
  const asked =
    Math.min(everyone.length, Number(size) || everyone.length) * twice;
  const calls =
    mode === "ask" ? 1 : mode === "poll" ? asked : chosen.length * twice;
  const seconds =
    settings?.seconds_per_call != null && calls > 1
      ? (calls * settings.seconds_per_call) / settings.concurrency
      : null;
  const filled = options.map((o) => o.trim()).filter(Boolean);
  const ready =
    !!text.trim() &&
    (mode === "ask"
      ? !!run?.last_cycle
      : mode === "poll"
        ? filled.length > 1 && !!everyone.length
        : !!chosen.length);

  /** “/poll Would you go? | Yes | No” switches mode and fills in the answers. */
  const write = (value: string) => {
    const command = value.match(/^\/(ask|poll|interview)\s/);
    if (command && (command[1] !== "ask" || run)) {
      setMode(command[1] as Mode);
      value = value.slice(command[0].length);
    }
    setText(value);
  };
  const split = (value: string) => {
    const [question, ...answers] = value.split("|").map((s) => s.trim());
    return answers.filter(Boolean).length > 1
      ? { question, answers: answers.filter(Boolean).slice(0, 6) }
      : { question: value.trim(), answers: filled };
  };

  const typed = split(text);

  const targets = [run?.run_id, ...(twin && both ? [twin.run_id] : [])];
  const ask = (value = text) =>
    act.run(async () => {
      if (mode === "ask") {
        await send("POST", "/api/workbench/ask", {
          query: value.trim(),
          run_id: run!.run_id,
          agent_id: single && alone ? single.id : null,
          interpret: read,
        });
      } else if (mode === "poll") {
        const { question, answers } = split(value);
        for (const run_id of targets)
          await send("POST", "/api/polls", {
            question,
            options: answers,
            run_id,
            cycle: run ? cycle : undefined,
            audience: size ? { count: Number(size) } : {},
          });
      } else {
        // A few at a time: the model server queues anything more.
        const waiting = chosen.flatMap((id) =>
          targets.map((run_id) => ({ id, run_id })),
        );
        let problem: unknown;
        setAnswered(0);
        const next = async (): Promise<void> => {
          const job = waiting.shift();
          if (!job) return;
          try {
            await send<Interview>("POST", `${agentPath(job.id)}/interview`, {
              question: value.trim(),
              run_id: job.run_id,
              cycle: run ? cycle : undefined,
            });
            setAnswered((n) => (n ?? 0) + 1);
            onDone();
          } catch (e) {
            problem = e;
            return;
          }
          return next();
        };
        await Promise.all([next(), next()]);
        setAnswered(null);
        if (problem) throw problem;
      }
      setText("");
      onDone();
    });

  const modes: [Mode, string][] = [
    ...(run ? ([["ask", "Ask the records"]] as [Mode, string][]) : []),
    ["interview", "Interview"],
    ["poll", "Poll"],
  ];
  const when = run
    ? `the end of ${stepName(run, cycle).toLowerCase()}`
    : "today";
  const about: Record<Mode, ReactNode> = {
    ask: `ZELL counts every answer${twin ? " and sets people beside themselves without the change" : ""}. ${read ? "The model underlines the words that answer your question. It can’t add any." : "The closest answers are found by the words in your question."}`,
    interview: `Everyone you pick answers in their own words, as they are at ${when}.`,
    poll: `Everyone picks one answer and says why, as they are at ${when}. The run doesn’t change.`,
  };
  if (run && !run.last_cycle)
    return (
      <p className="text-muted-foreground">
        You can question people once the first {stepWord(run)} has finished.
      </p>
    );
  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        if (ready && !act.busy) void ask();
      }}
    >
      <Choices
        label="How to find out"
        value={mode}
        onChange={setMode}
        options={modes}
      />
      <p className="meta">{about[mode]}</p>
      {mode === "interview" && (
        <Panel
          people={everyone}
          now={now}
          without={without}
          favourites={favourites}
          value={chosen}
          onChange={setChosen}
        />
      )}
      <textarea
        className="field"
        rows={2}
        maxLength={mode === "poll" ? 500 : 1000}
        aria-label="Your question"
        placeholder={PLACEHOLDER[mode]}
        value={text}
        onChange={(e) => write(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing)
            return;
          e.preventDefault();
          if (ready && !act.busy) void ask();
        }}
      />
      {mode === "ask" && !text && (
        <div className="chips mt-0">
          {ideas.map((idea) => (
            <button
              key={idea}
              type="button"
              className="chip"
              disabled={act.busy}
              onClick={() => (setText(idea), void ask(idea))}
            >
              {idea}
            </button>
          ))}
        </div>
      )}
      {mode === "poll" &&
        (typed.answers === filled ? (
          <PollOptions value={options} onChange={setOptions} />
        ) : (
          <p className="meta">Answers: {typed.answers.join(", ")}</p>
        ))}
      <div className="composer-foot">
        <div className="composer-more">
          {mode === "ask" && (
            <label className="row">
              <input
                type="checkbox"
                checked={read}
                onChange={() => setRead(!read)}
              />
              Let the model pick the passages
            </label>
          )}
          {mode === "ask" && single && (
            <label className="row">
              <input
                type="checkbox"
                checked={alone}
                onChange={() => setAlone(!alone)}
              />
              Only {single.name}
            </label>
          )}
          {mode === "poll" && (
            <label className="row">
              Ask
              <input
                className="field w-28"
                type="number"
                inputMode="numeric"
                min={1}
                max={everyone.length || undefined}
                placeholder={`all ${everyone.length}`}
                aria-label="How many people to ask"
                value={size}
                onChange={(e) => setSize(e.target.value)}
              />
            </label>
          )}
          {mode !== "ask" && twin && (
            <label className="row">
              <input
                type="checkbox"
                checked={both}
                onChange={() => setBoth(!both)}
              />
              In both timelines
            </label>
          )}
        </div>
        <button className="button primary" disabled={!ready || act.busy}>
          {act.busy
            ? mode === "interview" && answered != null
              ? `${answered} of ${calls} answered`
              : "Asking"
            : mode === "poll"
              ? `Poll ${count(asked / twice, "person", "people")}`
              : mode === "interview" && chosen.length
                ? `Ask ${count(chosen.length, "person", "people")}`
                : "Ask"}
        </button>
      </div>
      {seconds != null && (
        <p className="meta">
          {count(calls, "answer")} from the model, {duration(seconds)}.
        </p>
      )}
      <Problem text={act.error} />
    </form>
  );
}

function PollOptions({
  value,
  onChange,
}: {
  value: string[];
  onChange: (value: string[]) => void;
}) {
  return (
    <fieldset className="poll-options">
      <legend className="sr-only">Possible answers</legend>
      {value.map((option, i) => (
        <span key={i} className="poll-option">
          <input
            className="field"
            maxLength={120}
            aria-label={`Answer ${i + 1}`}
            placeholder={`Answer ${i + 1}`}
            value={option}
            onChange={(e) =>
              onChange(value.map((o, j) => (j === i ? e.target.value : o)))
            }
          />
          {value.length > 2 && (
            <button
              type="button"
              className="tool"
              aria-label={`Remove “${option || `answer ${i + 1}`}”`}
              onClick={() => onChange(value.filter((_, j) => j !== i))}
            >
              <X />
            </button>
          )}
        </span>
      ))}
      <span className="row flex-wrap">
        {value.length < 6 && (
          <button
            type="button"
            className="tool"
            onClick={() => onChange([...value, ""])}
          >
            <Plus />
            Answer
          </button>
        )}
        {SETS.filter((s) => s.join() !== value.join()).map((s) => (
          <button
            key={s[0]}
            type="button"
            className="chip"
            onClick={() => onChange(s)}
          >
            {s[0]} to {s[s.length - 1].toLowerCase()}
          </button>
        ))}
      </span>
    </fieldset>
  );
}

/** Pick who to talk to: by hand, or by what is happening to them. */
function Panel({
  people,
  now,
  without,
  favourites,
  value,
  onChange,
}: {
  people: Agent[];
  now: Map<string, Condition>;
  without: Map<string, Condition>;
  favourites: string[];
  value: string[];
  onChange: (value: string[]) => void;
}) {
  const [query, setQuery] = useState("");
  const chosen = value.flatMap((id) => people.find((p) => p.id === id) ?? []);
  const mix = (list: Agent[]) =>
    [...list]
      .sort(() => Math.random() - 0.5)
      .slice(0, 4)
      .map((p) => p.id);
  const groups: [string, Agent[]][] = [
    [
      "Decided differently",
      people.filter((p) => differs(now.get(p.id), without.get(p.id))),
    ],
    ["Leaving", people.filter((p) => now.get(p.id)?.leaving)],
    ["Lost trust", people.filter((p) => (now.get(p.id)?.trust ?? 0) < 0)],
    ["Worse off", people.filter((p) => (now.get(p.id)?.mood ?? 0) < 0)],
    ["Better off", people.filter((p) => (now.get(p.id)?.mood ?? 0) > 0)],
    ["Starred", people.filter((p) => favourites.includes(p.id))],
    ["Anyone", people],
  ];
  const q = query.trim().toLowerCase();
  const found = q
    ? people
        .filter(
          (p) =>
            !value.includes(p.id) &&
            `${p.name} ${p.role} ${p.region} ${p.country}`
              .toLowerCase()
              .includes(q),
        )
        .slice(0, 6)
    : [];
  return (
    <div className="space-y-2">
      {!!chosen.length && (
        <div className="chips mt-0">
          {chosen.map((p) => (
            <button
              key={p.id}
              type="button"
              className="chip with-face"
              onClick={() => onChange(value.filter((id) => id !== p.id))}
            >
              <Portrait id={p.id} size={22} />
              {p.name}
              <X aria-label="Remove" />
            </button>
          ))}
        </div>
      )}
      <div className="row flex-wrap">
        <input
          className="field w-52"
          type="search"
          aria-label="Find someone to ask"
          placeholder="Find someone"
          disabled={value.length >= MOST_PEOPLE}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            if (found[0]) {
              onChange([...value, found[0].id]);
              setQuery("");
            }
          }}
        />
        {groups
          .filter(([, list]) => list.length)
          .map(([label, list]) => (
            <button
              key={label}
              type="button"
              className="chip"
              title={`Up to four people at random: ${label.toLowerCase()}`}
              onClick={() => onChange(mix(list))}
            >
              {label} {label === "Anyone" ? "" : list.length}
            </button>
          ))}
      </div>
      {!!found.length && (
        <div className="chips mt-0">
          {found.map((p) => (
            <button
              key={p.id}
              type="button"
              className="chip with-face"
              onClick={() => {
                onChange([...value, p.id].slice(0, MOST_PEOPLE));
                setQuery("");
              }}
            >
              <Portrait id={p.id} size={22} />
              {p.name}
              <span className="text-muted-foreground font-normal">
                {p.role}
              </span>
            </button>
          ))}
        </div>
      )}
      {!!q && !found.length && (
        <p className="meta">Nobody matches “{query}”.</p>
      )}
      {value.length >= MOST_PEOPLE && (
        <p className="meta">
          Up to {MOST_PEOPLE} people at a time. Poll everyone to reach more.
        </p>
      )}
    </div>
  );
}
