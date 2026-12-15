// The wallpaper picker's and the Wallpaper room's arithmetic — pure,
// Node-tested (tests/js/wallpaper-derive.test.mjs). No DOM. Its only imports
// are the app's own pure derive modules: the room's wall sorts and merges with
// the SAME helpers the collection page and couch shelves use, never a copy.
//
// The server (app/wallpaper.py) owns every decision about the picture: where
// each screen sits on the desk (`desk`, already in scaled units — a 4K panel
// at 150% and a 1440p panel at 100% come back the same size), which part of
// the art lands on each screen (`fit.box` / `span.box`, in the art's own
// pixels) and whether that is enlarged enough to look soft (`soft`). This file
// only turns those numbers into pixels on the dialog's little map, so the map
// is drawn to the same scale the wallpaper will be cut at.

import { sortCollectionGames } from "./collection-derive.js";
import { effectiveSecs, lastPlayedMax } from "./game-signals.js";
import { dedupeGames } from "./shelf-util.js";

/**
 * Fit the user's screens into a box of boxW x boxH px, keeping their real proportions
 * and arrangement, centred, with a `gap` of bezel between neighbours.
 * The bezel comes out of each screen at that screen's OWN proportions, so a
 * 16:9 panel stays 16:9 on the map however wide the gap: taking `gap` off the
 * width and the height alike drew the user's screens at 1.85:1 with the room's 26px
 * gap, and a preview cut for a 16:9 screen then lost its top and bottom.
 * (Side-by-side screens are `gap` apart; stacked ones a little less.)
 * @returns [{ id, left, top, width, height }] whole pixels
 */
export function screenMap(screens, boxW, boxH, gap = 10) {
  if (!screens?.length || boxW <= 0 || boxH <= 0) return [];
  const x0 = Math.min(...screens.map((s) => s.desk[0]));
  const y0 = Math.min(...screens.map((s) => s.desk[1]));
  const bw = Math.max(...screens.map((s) => s.desk[0] + s.desk[2])) - x0;
  const bh = Math.max(...screens.map((s) => s.desk[1] + s.desk[3])) - y0;
  const k = Math.min(boxW / bw, boxH / bh);
  const ox = (boxW - bw * k) / 2, oy = (boxH - bh * k) / 2;
  return screens.map((s) => {
    const [x, y, w, h] = s.desk;
    const W = w * k, H = h * k;
    const keep = Math.max(1, W - gap) / W;
    const width = Math.max(1, Math.round(W * keep));
    const height = Math.max(1, Math.round(H * keep));
    return { id: s.id, width, height,
             left: Math.round(ox + (x - x0) * k + (W - width) / 2),
             top: Math.round(oy + (y - y0) * k + (H - height) / 2) };
  });
}

/**
 * CSS background-size / -position that shows exactly `box` of the art in a
 * tile `tileW` px wide — the same cut the server will make, so the preview
 * is the wallpaper, not an approximation of it.
 */
export function artPreview(box, art, tileW) {
  const s = tileW / (box[2] - box[0]);
  const px = (v) => `${Math.round(v * 100) / 100}px`;
  return { size: `${px(art.w * s)} ${px(art.h * s)}`,
           position: `${px(-box[0] * s)} ${px(-box[1] * s)}` };
}

/** The short pill under a screen: "sharp", or how much it is blown up. */
export function qualityPill(fit) {
  if (!fit) return null;
  return fit.soft ? { text: `${fit.upscale.toFixed(1)}× upscale`, soft: true }
                  : { text: "sharp", soft: false };
}

/** The line under the map while a screen (or "across") is pointed at. */
export function hintText(screen, fit) {
  const size = `${screen.w} × ${screen.h}`;
  const how = fit.soft
    ? `enlarged ${fit.upscale.toFixed(1)}×, so it will look a little soft`
    : "the picture stays sharp";
  return `${screen.name} · ${size} · ${how}`;
}

/** The hint for one picture across every screen: the softest screen decides. */
export function spanHint(screens) {
  const worst = Math.max(...screens.map((s) => s.span?.upscale ?? 0));
  const soft = screens.some((s) => s.span?.soft);
  const n = screens.length === 2 ? "both screens" : `all ${screens.length} screens`;
  return `One picture across ${n}, cut to line up at the edges · ${soft
    ? `enlarged up to ${worst.toFixed(1)}×, so it will look a little soft`
    : "the picture stays sharp"}`;
}

/** What the toast says once it is done. `set` is the API's `set` list. */
export function doneTitle(title, set) {
  if (set.length > 1) {
    return `${title} is across ${set.length === 2 ? "both" : `all ${set.length}`} of your screens now`;
  }
  return `${title} is on your ${set[0].name} now`;
}

/** The toast's second line: a warning when something came out soft. */
export function doneBody(set) {
  const soft = set.filter((s) => s.soft);
  if (!soft.length) return "";
  const worst = Math.max(...soft.map((s) => s.upscale));
  return `The picture was enlarged ${worst.toFixed(1)}×, so it may look a little soft.`;
}

// ---- the Wallpaper room --------------------------------------

/**
 * How tall the room's desk map needs to be: the desk's own proportions at the
 * width there is, `pad` of drop ring round it, never taller than `maxH`. A map
 * taller than its screens would leave empty bands that look like drop zones.
 */
export function mapHeight(screens, boxW, maxH, pad = 0) {
  if (!screens?.length || boxW <= 0 || maxH <= 0) return 0;
  const x0 = Math.min(...screens.map((s) => s.desk[0]));
  const y0 = Math.min(...screens.map((s) => s.desk[1]));
  const bw = Math.max(...screens.map((s) => s.desk[0] + s.desk[2])) - x0;
  const bh = Math.max(...screens.map((s) => s.desk[1] + s.desk[3])) - y0;
  const room = Math.max(0, boxW - 2 * pad);
  return Math.round(Math.min(maxH, room * (bh / bw) + 2 * pad));
}

// The wall's filters, as the approved concept named them (most played,
// favourites, recent) plus everything. [key, label]
export const WALL_FILTERS = [
  ["played", "Most played"],
  ["favorites", "Favorites"],
  ["recent", "Recently played"],
  ["all", "All"],
];
const KEEP = {
  played: (g) => effectiveSecs(g) > 0,
  favorites: (g) => !!g.favorite,
  recent: (g) => !!lastPlayedMax(g),
  all: () => true,
};
// collection-derive's sort keys: one definition of "playtime" and "last
// played" (account hours included) for the whole app
const ORDER = { played: "playtime", favorites: "playtime",
                recent: "last_played", all: "title" };

/**
 * The games on the wall for one filter: only games with a picture (`art`, a
 * Map of id -> media path from /api/wallpaper/wall), sorted, and the same
 * game owned on two stores shown once (the higher-ranked copy wins).
 */
export function wallGames(games, art, filter) {
  const key = KEEP[filter] ? filter : "all";
  const list = (games || []).filter((g) => art?.has(g.id) && KEEP[key](g));
  return dedupeGames(sortCollectionGames(list, ORDER[key]));
}

/** How many tiles each filter would show — the chips print the counts. */
export function wallCounts(games, art) {
  return Object.fromEntries(WALL_FILTERS.map(([k]) => [k, wallGames(games, art, k).length]));
}

/** The filter the room opens on: most played, unless the user has played nothing
 *  orbit or a store has timed — then everything, never an empty wall. */
export function firstFilter(counts) {
  return counts?.played ? "played" : "all";
}

/** The line under a screen saying what it shows now (`now` from the API). */
export function nowLabel(now) {
  if (!now) return "Your own wallpaper";
  return now.title || "A game no longer in your library";
}

/**
 * Which picture on the wall is on which screen right now (qa30-wp-marks), from
 * the screens' own `now` (GET /api/wallpaper/screens) — no second source.
 * `screens` in the map's order, so "Screen 2" is the screen the room's
 * aria-labels call Screen 2. Returns Map(game id -> {label, tip}); a screen
 * showing the user's own picture, or a game since deleted, marks nothing.
 */
export function screenMarks(screens) {
  const list = screens || [];
  const on = new Map();                       // game id -> [screen index, ...]
  list.forEach((s, i) => {
    const id = s?.now?.game_id;
    if (id != null) on.set(id, [...(on.get(id) || []), i]);
  });
  const out = new Map();
  for (const [id, idx] of on) {
    const names = idx.map((i) => list[i].name);
    let label;
    if (list.length === 1) label = "On screen";
    else if (idx.length === list.length) label = list.length === 2 ? "Both" : "All screens";
    else if (idx.length === 1) label = `Screen ${idx[0] + 1}`;
    else label = `Screens ${idx.map((i) => i + 1).join(" + ")}`;
    const tip = list.length > 1 && idx.length === list.length
      ? (list.length === 2 ? "On both of your screens now" : "On all of your screens now")
      : `On ${names.join(" and ")} now`;
    out.set(id, { label, tip });
  }
  return out;
}

// The words a screen's sharpness gets in a list ("sharp" / "a little soft (1.6× upscale)").
const verdict = (fit) => (fit?.soft ? `a little soft (${qualityPill(fit).text})` : "sharp");

/** The "Set as wallpaper" list's lines, one per screen and, with more than one
 *  screen, one "across" line — the couch menu and the couch Wallpaper page both
 *  build their list from this (the server decides the picture; this only words
 *  it). `data` = GET /api/wallpaper/screens; `pick(screen)` and `span()` are the
 *  caller's actions. Returns `[{label, do}]`. */
export function screenLines(data, { pick, span }) {
  const screens = data?.screens || [];
  const many = screens.length > 1;
  return [
    ...screens.map((s, i) => ({
      label: `On screen ${i + 1} · ${s.name}${s.primary ? " (main)" : ""} · ${verdict(s.fit)}`,
      do: () => pick(s) })),
    ...(many ? [{
      label: `Across ${screens.length === 2 ? "both" : "all"} screens · ${
        verdict(screens.find((s) => s.span?.soft)?.span || screens[0].span)}`,
      do: () => span() }] : []),
  ];
}
