import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { runPath, type AnswerPage, type Run } from "@/lib/api";
import { capital, count, stepName } from "@/lib/format";
import { useDebounced, useRequest, useStored } from "@/lib/hooks";
import { useZell, versionOf } from "@/lib/store";
import { Reply } from "../agents/AgentPanel";
import { Portrait } from "../Portrait";
import { Choices, Problem, Waiting } from "../ui";

type Only = "all" | "leaving" | "lost_trust";

/** Every answer of a run, searchable, for one cycle or all of them. */
export function Answers({ run }: { run: Run }) {
  const { cycle, go, route } = useZell();
  const [query, setQuery] = useState("");
  const [only, setOnly] = useState<Only>("all");
  const [every, setEvery] = useState(false);
  const [layout, setLayout] = useStored<"cards" | "table">(
    "zell-answers",
    "cards",
  );
  const [page, setPage] = useState(1);
  const q = useDebounced(query.trim());
  const params = new URLSearchParams({ page: String(page), per_page: "24", q });
  if (!every) params.set("cycle", String(cycle));
  if (only !== "all") params.set(only, "true");
  const { data, error, loading, stale, retry } = useRequest<AnswerPage>(
    `${runPath(run.run_id)}/responses?${params}`,
    versionOf(run),
  );
  useEffect(() => setPage(1), [q, only, every, cycle]);

  return (
    <section>
      <div className="figure-head">
        <div>
          <h2>Answers</h2>
          <p className="meta">
            {data
              ? `${count(data.total, "answer")} ${every ? "across all cycles" : `in ${stepName(run, cycle).toLowerCase()}`}`
              : " "}
          </p>
        </div>
        <Choices
          label="Layout"
          value={layout}
          onChange={setLayout}
          options={[
            ["cards", "Cards"],
            ["table", "Table"],
          ]}
        />
      </div>
      <div className="filters">
        <label className="search">
          <Search aria-hidden="true" />
          <input
            className="field"
            type="search"
            aria-label="Search the answers"
            placeholder="Search what people said"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <Choices
          label="Show"
          value={only}
          onChange={setOnly}
          options={[
            ["all", "Everyone"],
            ["leaving", "Leaving"],
            ["lost_trust", "Lost trust"],
          ]}
        />
        <Choices
          label="Cycles"
          value={every ? "every" : "this"}
          onChange={(v) => setEvery(v === "every")}
          options={[
            ["this", stepName(run, cycle)],
            ["every", "All"],
          ]}
        />
      </div>
      <Problem text={error} retry={retry} />
      {loading && <Waiting>Loading answers</Waiting>}
      {data?.corrected && (
        <p className="meta mb-3">Showing answers for “{data.corrected}”.</p>
      )}
      {data && !data.responses.length && !error && (
        <p className="text-muted-foreground py-6">
          {q
            ? `No answer matches “${q}”.`
            : only === "leaving"
              ? "Nobody is leaving here."
              : only === "lost_trust"
                ? "Nobody lost trust here."
                : "No answers here."}
        </p>
      )}
      {!!data?.responses.length &&
        (layout === "cards" ? (
          <ul className="answers" aria-busy={stale}>
            {data.responses.map((a) => (
              <li key={a.id}>
                <button
                  type="button"
                  className="row w-full text-left"
                  aria-pressed={route.agent === a.agent_id}
                  onClick={() => go({ agent: a.agent_id, cycle: a.cycle })}
                >
                  <Portrait
                    id={a.agent_id}
                    size={36}
                    selected={route.agent === a.agent_id}
                  />
                  <span className="min-w-0">
                    <span className="block truncate font-medium">
                      {a.agent_name}
                    </span>
                    <span className="meta block truncate">
                      {every ? `${stepName(run, a.cycle)} · ` : ""}
                      {[a.agent_role, a.agent_region]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </span>
                </button>
                <Reply answer={a} />
              </li>
            ))}
          </ul>
        ) : (
          <div className="table-wrap" aria-busy={stale}>
            <table className="data words">
              <thead>
                <tr>
                  <th>Person</th>
                  {every && <th>When</th>}
                  <th>Feeling</th>
                  <th>What they did</th>
                  <th>Leaving</th>
                  <th>Trust</th>
                </tr>
              </thead>
              <tbody>
                {data.responses.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <button
                        type="button"
                        className="link"
                        onClick={() =>
                          go({ agent: a.agent_id, cycle: a.cycle })
                        }
                      >
                        {a.agent_name}
                      </button>
                    </td>
                    {every && <td>{stepName(run, a.cycle)}</td>}
                    <td>{a.emotion ? capital(a.emotion) : "–"}</td>
                    <td className="wide">{a.action}</td>
                    <td>
                      {a.is_migrating
                        ? (a.migration_destination ?? "Yes")
                        : "No"}
                    </td>
                    <td>
                      {a.is_less_trusting
                        ? "Lost"
                        : a.trust_change === "increase"
                          ? "Gained"
                          : "–"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      {data && data.pages > 1 && (
        <nav className="between mt-4" aria-label="Pages of answers">
          <button
            type="button"
            className="button small"
            disabled={page <= 1}
            onClick={() => setPage(page - 1)}
          >
            Previous
          </button>
          <span className="meta">
            Page {data.page} of {data.pages}
          </span>
          <button
            type="button"
            className="button small"
            disabled={page >= data.pages}
            onClick={() => setPage(page + 1)}
          >
            Next
          </button>
        </nav>
      )}
    </section>
  );
}
