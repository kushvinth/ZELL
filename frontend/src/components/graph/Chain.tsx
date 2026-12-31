import { useState } from "react";
import type { Run, Spread } from "@/lib/api";
import { brief, count, stepName } from "@/lib/format";
import { useZell } from "@/lib/store";
import { Portrait } from "../Portrait";

/** The longest chain of retellings of each event, and what became of the story on the way. */
export function Chain({
  spread,
  run,
  selected,
  onTrail,
}: {
  spread: Spread;
  run: Run;
  selected?: string[];
  onTrail?: (ids: string[]) => void;
}) {
  const { go, route } = useZell();
  const [at, setAt] = useState(0);
  const event = spread.events[at] ?? spread.events[0];
  if (!event)
    return (
      <p className="meta">
        Nothing was announced in this run, so there is no news to follow.
      </p>
    );
  const { told, contact, news } = event.curve.reduce(
    (sum, c) => ({
      told: sum.told + c.told,
      contact: sum.contact + c.contact,
      news: sum.news + c.news,
    }),
    { told: 0, contact: 0, news: 0 },
  );
  const lit = !!selected?.length;
  return (
    <div className="space-y-3">
      {spread.events.length > 1 && (
        <select
          className="field"
          aria-label="Event to follow"
          value={at}
          onChange={(e) => {
            setAt(Number(e.target.value));
            onTrail?.([]);
          }}
        >
          {spread.events.map((e, i) => (
            <option key={e.index} value={i}>
              {stepName(run, e.cycle)}: {brief(e.event)}
            </option>
          ))}
        </select>
      )}
      <p>
        {event.reached} of {count(event.of, "person", "people")} heard about it:{" "}
        {told} were told, {contact} heard from someone they know and {news} from
        the news.
      </p>
      {event.chain.length > 1 ? (
        <>
          <div className="between">
            <h3>Longest chain</h3>
            {onTrail && (
              <button
                type="button"
                className="link"
                onClick={() =>
                  onTrail(lit ? [] : event.chain.map((c) => c.agent_id))
                }
              >
                {lit ? "Show everyone" : "Light it up"}
              </button>
            )}
          </div>
          <ol className="chain">
            <li>
              <p className="meta">What was announced</p>
              <p>{event.event}</p>
            </li>
            {event.chain.map((link) => (
              <li key={link.agent_id}>
                <button
                  type="button"
                  className="row"
                  aria-pressed={route.agent === link.agent_id}
                  onClick={() => go({ agent: link.agent_id })}
                >
                  <Portrait
                    id={link.agent_id}
                    size={28}
                    selected={route.agent === link.agent_id}
                  />
                  <span className="text-left">
                    {link.name}
                    <span className="meta block">
                      {link.via === "contact"
                        ? "was told by the person above"
                        : link.via === "news"
                          ? "read it in the news"
                          : "heard it first-hand"}
                      {link.cycle
                        ? `, ${stepName(run, link.cycle).toLowerCase()}`
                        : ""}
                    </span>
                  </span>
                </button>
                {link.words && <p className="voice">“{link.words}”</p>}
              </li>
            ))}
          </ol>
        </>
      ) : (
        <p className="meta">
          Nobody heard it second-hand. Announce it to only some people to watch
          word spread.
        </p>
      )}
    </div>
  );
}
