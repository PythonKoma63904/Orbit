// Unit tests for app/web/js/wallpaper-derive.js (the picker's arithmetic).
// `node tests/js/wallpaper-derive.test.mjs`, or via pytest
// (test_wallpaper_derive_js.py).
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
// imported from disk, not as a data: URL — the room's wall half imports the
// app's own sort/merge helpers by relative path
const { screenMap, artPreview, qualityPill, hintText, spanHint, doneTitle, doneBody,
        mapHeight, WALL_FILTERS, wallGames, wallCounts, firstFilter, nowLabel,
        screenMarks, screenLines } =
  await import(pathToFileURL(join(here, "../../app/web/js/wallpaper-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

// a two-screen desk as /api/wallpaper/screens returns it (scaled units)
const BIG = { id: "big", name: "ACME 27Q OLED", w: 3840, h: 2160, desk: [0, 0, 2560, 1440],
              fit: { box: [818, 0, 3022, 1240], upscale: 1.74, soft: true },
              span: { box: [0, 80, 1920, 1160], upscale: 2.0, soft: true } };
const SIDE = { id: "side", name: "ACME 24G", w: 2560, h: 1440, desk: [2560, 0, 2560, 1440],
             fit: { box: [818, 0, 3022, 1240], upscale: 1.16, soft: false },
             span: { box: [1920, 80, 3840, 1160], upscale: 1.33, soft: true } };

t("two same-size screens are drawn the same size, side by side", () => {
  const [a, b] = screenMap([BIG, SIDE], 520, 180, 10);
  assert.equal(a.width, b.width);
  assert.equal(a.height, b.height);
  assert.equal(a.top, b.top);
  assert.ok(b.left >= a.left + a.width + 9, "a bezel gap between them");
});

t("the map keeps the desk's proportions and stays inside its box", () => {
  for (const [W, H] of [[520, 180], [300, 180], [900, 120]]) {
    const rects = screenMap([BIG, SIDE], W, H, 10);
    for (const r of rects) {
      assert.ok(r.left >= 0 && r.top >= 0, `${W}x${H}: off the top/left`);
      assert.ok(r.left + r.width <= W && r.top + r.height <= H, `${W}x${H}: off the box`);
      // a 16:9 screen stays 16:9 on the map, gap or no gap (rounding only)
      assert.ok(Math.abs(r.width / r.height - 16 / 9) < 0.03, `${W}x${H}: ${r.width}x${r.height}`);
    }
  }
});

t("a smaller screen is drawn smaller, and one above sits above", () => {
  const small = { id: "s", desk: [2560, 0, 1280, 720] };
  const top = { id: "t", desk: [0, -1440, 2560, 1440] };
  const r = Object.fromEntries(screenMap([BIG, small, top], 600, 300, 0).map((x) => [x.id, x]));
  assert.ok(Math.abs(r.s.width * 2 - r.big.width) <= 1);
  assert.ok(r.t.top + r.t.height <= r.big.top + 1);
});

t("a wide bezel gap does not squash a screen (the room's 26px gap)", () => {
  const [a, b] = screenMap([BIG, SIDE], 1400, 330, 26);
  assert.ok(Math.abs(a.width / a.height - 16 / 9) < 0.01, `${a.width}x${a.height}`);
  assert.ok(b.left - (a.left + a.width) >= 25, "the gap is really there");
});

t("no screens, no map", () => {
  assert.deepEqual(screenMap([], 500, 200), []);
  assert.deepEqual(screenMap(undefined, 500, 200), []);
});

t("the preview shows exactly the crop the server will make", () => {
  const art = { w: 3840, h: 1240 };
  const p = artPreview([1920, 80, 3840, 1160], art, 240);   // the SIDE's half of a span
  // 1920 art px into 240 tile px: an eighth; the art is 480 wide, shifted left 240
  assert.equal(p.size, "480px 155px");
  assert.equal(p.position, "-240px -10px");
});

t("the pill says sharp or names the upscale", () => {
  assert.deepEqual(qualityPill(SIDE.fit), { text: "sharp", soft: false });
  assert.deepEqual(qualityPill({ upscale: 3.48, soft: true }), { text: "3.5× upscale", soft: true });
  assert.equal(qualityPill(undefined), null);
});

t("the hint names the screen, its size and the honest verdict", () => {
  assert.equal(hintText(SIDE, SIDE.fit), "ACME 24G · 2560 × 1440 · the picture stays sharp");
  assert.match(hintText(BIG, { upscale: 3.48, soft: true }), /enlarged 3\.5×, so it will look a little soft/);
  assert.match(spanHint([BIG, SIDE]), /^One picture across both screens.*up to 2\.0×/);
});

t("the toast says where it went", () => {
  assert.equal(doneTitle("Terraria", [{ name: "ACME 24G" }]), "Terraria is on your ACME 24G now");
  assert.equal(doneTitle("Terraria", [{}, {}]), "Terraria is across both of your screens now");
  assert.equal(doneTitle("Terraria", [{}, {}, {}]), "Terraria is across all 3 of your screens now");
  assert.equal(doneBody([{ soft: false, upscale: 1.1 }]), "");
  assert.match(doneBody([{ soft: true, upscale: 3.48 }, { soft: true, upscale: 2 }]), /3\.5×/);
});

// ---- the Wallpaper room ----

t("the room's map is as tall as the desk is at that width, ring included", () => {
  // two 16:9 screens side by side are 32:9 — 1000px of map leaves 960 for them
  assert.equal(mapHeight([BIG, SIDE], 1000, 400, 20), Math.round(960 * 9 / 32 + 40));
  assert.equal(mapHeight([BIG, SIDE], 3000, 300, 20), 300, "never past its cap");
  assert.equal(mapHeight([], 1000, 300), 0);
});

const G = (id, extra = {}) => ({ id, title: `G${id}`, sort_title: `g${id}`, ...extra });
const LIB = [
  G(1, { total_playtime_secs: 3600, last_played_at: "2026-11-01T10:00:00" }),
  G(2, { account_playtime_secs: 90000, favorite: 1 }),           // Steam hours only
  G(3, { favorite: 1 }),
  G(4, { total_playtime_secs: 50, account_last_played_at: "2026-11-20T10:00:00" }),
  G(5, { total_playtime_secs: 99999 }),                          // no picture
  G(6, { igdb_id: 77, total_playtime_secs: 7200 }),
  G(7, { igdb_id: 77, total_playtime_secs: 10 }),                // same game, other store
];
const ART = new Map([[1, "a"], [2, "b"], [3, "c"], [4, "d"], [6, "e"], [7, "f"]]);
const ids = (list) => list.map((g) => g.id);

t("the wall only ever shows games with a picture", () => {
  for (const [k] of WALL_FILTERS) assert.ok(!ids(wallGames(LIB, ART, k)).includes(5), k);
  assert.deepEqual(wallGames(LIB, new Map(), "all"), []);
});

t("most played counts Steam hours too, and the top copy of a game wins", () => {
  assert.deepEqual(ids(wallGames(LIB, ART, "played")), [2, 6, 1, 4]);
});

t("favourites, recent and all each mean what the chip says", () => {
  assert.deepEqual(ids(wallGames(LIB, ART, "favorites")), [2, 3]);
  assert.deepEqual(ids(wallGames(LIB, ART, "recent")), [4, 1],
                   "account last-played counts, newest first");
  assert.deepEqual(ids(wallGames(LIB, ART, "all")), [1, 2, 3, 4, 6]);
  assert.deepEqual(ids(wallGames(LIB, ART, "nonsense")), [1, 2, 3, 4, 6]);
});

t("the chips' counts are the walls they open", () => {
  assert.deepEqual(wallCounts(LIB, ART), { played: 4, favorites: 2, recent: 2, all: 5 });
  assert.equal(firstFilter({ played: 4 }), "played");
  assert.equal(firstFilter({ played: 0, all: 9 }), "all", "never open on an empty wall");
});

t("each screen says what it shows now", () => {
  assert.equal(nowLabel(null), "Your own wallpaper");
  assert.equal(nowLabel({ game_id: 1, title: "Terraria" }), "Terraria");
  assert.equal(nowLabel({ game_id: null, title: null, file: "1-x.jpg" }),
               "A game no longer in your library");
});

t("screenMarks: which picture on the wall is on which screen right now", () => {
  const on = (id) => (id == null ? null : { game_id: id, title: "x", file: "f.jpg" });
  const desk = (...ids) => ids.map((id, i) => ({ id: `s${i}`, name: `Mon ${i + 1}`, now: on(id) }));
  // one game per screen
  let m = screenMarks(desk(7, 9));
  assert.deepEqual(m.get(7), { label: "Screen 1", tip: "On Mon 1 now" });
  assert.deepEqual(m.get(9), { label: "Screen 2", tip: "On Mon 2 now" });
  // the same game on both (a span, or set twice)
  m = screenMarks(desk(7, 7));
  assert.deepEqual(m.get(7), { label: "Both", tip: "On both of your screens now" });
  assert.equal(m.size, 1);
  // the user's own wallpaper on a screen, or a game since deleted: no mark
  m = screenMarks(desk(null, 9));
  assert.deepEqual([...m.keys()], [9]);
  assert.equal(screenMarks([{ id: "a", name: "A", now: { game_id: null, file: "x" } }]).size, 0);
  // one screen: there is no "1" to tell apart
  assert.deepEqual(screenMarks(desk(4)).get(4), { label: "On screen", tip: "On Mon 1 now" });
  // three screens
  m = screenMarks(desk(5, 6, 5));
  assert.deepEqual(m.get(5), { label: "Screens 1 + 3", tip: "On Mon 1 and Mon 3 now" });
  assert.equal(screenMarks(desk(5, 5, 5)).get(5).label, "All screens");
  assert.equal(screenMarks(null).size, 0);
});


// The "Set as wallpaper" lines, one per screen plus "across" when there are
// several — ONE list for the couch menu and the couch Wallpaper page.
{
  const one = { screens: [{ id: "a", name: "Panel", primary: true, fit: { soft: false } }] };
  const two = { screens: [
    { id: "a", name: "Left", primary: true, fit: { soft: false }, span: { soft: true, upscale: 1.6 } },
    { id: "b", name: "Right", primary: false, fit: { soft: false } }] };
  const picked = [], spanned = [];
  const lines1 = screenLines(one, { pick: (s) => picked.push(s.id), span: () => spanned.push(1) });
  assert.equal(lines1.length, 1, "one screen: no 'across' line");
  assert.match(lines1[0].label, /^On screen 1 · Panel \(main\) · sharp$/);
  lines1[0].do();
  assert.deepEqual(picked, ["a"]);
  const lines2 = screenLines(two, { pick: (s) => picked.push(s.id), span: () => spanned.push(2) });
  assert.equal(lines2.length, 3, "two screens: each, then across");
  assert.match(lines2[2].label, /^Across both screens · a little soft \(1\.6× upscale\)$/);
  lines2[2].do();
  assert.deepEqual(spanned, [2]);
}

if (failed) { console.error(`${failed} test(s) failed`); process.exit(1); }
console.log("all wallpaper-derive tests passed");
