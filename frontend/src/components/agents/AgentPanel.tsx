import { useEffect, useMemo, useRef, useState } from "react";
import {
  Ellipsis,
  Mail,
  Newspaper,
  PenLine,
  Radio,
  Star,
  Trash2,
  UserRound,
} from "lucide-react";
import { DropdownMenu } from "radix-ui";
import {
  agentPath,
  runPath,
  send,
  type Agent,
  type Answer,
  type Interview,
  type Step,
  type Story,
} from "@/lib/api";
import { capital, count, place, stepName, stepWord, title } from "@/lib/format";
import { useAction, useRequest } from "@/lib/hooks";
import { postcard } from "@/lib/postcard";
import { useLive, useZell, versionOf } from "@/lib/store";
import { Portrait } from "../Portrait";
import { Choices, Empty, Problem, Waiting } from "../ui";

type Tab = "story" | "profile" | "interview";

export function AgentPanel({ id }: { id: string }) {
  const zell = useZell();
  const {
    run,
    cycle,
    go,
    agents,
    favourites,
    toggleFavourite,
    notify,
    reload,
  } = zell;
  const { poke, personas } = useLive();
  const [tab, setTab] = useState<Tab>("story");
  const act = useAction();
  const living = agents.find((a) => a.id === id);
  const story = useRequest<Story>(
    run ? `${runPath(run.run_id)}/agents/${encodeURIComponent(id)}` : null,
    versionOf(run),
  );
  const profile = useRequest<Agent>(
    living ? agentPath(id) : null,
    `${living?.persona_status}${personas?.completed ?? 0}`,
  );
  const agent = story.data?.agent ?? living ?? null;
  const steps = story.data?.steps ?? [];
  const now = steps.find((s) => s.cycle === cycle);
  const starred = favourites.includes(id);

  if (!agent) {
    if (story.loading || profile.loading)
      return <Waiting>Opening their file</Waiting>;
    return (
      <Empty title={run ? "Not in this run" : "No longer here"}>
        {run
          ? "This person didn’t take part in it. Choose another run, or someone else."
          : "This person was removed from the population."}
      </Empty>
    );
  }

  const writeCard = () => {
    const from = now ?? steps[steps.length - 1];
    const words = from?.said || from?.thoughts || from?.action;
    if (!from || !words)
      return notify("They haven’t said anything to write on a postcard yet.");
    void postcard({
      id,
      name: agent.name,
      about: [agent.role, place(agent)].filter(Boolean).join(", "),
      words,
      when: stepName(run, from.cycle),
      where: agent.region || agent.country || "",
      event: run ? run.event_name : "",
    }).catch(() => notify("The postcard couldn’t be drawn.", { bad: true }));
  };

  return (
    <>
      <div className="agent-head">
        <Portrait id={id} size={64} selected />
        <div className="min-w-0 flex-1">
          <h3 className="text-base">{agent.name}</h3>
          <p className="meta">
            {[agent.age, agent.role].filter(Boolean).join(", ")}
          </p>
          <p className="meta">{place(agent)}</p>
        </div>
        <div className="row gap-0 self-start">
          <button
            type="button"
            className="tool"
            aria-pressed={starred}
            aria-label={starred ? "Remove the star" : "Star this person"}
            title={starred ? "Remove the star" : "Star"}
            onClick={() => toggleFavourite(id)}
          >
            <Star
              fill={starred ? "currentColor" : "none"}
              className={starred ? "text-primary" : undefined}
            />
          </button>
          <DropdownMenu.Root>
            <DropdownMenu.Trigger className="tool" aria-label="More">
              <Ellipsis />
            </DropdownMenu.Trigger>
            <DropdownMenu.Content
              className="floating menu"
              align="end"
              sideOffset={4}
              collisionPadding={12}
            >
              {!!steps.length && (
                <DropdownMenu.Item onSelect={writeCard}>
                  <Mail />
                  Save a postcard
                </DropdownMenu.Item>
              )}
              {living && (
                <DropdownMenu.Item
                  onSelect={() =>
                    void act.run(async () => {
                      await send("POST", `${agentPath(id)}/persona`);
                      profile.retry();
                      await reload();
                      setTab("profile");
                    })
                  }
                >
                  <PenLine />
                  {living.persona_status === "ready"
                    ? "Write a new persona"
                    : "Write a persona"}
                </DropdownMenu.Item>
              )}
              {living && (
                <DropdownMenu.Item
                  className="text-destructive"
                  onSelect={() =>
                    void act.run(async () => {
                      await send("POST", "/api/agents/delete", { ids: [id] });
                      await reload();
                      poke();
                      if (!run) go({ agent: undefined });
                      notify(
                        `${agent.name} left the population. Finished runs still include them.`,
                      );
                    })
                  }
                >
                  <Trash2 />
                  Remove from the population
                </DropdownMenu.Item>
              )}
            </DropdownMenu.Content>
          </DropdownMenu.Root>
        </div>
      </div>
      <div className="px-4 pb-3 border-b">
        <Choices
          full
          label="About this person"
          value={tab}
          onChange={setTab}
          options={[
            ["story", "Story"],
            ["profile", "Profile"],
            ["interview", "Interview"],
          ]}
        />
        {act.busy && <Waiting>Working on it</Waiting>}
        <Problem text={act.error} />
      </div>
      <div className="rail-body">
        {tab === "story" &&
          (run ? (
            <StoryTab story={story} cycle={cycle} />
          ) : (
            <HistoryTab id={id} />
          ))}
        {tab === "profile" && (
          <Profile agent={agent} sections={profile.data?.persona} />
        )}
        {tab === "interview" && <InterviewTab agent={agent} />}
      </div>
    </>
  );
}

const HEARD = { broadcast: Radio, news: Newspaper, contact: UserRound };

/** What reached them, what they felt, did and said. */
export function StepCard({ step }: { step: Step }) {
  const { go } = useZell();
  return (
    <div className="space-y-3">
      {step.heard.map((h, i) => {
        const Icon = HEARD[h.kind];
        return (
          <div key={i} className="heard">
            <Icon aria-hidden="true" />
            <p className="min-w-0">
              <span className="text-muted-foreground">
                {h.kind === "contact" ? (
                  <button
                    type="button"
                    className="link"
                    onClick={() => h.from_id && go({ agent: h.from_id })}
                  >
                    {h.from ?? "Someone they know"}
                  </button>
                ) : h.kind === "news" ? (
                  "In the news"
                ) : (
                  "They were told"
                )}
              </span>
              <span className={h.kind === "contact" ? "voice block" : "block"}>
                {h.kind === "contact" ? `“${h.text}”` : h.text}
              </span>
            </p>
          </div>
        );
      })}
      <Reply answer={step} />
    </div>
  );
}

/** One answer, in the agent's own words first. */
export function Reply({ answer: a }: { answer: Answer }) {
  const tags = [
    a.emotion ? capital(a.emotion) : "",
    a.is_migrating
      ? `Leaving${a.migration_destination ? ` for ${a.migration_destination}` : ""}`
      : "",
    a.is_less_trusting
      ? `Lost trust${a.trust_target ? ` in ${a.trust_target}` : ""}`
      : "",
    !a.is_less_trusting && a.trust_change === "increase"
      ? `Gained trust${a.trust_target ? ` in ${a.trust_target}` : ""}`
      : "",
  ].filter(Boolean);
  return (
    <div className="space-y-2">
      {a.thoughts && <p className="voice">{a.thoughts}</p>}
      {a.action && <p>{a.action}</p>}
      {a.said && (
        <p className="voice said">
          <span className="sr-only">Said out loud: </span>“{a.said}”
        </p>
      )}
      {a.plan && <p className="text-muted-foreground">Next: {a.plan}</p>}
      {!!tags.length && (
        <p className="tags">
          {tags.map((t) => (
            <span key={t}>{t}</span>
          ))}
        </p>
      )}
    </div>
  );
}

function StoryTab({
  story,
  cycle,
}: {
  story: ReturnType<typeof useRequest<Story>>;
  cycle: number;
}) {
  const { run, go, route } = useZell();
  const here = useRef<HTMLLIElement>(null);
  const steps = story.data?.steps ?? [];
  // Newer browsers return a promise from scrollIntoView, which React would take for a cleanup.
  useEffect(
    () => void here.current?.scrollIntoView({ block: "nearest" }),
    [cycle, steps.length],
  );
  if (story.loading) return <Waiting>Opening their file</Waiting>;
  if (story.error && !steps.length)
    return (
      <div className="p-4">
        <Problem text={story.error} retry={story.retry} />
      </div>
    );
  if (!steps.length)
    return (
      <Empty title="No answers yet">
        Their story starts when the first {stepWord(run)} has finished.
      </Empty>
    );
  return (
    <>
      {run?.parent_run_id && (
        <a
          className="twin"
          href={`#/timelines?run=${run.run_id}&agent=${encodeURIComponent(route.agent!)}&tab=worlds`}
        >
          See them in both timelines
        </a>
      )}
      <ol className="story">
        {steps.map((s) => (
          <li
            key={s.id}
            ref={s.cycle === cycle ? here : undefined}
            aria-current={s.cycle === cycle ? "step" : undefined}
          >
            <button
              type="button"
              className="story-when"
              onClick={() => go({ cycle: s.cycle })}
            >
              {stepName(run, s.cycle)}
            </button>
            <StepCard step={s} />
          </li>
        ))}
      </ol>
    </>
  );
}

/** Everything someone has answered, across runs. */
function HistoryTab({ id }: { id: string }) {
  const { runs, go } = useZell();
  const { data, error, loading, retry } = useRequest<{ history: Answer[] }>(
    `${agentPath(id)}/history`,
    runs.length,
  );
  if (loading) return <Waiting>Opening their file</Waiting>;
  if (error)
    return (
      <div className="p-4">
        <Problem text={error} retry={retry} />
      </div>
    );
  if (!data?.history.length)
    return (
      <Empty title="No story yet">
        Include them in a study to see what they do.
      </Empty>
    );
  return (
    <ol className="story">
      {data.history.map((a) => {
        const run = runs.find((r) => r.run_id === a.run_id);
        return (
          <li key={a.id}>
            <button
              type="button"
              className="story-when"
              onClick={() => go({ run: a.run_id, cycle: a.cycle })}
            >
              {stepName(run, a.cycle)}{" "}
              <span className="meta">{run ? title(run) : ""}</span>
            </button>
            <Reply answer={a} />
          </li>
        );
      })}
    </ol>
  );
}

function Profile({
  agent,
  sections,
}: {
  agent: Omit<Agent, "persona"> & { persona?: string | Record<string, string> };
  sections?: Record<string, string>;
}) {
  // A run keeps the persona its agents actually had, as lines of “Name: text”.
  const text = useMemo<[string, string][]>(() => {
    if (typeof agent.persona === "string")
      return agent.persona
        .split("\n")
        .filter(Boolean)
        .map((line): [string, string] => {
          const at = line.indexOf(": ");
          return at > 0 && at < 40
            ? [line.slice(0, at), line.slice(at + 2)]
            : ["", line];
        });
    return Object.entries(sections ?? {});
  }, [agent.persona, sections]);
  const facts = [
    ["Character", agent.personality_archetype],
    ["Ethnicity", agent.ethnicity],
    ...Object.entries(agent.traits ?? {}).map(([k, v]) => [capital(k), v]),
  ].filter(([, v]) => v);
  return (
    <div className="p-4 space-y-5">
      {!!facts.length && (
        <dl className="facts">
          {facts.map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{capital(String(v))}</dd>
            </div>
          ))}
        </dl>
      )}
      {text.map(([name, body], i) => (
        <section key={i}>
          {name && <h4 className="mb-1">{capital(name.replace(/_/g, " "))}</h4>}
          <p className="prose">{body}</p>
        </section>
      ))}
      {!text.length && (
        <p className="text-muted-foreground">
          {agent.persona_status === "queued"
            ? "Their persona is being written."
            : "No written persona. Their answers rest on the facts above."}
        </p>
      )}
    </div>
  );
}

const OPENERS = [
  "What worries you most right now?",
  "Who do you trust, and why?",
  "What would change your mind?",
];

function InterviewTab({ agent }: { agent: Pick<Agent, "id" | "name"> }) {
  const { run, cycle } = useZell();
  const [question, setQuestion] = useState("");
  const act = useAction();
  const end = useRef<HTMLDivElement>(null);
  const scope = run ? `?run_id=${encodeURIComponent(run.run_id)}` : "";
  const { data, error, loading, retry } = useRequest<{
    interviews: Interview[];
  }>(`${agentPath(agent.id)}/interviews${scope}`);
  const [fresh, setFresh] = useState<Interview[]>([]);
  const all = [...(data?.interviews ?? []), ...fresh].filter(
    (one, i, list) =>
      list.findIndex((o) => o.id === one.id) === i &&
      (run ? one.cycle === cycle : one.run_id == null),
  );
  useEffect(
    () => void end.current?.scrollIntoView({ block: "nearest" }),
    [all.length, act.busy],
  );
  const ask = (text: string) =>
    act.run(async () => {
      const reply = await send<Interview>(
        "POST",
        `${agentPath(agent.id)}/interview`,
        {
          question: text,
          run_id: run?.run_id,
          cycle: run ? cycle : undefined,
        },
      );
      setFresh((list) => [...list, reply]);
      setQuestion("");
    });
  return (
    <div className="interview">
      <div className="flex-1 space-y-5 p-4">
        <p className="meta">
          {run
            ? `${agent.name} answers as they were at the end of ${stepName(run, cycle).toLowerCase()}. Nothing you ask changes the run.`
            : `${agent.name} answers as they are today, before any study.`}
        </p>
        {loading && <Waiting>Finding earlier questions</Waiting>}
        <Problem text={error} retry={retry} />
        {all.map((one) => (
          <div key={one.id} className="space-y-1">
            <p className="font-medium">{one.question}</p>
            <p className="voice">{one.answer}</p>
          </div>
        ))}
        {act.busy && (
          <Waiting>{`${agent.name.split(" ")[0]} is thinking`}</Waiting>
        )}
        {!loading && !all.length && !act.busy && (
          <div className="space-y-2">
            {OPENERS.map((q) => (
              <button
                key={q}
                type="button"
                className="idea"
                onClick={() => ask(q)}
              >
                {q}
              </button>
            ))}
          </div>
        )}
        <div ref={end} />
      </div>
      <form
        className="interview-ask"
        onSubmit={(e) => {
          e.preventDefault();
          if (question.trim()) void ask(question);
        }}
      >
        <Problem text={act.error} />
        <div className="row">
          <input
            className="field"
            aria-label={`Ask ${agent.name}`}
            placeholder={`Ask ${agent.name.split(" ")[0]}`}
            maxLength={1000}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <button
            className="button primary"
            disabled={act.busy || !question.trim()}
          >
            Ask
          </button>
        </div>
        {!!all.length && (
          <p className="meta">
            {count(all.length, "question")} at this point. They remember the
            last six.
          </p>
        )}
      </form>
    </div>
  );
}
