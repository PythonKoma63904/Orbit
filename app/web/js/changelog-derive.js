// The version window's notes, sorted into its New / Changed / Fixed cards.
// Pure (Node-tested: tests/js/changelog-derive.test.mjs); app.js paints them.
import { esc } from "./text.js";

/**
 * A title, intro or note as HTML: escaped FIRST, then `**x**` becomes
 * `<b>x</b>` — the one piece of markup changelog.json may carry (button and
 * label names the user has to find). Escaping first is what keeps a `<script>` in a
 * note plain text; the bold pass only ever sees `&lt;…&gt;`.
 */
export const rich = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");

// [prefix, label, icon, class key]
export const CATS = [
  ["New:", "New", "sparkles", "new"],
  ["Changed:", "Changed", "droplet", "chg"],
  ["Fixed:", "Fixed", "wrench", "fix"],
];

const sentence = (t) => (t ? t[0].toUpperCase() + t.slice(1) : t);

/**
 * -> { groups: [[new…], [changed…], [fixed…]], rest: [footnotes…] }
 *
 * A note says its card with a "New:/Changed:/Fixed:" prefix, which is
 * stripped and the rest re-capitalised: "Changed: the arrows page…" became
 * "the arrows page…", a fragment instead of a patch note (round 9).
 *
 * A note WITHOUT a prefix used to land under the cards as a loose paragraph
 * with no heading, uncounted by the "2 fixed" summary above it (QA r31 P13 —
 * 26 notes across 12 versions). Nearly all are the second sentence of the note
 * before them ("Fixed: trailers could show… / A game without a Steam trailer
 * still tries YouTube…"), so that is where they go. One that opens with the
 * category's own word ("Fixed on the Light theme: …", "New switch, …") goes
 * to that card whole; one with nothing before it goes to Changed. Only a
 * "Note:" stays below the cards — it is a footnote and says so itself.
 */
export function groupNotes(notes) {
  const groups = CATS.map(() => []);
  const rest = [];
  let last = 1;                                     // Changed
  for (const n of notes || []) {
    const i = CATS.findIndex(([p]) => n.startsWith(p));
    if (i >= 0) {
      groups[i].push(sentence(n.slice(CATS[i][0].length).trim()));
      last = i;
      continue;
    }
    if (n.startsWith("Note:")) { rest.push(n); continue; }
    const w = CATS.findIndex(([p]) => n.startsWith(`${p.slice(0, -1)} `));
    if (w >= 0) last = w;
    groups[last].push(n);
  }
  return { groups, rest };
}
