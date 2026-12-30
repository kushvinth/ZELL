/** Opening files: studies saved as .zell and panels of people saved as CSV. */
import { request, send, type Agent } from "./api";
import { count } from "./format";
import type { useZell } from "./store";

type Zell = ReturnType<typeof useZell>;
type Opened = { run_id: string; runs: number; existing: boolean };

export async function openStudy(zell: Zell, load: () => Promise<Opened>) {
  const { run_id, runs, existing } = await load();
  await zell.reload();
  zell.setDrawer(null);
  zell.go({
    view: "timelines",
    run: run_id,
    cycle: undefined,
    agent: undefined,
  });
  zell.notify(
    existing
      ? "This study was already here."
      : `Opened a study with ${count(runs, "run")}.`,
  );
}

/** Tell someone who arrived, with a way back. */
export async function welcome(zell: Zell, agents: Agent[], from = "") {
  await zell.reload();
  zell.notify(`Added ${count(agents.length, "person", "people")}${from}.`, {
    action: {
      label: "Undo",
      run: () =>
        void send("POST", "/api/agents/delete", {
          ids: agents.map((a) => a.id),
        })
          .then(zell.reload)
          .catch((e: Error) => zell.notify(e.message, { bad: true })),
    },
  });
}

export async function openFile(zell: Zell, file: File, writePersonas = false) {
  if (/\.zell$/i.test(file.name))
    return openStudy(zell, () =>
      request("/api/studies", {
        method: "POST",
        headers: { "Content-Type": "application/gzip" },
        body: file,
      }),
    );
  if (!/\.(csv|tsv|txt)$/i.test(file.name))
    throw new Error("ZELL opens .zell studies and CSV files of people.");
  const reply = await send<{
    added: number;
    skipped: number;
    problems: string[];
    agents: Agent[];
  }>("POST", "/api/population/import", {
    csv: await file.text(),
    write_personas: writePersonas,
  });
  await welcome(zell, reply.agents, ` from ${file.name}`);
  if (reply.skipped)
    zell.notify(
      `${count(reply.skipped, "row")} left out. ${reply.problems[0] ?? ""}`,
      { bad: true },
    );
}
