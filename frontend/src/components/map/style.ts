/** ZELL's own atlas: drawn from files it ships, so the map works offline and calls nobody. */
import type { FeatureCollection } from "geojson";
import type { StyleSpecification } from "maplibre-gl";

export interface Atlas {
  land: number[][][][];
  borders: number[][][];
  /** [name, longitude, latitude, millions of people] */
  countries: [string, number, number, number][];
  cities: [string, number, number, number][];
}

let atlas: Promise<Atlas> | undefined;
export const loadAtlas = (): Promise<Atlas> =>
  (atlas ??= fetch("/atlas.json").then((reply) => {
    if (reply.ok) return reply.json();
    atlas = undefined;
    throw new Error("The atlas didn’t load.");
  }));

export const css = (name: string) =>
  getComputedStyle(document.documentElement).getPropertyValue(name).trim();
export const hsl = (name: string) => `hsl(${css(name).replace(/ /g, ", ")})`;

const collection = (
  features: FeatureCollection["features"],
): FeatureCollection => ({
  type: "FeatureCollection",
  features,
});
const shape = (geometry: object, properties: Record<string, unknown> = {}) =>
  ({
    type: "Feature",
    properties,
    geometry,
  }) as FeatureCollection["features"][number];
export const points = (
  rows: { at: [number, number]; props: Record<string, unknown> }[],
) =>
  collection(
    rows.map((r) => shape({ type: "Point", coordinates: r.at }, r.props)),
  );
export const lines = (
  rows: { path: [number, number][]; props: Record<string, unknown> }[],
) =>
  collection(
    rows.map((r) =>
      shape({ type: "LineString", coordinates: r.path }, r.props),
    ),
  );

const graticule = () => {
  const out: [number, number][][] = [];
  for (let lon = -180; lon < 180; lon += 15)
    out.push(Array.from({ length: 33 }, (_, i) => [lon, -80 + i * 5]));
  for (let lat = -75; lat <= 75; lat += 15)
    out.push(Array.from({ length: 73 }, (_, i) => [-180 + i * 5, lat]));
  return lines(out.map((path) => ({ path, props: {} })));
};

const labels = (rows: Atlas["cities"]) =>
  points(
    rows.map(([name, lon, lat, people]) => ({
      at: [lon, lat],
      props: { name, people },
    })),
  );

/** A study set in the age of paper maps gets paper. */
const paper = (year?: number) =>
  year != null &&
  year < 1900 &&
  !document.documentElement.classList.contains("dark")
    ? {
        sea: "#dfe3d3",
        land: "#efe2c2",
        coast: "#8b7650",
        frontier: "#cdb98c",
        graticule: "#cfd3bf",
        place: "#6b5731",
      }
    : null;

export async function atlasStyle(year?: number): Promise<StyleSpecification> {
  const data = await loadAtlas();
  const old = paper(year);
  const ink = (name: keyof NonNullable<typeof old>) =>
    old?.[name] ?? css(`--${name}`);
  return {
    version: 8,
    projection: { type: "globe" },
    sources: {
      graticule: { type: "geojson", data: graticule() },
      land: {
        type: "geojson",
        data: collection(
          data.land.map((coordinates) =>
            shape({ type: "Polygon", coordinates }),
          ),
        ),
        attribution: "Natural Earth, GeoNames",
      },
      borders: {
        type: "geojson",
        data: lines(
          data.borders.map((path) => ({
            path: path as [number, number][],
            props: {},
          })),
        ),
      },
      countries: { type: "geojson", data: labels(data.countries) },
      cities: { type: "geojson", data: labels(data.cities) },
      night: { type: "geojson", data: collection([]) },
    },
    layers: [
      {
        id: "sea",
        type: "background",
        paint: { "background-color": ink("sea") },
      },
      {
        id: "graticule",
        type: "line",
        source: "graticule",
        paint: { "line-color": ink("graticule"), "line-width": 1 },
      },
      {
        id: "land",
        type: "fill",
        source: "land",
        paint: { "fill-color": ink("land"), "fill-antialias": true },
      },
      {
        id: "borders",
        type: "line",
        source: "borders",
        paint: {
          "line-color": ink("frontier"),
          "line-width": ["interpolate", ["linear"], ["zoom"], 1, 0.6, 5, 1.4],
        },
      },
      {
        id: "coast",
        type: "line",
        source: "land",
        paint: {
          "line-color": ink("coast"),
          "line-width": ["interpolate", ["linear"], ["zoom"], 1, 0.6, 5, 1.4],
        },
      },
      {
        id: "night",
        type: "fill",
        source: "night",
        paint: { "fill-color": css("--night"), "fill-opacity": 0.22 },
      },
      {
        id: "country-names",
        type: "symbol",
        source: "countries",
        minzoom: 2.2,
        maxzoom: 6,
        layout: {
          "text-field": ["get", "name"],
          "text-font": ["Geist Variable"],
          "text-size": [
            "interpolate",
            ["linear"],
            ["get", "people"],
            1,
            11,
            200,
            14,
          ],
          "text-max-width": 7,
          "symbol-sort-key": ["-", ["get", "people"]],
        },
        paint: {
          "text-color": ink("place"),
          "text-halo-color": ink("land"),
          "text-halo-width": 1.4,
          "text-opacity": 0.8,
        },
      },
      {
        id: "city-names",
        type: "symbol",
        source: "cities",
        minzoom: 3.6,
        layout: {
          "text-field": ["get", "name"],
          "text-font": ["Geist Variable"],
          "text-size": 12,
          "text-anchor": "left",
          "text-offset": [0.6, 0],
          "text-max-width": 9,
          "symbol-sort-key": ["-", ["get", "people"]],
        },
        paint: {
          "text-color": ink("place"),
          "text-halo-color": ink("land"),
          "text-halo-width": 1.4,
        },
      },
    ],
  };
}

export const STREETS = {
  light: "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
  dark: "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
};

const RAD = Math.PI / 180;
/** The shorter way round the globe between two places. */
export function arc(
  from: [number, number],
  to: [number, number],
): [number, number][] {
  const [a, b] = [from, to].map(([lon, lat]) => [
    Math.cos(lat * RAD) * Math.cos(lon * RAD),
    Math.cos(lat * RAD) * Math.sin(lon * RAD),
    Math.sin(lat * RAD),
  ]);
  const angle = Math.acos(
    Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2])),
  );
  if (angle < 1e-6 || angle > 3.1415) return [from, to];
  const steps = Math.max(8, Math.ceil(angle / 0.03));
  const out: [number, number][] = [];
  for (let i = 0; i <= steps; i++) {
    const [p, q] = [
      Math.sin((1 - i / steps) * angle),
      Math.sin((i / steps) * angle),
    ].map((v) => v / Math.sin(angle));
    const [x, y, z] = [0, 1, 2].map((k) => p * a[k] + q * b[k]);
    let lon = Math.atan2(y, x) / RAD;
    // Keep the line whole where it crosses the date line.
    const last = out[out.length - 1]?.[0];
    if (last != null) lon += 360 * Math.round((last - lon) / 360);
    out.push([lon, Math.atan2(z, Math.hypot(x, y)) / RAD]);
  }
  return out;
}

/** The dark half of the Earth at a moment, from the sun’s position to within a degree. */
export function nightSide(at = new Date()): FeatureCollection {
  const days = at.getTime() / 86400000 - 10957.5;
  const g = (357.529 + 0.98560028 * days) * RAD;
  const q = 280.459 + 0.98564736 * days;
  const l = (q + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * RAD;
  const tilt = 23.439 * RAD;
  const declination = Math.asin(Math.sin(tilt) * Math.sin(l)) || 1e-4;
  const ascension = Math.atan2(Math.cos(tilt) * Math.sin(l), Math.cos(l)) / RAD;
  const sidereal = (18.697374558 + 24.06570982441908 * days) * 15;
  const sun = ((((ascension - sidereal) % 360) + 540) % 360) - 180;
  const edge: [number, number][] = [];
  for (let lon = -180; lon <= 180; lon += 3)
    edge.push([
      lon,
      Math.atan(-Math.cos((lon - sun) * RAD) / Math.tan(declination)) / RAD,
    ]);
  const pole = declination > 0 ? -85 : 85;
  return collection([
    shape({
      type: "Polygon",
      coordinates: [[[-180, pole], ...edge, [180, pole], [-180, pole]]],
    }),
  ]);
}
