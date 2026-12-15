// Couch's Stats: the year told in chapters, walked with
// LB/RB. ART, not charts (the art comes first, not charts): every
// chapter LEADS with a picture of one of the user's games, and the numbers sit beside
// it as plain lines. No bar, no meter, no pie — `test_every_chapter_leads_with_art`
// and `test_no_chapter_is_a_chart` hold that.
//
// Every figure comes from stats-derive.js / game-signals.js, the desktop's own
// readers (one question, one derivation): hours are effectiveSecs, the sum of
// every launcher, the genres are genresByTime, the greats acclaimed.
import { mostPlayed, genresByTime, acclaimed, clockHM, effSecs } from "../../stats-derive.js";
import { esc } from "../../text.js";
import { artOf, blip } from "../parts.js";

export const CHAPTERS = [
  { id: "intro", label: "Your library" },
  { id: "most", label: "Most played" },
  { id: "genres", label: "Genres" },
  { id: "greats", label: "Greats" },
  { id: "finale", label: "Finale" },
];

// "3 h 20 min" / "45 min" — the one way couch writes a sum of hours here.
export function hoursText(secs) {
  const { h, m } = clockHM(secs);
  if (!h) return `${m} min`;
  return m ? `${h} h ${m} min` : `${h} h`;
}

const withArt = (list) => list.find((g) => artOf(g)) || null;

/**
 * One chapter's content: { title, lead (a game with art, or null), lines, covers }.
 * `lead` is the picture the chapter opens on; `covers` is a row of smaller pictures.
 */
export function chapterOf(id, games) {
  const total = games.reduce((a, g) => a + effSecs(g), 0);
  if (id === "intro") {
    const pool = mostPlayed(games, 12);
    return { title: "Your library", lead: withArt(pool) || withArt(games),
      lines: [`${games.length} ${games.length === 1 ? "game" : "games"}`,
        total > 0 ? `${hoursText(total)} played in all` : "Nothing timed yet"],
      covers: [] };
  }
  if (id === "most") {
    const top = mostPlayed(games, 6);
    return { title: "Most played", lead: withArt(top),
      lines: top.map((g) => `${g.title} — ${hoursText(effSecs(g))}`),
      covers: top.slice(1, 6) };
  }
  if (id === "genres") {
    const rows = genresByTime(games, 6);
    return { title: "Genres", lead: withArt(rows.map((r) => r.top).filter(Boolean)),
      lines: rows.map((r) => `${r.name} — ${hoursText(r.secs)} (${r.pct}%)`),
      covers: rows.map((r) => r.top).filter((g) => g && artOf(g)).slice(0, 6) };
  }
  if (id === "greats") {
    const best = acclaimed(games, 12);
    // No reviewed games yet: the chapter still opens on a picture of the library,
    // and says why the greats are missing rather than inventing a list.
    if (!best.length) return { title: "Greats", lead: withArt(games),
      lines: ["No reviewed games yet — the greats appear once your games have ratings."],
      covers: [] };
    return { title: "Greats", lead: withArt(best),
      lines: best.slice(0, 5).map((g) => g.title),
      covers: best.slice(1, 8) };
  }
  // finale: what the year added up to
  const pool = mostPlayed(games, 12);
  return { title: "Finale", lead: withArt(pool) || withArt(games),
    lines: [total > 0 ? `${hoursText(total)} across ${games.length} ${games.length === 1 ? "game" : "games"}`
      : `${games.length} ${games.length === 1 ? "game" : "games"} on your shelf`],
    covers: pool.slice(0, 8) };
}

export function install(c) {
  const { stage } = c;

  // Repainted on every move (LB/RB): the chapter the stage's entry names.
  function render(entry = c.stack.stageTop()) {
    stage.className = "fs-stage fs-statsview";
    const games = c.all || [];
    const i = Math.max(0, CHAPTERS.findIndex((ch) => ch.id === entry.tab));
    const ch = CHAPTERS[i];
    if (!games.length) {
      stage.innerHTML = `<div class="fs-empty">Nothing to tell yet — play a game and the year fills in.</div>`;
      c.renderActbar();
      return;
    }
    const d = chapterOf(ch.id, games);
    const pic = (g, cls) => {
      const src = g && artOf(g);
      return src ? `<img class="${cls}" src="${esc(src)}" alt="">`
        : `<div class="ph ${cls}"><span>${esc(g?.title || ch.label)}</span></div>`;
    };
    stage.innerHTML = `<section class="fs-ch" data-chapter="${ch.id}">
      <figure class="fs-ch-art">${pic(d.lead, "fs-ch-pic")}</figure>
      <div class="fs-ch-text">
        <p class="fs-ch-n">${i + 1} / ${CHAPTERS.length}</p>
        <h2>${esc(d.title)}</h2>
        <ul class="fs-ch-lines">${d.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
        ${d.covers.length ? `<div class="fs-ch-covers">${d.covers.map((g) =>
          pic(g, "fs-ch-cover")).join("")}</div>` : ""}
      </div></section>`;
    c.washImage(d.lead ? artOf(d.lead) : null, true);
    c.renderActbar();
  }

  return [{
    kind: "stats",
    features: ["nav-stats"],
    tabs: () => CHAPTERS,
    render: (_c, entry) => render(entry),
    enter(_c, entry) { entry.tab = "intro"; render(entry); },
    stageGame: () => null,
    // The chapters are the whole page: up/down/left/right leave it to the shell.
    onDir: () => "edge",
    // A opens the game the chapter leads with (its page, from the pad).
    onSelect: (_c) => {
      const entry = c.stack.stageTop();
      const lead = chapterOf(CHAPTERS[Math.max(0, CHAPTERS.findIndex((ch) => ch.id === entry.tab))].id, c.all || []).lead;
      if (!lead) return;
      blip("select");
      c.openCouchDetail(lead);
    },
    hints: (_c, _e, h, GLY) => h("tabs", GLY.tabs, "Next chapter") + h("back", GLY.back, "Home")
      + h("menu", "☰", "Menu"),
  }];
}
