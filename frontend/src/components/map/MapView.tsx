import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Focus, Layers, Minus, Plus, Users } from "lucide-react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Popover } from "radix-ui";
import type { Agent } from "@/lib/api";
import { stepName, stepWord } from "@/lib/format";
import { still, useMedia, useStored } from "@/lib/hooks";
import { portraitImage } from "@/lib/portrait";
import {
  KEY,
  SHADES,
  describe,
  differs,
  shadeOf,
  useScene,
  useShade,
  type Condition,
  type Shade,
  type Test,
} from "@/lib/scene";
import { useDocked, useZell, type Theme } from "@/lib/store";
import { RunBar } from "../RunBar";
import { Choices, PointerTip, Problem, Waiting } from "../ui";
import {
  STREETS,
  arc,
  atlasStyle,
  css,
  hsl,
  lines,
  nightSide,
  points,
} from "./style";

interface Look {
  base: "atlas" | "streets";
  globe: boolean;
  night: boolean;
}
/** Without a graphics card, every frame of the globe takes a few tenths of a second. */
function drawsSlowly() {
  const pen = document.createElement("canvas").getContext("webgl2");
  const info = pen?.getExtension("WEBGL_debug_renderer_info");
  const name = info ? pen!.getParameter(info.UNMASKED_RENDERER_WEBGL) : "";
  return /swiftshader|llvmpipe|software/i.test(String(name));
}
const LOOK: Look = {
  base: "atlas",
  globe: !drawsSlowly(),
  night: false,
};

/** Portraits and dots are drawn the first time the map needs them. */
function drawMark(map: maplibregl.Map, key: string) {
  const [kind, color, picked, id] = key.split("|");
  if (kind !== "face" && kind !== "dot") return;
  const side = kind === "face" ? 104 : 36;
  const canvas = Object.assign(document.createElement("canvas"), {
    width: side,
    height: side,
  });
  const pen = canvas.getContext("2d", { willReadFrequently: true })!;
  const middle = side / 2;
  const disc = (radius: number, fill: string) => {
    pen.beginPath();
    pen.arc(middle, middle, radius, 0, 7);
    pen.fillStyle = fill;
    pen.fill();
  };
  if (kind === "dot") {
    if (picked) disc(17, hsl("--primary"));
    disc(13, hsl("--card"));
    disc(10, css(color));
    map.addImage(key, pen.getImageData(0, 0, side, side), { pixelRatio: 2 });
    return;
  }
  map.addImage(key, pen.getImageData(0, 0, side, side), { pixelRatio: 2 });
  const image = new Image();
  image.onload = () => {
    if (picked) {
      disc(51, hsl("--primary"));
      disc(46, hsl("--card"));
    } else disc(44, hsl("--card"));
    disc(41, css(color));
    disc(36, hsl("--card"));
    pen.beginPath();
    pen.arc(middle, middle, 34, 0, 7);
    pen.clip();
    pen.drawImage(image, middle - 34, middle - 34, 68, 68);
    if (map.hasImage(key))
      map.updateImage(key, pen.getImageData(0, 0, side, side));
  };
  image.src = portraitImage(id, 96);
}

async function styleFor(look: Look, theme: Theme, year?: number) {
  let style: maplibregl.StyleSpecification;
  if (look.base === "streets") {
    const reply = await fetch(STREETS[theme === "light" ? "light" : "dark"]);
    if (!reply.ok) throw new Error("The street map didn’t load.");
    style = await reply.json();
  } else style = await atlasStyle(year);
  const nothing = points([]);
  return {
    ...style,
    projection: { type: look.globe ? "globe" : "mercator" },
    sources: {
      ...style.sources,
      moves: { type: "geojson", data: nothing },
      goals: { type: "geojson", data: nothing },
      people: { type: "geojson", data: nothing },
    },
    layers: [
      ...style.layers,
      {
        id: "moves",
        type: "line",
        source: "moves",
        layout: { "line-cap": "round" },
        paint: {
          "line-color": ["get", "color"],
          "line-width": ["case", ["get", "picked"], 3, 1.5],
          "line-opacity": ["case", ["get", "picked"], 1, 0.6],
        },
      },
      {
        id: "goals",
        type: "circle",
        source: "goals",
        paint: {
          "circle-radius": 5,
          "circle-color": hsl("--card"),
          "circle-stroke-color": ["get", "color"],
          "circle-stroke-width": 2,
        },
      },
      {
        id: "people",
        type: "symbol",
        source: "people",
        layout: {
          "icon-image": [
            "step",
            ["zoom"],
            ["get", "far"],
            4.5,
            ["get", "near"],
          ],
          "icon-offset": [
            "step",
            ["zoom"],
            ["get", "farAt"],
            4.5,
            ["get", "nearAt"],
          ],
          "icon-size": ["interpolate", ["linear"], ["zoom"], 1.5, 0.66, 5, 1],
          "icon-allow-overlap": true,
          "icon-ignore-placement": true,
          "symbol-sort-key": ["get", "order"],
        },
        paint: { "icon-opacity": ["get", "alpha"] },
      },
      // Above the portraits, which would otherwise hide where they are heading.
      {
        id: "goal-names",
        type: "symbol",
        source: "goals",
        layout: {
          "text-field": ["get", "name"],
          "text-font": ["Geist Variable"],
          "text-size": 13,
          "text-anchor": "bottom",
          "text-offset": [0, -0.7],
        },
        paint: {
          "text-color": hsl("--foreground"),
          "text-halo-color": hsl("--card"),
          "text-halo-width": 2,
        },
      },
    ],
  } as maplibregl.StyleSpecification;
}

/** People who share a place spread out around it, always in the same order. */
function spots(people: Agent[]) {
  const taken = new Map<string, number>();
  return new Map(
    people.map((p) => {
      const key = `${p.lat},${p.lon}`;
      const n = taken.get(key) ?? 0;
      taken.set(key, n + 1);
      return [
        p.id,
        [Math.sqrt(n) * Math.cos(n * 2.4), Math.sqrt(n) * Math.sin(n * 2.4)],
      ] as const;
    }),
  );
}

export default function MapView() {
  const { route, go, theme, run, cycle, rail, setRail, drawer, setDrawer } =
    useZell();
  const docked = useDocked();
  const phone = useMedia("(max-width: 767px), (max-height: 499px)");
  const { people, now, without, error, loading, retry } = useScene();
  const [look, setLook] = useStored<Look>("zell-map", LOOK);
  const [shade, setShade] = useShade(without);
  const [loaded, setLoaded] = useState(0);
  const [problem, setProblem] = useState("");
  const [hover, setHover] = useState<{
    id: string;
    x: number;
    y: number;
  } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map>();
  const pressed = useRef("");
  const framed = useRef("");

  const placed = useMemo(
    () => people.filter((p) => p.lat != null && p.lon != null),
    [people],
  );
  const latest = useRef({ placed, go });
  latest.current = { placed, go };

  const frame = useCallback((animate = true) => {
    const m = map.current;
    const all = latest.current.placed;
    const { clientWidth: w = 0, clientHeight: h = 0 } = m?.getContainer() ?? {};
    if (!m || !all.length || !w || !h) return;
    const move = { duration: animate && !still() ? 700 : 0 };
    const lons = all.map((p) => p.lon!);
    const lats = all.map((p) => p.lat!);
    const [west, east, south, north] = [
      Math.min(...lons),
      Math.max(...lons),
      Math.min(...lats),
      Math.max(...lats),
    ];
    if (east - west < 120) {
      const pad = Math.min(90, w / 6, h / 4);
      m.fitBounds(
        [
          [west, south],
          [east, north],
        ],
        { ...move, padding: pad, maxZoom: 5 },
      );
      return;
    }
    // Too wide for one side of the globe: show the whole of it, turned to where most people are.
    const [x, y] = [Math.cos, Math.sin].map((f) =>
      lons.reduce((sum, lon) => sum + f((lon * Math.PI) / 180), 0),
    );
    m.easeTo({
      ...move,
      center: [
        (Math.atan2(y, x) * 180) / Math.PI,
        Math.max(
          -35,
          Math.min(35, lats.reduce((a, b) => a + b, 0) / lats.length),
        ),
      ],
      zoom: Math.log2((0.84 * Math.min(w, h)) / 163),
    });
  }, []);

  // The map itself, once.
  useEffect(() => {
    let alive = true;
    void document.fonts
      .load("24px 'Geist Variable'")
      .catch(() => {})
      .then(() => {
        if (!alive || !box.current) return;
        try {
          const small = Math.min(
            box.current.clientWidth,
            box.current.clientHeight,
          );
          const m = new maplibregl.Map({
            container: box.current,
            style: { version: 8, sources: {}, layers: [] },
            center: [18, 22],
            zoom: Math.log2((0.84 * small) / 163),
            minZoom: 0,
            maxZoom: 14,
            pitchWithRotate: false,
            dragRotate: false,
            attributionControl: false,
          });
          m.touchZoomRotate.disableRotation();
          // The caption fills the bottom of a small screen.
          m.addControl(
            new maplibregl.AttributionControl({ compact: true }),
            small < 500 ? "top-left" : "bottom-right",
          );
          m.on("styleimagemissing", (e) => drawMark(m, e.id));
          m.on("mousemove", "people", (e) => {
            m.getCanvas().style.cursor = "pointer";
            setHover({
              id: e.features![0].properties.id,
              x: e.point.x,
              y: e.point.y,
            });
          });
          m.on("mouseleave", "people", () => {
            m.getCanvas().style.cursor = "";
            setHover(null);
          });
          m.on("click", "people", (e) => {
            pressed.current = e.features![0].properties.id;
            latest.current.go({ agent: pressed.current });
          });
          m.on("movestart", () => setHover(null));
          map.current = m;
          setLoaded(1);
        } catch {
          setProblem(
            "This browser can’t draw the map, because WebGL is off. The other views still work.",
          );
        }
      });
    return () => {
      alive = false;
      map.current?.remove();
      map.current = undefined;
    };
  }, []);

  // Its style follows the theme, and the age of the study.
  const old = (run?.year ?? 2000) < 1900;
  const { base, globe } = look;
  const made = loaded > 0;
  useEffect(() => {
    const m = map.current;
    if (!made || !m) return;
    let alive = true;
    styleFor({ ...LOOK, base, globe }, theme, old ? 1800 : 2000)
      .then((style) => {
        if (!alive) return;
        m.once("style.load", () => alive && setLoaded((n) => n + 1));
        m.setStyle(style, { diff: false });
        setProblem("");
      })
      .catch((e: Error) => alive && setProblem(e.message));
    return () => {
      alive = false;
    };
  }, [made, theme, base, globe, old]);

  useEffect(() => {
    const night = map.current?.getSource<maplibregl.GeoJSONSource>("night");
    if (!night) return;
    const draw = () => night.setData(look.night ? nightSide() : points([]));
    draw();
    const timer = setInterval(draw, 120000);
    return () => clearInterval(timer);
  }, [look.night, loaded]);

  // Who is where, and where they are heading.
  const at = useMemo(() => spots(placed), [placed]);
  useEffect(() => {
    const m = map.current;
    const source = (id: string) => m?.getSource<maplibregl.GeoJSONSource>(id);
    if (!m || !source("people")) return;
    const few = placed.length <= 150;
    source("people")!.setData(
      points(
        placed.map((p) => {
          const [c, o] = [now.get(p.id), without.get(p.id)];
          const color = shadeOf(shade, c, o);
          const picked = p.id === route.agent ? "1" : "";
          const apart = shade !== "change" || differs(c, o);
          const [x, y] = at.get(p.id)!;
          const face = `face|${color}|${picked}|${p.id}`;
          return {
            at: [p.lon!, p.lat!],
            props: {
              id: p.id,
              near: face,
              nearAt: [x * 22, y * 22],
              far: few ? face : `dot|${color}|${picked}`,
              farAt: few ? [x * 18, y * 18] : [x * 6, y * 6],
              order: picked ? 3 : c?.leaving || apart ? 2 : 1,
              alpha: picked || apart ? 1 : 0.4,
            },
          };
        }),
      ),
    );
    // Looking for the change, the ways people would have gone without it are drawn too.
    const going = placed.flatMap((p) => {
      const to = now.get(p.id)?.to;
      const would = shade === "change" ? without.get(p.id)?.to : null;
      const same = to && to.name === would?.name;
      return [
        ...(to ? [{ p, to, color: same ? "--mid" : "--changed" }] : []),
        ...(would && !same ? [{ p, to: would, color: "--unchanged" }] : []),
      ];
    });
    source("moves")!.setData(
      lines(
        going.map(({ p, to, color }) => ({
          path: arc([p.lon!, p.lat!], [to.lon, to.lat]),
          props: { picked: p.id === route.agent, color: css(color) },
        })),
      ),
    );
    const goals = new Map<string, typeof going>();
    for (const way of going)
      goals.set(way.to.name, [...(goals.get(way.to.name) ?? []), way]);
    source("goals")!.setData(
      points(
        [...goals.values()].map((ways) => ({
          at: [ways[0].to.lon, ways[0].to.lat],
          props: {
            name:
              ways.length > 1
                ? `${ways[0].to.name} (${ways.length})`
                : ways[0].to.name,
            color: css(
              ways.every((w) => w.color === ways[0].color)
                ? ways[0].color
                : "--mid",
            ),
          },
        })),
      ),
    );
  }, [placed, at, now, without, shade, route.agent, loaded]);

  // Show everyone when another run opens, and find a person picked elsewhere.
  const scope = `${run?.run_id ?? "today"}:${placed.length > 0}`;
  useEffect(() => {
    if (loaded < 2 || !placed.length || framed.current === scope) return;
    frame(framed.current !== "");
    framed.current = scope;
  }, [loaded, placed.length, scope, frame]);
  useEffect(() => {
    const m = map.current;
    const p = placed.find((a) => a.id === route.agent);
    if (!m || loaded < 2 || !p || pressed.current === p.id) return;
    m.easeTo({
      center: [p.lon!, p.lat!],
      zoom: Math.max(m.getZoom(), 3),
      duration: still() ? 0 : 700,
    });
  }, [route.agent, placed, loaded]);
  useEffect(() => {
    if (!route.agent) pressed.current = "";
  }, [route.agent]);

  const person = hover && people.find((p) => p.id === hover.id);
  const step = (by: number) =>
    map.current?.zoomTo(map.current.getZoom() + by, {
      duration: still() ? 0 : 250,
    });
  const listed = docked ? rail : drawer === "people";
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
      <div className="map">
        <div
          ref={box}
          className="map-canvas"
          aria-label="Map of everyone on screen. The People panel lists the same people."
          role="region"
        />
        {problem && (
          <div className="floating map-problem">
            <Problem text={problem} />
          </div>
        )}
        {loading && (
          <div className="floating map-problem">
            <Waiting>Placing people</Waiting>
          </div>
        )}
        {error && !people.length && (
          <div className="floating map-problem">
            <Problem text={error} retry={retry} />
          </div>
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
            onClick={() => step(1)}
          >
            <Plus />
          </button>
          <button
            type="button"
            className="tool"
            aria-label="Zoom out"
            title="Zoom out"
            onClick={() => step(-1)}
          >
            <Minus />
          </button>
          <button
            type="button"
            className="tool"
            aria-label="Show everyone"
            title="Show everyone"
            onClick={() => frame()}
          >
            <Focus />
          </button>
          <Popover.Root>
            <Popover.Trigger
              className="tool"
              aria-label="Map style"
              title="Map style"
            >
              <Layers />
            </Popover.Trigger>
            <Popover.Content
              className="floating p-4 w-64 space-y-4"
              side="left"
              align="start"
              sideOffset={8}
              collisionPadding={12}
            >
              <div>
                <span className="label">Map</span>
                <Choices
                  full
                  label="Map"
                  value={look.base}
                  options={[
                    ["atlas", "Atlas"],
                    ["streets", "Streets"],
                  ]}
                  onChange={(next) => setLook({ ...look, base: next })}
                />
                <p className="meta mt-1">
                  {look.base === "atlas"
                    ? "Drawn by ZELL. Works offline."
                    : "Loaded from CARTO, which sees where you look."}
                </p>
              </div>
              <Choices
                full
                label="Shape"
                value={look.globe ? "globe" : "flat"}
                options={[
                  ["globe", "Globe"],
                  ["flat", "Flat"],
                ]}
                onChange={(next) =>
                  setLook({ ...look, globe: next === "globe" })
                }
              />
              {look.base === "atlas" && (
                <label className="row">
                  <input
                    type="checkbox"
                    checked={look.night}
                    onChange={() => setLook({ ...look, night: !look.night })}
                  />
                  Where it’s night right now
                </label>
              )}
            </Popover.Content>
          </Popover.Root>
        </div>
        {run && !!cycle && (
          <Caption
            key={String(phone)}
            open={!phone}
            shade={shade}
            onShade={setShade}
            now={now}
            without={without}
          />
        )}
      </div>
    </div>
  );
}

/** What the cycle on screen shows, with the key to its colours. */
function Caption({
  open,
  shade,
  onShade,
  now,
  without,
}: {
  open: boolean;
  shade: Shade;
  onShade: (shade: Shade) => void;
  now: Map<string, Condition>;
  without: Map<string, Condition>;
}) {
  const { run, cycle } = useZell();
  const states = [...now.values()];
  const having = (test: Test) =>
    [...now].filter(([id, c]) => test(c, without.get(id))).length;
  const leaving = having((c) => c.leaving);
  const events = run!.schedule.filter((e) => e.cycle === cycle);
  const feelings = new Map<string, number>();
  for (const { emotion } of states)
    if (emotion) feelings.set(emotion, (feelings.get(emotion) ?? 0) + 1);
  const [common] = [...feelings].sort((a, b) => b[1] - a[1]);
  return (
    <details className="floating caption" open={open}>
      <summary>
        <span className="font-medium">{stepName(run, cycle)}:</span>
        <span className="text-muted-foreground">
          {" "}
          {shade === "change"
            ? `${having(differs)} of ${states.length} decide differently`
            : `${
                leaving
                  ? `${leaving} of ${states.length} leaving`
                  : "nobody leaving"
              }${common ? `, most often ${common[0]}` : ""}`}
        </span>
      </summary>
      <div className="space-y-3 pt-2">
        {events.map((e, i) => (
          <p key={i} className="caption-event">
            {e.event}
          </p>
        ))}
        {!events.length && (
          <p className="meta">
            Nothing new was announced this {stepWord(run)}.
          </p>
        )}
        <Choices
          full
          label="Colour people by"
          value={shade}
          options={SHADES.filter(([id]) => id !== "change" || without.size)}
          onChange={onShade}
        />
        <ul className="key">
          {KEY[shade].map(([label, color, test]) => (
            <li key={label}>
              <i style={{ background: `var(${color})` }} />
              {label}
              <span className="ml-auto tabular-nums">{having(test)}</span>
            </li>
          ))}
        </ul>
      </div>
    </details>
  );
}
