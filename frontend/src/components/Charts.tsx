import {
  useEffect,
  useId,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { Table2 } from "lucide-react";
import type { Effect, Metric } from "@/lib/api";
import { METRICS, VERDICTS, gap, level, percent } from "@/lib/format";
import { useWidth } from "@/lib/hooks";

const key = (color: string) => ({ "--key": color }) as CSSProperties;

/** A titled chart with its legend, and the same figures as a table. */
export function Figure({
  title,
  about,
  legend,
  table,
  tableFirst = false,
  actions,
  children,
}: {
  title: ReactNode;
  about?: ReactNode;
  legend?: { label: string; color: string; kind?: "area" | "block" }[];
  table: { head: string[]; rows: ReactNode[][] };
  tableFirst?: boolean;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const [asTable, setAsTable] = useState(tableFirst);
  useEffect(() => setAsTable(tableFirst), [tableFirst]);
  return (
    <figure>
      <div className="figure-head">
        <figcaption>
          <h3>{title}</h3>
          {about && <p className="meta">{about}</p>}
        </figcaption>
        <div className="row">
          {actions}
          <button
            type="button"
            className="tool"
            aria-pressed={asTable}
            title={asTable ? "Show the chart" : "Show as a table"}
            aria-label={asTable ? "Show the chart" : "Show as a table"}
            onClick={() => setAsTable(!asTable)}
          >
            <Table2 />
          </button>
        </div>
      </div>
      {asTable ? (
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                {table.head.map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((cells, i) => (
                <tr key={i}>
                  {cells.map((c, j) => (
                    <td key={j}>{c}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <>
          {children}
          {!!legend?.length && (
            <div className="legend mt-2">
              {legend.map((l) => (
                <span key={l.label}>
                  <i className={l.kind} style={key(l.color)} />
                  {l.label}
                </span>
              ))}
            </div>
          )}
        </>
      )}
    </figure>
  );
}

function Tip({
  x,
  width,
  title,
  rows,
}: {
  x: number;
  width: number;
  title: string;
  rows: { label: string; value: string; color?: string }[];
}) {
  const flip = x > width / 2;
  return (
    <div
      className="tip"
      style={{
        transform: `translate(${flip ? x - 12 : x + 12}px, 0) translateX(${flip ? "-100%" : "0"})`,
      }}
    >
      <strong>{title}</strong>
      {rows.map((r) => (
        <p key={r.label}>
          <span>
            {r.color && <i style={key(r.color)} />}
            {r.label}
          </span>
          <strong>{r.value}</strong>
        </p>
      ))}
    </div>
  );
}

/** The nearest column under the pointer, or the one reached with the arrow keys. */
function useColumn(n: number, x: (i: number) => number) {
  const [at, setAt] = useState<number | null>(null);
  return {
    at: at != null && at < n ? at : null,
    events: {
      tabIndex: 0,
      onPointerMove: (e: { clientX: number; currentTarget: Element }) => {
        const left = e.clientX - e.currentTarget.getBoundingClientRect().left;
        let best = 0;
        for (let i = 1; i < n; i++)
          if (Math.abs(x(i) - left) < Math.abs(x(best) - left)) best = i;
        setAt(n ? best : null);
      },
      onPointerLeave: () => setAt(null),
      onFocus: () => setAt((v) => v ?? n - 1),
      onBlur: () => setAt(null),
      onKeyDown: (e: KeyboardEvent) => {
        if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
        e.preventDefault();
        e.stopPropagation();
        setAt((v) =>
          Math.max(
            0,
            Math.min(n - 1, (v ?? n - 1) + (e.key === "ArrowLeft" ? -1 : 1)),
          ),
        );
      },
    },
  };
}

type Value = number | null | undefined;
const MOODS: Record<number, string> = {
  [-2]: "Much worse",
  0: "As usual",
  2: "Much better",
};

function scale(metric: Metric, values: Value[]) {
  if (metric === "mood")
    return {
      min: -2,
      max: 2,
      ticks: [-2, 0, 2],
      text: (v: number) => MOODS[v],
    };
  const top = Math.max(0.1, ...values.map((v) => v ?? 0));
  const max = [0.1, 0.2, 0.4, 0.6, 0.8, 1].find((m) => m >= top) ?? 1;
  return { min: 0, max, ticks: [0, max / 2, max], text: percent };
}

export interface Series {
  label: string;
  color: string;
  values: Value[];
}

export function Lines({
  metric,
  names,
  series,
  band,
  split,
  height = 220,
  active,
  describe,
}: {
  metric: Metric;
  /** One name per column, such as “Week 3”. */
  names: string[];
  series: Series[];
  band?: { label: string; low: Value[]; high: Value[] };
  /** The column after which the timelines part. */
  split?: number;
  height?: number;
  /** The column shown elsewhere on the page. */
  active?: number;
  describe: string;
}) {
  const [box, width] = useWidth<HTMLDivElement>();
  const n = names.length;
  const y = scale(metric, [
    ...series.flatMap((s) => s.values),
    ...(band?.high ?? []),
  ]);
  const left = metric === "mood" ? 84 : 40;
  const right = 14;
  const top = split != null ? 22 : 8;
  const bottom = 26;
  const X = (i: number) =>
    n < 2
      ? (left + width - right) / 2
      : left + (i * (width - left - right)) / (n - 1);
  const Y = (v: number) =>
    top + ((y.max - v) / (y.max - y.min)) * (height - top - bottom);
  const line = (values: Value[]) => {
    let path = "";
    values.forEach((v, i) => {
      if (v != null)
        path += `${values[i - 1] == null ? "M" : "L"}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`;
    });
    return path;
  };
  const spread = band
    ? band.low.flatMap((v, i) => (v == null || band.high[i] == null ? [] : [i]))
    : [];
  const every = Math.max(
    1,
    Math.ceil(n / Math.max(2, Math.floor((width - left - right) / 72))),
  );
  const { at, events } = useColumn(n, X);
  return (
    <div ref={box} className="plot" style={{ height }}>
      {width > 0 && (
        <svg
          width={width}
          height={height}
          role="img"
          aria-label={describe}
          {...events}
        >
          {y.ticks.map((t) => (
            <g key={t}>
              <line
                className="grid-line"
                x1={left}
                x2={width - right}
                y1={Y(t)}
                y2={Y(t)}
              />
              <text x={left - 8} y={Y(t) + 4} textAnchor="end">
                {y.text(t)}
              </text>
            </g>
          ))}
          {names.map(
            (name, i) =>
              (i % every === 0 || i === active) && (
                <text
                  key={i}
                  x={X(i)}
                  y={height - 6}
                  className={i === active ? "strong" : undefined}
                  textAnchor={
                    n > 1 && i === n - 1
                      ? "end"
                      : n > 1 && !i
                        ? "start"
                        : "middle"
                  }
                >
                  {name}
                </text>
              ),
          )}
          {split != null && split >= 0 && n > 1 && (
            <g>
              <line
                x1={X(split)}
                x2={X(split)}
                y1={top - 6}
                y2={height - bottom}
                stroke="hsl(var(--muted-foreground))"
                strokeWidth={1.5}
                strokeDasharray="6 4"
              />
              <text
                x={X(split)}
                y={12}
                textAnchor={split > (n - 1) / 2 ? "end" : "start"}
              >
                Branch
              </text>
            </g>
          )}
          {spread.length > 1 && (
            <path
              fill="hsl(var(--muted-foreground))"
              opacity={0.16}
              d={`M${spread.map((i) => `${X(i)} ${Y(band!.high[i]!)}`).join("L")}L${[
                ...spread,
              ]
                .reverse()
                .map((i) => `${X(i)} ${Y(band!.low[i]!)}`)
                .join("L")}Z`}
            />
          )}
          {at != null && (
            <line
              className="axis-line"
              x1={X(at)}
              x2={X(at)}
              y1={top}
              y2={height - bottom}
            />
          )}
          {series.map((s) => (
            <path
              key={s.label}
              d={line(s.values)}
              fill="none"
              stroke={s.color}
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          ))}
          {series.map((s) =>
            s.values.map(
              (v, i) =>
                v != null &&
                (i === at ||
                  i === active ||
                  i === s.values.length - 1 ||
                  n < 2) && (
                  <circle
                    key={`${s.label}${i}`}
                    cx={X(i)}
                    cy={Y(v)}
                    r={4.5}
                    fill={s.color}
                    stroke="hsl(var(--card))"
                    strokeWidth={2}
                  />
                ),
            ),
          )}
        </svg>
      )}
      {at != null && (
        <Tip
          x={X(at)}
          width={width}
          title={names[at]}
          rows={[
            ...series.flatMap((s) =>
              s.values[at] == null
                ? []
                : [
                    {
                      label: s.label,
                      value: level(metric, s.values[at]),
                      color: s.color,
                    },
                  ],
            ),
            ...(band && band.low[at] != null
              ? [
                  {
                    label: band.label,
                    value: `${level(metric, band.low[at])} to ${level(metric, band.high[at])}`,
                  },
                ]
              : []),
          ]}
        />
      )}
    </div>
  );
}

/** Stacked columns, one per cycle. */
export function Columns({
  names,
  series,
  height = 180,
  describe,
}: {
  names: string[];
  series: { label: string; color: string; values: number[] }[];
  height?: number;
  describe: string;
}) {
  const [box, width] = useWidth<HTMLDivElement>();
  const n = names.length;
  const totals = names.map((_, i) =>
    series.reduce((sum, s) => sum + s.values[i], 0),
  );
  const steps = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000];
  const top = Math.max(1, ...totals);
  const step = steps.find((s) => s * 3 >= top) ?? 10000;
  const max = step * Math.ceil(top / step);
  const left = 36;
  const bottom = 26;
  const slot = (width - left) / Math.max(1, n);
  const bar = Math.min(24, slot - 4);
  const X = (i: number) => left + slot * (i + 0.5);
  const Y = (v: number) => 8 + (1 - v / max) * (height - 8 - bottom);
  const every = Math.max(
    1,
    Math.ceil(n / Math.max(2, Math.floor((width - left) / 64))),
  );
  const { at, events } = useColumn(n, X);
  return (
    <div ref={box} className="plot" style={{ height }}>
      {width > 0 && (
        <svg
          width={width}
          height={height}
          role="img"
          aria-label={describe}
          {...events}
        >
          {Array.from({ length: max / step + 1 }, (_, i) => i * step).map(
            (t) => (
              <g key={t}>
                <line
                  className="grid-line"
                  x1={left}
                  x2={width}
                  y1={Y(t)}
                  y2={Y(t)}
                />
                <text x={left - 8} y={Y(t) + 4} textAnchor="end">
                  {t.toLocaleString()}
                </text>
              </g>
            ),
          )}
          {names.map((name, i) => {
            let base = 0;
            return (
              <g key={i} opacity={at == null || at === i ? 1 : 0.55}>
                {series.map((s) => {
                  const v = s.values[i];
                  if (!v) return null;
                  const low = Y(base);
                  base += v;
                  const last = base === totals[i];
                  // Two pixels of the surface keep stacked parts apart.
                  const high = Y(base) + (last ? 0 : 2);
                  const h = Math.max(1, low - high);
                  const r = last ? Math.min(4, h, bar / 2) : 0;
                  const x = X(i) - bar / 2;
                  return (
                    <path
                      key={s.label}
                      fill={s.color}
                      d={`M${x} ${low}V${low - h + r}q0 ${-r} ${r} ${-r}h${bar - 2 * r}q${r} 0 ${r} ${r}V${low}Z`}
                    />
                  );
                })}
                {i % every === 0 && (
                  <text x={X(i)} y={height - 6} textAnchor="middle">
                    {name}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      )}
      {at != null && (
        <Tip
          x={X(at)}
          width={width}
          title={names[at]}
          rows={series.map((s) => ({
            label: s.label,
            value: s.values[at].toLocaleString(),
            color: s.color,
          }))}
        />
      )}
    </div>
  );
}

/**
 * One measure: the difference as a dot, its interval as a line, and the shaded range
 * unchanged runs cover on their own.
 */
export function EffectRow({
  metric,
  effect,
  reach,
  name = METRICS[metric].label,
  about,
  code,
  lit,
  selected,
  onSelect,
}: {
  metric: Metric;
  /** Missing until both timelines have answers. */
  effect?: Effect;
  /** The largest value on the axis, shared by measures with the same unit. */
  reach: number;
  /** What the row stands for, when that isn’t the measure. */
  name?: string;
  about?: string;
  /** How text refers to this row, such as E1, and whether someone just followed that. */
  code?: string;
  lit?: boolean;
  selected?: boolean;
  onSelect?: () => void;
}) {
  const verdict = effect?.verdict ?? "none";
  const at = (v: number) =>
    50 + (Math.max(-reach, Math.min(reach, v)) / reach) * 48;
  const has = effect?.effect != null;
  const id = useId();
  const Row = onSelect ? "button" : "div";
  return (
    <Row
      type={onSelect && "button"}
      className="effect"
      data-ref={code}
      data-lit={lit || undefined}
      aria-pressed={selected}
      aria-describedby={onSelect && id}
      onClick={onSelect}
    >
      <span className="effect-name">
        <strong className="line-clamp-2">{name}</strong>
        <span className="meta">
          {about ??
            (has
              ? `${level(metric, effect.control)} without, ${level(metric, effect.changed)} with`
              : "No answers yet")}
          {code && ` · ${code}`}
        </span>
      </span>
      <span className="effect-plot" aria-hidden="true">
        <span className="effect-zero" />
        {has && effect.drift != null && (
          <span
            className="effect-drift"
            style={{
              left: `${at(-effect.drift)}%`,
              right: `${100 - at(effect.drift)}%`,
            }}
          />
        )}
        {has && effect.low != null && effect.high != null && (
          <span
            className="effect-line"
            data-verdict={verdict}
            style={{
              left: `${at(effect.low)}%`,
              right: `${100 - at(effect.high)}%`,
            }}
          />
        )}
        {has && (
          <span
            className="effect-dot"
            data-verdict={verdict}
            style={{ left: `${at(effect.effect!)}%` }}
          />
        )}
      </span>
      <span className="effect-result">
        <strong>{gap(metric, effect?.effect)}</strong>
        <span className="verdict" data-verdict={verdict}>
          {VERDICTS[verdict].label}
        </span>
      </span>
      <span id={id} className="sr-only">
        {has && effect.low != null
          ? `95% interval ${gap(metric, effect.low)} to ${gap(metric, effect.high)}. `
          : ""}
        {has && effect.drift != null
          ? `Unchanged runs differ by up to ${gap(metric, effect.drift).replace("+", "")}. `
          : ""}
        {VERDICTS[verdict].about}
      </span>
    </Row>
  );
}

/** How far the axis of a group of rows has to reach. */
export const extent = (
  metric: Metric,
  effects: (Effect | null | undefined)[],
) =>
  Math.max(
    metric === "mood" ? 0.5 : 0.1,
    ...effects.flatMap((e) =>
      e ? [e.low, e.high, e.effect, e.drift].map((v) => Math.abs(v ?? 0)) : [],
    ),
  );

export const EffectKey = () => (
  <p className="legend mt-2">
    <span>
      <i className="block" style={key("hsl(var(--muted-foreground) / 0.3)")} />
      How far unchanged runs differ
    </span>
    <span>
      <i style={key("var(--mid)")} />
      95% interval
    </span>
  </p>
);

/** Every measure of one comparison. Shares are drawn on one axis, mood on its own. */
export function Effects({
  effects,
  lit,
  selected,
  onSelect,
}: {
  effects: (Effect & { ref?: string })[];
  lit?: string;
  selected?: Metric;
  onSelect?: (metric: Metric) => void;
}) {
  const [mood, shares] = (["mood", "leaving"] as const).map((unit) =>
    extent(
      unit,
      effects.filter((e) => (e.metric === "mood") === (unit === "mood")),
    ),
  );
  return (
    <>
      <div className="effects">
        {effects.map((e) => (
          <EffectRow
            key={e.metric}
            metric={e.metric}
            effect={e}
            reach={e.metric === "mood" ? mood : shares}
            code={e.ref}
            lit={!!lit && e.ref === lit}
            selected={onSelect && e.metric === selected}
            onSelect={onSelect && (() => onSelect(e.metric))}
          />
        ))}
      </div>
      <EffectKey />
    </>
  );
}

interface Part {
  /** Whose share this is, when a row compares several. */
  name?: string;
  share: number;
  note: string;
  low?: number;
  high?: number;
  color?: string;
}

/** Shares as horizontal bars, with an optional interval around each. */
export function Bars({
  rows,
  max = 1,
}: {
  rows: { label: ReactNode; parts: Part[] }[];
  max?: number;
}) {
  return (
    <ul className="bars">
      {rows.map((r, i) => (
        <li key={i}>
          <span>{r.label}</span>
          {r.parts.map((p, j) => (
            <span key={j} className="bar-row">
              <span className="bar">
                <span
                  style={{
                    width: `${(100 * p.share) / max}%`,
                    background: p.color ?? "var(--mid)",
                  }}
                />
                {p.low != null && p.high != null && (
                  <i
                    style={{
                      left: `${(100 * p.low) / max}%`,
                      right: `${100 - (100 * p.high) / max}%`,
                    }}
                  />
                )}
              </span>
              <span className="tabular-nums whitespace-nowrap">
                {p.name && <span className="sr-only">{p.name}: </span>}
                {p.note}
              </span>
            </span>
          ))}
        </li>
      ))}
    </ul>
  );
}
