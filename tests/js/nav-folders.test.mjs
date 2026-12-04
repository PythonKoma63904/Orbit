// Unit tests for app/web/js/nav-folders.js (pure sidebar-folder logic). Run
// directly: `node tests/js/nav-folders.test.mjs`, or via pytest
// (test_nav_folders_js.py). The module has no imports, so we load it straight
// off disk as a data: URL (mirrors home-order.test.mjs / text.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/nav-folders.js"), "utf8");
const { FOLDER_ORDER, folderForActive, isOpen, setOpen, autoOpen, frameItems } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("FOLDER_ORDER is the fixed group order under the frame (Smart removed, round 2)", () => {
  assert.deepEqual(FOLDER_ORDER,
    ["launchers", "folders", "collections", "tags", "saved_views", "hidden"]);
});

t("folderForActive maps an active view to the folder that owns it", () => {
  assert.equal(folderForActive({ kind: "provider", id: "steam" }), "launchers");
  assert.equal(folderForActive({ kind: "collection", key: "franchise:1" }), "collections");
  assert.equal(folderForActive({ kind: "tag", id: 3 }), "tags");
  assert.equal(folderForActive({ kind: "smart", id: "unplayed" }), null);
  assert.equal(folderForActive({ kind: "hidden" }), "hidden");
});

t("folderForActive splits the user's own sources into My folders (feedback round)", () => {
  const isMine = (id) => id === "manual" || id.startsWith("folder-");
  assert.equal(folderForActive({ kind: "provider", id: "manual" }, isMine), "folders");
  assert.equal(folderForActive({ kind: "provider", id: "folder-abc" }, isMine), "folders");
  assert.equal(folderForActive({ kind: "provider", id: "steam" }, isMine), "launchers");
});

t("folderForActive returns null for the frame / saved views", () => {
  for (const k of ["home", "all", "installed", "backlog", "favorite", "saved_view"])
    assert.equal(folderForActive({ kind: k }), null);
  assert.equal(folderForActive(undefined), null);
  assert.equal(folderForActive(null), null);
});

t("isOpen: open only when in the saved list", () => {
  assert.equal(isOpen(["tags", "smart"], "tags"), true);
  assert.equal(isOpen(["tags"], "smart"), false);
  assert.equal(isOpen([], "launchers"), false);
});

t("isOpen tolerates a non-array saved value", () => {
  assert.equal(isOpen(null, "tags"), false);
  assert.equal(isOpen(undefined, "tags"), false);
});

t("autoOpen seeds the active folder on a fresh navigation", () => {
  assert.deepEqual(autoOpen([], "launchers", null), ["launchers"]);
  assert.deepEqual(autoOpen(["tags"], "collections", "launchers"), ["tags", "collections"]);
});

t("autoOpen no-ops on a poll re-render (active folder unchanged) — same ref", () => {
  const saved = ["tags"];
  assert.equal(autoOpen(saved, "launchers", "launchers"), saved);   // same reference
});

t("autoOpen keeps a folder the user closed closed (absent + active unchanged)", () => {
  const saved = [];
  assert.equal(autoOpen(saved, "launchers", "launchers"), saved);   // stays collapsed
});

t("autoOpen no-ops with no active folder or when already open", () => {
  const saved = ["launchers"];
  assert.equal(autoOpen(saved, null, "launchers"), saved);
  assert.equal(autoOpen(saved, "launchers", "tags"), saved);        // already open → same ref
});

t("setOpen adds an id when opening, without mutating the input", () => {
  const before = ["tags"];
  const after = setOpen(before, "smart", true);
  assert.deepEqual(after, ["tags", "smart"]);
  assert.deepEqual(before, ["tags"]);            // unchanged
});

t("setOpen removes an id when closing (and de-dupes)", () => {
  assert.deepEqual(setOpen(["tags", "smart"], "tags", false), ["smart"]);
  assert.deepEqual(setOpen(["tags", "tags"], "tags", true), ["tags"]);
});

t("setOpen tolerates a non-array saved value", () => {
  assert.deepEqual(setOpen(null, "tags", true), ["tags"]);
  assert.deepEqual(setOpen(undefined, "tags", false), []);
});

const G = (over = {}) => ({ favorite: false, installed: false, completion_status: null, provider: "steam", ...over });

t("frameItems lists the frame in the fixed order (Store is a page row)", () => {
  const rows = frameItems({ games: [G(), G({ favorite: true, installed: true })], navPrefs: {} });
  assert.deepEqual(rows.map((r) => r.kind),
    ["home", "store", "all", "favorite", "installed", "backlog", "finished"]);
});

t("frameItems backlog uses the caller's pile count + layers icon when given", () => {
  const rows = frameItems({ games: [G()], navPrefs: {}, backlogCount: 7 });
  const by = Object.fromEntries(rows.map((r) => [r.kind, r]));
  assert.equal(by.backlog.count, 7);
  assert.equal(by.backlog.empty, false);
  assert.equal(by.backlog.icon, "layers");
  assert.equal(by.store.count, null);          // Store has no count
});

t("frameItems counts favorites / installed / backlog", () => {
  const games = [
    G({ favorite: true, installed: true }),
    G({ installed: true, completion_status: "playing" }),
    G({ completion_status: "plan" }),
  ];
  const by = Object.fromEntries(frameItems({ games, navPrefs: {} }).map((r) => [r.kind, r]));
  assert.equal(by.all.count, 3);
  assert.equal(by.favorite.count, 1);
  assert.equal(by.installed.count, 2);
  assert.equal(by.backlog.count, 2);          // plan + playing
});

t("frameItems marks a zero-count row empty (dimmed) but still present", () => {
  const rows = frameItems({ games: [G()], navPrefs: {} });   // no fav, not installed, no backlog
  const by = Object.fromEntries(rows.map((r) => [r.kind, r]));
  assert.equal(by.favorite.empty, true);
  assert.equal(by.installed.empty, true);
  assert.equal(by.backlog.empty, true);
  assert.equal(by.all.empty, false);          // 1 game
  assert.equal(by.home.count, null);          // Home has no count
});

t("frameItems honours Settings: favorites/backlog off are omitted entirely", () => {
  const rows = frameItems({ games: [G()], navPrefs: { favorites: false, backlog: false } });
  assert.deepEqual(rows.map((r) => r.kind),
                   ["home", "store", "all", "installed", "finished"]);
});

t("frameItems honours Settings: Store off omits the row", () => {
  // Store was the only frame row with no switch anywhere in the app — the one
  // page that shows games the user does NOT own (idea-hide-store).
  const rows = frameItems({ games: [G()], navPrefs: { store: false } });
  assert.ok(!rows.some((r) => r.kind === "store"));
  assert.deepEqual(rows.map((r) => r.kind),
                   ["home", "all", "favorite", "installed", "backlog", "finished"]);
});

t("frameItems: an absent nav pref still counts as ON", () => {
  // an old settings.json has no `store` key at all; it must not vanish
  const rows = frameItems({ games: [G()], navPrefs: {} });
  assert.ok(rows.some((r) => r.kind === "store"));
});

t("frameItems on an empty library still shows the frame (all dimmed)", () => {
  const rows = frameItems({ games: [], navPrefs: {} });
  const by = Object.fromEntries(rows.map((r) => [r.kind, r]));
  assert.equal(by.all.count, 0);
  assert.equal(by.all.empty, true);
});

t("Home can be switched off entirely (idea-no-home)", () => {
  // Every other frame row already had a switch; Home was permanent, so someone
  // who lives on the wall could not get rid of the start screen.
  const on = frameItems({ games: [G()], navPrefs: {} });
  assert.equal(on[0].kind, "home", "Home is still first when it is on");
  const off = frameItems({ games: [G()], navPrefs: { home: false } });
  assert.ok(!off.some((r) => r.kind === "home"), "Home row survived nav.home=false");
  // and switching it off must not take anything else with it
  assert.deepEqual(off.map((r) => r.kind), on.slice(1).map((r) => r.kind));
});

t("only an explicit false hides Home — undefined means show it", () => {
  // navPrefs arrives from settings that may predate the key entirely; a missing
  // key must never be read as "off" or an old settings.json loses its Home.
  for (const prefs of [{}, { home: true }, { home: undefined }]) {
    assert.equal(frameItems({ games: [G()], navPrefs: prefs })[0].kind, "home");
  }
});

// ---- w3-whats-left: the Finished row -------------------------------------
// The Backlog is what the user has NOT finished. What they HAVE finished had
// no place anywhere in the app — filters.js could express it with the
// `completion` facet the whole time and nothing ever pointed at it.

t("frameItems gives Finished its own frame row, directly after the Backlog", () => {
  const rows = frameItems({ games: [G()], navPrefs: {} });
  const kinds = rows.map((r) => r.kind);
  assert.ok(kinds.includes("finished"), "no Finished row in the frame");
  assert.equal(kinds.indexOf("finished"), kinds.indexOf("backlog") + 1,
    "Finished belongs beside the Backlog — they are two ends of one shelf");
  const by = Object.fromEntries(rows.map((r) => [r.kind, r]));
  assert.equal(by.finished.icon, "trophy");
  assert.equal(by.finished.label, "Finished");
});

t("Finished counts beaten + completed, and never abandoned", () => {
  // `abandoned` leaves the pile too, but "not for me" is not an achievement
  // and must never land on a wall of things the user finished.
  const games = [
    G({ completion_status: "beaten" }),
    G({ completion_status: "completed" }),
    G({ completion_status: "abandoned" }),
    G({ completion_status: "playing" }),
    G({}),
  ];
  const by = Object.fromEntries(
    frameItems({ games, navPrefs: {} }).map((r) => [r.kind, r]));
  assert.equal(by.finished.count, 2);
  assert.equal(by.finished.empty, false);
});

t("Finished prefers the caller's count (nav.js hands it pileCounts' number)", () => {
  const by = Object.fromEntries(frameItems({
    games: [G({ completion_status: "beaten" })], navPrefs: {}, finishedCount: 9,
  }).map((r) => [r.kind, r]));
  assert.equal(by.finished.count, 9);
});

t("a zero-count Finished row is dimmed, not gone", () => {
  const by = Object.fromEntries(
    frameItems({ games: [G()], navPrefs: {} }).map((r) => [r.kind, r]));
  assert.equal(by.finished.count, 0);
  assert.equal(by.finished.empty, true);
});

t("Finished honours its Settings switch, and an absent key means ON", () => {
  const off = frameItems({ games: [G()], navPrefs: { finished: false } });
  assert.ok(!off.some((r) => r.kind === "finished"));
  const absent = frameItems({ games: [G()], navPrefs: { store: false } });
  assert.ok(absent.some((r) => r.kind === "finished"));
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall nav-folders tests passed");
