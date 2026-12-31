/** What the notebook holds: a question put to the records, to people, or to everyone. */
import { useRef, useState, type ReactNode } from "react";
import { Square, Trash2 } from "lucide-react";
import {
  send,
  type Entry,
  type Evidence,
  type Interview,
  type PollResult,
  type Run,
} from "@/lib/api";
import {
  ago,
  capital,
  count,
  percent,
  stepName,
  stepWord,
  title,
} from "@/lib/format";
import { still } from "@/lib/hooks";
import { MEASURES } from "@/lib/scene";
import { useZell } from "@/lib/store";
import { Bars, Effects, Figure, Lines } from "../Charts";
import { SaveMenu } from "../ExportMenu";
import { MarkdownRenderer } from "../MarkdownRenderer";
import { Portrait } from "../Portrait";
import { Confirm, Guard, Problem } from "../ui";

type Of<K extends Entry["kind"]> = Extract<Entry, { kind: K }>;
const FEW = 4;

export function EntryCard({
  entry,
  onChange,
}: {
  entry: Entry;
  onChange: () => void;
}) {
  const { notify } = useZell();
  const forget = () =>
    void send("DELETE", `/api/workbench/${entry.key}`)
      .then(onChange)
      .catch((e: Error) => notify(e.message, { bad: true }));
  return (
    <article className="entry" id={entry.key}>
      <header className="entry-head">
        <h2 className="flex-1">{entry.question}</h2>
        <div className="row gap-0">
          <SaveMenu
            quiet
            path={`/api/workbench/export?key=${entry.key}&`}
            data={[["json", "As data"]]}
          />
          <Confirm
            action="Delete"
            question={
              <p>
                {entry.kind === "ask"
                  ? "Delete this finding? The run it came from stays."
                  : "Delete this question and its answers? The people and the run stay."}
              </p>
            }
            onConfirm={forget}
          >
            <button
              type="button"
              className="tool"
              aria-label="Delete"
              title="Delete"
            >
              <Trash2 />
            </button>
          </Confirm>
        </div>
      </header>
      <Guard instead={<Problem text="ZELL can’t read what was kept here." />}>
        {entry.kind === "ask" ? (
          <Finding entry={entry} />
        ) : entry.kind === "interview" ? (
          <Conversation entry={entry} />
        ) : (
          <Vote entry={entry} onChange={onChange} />
        )}
      </Guard>
    </article>
  );
}

function More({
  all,
  shown,
  onClick,
}: {
  all: number;
  shown: number;
  onClick: () => void;
}) {
  if (all <= shown) return null;
  return (
    <button type="button" className="button small mt-3" onClick={onClick}>
      Show all {all}
    </button>
  );
}

/** What someone said, with the words that answer the question underlined. */
function Marked({ text, part }: { text: string; part?: string }) {
  const at = part ? text.indexOf(part) : -1;
  if (!part || at < 0) return text;
  return (
    <>
      {text.slice(0, at)}
      <mark>{part}</mark>
      {text.slice(at + part.length)}
    </>
  );
}

/** Someone's words, and a way to the moment they said them. */
function Said({
  id,
  name,
  words,
  note,
  onOpen,
}: {
  id: string;
  name: string;
  words: ReactNode;
  note: ReactNode;
  onOpen: () => void;
}) {
  return (
    <button type="button" className="quoted" onClick={onOpen}>
      <Portrait id={id} size={36} />
      <span className="min-w-0">
        <span className="voice block">{words}</span>
        <span className="meta block">
          <span className="text-foreground font-medium">{name}</span> {note}
        </span>
      </span>
    </button>
  );
}

/** The same person in both timelines. */
function Twice({
  id,
  name,
  code,
  sides,
}: {
  id: string;
  name: string;
  code?: string;
  sides: {
    changed: boolean;
    state?: string;
    words?: ReactNode;
    onOpen: () => void;
  }[];
}) {
  return (
    <>
      <p className="row mb-3 font-medium">
        <Portrait id={id} size={36} />
        {name}
        {code && <span className="meta">{code}</span>}
      </p>
      <div className="worlds">
        {sides.map(({ changed, state, words, onOpen }, i) => (
          <button
            key={i}
            type="button"
            className="world"
            style={{
              borderTopColor: changed ? "var(--changed)" : "var(--unchanged)",
            }}
            onClick={onOpen}
          >
            <span className="meta block">
              {changed ? "With the change" : "Without it"}
              {state && `: ${state.charAt(0).toLowerCase()}${state.slice(1)}`}
            </span>
            {words && <span className="voice block">{words}</span>}
          </button>
        ))}
      </div>
    </>
  );
}

/** The run is only named when it isn't the one already on screen. */
function Where({
  run,
  cycle,
  children,
}: {
  run?: Run;
  cycle: number | null;
  children?: ReactNode;
}) {
  const { run: open } = useZell();
  return (
    <p className="meta">
      {[
        !run
          ? "Today’s population"
          : run.run_id === open?.run_id
            ? ""
            : title(run),
        run && cycle != null ? stepName(run, cycle) : "",
      ]
        .filter(Boolean)
        .join(" · ")}
      {children}
    </p>
  );
}

// ─── A question about the records ────────────────────────────────────────────

/** What sets a branch apart: each measure, and the people it moved most. */
function Compared({ evidence, lit }: { evidence: Evidence; lit: string }) {
  const { go } = useZell();
  const [all, setAll] = useState(false);
  const { run, comparison: both, picked = [] } = evidence;
  if (!both) return null;
  const most = Math.max(2, picked.filter((p) => p.ref.startsWith("P")).length);
  const pairs =
    all || lit.startsWith("P") ? both.pairs : both.pairs.slice(0, most);
  return (
    <section>
      <h3 className="entry-part">With the change and without it</h3>
      {!!both.effects.length && (
        <>
          <p className="meta mb-2">{stepName(run, both.cycle)}</p>
          <Effects effects={both.effects} lit={lit} />
        </>
      )}
      {!!pairs.length && (
        <ul className="quotes mt-2">
          {pairs.map((p) => (
            <li
              key={p.ref}
              data-ref={p.ref}
              data-lit={p.ref === lit || undefined}
            >
              <Twice
                id={p.agent_id}
                name={p.name}
                code={p.ref}
                sides={[p.changed, p.control].map((side, i) => ({
                  changed: !i,
                  state: side?.state ?? "no answer",
                  words: side && (
                    <Marked
                      text={side.words}
                      part={picked.find((x) => x.ref === p.ref)?.words}
                    />
                  ),
                  onOpen: () =>
                    go({
                      view: "timelines",
                      tab: "worlds",
                      run: run.run_id,
                      agent: p.agent_id,
                    }),
                }))}
              />
            </li>
          ))}
        </ul>
      )}
      <More
        all={both.pairs.length}
        shown={pairs.length}
        onClick={() => setAll(true)}
      />
    </section>
  );
}

function Finding({ entry }: { entry: Of<"ask"> }) {
  const { go, agents } = useZell();
  const e: Evidence = entry.evidence;
  const run = e.run;
  const [all, setAll] = useState(false);
  const [lit, setLit] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const details = useRef<HTMLDetailsElement>(null);
  const matched = e.sources.some((s) => s.score != null);
  const sources = all ? e.sources : e.sources.slice(0, FEW);
  const about = e.agent_id
    ? (e.sources[0]?.meta.agent_name ??
      e.comparison?.pairs[0]?.name ??
      agents.find((a) => a.id === e.agent_id)?.name)
    : null;

  /** Bring the record behind a reference into view. */
  const point = (ref: string) => {
    if (ref.startsWith("R")) setAll(true);
    else if (/^[CL]/.test(ref)) details.current!.open = true;
    setLit(ref);
    requestAnimationFrame(() =>
      box.current?.querySelector(`[data-ref="${ref}"]`)?.scrollIntoView({
        block: "center",
        behavior: still() ? "auto" : "smooth",
      }),
    );
  };
  const share = (key: "migrating" | "trust_fell") =>
    e.cycles.map((c) => (c.responses ? c[key] / c.responses : null));
  return (
    <div ref={box}>
      <p className="meta">
        {[
          title(run),
          about ? `only ${about}` : "",
          e.method === "model"
            ? `passages picked by ${e.model}`
            : "found by the words in the question",
          ago(entry.created_at),
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {/* Without a change to judge, the answer is what people said. */}
      {(e.comparison || (!matched && e.method === "records")) && (
        <div className="entry-answer">
          <MarkdownRenderer
            content={e.response}
            cite={(ref) => {
              const who = e.comparison?.pairs.find((p) => p.ref === ref);
              return (
                <button
                  type="button"
                  className={who ? "cite face" : "cite"}
                  aria-label={
                    who
                      ? `Show ${who.name} in both timelines`
                      : `Show record ${ref}`
                  }
                  onClick={() => point(ref)}
                >
                  {who ? <Portrait id={who.agent_id} size={22} /> : ref}
                </button>
              );
            }}
          />
        </div>
      )}
      <Compared evidence={e} lit={lit} />
      {!!sources.length && (
        <>
          <h3 className="entry-part">
            {matched || e.method === "model"
              ? "What they said"
              : "Recent answers"}
          </h3>
          <ul className="quotes">
            {sources.map((s) => (
              <li
                key={s.ref}
                data-ref={s.ref}
                data-lit={s.ref === lit || undefined}
              >
                <Said
                  id={s.meta.agent_id}
                  name={s.meta.agent_name}
                  words={
                    <Marked
                      text={s.snippet}
                      part={e.picked?.find((x) => x.ref === s.ref)?.words}
                    />
                  }
                  note={`${stepName(run, s.meta.cycle)} · ${s.ref}`}
                  onOpen={() =>
                    go({
                      run: run.run_id,
                      cycle: s.meta.cycle,
                      agent: s.meta.agent_id,
                    })
                  }
                />
              </li>
            ))}
          </ul>
          <More
            all={e.sources.length}
            shown={sources.length}
            onClick={() => setAll(true)}
          />
        </>
      )}
      <details ref={details} className="entry-more">
        <summary>
          Counts, links and limits
          <span className="meta">
            {" "}
            {count(e.responses, "answer")} from{" "}
            {count(e.respondents, "person", "people")}
          </span>
        </summary>
        <div className="space-y-6 pt-3">
          {!!e.cycles.length && (
            <Figure
              title={
                about ? `${about}, by ${stepWord(run)}` : "Everyone in this run"
              }
              about="Counted from every recorded answer, not only the ones above"
              legend={MEASURES}
              table={{
                head: [
                  capital(stepWord(run)),
                  "Answers",
                  "Leaving",
                  "Lost trust",
                  "Decided to leave",
                  "Decided to stay",
                  "Newly lost trust",
                ],
                rows: e.cycles.map((c) => {
                  const change = e.changes.find((x) => x.cycle === c.cycle);
                  return [
                    <span
                      key="c"
                      data-ref={`C${c.cycle}`}
                      data-lit={lit === `C${c.cycle}` || undefined}
                    >
                      {stepName(run, c.cycle)}{" "}
                      <span className="text-muted-foreground">C{c.cycle}</span>
                    </span>,
                    c.responses,
                    c.migrating,
                    c.trust_fell,
                    change?.entered ?? "–",
                    change?.exited ?? "–",
                    change?.new_declines ?? "–",
                  ];
                }),
              }}
              tableFirst={e.cycles.length < 2 || lit.startsWith("C") || !!about}
            >
              <Lines
                metric="leaving"
                names={e.cycles.map((c) => stepName(run, c.cycle))}
                series={[
                  { ...MEASURES[0], values: share("migrating") },
                  { ...MEASURES[1], values: share("trust_fell") },
                ]}
                height={200}
                describe={`Share of people leaving home and losing trust, by ${stepWord(run)}`}
              />
            </Figure>
          )}
          {!!e.related_edges.length && (
            <section>
              <h3>Who mentioned or trusted whom</h3>
              <ul className="links">
                {e.related_edges.map((l) => (
                  <li
                    key={l.ref}
                    data-ref={l.ref}
                    data-lit={l.ref === lit || undefined}
                  >
                    <span className="meta">{l.ref}</span>
                    <span>
                      {l.source_name ?? l.source}{" "}
                      {l.relation_type === "trusts_more"
                        ? "trusts them more:"
                        : l.relation_type === "trusts_less"
                          ? "trusts them less:"
                          : "mentioned"}{" "}
                      {l.target_name ?? l.target}
                      {l.context && (
                        <span className="voice block">{l.context}</span>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <ul className="notes">
            {e.limitations.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        </div>
      </details>
    </div>
  );
}

// ─── A question to several people ────────────────────────────────────────────

function Conversation({ entry }: { entry: Of<"interview"> }) {
  const { runs, go } = useZell();
  const [all, setAll] = useState(false);
  const runOf = (a: Interview) => runs.find((r) => r.run_id === a.run_id);
  const people = [
    ...new Map(entry.answers.map((a) => [a.agent_id, a.agent_name])),
  ];
  const shown = all ? people : people.slice(0, FEW);
  const open = (a: Interview) =>
    go({
      run: a.run_id ?? "none",
      cycle: a.cycle || undefined,
      agent: a.agent_id,
    });
  // Someone asked in both timelines answers twice: once as they are, once as they would have been.
  const several = new Set(entry.answers.map((a) => a.run_id)).size > 1;
  return (
    <>
      <Where run={runOf(entry.answers[0])} cycle={entry.cycle}>
        {" · "}
        {count(people.length, "person", "people")}
        {several ? " in both timelines" : ""} · {ago(entry.created_at)}
      </Where>
      <ul className="quotes mt-4">
        {shown.map(([id, name]) => {
          const answers = entry.answers.filter((a) => a.agent_id === id);
          if (!several)
            return answers.map((a) => (
              <li key={a.id}>
                <Said
                  id={id}
                  name={name}
                  words={a.answer}
                  note=""
                  onOpen={() => open(a)}
                />
              </li>
            ));
          return (
            <li key={id}>
              <Twice
                id={id}
                name={name}
                sides={answers
                  .map((a) => ({
                    changed: runOf(a)?.arm === "changed",
                    words: a.answer,
                    onOpen: () => open(a),
                  }))
                  .sort((a, b) => Number(b.changed) - Number(a.changed))}
              />
            </li>
          );
        })}
      </ul>
      <More
        all={people.length}
        shown={shown.length}
        onClick={() => setAll(true)}
      />
    </>
  );
}

// ─── A question to everyone ──────────────────────────────────────────────────

const working = (p: PollResult) =>
  p.status === "queued" || p.status === "running";

function Vote({
  entry,
  onChange,
}: {
  entry: Of<"poll">;
  onChange: () => void;
}) {
  const { runs, go, notify } = useZell();
  const [all, setAll] = useState(false);
  const [allTurned, setAllTurned] = useState(false);
  // The changed timeline comes first, like everywhere else.
  const polls = [...entry.polls].sort(
    (a, b) => Number(arm(b) === "changed") - Number(arm(a) === "changed"),
  );
  function arm(p: PollResult) {
    return runs.find((r) => r.run_id === p.run_id)?.arm;
  }
  const [first] = polls;
  const run = runs.find((r) => r.run_id === first.run_id);
  const several = polls.length > 1;
  const tint = (p: PollResult) =>
    arm(p) === "changed"
      ? "var(--changed)"
      : several
        ? "var(--unchanged)"
        : "var(--third)";
  const name = (p: PollResult) => {
    const r = runs.find((x) => x.run_id === p.run_id);
    return !r
      ? "Today’s population"
      : several && r.arm === "changed"
        ? "With the change"
        : several
          ? "Without it"
          : title(r);
  };
  const going = polls.filter(working);
  const answers = polls.flatMap((p) =>
    p.answers.map((a) => ({ ...a, poll: p })),
  );
  const shown = all ? answers : answers.slice(0, FEW);

  // The same people answer in both timelines, so it's possible to say who thinks differently.
  const other =
    polls.length === 2
      ? new Map(polls[1].answers.map((a) => [a.agent_id, a]))
      : null;
  const both = other ? first.answers.filter((a) => other.has(a.agent_id)) : [];
  const turned = both.filter(
    (a) => other!.get(a.agent_id)!.choice !== a.choice,
  );
  const listed = allTurned ? turned : turned.slice(0, 2 * FEW);

  const stop = () =>
    void Promise.all(going.map((p) => send("POST", `/api/polls/${p.id}/stop`)))
      .then(onChange)
      .catch((e: Error) => notify(e.message, { bad: true }));
  return (
    <>
      <Where run={run} cycle={entry.cycle}>
        {" · "}
        {polls.map((p) => `${p.answered} of ${p.asked}`).join(" and ")} answered
        · {ago(entry.created_at)}
      </Where>
      {!!going.length && (
        <div className="row mt-3" role="status">
          <progress
            value={polls.reduce((n, p) => n + p.answered, 0)}
            max={polls.reduce((n, p) => n + p.asked, 0)}
            aria-label="Answers to this poll"
          />
          <button type="button" className="button small" onClick={stop}>
            <Square />
            Stop
          </button>
        </div>
      )}
      {polls.map((p) => (
        <Problem key={p.id} text={p.error ?? ""} />
      ))}
      {!!answers.length && (
        <div className="mt-5">
          <Figure
            title={
              several
                ? "How they answered in each timeline"
                : "How they answered"
            }
            about="The thin line is a 95% interval. A small group leaves it wide."
            legend={
              several
                ? polls.map((p) => ({
                    label: name(p),
                    color: tint(p),
                    kind: "block" as const,
                  }))
                : undefined
            }
            table={{
              head: [
                "Answer",
                ...polls.map(name),
                ...polls.map((p) =>
                  several
                    ? `95% interval, ${name(p).toLowerCase()}`
                    : "95% interval",
                ),
              ],
              rows: first.options.map((option, i) => [
                option,
                ...polls.map(
                  (p) =>
                    `${p.results[i].count} (${percent(p.results[i].share)})`,
                ),
                ...polls.map(
                  (p) =>
                    `${percent(p.results[i].low)} to ${percent(p.results[i].high)}`,
                ),
              ]),
            }}
          >
            <Bars
              rows={first.options.map((label, i) => ({
                label,
                parts: polls.map((p) => ({
                  name: several ? name(p) : undefined,
                  share: p.results[i].share,
                  low: p.results[i].low,
                  high: p.results[i].high,
                  note: `${percent(p.results[i].share)} (${p.results[i].count})`,
                  color: tint(p),
                })),
              }))}
            />
          </Figure>
        </div>
      )}
      {!!both.length && !going.length && (
        <section className="mt-5">
          <h3 className="entry-part">
            {turned.length
              ? `${turned.length} of ${both.length} answer differently in the other timeline`
              : `All ${both.length} give the same answer in both timelines`}
          </h3>
          {!!turned.length && (
            <ul className="flips">
              {listed.map((a) => (
                <li key={a.agent_id}>
                  <button
                    type="button"
                    className="person"
                    onClick={() =>
                      go({
                        view: "timelines",
                        run: first.run_id!,
                        agent: a.agent_id,
                        tab: "worlds",
                      })
                    }
                  >
                    <Portrait id={a.agent_id} size={36} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">
                        {a.agent_name}
                      </span>
                      <span className="meta block">
                        “{first.options[a.choice]}” with the change, “
                        {first.options[other!.get(a.agent_id)!.choice]}” without
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <More
            all={turned.length}
            shown={listed.length}
            onClick={() => setAllTurned(true)}
          />
        </section>
      )}
      {!!answers.length && (
        <>
          <h3 className="entry-part">Why</h3>
          <ul className="quotes">
            {shown.map((a) => (
              <li key={`${a.poll.id}${a.agent_id}`}>
                <Said
                  id={a.agent_id}
                  name={a.agent_name}
                  words={a.reason}
                  note={`chose “${first.options[a.choice]}”${several ? `, ${name(a.poll).toLowerCase()}` : ""}`}
                  onOpen={() =>
                    go({
                      run: a.poll.run_id ?? "none",
                      cycle: a.poll.cycle || undefined,
                      agent: a.agent_id,
                    })
                  }
                />
              </li>
            ))}
          </ul>
          <More
            all={answers.length}
            shown={shown.length}
            onClick={() => setAll(true)}
          />
        </>
      )}
      {polls.some((p) => p.groups.length) && (
        <details className="entry-more">
          <summary>By group</summary>
          {polls.map((p) => (
            <div key={p.id} className="table-wrap mb-4">
              <table className="data">
                <thead>
                  <tr>
                    <th>{several ? name(p) : "Group"}</th>
                    <th>People</th>
                    {p.options.map((o) => (
                      <th key={o}>{o}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {p.groups.map((g) => (
                    <tr key={`${g.by}${g.value}`}>
                      <td>
                        <span className="text-muted-foreground">{g.by}: </span>
                        {capital(g.value)}
                      </td>
                      <td>{g.n}</td>
                      {g.counts.map((n, i) => (
                        <td key={i}>{percent(n / g.n)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
          <p className="meta">
            Groups this small swing widely, so treat them as leads.
          </p>
        </details>
      )}
    </>
  );
}
