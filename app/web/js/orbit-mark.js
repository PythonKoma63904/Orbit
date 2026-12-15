// The orbit mark — ONE drawing for every place the logo appears.
//
// The chosen drawing ("Two Rings"): today's mark
// tidied up.
// Its numbers, on a 100-unit box centred
// on 50,50:
//   outer ring  rx 40     ry 13.75  tilt 18°  stroke 2.8  far .26 → near .85
//   inner ring  rx 23.75  ry 8.75   tilt 18°  stroke 2.6  far .38 → near .95
//   core        r 5.6, a lit sphere (white → pale → the accent)
//   big planet  ø 9.6 on the outer ring, starts at 110°, 16 s a lap, backwards
//   small one   ø 6.8 on the inner ring, starts at −70°, 9 s a lap, backwards
// The far half of each ring is fainter than the near half (a gradient in the
// ring's own frame), and a planet on the far half passes BEHIND the core: each
// planet is drawn twice, once under the core and once over the near rings, and
// the two copies trade opacity at the ring's ends (motion.css `om-show-*`).
//
// Where it is drawn: the sidebar and the start-up screen (static copies in
// index.html for the first paint — `tests/test_orbit_mark.py` keeps them equal
// to this function), `orbitSpinner()` (loading.js), and every
// couch shell. The app icon (favicon.svg/.png/.ico, the tray, the taskbar,
// the exe, the installer) is the same drawing on the purple tile, `ICON`
// below, drawn by `tools/make_app_icon.py`.
//
// Motion is transform/opacity only, on the compositor: a
// planet is an HTML dot on a chain of nested transforms — tilt·squash·start ·
// turn · out to the ring · unturn · unstart·unsquash·untilt — so it rides the
// ellipse and stays round. The keyframes and periods live in motion.css; the
// structure in surfaces/orbit-mark.css; every length here.
//
// `busy` marks a LOADING mark (the spinner, the start-up screen): Settings →
// "orbit logo: Still" parks only the logos, a loading mark keeps moving
// because it means "working". Reduce motion stops both.

// The drawing, in the 100-unit box. Read by the tests; change it here only.
export const MARK = {
  tilt: 18,
  rings: [
    { rx: 40, ry: 13.75, w: 2.8, far: 0.26, near: 0.85 },
    { rx: 23.75, ry: 8.75, w: 2.6, far: 0.38, near: 0.95 },
  ],
  core: 5.6,
  planets: [
    { ring: 0, a0: 110, d: 9.6 },
    { ring: 1, a0: -70, d: 6.8 },
  ],
};

// The app icon, in a 64-unit box on the purple tile — the same drawing, white,
// with heavier lines; 24 and 16 px are a simplified drawing (one ring, one
// planet, the core). Strict JSON on purpose: tools/make_app_icon.py reads it
// straight out of this file, so the icon has no second copy of the numbers.
export const ICON = /* json */ {
  "tile": { "x": 3, "y": 3, "size": 58, "radius": 17,
            "stops": [[0, "#a78bfa"], [0.55, "#7c3aed"], [1, "#5b21b6"]],
            "shine": { "cx": 0.3, "cy": 0.22, "r": 0.9, "opacity": 0.34, "fade": 0.5 } },
  "full": { "tilt": 18, "core": 4,
            "rings": [{ "rx": 24.5, "ry": 8.6, "w": 2.8, "far": 0.5, "near": 1 },
                      { "rx": 14.6, "ry": 5.4, "w": 2.4, "far": 0.45, "near": 0.82 }],
            "planets": [{ "ring": 0, "a0": 110, "r": 3.2, "fill": "#ffffff" },
                        { "ring": 1, "a0": -70, "r": 2.3, "fill": "#efe8ff" }] },
  "mid": { "tilt": 18, "core": 4.6,
           "rings": [{ "rx": 24.5, "ry": 8.6, "w": 3.4, "far": 0.6, "near": 1 },
                     { "rx": 14.6, "ry": 5.4, "w": 3, "far": 0.55, "near": 0.9 }],
           "planets": [{ "ring": 0, "a0": 110, "r": 3.8, "fill": "#ffffff" },
                       { "ring": 1, "a0": -70, "r": 2.8, "fill": "#efe8ff" }] },
  "tiny": { "tilt": 26, "core": 4.6,
            "rings": [{ "rx": 24.5, "ry": 11, "w": 4.4, "far": 1, "near": 1 }],
            "planets": [{ "ring": 0, "a0": 118, "r": 5.6, "fill": "#ffffff" }] }
};

/** Which drawing an icon of `px` pixels wears: 16/24 tiny, 32 mid, else full. */
export const iconLevel = (px) => (px <= 24 ? "tiny" : px <= 32 ? "mid" : "full");

const n = (v) => +v.toFixed(6);
const len = (f) => `calc(var(--om-size) * ${n(f / 100)})`;

// One ring as its far (upper) and near (lower) halves, in the ring's frame.
const halves = ({ rx, ry }) => ({
  far: `M${n(50 - rx)} 50A${rx} ${ry} 0 0 1 ${n(50 + rx)} 50`,
  near: `M${n(50 + rx)} 50A${rx} ${ry} 0 0 1 ${n(50 - rx)} 50`,
});

function rings(u, side) {
  const defs = side === "far" ? `<defs>${MARK.rings.map((r, i) =>
    `<linearGradient id="${u}-r${i}" gradientUnits="userSpaceOnUse" x1="50" y1="${n(50 - r.ry)}" x2="50" y2="${n(50 + r.ry)}">`
    + `<stop offset="0" stop-color="currentColor" stop-opacity="${r.far}"/>`
    + `<stop offset="1" stop-color="currentColor" stop-opacity="${r.near}"/></linearGradient>`).join("")}</defs>` : "";
  // an SVG paint reference to this mark's own gradient — an id orbitMark()
  // made, never data, so it is spelled out rather than run through cssUrl()
  const paint = (i) => "url(#" + u + "-r" + i + ")";
  const paths = MARK.rings.map((r, i) =>
    `<path d="${halves(r)[side]}" stroke="${paint(i)}" stroke-width="${r.w}"/>`).join("");
  return `<svg class="om-l" viewBox="0 0 100 100" fill="none">${defs}`
    + `<g transform="rotate(${MARK.tilt} 50 50)">${paths}</g></svg>`;
}

// One copy of a planet: `far` sits under the core, `near` over the near rings.
function planet(p, i, side) {
  const { rx, ry } = MARK.rings[p.ring], sq = n(ry / rx), t = MARK.tilt;
  return `<span class="om-orb om-p${i + 1}" style="transform:rotate(${t}deg) scaleY(${sq}) rotate(${p.a0}deg)">`
    + `<span class="om-mv om-turn"><span style="transform:translateX(${len(rx)})">`
    + `<span class="om-mv om-unturn"><i class="om-mv om-pl om-${side}" style="width:${len(p.d)};height:${len(p.d)};`
    + `left:${len(-p.d / 2)};top:${len(-p.d / 2)};transform:rotate(${-p.a0}deg) scaleY(${n(1 / sq)}) rotate(${-t}deg)"></i>`
    + `</span></span></span></span>`;
}

let seq = 0;

/**
 * The mark as HTML. `size` in px (omit it and CSS sizes the mark through
 * `--om-size`, as the sidebar's clamp does); `cls` extra classes; `id` the
 * element id, also the prefix of its two gradients (index.html's copies pass
 * one, so their ids are fixed — a JS-made mark gets a fresh one per call);
 * `busy` = a loading mark, which keeps moving under "orbit logo: Still".
 */
export function orbitMark({ size = 0, cls = "", id = "", busy = false } = {}) {
  const u = id || `om${++seq}`;
  const c = MARK.core;
  const classes = ["orbit-mark", busy && "om-busy", cls].filter(Boolean).join(" ");
  return `<span${id ? ` id="${id}"` : ""} class="${classes}"${size ? ` style="--om-size:${size}px"` : ""} aria-hidden="true">`
    + rings(u, "far")
    + MARK.planets.map((p, i) => planet(p, i, "far")).join("")
    + `<i class="om-core" style="left:${n(50 - c)}%;top:${n(50 - c)}%;width:${n(2 * c)}%;height:${n(2 * c)}%"></i>`
    + rings(u, "near")
    + MARK.planets.map((p, i) => planet(p, i, "near")).join("")
    + `</span>`;
}
