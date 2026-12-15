// Unit tests for app/web/js/wall-groups-derive.js — grouping the cover wall
// and the A–Z strip . Run: `node tests/js/wall-groups-derive.test.mjs`
// or via pytest (test_wall_groups_derive_js.py).
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const { groupTiles, releaseYear, letterOf, runStarts, nextRun, LETTERS,
        GROUP_BYS } = await import(pathToFileURL(
  join(here, "../../app/web/js/wall-groups-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const g = (id, more) => ({ id, title: `G${id}`, provider: "steam", installed: 0, ...more });
const ids = (grp) => grp.tiles.map((x) => x.id);

t("Nothing is not grouped at all — the approved wall stays the wall", () => {
  assert.equal(groupTiles([g(1)], "none"), null);
  assert.equal(groupTiles([g(1)], "bogus"), null);
  assert.deepEqual(GROUP_BYS, ["none", "year", "store", "installed"]);
});

t("Year is the RELEASE year, newest first, the unknown ones last", () => {
  const out = groupTiles([
    g(1, { release_date: "2019-01-23" }), g(2, { release_date: null }),
    g(3, { release_date: "2026-03-05" }), g(4, { release_date: "2019-11-02" }),
    g(5, { release_date: "garbage" }), g(6, { release_date: "2026" })], "year");
  assert.deepEqual(out.map((x) => x.label), ["2026", "2019", "Year unknown"]);
  assert.deepEqual(out.map(ids), [[3, 6], [1, 4], [2, 5]]);
  assert.equal(releaseYear({ release_date: "1998-10-29" }), "1998");
});

t("the sort decides the order INSIDE a group (tiles keep their order)", () => {
  const out = groupTiles([g(9, { installed: 1 }), g(2), g(5, { installed: 1 }), g(1)],
    "installed");
  assert.deepEqual(out.map((x) => x.label), ["Installed", "Not installed"]);
  assert.deepEqual(out.map(ids), [[9, 5], [2, 1]]);
});

t("Installed comes first even when the first tile is not installed", () => {
  const out = groupTiles([g(1), g(2, { installed: 1 })], "installed");
  assert.deepEqual(out.map((x) => x.key), ["yes", "no"]);
});

t("Store groups by the corner badge's store, named, A–Z — one tile, one group", () => {
  const names = { steam: "Steam", gog: "GOG", epic: "Epic Games", manual: "Added by you" };
  const out = groupTiles([
    g(1), g(2, { provider: "gog" }), g(3, { provider: "epic", _providers: ["epic", "steam"] }),
    g(4, { provider: "manual" })], "store", { storeLabel: (p) => names[p] });
  assert.deepEqual(out.map((x) => x.label), ["Added by you", "Epic Games", "GOG", "Steam"]);
  assert.deepEqual(out.map(ids), [[4], [3], [2], [1]]);
  assert.equal(out.flatMap(ids).length, 4, "a merged tile is never shown twice");
});

t("letters: accents dropped, digits and symbols are #", () => {
  assert.equal(letterOf("ōkami"), "O");
  assert.equal(letterOf("  witcher 3"), "W");
  assert.equal(letterOf("7 days to die"), "#");
  assert.equal(letterOf("!anyway"), "#");
  assert.equal(letterOf(""), "#");
  assert.equal(letterOf(null), "#");
  assert.equal(LETTERS.length, 27);
  assert.equal(LETTERS[0], "#");
});

t("a run starts at a new letter or at the top of a group", () => {
  const seq = [
    { letter: "A", group: "steam" }, { letter: "A", group: "steam" },
    { letter: "M", group: "steam" }, { letter: "A", group: "gog" },
    { letter: "M", group: "gog" }, { letter: "M", group: "gog" }];
  assert.deepEqual(runStarts(seq), [0, 2, 3, 4]);
  assert.deepEqual(runStarts([{ letter: "A" }, { letter: "A" }, { letter: "B" }]), [0, 2]);
});

t("a fresh press goes to the FIRST run of the letter, wherever the wall is", () => {
  const starts = [{ letter: "#", top: 0 }, { letter: "A", top: 300 },
                  { letter: "M", top: 900 }, { letter: "#", top: 5000 }];
  assert.equal(nextRun(starts, "M", 0).top, 900);
  assert.equal(nextRun(starts, "M", 2500).top, 900);    // below the Ms: back up to them
  assert.equal(nextRun(starts, "#", 2500).top, 0);      // digits at the top, not the tail
  assert.equal(nextRun(starts, "Z", 0), null);
});

t("pressing it again walks on to the next run, and wraps round", () => {
  const starts = [{ letter: "A", top: 0 }, { letter: "M", top: 900 },
                  { letter: "A", top: 2000 }, { letter: "M", top: 3000 }];
  assert.equal(nextRun(starts, "M", 900).top, 3000);    // parked on the first M
  assert.equal(nextRun(starts, "M", 3000).top, 900);    // …and round again
  assert.equal(nextRun(starts, "#", 900), null);
});

t("ungrouped there is one run per letter: pressing it again stays put", () => {
  const starts = [{ letter: "A", top: 0 }, { letter: "M", top: 900 }];
  assert.equal(nextRun(starts, "M", 900).top, 900);
});

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("all wall-groups-derive tests passed");
