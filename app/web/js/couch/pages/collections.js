// Couch's Collections page: every
// collection the user has — franchises, their own lists ("user:<id>"), the smart ones
// the couch loaded — as rows with their art, name and count. A opens the
// collection as a sub-wall (the same wall renderer as "Show all"), so the
// wall's tools and picks work there too, and B comes back to this list.
// The list itself is `c.couchColls` (data.js); nothing is fetched here.
import { mediaUrl, WIDTHS } from "../../game-art.js";
import { esc } from "../../text.js";

export function install(c) {
  const rows = () => c.couchColls;

  function render(_c, entry) {
    const list = rows();
    entry.focus = Math.min(entry.focus ?? 0, Math.max(0, list.length - 1));
    const body = list.length
      ? list.map((k, i) => `<button type="button" class="fs-coll-row${i === entry.focus ? " focus" : ""}" data-i="${i}">
          ${k.cover ? `<img class="fs-coll-thumb" loading="lazy" alt="" src="${mediaUrl(k.cover, WIDTHS.cover)}">`
                    : `<span class="fs-coll-thumb fs-coll-none"></span>`}
          <span class="fs-coll-name">${esc(k.name)}</span>
          <b class="fs-coll-count">${k.games.length === 1 ? "1 game" : `${k.games.length} games`}</b>
        </button>`).join("")
      : `<p class="fs-empty">No collections yet. Make one on the desktop, or wait for a franchise to show up in your library.</p>`;
    c.stage.className = "fs-stage fs-collsview";
    c.stage.innerHTML = `<div class="fs-colls" id="fs-colls">${body}</div>`;
    const colls = c.stage.querySelector("#fs-colls");
    colls.addEventListener("click", (e) => {
      const b = e.target.closest("[data-i]");
      if (!b) return;
      entry.focus = Number(b.dataset.i);
      c.onSelect();
    });
    c.stage.querySelector(".fs-coll-row.focus")?.scrollIntoView({ block: "nearest" });
  }

  function move(i) {
    const e = c.stack.stageTop();
    e.focus = i;
    const btns = [...c.stage.querySelectorAll(".fs-coll-row")];
    btns.forEach((b, j) => b.classList.toggle("focus", j === i));
    btns[i]?.scrollIntoView({ block: "nearest" });
    c.renderActbar();
  }

  return [{
    kind: "collections",
    features: ["nav-collections"],
    render,
    enter() { c.stack.stageTop().focus = 0; render(c, c.stack.stageTop()); },
    onDir(_c, dir) {
      const e = c.stack.stageTop();
      const last = rows().length - 1;
      if (dir === "left") return "edge";
      if (dir === "up") {
        if (e.focus <= 0) return "edge";
        move(e.focus - 1);
        return true;
      }
      if (dir === "down") { move(Math.min(last, e.focus + 1)); return true; }
      return true;
    },
    onSelect() {
      const e = c.stack.stageTop();
      const k = rows()[e.focus];
      if (!k) return;
      c.openShelfAll(k.games, k.name);
    },
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Open") + h("back", GLY.back, "Back"),
  }];
}
