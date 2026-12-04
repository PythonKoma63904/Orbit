// Unit tests for app/web/js/store-derive.js (pure Store coming-soon ranking).
// Run directly: `node tests/js/store-derive.test.mjs`, or via pytest
// (test_store_derive_js.py). No imports, so load it straight off disk.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/store-derive.js"), "utf8");
const { rankUpcoming, genreCounts, genreKey, keyBeatsSale } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("genreCounts tallies a library's JSON genre arrays", () => {
  const games = [{ genres: '["RPG","Action"]' }, { genres: '["RPG"]' }, { genres: "bad" }];
  assert.deepEqual(genreCounts(games), { rpg: 2, action: 1 });
});

// ---- Steam's genre names are not IGDB's (derive audit F12) ----
// A library carries IGDB names ("Role-playing (RPG)", "Simulator", "Sport",
// "Turn-based strategy (TBS)") and the Store's upcoming games carry Steam's
// ("RPG", "Simulation", "Sports", "Strategy"). Matched as raw strings, a real
// library's two biggest genres never matched anything, so "Coming soon" was
// ranked by a taste that left out roughly half of that library.

t("genreKey folds the two vocabularies onto one key", () => {
  assert.equal(genreKey("RPG"), genreKey("Role-playing (RPG)"));
  assert.equal(genreKey("Simulation"), genreKey("Simulator"));
  assert.equal(genreKey("Sports"), genreKey("Sport"));
  assert.equal(genreKey("Strategy"), genreKey("Turn-based strategy (TBS)"));
  assert.equal(genreKey("Strategy"), genreKey("Real Time Strategy (RTS)"));
  assert.equal(genreKey("  role-playing  (rpg) "), genreKey("RPG"));    // case, spaces
  // …and it does not fold genres that are genuinely different
  assert.notEqual(genreKey("Action"), genreKey("Adventure"));
  assert.notEqual(genreKey("Racing"), genreKey("Sports"));
  assert.notEqual(genreKey("Simulation"), genreKey("Strategy"));
  assert.equal(genreKey(null), "");
});

t("genreCounts counts a game once per genre family, not once per spelling", () => {
  // a turn-based strategy game is tagged "Strategy" AND "Turn-based strategy
  // (TBS)" — one game, one vote for strategy
  const games = [{ genres: '["Strategy","Turn-based strategy (TBS)","Tactical"]' }];
  assert.deepEqual(genreCounts(games), { strategy: 1, tactical: 1 });
});

t("a Steam RPG is ranked by an IGDB 'Role-playing (RPG)' library", () => {
  const games = [
    ...Array(5).fill({ genres: '["Role-playing (RPG)"]' }),
    ...Array(3).fill({ genres: '["Adventure"]' }),
    ...Array(4).fill({ genres: '["Simulator"]' }),
  ];
  const up = [
    { name: "Adventure game", genres: ["Adventure"] },      // 3
    { name: "Farm sim", genres: ["Simulation"] },           // 4 — was 0 (no match)
    { name: "Fantasy RPG", genres: ["RPG"] },               // 5 — was 0 (no match)
    { name: "Puzzler", genres: ["Puzzle"] },                // 0
  ];
  const out = rankUpcoming(up, genreCounts(games));
  assert.deepEqual(out.map((g) => g.name),
                   ["Fantasy RPG", "Farm sim", "Adventure game", "Puzzler"]);
  // the reason names the genre the way STEAM spells it on that card
  assert.equal(out[0]._reason, "RPG");
  assert.equal(out[1]._reason, "Simulation");
});

// ---- a key price only beats a sale price in the SAME currency (derive F11) ----
t("keyBeatsSale compares like with like", () => {
  const key = (amount, currency = "EUR") => ({ amount, currency, url: "https://k" });
  assert.equal(keyBeatsSale(key(4.5), 499, "EUR"), true);
  assert.equal(keyBeatsSale(key(4.99), 499, "EUR"), false);       // equal is not "beats"
  assert.equal(keyBeatsSale(key(5.2), 499, "EUR"), false);
  // 4.50 USD is not cheaper than 4.99 EUR — it is not comparable at all
  assert.equal(keyBeatsSale(key(4.5, "USD"), 499, "EUR"), false);
  // unknown currency on either side keeps the old behaviour (compare the numbers)
  assert.equal(keyBeatsSale({ amount: 4.5, url: "https://k" }, 499, "EUR"), true);
  assert.equal(keyBeatsSale(key(4.5), 499, ""), true);
  // an UNKNOWN sale price (the card never learnt it): the key line is still news
  assert.equal(keyBeatsSale(key(4.5), NaN, "EUR"), true);
  assert.equal(keyBeatsSale(key(4.5), null, "EUR"), true);
  // …but a real 0 is a FREE game, and nothing beats free (S23a): the card used to
  // read 0 as "unknown" and grew a "key €0.00" chip on every free game
  assert.equal(keyBeatsSale(key(4.5), 0, "EUR"), false);
  assert.equal(keyBeatsSale(key(0), 0, "EUR"), false);
  // junk never shows a line
  assert.equal(keyBeatsSale(null, 499, "EUR"), false);
  assert.equal(keyBeatsSale({ amount: 4.5, currency: "EUR" }, 499, "EUR"), false);  // no url
  assert.equal(keyBeatsSale({ amount: NaN, url: "u" }, 499, "EUR"), false);
});

t("rankUpcoming orders by matched-genre weight, stable on ties", () => {
  const counts = { RPG: 5, Action: 1 };
  const up = [
    { name: "Z", genres: ["Action"] },
    { name: "Y", genres: ["RPG"] },
    { name: "X", genres: ["Puzzle"] },
    { name: "W", genres: ["RPG", "Action"] },
  ];
  const out = rankUpcoming(up, counts);
  assert.deepEqual(out.map((g) => g.name), ["W", "Y", "Z", "X"]);  // 6,5,1,0
  assert.equal(out[0]._reason, "RPG");        // strongest matching genre
  assert.equal(out[3]._reason, null);         // no match
});

t("rankUpcoming is safe on empty inputs", () => {
  assert.deepEqual(rankUpcoming(null, null), []);
  assert.deepEqual(rankUpcoming([{ name: "A" }], {}).map((g) => g.name), ["A"]);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall store-derive tests passed");
