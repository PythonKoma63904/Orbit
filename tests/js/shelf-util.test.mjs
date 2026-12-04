// Unit tests for app/web/js/shelf-util.js (pure couch shelf helpers).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/shelf-util.js"), "utf8");
const { dedupeGames, shuffleSeeded, attractSlides } = await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) { try { fn(); console.log("ok   -", name); } catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); } }

t("dedupe collapses same igdb_id (Skyward x4 -> 1)", () => {
  const list = [
    { id: 1, igdb_id: 100, title: "Skyward", provider: "steam" },
    { id: 2, igdb_id: 100, title: "Skyward: Realms Online", provider: "epic" },
    { id: 3, igdb_id: 100, title: "Skyward", provider: "gog" },
    { id: 4, igdb_id: 100, title: "Skyward", provider: "folder" },
    { id: 5, igdb_id: 200, title: "Clockwork Captain 2" },
  ];
  const out = dedupeGames(list);
  assert.equal(out.length, 2);
  assert.deepEqual(out.map((g) => g.id), [1, 5]);   // first occurrence kept, order preserved
});

t("dedupe falls back to normalized title when no igdb_id", () => {
  const out = dedupeGames([
    { id: 1, title: "Celeste" }, { id: 2, title: "celeste " }, { id: 3, title: "Hades" },
  ]);
  assert.equal(out.length, 2);
});

t("dedupe is safe on empty/undefined", () => {
  assert.deepEqual(dedupeGames(), []);
  assert.deepEqual(dedupeGames([]), []);
});

t("shuffleSeeded is deterministic for the same seed", () => {
  const list = [1, 2, 3, 4, 5, 6, 7, 8];
  assert.deepEqual(shuffleSeeded(list, "Action"), shuffleSeeded(list, "Action"));
});

t("shuffleSeeded differs for different seeds but keeps the same multiset", () => {
  const list = [1, 2, 3, 4, 5, 6, 7, 8];
  const a = shuffleSeeded(list, "Action");
  const b = shuffleSeeded(list, "Adventure");
  assert.notDeepEqual(a, b);                                  // de-mirrored
  assert.deepEqual([...a].sort((x, y) => x - y), list);       // no items lost/added
  assert.deepEqual([...b].sort((x, y) => x - y), list);
});

t("shuffleSeeded doesn't mutate the input", () => {
  const list = [1, 2, 3];
  shuffleSeeded(list, 7);
  assert.deepEqual(list, [1, 2, 3]);
});

t("attractSlides keeps only hero-art games, dedupes, caps, stays stable", () => {
  const games = [
    { title: "A", background_path: "b/a.png", logo_path: "l/a.png", igdb_id: 1 },
    { title: "A copy", background_path: "b/a2.png", igdb_id: 1 },   // dupe: dropped
    { title: "No art", igdb_id: 2 },                                 // dropped
    { title: "C", background_path: "b/c.png", igdb_id: 3 },
  ];
  const slides = attractSlides(games, "seed");
  assert.equal(slides.length, 2);
  assert.deepEqual(new Set(slides.map((s) => s.title)), new Set(["A", "C"]));
  assert.equal(slides.find((s) => s.title === "A").logo, "l/a.png");
  assert.equal(slides.find((s) => s.title === "C").logo, null);
  assert.deepEqual(attractSlides(games, "seed"), slides);            // stable
  const many = Array.from({ length: 60 }, (_, i) =>
    ({ title: String(i), background_path: "b", igdb_id: i }));
  assert.equal(attractSlides(many, "s").length, 40);                 // capped
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall shelf-util tests passed");
