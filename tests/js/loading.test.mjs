// Unit tests for app/web/js/loading.js (pure spinner + skeleton HTML builders).
// Run directly: `node tests/js/loading.test.mjs`, or via pytest
// (test_loading_js.py). loading.js is DOM-free (its one import, text.js, is
// too), so node imports it straight off disk.
import assert from "node:assert/strict";
import { spinner, loadingPane, errorPane, skeletonCards }
  from "../../app/web/js/loading.js";

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("spinner() is a single aria-hidden span with the spin class", () => {
  assert.equal(spinner(), '<span class="spin" aria-hidden="true"></span>');
});
t("spinner(extra) appends the extra class", () => {
  assert.equal(spinner("spin-lg"), '<span class="spin spin-lg" aria-hidden="true"></span>');
});
t("loadingPane shows the idling orbit mark and the (escaped) text", () => {
  // feedback round: "anything that loads should have … the app icon just
  // idling" — loadingPane carries the animated brand mark, not a bare ring
  const html = loadingPane("Loading the catalog…");
  assert.match(html, /class="load-pane"/);
  assert.match(html, /orbit-load/);
  assert.match(html, /Loading the catalog…/);
});
t("loadingPane escapes the text", () => {
  assert.match(loadingPane('<x>&"'), /&lt;x&gt;&amp;&quot;/);
});
t("loadingPane defaults to 'Loading…'", () => {
  assert.match(loadingPane(), /Loading…/);
});
t("errorPane replaces a loading pane that would otherwise spin forever (V2-12)", () => {
  // The router swallows a view's rejected promise, so a load that failed left
  // "Loading your wishlist…" on screen for good. The pane says what happened
  // and offers the one thing that can help.
  const html = errorPane("The wishlist did not load.");
  assert.match(html, /class="load-pane"/);
  assert.match(html, /The wishlist did not load\./);
  assert.match(html, /<button[^>]*data-retry[^>]*>Try again<\/button>/);
  assert.doesNotMatch(html, /orbit-load/, "no idling spinner on an error");
  assert.match(errorPane("x", "Retry now"), />Retry now</);
  assert.match(errorPane('<x>&"'), /&lt;x&gt;&amp;&quot;/, "escaped");
});
t("skeletonCards(n) yields n tiles of the variant", () => {
  const html = skeletonCards(3, "skel-deal");
  assert.equal((html.match(/class="skel skel-deal"/g) || []).length, 3);
  assert.equal((html.match(/aria-hidden="true"/g) || []).length, 3);
});
t("skeletonCards defaults to skel-deal", () => {
  assert.match(skeletonCards(1), /class="skel skel-deal"/);
});
t("skeletonCards(0) and negative are empty", () => {
  assert.equal(skeletonCards(0), "");
  assert.equal(skeletonCards(-4), "");
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall loading tests passed");
