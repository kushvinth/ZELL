import { useMemo, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import {
  send,
  type Agent,
  type Audience,
  type ScheduledEvent,
} from "@/lib/api";
import { capital, count } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { useZell } from "@/lib/store";
import { Pick, Problem, Waiting } from "../ui";

export const cleanAudience = (a?: Audience | null): Audience | undefined => {
  const kept: Audience = {};
  if (a?.countries?.length) kept.countries = a.countries;
  if (a?.roles?.length) kept.roles = a.roles;
  if (a?.share != null && a.share < 1) kept.share = a.share;
  return Object.keys(kept).length ? kept : undefined;
};

/** Everyone an audience could reach. The server draws the share. */
export const matching = (people: Agent[], a?: Audience | null) =>
  people.filter(
    (p) =>
      (!a?.countries?.length ||
        (p.country && a.countries.includes(p.country))) &&
      (!a?.roles?.length || a.roles.includes(p.role)),
  );

export function AudienceFields({
  people,
  value,
  onChange,
}: {
  people: Agent[];
  value: Audience;
  onChange: (value: Audience) => void;
}) {
  const [countries, roles] = useMemo(
    () => [
      [
        ...new Set(
          people.map((p) => p.country).filter((c): c is string => !!c),
        ),
      ].sort(),
      [...new Set(people.map((p) => p.role).filter(Boolean))].sort(),
    ],
    [people],
  );
  const share = value.share ?? 1;
  const reached = Math.max(
    1,
    Math.round(matching(people, value).length * share),
  );
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <Pick
          label="Countries"
          all={countries}
          value={value.countries ?? []}
          empty="Any country"
          onChange={(c) => onChange({ ...value, countries: c })}
        />
        <Pick
          label="Roles"
          all={roles}
          value={value.roles ?? []}
          empty="Any role"
          onChange={(r) => onChange({ ...value, roles: r })}
        />
      </div>
      <label className="block">
        <span className="between">
          <span className="font-medium">Share of them</span>
          <output className="meta">
            {Math.round(share * 100)}%
            {people.length
              ? `, about ${count(reached, "person", "people")}`
              : ""}
          </output>
        </span>
        <input
          type="range"
          min={5}
          max={100}
          step={5}
          value={Math.round(share * 100)}
          onChange={(e) =>
            onChange({ ...value, share: e.target.valueAsNumber / 100 })
          }
        />
      </label>
    </div>
  );
}

/** One thing that happens: what, when, and who hears of it first. */
export function EventFields({
  label,
  placeholder,
  value,
  onChange,
  people,
  step,
  first,
  last,
  onRemove,
}: {
  label: string;
  placeholder?: string;
  value: ScheduledEvent;
  onChange: (value: ScheduledEvent) => void;
  people: Agent[];
  step: string;
  /** The first and last cycle it can happen in. Leave out to fix the cycle. */
  first?: number;
  last?: number;
  onRemove?: () => void;
}) {
  const some = value.audience != null;
  return (
    <div className="event">
      <div className="between">
        <span className="font-medium">{label}</span>
        <span className="row gap-1">
          {first != null && last != null && (
            <label className="row">
              <span className="text-muted-foreground">in {step}</span>
              <select
                className="field w-auto"
                value={value.cycle}
                onChange={(e) =>
                  onChange({ ...value, cycle: Number(e.target.value) })
                }
              >
                {Array.from(
                  { length: Math.max(1, last - first + 1) },
                  (_, i) => first + i,
                )
                  // Planned before the study was made shorter: shown until it is moved.
                  .concat(value.cycle > last ? value.cycle : [])
                  .map((c) => (
                    <option key={c}>{c}</option>
                  ))}
              </select>
            </label>
          )}
          {onRemove && (
            <button
              type="button"
              className="tool"
              aria-label={`Remove ${label.toLowerCase()}`}
              onClick={onRemove}
            >
              <X />
            </button>
          )}
        </span>
      </div>
      <textarea
        className="field"
        rows={3}
        maxLength={2000}
        aria-label={label}
        placeholder={placeholder}
        value={value.event}
        onChange={(e) => onChange({ ...value, event: e.target.value })}
      />
      <label className="row">
        <input
          type="checkbox"
          checked={some}
          onChange={() =>
            onChange({ ...value, audience: some ? null : { share: 1 } })
          }
        />
        Only some people hear it first
      </label>
      {some && (
        <AudienceFields
          people={people}
          value={value.audience!}
          onChange={(audience) => onChange({ ...value, audience })}
        />
      )}
    </div>
  );
}

/** Three ideas from the model, for whoever is on screen and whatever has happened so far. */
export function Ideas({
  runId,
  cycle,
  year,
  onPick,
  onPickAll,
  children,
}: {
  runId?: string;
  cycle?: number;
  year?: number;
  onPick: (idea: string) => void;
  /** Given where several ideas can be tried at once. */
  onPickAll?: (ideas: string[]) => void;
  /** What sits on the same line. */
  children?: ReactNode;
}) {
  const { notify } = useZell();
  const [ideas, setIdeas] = useState<string[]>([]);
  const { busy, error, run } = useAction();
  const ask = () =>
    run(async () => {
      const reply = await send<{ ideas: string[] }>("POST", "/api/suggest", {
        run_id: runId,
        cycle,
        year,
      });
      setIdeas(reply.ideas.map(capital));
      if (!reply.ideas.length) notify("The model had no ideas this time.");
    });
  return (
    <div className="space-y-2">
      <div className="between min-h-9">
        {busy ? (
          <Waiting>Asking the model</Waiting>
        ) : (
          <button type="button" className="link" onClick={ask}>
            {ideas.length ? "Suggest three more" : "Suggest something"}
          </button>
        )}
        {children}
      </div>
      <Problem text={error} />
      {!busy &&
        ideas.map((idea) => (
          <button
            key={idea}
            type="button"
            className="idea"
            onClick={() => onPick(idea)}
          >
            {idea}
          </button>
        ))}
      {!busy && onPickAll && ideas.length > 1 && (
        <button
          type="button"
          className="link"
          onClick={() => {
            onPickAll(ideas);
            setIdeas([]);
          }}
        >
          Try all {ideas.length} and compare them
        </button>
      )}
    </div>
  );
}
