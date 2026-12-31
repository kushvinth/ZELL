/**
 * Illustrated identifiers. The drawing comes from the agent's ID alone, so it stays the
 * same across runs and views and says nothing about names, places or backgrounds.
 */
function seedOf(id: string) {
  let hash = 2166136261;
  for (let i = 0; i < id.length; i++)
    hash = Math.imul(hash ^ id.charCodeAt(i), 16777619);
  hash = Math.imul(hash ^ (hash >>> 16), 0x45d9f3b);
  return (hash ^ (hash >>> 16)) >>> 0;
}

const palettes = [
  ["#c8dbdc", "#2a5862"],
  ["#f0cdb1", "#873f35"],
  ["#d1d3e5", "#42446a"],
  ["#e8d59d", "#4a493b"],
  ["#c7d6b7", "#315445"],
  ["#e3c4c4", "#703e51"],
];
const tones = [
  "#ffd5af",
  "#e8a16d",
  "#be724d",
  "#985339",
  "#764332",
  "#f4b98d",
];
const hairColors =
  "#242129 #4b302e #24232a #803e29 #e3ba81 #52505a #251d1f #302831".split(" ");
const cuts = [
  "M21 49Q10 13 41 11Q60 0 77 18L73 31Q64 39 41 29L31 44L30 54Z",
  "M19 52Q6 31 19 23Q15 10 32 10Q41 -2 54 8Q70 1 74 16Q89 19 83 35Q83 46 74 47L71 32Q59 39 48 29Q46 39 33 36L30 54Z",
  "M17 61Q6 10 46 9Q87 6 80 57L74 62L70 34Q64 31 57 19Q52 34 30 43L26 62Z",
  "M19 49Q9 17 37 12Q60 3 76 21L78 32Q70 24 59 26L39 28L30 39L29 53Z",
  "M21 57Q5 14 40 13Q73 2 79 35L75 46L69 33Q51 41 37 31L30 52Z",
  "M20 53Q10 26 27 16Q41 4 66 11Q86 16 77 45L70 34L69 40L56 39L53 31L52 39L35 38L31 53Z",
  "M19 49Q9 22 29 14Q41 7 52 11Q67 14 74 28Q51 16 37 35L30 54Z",
  "M21 50Q3 19 27 15Q36 -2 55 11Q67 5 82 15Q78 36 49 31L36 29L30 52Z",
];
const ink = "#261f27";
const drawn = new Map<string, string>();

/** The inside of a 100 by 100 SVG. Built only from the constants above. */
export function drawPortrait(id: string): string {
  const known = drawn.get(id);
  if (known) return known;
  const seed = seedOf(id);
  const [paper, jacket] = palettes[seed % palettes.length];
  const skin = tones[(seed >>> 8) % tones.length];
  const hair = hairColors[(seed >>> 16) % hairColors.length];
  const cut = (seed >>> 20) % cuts.length;
  const glasses = (seed >>> 12) % 4 === 0;
  const beard = (seed >>> 24) % 5 === 0 && cut !== 5 && hair !== "#e3ba81";
  const path = (d: string, fill: string, more = "") =>
    `<path fill="${fill}" d="${d}" ${more}/>`;
  const art = [
    `<rect width="100" height="100" fill="${paper}"/>`,
    `<g${seed & 128 ? ' transform="translate(100 0) scale(-1 1)"' : ""}>`,
    cut === 2 || cut === 5
      ? path("M17 38Q13 64 8 74Q40 85 85 72L80 39Z", hair)
      : "",
    cut === 4 ? `<circle fill="${hair}" cx="30" cy="17" r="15"/>` : "",
    path("M1 102Q5 80 38 75H58Q90 81 96 102", jacket),
    path("M35 55H58V77Q51 91 32 77Z", skin),
    path("M34 62L58 69V78Q42 77 34 62", ink, 'opacity=".22"'),
    path(
      "M24 43Q22 15 52 15Q78 15 75 45L73 58Q70 77 54 74Q35 71 30 59Q18 60 17 49Q17 41 24 43",
      skin,
    ),
    path(cuts[cut], hair),
    path("M30 48C20 36 12 54 28 58", skin),
    `<path fill="none" stroke="${ink}" opacity=".4" stroke-width="2" stroke-linecap="round" d="M22 49Q25 47 27 53M56 48L60 56L55 57"/>`,
    beard ? path("M30 51L42 62Q55 59 71 61Q67 80 52 76Q33 74 30 51", hair) : "",
    `<g stroke="${ink}" stroke-linecap="round" fill="none">`,
    '<path d="M37 43Q42 40 48 42M62 42Q66 40 70 42" stroke-width="2.6"/>',
    '<path d="M44 48v2M66 48v2" stroke-width="3.6"/>',
    `<path d="${seed & 1 ? "M49 62Q55 68 62 62" : "M50 63Q56 65 61 62"}" stroke="${beard ? "#fff1d8" : ink}" stroke-width="2.4"/>`,
    glasses
      ? '<g stroke-width="2.6"><circle cx="43" cy="50" r="10"/><circle cx="67" cy="50" r="9"/><path d="M53 49Q56 47 58 49M33 49L26 46"/></g>'
      : "",
    "</g>",
    seed & 32
      ? path("M30 74L48 82L39 91L24 78M48 82L60 74L66 78L56 91Z", "#faf3e6")
      : `<path fill="none" stroke="${paper}" stroke-width="3" d="M29 78Q47 94 64 78"/>`,
    "</g>",
  ].join("");
  drawn.set(id, art);
  return art;
}

/** The same drawing as an image address, for the canvas and for postcards. */
export const portraitImage = (id: string, size = 96) =>
  `data:image/svg+xml,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 100 100">${drawPortrait(id)}</svg>`,
  )}`;
