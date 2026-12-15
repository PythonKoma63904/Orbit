// Unit tests for app/web/js/couch-nav-derive.js (every couch place, and the
// three shells' views of them). Run directly:
// `node tests/js/couch-nav-derive.test.mjs`, or via pytest
// (test_couch_nav_derive_js.py). nav-folders.js is inlined as a data: URL.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, existsSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const js = join(here, "../../app/web/js");
const read = (p) => readFileSync(join(js, p), "utf8");
const dataUrl = (s) => "data:text/javascript," + encodeURIComponent(s);
const N = await import(dataUrl(read("couch-nav-derive.js")
  .replace("./nav-folders.js", dataUrl(read("nav-folders.js")))));
// Today's couch lives in views/fullscreen.js until the carve-out moves
// it under js/couch/ — read both, so this guard survives the move.
const walk = (dir) => readdirSync(dir).flatMap((f) => {
  const p = join(dir, f);
  return statSync(p).isDirectory() ? walk(p) : p.endsWith(".js") ? [p] : [];
});
const couchSrc = [join(js, "views/fullscreen.js"),
  ...(existsSync(join(js, "couch")) ? walk(join(js, "couch")) : [])]
  .map((p) => readFileSync(p, "utf8")).join("\n");
const ICONS = new Set([...read("icons.js").matchAll(/^ {2}(\w+):/gm)].map((m) => m[1]));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const games = [
  { id: 1, provider: "steam", installed: true, favorite: true, completion_status: "playing" },
  { id: 2, provider: "steam", completion_status: "beaten" },
  { id: 3, provider: "epic", installed: true },
  { id: 4, provider: "folder:7", _providers: ["folder:7"] },
];
const full = {
  games, hiddenCount: 2,
  collections: [{ key: "user:1", name: "Couch co-op", count: 3 }, { key: "f:9", name: "Souls", count: 2 }],
  tags: [{ id: 5, name: "cozy", count: 1 }], views: [{ id: 8, name: "Short ones" }],
  wishlist: [{ last_price_cut: 40 }, { last_price_cut: 0 }], notices: 3, update: true,
  providerLabel: (p) => ({ steam: "Steam", epic: "Epic Games", "folder:7": "Emulators" })[p],
  isMine: (p) => p.startsWith("folder:"),
};
const sparse = { games: [] };
const ids = (list) => list.map((d) => d.id);
const flat = (sections) => sections.flatMap((s) => s.items.map((d) => d.id));

t("every projection reaches every destination (and none twice)", () => {
  for (const input of [full, sparse, { ...full, navPrefs: { store: false, stats: false, home: false } }]) {
    const d = N.destinations(input);
    const all = ids(d).sort();
    assert.equal(new Set(all).size, all.length, "a destination id is used twice");
    const rail = N.railItems(d).panel;
    const bands = N.bandGroups(d);
    const guide = N.guideSections(d);
    assert.deepEqual(flat(rail).sort(), all, "Rail's panel lost a place");
    assert.deepEqual(flat(bands).sort(), all, "Bands lost a place");
    assert.deepEqual(flat(guide).sort(), all, "Guide lost a place");
  }
});

t("every place a feature names is there", () => {
  const d = ids(N.destinations(full));
  for (const id of ["home", "wall:all", "wall:provider:steam", "wall:favorites", "backlog",
    "wall:finished", "collections", "wall:collection:user:1", "wall:tag:5", "wall:view:8",
    "wall:hidden", "wall:recent", "discover", "store", "wishlist", "stats", "achievements", "calendar",
    "storage", "wallpaper", "settings", "search", "notifications", "whatsnew"])
    assert.ok(d.includes(id), `no place for ${id}`);
});

t("a place hidden from the desktop sidebar is still a couch place, just off the rail", () => {
  const d = N.destinations({ ...full, navPrefs: { store: false, stats: false } });
  assert.ok(ids(d).includes("store") && ids(d).includes("stats"));
  const rail = ids(N.railItems(d).rail);
  assert.ok(!rail.includes("store") && !rail.includes("stats"));
  assert.ok(rail.includes("home") && rail.includes("settings") && rail.includes("search"));
});

t("stores come from the games, the user's own folders apart from the launchers", () => {
  const d = N.destinations(full);
  const steam = d.find((x) => x.id === "wall:provider:steam");
  assert.equal(steam.label, "Steam");
  assert.equal(steam.count, 2);
  assert.equal(steam.section, "launchers");
  assert.equal(d.find((x) => x.id === "wall:provider:folder:7").section, "folders");
  assert.deepEqual(d.filter((x) => x.section === "launchers").map((x) => x.label),
    ["Epic Games", "Steam"]);
});

t("counts follow the desktop sidebar; Hidden only shows when something is hidden", () => {
  const d = Object.fromEntries(N.destinations(full).map((x) => [x.id, x]));
  assert.equal(d["wall:all"].count, 4);
  assert.equal(d["wall:installed"].count, 2);
  assert.equal(d["wall:favorites"].count, 1);
  assert.equal(d.backlog.count, 1);
  assert.equal(d["wall:finished"].count, 1);
  assert.equal(d["wall:hidden"].count, 2);
  assert.ok(!ids(N.destinations({ ...full, hiddenCount: 0 })).includes("wall:hidden"));
});

t("walls name their source and kind; pages are their own kind", () => {
  for (const x of N.destinations(full)) {
    if (x.id.startsWith("wall:")) {
      assert.equal(x.kind, "wall");
      assert.equal(`wall:${x.source}`, x.id);
    } else assert.equal(x.kind, x.id);
  }
});

t("every place has a real icon, a known section and group", () => {
  const secs = N.SECTIONS.map((s) => s.id), grps = N.GROUPS.map((g) => g.id);
  for (const x of N.destinations(full)) {
    assert.ok(ICONS.has(x.icon), `${x.id}: icon "${x.icon}" is not in icons.js`);
    assert.ok(secs.includes(x.section), x.id);
    assert.ok(grps.includes(x.group), x.id);
  }
});

t("Bands: five groups in order, badged by what is new inside", () => {
  const b = N.bandGroups(N.destinations(full));
  assert.deepEqual(b.map((g) => g.label), ["Play", "Library", "Store", "You", "System"]);
  assert.equal(b.find((g) => g.id === "system").badge, 3);
  assert.equal(b.find((g) => g.id === "you").badge, null);
  assert.equal(N.bandGroups(N.destinations({ ...full, notices: 0 }))
    .find((g) => g.id === "system").badge, true);   // the update dot alone
});

t("Guide's live lines say something true", () => {
  const d = Object.fromEntries(N.destinations(full).map((x) => [x.id, x]));
  assert.equal(d.notifications.line, "3 new");
  assert.equal(d.wishlist.line, "1 on sale");
  assert.equal(d.whatsnew.line, "An update is ready");
  assert.equal(d["wall:all"].line, "4 games");
  assert.equal(d.backlog.line, "1 in the pile");
  const quiet = Object.fromEntries(N.destinations(sparse).map((x) => [x.id, x]));
  assert.equal(quiet.notifications.line, "All caught up");
  assert.equal(quiet.whatsnew.line, null);
  assert.equal(quiet["wall:all"].line, "0 games");
});

t("the tab ring is today's couch tabs, in today's order and words", () => {
  const ring = N.tabRing(["role-playing", "shooter"]);
  assert.deepEqual(ring.map((x) => x.label), ["Home", "Library", "Controller-ready",
    "Favorites", "Backlog", "Store", "Role-Playing", "Shooter"]);
  for (const x of ring.slice(0, 6))
    assert.ok(couchSrc.includes(`{ id: "${x.id}", label: "${x.label}"`),
      `today's couch tabs have no ${x.id} "${x.label}"`);
  assert.equal(ring[0].dest, "home");
  assert.equal(ring[6].dest, "wall:genre:role-playing");
});

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall couch-nav-derive tests passed");
