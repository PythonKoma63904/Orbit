// Couch's full-screen genre grid (C10) — every real genre and theme, opened
// from "More ▾" or the ☰ menu. Moved verbatim out of views/fullscreen.js.
import { moveFocus } from "../../fs-input.js";
import { esc } from "../../text.js";
import { jsonList, titleCase, layoutCols } from "../parts.js";

export function install(c) {
  const { stage, root } = c;
  let genreChoices = [], genrePos = 0;

  // C10: real genres + themes as a full-screen grid (NOT keywords — those are
  // hundreds of noisy Steam tags like "Pax West 2017" / "Steam Cloud").
  function allGenresByCount() {
    const counts = new Map();
    for (const g of c.allGames) {
      const terms = new Set();
      for (const f of ["genres", "themes"])
        for (const x of jsonList(g[f])) terms.add(String(x).toLowerCase());
      for (const x of terms) counts.set(x, (counts.get(x) || 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));   // [name, count]
  }
  function openGenrePicker() {
    c.leaveZone();
    const pairs = allGenresByCount();
    if (!pairs.length) { c.closeList(); return; }
    genreChoices = pairs.map(([name]) => name);
    genrePos = 0;
    c.openScreen({ kind: "genres" });    // also dismisses the ☰ menu that opened it
    renderGenreGrid(new Map(pairs));
  }
  function renderGenreGrid(counts) {
    counts = counts || new Map(allGenresByCount());
    stage.className = "fs-stage fs-genres";
    stage.innerHTML = `<h2 class="fs-genre-head">Browse genres</h2>
      <div class="fs-genre-grid" id="fs-genre-grid">${genreChoices.map((name, i) =>
        `<button class="fs-genre-tile${i === genrePos ? " focus" : ""}" data-i="${i}">
          <span class="fs-genre-name">${esc(titleCase(name))}</span>
          <span class="fs-genre-count">${counts.get(name) || 0}</span></button>`).join("")}</div>`;
    for (const b of stage.querySelectorAll(".fs-genre-tile"))
      b.addEventListener("click", () => { genrePos = Number(b.dataset.i); pickGenre(genreChoices[genrePos]); });
    c.renderActbar(); root.focus();
  }
  const genreCols = () => layoutCols(stage.querySelectorAll("#fs-genre-grid .fs-genre-tile"));
  function paintGenreFocus() {
    const tiles = stage.querySelectorAll(".fs-genre-tile");
    tiles.forEach((t, i) => t.classList.toggle("focus", i === genrePos));
    tiles[genrePos]?.scrollIntoView({ block: "nearest" });
  }
  // a picked genre is a destination like any other: the shell goes there
  function pickGenre(name) { c.go("genre:" + name); }

  Object.assign(c, { openGenrePicker });

  return [{
    kind: "genres",
    features: [],
    render: () => renderGenreGrid(),
    onDir(_c, dir) {
      genrePos = moveFocus(genrePos, dir, genreCols(), genreChoices.length);
      paintGenreFocus();
      return true;
    },
    onSelect() { pickGenre(genreChoices[genrePos]); },
    onBack() { c.popStage(); c.renderActbar(); root.focus(); return true; },
    onAux: (_c, which) => { if (which === "x") c.auxX(); },
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Pick") + h(null, "↕↔", "Navigate")
      + h("back", GLY.back, "Close"),
  }];
}
