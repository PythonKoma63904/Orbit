// The dialog host: while couch is up, dialogs.js hands every
// question to the host and draws nothing on the desktop; `null` gives the desktop
// back. And the question couch paints (couch-ask-derive.js) answers exactly the
// values the desktop dialog would. Run directly, or via test_dialog_host_js.py.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const js = join(here, "../../app/web/js");
const mod = (f) => pathToFileURL(join(js, f)).href;
const { questionOf, answerOf, SWATCHES } = await import(mod("couch-ask-derive.js"));
const D = await import(mod("dialogs.js"));

let failed = 0;
// The host is one global, so the cases run ONE AFTER ANOTHER (an async case
// that set it must finish before the next one starts).
const cases = [];
function t(name, fn) { cases.push([name, fn]); }

t("a colour question is a swatch grid and a Cancel, never the desktop sliders", () => {
  const q = questionOf({ kind: "color", title: "Pick", value: "#8c6bdf" });
  assert.equal(q.color, true);
  assert.deepEqual(q.swatches, SWATCHES);
  assert.equal(q.swatches.length, 12);
  assert.deepEqual(q.buttons.map((b) => b.value), ["__cancel"]);
});

t("answers resolve as dialogs.js does: __ok is true (or the field's text), __cancel is null", () => {
  assert.equal(answerOf("__ok"), true);
  assert.equal(answerOf("__ok", "Sample Quest"), "Sample Quest");
  assert.equal(answerOf("__ok", ""), "");
  assert.equal(answerOf("__cancel", "ignored"), null);
  assert.equal(answerOf("#e25555"), "#e25555");
  assert.equal(answerOf("screen-2"), "screen-2");
});

t("a panel question keeps its buttons, items and preview", () => {
  const q = questionOf({ kind: "panel", title: "Sure?", bodyHTML: "<p>x</p>",
    buttons: [{ label: "Yes", value: "__ok" }], items: [{ title: "Alpha" }], previewSrc: "/a.png" });
  assert.equal(q.title, "Sure?");
  assert.equal(q.bodyHTML, "<p>x</p>");
  assert.equal(q.items.length, 1);
  assert.equal(q.preview, "/a.png");
  assert.equal(q.buttons[0].value, "__ok");
});

t("with a host set, appConfirm asks the host (kind panel) and returns its answer", async () => {
  const seen = [];
  D.setDialogHost((req) => { seen.push(req); return Promise.resolve("__ok"); });
  try {
    const yes = await D.appConfirm("Delete it?", { yes: "Delete", danger: true });
    assert.equal(yes, true);
    assert.equal(seen.length, 1);
    assert.equal(seen[0].kind, "panel");
    assert.deepEqual(seen[0].buttons.map((b) => b.value), ["__ok", "__cancel"]);
    assert.equal(seen[0].buttons[0].kind, "danger");
  } finally { D.setDialogHost(null); }
});

t("a host that cancels makes appConfirm false, and appColor hands the colour request over", async () => {
  const seen = [];
  D.setDialogHost((req) => { seen.push(req); return Promise.resolve(req.kind === "color" ? "#e25555" : null); });
  try {
    assert.equal(await D.appConfirm("Sure?"), false);
    assert.equal(await D.appColor({ title: "Accent", value: "#8c6bdf" }), "#e25555");
    assert.deepEqual(seen.map((r) => r.kind), ["panel", "color"]);
  } finally { D.setDialogHost(null); }
});

t("a second host replaces the first, and null removes it (the desktop again)", async () => {
  const a = [], b = [];
  D.setDialogHost((r) => { a.push(r); return Promise.resolve("__ok"); });
  D.setDialogHost((r) => { b.push(r); return Promise.resolve("__ok"); });
  await D.appAlert("one");
  D.setDialogHost(null);
  assert.equal(a.length, 0);
  assert.equal(b.length, 1);
});

for (const [name, fn] of cases) {
  try { await fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall dialog-host tests passed");
