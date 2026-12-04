// "What can I get for €X?" (wave 3) — max-count haul over on-sale wishlist
// prices. Greedy-ascending is optimal for maximizing count (exchange
// argument); ties naturally resolve to the cheapest total.
import assert from "node:assert/strict";
import { pickHaul } from "../../app/web/js/budget.js";

const items = [
  { id: 3, title: "Pocket Comet", cents: 499 },
  { id: 5, title: "Clockwork Captain 2", cents: 1349 },
  { id: 6, title: "Lantern Drift", cents: 4999 },
];

// the typical case: €20 buys both small ones
{
  const r = pickHaul(items, 2000);
  assert.deepEqual(r.picked.map((i) => i.id), [3, 5]);
  assert.equal(r.totalCents, 1848);
  assert.equal(r.leftCents, 152);
}

// budget too small for anything
{
  const r = pickHaul(items, 100);
  assert.deepEqual(r.picked, []);
  assert.equal(r.leftCents, 100);
}

// everything fits
{
  const r = pickHaul(items, 100000);
  assert.equal(r.picked.length, 3);
}

// empty input + junk-safe
assert.deepEqual(pickHaul([], 500).picked, []);
assert.deepEqual(pickHaul(null, 500).picked, []);

console.log("budget.test.mjs ok");
