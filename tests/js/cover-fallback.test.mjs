// Unit tests for app/web/js/cover-fallback.js (round 7, r7-no-art-cover).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const read = (p) => readFileSync(join(here, p), "utf8");
// cover-fallback imports esc from text.js, so inline text.js ahead of it
const src = read("../../app/web/js/text.js").replace(/^export /gm, "")
  + "\n" + read("../../app/web/js/cover-fallback.js")
      .replace(/^import .*\r?\n/m, "");   // CRLF checkout: `.` won't eat the \r
const { coverGradient, coverFallbackHTML, coverFallback } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("the same title always gets the same colour", () => {
  assert.equal(coverGradient("RallyH6"), coverGradient("RallyH6"));
  assert.equal(coverGradient("IXO"), coverGradient("ixo"));      // case-blind
  assert.equal(coverGradient(" IXO "), coverGradient("IXO"));    // trimmed
});

t("different titles get different colours", () => {
  const names = ["RallyH6", "Starfall Legion", "steamapps",
                 "Clockwork Captain: Prologue", "IXO"];
  const hues = names.map((n) => coverGradient(n).match(/hsl\((\d+)/)[1]);
  assert.equal(new Set(hues).size, names.length,
    "five artless games must not come out the same shade: " + hues);
});

t("the gradient is always a usable CSS value", () => {
  for (const n of ["", null, undefined, "x", "🎮 emoji title"]) {
    assert.match(coverGradient(n), /^linear-gradient\(155deg, hsl\(\d+ \d+% \d+%\), hsl\(\d+ \d+% \d+%\)\)$/);
  }
});

t("the title and the source line are escaped", () => {
  const html = coverFallbackHTML(`<img onerror=x>`, `A & B`);
  assert.ok(!html.includes("<img"), html);
  assert.ok(html.includes("&lt;img"));
  assert.ok(html.includes("A &amp; B"));
});

t("a missing title still renders something", () => {
  assert.ok(coverFallbackHTML("").includes("Untitled"));
  assert.ok(coverFallbackHTML(null).includes("Untitled"));
});

t("no kicker renders an empty line, not the word 'undefined'", () => {
  const html = coverFallbackHTML("IXO");
  assert.ok(!/undefined|null/.test(html), html);
});

t("coverFallback takes the class of whatever it replaces", () => {
  assert.ok(coverFallback("IXO", "Steam", "poster-art").includes('class="poster-art placeholder cover-fallback"'));
  assert.ok(coverFallback("IXO", "Steam", "ph").includes('class="ph placeholder cover-fallback"'));
  assert.ok(coverFallback("IXO", "Steam").includes("background-image:linear-gradient"));
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall cover-fallback tests passed");
