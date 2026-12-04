// Unit tests for app/web/js/games-cache.js (pure getGames de-dupe cache).
// Run: `node tests/js/games-cache.test.mjs`, or via pytest (test_games_cache_js.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/games-cache.js"), "utf8");
const { makeGamesCache } = await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  return fn().then(() => console.log("ok   -", name),
    (e) => { failed++; console.error("FAIL -", name, "\n  " + e.message); });
}

let clock = 0;
const fresh = () => makeGamesCache({ ttl: 1500, now: () => clock });

await t("two reads within TTL share ONE underlying fetch", async () => {
  clock = 0;
  let calls = 0;
  const c = fresh();
  const fetcher = () => { calls++; return Promise.resolve(["g"]); };
  const a = c.get(false, fetcher);
  const b = c.get(false, fetcher);          // concurrent, same key
  assert.equal(a, b);                        // same promise
  await a; await b;
  clock = 1400;
  await c.get(false, fetcher);               // still inside TTL
  assert.equal(calls, 1);
});

await t("TTL expiry refetches", async () => {
  clock = 0;
  let calls = 0;
  const c = fresh();
  const fetcher = () => { calls++; return Promise.resolve(["g"]); };
  await c.get(false, fetcher);
  clock = 1600;                              // past the 1500ms TTL
  await c.get(false, fetcher);
  assert.equal(calls, 2);
});

await t("bust() forces the next read to refetch", async () => {
  clock = 0;
  let calls = 0;
  const c = fresh();
  const fetcher = () => { calls++; return Promise.resolve(["g"]); };
  await c.get(false, fetcher);
  c.bust();
  await c.get(false, fetcher);
  assert.equal(calls, 2);
});

await t("hidden and visible are cached independently", async () => {
  clock = 0;
  let calls = 0;
  const c = fresh();
  const fetcher = () => { calls++; return Promise.resolve([]); };
  await c.get(false, fetcher);
  await c.get(true, fetcher);                // different key → separate fetch
  assert.equal(calls, 2);
});

await t("a rejected fetch is NOT cached (next read retries)", async () => {
  clock = 0;
  let calls = 0;
  const c = fresh();
  const fetcher = () => { calls++; return Promise.reject(new Error("net")); };
  await c.get(false, fetcher).catch(() => {});
  await c.get(false, fetcher).catch(() => {});
  assert.equal(calls, 2);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall games-cache tests passed");
