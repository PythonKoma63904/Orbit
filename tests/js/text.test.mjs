// Unit tests for app/web/js/text.js (pure banner-copy helpers).
// Run directly: `node tests/js/text.test.mjs`, or via pytest (test_text_js.py).
// text.js has no imports, so we load it straight off disk as a data: URL.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/text.js"), "utf8");
const { firstSentence, esc, cssUrl, formatPlaytime, formatDate, formatDateTime,
        localIso, formatRating } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("returns the first sentence, stopping at the first . ! or ?", () => {
  assert.equal(firstSentence("A great game. More text here."), "A great game.");
  assert.equal(firstSentence("Wow! Next sentence."), "Wow!");
  assert.equal(firstSentence("Really? Yes indeed."), "Really?");
});

t("no terminal punctuation → a slice capped at 160 chars", () => {
  const long = "x".repeat(200);            // no . ! ?
  assert.equal(firstSentence(long).length, 160);
});

t("a long FIRST sentence (with punctuation) is returned whole, not capped", () => {
  const s = "y".repeat(200) + ". Then more.";
  assert.equal(firstSentence(s), "y".repeat(200) + ".");   // length 201
});

t("empty / whitespace / missing input → empty string", () => {
  assert.equal(firstSentence(""), "");
  assert.equal(firstSentence("   "), "");
  assert.equal(firstSentence(null), "");
  assert.equal(firstSentence(undefined), "");
});

t("documents the abbreviation limitation (parity with the old pitch())", () => {
  // The simple regex stops at the first '.' followed by a space, so a leading
  // abbreviation ends the sentence early. Kept identical to the prior behavior
  // on purpose — do not 'fix' without updating home.js pitch() parity.
  assert.equal(firstSentence("Dr. Smith arrives. Then more."), "Dr.");
});

t("esc escapes the five HTML-special characters", () => {
  assert.equal(esc(`<b>&"'</b>`), "&lt;b&gt;&amp;&quot;&#39;&lt;/b&gt;");
  assert.equal(esc(null), "");
  assert.equal(esc(0), "0");
});

t("cssUrl strips everything that could break out of url('…')", () => {
  assert.equal(cssUrl("https://img/x.jpg"), "https://img/x.jpg");
  assert.equal(cssUrl(`a'b"c\\d(e)f`), "abcdef");
  assert.equal(cssUrl(null), "");
});

// ---- the house style for hours (round 7, approved as r7-time-format) ----
// Was: the Backlog said "47.1h", the library list "2 h 15 min", couch mode
// "3.4h played" and a collection "75 h played" — four ways to write the same
// number. One rule now: minutes under an hour, "H h M min" under ten hours,
// whole hours above that.

t("formatPlaytime: under an hour is minutes only", () => {
  assert.equal(formatPlaytime(0), null);
  assert.equal(formatPlaytime(null), null);
  assert.equal(formatPlaytime(59), "1 min");        // never "0 min"
  assert.equal(formatPlaytime(60), "1 min");
  assert.equal(formatPlaytime(45 * 60), "45 min");
  assert.equal(formatPlaytime(59 * 60 + 29), "59 min");
});

t("formatPlaytime: the minutes are rounded BEFORE they are split (F6)", () => {
  // The hours and the leftover minutes used to be rounded separately, so
  // 3599 s printed "60 min" and 7170 s printed "1 h 60 min" — a clock face that
  // has no 60. Round the whole thing to minutes first, then split.
  assert.equal(formatPlaytime(3590), "1 h 0 min");
  assert.equal(formatPlaytime(3599), "1 h 0 min");
  assert.equal(formatPlaytime(7170), "2 h 0 min");
  assert.equal(formatPlaytime(7169), "1 h 59 min");
  assert.equal(formatPlaytime(9 * 3600 + 59 * 60 + 40), "10 h");   // 599.67 min
  // and no value anywhere prints a sixty
  for (let s = 1; s < 40 * 3600; s += 29) {
    assert.ok(!/\b60 min/.test(formatPlaytime(s)), `${s}s -> ${formatPlaytime(s)}`);
  }
});

t("formatPlaytime: under ten hours keeps the minutes", () => {
  assert.equal(formatPlaytime(3600), "1 h 0 min");
  assert.equal(formatPlaytime(6 * 3600 + 19 * 60), "6 h 19 min");
  assert.equal(formatPlaytime(9 * 3600 + 59 * 60), "9 h 59 min");
});

t("formatPlaytime: ten hours and up is whole hours", () => {
  assert.equal(formatPlaytime(10 * 3600), "10 h");
  assert.equal(formatPlaytime(47.1 * 3600), "47 h");
  assert.equal(formatPlaytime(312.2 * 3600), "312 h");
  assert.equal(formatPlaytime(4821 * 3600), "4,821 h");   // thousands separator
});

// ---- one date format (r7-date-format) ----
// A game page showed "1 Nov 2025" in its panel and "21/11/2025" in the news
// list underneath. Built by hand rather than toLocaleDateString so the result
// can't flip to "Nov 21, 2025" on a US locale or "21.11.2025" on a German one.

t("formatDate: day, short month, year — everywhere, every locale", () => {
  assert.equal(formatDate("2025-11-21"), "21 Nov 2025");
  assert.equal(formatDate("2025-11-01T19:23:25+00:00"), "1 Nov 2025");
  assert.equal(formatDate("2026-06-14T16:01:47+00:00"), "14 Jun 2026");
});

t("formatDate: a unix SECOND is a date too, not 19 Jan 1970", () => {
  // An achievement's `unlocked_at` is a unix second when it came off Steam's
  // own snapshot and an ISO string when it was merged out of orbit's unlocks
  // table — both shapes reach the frontend through one field. Handing the
  // number to `new Date()` unconverted gives a wrong date that looks like a
  // real one, which is the worst kind (round 13).
  assert.equal(formatDate(1600000000), "13 Sep 2020");   // midday UTC
  // The bug itself, stated without pinning a timezone: seconds must be read
  // as seconds. A Terraria "Timber!!" unlock might be 1600012345.
  assert.equal(formatDate(1600012345), formatDate(new Date(1600012345 * 1000)));
  assert.notEqual(formatDate(1600012345), formatDate(new Date(1600012345)));
  assert.equal(formatDate(0), null);                     // "never unlocked"
});

t("formatDate: missing or unparseable input never prints 'Invalid Date'", () => {
  assert.equal(formatDate(null), null);
  assert.equal(formatDate(""), null);
  assert.equal(formatDate("not a date"), null);
});

t("formatDateTime adds the clock for 'last synced'-style stamps", () => {
  const s = formatDateTime("2026-06-14T16:05:00Z");
  assert.match(s, /^14 Jun 2026, \d{2}:\d{2}$/);
  assert.equal(formatDateTime(null), null);
});

// ---- "today" is the machine's today (V2-06 / derive F7) ----
// The calendar and Home's "Coming up" asked `new Date().toISOString().slice(0,
// 10)` — that is the UTC date. For the first hour or two after local midnight
// (e.g. at UTC+1/+2) it is still YESTERDAY: the calendar opened on last
// month on the 1st and ringed the wrong day.

t("localIso: the calendar day on THIS machine, not the UTC one", () => {
  // Built from local parts, so the assertion holds in any timezone the suite
  // happens to run in: local 00:30 on the 1st is the 1st — whatever UTC says.
  assert.equal(localIso(new Date(2026, 10, 1, 0, 30)), "2026-11-01");
  assert.equal(localIso(new Date(2026, 9, 31, 23, 59, 59)), "2026-10-31");
  assert.equal(localIso(new Date(2026, 0, 5, 12)), "2026-01-05");   // zero-padded
  assert.match(localIso(), /^\d{4}-\d{2}-\d{2}$/);                   // default: now
  // …and it is NOT the old expression, which is the bug under a non-UTC zone
  const d = new Date(2026, 10, 1, 0, 30);
  if (d.getTimezoneOffset() < 0) {             // ahead of UTC → UTC is still Oct 31
    assert.notEqual(localIso(d), d.toISOString().slice(0, 10));
  }
});

// ---- one rating line, two scales (derive F13) ----
// whattoplay.js printed "★ 4" for the user's own 1-5 stars and "★ 7.4" for
// IGDB's 0-100 blend (÷10) — the same glyph standing for two different
// scales, so a "★ 4" beside a "★ 7.4" read as a 4 against a 7.4.

t("formatRating: your own stars are out of 5, IGDB's blend out of 10 — and say so", () => {
  assert.equal(formatRating({ user_rating: 4 }), "Your ★ 4/5");
  assert.equal(formatRating({ rating: 74.3 }), "Rated 7.4/10");
  assert.equal(formatRating({ rating: 80 }), "Rated 8.0/10");
  // the user's own opinion beats the crowd's, as it always did
  assert.equal(formatRating({ user_rating: 2, rating: 90 }), "Your ★ 2/5");
  assert.equal(formatRating({}), null);
  assert.equal(formatRating({ user_rating: 0, rating: 0 }), null);
  assert.equal(formatRating(null), null);
  // the two never share a denominator
  assert.notEqual(formatRating({ user_rating: 4 }).split("/")[1],
                  formatRating({ rating: 74.3 }).split("/")[1]);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall text tests passed");
