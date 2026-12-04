// Which picture a game shows, and WHERE — pure, Node-tested
// (tests/js/game-art.test.mjs). No DOM, no imports, so the test loader can
// pull it off disk as a data: URL (mirrors looks.js / nav-folders.js).
//
// The requirement (knobs-artwork): a background may be wanted only on the
// game's own page, or for example only on its Home row.
// So a game's art is per SURFACE, not one picture used everywhere.
//
// The five surfaces, and what each is for:
//   hero  — the game's own page: the big banner behind the title
//   home  — a BIG Home row card: a wide crop, ~320px
//   card  — a SMALL Home row card: portrait, ~140px
//   cover — the library wall: box art, portrait
//   thumb — sidebar / list rows: a few pixels wide
//
// `home` and `card` are separate because exactly that was asked for (check-69):
// Home rows have big cards and small cards, and the only choice used to be
// between the big card and the game's page itself. A landscape still that reads well at
// 320px is often unusable cropped into a 140px portrait, which is the same
// complaint that split `hero` from `home` in the first place.
//
// `hero` and `home` both defaulted to `background_path`, which is exactly the
// complaint: one still has to work as a full-bleed banner AND as a 74px card.
// An override for one must not move the other.
//
// Overrides live in settings.json under `game_art` — keyed by game id, the
// same shape `collection_covers` / `folder_art` already use. Deliberately NOT
// a new database column: this is a preference about presentation, it belongs
// with the other art choices, and it costs no migration.

export const SURFACES = ["hero", "home", "card", "cover", "thumb"];

// How wide each surface is actually PAINTED, rounded up to a size worth
// caching. The originals are nothing like these: covers average 592 KB at
// 600x900, backgrounds 1.7 MB at 3840x1240, and logos run to 15113px wide for
// a picture drawn at 198px. Home alone pulled ~114 MB of art per launch, which
// the WebView then had to hold as ~705 MB of decoded bitmaps — 124 of its 125
// images were decoded at 2x or more the width they were painted at
// (measured 2026-08-26).
//
// Bumping one of these numbers is free: `/media/thumb/<w>/` resizes once and
// caches on disk, and Pillow only ever shrinks, so asking for more than the
// source has just returns the source's size.
export const WIDTHS = {
  // 1920, not 1600: a full-bleed banner on a 1920 screen paints the whole
  // width, and Stats then puts scale(1.08) on top of that — measured at
  // 1814px painted against 1600 fetched, which is visible softness.
  hero: 1920,     // full-bleed banner behind a game page / couch background
  home: 640,      // a big Home row card, ~320px on a 2x panel
  card: 320,      // a small Home row card, ~140px
  cover: 400,     // the library wall poster, ~180px
  thumb: 96,      // sidebar and list rows, a few dozen px
  logo: 480,      // key-art logos: drawn at ~200-300px, stored at up to 15113
  shot: 720,      // a screenshot thumbnail in a gallery strip
};

/**
 * The URL for a media path at the size it will be drawn.
 *
 * THE one place that builds a `/media/...` URL. Before this existed the app
 * had sixty-odd hand-written template strings, which is exactly why the
 * resizing endpoint shipped wired to a single screen and every other surface
 * kept asking for full-size originals.
 *
 * @param path  a `covers/12.png`-style media path, an https URL, or nothing
 * @param width one of WIDTHS; omit for the untouched original (the lightbox,
 *              a download, anything where the full picture IS the point)
 */
export function mediaUrl(path, width = 0) {
  if (!path) return "";
  const s = String(path);
  // Remote art (SteamGridDB, a store CDN) is not ours to resize — and it is
  // already served at a sane size.
  if (s.startsWith("http")) return s;
  const clean = s.replace(/^\/+/, "");
  return width ? `/media/thumb/${width}/${clean}` : `/media/${clean}`;
}

// What each surface falls back to when nothing has been chosen for it, in
// order. First non-empty wins.
const FALLBACK = {
  hero: ["background_path", "cover_path"],
  home: ["background_path", "cover_path"],
  card: ["cover_path", "background_path"],
  cover: ["cover_path", "background_path"],
  thumb: ["cover_path", "background_path"],
};

/**
 * Re-size a URL this module already built.
 *
 * For callers handed a finished `src` that need the same picture at a
 * different size — `extractAccent()` samples art into a 32x32 canvas, so
 * feeding it the 1600px hero downloads megabytes to read a postage stamp.
 * Leaves a remote URL alone.
 */
export function atWidth(url, width) {
  if (!url) return "";
  const s = String(url);
  if (s.startsWith("http")) return s;
  return mediaUrl(s.replace(/^\/?media\/(thumb\/\d+\/)?/, ""), width);
}

/**
 * The art path for one surface of one game.
 *
 * @param game      a game row (needs cover_path / background_path)
 * @param surface   one of SURFACES
 * @param overrides the whole `game_art` map from settings, or one game's entry
 * @returns a media path, an https URL, or "" when the game has no art at all
 */
export function artFor(game, surface, overrides = {}) {
  if (!game) return "";
  if (!SURFACES.includes(surface)) return "";
  const perGame = overrides && (overrides[game.id] || overrides[String(game.id)]);
  const chosen = perGame && perGame[surface];
  if (chosen) return chosen;
  for (const key of FALLBACK[surface]) {
    if (game[key]) return game[key];
  }
  return "";
}

/**
 * `artFor` as a src you can put in an <img>, sized for the surface asking.
 *
 * A chosen picture may be a local `media/…` path OR an https URL fetched from
 * the artwork site — `collection_covers` already stores both, so this handles
 * both rather than letting one of them render as a broken image.
 *
 * Pass `full` when the whole picture is the point (the lightbox): the surface
 * still decides WHICH image, but not how big.
 */
export function artSrc(game, surface, overrides = {}, full = false) {
  return mediaUrl(artFor(game, surface, overrides),
                  full ? 0 : WIDTHS[surface] || 0);
}

/**
 * Has this surface been chosen by hand, as opposed to falling back?
 * Drives the "Reset to automatic" affordance — a reset offered on a surface
 * nobody has touched is a button that does nothing.
 */
export function isCustom(game, surface, overrides = {}) {
  if (!game) return false;
  const perGame = overrides && (overrides[game.id] || overrides[String(game.id)]);
  return Boolean(perGame && perGame[surface]);
}

/**
 * A new `game_art` map with one surface set (or cleared, when `path` is falsy).
 * Never mutates the input, and drops a game's entry entirely once its last
 * override goes — so clearing everything leaves `{}` rather than a map of
 * empty objects that would grow forever.
 */
export function setArt(overrides, gameId, surface, path) {
  const next = { ...(overrides || {}) };
  const key = String(gameId);
  const entry = { ...(next[key] || next[gameId] || {}) };
  delete next[gameId];
  if (path) entry[surface] = path;
  else delete entry[surface];
  if (Object.keys(entry).length) next[key] = entry;
  else delete next[key];
  return next;
}

/** A picture on the artwork site (https://…) rather than a file under media/. */
export const isRemoteArt = (path) => /^https?:\/\//i.test(String(path || ""));

/**
 * Does any hand-picked choice still point at the artwork site?
 *
 * Choices used to be saved as SteamGridDB's URL. A remote picture TAINTS the
 * canvas `art-color.js` reads the page's colour wash from, and is blank offline
 * (V2-02), so a choice is now downloaded into media/ and saved as a local path.
 * This is the question the game page asks to find the ones saved the old way.
 */
export function hasRemoteArt(overrides = {}) {
  return chosenArt(overrides).some((c) => isRemoteArt(c.path));
}

/**
 * Every hand-picked choice, flattened for a list screen:
 * `[{gameId, surface, path}]`, stable order (game, then SURFACES order).
 */
export function chosenArt(overrides = {}) {
  const out = [];
  for (const key of Object.keys(overrides || {})) {
    for (const surface of SURFACES) {
      const path = overrides[key] && overrides[key][surface];
      if (path) out.push({ gameId: Number(key), surface, path });
    }
  }
  return out;
}
