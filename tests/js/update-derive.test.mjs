// Unit tests for app/web/js/update-derive.js — what Settings → Automation →
// Updates says for each answer of GET /api/update, and what its one button
// does. Run directly: `node tests/js/update-derive.test.mjs`, or via pytest
// (test_update_derive_js.py). No imports, so it loads off disk as a data: URL.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/update-derive.js"), "utf8");
const { updateView, BUSY_STATES } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const st = (over) => ({ current: "3.58.0", auto: false, state: "idle",
  latest: null, page: "https://github.com/x/releases/latest",
  can_install: true, message: null, progress: 0, checked_at: null, ...over });

t("before any check it names this version and offers a check", () => {
  const v = updateView(st());
  assert.match(v.text, /3\.58\.0/);
  assert.deepEqual(v.button, { label: "Check now", action: "check" });
  assert.equal(v.busy, false);
});

t("up to date says so", () => {
  const v = updateView(st({ state: "current", latest: "3.58.0" }));
  assert.match(v.text, /newest/);
  assert.equal(v.button.action, "check");
});

t("a newer version offers to update now, naming both versions", () => {
  const v = updateView(st({ state: "available", latest: "3.59.0" }));
  assert.match(v.text, /3\.59\.0/);
  assert.match(v.text, /3\.58\.0/);
  assert.deepEqual(v.button, { label: "Update now", action: "install" });
});

t("a copy that can't update itself is sent to the download page", () => {
  const v = updateView(st({ state: "available", latest: "3.59.0", can_install: false }));
  assert.equal(v.button.action, "page");
  assert.match(v.text, /installer/);
});

t("downloading shows its progress and nothing can be pressed", () => {
  const v = updateView(st({ state: "downloading", latest: "3.59.0", progress: 0.426 }));
  assert.match(v.text, /43%/);
  assert.equal(v.button.action, null);
  assert.equal(v.busy, true);
});

t("ready: with the switch on it says when it installs", () => {
  const on = updateView(st({ state: "ready", latest: "3.59.0", auto: true }));
  assert.match(on.text, /close orbit/);
  assert.deepEqual(on.button, { label: "Restart and update", action: "install" });
  const off = updateView(st({ state: "ready", latest: "3.59.0", auto: false }));
  assert.doesNotMatch(off.text, /close orbit/,
    "with the switch off nothing installs on close — it may not say so");
});

t("a refusal while ready is shown in place of the usual line", () => {
  const v = updateView(st({ state: "ready", latest: "3.59.0",
    message: "A game is running." }));
  assert.equal(v.text, "A game is running.");
  assert.equal(v.tone, "warn");
  assert.equal(v.button.action, "install");
});

t("an error shows its reason and offers to try again", () => {
  const v = updateView(st({ state: "error", message: "GitHub couldn't be reached." }));
  assert.equal(v.text, "GitHub couldn't be reached.");
  assert.equal(v.tone, "warn");
  assert.deepEqual(v.button, { label: "Try again", action: "check" });
});

t("checking and installing are busy too; unknown states fall back safely", () => {
  for (const s of ["checking", "installing"]) {
    assert.equal(updateView(st({ state: s, latest: "3.59.0" })).busy, true, s);
    assert.ok(BUSY_STATES.includes(s));
  }
  assert.equal(updateView(st({ state: "something new" })).button.action, "check");
  assert.equal(updateView(null).button.action, "check");
});

if (failed) { console.error(`${failed} test(s) failed`); process.exit(1); }
console.log("all update-derive tests passed");
