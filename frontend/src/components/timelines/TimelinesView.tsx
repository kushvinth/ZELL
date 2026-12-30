import { GitBranch, Map as MapIcon, NotebookText } from "lucide-react";
import { stepName, title } from "@/lib/format";
import { useZell } from "@/lib/store";
import { RunPicker } from "../RunBar";
import { Empty } from "../ui";
import { Comparison, NothingToCompare } from "./Comparison";
import { SideBySide } from "./SideBySide";
import { Tree } from "./Tree";
import { Worlds } from "./Worlds";

export default function TimelinesView() {
  const { run, runs, route, cycle, go, open, setDrawer, agents } = useZell();
  if (!run)
    return (
      <div className="view">
        <div className="runbar">
          <RunPicker />
        </div>
        {(!!runs.length || !!agents.length) && (
          <Empty
            title={runs.length ? "Choose a run" : "No timelines yet"}
            action={
              <button
                type="button"
                className="button primary"
                onClick={() => setDrawer("study")}
              >
                New study
              </button>
            }
          >
            {runs.length
              ? "Pick one above to see how it branched."
              : "Every study starts as one line. Branch it at any point to see what a single change does."}
          </Empty>
        )}
      </div>
    );

  // An original shows its options side by side, or its only branch. A rerun shows the
  // branch it was made for.
  const changed = runs.filter((r) => r.arm === "changed");
  const every = route.tab === "options" || !run.arm || run.arm === "original";
  const branch = every
    ? changed.find((r) => r.parent_run_id === run.run_id)
    : run.arm === "changed"
      ? run
      : (changed.find((r) => r.study_id === run.study_id) ??
        changed.find(
          (r) =>
            r.parent_run_id === run.parent_run_id &&
            r.fork_cycle === run.fork_cycle,
        ));
  const parent = runs.find((r) => r.run_id === branch?.parent_run_id);
  const tried = [
    ...new Map(
      changed
        .filter((r) => r.parent_run_id === parent?.run_id)
        .map((r) => [r.study_id ?? r.run_id, r]),
    ).values(),
  ].reverse();
  const together = every && tried.length > 1;

  return (
    <div className="view">
      <div className="runbar">
        <RunPicker />
        <div className="runbar-tools">
          {!!cycle && (
            <>
              <button
                type="button"
                className="tool"
                title={`See ${stepName(run, cycle).toLowerCase()} on the map`}
                onClick={() => go({ view: "map" })}
              >
                <MapIcon />
                <span className="wide-only">On the map</span>
              </button>
              <button
                type="button"
                className="tool"
                title={`Read the answers of ${stepName(run, cycle).toLowerCase()}`}
                onClick={() => go({ view: "dashboard" })}
              >
                <NotebookText />
                <span className="wide-only">Answers</span>
              </button>
            </>
          )}
          {run.can_branch && (
            <button
              type="button"
              className="button small"
              onClick={() => open({ fork: run.run_id, cycle })}
            >
              <GitBranch />
              <span>
                Branch
                <span className="wide-only">
                  {" "}
                  from {stepName(run, cycle).toLowerCase()}
                </span>
              </span>
            </button>
          )}
        </div>
      </div>
      <div className="scroll">
        <Tree />
        <div className="page">
          {route.tab === "worlds" && route.agent && branch ? (
            <Worlds run={branch} agentId={route.agent} />
          ) : branch ? (
            <>
              {parent && tried.length > 1 && (
                <div
                  className="chips options-list mx-auto mb-6 mt-0 max-w-[880px]"
                  role="group"
                  aria-label="What to compare"
                >
                  <button
                    type="button"
                    className="chip"
                    aria-pressed={together}
                    onClick={() => go({ run: parent.run_id, tab: "options" })}
                  >
                    All {tried.length} options
                  </button>
                  {tried.map((r) => (
                    <button
                      key={r.run_id}
                      type="button"
                      className="chip"
                      aria-pressed={
                        !together &&
                        (r === branch || r.study_id === branch.study_id)
                      }
                      onClick={() => go({ run: r.run_id, tab: undefined })}
                    >
                      <span className="truncate">{title(r)}</span>
                    </button>
                  ))}
                </div>
              )}
              {together ? (
                <SideBySide key={run.run_id} run={run} tried={tried} />
              ) : (
                <Comparison key={branch.run_id} run={branch} />
              )}
            </>
          ) : (
            <NothingToCompare run={run} />
          )}
        </div>
      </div>
    </div>
  );
}
