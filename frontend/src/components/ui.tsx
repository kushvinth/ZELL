/** Small controls shared by every view. */
import { Component, useId, useMemo, useState, type ReactNode } from "react";
import {
  ChartNoAxesCombined,
  Check,
  GitBranch,
  Map,
  NotebookPen,
  Star,
  Waypoints,
  X,
} from "lucide-react";
import { Popover } from "radix-ui";
import type { Agent, Conditions, Run } from "@/lib/api";
import { STATES, place } from "@/lib/format";
import { useZell, type View } from "@/lib/store";
import { Portrait } from "./Portrait";

export const ICONS: Record<View, typeof Map> = {
  map: Map,
  graph: Waypoints,
  timelines: GitBranch,
  workbench: NotebookPen,
  dashboard: ChartNoAxesCombined,
};

export function Problem({ text, retry }: { text: string; retry?: () => void }) {
  if (!text) return null;
  return (
    <p role="alert" className="problem">
      <span>{text}</span>
      {retry && (
        <button type="button" className="link" onClick={retry}>
          Try again
        </button>
      )}
    </p>
  );
}

/** A problem in one part leaves the rest working. */
export class Guard extends Component<
  { children: ReactNode; instead?: ReactNode },
  { error?: Error }
> {
  state: { error?: Error } = {};
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      this.props.instead ?? (
        <div className="empty">
          <h2>This view stopped working</h2>
          <p className="empty-text">{this.state.error.message}</p>
          <button
            type="button"
            className="button mt-3"
            onClick={() => location.reload()}
          >
            Reload ZELL
          </button>
        </div>
      )
    );
  }
}

/** Three dots filling in turn, like the first cycles of a run. */
export function Waiting({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="waiting">
      <span aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      {children}
    </p>
  );
}

export function Empty({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <h2>{title}</h2>
      {children && <div className="empty-text">{children}</div>}
      {action && (
        <div className="row flex-wrap justify-center mt-3">{action}</div>
      )}
    </div>
  );
}

/** Sits beside the pointer, and never leaves the picture it describes. */
export function PointerTip({
  at,
  inside,
  name,
  note,
  without,
}: {
  at: { x: number; y: number };
  inside: HTMLElement | null;
  name: string;
  note: string;
  /** The same person in the other timeline. */
  without?: string;
}) {
  const { clientWidth: w, clientHeight: h } = inside ?? document.body;
  return (
    <div
      className="tip map-tip"
      style={{
        transform: `translate(min(${at.x + 16}px, ${w - 8}px - 100%), min(${at.y + 12}px, ${h - 8}px - 100%))`,
      }}
    >
      <strong>{name}</strong>
      <br />
      {note}
      {without && (
        <>
          <br />
          Without the change: {without}
        </>
      )}
    </div>
  );
}

/** A few exclusive choices, shown side by side. */
export function Choices<T extends string>({
  label,
  value,
  options,
  onChange,
  full = false,
}: {
  label: string;
  value: T;
  options: readonly (readonly [T, ReactNode])[];
  onChange: (value: T) => void;
  full?: boolean;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={full ? "choices full" : "choices"}
    >
      {options.map(([id, text]) => (
        <button
          key={id}
          type="button"
          aria-pressed={id === value}
          onClick={() => onChange(id)}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

export function Status({ run }: { run: Pick<Run, "status"> }) {
  return (
    <span className="status" data-state={run.status}>
      {STATES[run.status]}
    </span>
  );
}

export function PersonRow({
  person,
  note,
  selected,
  onClick,
  children,
}: {
  person: Pick<Agent, "id" | "name" | "role" | "region" | "country">;
  note?: ReactNode;
  selected?: boolean;
  onClick: () => void;
  children?: ReactNode;
}) {
  const { favourites } = useZell();
  return (
    <button
      type="button"
      className="person"
      aria-pressed={selected}
      onClick={onClick}
    >
      <Portrait id={person.id} size={36} selected={selected} />
      <span className="min-w-0 flex-1">
        <span className="person-name">
          <span className="truncate">{person.name}</span>
          {favourites.includes(person.id) && (
            <Star className="starred" aria-label="Starred" />
          )}
        </span>
        <span className="meta block truncate">
          {note ?? [person.role, place(person)].filter(Boolean).join(" · ")}
        </span>
      </span>
      {children}
    </button>
  );
}

/** Pick any number of names from a long list. */
export function Pick({
  label,
  all,
  value,
  onChange,
  empty,
}: {
  label: string;
  all: string[];
  value: string[];
  onChange: (value: string[]) => void;
  empty: string;
}) {
  const [query, setQuery] = useState("");
  const id = useId();
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return all
      .filter((name) => name.toLowerCase().includes(q))
      .sort(
        (a, b) =>
          Number(b.toLowerCase().startsWith(q)) -
          Number(a.toLowerCase().startsWith(q)),
      )
      .slice(0, 80);
  }, [all, query]);
  const toggle = (name: string) =>
    onChange(
      value.includes(name) ? value.filter((v) => v !== name) : [...value, name],
    );
  return (
    <div className="pick">
      <span id={id} className="label">
        {label}
      </span>
      <Popover.Root onOpenChange={() => setQuery("")}>
        <Popover.Trigger
          className="field text-left"
          aria-labelledby={id}
          type="button"
        >
          <span className={value.length ? "" : "text-muted-foreground"}>
            {value.length ? `${value.length} chosen` : empty}
          </span>
        </Popover.Trigger>
        <Popover.Content
          className="floating pick-list"
          align="start"
          sideOffset={6}
          collisionPadding={12}
        >
          <input
            className="field"
            type="search"
            aria-label={`Search ${label.toLowerCase()}`}
            placeholder="Search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== "Enter") return;
              e.preventDefault();
              if (shown.length) toggle(shown[0]);
            }}
          />
          <div className="pick-options">
            {shown.map((name) => (
              <button
                key={name}
                type="button"
                aria-pressed={value.includes(name)}
                onClick={() => toggle(name)}
              >
                <span className="truncate">{name}</span>
                {value.includes(name) && <Check />}
              </button>
            ))}
            {!shown.length && (
              <p className="meta p-3">Nothing matches “{query}”.</p>
            )}
          </div>
        </Popover.Content>
      </Popover.Root>
      {!!value.length && (
        <div className="chips">
          {value.map((name) => (
            <button
              key={name}
              type="button"
              className="chip"
              onClick={() => toggle(name)}
            >
              {name}
              <X aria-label="Remove" />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Reading({
  label,
  unit,
  range: [min, max, start],
  value,
  onChange,
}: {
  label: string;
  unit: string;
  range: [number, number, number];
  value: number | null | undefined;
  onChange: (value: number | null) => void;
}) {
  const id = useId();
  const on = value != null;
  return (
    <div>
      <div className="between">
        <label className="row">
          <input
            type="checkbox"
            checked={on}
            onChange={() => onChange(on ? null : start)}
          />
          <span id={id}>{label}</span>
        </label>
        {on && (
          <output className="meta">
            {value}
            {unit}
          </output>
        )}
      </div>
      {on && (
        <input
          type="range"
          aria-labelledby={id}
          min={min}
          max={max}
          value={value}
          onChange={(e) => onChange(e.target.valueAsNumber)}
        />
      )}
    </div>
  );
}

/** The world around a run. Readings left off never reach a prompt. */
export function ConditionFields({
  value,
  onChange,
  fixedStep = false,
}: {
  value: Conditions;
  onChange: (value: Conditions) => void;
  fixedStep?: boolean;
}) {
  const { options } = useZell();
  const set = (patch: Conditions) => onChange({ ...value, ...patch });
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        {!fixedStep && (
          <label>
            <span className="label">A cycle is one</span>
            <select
              className="field"
              value={value.step ?? "week"}
              onChange={(e) => set({ step: e.target.value })}
            >
              {(options?.steps ?? ["week"]).map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        )}
        <label>
          <span className="label">News tone</span>
          <select
            className="field"
            value={value.news ?? "neutral"}
            onChange={(e) => set({ news: e.target.value })}
          >
            {(options?.news ?? ["neutral"]).map((s) => (
              <option key={s} value={s}>
                {s === "off" ? "no news" : s}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="row">
        <input
          type="checkbox"
          checked={value.contacts !== false}
          onChange={(e) => set({ contacts: e.target.checked })}
        />
        People pass on what they hear
      </label>
      <Reading
        label="Temperature"
        unit=" °C"
        range={[-30, 50, 20]}
        value={value.temperature}
        onChange={(temperature) => set({ temperature })}
      />
      <Reading
        label="Wind"
        unit=" km/h"
        range={[0, 150, 15]}
        value={value.wind}
        onChange={(wind) => set({ wind })}
      />
      <Reading
        label="Rain"
        unit="%"
        range={[0, 100, 50]}
        value={value.rain}
        onChange={(rain) => set({ rain })}
      />
      <Reading
        label="Conflict"
        unit="%"
        range={[0, 100, 30]}
        value={value.conflict}
        onChange={(conflict) => set({ conflict })}
      />
    </div>
  );
}

/** Ask before something that can't be undone. */
export function Confirm({
  children,
  question,
  action,
  onConfirm,
}: {
  children: ReactNode;
  question: ReactNode;
  action: string;
  onConfirm: () => void;
}) {
  return (
    <Popover.Root>
      <Popover.Trigger asChild>{children}</Popover.Trigger>
      <Popover.Content
        className="floating p-4 w-72 max-w-[calc(100vw-24px)] space-y-3"
        sideOffset={6}
        collisionPadding={12}
      >
        <div>{question}</div>
        <div className="row justify-end">
          <Popover.Close className="button">Keep</Popover.Close>
          <Popover.Close className="button danger" onClick={onConfirm}>
            {action}
          </Popover.Close>
        </div>
      </Popover.Content>
    </Popover.Root>
  );
}
