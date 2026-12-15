// Unit tests for app/web/js/players-derive.js — "how many of you tonight?"
// Run directly: `node tests/js/players-derive.test.mjs`, or via pytest
// (test_players_derive_js.py). game-signals.js is inlined as a data: URL.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const read = (p) => readFileSync(join(here, p), "utf8");
const dataUrl = (s) => "data:text/javascript," + encodeURIComponent(s);
const sigUrl = dataUrl(read("../../app/web/js/game-signals.js"));
const P = await import(dataUrl(read("../../app/web/js/players-derive.js")
  .replace("./game-signals.js", sigUrl)));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const H = 3600;
// Realistic shapes, after the backfill (same_screen answered = asked).
const DRG = { id: 1, title: "Deep Rock Galactic", igdb_id: 1, coop: 1, multiplayer: "online",
  players_online: 4, players_local: null, same_screen: 0, total_playtime_secs: 90 * H };
const AWAY = { id: 2, title: "Tidewater Hollow", igdb_id: 2, coop: 1, multiplayer: "online",
  players_online: 2, players_local: 2, same_screen: 1, total_playtime_secs: 8 * H };
const BRAWL = { id: 3, title: "Skyforge Arena", igdb_id: 3, coop: 0, multiplayer: "online",
  players_online: 8, players_local: 8, same_screen: 1, account_playtime_secs: 300 * H };
const BG3 = { id: 4, title: "Baldur's Gate 3", igdb_id: 4, coop: 1, multiplayer: "online",
  players_online: null, players_local: null, same_screen: 0, total_playtime_secs: 200 * H };
const HOLLOW = { id: 5, title: "Hollow Knight", igdb_id: 5, coop: 0, multiplayer: "none",
  players_online: null, players_local: null, same_screen: 0 };
const TERRARIA = { id: 6, title: "Terraria", igdb_id: 6, coop: 1, multiplayer: "lan_online",
  players_online: 255, players_local: null, same_screen: 0, total_playtime_secs: 574 * H };
const UNASKED = { id: 7, title: "Not asked yet", igdb_id: 7, coop: 1, multiplayer: "online",
  players_online: null, players_local: null, same_screen: null };
const SPLIT = { id: 8, title: "Split Only", igdb_id: 8, coop: 1, multiplayer: "none",
  players_online: null, players_local: null, same_screen: 1 };
const ALL = [DRG, AWAY, BRAWL, BG3, HOLLOW, TERRARIA, UNASKED, SPLIT];

t("the most who can play is the bigger of online and one-PC", () => {
  assert.equal(P.maxPlayers(DRG), 4);
  assert.equal(P.maxPlayers(BRAWL), 8);
  assert.equal(P.maxPlayers(BG3), null);
  assert.equal(P.maxPlayers({ players_online: 1 }), null, "one is not a party");
});

t("the typed number beats IGDB's, and a typed 1 means a game for one", () => {
  assert.equal(P.maxPlayers({ ...BG3, players_typed: 4 }), 4);
  assert.equal(P.maxPlayers({ ...DRG, players_typed: 6 }), 6);
  assert.equal(P.maxPlayers({ ...DRG, players_typed: 1 }), 1);
  assert.equal(P.playersState({ ...DRG, players_typed: 1 }), "known");
  assert.equal(P.fitsPlayers({ ...DRG, players_typed: 1 }, 2), false);
});

t("multiplayer is asked by value, never for truth", () => {
  assert.equal(P.isMultiplayer(HOLLOW), false);
  assert.equal(P.isMultiplayer({ multiplayer: "unknown" }), false);
  assert.equal(P.isMultiplayer({ multiplayer: "none", same_screen: 1 }), true);
  assert.equal(P.isMultiplayer({ multiplayer: "lan" }), true);
});

t("the four states: known, the '?' the user types, not asked yet, and solo", () => {
  assert.equal(P.playersState(DRG), "known");
  assert.equal(P.playersState(BG3), "unknown");
  assert.equal(P.playersState(UNASKED), "pending",
    "a game the backfill will answer is not a '?' for the user to type");
  assert.equal(P.playersState(HOLLOW), "none");
  // an unmatched game can never be asked, so it is a '?' from the start
  assert.equal(P.playersState({ multiplayer: "online", igdb_id: null }), "unknown");
});

t("a chip answers yes only for a known number of at least n", () => {
  assert.equal(P.fitsPlayers(DRG, 4), true);
  assert.equal(P.fitsPlayers(DRG, 5), false);
  assert.equal(P.fitsPlayers(BG3, 2), false, "'?' is not 'yes'");
  assert.equal(P.fitsPlayers(TERRARIA, 9), true);
});

t("the Library facet's buckets", () => {
  assert.deepEqual(P.playerBuckets(DRG), ["2", "3", "4"]);
  assert.deepEqual(P.playerBuckets(BRAWL), ["2", "3", "4", "5"]);
  assert.deepEqual(P.playerBuckets(TERRARIA), ["2", "3", "4", "5", "9"]);
  assert.deepEqual(P.playerBuckets(BG3), ["unknown"]);
  assert.deepEqual(P.playerBuckets(UNASKED), []);
  assert.deepEqual(P.playerBuckets(HOLLOW), []);
});

t("Tonight, N of you: known fits only, most-played first", () => {
  assert.deepEqual(P.tonightGames(ALL, 4).map((g) => g.title),
    ["Terraria", "Skyforge Arena", "Deep Rock Galactic"]);
  assert.deepEqual(P.tonightGames(ALL, 9).map((g) => g.title), ["Terraria"]);
  assert.deepEqual(P.tonightGames(ALL, 0), [], "just me is no row");
});

t("the sofa row: one screen, enough seats for the pads in hand", () => {
  assert.deepEqual(P.sofaGames(ALL, 1), [], "one pad is no sofa");
  assert.deepEqual(P.sofaGames(ALL, 2).map((g) => g.title),
    ["Skyforge Arena", "Tidewater Hollow", "Split Only"]);
  assert.deepEqual(P.sofaGames(ALL, 3).map((g) => g.title), ["Skyforge Arena"],
    "a two-seat game and one with no number leave when a third pad comes");
  assert.deepEqual(P.sofaGames([{ ...AWAY, players_typed: 1 }], 2), [],
    "a game marked 'a game for one' stays off the sofa");
});

t("the labels", () => {
  assert.equal(P.playersLabel(DRG), "Up to 4 players");
  assert.equal(P.playersLabel(TERRARIA), "16+ players");
  assert.equal(P.playersLabel(BG3), "? players");
  assert.equal(P.playersLabel(HOLLOW), "");
  assert.equal(P.playersLabel(UNASKED), "", "the backfill answers it; no '?' yet");
  assert.equal(P.partyWords(4), "4");
  assert.equal(P.partyWords(5), "5–8");
  assert.equal(P.partyWords(9), "9 or more");
});

t("tonight lasts until the first 6 a.m. after it was picked", () => {
  const at = (d, h, m = 0) => new Date(2026, 11, d, h, m).getTime();
  const sat8pm = { n: 4, at: at(5, 20) };
  assert.equal(P.tonightCount(sat8pm, at(5, 23)), 4);
  assert.equal(P.tonightCount(sat8pm, at(6, 5, 59)), 4);
  assert.equal(P.tonightCount(sat8pm, at(6, 6)), 0, "gone at six");
  assert.equal(P.tonightCount(sat8pm, at(9, 20)), 0, "never a Tuesday surprise");
  const late = { n: 3, at: at(6, 2) };              // picked at 2 a.m.
  assert.equal(P.tonightCount(late, at(6, 5)), 3);
  assert.equal(P.tonightCount(late, at(6, 6)), 0);
  assert.equal(P.tonightCount({ n: 0, at: at(5, 20) }, at(5, 21)), 0);
  assert.equal(P.tonightCount(null, at(5, 21)), 0);
});

t("the menu cycles just me, 2, 3, 4, 5-8, 9+ and back", () => {
  const seen = [0];
  for (let i = 0; i < 6; i++) seen.push(P.nextParty(seen[seen.length - 1]));
  assert.deepEqual(seen, [0, 2, 3, 4, 5, 9, 0]);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall players-derive tests passed");
