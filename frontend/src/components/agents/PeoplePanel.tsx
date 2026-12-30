import { useMemo, useState } from "react";
import { Download, PenLine, Search } from "lucide-react";
import { save, send, type Agent } from "@/lib/api";
import { count, place, stepName } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { describe, differs, useScene } from "@/lib/scene";
import { useLive, useZell } from "@/lib/store";
import { Empty, PersonRow, Problem, Waiting } from "../ui";

type Filter = "differ" | "changed" | "leaving" | "trust" | "starred";

const csv = (value: unknown) => `"${String(value ?? "").replace(/"/g, '""')}"`;
function exportPeople(people: Agent[]) {
  const columns = [
    "name",
    "age",
    "role",
    "country",
    "region",
    "ethnicity",
    "lat",
    "lon",
  ] as const;
  const rows = people.map((p) => columns.map((c) => csv(p[c])).join(","));
  save("zell-people.csv", [columns.join(","), ...rows].join("\n"), "text/csv");
}

export function PeoplePanel() {
  const { route, go, favourites, setDrawer } = useZell();
  const { personas, poke } = useLive();
  const { run, cycle, people, now, before, without, error, loading, retry } =
    useScene();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>();
  const [limit, setLimit] = useState(60);
  const act = useAction();

  const groups = useMemo(() => {
    const has = (test: (p: Agent) => boolean) => people.filter(test);
    return {
      differ: has((p) => differs(now.get(p.id), without.get(p.id))),
      changed: has((p) => differs(now.get(p.id), before.get(p.id))),
      leaving: has((p) => !!now.get(p.id)?.leaving),
      trust: has((p) => (now.get(p.id)?.trust ?? 0) < 0),
      starred: has((p) => favourites.includes(p.id)),
    };
  }, [people, now, before, without, favourites]);
  const active = filter && groups[filter].length ? filter : undefined;
  const shown = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return (active ? groups[active] : people).filter((p) => {
      const text =
        `${p.name} ${p.role} ${place(p)} ${run ? describe(now.get(p.id)) : ""}`.toLowerCase();
      return words.every((w) => text.includes(w));
    });
  }, [people, groups, active, query, run, now]);
  const unwritten = run
    ? 0
    : people.filter(
        (p) => p.persona_status === "none" || p.persona_status === "failed",
      ).length;
  const writing = !!personas && personas.pending + personas.in_progress > 0;

  if (loading) return <Waiting>Loading people</Waiting>;
  if (error && !people.length)
    return (
      <div className="p-4">
        <Problem text={error} retry={retry} />
      </div>
    );
  if (!people.length)
    return (
      <Empty
        title={run ? "Nobody has answered yet" : "Nobody here yet"}
        action={
          run ? undefined : (
            <button
              type="button"
              className="button"
              onClick={() => setDrawer("study")}
            >
              Add people
            </button>
          )
        }
      >
        {run
          ? "People appear once the first cycle has finished."
          : "Sample a population, describe one, or import your own."}
      </Empty>
    );

  const options = (
    [
      ["differ", "Decided differently"],
      ["changed", "Changed"],
      ["leaving", "Leaving"],
      ["trust", "Lost trust"],
      ["starred", "Starred"],
    ] as const
  ).filter(
    ([id]) => groups[id].length || (run && id !== "starred" && id !== "differ"),
  );
  return (
    <>
      <div className="rail-tools">
        <label className="search">
          <Search aria-hidden="true" />
          <input
            className="field"
            type="search"
            aria-label="Find a person"
            placeholder="Name, role, place or feeling"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        {!!options.length && (
          <div
            className="row flex-wrap gap-1.5"
            role="group"
            aria-label="Show only"
          >
            {options.map(([id, label]) => (
              <button
                key={id}
                type="button"
                className="chip"
                aria-pressed={id === active}
                disabled={!groups[id].length}
                onClick={() => setFilter(id === active ? undefined : id)}
              >
                {label}
                <span className="text-muted-foreground tabular-nums">
                  {groups[id].length}
                </span>
              </button>
            ))}
          </div>
        )}
        {!run && !!unwritten && !writing && (
          <button
            type="button"
            className="button small w-full"
            disabled={act.busy}
            onClick={() =>
              act.run(() => send("POST", "/api/personas/write")).then(poke)
            }
          >
            <PenLine />
            Write {count(unwritten, "missing persona")}
          </button>
        )}
        <Problem text={act.error} />
      </div>
      <div className="rail-body">
        {run && !!cycle && (
          <p className="meta px-4 pt-3">{stepName(run, cycle)}</p>
        )}
        <div className="py-1">
          {shown.slice(0, limit).map((p) => (
            <PersonRow
              key={p.id}
              person={p}
              selected={p.id === route.agent}
              note={
                run && cycle ? (
                  <>
                    {describe(now.get(p.id))}
                    {active === "differ" && (
                      <span className="block truncate">
                        Without the change: {describe(without.get(p.id))}
                      </span>
                    )}
                  </>
                ) : undefined
              }
              onClick={() => go({ agent: p.id })}
            />
          ))}
        </div>
        {shown.length > limit && (
          <button
            type="button"
            className="button mx-4 mb-4"
            onClick={() => setLimit(limit + 100)}
          >
            Show {Math.min(100, shown.length - limit)} more
          </button>
        )}
        {!shown.length && <p className="meta p-4">Nobody matches “{query}”.</p>}
      </div>
      <div className="rail-foot row">
        <span className="meta flex-1">
          {shown.length === people.length
            ? count(people.length, "person", "people")
            : `${shown.length} of ${people.length}`}
        </span>
        <button
          type="button"
          className="tool"
          title="Save these people as CSV"
          onClick={() => exportPeople(shown)}
        >
          <Download />
          CSV
        </button>
      </div>
    </>
  );
}
