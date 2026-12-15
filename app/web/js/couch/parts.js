// Couch's small shared parts: the facts a card or a header prints about a
// game, the card markup every page draws with, the blip, the error toast and
// the scroll helpers. Pure functions of their arguments — no couch state lives
// here, so a page and a shell can both import them without a second copy.
import { showToast } from "../toast.js";
import { icon } from "../icons.js";
import { pref } from "../couch-prefs.js";
import { mediaUrl, WIDTHS, focusOf, focusStyle } from "../game-art.js";
import { motionReduced } from "../theme.js";
import { controllerState, controllerLabel, controllerBadge } from "../controller.js";
import { esc, formatPlaytime } from "../text.js";
import { effectiveSecs } from "../game-signals.js";
import { getSteamUpdate } from "../api.js";
import { updateWaitingLabel } from "../steam-update-derive.js";

export function jsonList(s) { try { return JSON.parse(s || "[]"); } catch { return []; } }
export function year(g) { return g.release_date ? new Date(g.release_date).getFullYear() : null; }
// `multiplayer` is never falsy: its whole domain is lan|lan_online|online|none|
// unknown (`igdb.derive_multiplayer`). Two facts lines tested it for truth and
// for `!== "none"`, so all 99 single-player games and every "unknown"
// one were labelled Multiplayer. One question, one answer, every site.
const MULTIPLAYER = new Set(["lan", "lan_online", "online"]);
export const isMultiplayer = (g) => MULTIPLAYER.has(g.multiplayer);
// A couch error has to be readable from the sofa and must leave the pad alone.
// The desktop's appAlert does neither here: `.overlay` is the ladder's
// --z-modal (150) and `.fs2` is 500, so it opened UNDER couch mode — invisible
// on the TV, out of the pad's reach — while taking keyboard focus off `.fs2`,
// and then greeted the user on the desktop after they left. A toast sits on
// --z-toast (800), takes no focus, and goes by itself.
export function couchError(title, err) {
  showToast({ title, body: (err && err.message) || String(err || ""), icon: "alert", ttl: 9000 });
}
export function ratingLabel(g) {
  if (g.user_rating) return `★ ${g.user_rating}`;
  if (g.rating) return `★ ${(g.rating / 10).toFixed(1)}`;
  return null;
}
export function playtimeLabel(g) {
  const s = effectiveSecs(g);   // every source's hours, through game-signals
  if (!s) return null;
  return `${formatPlaytime(s)} played`;
}
export const STATUS_LABEL = { plan: "Plan to play", playing: "Playing", beaten: "Beaten",
  completed: "100%", abandoned: "Abandoned" };

export function gameGenres(g) {
  const out = [];
  for (const f of ["genres", "themes", "keywords"])
    for (const x of jsonList(g[f])) out.push(String(x).toLowerCase());
  return out;
}
// Most-common genre/style terms across the library (for the nav tabs).
export function topGenres(games, n) {
  const counts = new Map();
  for (const g of games) for (const x of new Set(gameGenres(g)))
    counts.set(x, (counts.get(x) || 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, n).map(([name]) => name);
}
export function titleCase(s) { return s.replace(/\b\w/g, (c) => c.toUpperCase()); }

// tiny WebAudio "blip" — off by default (settings display.couch.sounds)
let _actx = null;
export function blip(kind) {
  if (!pref("sounds")) return;
  try {
    _actx = _actx || new (window.AudioContext || window.webkitAudioContext)();
    const o = _actx.createOscillator(), g = _actx.createGain();
    o.type = "sine";
    o.frequency.value = kind === "back" ? 320 : kind === "select" ? 660 : 480;
    g.gain.value = 0.04;
    o.connect(g); g.connect(_actx.destination);
    o.start(); o.stop(_actx.currentTime + 0.06);
  } catch { /* audio unavailable — silent */ }
}

export const artOf = (g) => mediaUrl(g.background_path || g.cover_path,
                                    WIDTHS.hero) || null;
// where to anchor a crop of that same picture — the point the user chose, or ""
// (the stylesheet's own default) — game-art.js `focusOf`
export const posOf = (g) => focusOf(g, g.background_path || g.cover_path);
export const bgPos = (g) => focusStyle(g, g.background_path || g.cover_path,
                                       "background-position");

// B: the heart the pad can toggle. Top-RIGHT is the only free
// lane on a couch card — top-left is "Not installed", bottom-right is the
// controller badge, bottom is the caption — and it is the same lane the
// desktop poster puts its heart in.
export const favBadgeHTML = (g) => g.favorite
  ? `<span class="fs-fav-badge">${icon("heart", { fill: true, size: 15 })}</span>` : "";
export const favChipHTML = () =>
  `<span class="fs-fav-chip">${icon("heart", { fill: true, size: 14 })} Favorite</span>`;

export function cardHTML(g, focused) {
  const kbd = controllerState(g) === "none";
  return `<article class="fs-card${focused ? " focus" : ""}${kbd ? " kbd-only" : ""}"
        data-id="${g.id}">
      ${g.cover_path ? `<img loading="lazy" src="${mediaUrl(g.cover_path, WIDTHS.cover)}"
                         style="${focusStyle(g, g.cover_path)}" alt="">`
                     : `<div class="ph"><span>${esc(g.title)}</span></div>`}
      ${kbd ? `<div class="fs-kbd-dim"></div>
        <div class="fs-kbd-core" data-tip="${esc(controllerLabel("none"))}">${icon("gamepad", { size: 26 })}<span class="fs-kbd-slash"></span></div>`
            : controllerBadge(g)}
      ${g.installed ? "" : `<span class="fs-card-badge">Not installed</span>`}
      ${favBadgeHTML(g)}
      <div class="fs-card-cap"><span>${esc(g.title)}</span></div>
    </article>`;
}

// A collection card (cover key-art + name + count) — opens the collection.
export function collCardHTML(item, idx, focused) {
  return `<article class="fs-card wide fs-collcard${focused ? " focus" : ""}" data-coll="${idx}">
      ${item.cover ? `<img loading="lazy" src="${mediaUrl(item.cover, WIDTHS.cover)}" alt="">`
                   : `<div class="ph"><span>${esc(item.name)}</span></div>`}
      <div class="fs-coll-shade"></div>
      <div class="fs-coll-cap"><span>${esc(item.name)}</span><small>${item.games.length} games</small></div>
    </article>`;
}

// Wide 16:9 cinematic card (key art + logo/title overlay) for "feature" rows.
export function wideCardHTML(g, focused) {
  const kbd = controllerState(g) === "none";
  const art = mediaUrl(g.background_path || g.cover_path, WIDTHS.home)
    || null;
  const pos = focusStyle(g, g.background_path || g.cover_path);
  return `<article class="fs-card wide${focused ? " focus" : ""}${kbd ? " kbd-only" : ""}"
        data-id="${g.id}">
      ${art ? `<img loading="lazy" src="${art}" style="${pos}" alt="">`
            : `<div class="ph"><span>${esc(g.title)}</span></div>`}
      ${kbd ? `<div class="fs-kbd-dim"></div>
        <div class="fs-kbd-core" data-tip="${esc(controllerLabel("none"))}">${icon("gamepad", { size: 26 })}<span class="fs-kbd-slash"></span></div>`
            : controllerBadge(g)}
      ${g.installed ? "" : `<span class="fs-card-badge">Not installed</span>`}
      ${favBadgeHTML(g)}
      ${g.logo_path ? `<img class="fs-wide-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="${esc(g.title)}">`
                    : `<div class="fs-card-cap fs-wide-cap"><span>${esc(g.title)}</span></div>`}
    </article>`;
}

// The controller pill every game surface carries (hero, wall panel, overlay,
// game page), at the size that surface draws it.
export function ctrlPillHTML(g, size) {
  const cs = controllerState(g);
  return `<span class="fs-ctrlpill ctrl-${cs}">${icon(cs === "none" ? "keyboard" : "gamepad", { size })} ${esc(controllerLabel(cs))}</span>`;
}

// "Update waiting": the desktop chip's couch twin — a pill beside
// the controller pill, not a button (the pad's map is full, and Steam's
// downloads page is a desktop window). Asked after the screen paints, shown
// only while the same game is still on screen, and never when unsure.
export async function paintUpdatePill(scope, g, still) {
  if (g.provider !== "steam" || !g.installed) return;
  let label = null;
  try { label = updateWaitingLabel(await getSteamUpdate(g.id)); } catch { return; }
  const anchor = scope?.querySelector(".fs-ctrlpill");
  if (!label || !anchor?.isConnected || !still()) return;
  anchor.insertAdjacentHTML("afterend",
    `<span class="fs-ctrlpill fs-updpill">${icon("download", { size: 16 })} ${esc(label)}</span>`);
}

// Every scroll couch makes in code honours the in-app "Reduce motion" switch
// `behavior: "smooth"` is a JS option, so the stylesheet's reduced-
// motion rules could never reach it — nine call sites glided anyway.
export const scrollMode = () => (motionReduced() ? "auto" : "smooth");
// Horizontal-only: keep the focused card centered in its own row scroller.
// (Don't use scrollIntoView here — its block:"nearest" would also nudge the
// vertical shelves scroll and fight scrollShelf below.)
export function centerCardInRow(row, card) {
  if (!row || !card) return;
  const left = card.offsetLeft - (row.clientWidth - card.clientWidth) / 2;
  row.scrollTo({ left: Math.max(0, left), behavior: scrollMode() });
}
export const SHELF_ANCHOR = 14;   // scrollShelf's gap above the focused shelf
// Vertical: anchor the focused shelf to the TOP of the shelves area (like a
// console home — Big Picture / PS5). block:"nearest" did a minimal scroll that
// left the shelf ABOVE the focused one clipped to a thin caption sliver.
export function scrollShelf(stage, row) {
  const shelvesEl = stage.querySelector("#fs-shelves");
  const shelf = stage.querySelector(`.fs-row[data-row="${row}"]`)?.closest(".fs-shelf");
  if (!shelvesEl || !shelf) return;
  shelvesEl.scrollTo({ top: Math.max(0, shelf.offsetTop - SHELF_ANCHOR), behavior: scrollMode() });
}
// How many columns a grid of tiles has, by LAYOUT position (offsetTop), never
// getBoundingClientRect: the focused tile's scale/translate moves its visual
// top and used to corrupt the count (the "go right does nothing, then jumps 4
// right" wall-nav glitch). One copy for the wall, search, achievements and
// the genre grid.
export function layoutCols(nodes) {
  const tiles = [...nodes];
  if (tiles.length < 2) return 1;
  const top = tiles[0].offsetTop;
  let n = 0;
  for (const t of tiles) { if (t.offsetTop === top) n++; else break; }
  return Math.max(1, n);
}

// What a wall source needs from the couch context (couch-library-derive.wallSpec):
// the collections the couch loaded, and the saved views the desktop sidebar lists.
export const wallCtx = (c) => ({ collections: c.couchColls, views: c.nav?.views ?? [] });
