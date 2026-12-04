// Discover — browse the PC Game Pass catalog (discovery only): add a title to
// your wishlist or open it in the Store. Fail-soft (honest empty state).
import { getGamepassCatalog, addWishlistItem, openExternal, getGames } from "../api.js";
import { renderSidebarNav } from "../nav.js";
import { presetFilter } from "./library.js";
import { icon } from "../icons.js";
import { revealOnScroll } from "../reveal.js";
import { skeletonCards, spinner } from "../loading.js";
import { esc } from "../text.js";

function catalogCard(g) {
  const el = document.createElement("article");
  el.className = "disc-card";
  el.innerHTML = (g.cover
    ? `<img loading="lazy" src="${esc(g.cover)}" alt="">`
    : `<div class="ph"><span>${esc(g.title)}</span></div>`)
    + `<div class="disc-cap">${esc(g.title)}</div>
       <div class="disc-actions">
         <button class="disc-wish">${icon("plus", { size: 14 })} Wishlist</button>
         <button class="disc-store ghost">Store</button>
       </div>`;
  el.querySelector(".disc-wish").addEventListener("click", async (ev) => {
    const b = ev.currentTarget;
    b.disabled = true; b.innerHTML = `${spinner()} Adding…`;
    try {
      await addWishlistItem({ title: g.title, url: g.store_url, cover_url: g.cover });
      b.textContent = "On wishlist ✓";
    } catch (err) { b.disabled = false; b.textContent = err.message; }
  });
  el.querySelector(".disc-store").addEventListener("click",
    () => openExternal(g.store_url).catch(() => {}));
  // Whole-tile click opens the Store (every other tile in the app is clickable;
  // the cover used to be dead here). The Wishlist/Store buttons keep their own
  // actions — bail if the click landed on one of them.
  el.addEventListener("click", (ev) => {
    if (ev.target.closest("button")) return;
    openExternal(g.store_url).catch(() => {});
  });
  return el;
}

export async function renderDiscover(view) {
  getGames().then(async (games) => {
    const hidden = await getGames(true).catch(() => []);
    if (!view.isConnected) return;     // you left before it landed (V12)
    renderSidebarNav({
      games, hiddenGames: hidden, active: { kind: "home" },
      goLibrary: (next) => { presetFilter(next); location.hash = "#/library"; },
    });
  });
  view.innerHTML = `
    <div class="discover">
      <header class="discover-head">
        <button id="back" class="icon-btn">${icon("back")}</button>
        <div>
          <h1>On PC Game Pass</h1>
          <p class="hint">Discovery only — add to your wishlist or open in the Store.</p>
        </div>
      </header>
      <div class="discover-grid" id="disc-grid">${skeletonCards(12, "skel-poster")}</div>
    </div>`;
  view.querySelector("#back").addEventListener("click", () => history.back());
  const grid = view.querySelector("#disc-grid");
  try {
    const { games } = await getGamepassCatalog();
    if (!view.isConnected) return;
    if (!games || !games.length) {
      grid.innerHTML = `<p class="hint">Couldn't load the Game Pass catalog right
        now — it's an unofficial source, so it may be temporarily unavailable.</p>`;
      return;
    }
    grid.replaceChildren(...games.map(catalogCard));
    revealOnScroll([...grid.children]);   // cards cascade in as you scroll
  } catch {
    grid.innerHTML = `<p class="hint">Couldn't load the catalog.</p>`;
  }
}
