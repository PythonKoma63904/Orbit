// Unit tests for app/web/js/orbit-mark.js — the one orbit mark.
// Run directly: `node tests/js/orbit-mark.test.mjs`, or via pytest
// (test_orbit_mark_js.py). orbit-mark.js is DOM-free, so node imports it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { orbitMark, MARK, ICON, iconLevel } from "../../app/web/js/orbit-mark.js";

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}
const motion = readFileSync(new URL("../../app/web/css/motion.css", import.meta.url), "utf8");
const count = (s, re) => (s.match(re) || []).length;

t("the approved drawing: two rings, two planets, the core", () => {
  assert.equal(MARK.tilt, 18);
  assert.deepEqual(MARK.rings.map((r) => [r.rx, r.ry]), [[40, 13.75], [23.75, 8.75]]);
  assert.deepEqual(MARK.planets.map((p) => [p.a0, p.d]), [[110, 9.6], [-70, 6.8]]);
  assert.equal(MARK.core, 5.6);
  for (const r of MARK.rings) assert.ok(r.far < r.near, "the far half of a ring is the fainter one");
});

t("a mark is far halves, far planets, the core, near halves, near planets — in that order", () => {
  const h = orbitMark();
  const order = [...h.matchAll(/class="(om-l|om-orb om-p\d|om-core)"|om-pl om-(far|near)/g)]
    .map((m) => m[1] || m[2]);
  assert.deepEqual(order, ["om-l", "om-orb om-p1", "far", "om-orb om-p2", "far", "om-core",
    "om-l", "om-orb om-p1", "near", "om-orb om-p2", "near"]);
  assert.equal(count(h, /<path /g), 4, "each ring is drawn as two halves");
});

t("no SMIL and no second drawing: no animateMotion, no <ellipse>", () => {
  const h = orbitMark({ busy: true });
  assert.doesNotMatch(h, /<animate|<ellipse|<circle/);
});

t("every mark gets its own gradient ids; an id names the element and its gradients", () => {
  const a = orbitMark(), b = orbitMark();
  const ids = (h) => [...h.matchAll(/ id="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids(a).length, 2);
  assert.ok(ids(a).every((i) => !ids(b).includes(i)), "two marks on one page share a gradient id");
  const c = orbitMark({ id: "brand-logo" });
  assert.match(c, /^<span id="brand-logo" class="orbit-mark"/);
  assert.deepEqual(ids(c), ["brand-logo", "brand-logo-r0", "brand-logo-r1"]);
  assert.equal(count(c, /url\(#brand-logo-r0\)/g), 2, "both halves of a ring use its gradient");
});

t("size, extra classes and busy", () => {
  assert.match(orbitMark({ size: 64 }), /style="--om-size:64px"/);
  assert.doesNotMatch(orbitMark(), /^<span[^>]*--om-size/, "no size = CSS sizes it");
  assert.match(orbitMark({ cls: "orbit-load", busy: true }), /class="orbit-mark om-busy orbit-load"/);
  assert.match(orbitMark(), /aria-hidden="true"/);
});

t("motion.css swaps each planet's copies where it crosses the ring's ends", () => {
  // linear and backwards: the angle a0 − 360·u crosses the ring's ends (sin = 0)
  // at u = (a0 mod 180)/360 and half a lap later — the SAME u for both planets,
  // which is why two keyframes serve all four copies
  const us = MARK.planets.map((p) => (((p.a0 % 180) + 180) % 180) / 360);
  assert.equal(us[0], us[1], "the planets no longer swap at the same moments — give each its own keyframes");
  const lo = us[0] * 100, hi = lo + 50, f = (v) => v.toFixed(2);
  for (const [name, a, b] of [["om-show-a", 1, 0], ["om-show-b", 0, 1]]) {
    const want = `@keyframes ${name} { 0%, ${f(lo - 0.01)}% { opacity: ${a}; } ${f(lo)}%, ${f(hi - 0.01)}% `
      + `{ opacity: ${b}; } ${f(hi)}%, 100% { opacity: ${a}; } }`;
    assert.ok(motion.includes(want), `motion.css ${name} should read:
  ${want}`);
  }
  // the copy on the planet's resting side starts visible (om-show-a), the other hidden
  const rest = MARK.planets.map((p) => Math.sin((p.a0 * Math.PI) / 180) > 0 ? "near" : "far");
  assert.deepEqual(rest, ["near", "far"]);
  assert.match(motion, /\.om-p1 \.om-near, \.orbit-mark \.om-p2 \.om-far \{ animation-name: om-show-a; \}/);
  assert.match(motion, /om-show-a \{ 0%, 30\.55% \{ opacity: 1; \}/);
});

t("Still parks only the logos; a busy mark keeps moving", () => {
  assert.match(motion, /html\[data-logo="still"\] \.orbit-mark:not\(\.om-busy\) \.om-mv \{ animation: none; \}/);
});

t("the app icon: the same drawing at 32 px and up, one ring + one planet at 24 and 16", () => {
  assert.deepEqual([16, 24, 32, 48, 256].map(iconLevel), ["tiny", "tiny", "mid", "full", "full"]);
  for (const lv of ["full", "mid"]) {
    const d = ICON[lv];
    assert.equal(d.tilt, MARK.tilt);
    assert.equal(d.rings.length, 2);
    assert.deepEqual(d.planets.map((p) => p.a0), MARK.planets.map((p) => p.a0));
    d.rings.forEach((r, i) => {
      const m = MARK.rings[i];
      assert.ok(Math.abs(r.ry / r.rx - m.ry / m.rx) < 0.02, `${lv} ring ${i} is not the mark's shape`);
      assert.ok(r.far < r.near, `${lv} ring ${i}: the far half must be fainter`);
    });
    assert.ok(Math.abs(d.rings[1].rx / d.rings[0].rx - MARK.rings[1].rx / MARK.rings[0].rx) < 0.01);
  }
  assert.equal(ICON.tiny.rings.length, 1);
  assert.equal(ICON.tiny.planets.length, 1);
});

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall orbit-mark tests passed");
