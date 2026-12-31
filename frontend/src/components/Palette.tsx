import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  CornerDownLeft,
  Dices,
  GitBranch,
  Keyboard,
  Moon,
  Play,
  Plus,
  Search,
  Settings2,
  Sun,
  Users,
} from "lucide-react";
import { request } from "@/lib/api";
import { count, place, stepName, stepWord, title } from "@/lib/format";
import { useDebounced, useRequest } from "@/lib/hooks";
import { VIEWS, useZell } from "@/lib/store";
import { Dialog } from "./Dialog";
import { Portrait } from "./Portrait";
import { ICONS } from "./ui";

interface Item {
  id: string;
  group: string;
  label: ReactNode;
  note?: ReactNode;
  mark?: ReactNode;
  keys?: string;
  run: () => void;
}
type Found = {
  corrected: string | null;
  results: {
    id: number;
    run_id: string;
    run: string;
    agent_id: string;
    agent_name: string;
    cycle: number;
    snippet: string;
  }[];
};

/** Everything, from the keyboard: views, runs, people, and anything anyone ever said. */
export function Palette({ onClose }: { onClose: () => void }) {
  const zell = useZell();
  const {
    agents,
    runs,
    run,
    cycle,
    go,
    open,
    setDrawer,
    theme,
    setTheme,
    favourites,
    notify,
  } = zell;
  const [query, setQuery] = useState("");
  const [at, setAt] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const q = query.trim().toLowerCase();
  const late = useDebounced(q, 250);
  const answers = useRequest<Found>(
    late.length > 2 ? `/api/search?q=${encodeURIComponent(late)}` : null,
    runs.length,
  );

  const items = useMemo(() => {
    const match = (text: string) =>
      q.split(/\s+/).every((w) => text.toLowerCase().includes(w));
    const act = (
      id: string,
      label: string,
      mark: ReactNode,
      action: () => void,
      more: Partial<Item> & { words?: string } = {},
    ) =>
      match(`${label} ${more.words ?? ""}`)
        ? [
            {
              id,
              group: "Do",
              label,
              mark,
              run: action,
              note: more.note,
              keys: more.keys,
            },
          ]
        : [];
    const actions: Item[] = [
      ...act("new", "New study", <Plus />, () => setDrawer("study"), {
        keys: "N",
        words: "run start simulate add people",
      }),
      ...(run?.can_branch
        ? act(
            "branch",
            `Branch from ${stepName(run, cycle).toLowerCase()}`,
            <GitBranch />,
            () => open({ fork: run.run_id, cycle }),
            { keys: "B", words: "fork timeline what if" },
          )
        : []),
      ...(run?.can_branch && run.arm !== "unchanged"
        ? act(
            "repeat",
            "Repeat with other people",
            <Users />,
            () => open({ repeat: run.run_id }),
            { words: "replicate again robust more" },
          )
        : []),
      ...VIEWS.flatMap((v, i) => {
        const Icon = ICONS[v];
        return act(
          `view-${v}`,
          `Go to the ${v}`,
          <Icon />,
          () => go({ view: v }),
          { keys: String(i + 1), words: "open show" },
        );
      }),
      ...(run || agents.length
        ? act(
            "random",
            "Meet someone at random",
            <Dices />,
            () =>
              void meet().catch((e: Error) => notify(e.message, { bad: true })),
            { words: "surprise person agent" },
          )
        : []),
      ...act(
        "theme",
        theme === "light" ? "Use the dark theme" : "Use the light theme",
        theme === "light" ? <Moon /> : <Sun />,
        () => setTheme(theme === "light" ? "dark" : "light"),
        { words: "colour color look" },
      ),
      ...act("settings", "Settings", <Settings2 />, () => open("settings"), {
        words: "model temperature download",
      }),
      ...act("keys", "Keyboard shortcuts", <Keyboard />, () => open("keys"), {
        keys: "?",
        words: "help",
      }),
      // Not listed until someone goes looking.
      ...(q.length > 3 && "blueprint".startsWith(q)
        ? act("blueprint", "Blueprint", <Moon />, () => setTheme("blueprint"))
        : []),
    ];
    async function meet() {
      const pool = run
        ? (
            await request<{ agents: { agent_id: string }[] }>(
              `/api/runs/${run.run_id}/frames`,
            )
          ).agents.map((a) => a.agent_id)
        : agents.map((a) => a.id);
      if (pool.length)
        go({ agent: pool[Math.floor(Math.random() * pool.length)] });
    }
    const past: Item[] = runs
      .filter(
        (r) => r.arm !== "unchanged" && match(`${title(r)} ${r.event_name}`),
      )
      .slice(0, q ? 6 : 3)
      .map((r) => ({
        id: r.run_id,
        group: "Runs",
        label: title(r),
        note: `${count(r.last_cycle, stepWord(r))} · ${count(r.agent_count, "person", "people")}`,
        mark: r.parent_run_id ? <GitBranch /> : <Play />,
        run: () => go({ run: r.run_id, cycle: undefined }),
      }));
    const people: Item[] = agents
      .filter((a) =>
        q
          ? match(`${a.name} ${a.role} ${place(a)}`)
          : favourites.includes(a.id),
      )
      .slice(0, 6)
      .map((a) => ({
        id: a.id,
        group: q ? "People" : "Starred",
        label: a.name,
        note: [a.role, place(a)].filter(Boolean).join(" · "),
        mark: <Portrait id={a.id} size={28} />,
        run: () => go({ agent: a.id }),
      }));
    // Reruns often hold the very same words, and once is enough.
    const said: Item[] = [
      ...new Map(
        (late === q ? (answers.data?.results ?? []) : []).map((r) => [
          r.agent_id + r.snippet,
          r,
        ]),
      ).values(),
    ]
      .slice(0, 8)
      .map((r) => ({ ...r, from: runs.find((x) => x.run_id === r.run_id) }))
      .map((r) => ({
        id: `said-${r.id}`,
        group: answers.data?.corrected
          ? `Said about “${answers.data.corrected}”`
          : "Said",
        label: <span className="voice line-clamp-2">{r.snippet}</span>,
        note: `${r.agent_name} · ${r.from ? title(r.from) : r.run} · ${stepName(r.from, r.cycle).toLowerCase()}`,
        mark: <Portrait id={r.agent_id} size={28} />,
        run: () => go({ run: r.run_id, cycle: r.cycle, agent: r.agent_id }),
      }));
    return q
      ? [...past, ...people, ...actions, ...said]
      : [...actions, ...past, ...people];
  }, [
    q,
    late,
    answers.data,
    agents,
    runs,
    run,
    cycle,
    theme,
    favourites,
    go,
    open,
    setDrawer,
    setTheme,
    notify,
  ]);

  const chosen = Math.min(at, items.length - 1);
  useEffect(() => setAt(0), [q]);
  useEffect(() => {
    list.current
      ?.querySelector("[aria-selected=true]")
      ?.scrollIntoView({ block: "nearest" });
  }, [chosen]);
  const pick = (item?: Item) => {
    if (!item) return;
    onClose();
    item.run();
  };
  return (
    <Dialog title="Search and commands" bare onClose={onClose}>
      <label className="search palette-search">
        <Search aria-hidden="true" />
        <input
          autoFocus
          role="combobox"
          aria-expanded="true"
          aria-controls="palette-list"
          aria-activedescendant={items[chosen] && `palette-${items[chosen].id}`}
          aria-label="Search runs, people and answers"
          placeholder="Search runs, people and what they said"
          autoComplete="off"
          spellCheck={false}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") setAt((chosen + 1) % items.length);
            else if (e.key === "ArrowUp")
              setAt((chosen - 1 + items.length) % items.length);
            else if (e.key === "Enter") pick(items[chosen]);
            else return;
            e.preventDefault();
          }}
        />
        <kbd>Esc</kbd>
      </label>
      <div
        id="palette-list"
        className="palette-list"
        role="listbox"
        aria-label="Results"
        ref={list}
      >
        {items.map((item, i) => (
          <div key={item.id}>
            {item.group !== items[i - 1]?.group && (
              <p className="palette-group" role="presentation">
                {item.group}
              </p>
            )}
            <div
              id={`palette-${item.id}`}
              role="option"
              aria-selected={i === chosen}
              className="palette-item"
              onPointerMove={() => i !== chosen && setAt(i)}
              onClick={() => pick(item)}
            >
              <span className="palette-mark">{item.mark}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate">{item.label}</span>
                {item.note && (
                  <span className="meta block truncate">{item.note}</span>
                )}
              </span>
              {i === chosen ? (
                <CornerDownLeft className="text-muted-foreground" />
              ) : (
                item.keys && <kbd>{item.keys}</kbd>
              )}
            </div>
          </div>
        ))}
        {!items.length && (
          <p className="palette-none">
            {answers.loading || late !== q
              ? "Looking through every answer"
              : `Nothing matches “${query}”`}
          </p>
        )}
      </div>
    </Dialog>
  );
}
