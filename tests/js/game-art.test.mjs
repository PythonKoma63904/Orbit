// Unit tests for app/web/js/game-art.js (per-surface artwork — pure).
// `node tests/js/game-art.test.mjs`, or via pytest (test_game_art_js.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/game-art.js"), "utf8");
const { SURFACES, WIDTHS, mediaUrl, artFor, artSrc, isCustom, setArt,
        chosenArt, isRemoteArt, hasRemoteArt } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const G = { id: 7, cover_path: "covers/7.png", background_path: "backgrounds/7.jpg" };

t("five surfaces — big and small Home cards are separate ones", () => {
  // check-69: "on home row there a big cards and small cards you only
  // currently choose between big card and game card itself". A landscape still
  // that reads at 320px is often unusable cropped to a 140px portrait.
  assert.deepEqual(SURFACES, ["hero", "home", "card", "cover", "thumb"]);
});

t("the small Home card falls back to the COVER, not the background", () => {
  // it is portrait; defaulting it to a landscape still would crop badly and
  // recreate the very complaint this surface exists to answer
  assert.equal(artFor(G, "card", {}), "covers/7.png");
});

t("choosing a small-card picture moves neither the big card nor the page", () => {
  const o = setArt({}, 7, "card", "covers/special.png");
  assert.equal(artFor(G, "card", o), "covers/special.png");
  assert.equal(artFor(G, "home", o), "backgrounds/7.jpg");
  assert.equal(artFor(G, "hero", o), "backgrounds/7.jpg");
  assert.equal(artFor(G, "cover", o), "covers/7.png");
});

t("with no overrides each surface falls back sensibly", () => {
  assert.equal(artFor(G, "hero", {}), "backgrounds/7.jpg");
  assert.equal(artFor(G, "home", {}), "backgrounds/7.jpg");
  assert.equal(artFor(G, "cover", {}), "covers/7.png");
  assert.equal(artFor(G, "thumb", {}), "covers/7.png");
});

t("THE POINT: choosing a Home picture does not move the game page", () => {
  // the request — a different background on the Home row than on the game's page
  const o = setArt({}, 7, "home", "backgrounds/other.jpg");
  assert.equal(artFor(G, "home", o), "backgrounds/other.jpg");
  assert.equal(artFor(G, "hero", o), "backgrounds/7.jpg");   // untouched
  assert.equal(artFor(G, "cover", o), "covers/7.png");
});

t("a game with only a cover still fills every surface", () => {
  const bare = { id: 9, cover_path: "covers/9.png" };
  for (const s of SURFACES) assert.equal(artFor(bare, s, {}), "covers/9.png");
});

t("a game with no art at all returns empty, never undefined", () => {
  for (const s of SURFACES) assert.equal(artFor({ id: 3 }, s, {}), "");
  assert.equal(artFor(null, "hero", {}), "");
  assert.equal(artSrc({ id: 3 }, "hero", {}), "");
});

t("an unknown surface name returns empty rather than guessing", () => {
  assert.equal(artFor(G, "banner", {}), "");
});

t("numeric and string game ids both find the override", () => {
  // settings.json round-trips object keys as STRINGS; a game row's id is a
  // number. Reading only one of them silently loses every choice on reload.
  assert.equal(artFor(G, "home", { 7: { home: "a.jpg" } }), "a.jpg");
  assert.equal(artFor(G, "home", { "7": { home: "b.jpg" } }), "b.jpg");
});

t("artSrc handles a local path and a fetched https URL", () => {
  // A local file is served at the width the surface paints it (2026-08-26);
  // a fetched URL belongs to somebody else's CDN and is passed through whole.
  assert.equal(artSrc(G, "cover", {}), "/media/thumb/400/covers/7.png");
  const o = setArt({}, 7, "hero", "https://cdn2.steamgriddb.com/hero/x.png");
  assert.equal(artSrc(G, "hero", o), "https://cdn2.steamgriddb.com/hero/x.png");
});

t("isCustom only reports a surface actually chosen", () => {
  const o = setArt({}, 7, "home", "x.jpg");
  assert.equal(isCustom(G, "home", o), true);
  assert.equal(isCustom(G, "hero", o), false);
  assert.equal(isCustom(G, "home", {}), false);
});

t("setArt never mutates the map it was given", () => {
  const before = { 7: { home: "a.jpg" } };
  const after = setArt(before, 7, "hero", "b.jpg");
  assert.deepEqual(before, { 7: { home: "a.jpg" } });
  assert.equal(after["7"].hero, "b.jpg");
  assert.equal(after["7"].home, "a.jpg");
});

t("clearing the last override drops the game, not leaves an empty husk", () => {
  // otherwise settings.json grows a {} per game ever touched, forever
  let o = setArt({}, 7, "home", "a.jpg");
  o = setArt(o, 7, "home", "");
  assert.deepEqual(o, {});
});

t("clearing one surface keeps the others", () => {
  let o = setArt({}, 7, "home", "a.jpg");
  o = setArt(o, 7, "hero", "b.jpg");
  o = setArt(o, 7, "home", null);
  assert.deepEqual(o, { "7": { hero: "b.jpg" } });
});

t("setArt normalises a numeric key so one game cannot hold two entries", () => {
  let o = setArt({ 7: { home: "a.jpg" } }, 7, "hero", "b.jpg");
  assert.deepEqual(Object.keys(o), ["7"]);
  assert.deepEqual(o["7"], { home: "a.jpg", hero: "b.jpg" });
});

t("chosenArt flattens every choice in a stable order", () => {
  let o = setArt({}, 7, "cover", "c.png");
  o = setArt(o, 7, "hero", "h.jpg");
  o = setArt(o, 2, "home", "m.jpg");
  const list = chosenArt(o);
  assert.equal(list.length, 3);
  const seven = list.filter((x) => x.gameId === 7).map((x) => x.surface);
  assert.deepEqual(seven, ["hero", "cover"]);   // SURFACES order, not insertion
  assert.equal(typeof list[0].gameId, "number");
});

t("chosenArt on an empty map is an empty list", () => {
  assert.deepEqual(chosenArt({}), []);
  assert.deepEqual(chosenArt(), []);
});

// ---- mediaUrl: the ONE place a /media URL is built ------------------------

t("mediaUrl asks for the size the picture is actually painted at", () => {
  // The whole point: a 15113px logo drawn at 198px used to be sent whole.
  assert.equal(mediaUrl("logos/9.png", 480), "/media/thumb/480/logos/9.png");
  assert.equal(mediaUrl("covers/7.png", WIDTHS.cover),
               "/media/thumb/400/covers/7.png");
});

t("mediaUrl with no width is the untouched original", () => {
  // the lightbox, where the whole picture IS the point
  assert.equal(mediaUrl("covers/7.png"), "/media/covers/7.png");
  assert.equal(mediaUrl("covers/7.png", 0), "/media/covers/7.png");
});

t("mediaUrl never tries to resize somebody else's CDN", () => {
  const u = "https://cdn2.steamgriddb.com/hero/abc.jpg";
  assert.equal(mediaUrl(u, 640), u);
});

t("mediaUrl on nothing is an empty string, never '/media/undefined'", () => {
  assert.equal(mediaUrl(null, 400), "");
  assert.equal(mediaUrl(undefined), "");
  assert.equal(mediaUrl(""), "");
});

t("mediaUrl does not double the slash on an already-rooted path", () => {
  assert.equal(mediaUrl("/covers/7.png", 96), "/media/thumb/96/covers/7.png");
});

t("every surface has a width, and none of them is a full-size original", () => {
  for (const s of SURFACES) {
    assert.equal(typeof WIDTHS[s], "number", s + " has no painted width");
    assert.ok(WIDTHS[s] >= 32 && WIDTHS[s] <= 1920, s + " width out of range");
  }
  // a sidebar thumb must never be asked for at hero size
  assert.ok(WIDTHS.thumb < WIDTHS.cover);
  assert.ok(WIDTHS.cover < WIDTHS.home);
  assert.ok(WIDTHS.home < WIDTHS.hero);
});

t("artSrc sizes the picture for the surface that asked", () => {
  assert.equal(artSrc(G, "cover"), "/media/thumb/400/covers/7.png");
  // 1920 since 2026-09-08: a full-bleed banner on a 1920 screen paints the
  // whole width, and Stats scales it 8% larger again — 1600 measured as a
  // visibly soft 1814px paint (tests/test_ui_image_resolution.py).
  assert.equal(artSrc(G, "hero"), "/media/thumb/1920/backgrounds/7.jpg");
  assert.equal(artSrc(G, "thumb"), "/media/thumb/96/covers/7.png");
});

t("artSrc can still hand back the full picture when asked", () => {
  assert.equal(artSrc(G, "hero", {}, true), "/media/backgrounds/7.jpg");
});

t("artSrc keeps a remote override whole", () => {
  const o = { 7: { hero: "https://img.example/x.jpg" } };
  assert.equal(artSrc(G, "hero", o), "https://img.example/x.jpg");
});

// ---- a per-place choice that still points at the artwork site (V2-02) ----
// A remote URL taints the canvas `art-color.js` reads the page's colour from and
// is blank offline, so the game page moves every such choice onto disk once.
// This is the question it asks first: is there anything to move?

t("isRemoteArt: an artwork-site URL is remote, a media path is not", () => {
  assert.equal(isRemoteArt("https://cdn2.steamgriddb.com/hero/x.jpg"), true);
  assert.equal(isRemoteArt("HTTP://x/y.png"), true);
  assert.equal(isRemoteArt("backgrounds/30-hero.jpg"), false);
  assert.equal(isRemoteArt("/media/covers/7.png"), false);
  assert.equal(isRemoteArt(""), false);
  assert.equal(isRemoteArt(null), false);
});

t("hasRemoteArt: true while any game's choice is still a URL", () => {
  assert.equal(hasRemoteArt({}), false);
  assert.equal(hasRemoteArt(null), false);
  assert.equal(hasRemoteArt({ 7: { hero: "backgrounds/7-hero.jpg" } }), false);
  // a real-world settings shape: one game, two remote picks
  assert.equal(hasRemoteArt({ 30: { hero: "https://cdn2.steamgriddb.com/hero/a.jpg",
                                    home: "https://cdn2.steamgriddb.com/hero/b.jpg" } }), true);
  // one local, one remote — still something to move
  assert.equal(hasRemoteArt({ 7: { hero: "backgrounds/7-hero.jpg", home: "https://x/y.jpg" } }), true);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall game-art tests passed");
