/** What the model is working on. It lives in a popover, so progress never moves the page. */
import { useState } from "react";
import { Popover } from "radix-ui";
import { runPath, send } from "@/lib/api";
import { capital, count, duration, stepName, title } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { useLive, useZell } from "@/lib/store";
import { Portrait } from "./Portrait";
import { Problem } from "./ui";

export function useJobs() {
  const { status, personas, stats } = useLive();
  const { runs } = useZell();
  const writing = !!personas && personas.pending + personas.in_progress > 0;
  const download =
    stats?.llm.download?.status === "downloading" ? stats.llm.download : null;
  const failed = !writing ? (personas?.failed ?? 0) : 0;
  const run = runs.find((r) => r.run_id === status?.run_id);
  const share = status?.total_agents
    ? (status.completed_agents + (status.missing ?? 0)) / status.total_agents
    : 0;
  const busy =
    !!status?.is_running || !!status?.queue.length || writing || !!download;
  return {
    status,
    personas,
    stats,
    writing,
    download,
    failed,
    run,
    share,
    busy,
  };
}

export function Jobs() {
  const { runs, go } = useZell();
  const { poke } = useLive();
  const { status, personas, writing, download, failed, run, share, busy } =
    useJobs();
  const act = useAction();
  const [seen, setSeen] = useState(0);
  const unread = failed > seen;
  if (!busy && !unread) return null;
  const now = run ?? null;
  const text = status?.is_running
    ? status.phase === "people"
      ? `${status.completed_agents} of ${status.total_agents} personas`
      : `${stepName(now, status.current_cycle)} of ${status.total_cycles}`
    : writing
      ? `${personas!.completed} of ${personas!.total} personas`
      : download
        ? `Downloading ${Math.round(download.percent)}%`
        : unread
          ? `${count(failed, "persona")} failed`
          : "Starting";
  const progress = status?.is_running
    ? share
    : writing
      ? (personas!.completed + personas!.failed) / personas!.total
      : download
        ? download.percent / 100
        : null;
  return (
    <Popover.Root>
      <Popover.Trigger
        className="tool jobs"
        type="button"
        aria-label={`In progress: ${text}`}
      >
        <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true">
          <circle
            cx="10"
            cy="10"
            r="8"
            fill="none"
            stroke="hsl(var(--input) / 0.4)"
            strokeWidth="3"
          />
          {progress != null && (
            <circle
              cx="10"
              cy="10"
              r="8"
              fill="none"
              stroke="hsl(var(--primary))"
              strokeWidth="3"
              strokeDasharray={`${progress * 50.3} 50.3`}
              transform="rotate(-90 10 10)"
            />
          )}
        </svg>
        <span className="jobs-text">{text}</span>
      </Popover.Trigger>
      <Popover.Content
        className="floating jobs-panel"
        align="end"
        sideOffset={8}
        collisionPadding={12}
      >
        {status?.is_running && (
          <section>
            <div className="between">
              <h3 className="truncate">
                {status.label || status.current_event}
              </h3>
              <button
                type="button"
                className="button small"
                disabled={status.stopping || act.busy}
                onClick={() =>
                  act
                    .run(() => send("POST", `${runPath(status.run_id!)}/stop`))
                    .then(poke)
                }
              >
                {status.stopping ? "Stopping" : "Stop"}
              </button>
            </div>
            <progress
              className="mt-3"
              value={share}
              aria-label="Answers in this cycle"
            />
            <p className="meta mt-2">
              {status.stopping
                ? "Finishing the answers under way. Completed cycles are kept."
                : [
                    status.phase === "people"
                      ? "Getting to know the new group"
                      : `${stepName(now, status.current_cycle)} of ${status.total_cycles}`,
                    status.phase === "news"
                      ? "writing the news"
                      : `${status.completed_agents} of ${count(status.total_agents, status.phase === "people" ? "persona" : "answer")}`,
                    status.missing ? `${status.missing} unusable` : "",
                    status.eta_seconds != null
                      ? `${duration(status.eta_seconds)} left`
                      : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
            </p>
            {!!status.latest?.length && (
              <ul className="mt-3 space-y-3">
                {status.latest.slice(0, 3).map((l) => (
                  <li key={l.agent_id} className="flex gap-3">
                    <Portrait id={l.agent_id} size={28} />
                    <div className="min-w-0">
                      <p className="voice line-clamp-2">{l.text}</p>
                      <p className="meta">
                        {l.name} · {capital(l.emotion)}
                        {l.leaving ? " · leaving" : ""}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {run && (
              <Popover.Close
                className="link mt-3"
                onClick={() => go({ run: run.run_id, view: "map" })}
              >
                Follow on the map
              </Popover.Close>
            )}
          </section>
        )}
        {!!status?.queue.length && (
          <section>
            <h3>Up next</h3>
            <ol className="mt-2 space-y-1">
              {status.queue.map((id) => {
                const next = runs.find((r) => r.run_id === id);
                return (
                  <li key={id} className="between">
                    <span className="truncate">
                      {next ? title(next) : "A new run"}
                    </span>
                    <button
                      type="button"
                      className="link meta"
                      onClick={() =>
                        act
                          .run(() => send("POST", `${runPath(id)}/stop`))
                          .then(poke)
                      }
                    >
                      Remove
                    </button>
                  </li>
                );
              })}
            </ol>
          </section>
        )}
        {writing && (
          <section>
            <div className="between">
              <h3>Writing personas</h3>
              <button
                type="button"
                className="button small"
                onClick={() =>
                  act.run(() => send("POST", "/api/personas/cancel")).then(poke)
                }
              >
                Stop
              </button>
            </div>
            <progress
              className="mt-3"
              value={personas!.completed + personas!.failed}
              max={personas!.total}
              aria-label="Personas written"
            />
            <p className="meta mt-2">
              {[
                `${personas!.completed} of ${personas!.total}`,
                personas!.current_agents.length
                  ? `now ${personas!.current_agents.slice(0, 2).join(" and ")}`
                  : "",
                personas!.estimated_time_remaining != null
                  ? `${duration(personas!.estimated_time_remaining)} left`
                  : "",
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <p className="meta">You can start a study before this finishes.</p>
          </section>
        )}
        {unread && (
          <section>
            <h3>{count(failed, "persona")} couldn’t be written</h3>
            <p className="meta mt-1">{personas?.recently_failed[0]?.error}</p>
            <div className="row mt-3">
              <button
                type="button"
                className="button small"
                onClick={() =>
                  act.run(() => send("POST", "/api/personas/write")).then(poke)
                }
              >
                Try again
              </button>
              <Popover.Close className="tool" onClick={() => setSeen(failed)}>
                Dismiss
              </Popover.Close>
            </div>
          </section>
        )}
        {download && (
          <section>
            <h3 className="truncate">Downloading {download.model}</h3>
            <progress
              className="mt-3"
              value={download.percent}
              max={100}
              aria-label="Download"
            />
            <p className="meta mt-2">
              {Math.round(download.percent)}%. ZELL is ready when it finishes.
            </p>
          </section>
        )}
        <Problem text={act.error} />
      </Popover.Content>
    </Popover.Root>
  );
}
