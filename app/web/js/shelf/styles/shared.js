// What the three Shelf styles share (Glide, Orbit, Spines): the cover markup,
// the per-element look (shade, lit ring, reflection) and the info block's meta
// line. Nothing here knows which style is drawing; no state, no timers.
//
// The element contract the engine relies on: a built cover carries the children
// `.shelf-shade`, `.shelf-lit` and (Glide only) `.shelf-refl`. The ENGINE binds
// and paints them (engine.js bindLook / paintLook) — a style never does.
import { esc, formatPlaytime, formatDate, firstSentence } from "../../text.js";
import { effectiveSecs, lastPlayedMax } from "../../game-signals.js";
import { providerLabel } from "../../labels.js";
import { artSrc, focusStyleFor, mediaUrl } from "../../game-art.js";
import { coverFallback } from "../../cover-fallback.js";

const DAY = 86400000;

export const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

/** The picture a cover shows: the library's own thumbnail, the saved crop's art. */
export function coverSrc(game, D) {
  return artSrc(game, "cover", D.art || {});
}

/** An <img> for the cover (focus point applied), or the drawn placeholder when the game has no art. */
export function coverHTML(game, D, cls = "shelf-cover-img") {
  const src = coverSrc(game, D);
  if (!src) return coverFallback(game.title, providerLabel(game.provider), "poster-art shelf-nocover");
  const pos = focusStyleFor(game, "cover", D.art || {});
  return `<img class="${cls}" src="${esc(src)}" alt="" decoding="async" draggable="false"${pos ? ` style="${pos}"` : ""}>`;
}

/** The logo (through the media helper) when the game has one, else the title in esc(). */
export function logoOrTitle(game, imgStyle = "", titleCls = "shelf-ttl") {
  const logo = game.logo ? mediaUrl(game.logo) : "";
  return logo
    ? `<img class="shelf-logo" src="${esc(logo)}" alt="" style="${imgStyle}">`
    : `<div class="${titleCls}">${esc(game.title)}</div>`;
}

const ago = (iso) => {
  if (!iso) return "Never";
  const days = Math.floor((Date.now() - Date.parse(iso)) / DAY);
  if (days < 1) return "Today";
  if (days < 2) return "Yesterday";
  if (days < 7) return `${days} days ago`;
  return formatDate(iso);
};

/** "<hours> played · Last played … · store" — the one meta line all three
 *  styles show. Only the fields a game HAS are drawn, joined by dots: a game
 *  with no hours read "Not played played", and one with no store label ended
 *  on a dot pointing at nothing. Never played at all → "Not played yet". */
export function metaHTML(game) {
  const hours = formatPlaytime(effectiveSecs(game));
  const last = lastPlayedMax(game);
  const store = providerLabel(game.provider);
  const parts = [
    hours && `<span><b>${esc(hours)}</b> played</span>`,
    last ? `<span>Last played ${esc(ago(last))}</span>` : !hours && "<span>Not played yet</span>",
    store && `<span class="shelf-store">${esc(store)}</span>`,
  ].filter(Boolean);
  return `<div class="shelf-meta">${parts.join('<i class="shelf-dot"></i>')}</div>`;
}

/** The opening sentence of a game's summary, escaped; "" when there is none. */
export function summaryHTML(game) {
  return game.summary ? `<div class="shelf-sum">${esc(firstSentence(game.summary))}</div>` : "";
}

