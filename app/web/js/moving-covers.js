// Moving covers — Settings → Appearance → "Moving covers",
// OFF until the user turns it on (`display.moving_covers`), because it costs
// performance and file size.
//
// With it on, the cover under the pointer (the wall's posters, Home's cover
// cards) or the card focused in couch mode plays SteamGridDB's animated
// version, if it has one. The server decides everything about the file —
// fetched the first time it is asked for, 4 MB at most, a capped cache,
// "none" remembered (app/moving_covers.py); this module only decides WHEN a
// cover moves:
//   · after DWELL_MS on the same cover, so sweeping the pointer across the
//     wall asks for nothing and decodes nothing;
//   · never while orbit is asleep (idle.js), while a game is running
//     (taskbar.js's now-playing) or while motion is reduced;
//   · only one at a time, and the moving picture is GONE — removed from the
//     page, not hidden — the moment the cover is left. At rest the wall holds
//     no animated image at all, so it costs exactly what it did before.
// Banners stay still: a wide card is a banner, so only portrait covers match.
//
// The moving picture is a layer laid exactly over the still one, which stays
// in the page underneath: same box (the still's own layout box, in px), and
// the still's own object-fit/-position, transform and filter copied as they
// are at that moment — so a focus point set on the still (object-position),
// the wall's hover zoom and the not-installed grey all carry over, whatever
// rule or helper set them. Anything that fails is the still cover, silently.
//
// Listeners are bound ONCE, here at module level (the listener-per-render ban).
import { getMovingCover } from "./api.js";
import { isAsleep, onSleepChange } from "./idle.js";
import { nowPlayingId, onNowPlaying } from "./taskbar.js";
import { motionReduced } from "./theme.js";

export const DWELL_MS = 300;
const FADE_MS = 160;                 // the layer's opacity fade (moving-covers.css)
const POINTER_COVERS = ".poster[data-gid], .mini-poster[data-gid]:not(.wide)";
const COPIED = ["objectFit", "objectPosition", "transform", "transformOrigin",
  "filter", "borderRadius"];

let enabled = false;
let current = null;          // { card, still, gid, how, timer, layer }
// gid -> url, or null for the server's "none" — for this session, so a cover
// pointed at twice asks once. A "retry" (no answer yet) is never kept.
const known = new Map();

/** The switch, live (display-apply.js at boot, Settings on change). */
export function setMovingCovers(on) {
  enabled = on === true;
  if (!enabled) stop();
}

const canPlay = () => enabled && !isAsleep() && nowPlayingId() == null
  && !motionReduced();
const live = (cur) => cur === current && cur.card.isConnected && canPlay();

function layerFor(still, url) {
  const cs = getComputedStyle(still);
  const img = document.createElement("img");
  img.className = "moving-cover";
  img.alt = "";
  img.decoding = "async";
  img.draggable = false;
  Object.assign(img.style, {
    left: `${still.offsetLeft}px`, top: `${still.offsetTop}px`,
    width: `${still.offsetWidth}px`, height: `${still.offsetHeight}px`,
  });
  for (const p of COPIED) img.style[p] = cs[p];
  img.src = url;
  return img;
}

async function play(cur) {
  if (!live(cur)) return;
  let url = known.get(cur.gid);
  if (url === undefined) {
    let res;
    try { res = await getMovingCover(cur.gid); } catch { return; }
    if (res.url) known.set(cur.gid, res.url);
    else if (res.why === "none") known.set(cur.gid, null);
    url = res.url;
  }
  if (!url || !live(cur)) return;
  const layer = cur.layer = layerFor(cur.still, url);
  layer.addEventListener("load", () => {
    if (cur.layer === layer && live(cur)) layer.classList.add("on");
  }, { once: true });
  layer.addEventListener("error", () => {
    known.delete(cur.gid);           // evicted from the cache meanwhile: ask again
    layer.remove();
  }, { once: true });
  cur.still.after(layer);
}

function start(card, how) {
  if (current?.card === card) return;
  stop();
  if (!canPlay()) return;
  const still = card.querySelector(":scope > img:not(.moving-cover)");
  const gid = Number(card.dataset.gid ?? card.dataset.id);
  if (!still || !gid) return;        // a drawn fallback cover has nothing to move
  const cur = current = { card, still, gid, how, timer: 0, layer: null };
  cur.timer = setTimeout(() => play(cur), DWELL_MS);
}

/** Stop the moving cover, if one plays: it fades and leaves the page. */
export function stop() {
  const cur = current;
  current = null;
  if (!cur) return;
  clearTimeout(cur.timer);
  const layer = cur.layer;
  if (!layer) return;
  layer.classList.remove("on");
  setTimeout(() => layer.remove(), FADE_MS);
}

/** Couch mode: the card that has focus now, or null. Called on every focus
 *  paint (fullscreen.js renderActbar); the same card again is a no-op. */
export function focusCover(card) {
  if (!card) { if (current?.how === "couch") stop(); return; }
  if (enabled) start(card, "couch");
}

document.addEventListener("pointerover", (e) => {
  if (!enabled || e.pointerType === "touch") return;
  const card = e.target.closest?.(POINTER_COVERS);
  if (card) start(card, "pointer");
}, { passive: true });
document.addEventListener("pointerout", (e) => {
  const cur = current;
  if (cur?.how !== "pointer" || cur.card.contains(e.relatedTarget)) return;
  if (cur.card.contains(e.target)) stop();
}, { passive: true });
addEventListener("hashchange", () => stop());
onSleepChange((asleep) => { if (asleep) stop(); });
onNowPlaying((id) => { if (id != null) stop(); });

// for tests/test_ui_moving_covers.py only
export const _state = () => ({ enabled, gid: current?.gid ?? null,
  how: current?.how ?? null, known: Object.fromEntries(known) });
