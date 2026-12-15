// "Your saves" on a game's page: the picture each
// save keeps, newest first — a factory save, a character and its level.
// The server reads the game's own save folder when the page opens
// (app/save_pictures.py); a game it can't read gets no row at all.
//
// Built from the shelf parts that already exist, not new ones: the Home
// `.wide-card` (its lift is registered in test_card_hover_clearance and the
// `.home-strip` scroller reserves room for it), strip-nav.js for the arrows
// and whole-card fitting, and the game page's own #lightbox for a click.
import { getGameSaves } from "./api.js";
import { attachStripNav } from "./strip-nav.js";
import { esc } from "./text.js";
import { WIDTHS } from "./game-art.js";
import { saveCaption, savePictureUrl } from "./saves-derive.js";

function saveTile(gameId, save, openLightbox) {
  const { title, facts } = saveCaption(save);
  const el = document.createElement("article");
  el.className = "wide-card save-card";
  el.innerHTML = `
    <img class="wide-art" loading="lazy" decoding="async"
         src="${esc(savePictureUrl(gameId, save.name, WIDTHS.home))}" alt="">
    <div class="wide-shade"></div>
    <h3 class="wide-title">${esc(title)}</h3>
    ${facts ? `<span class="save-facts">${esc(facts)}</span>` : ""}`;
  el.addEventListener("click", () =>
    openLightbox(savePictureUrl(gameId, save.name, WIDTHS.hero)));
  return el;
}

/** Fill #saves-section of a rendered game page. Fail-soft and quiet: the page
 *  is complete without it. `stale()` is the page's own "did the user leave?". */
export function mountSavePictures(view, gameId, { stale, openLightbox }) {
  getGameSaves(gameId).then((res) => {
    const saves = res?.saves ?? [];
    if (stale() || !saves.length) return;
    const section = view.querySelector("#saves-section");
    const strip = view.querySelector("#saves-strip");
    if (!section || !strip) return;
    const count = () => {
      view.querySelector("#saves-count").textContent =
        `${strip.children.length} · newest first`;
    };
    strip.replaceChildren(...saves.map((s) => saveTile(gameId, s, openLightbox)));
    // a save deleted since the list was read loses its tile, not a broken one
    for (const img of strip.querySelectorAll(".wide-art")) {
      img.addEventListener("error", () => {
        img.closest(".save-card")?.remove();
        if (!strip.children.length) section.hidden = true;
        count();
      }, { once: true });
    }
    count();
    section.hidden = false;
    attachStripNav(strip);
  }).catch(() => { /* fail-soft: no row */ });
}
