import { ArrowLeft } from "lucide-react";
import {
  asAgent,
  runPath,
  type Frames,
  type Run,
  type Step,
  type Worlds as Data,
} from "@/lib/api";
import { place, stepName, stepWord } from "@/lib/format";
import { useRequest } from "@/lib/hooks";
import { useZell, versionOf } from "@/lib/store";
import { StepCard } from "../agents/AgentPanel";
import { Portrait } from "../Portrait";
import { Problem, Waiting } from "../ui";

const Side = ({
  step,
  name,
  color,
  run,
}: {
  step: Step | null;
  name: string;
  color: string;
  run: Run;
}) => (
  <article className="world" style={{ borderTopColor: color }}>
    <h4>{name}</h4>
    {step ? (
      <StepCard step={step} />
    ) : (
      <p className="meta">No answer this {stepWord(run)}.</p>
    )}
  </article>
);

/** One person in both timelines: the past they share, then what each world made of them. */
export function Worlds({ run, agentId }: { run: Run; agentId: string }) {
  const { go } = useZell();
  const { data, error, loading, retry } = useRequest<Data>(
    `${runPath(run.run_id)}/worlds/${encodeURIComponent(agentId)}`,
    versionOf(run),
  );
  const { data: frames } = useRequest<Frames>(
    `${runPath(run.run_id)}/frames`,
    versionOf(run),
  );
  const found = frames?.agents.find((a) => a.agent_id === agentId);
  const person = found && asAgent(found);
  const shared = data?.cycles.filter((c) => c.shared) ?? [];
  const parted = data?.cycles.filter((c) => !c.shared) ?? [];
  return (
    <div className="comparison">
      <button
        type="button"
        className="tool -ml-2 justify-self-start"
        onClick={() => go({ tab: undefined, agent: undefined })}
      >
        <ArrowLeft />
        Back to the comparison
      </button>
      <header className="row gap-4">
        <Portrait id={agentId} size={72} selected />
        <div>
          <h1>{person ? `${person.name} in two worlds` : "Two worlds"}</h1>
          {person && (
            <p className="text-muted-foreground">
              {[person.age, person.role, place(person)]
                .filter(Boolean)
                .join(", ")}
            </p>
          )}
        </div>
      </header>
      {loading && <Waiting>Finding both of them</Waiting>}
      <Problem text={error} retry={retry} />
      {!!shared.length && (
        <details>
          <summary>
            <h2 className="inline">What they share</h2>
            <span className="meta">
              {" "}
              {stepName(run, shared[0].cycle)}
              {shared.length > 1
                ? ` to ${stepName(run, shared[shared.length - 1].cycle).toLowerCase()}`
                : ""}
            </span>
          </summary>
          <ol className="story">
            {shared.map((c) => {
              const step = c.control ?? c.changed;
              return (
                <li key={c.cycle}>
                  <span className="story-when">{stepName(run, c.cycle)}</span>
                  {step ? (
                    <StepCard step={step} />
                  ) : (
                    <p className="meta">No answer.</p>
                  )}
                </li>
              );
            })}
          </ol>
        </details>
      )}
      {parted.map((c) => (
        <section key={c.cycle}>
          <h2 className="mb-3">{stepName(run, c.cycle)}</h2>
          <div className="worlds">
            <Side
              step={c.changed}
              name="With the change"
              color="var(--changed)"
              run={run}
            />
            <Side
              step={c.control}
              name="Without it"
              color="var(--unchanged)"
              run={run}
            />
          </div>
        </section>
      ))}
    </div>
  );
}
