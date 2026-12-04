// Unit tests for app/web/js/changelog-derive.js (the version window's cards).
// Run directly: `node tests/js/changelog-derive.test.mjs`, or via pytest
// (test_changelog_derive_js.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const read = (p) => readFileSync(join(here, p), "utf8");
// a file URL, not a data: one, so its `import { esc } from "./text.js"` resolves
const D = await import(pathToFileURL(
  join(here, "../../app/web/js/changelog-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}
const [NEW, CHG, FIX] = [0, 1, 2];

t("a prefix picks the card, and is stripped into a sentence", () => {
  const { groups, rest } = D.groupNotes(
    ["New: a thing.", "Changed: the arrows page.", "Fixed: a bug."]);
  assert.deepEqual(groups, [["A thing."], ["The arrows page."], ["A bug."]]);
  assert.deepEqual(rest, []);
});

t("a note with no prefix follows the card of the note before it", () => {
  // v3.52.2 as shipped: the badge said "2 fixed" over three fixes, the third
  // a loose paragraph under the card
  const { groups, rest } = D.groupNotes(
    ["Fixed: Open on some wishlist games.", "Escape now leaves Select multiple.",
     "Fixed: rows of cards report an error."]);
  assert.equal(groups[FIX].length, 3);
  assert.equal(groups[FIX][1], "Escape now leaves Select multiple.");
  assert.deepEqual(rest, []);
});

t("a note that opens with the card's own word goes to that card", () => {
  const { groups } = D.groupNotes(
    ["New: a Wallpaper page.", "Fixed on the Light theme: the names.",
     "New switch, off by default: span your screens."]);
  assert.deepEqual(groups[FIX], ["Fixed on the Light theme: the names."]);
  assert.deepEqual(groups[NEW],
    ["A Wallpaper page.", "New switch, off by default: span your screens."]);
});

t("with nothing before it, an unlabelled note is a change", () => {
  const { groups, rest } = D.groupNotes(["You no longer need both keys."]);
  assert.deepEqual(groups[CHG], ["You no longer need both keys."]);
  assert.deepEqual(rest, []);
});

t("only a Note: stays below the cards, as written", () => {
  const { groups, rest } = D.groupNotes(["New: a thing.", "Note: motion off."]);
  assert.deepEqual(groups[NEW], ["A thing."]);
  assert.deepEqual(rest, ["Note: motion off."]);
});

t("the real changelog: every note lands in a card or is a Note:", () => {
  const log = JSON.parse(read("../../app/web/changelog.json"));
  for (const v of log) {
    const { groups, rest } = D.groupNotes(v.notes);
    const loose = rest.filter((n) => !n.startsWith("Note:"));
    assert.deepEqual(loose, [], `v${v.version} shows loose notes`);
    assert.equal(groups.flat().length + rest.length, v.notes.length,
      `v${v.version} lost a note`);
  }
});

t("**bold** becomes <b>, and nothing else turns into markup", () => {
  assert.equal(D.rich("Press **Set as wallpaper** next to Play."),
    "Press <b>Set as wallpaper</b> next to Play.");
  assert.equal(D.rich("**A** and **B**"), "<b>A</b> and <b>B</b>");
  assert.equal(D.rich("a lone ** stays"), "a lone ** stays");
});

t("escaping still holds: a tag in a note stays text, even inside bold", () => {
  assert.equal(D.rich("<script>alert(1)</script>"),
    "&lt;script&gt;alert(1)&lt;/script&gt;");
  assert.equal(D.rich("**<img src=x onerror=y>**"),
    "<b>&lt;img src=x onerror=y&gt;</b>");
  assert.equal(D.rich(`Codes like "&amp;" & 'quotes'`),
    "Codes like &quot;&amp;amp;&quot; &amp; &#39;quotes&#39;");
});

t("the real changelog: every version has a headline and an intro", () => {
  const log = JSON.parse(read("../../app/web/changelog.json"));
  for (const v of log) {
    for (const k of ["title", "intro"]) {
      assert.ok(typeof v[k] === "string" && v[k].trim(),
        `v${v.version} has no ${k}`);
    }
  }
});

t("the real changelog: every ** opens and closes", () => {
  const log = JSON.parse(read("../../app/web/changelog.json"));
  for (const v of log) {
    for (const s of [v.title, v.intro, ...v.notes]) {
      assert.ok(!D.rich(s ?? "").includes("**"),
        `v${v.version} has an unpaired ** in: ${s}`);
    }
  }
});

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("all changelog-derive tests passed");
