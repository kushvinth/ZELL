import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Focus, Minus, Plus, Route, Users } from "lucide-react";
import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type Simulation,
  type SimulationNodeDatum,
} from "d3-force";
import { runPath, type Agent, type NetworkData, type Spread } from "@/lib/api";
import { capital, count } from "@/lib/format";
import { still, useRequest, useStored } from "@/lib/hooks";
import { portraitImage } from "@/lib/portrait";
import {
  KEY,
  SHADES,
  describe,
  differs,
  shadeOf,
  useScene,
  useShade,
  type Shade,
} from "@/lib/scene";
import { useDocked, useZell, versionOf } from "@/lib/store";
import { RunBar } from "../RunBar";
import { Empty, PointerTip, Problem, Waiting } from "../ui";
import { Chain } from "./Chain";

type Layer = "knows" | "told" | "trust";
type Grouping = "links" | "country" | "role" | "feeling";
interface Node extends SimulationNodeDatum {
  id: string;
  person: Agent;
  x: number;
  y: number;
}
interface Link {
  source: Node;
  target: Node;
  kind: Layer;
  /** 1 gained, −1 lost. Only for trust. */
  sign?: number;
}

// shortcut: laying out more people than this in the page would stall it, move it to a worker when needed.
const MOST = 1200;
const faces = new Map<string, HTMLImageElement>();
const tone = (name: string) =>
  getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export default function GraphView() {
  const { route, go, run, cycle, theme, rail, setRail, drawer, setDrawer } =
    useZell();
  const docked = useDocked();
  const { people, now, without, error, loading, retry } = useScene();
  const [shade, setShade] = useShade(without);
  const path = run ? runPath(run.run_id) : null;
  const network = useRequest<NetworkData>(
    path && `${path}/network`,
    versionOf(run),
  );
  const [layers, setLayers] = useStored<Layer[]>("zell-layers", [
    "knows",
    "told",
  ]);
  const [chosen, setGrouping] = useStored<Grouping>("zell-grouping", "links");
  // Outside a run nobody has said how they feel.
  const grouping = chosen === "feeling" && !run ? "links" : chosen;
  const [chain, setChain] = useState(false);
  const spread = useRequest<Spread>(
    chain && path ? `${path}/spread` : null,
    versionOf(run),
  );
  const [trail, setTrail] = useState<string[]>([]);
  const [hover, setHover] = useState<{
    id: string;
    x: number;
    y: number;
  } | null>(null);

  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const nodes = useRef(new Map<string, Node>());
  const links = useRef<Link[]>([]);
  const camera = useRef({ x: 0, y: 0, k: 1 });
  const sim = useRef<Simulation<Node, undefined>>();
  const asked = useRef(0);
  const steered = useRef(false);

  const shown = useMemo(() => people.slice(0, MOST), [people]);

  // ── Drawing ──
  const paint = useRef<() => void>(() => {});
  const redraw = useCallback(() => {
    cancelAnimationFrame(asked.current);
    asked.current = requestAnimationFrame(() => paint.current());
  }, []);
  const focus = hover?.id ?? route.agent;
  paint.current = () => {
    const el = canvas.current;
    const pen = el?.getContext("2d");
    if (!el || !pen) return;
    const scale = devicePixelRatio;
    const { x, y, k } = camera.current;
    pen.setTransform(scale, 0, 0, scale, 0, 0);
    pen.clearRect(0, 0, el.width, el.height);
    pen.translate(x, y);
    pen.scale(k, k);
    const [changed, mid, primary, card, ink] = [
      tone("--changed"),
      tone("--mid"),
      `hsl(${tone("--primary")})`,
      `hsl(${tone("--card")})`,
      `hsl(${tone("--foreground")})`,
    ];
    const near = new Set<string>(focus ? [focus] : []);
    if (focus)
      for (const l of links.current) {
        if (l.source.id === focus) near.add(l.target.id);
        if (l.target.id === focus) near.add(l.source.id);
      }
    const onTrail = new Set(trail);
    const quiet = (id: string) =>
      trail.length ? !onTrail.has(id) : !!focus && !near.has(id);

    for (const l of links.current) {
      const lit =
        !trail.length &&
        focus &&
        (l.source.id === focus || l.target.id === focus);
      pen.globalAlpha = lit
        ? 0.95
        : trail.length || focus
          ? 0.12
          : l.kind === "knows"
            ? 0.6
            : l.kind === "told"
              ? 0.4
              : 0.8;
      pen.strokeStyle =
        l.kind === "knows"
          ? mid
          : l.kind === "told"
            ? ink
            : l.sign! < 0
              ? changed
              : tone("--third");
      pen.lineWidth = (l.kind === "knows" ? 1 : 1.6) / Math.sqrt(k);
      pen.beginPath();
      pen.moveTo(l.source.x, l.source.y);
      pen.lineTo(l.target.x, l.target.y);
      pen.stroke();
      if (l.kind !== "knows" && (lit || (k > 0.7 && !focus)))
        arrow(pen, l.source, l.target, k);
    }
    if (trail.length > 1) {
      pen.globalAlpha = 1;
      pen.strokeStyle = primary;
      pen.lineWidth = 3 / Math.sqrt(k);
      trail.slice(1).forEach((id, i) => {
        const [a, b] = [nodes.current.get(trail[i]), nodes.current.get(id)];
        if (!a || !b) return;
        pen.beginPath();
        pen.moveTo(a.x, a.y);
        pen.lineTo(b.x, b.y);
        pen.stroke();
        arrow(pen, a, b, k);
      });
    }
    const all = [...nodes.current.values()].sort(
      (a, b) => Number(a.id === route.agent) - Number(b.id === route.agent),
    );
    const portraits = 34 * k > 15;
    for (const n of all) {
      const state = now.get(n.id);
      const color = tone(shadeOf(shade, state, without.get(n.id)));
      const same =
        shade === "change" && !focus && !differs(state, without.get(n.id));
      pen.globalAlpha = quiet(n.id) ? 0.22 : same ? 0.45 : 1;
      if (n.id === route.agent) disc(pen, n, 23, primary);
      disc(pen, n, n.id === route.agent ? 20.5 : 19, card);
      disc(pen, n, 18, run ? color : mid);
      disc(pen, n, 15.5, card);
      const face = portraits && portrait(n.id, redraw);
      if (face) {
        pen.save();
        pen.beginPath();
        pen.arc(n.x, n.y, 15, 0, 7);
        pen.clip();
        pen.drawImage(face, n.x - 15, n.y - 15, 30, 30);
        pen.restore();
      } else disc(pen, n, 15, run ? color : mid);
      if (state?.leaving)
        disc(pen, { x: n.x + 14, y: n.y - 14 }, 5, changed, card);
    }
    pen.textAlign = "center";
    pen.textBaseline = "top";
    const size = 12.5 / k;
    pen.font = `500 ${size}px 'Geist Variable', sans-serif`;
    pen.lineWidth = 3.5 / k;
    pen.lineJoin = "round";
    for (const n of all) {
      const wanted =
        n.id === focus ||
        onTrail.has(n.id) ||
        (focus && near.has(n.id) && k > 0.6) ||
        (k > 1.15 && !quiet(n.id));
      if (!wanted) continue;
      pen.globalAlpha = 1;
      pen.strokeStyle = card;
      pen.fillStyle = ink;
      const text =
        n.id === focus || k > 1.6 ? n.person.name : n.person.name.split(" ")[0];
      pen.strokeText(text, n.x, n.y + 23);
      pen.fillText(text, n.x, n.y + 23);
    }
    pen.globalAlpha = 1;
    if (grouping !== "links") {
      const groups = new Map<string, { x: number; y: number; n: number }>();
      for (const n of all) {
        const g = groupOf(n.person, grouping, now.get(n.id)?.emotion);
        const spot = groups.get(g) ?? { x: 0, y: Infinity, n: 0 };
        groups.set(g, {
          x: spot.x + n.x,
          y: Math.min(spot.y, n.y),
          n: spot.n + 1,
        });
      }
      pen.font = `600 ${13 / k}px 'Geist Variable', sans-serif`;
      pen.textBaseline = "bottom";
      for (const [name, g] of groups) {
        pen.strokeStyle = card;
        pen.fillStyle = ink;
        pen.strokeText(`${name} (${g.n})`, g.x / g.n, g.y - 26);
        pen.fillText(`${name} (${g.n})`, g.x / g.n, g.y - 26);
      }
    }
  };
  useEffect(redraw);

  const fit = useCallback(() => {
    const el = box.current;
    const all = [...nodes.current.values()];
    if (!el || !all.length) return;
    const xs = all.map((n) => n.x);
    const ys = all.map((n) => n.y);
    const [left, right, top, bottom] = [
      Math.min(...xs),
      Math.max(...xs),
      Math.min(...ys),
      Math.max(...ys),
    ];
    const bar = el.querySelector<HTMLElement>(".graph-bar");
    // Over a bar that leaves it too little, the graph uses the whole height.
    const free = bar?.offsetTop ?? 0;
    const height = free > el.clientHeight / 2 ? free : el.clientHeight;
    const pad = Math.min(56, el.clientWidth / 8, height / 8);
    const k = Math.min(
      1.4,
      (el.clientWidth - 2 * pad) / Math.max(60, right - left),
      (height - 2 * pad) / Math.max(60, bottom - top),
    );
    camera.current = {
      k,
      x: el.clientWidth / 2 - ((left + right) / 2) * k,
      y: height / 2 - ((top + bottom) / 2) * k,
    };
    redraw();
  }, [redraw]);

  useEffect(() => {
    const el = box.current!;
    const size = () => {
      const c = canvas.current!;
      c.width = el.clientWidth * devicePixelRatio;
      c.height = el.clientHeight * devicePixelRatio;
      if (steered.current) redraw();
      else fit();
    };
    const observer = new ResizeObserver(size);
    observer.observe(el);
    return () => observer.disconnect();
  }, [fit, redraw]);

  // ── Layout ──
  const feelings = grouping === "feeling" ? now : null;
  useEffect(() => {
    const known = nodes.current;
    const next = new Map<string, Node>();
    shown.forEach((person, i) => {
      const old = known.get(person.id);
      next.set(person.id, {
        x: old?.x ?? Math.sqrt(i) * 26 * Math.cos(i * 2.4),
        y: old?.y ?? Math.sqrt(i) * 26 * Math.sin(i * 2.4),
        id: person.id,
        person,
      });
    });
    nodes.current = next;
    const join = (
      kind: Layer,
      from: string,
      to: string,
      sign?: number,
    ): Link[] => {
      const [source, target] = [next.get(from), next.get(to)];
      return source && target ? [{ kind, source, target, sign }] : [];
    };
    const data = network.data;
    const seen = new Set<string>();
    const once = (key: string) => !seen.has(key) && !!seen.add(key);
    links.current = data
      ? [
          ...(layers.includes("knows")
            ? data.ties.flatMap(([a, b]) => join("knows", a, b))
            : []),
          ...(layers.includes("told")
            ? data.talk
                .filter((t) => t.cycle <= cycle && once(`${t.from}>${t.to}`))
                .flatMap((t) => join("told", t.from, t.to))
            : []),
          ...(layers.includes("trust")
            ? data.trust
                .filter((t) => t.cycle <= cycle && t.kind !== "mentioned")
                .flatMap((t) =>
                  join(
                    "trust",
                    t.from,
                    t.to,
                    t.kind === "trusts_less" ? -1 : 1,
                  ),
                )
            : []),
        ]
      : [];
    const ties = data ? data.ties.flatMap(([a, b]) => join("knows", a, b)) : [];

    const all = [...next.values()];
    const { clientWidth, clientHeight } = box.current!;
    const wide = Math.min(2, Math.max(0.7, clientWidth / (clientHeight || 1)));
    const s = forceSimulation(all)
      .alphaDecay(all.length > 400 ? 0.06 : 0.035)
      // Wide enough that the name under one portrait clears the next one.
      .force("collide", forceCollide(28))
      .force(
        "charge",
        forceManyBody<Node>()
          .strength(grouping === "links" ? -150 : -30)
          .distanceMax(400),
      );
    if (grouping === "links")
      s.force(
        "link",
        forceLink<Node, { source: Node; target: Node }>(ties)
          .distance(74)
          .strength(0.16),
      )
        .force("center", forceCenter(0, 0))
        // The closer pull across the short side gives the group the shape of the canvas.
        .force("x", forceX(0).strength(0.045))
        .force("y", forceY(0).strength(0.045 * wide ** 2));
    else {
      const names = [
        ...new Set(
          all.map((n) =>
            groupOf(n.person, grouping, feelings?.get(n.id)?.emotion),
          ),
        ),
      ].sort();
      const across = Math.ceil(Math.sqrt(names.length * 1.5));
      const apart = 110 + 32 * Math.sqrt(all.length / names.length) * 1.7;
      const spot = (n: Node) => {
        const i = names.indexOf(
          groupOf(n.person, grouping, feelings?.get(n.id)?.emotion),
        );
        return [(i % across) * apart, Math.floor(i / across) * apart];
      };
      s.force("x", forceX<Node>((n) => spot(n)[0]).strength(0.2)).force(
        "y",
        forceY<Node>((n) => spot(n)[1]).strength(0.2),
      );
    }
    sim.current = s;
    const step = () => {
      if (!steered.current) fit();
      redraw();
    };
    if (still()) {
      s.stop().tick(220);
      step();
    } else {
      // Start most of the way there, so people settle into place and don’t fly around.
      s.stop().tick(known.size ? 0 : 90);
      s.on("tick", step).restart();
    }
    return () => void s.stop();
  }, [shown, network.data, layers, cycle, grouping, feelings, fit, redraw]);
  useEffect(() => {
    steered.current = false;
  }, [run?.run_id, grouping]);
  useEffect(() => setTrail([]), [run?.run_id, chain]);
  useEffect(redraw, [theme, redraw]);

  // Bring someone picked elsewhere into view.
  useEffect(() => {
    const n = route.agent && nodes.current.get(route.agent);
    const el = box.current;
    if (!n || !el) return;
    const { x, y, k } = camera.current;
    const [sx, sy] = [n.x * k + x, n.y * k + y];
    if (
      sx > 40 &&
      sy > 40 &&
      sx < el.clientWidth - 40 &&
      sy < el.clientHeight - 40
    )
      return;
    camera.current = {
      k,
      x: el.clientWidth / 2 - n.x * k,
      y: el.clientHeight / 2 - n.y * k,
    };
    steered.current = true;
    redraw();
  }, [route.agent, redraw]);

  // ── Pan, zoom and drag ──
  const zoom = useCallback(
    (by: number, x?: number, y?: number) => {
      const el = box.current!;
      const c = camera.current;
      const k = Math.max(0.08, Math.min(4, c.k * by));
      const [px, py] = [x ?? el.clientWidth / 2, y ?? el.clientHeight / 2];
      camera.current = {
        k,
        x: px - ((px - c.x) * k) / c.k,
        y: py - ((py - c.y) * k) / c.k,
      };
      steered.current = true;
      redraw();
    },
    [redraw],
  );
  useEffect(() => {
    const el = canvas.current!;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      zoom(
        Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0016)),
        e.offsetX,
        e.offsetY,
      );
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [zoom]);

  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const drag = useRef<{ node?: Node; moved: number } | null>(null);
  const spot = (e: { clientX: number; clientY: number }) => {
    const r = canvas.current!.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };
  const under = ({ x, y }: { x: number; y: number }) => {
    const c = camera.current;
    const [gx, gy] = [(x - c.x) / c.k, (y - c.y) / c.k];
    const reach = Math.max(20, 14 / c.k);
    let best: Node | undefined;
    let least = reach * reach;
    for (const n of nodes.current.values()) {
      const d = (n.x - gx) ** 2 + (n.y - gy) ** 2;
      if (d < least) [best, least] = [n, d];
    }
    return best;
  };

  const person = hover && nodes.current.get(hover.id)?.person;
  const listed = docked ? rail : drawer === "people";
  const toggle = (layer: Layer) =>
    setLayers(
      layers.includes(layer)
        ? layers.filter((l) => l !== layer)
        : [...layers, layer],
    );
  const none = !loading && !people.length;
  return (
    <div className="view">
      <RunBar>
        <button
          type="button"
          className="tool"
          aria-pressed={listed}
          title="People"
          aria-label="People"
          onClick={() => (docked ? setRail(!rail) : setDrawer("people"))}
        >
          <Users />
        </button>
      </RunBar>
      <div className="map graph" ref={box}>
        <canvas
          ref={canvas}
          role="img"
          aria-label={`${count(people.length, "person", "people")} and the links between them. The People panel lists the same people.`}
          onPointerDown={(e) => {
            canvas.current!.setPointerCapture(e.pointerId);
            const p = spot(e);
            pointers.current.set(e.pointerId, p);
            drag.current = {
              node: pointers.current.size === 1 ? under(p) : undefined,
              moved: 0,
            };
          }}
          onPointerMove={(e) => {
            const p = spot(e);
            const before = pointers.current.get(e.pointerId);
            if (!before) {
              const n = under(p);
              if (n?.id !== hover?.id) setHover(n ? { id: n.id, ...p } : null);
              return;
            }
            const others = [...pointers.current].filter(
              ([id]) => id !== e.pointerId,
            );
            pointers.current.set(e.pointerId, p);
            const d = drag.current!;
            d.moved += Math.hypot(p.x - before.x, p.y - before.y);
            if (others.length) {
              const o = others[0][1];
              zoom(
                Math.hypot(p.x - o.x, p.y - o.y) /
                  Math.max(1, Math.hypot(before.x - o.x, before.y - o.y)),
                (p.x + o.x) / 2,
                (p.y + o.y) / 2,
              );
              return;
            }
            if (d.moved < 5) return;
            setHover(null);
            steered.current = true;
            if (d.node) {
              const c = camera.current;
              d.node.fx = (p.x - c.x) / c.k;
              d.node.fy = (p.y - c.y) / c.k;
              if (still()) [d.node.x, d.node.y] = [d.node.fx, d.node.fy];
              else sim.current?.alphaTarget(0.12).restart();
            } else {
              camera.current.x += p.x - before.x;
              camera.current.y += p.y - before.y;
            }
            redraw();
          }}
          onPointerUp={(e) => {
            const d = drag.current;
            pointers.current.delete(e.pointerId);
            if (d?.node) {
              d.node.fx = d.node.fy = null;
              sim.current?.alphaTarget(0);
            }
            if (d && d.moved < 5 && !pointers.current.size)
              go({ agent: under(spot(e))?.id });
            drag.current = null;
          }}
          onPointerCancel={(e) => {
            pointers.current.delete(e.pointerId);
            drag.current = null;
          }}
          onPointerLeave={() => setHover(null)}
        />
        {(loading || (network.loading && !!run)) && (
          <div className="floating map-problem">
            <Waiting>Finding who knows whom</Waiting>
          </div>
        )}
        {(error || network.error) && (
          <div className="floating map-problem">
            <Problem
              text={error || network.error}
              retry={error ? retry : network.retry}
            />
          </div>
        )}
        {none && (run || drawer === "study") && (
          <Empty title={run ? "Nobody has answered yet" : "Nobody here yet"}>
            {run
              ? "People and their links appear once the first cycle has finished."
              : "People you add show up here."}
          </Empty>
        )}
        {person && hover && (
          <PointerTip
            at={hover}
            inside={box.current}
            name={person.name}
            note={run ? describe(now.get(person.id)) : person.role}
            without={shade === "change" ? describe(without.get(person.id)) : ""}
          />
        )}
        <div className="floating map-tools">
          <button
            type="button"
            className="tool"
            aria-label="Zoom in"
            title="Zoom in"
            onClick={() => zoom(1.35)}
          >
            <Plus />
          </button>
          <button
            type="button"
            className="tool"
            aria-label="Zoom out"
            title="Zoom out"
            onClick={() => zoom(1 / 1.35)}
          >
            <Minus />
          </button>
          <button
            type="button"
            className="tool"
            aria-label="Show everyone"
            title="Show everyone"
            onClick={() => {
              steered.current = false;
              fit();
            }}
          >
            <Focus />
          </button>
        </div>
        {!!people.length && (
          <div className="floating graph-bar">
            <label className="row">
              <span className="meta wide-only">Arrange by</span>
              <select
                className="field w-auto"
                value={grouping}
                onChange={(e) => setGrouping(e.target.value as Grouping)}
              >
                <option value="links">who knows whom</option>
                <option value="country">country</option>
                <option value="role">role</option>
                {run && <option value="feeling">feeling</option>}
              </select>
            </label>
            {run && !!now.size && (
              <label className="row">
                <span className="meta wide-only">Colour by</span>
                <select
                  className="field w-auto"
                  value={shade}
                  onChange={(e) => setShade(e.target.value as Shade)}
                >
                  {SHADES.map(
                    ([id, label]) =>
                      (id !== "change" || !!without.size) && (
                        <option key={id} value={id}>
                          {label.toLowerCase()}
                        </option>
                      ),
                  )}
                </select>
              </label>
            )}
            {run && (
              <>
                <div
                  className="row gap-1"
                  role="group"
                  aria-label="Links to show"
                >
                  {(
                    [
                      ["knows", "Knows", "var(--mid)"],
                      ["told", "Told", "currentColor"],
                      ["trust", "Trust", "var(--third)"],
                    ] as const
                  ).map(([id, label, color]) => (
                    <button
                      key={id}
                      type="button"
                      className="chip"
                      aria-pressed={layers.includes(id)}
                      onClick={() => toggle(id)}
                    >
                      <i style={{ background: color }} />
                      {label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="tool"
                  aria-pressed={chain}
                  title="Follow the news from person to person"
                  onClick={() => setChain(!chain)}
                >
                  <Route />
                  <span className="wide-only">Follow the news</span>
                </button>
                <p className="legend graph-key wide-only">
                  {KEY[shade].map(([label, color]) => (
                    <span key={label}>
                      <i style={{ borderColor: `var(${color})` }} />
                      {label}
                    </span>
                  ))}
                  {shade !== "leaving" && (
                    <span>
                      <i
                        style={{
                          borderColor: "var(--changed)",
                          background: "var(--changed)",
                        }}
                      />
                      Leaving{shade === "change" ? " here" : ""}
                    </span>
                  )}
                </p>
              </>
            )}
          </div>
        )}
        {!run && !!people.length && drawer !== "study" && (
          <p className="floating graph-note meta">
            Links appear once these people take part in a study.
          </p>
        )}
        {people.length > MOST && (
          <p className="floating graph-note meta">
            Showing the first {MOST.toLocaleString()} of{" "}
            {people.length.toLocaleString()} people.
          </p>
        )}
        {chain && run && (
          <section
            className="floating chain-panel"
            aria-label="How news travelled"
          >
            {spread.loading && <Waiting>Tracing who told whom</Waiting>}
            <Problem text={spread.error} retry={spread.retry} />
            {spread.data && (
              <Chain
                spread={spread.data}
                run={run}
                selected={trail}
                onTrail={setTrail}
              />
            )}
          </section>
        )}
      </div>
    </div>
  );
}

const groupOf = (p: Agent, by: Grouping, emotion?: string | null) =>
  by === "country"
    ? (p.country ?? "Not stated")
    : by === "role"
      ? p.role || "Not stated"
      : emotion
        ? capital(emotion)
        : "No answer";

function disc(
  pen: CanvasRenderingContext2D,
  at: { x: number; y: number },
  r: number,
  fill: string,
  edge?: string,
) {
  pen.beginPath();
  pen.arc(at.x, at.y, r, 0, 7);
  pen.fillStyle = fill;
  pen.fill();
  if (edge) {
    pen.strokeStyle = edge;
    pen.lineWidth = 2;
    pen.stroke();
  }
}

function arrow(pen: CanvasRenderingContext2D, a: Node, b: Node, k: number) {
  const angle = Math.atan2(b.y - a.y, b.x - a.x);
  const size = 7 / Math.sqrt(k);
  const [x, y] = [b.x - Math.cos(angle) * 22, b.y - Math.sin(angle) * 22];
  pen.fillStyle = pen.strokeStyle;
  pen.beginPath();
  pen.moveTo(x, y);
  pen.lineTo(
    x - Math.cos(angle - 0.45) * size,
    y - Math.sin(angle - 0.45) * size,
  );
  pen.lineTo(
    x - Math.cos(angle + 0.45) * size,
    y - Math.sin(angle + 0.45) * size,
  );
  pen.fill();
}

function portrait(id: string, ready: () => void) {
  let image = faces.get(id);
  if (!image) {
    image = new Image();
    image.onload = ready;
    image.src = portraitImage(id, 96);
    faces.set(id, image);
  }
  return image.complete && image.naturalWidth ? image : null;
}
