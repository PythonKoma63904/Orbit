// The achievements wall. A wall of your games in their own
// artwork, closest to finished first — the covers are the content and the
// numbers are the frame, so each card is a real poster with a hairline bar
// under it, not a chart row.
//
// The ordering is NOT inline here: "closest to done" is a derived value and
// lives in achievements-derive.js with a Node test, like stats-derive.js.
//
// orbit's own achievements get their OWN section at the top and are never
// blended into a game's list. This screen is their
// home because all nine of them are about the LIBRARY — hours, streaks, genres
// owned — so they say nothing about the game whose page you happen to be on.
import { mediaUrl, WIDTHS, focusStyle } from "../game-art.js";
import { achievementsSummary, getGames, getOrbitAchievements } from "../api.js";
import { achievementWall, wallTotals } from "../achievements-derive.js";
import { coverFallback } from "../cover-fallback.js";
import { icon } from "../icons.js";
import { providerLabel } from "../labels.js";
import { loadingPane } from "../loading.js";
import { renderSidebarNav } from "../nav.js";
import { revealOnScroll } from "../reveal.js";
import { esc, formatDate } from "../text.js";

function card(entry) {
  const g = entry.game;
  const art = g.cover_path
    ? `<img class="poster-art" loading="lazy" src="${esc(mediaUrl(g.cover_path, WIDTHS.cover))}"
        style="${focusStyle(g, g.cover_path)}" alt="">`
    : coverFallback(g.title, providerLabel(g.provider), "poster-art");
  return `<a class="ach-card" href="#/game/${g.id}">
    <article class="poster${entry.done ? " ach-done" : ""}">
      ${art}
      ${/* No count chip here on purpose: the bar and the line under the cover
            already say "36 of 43 · 84%", and a third copy of the same number
            sat in the gap where the library poster's store badge would be.
            On this screen the cover stays pure artwork. */""}
      ${entry.done ? `<span class="ach-crown">${icon("trophy", { size: 12 })}</span>` : ""}
    </article>
    <div class="ach-cardbar"><i style="width:${entry.pct}%"></i></div>
    <div class="ach-cardtitle">${esc(g.title)}</div>
    <div class="ach-cardmeta">${entry.unlocked} of ${entry.total} · ${entry.pct}%</div>
  </a>`;
}

function orbitSection(orbit) {
  const list = orbit?.items || [];
  if (!list.length) return "";
  return `<section class="panel ach-orbit">
    <h2>orbit's own
      <span class="ach-count">${orbit.unlocked} / ${orbit.total}</span></h2>
    <p class="hint">Earned across your whole library, not inside any one game —
      these are orbit's, so they work with the internet unplugged and for a
      disc copy exactly like a Steam one.</p>
    <div class="ach-orbit-grid">
      ${list.map((a) => `<div class="ach-orbit-item${a.unlocked ? "" : " locked"}">
        <span class="ach-orbit-ic">${icon(a.icon || "trophy", { size: 19 })}</span>
        <div class="ach-orbit-txt">
          <b>${esc(a.name)}</b>
          <span>${esc(a.desc)}${a.unlocked && formatDate(a.unlocked_at)
            ? ` · ${esc(formatDate(a.unlocked_at))}` : ""}</span>
        </div></div>`).join("")}
    </div>
  </section>`;
}

export async function renderAchievements(view) {
  view.innerHTML = loadingPane("Counting what you've finished…");
  const [games, summary, orbit] = await Promise.all([
    getGames().catch(() => []),
    achievementsSummary().catch(() => ({})),
    getOrbitAchievements().catch(() => null),
  ]);
  if (!view.isConnected) return;

  const wall = achievementWall(games, summary.games || {});
  const t = wallTotals(wall);
  const pct = t.total ? Math.round((t.unlocked / t.total) * 100) : 0;

  view.innerHTML = `
    <header id="topbar">
      <h1 class="view-title">Achievements</h1>
      <span class="spacer"></span>
      ${t.games ? `<span class="hint">${t.games} games with a list ·
        ${t.unlocked} of ${t.total} unlocked · ${t.done} finished</span>` : ""}
    </header>
    <div class="ach-page">
      ${orbitSection(orbit)}
      ${wall.length ? `<section class="panel ach-wall-panel">
          <h2>Closest to finished <span class="ach-count">${pct}% overall</span></h2>
          <div class="ach-wall">${wall.map(card).join("")}</div>
        </section>`
        : `<div id="empty">
            <p>orbit doesn't have an achievement list for any of your games yet.</p>
            <p class="hint">Lists load when you open a game's page. Connect Steam
              in Settings if you haven't — the list itself is public, so it works
              for a GOG or disc copy too.</p>
          </div>`}
    </div>`;

  revealOnScroll(view.querySelectorAll(".ach-card"));
  getGames(true).then((hidden) => {
    if (view.isConnected) {
      renderSidebarNav({ games, hiddenGames: hidden,
                         active: { kind: "achievements" } });
    }
  }).catch(() => {});
}
