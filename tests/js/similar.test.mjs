// "More like this — from your shelf" (wave 5).
import assert from "node:assert/strict";
import { similarShelf } from "../../app/web/js/similar.js";

const G = (id, genres, themes, kw = [], extra = {}) => ({
  id, title: `G${id}`, hidden: 0,
  genres: JSON.stringify(genres), themes: JSON.stringify(themes),
  keywords: JSON.stringify(kw), ...extra });

const factorio = G(1, ["Simulator", "Strategy"], ["Sandbox", "Science fiction"]);
const all = [
  factorio,
  G(2, ["Simulator"], ["Sandbox"]),                       // score 4 -> in
  G(3, ["Simulator", "Strategy"], [], [], { account_playtime_secs: 99 }), // 4, more played
  G(4, ["Shooter"], ["Horror"]),                          // 0 -> out
  G(5, ["Simulator"], [], []),                            // 2 -> out (< 3)
  G(6, ["Simulator"], ["Sandbox"], [], { hidden: 1 }),    // hidden -> out
];

{
  const out = similarShelf(factorio, all);
  assert.deepEqual(out.map((g) => g.id), [3, 2]);   // ties: playtime wins
}

// ties break on time spent — ALL of it (derive audit F10). The tie-break read the
// raw account_playtime_secs, so a game played 80 h in orbit itself (nothing
// synced from an account) lost every tie to a game with 99 seconds on Steam.
{
  const hours = (h) => h * 3600;
  const pool = [
    factorio,
    G(2, ["Simulator", "Strategy"], [], [], { total_playtime_secs: hours(80) }),   // 4, played in orbit
    G(3, ["Simulator", "Strategy"], [], [], { account_playtime_secs: 99 }),        // 4, a few seconds
    G(4, ["Simulator", "Strategy"], [], [], { account_playtime_secs: hours(200),
                                              total_playtime_secs: hours(10) }),   // 4, account wins (MAX)
  ];
  assert.deepEqual(similarShelf(factorio, pool).map((g) => g.id), [4, 2, 3]);
}

// junk-safe: bad JSON fields, empty library
assert.deepEqual(similarShelf(G(9, [], []), []), []);
assert.deepEqual(
  similarShelf({ id: 9, genres: "not-json" }, [{ id: 1, genres: "x" }]), []);

console.log("similar.test.mjs ok");
