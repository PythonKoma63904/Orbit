// Unit tests for app/web/js/game-art.js (per-surface artwork — pure).
// `node tests/js/game-art.test.mjs`, or via pytest (test_game_art_js.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/game-art.js"), "utf8");
const { SURFACES, WIDTHS, mediaUrl, artFor, artSrc, isCustom, setArt,
        chosenArt, isRemoteArt, hasRemoteArt, focusOf, focusFor, focusPoint,
        focusStyle, focusStyleFor, pointAt, FOCUS_PRESETS, nudge, cropBox } =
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
  // A local file is served at the width the surface paints it;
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
  // 1920: a full-bleed banner on a 1920 screen paints the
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


// ---- which part of a picture shows ----
const F = { id: 9, cover_path: "covers/9.png", background_path: "backgrounds/9.jpg",
            art_focus: JSON.stringify({ "backgrounds/9.jpg": [72.5, 30],
                                        "backgrounds/9-hero.jpg": [10, 90] }) };

t("focusOf: the point the user dragged, as a CSS position", () => {
  assert.equal(focusOf(F, "backgrounds/9.jpg"), "72.5% 30%");
});

t("focusOf: a picture with no point says nothing, so the surface's own default stays", () => {
  assert.equal(focusOf(F, "covers/9.png"), "");
  assert.equal(focusOf({ id: 1, art_focus: null }, "covers/1.png"), "");
  assert.equal(focusOf(G, "covers/7.png"), "");
  assert.equal(focusOf(null, "covers/7.png"), "");
  assert.equal(focusOf(F, ""), "");
});

t("the point belongs to the PICTURE: every surface showing it gets the same one", () => {
  // hero and home both show background_path when nothing is chosen
  assert.equal(focusFor(F, "hero", {}), "72.5% 30%");
  assert.equal(focusFor(F, "home", {}), "72.5% 30%");
  // the cover is another picture: no point of its own
  assert.equal(focusFor(F, "cover", {}), "");
});

t("a picture chosen for ONE place keeps its own point", () => {
  const o = setArt({}, 9, "hero", "backgrounds/9-hero.jpg");
  assert.equal(focusFor(F, "hero", o), "10% 90%");
  assert.equal(focusFor(F, "home", o), "72.5% 30%");
});

t("a leading slash on either side still finds the point", () => {
  assert.equal(focusOf(F, "/backgrounds/9.jpg"), "72.5% 30%");
});

t("junk in the column centres rather than throws", () => {
  assert.equal(focusOf({ art_focus: "{not json" }, "a.jpg"), "");
  assert.equal(focusOf({ art_focus: JSON.stringify({ "a.jpg": "50 50" }) }, "a.jpg"), "");
  assert.equal(focusOf({ art_focus: JSON.stringify({ "a.jpg": [1] }) }, "a.jpg"), "");
  assert.equal(focusOf({ art_focus: JSON.stringify({ "a.jpg": ["x", 2] }) }, "a.jpg"), "");
  // out of range is clamped, never a position off the picture
  assert.deepEqual(focusPoint({ art_focus: JSON.stringify({ "a.jpg": [-5, 140] }) }, "a.jpg"), [0, 100]);
});

t("an already-parsed map works too (a row built in the browser)", () => {
  assert.equal(focusOf({ art_focus: { "a.jpg": [1, 2] } }, "a.jpg"), "1% 2%");
});

t("focusStyle: a declaration for <img> or a backdrop — and NOTHING without a point", () => {
  assert.equal(focusStyle(F, "backgrounds/9.jpg"), "object-position:72.5% 30%");
  assert.equal(focusStyle(F, "backgrounds/9.jpg", "background-position"),
               "background-position:72.5% 30%");
  // an empty declaration would be harmless, but "object-position:" with no
  // value next to a real one is how a cascade bug hides — say nothing
  assert.equal(focusStyle(F, "covers/9.png"), "");
});


t("focusStyleFor pairs with artSrc: the surface decides the picture, the picture its point", () => {
  const o = setArt({}, 9, "hero", "backgrounds/9-hero.jpg");
  assert.equal(focusStyleFor(F, "hero", o), "object-position:10% 90%");
  assert.equal(focusStyleFor(F, "home", o, "background-position"),
               "background-position:72.5% 30%");
});

t("pointAt: the pointer in percent of the picture, pinned to its edges", () => {
  const rect = { left: 100, top: 50, width: 400, height: 200 };
  assert.deepEqual(pointAt(rect, 300, 150), [50, 50]);
  assert.deepEqual(pointAt(rect, 100, 50), [0, 0]);
  assert.deepEqual(pointAt(rect, 391, 99.9), [72.8, 25]);
  // dragged off the picture: the point stays ON it
  assert.deepEqual(pointAt(rect, -40, 900), [0, 100]);
  assert.deepEqual(pointAt({ width: 0, height: 0 }, 1, 1), [50, 50]);
});

t("presets move only the axis they name", () => {
  const P = Object.fromEntries(FOCUS_PRESETS);
  assert.deepEqual(P.Middle([10, 20]), [50, 50]);
  assert.deepEqual(P.Left([60, 20]), [0, 20]);
  assert.deepEqual(P.Right([60, 20]), [100, 20]);
  assert.deepEqual(P.Top([60, 20]), [60, 0]);
  assert.deepEqual(P.Bottom([60, 20]), [60, 100]);
});

t("nudge: arrows step 1%, Shift 5%, never past an edge", () => {
  assert.deepEqual(nudge([50, 50], "ArrowLeft"), [49, 50]);
  assert.deepEqual(nudge([50, 50], "ArrowDown", true), [50, 55]);
  assert.deepEqual(nudge([1, 99], "ArrowLeft", true), [0, 99]);
  assert.deepEqual(nudge([1, 99], "ArrowDown", true), [1, 100]);
  assert.deepEqual(nudge([3, 4], "Enter"), [3, 4]);
});

t("cropBox: a 3:1 banner in a 16:9 frame keeps 57% of its width, around the point", () => {
  // Cyberpunk's hero is 3840x1240; couch mode is 16:9
  const mid = cropBox(3840, 1240, 16, 9, [50, 50]);
  assert.equal(mid.width, 57.4);
  assert.equal(mid.height, 100);
  assert.equal(mid.left, 21.3);                 // the middle: equal loss each side
  assert.equal(cropBox(3840, 1240, 16, 9, [0, 50]).left, 0);
  assert.equal(cropBox(3840, 1240, 16, 9, [100, 50]).left, 42.6);
  // the point is always INSIDE the box it chooses
  for (const x of [0, 13, 50, 87.5, 100]) {
    const b = cropBox(3840, 1240, 16, 9, [x, 50]);
    assert.ok(b.left <= x + 0.1 && x <= b.left + b.width + 0.1, `x=${x}`);
  }
});

t("cropBox: a 2:3 cover in a 16:9 frame crops top-to-bottom instead", () => {
  const b = cropBox(600, 900, 16, 9, [50, 0]);
  assert.equal(b.width, 100);
  assert.equal(b.top, 0);
  assert.equal(b.height, 37.5);
  assert.equal(cropBox(600, 900, 16, 9, [50, 100]).top, 62.5);
  // same shape: nothing to crop
  assert.deepEqual(cropBox(600, 900, 2, 3, [10, 10]), { left: 0, top: 0, width: 100, height: 100 });
  assert.deepEqual(cropBox(0, 0, 16, 9), { left: 0, top: 0, width: 100, height: 100 });
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall game-art tests passed");
