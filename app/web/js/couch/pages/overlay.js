// The immersive game overlay (A on a card) — a LAYER over the stage.
// Moved verbatim out of views/fullscreen.js .
import { icon } from "../../icons.js";
import { mediaUrl, WIDTHS } from "../../game-art.js";
import { esc, cssUrl } from "../../text.js";
import { jsonList, year, ratingLabel, playtimeLabel, STATUS_LABEL, isMultiplayer, artOf, bgPos,
         favChipHTML, ctrlPillHTML, paintUpdatePill } from "../parts.js";

export function install(c) {
  const { view, root } = c;

  function openOverlay() {
    c.leaveZone();
    const g = c.focusedGame();
    if (!g) return;
    // A layer: it paints over the stage rather than replacing it, so the screen
    // it was opened from is still there and IS what B returns to. (Remembering
    // that in a variable left a search-opened overlay closing into a phantom
    // home/wall — dead arrows, and the next B popped the exit prompt.)
    c.stack.push({ kind: "overlay", game: g, layer: true });
    const art = artOf(g);
    const genres = jsonList(g.genres).slice(0, 3).join(", ");
    const facts = [year(g), g.developer, genres, ratingLabel(g), playtimeLabel(g),
      isMultiplayer(g) ? "Multiplayer" : null, STATUS_LABEL[g.completion_status]].filter(Boolean);
    let ov = view.querySelector("#fs-overlay");
    if (!ov) { ov = document.createElement("div"); ov.id = "fs-overlay"; ov.className = "fs-overlay"; root.appendChild(ov); }
    // C2: the trailer (or key-art fallback) fills the screen; title/badges/facts
    // and the Play/Details actions collapse into a slim gradient bar at the bottom.
    // The overlay covers the action bar, so by touch it had no way back at all
    // `.fs-ov-back`, top-left, is drawn only in `.touch` — a pad has B.
    ov.innerHTML = `
      <div class="fs-ov-bg"${art ? ` style="background-image:url('${cssUrl(art)}');${bgPos(g)}"` : ""}></div>
      <div class="fs-ov-grad"></div>
      <div class="fs-ov-bar">
        <div class="fs-ov-bar-main">
          ${g.logo_path ? `<img class="fs-ov-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                        : `<h1>${esc(g.title)}</h1>`}
          <div class="fs-ov-bar-meta">
            ${ctrlPillHTML(g, 16)}
            ${g.favorite ? favChipHTML() : ""}
            ${g.installed ? "" : `<span class="fs-hero-ni">Not installed</span>`}
          </div>
          <p class="fs-ov-facts">${facts.map(esc).join("&nbsp;·&nbsp;")}</p>
        </div>
        <div class="fs-ov-actions">
          <button class="fs-ov-play" ${g.installed ? "" : "disabled"}>
            ${icon("play", { fill: true })} ${g.installed ? "Play" : "Not installed"} ${c.glyKbd("select")}</button>
          <button class="fs-ov-more">${icon("more")} Details ${c.glyKbd("x")}</button>
        </div>
      </div>
      <button class="fs-ov-back">${icon("back", { size: 17 })} Back ${c.glyKbd("back")}</button>`;
    ov.hidden = false;
    paintUpdatePill(ov, g, () => !ov.hidden && c.overlayGame()?.id === g.id);
    // bind by class, not id — the nav's genre "More▾" button already owns id="fs-more"
    ov.querySelector(".fs-ov-play")?.addEventListener("click", c.playFocused);
    ov.querySelector(".fs-ov-more")?.addEventListener("click", () => c.openCouchDetail(g));
    ov.querySelector(".fs-ov-back")?.addEventListener("click", () => c.onBack());
    c.mountTrailer(ov, g, ov.querySelector(".fs-ov-grad"), true);   // trailer + Y mute hint
    c.renderActbar();
  }
  function closeOverlay() {
    const ov = view.querySelector("#fs-overlay");
    if (ov) { ov.hidden = true; ov.querySelector(".fs-trailer")?.remove(); }
    c.stopTrailer();
    c.stack.drop("overlay");
    c.renderActbar();
    root.focus();
  }

  Object.assign(c, { openOverlay });

  return [{
    kind: "overlay",
    layer: true,
    features: [],
    render: () => {},        // a layer paints itself when it opens
    quietDir: true,          // a direction on the overlay moves nothing and makes no blip
    onDir: () => true,
    onSelect() { c.playFocused(); },
    onBack() { closeOverlay(); return true; },
    onAux: (_c, which) => (which === "x" ? c.auxX() : c.toggleTrailerMute()),
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Play") + h("x", GLY.x, "Details")
      + h("y", GLY.y, c.trailerMuted ? "Unmute" : "Mute") + h("fav", GLY.fav, c.favLabel())
      + h("back", GLY.back, "Back"),
  }];
}
