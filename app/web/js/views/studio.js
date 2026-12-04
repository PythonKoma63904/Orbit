import { appAlert, appConfirm, appPrompt, appChoice } from "../dialogs.js";
// Studio page (wave 4, binding note): one maker, their games —
// owned ones badged, the rest link out. #/studio/<companyId>?n=<name>
import { getStudioGames, getStudios, unfollowStudio, openExternal }
  from "../api.js";
import { icon } from "../icons.js";
import { revealOnScroll } from "../reveal.js";
import { esc } from "../text.js";

export async function renderStudio(view, params) {
  const [idPart] = String(params[0] || "").split("?");
  const cid = Number(idPart);
  const name = new URLSearchParams(
    String(params[0] || "").split("?")[1] || "").get("n") || "Studio";
  const { loadingPane } = await import("../loading.js");
  view.innerHTML = `<header id="topbar">
      <button id="back" class="icon-btn">${icon("back")}</button>
      <h1 class="view-title">${esc(name)}</h1><span class="spacer"></span>
    </header>${loadingPane("Looking up their games…")}`;
  view.querySelector("#back").addEventListener("click", () => history.back());

  const [{ games }, { studios }] = await Promise.all([
    getStudioGames(cid).catch(() => ({ games: [] })),
    getStudios().catch(() => ({ studios: [] })),
  ]);
  const ownedCount = games.filter((g) => g.owned).length;
  const followed = (studios || []).some((s) => s.id === cid);

  view.innerHTML = `
    <header id="topbar">
      <button id="back" class="icon-btn">${icon("back")}</button>
      <h1 class="view-title">${esc(name)}</h1>
      <span class="spacer"></span>
      ${followed ? `<button id="unfollow" class="ghost">Unfollow — stop
        watching their releases</button>` : ""}
    </header>
    <p class="hint" style="margin:0;padding:16px var(--page-pad) 0">${games.length
      ? `Their best-known games — you own ${ownedCount} of them.`
      : "Nothing found for this studio (or the metadata keys are missing)."}</p>
    <section id="grid">
      ${games.map((g) => `
        <article class="poster st-card" data-owned="${g.owned}" data-url="${esc(
          `https://store.steampowered.com/search/?term=${encodeURIComponent(g.name)}`)}">
          ${g.cover_url
            ? `<img class="poster-art" loading="lazy" src="${esc(g.cover_url)}" alt="">`
            : `<div class="poster-art placeholder"><span>${esc(g.name)}</span></div>`}
          ${g.owned ? `<span class="chip owned-chip">${icon("check", { size: 13 })} in library</span>` : ""}
          <div class="st-meta"><b>${esc(g.name)}</b>
            <span>${g.year || ""}${g.rating ? ` · ★ ${g.rating}` : ""}</span></div>
        </article>`).join("")}
    </section>`;
  view.querySelector("#back").addEventListener("click", () => history.back());
  view.querySelector("#unfollow")?.addEventListener("click", async () => {
    try { await unfollowStudio(cid); location.hash = "#/"; }
    catch (e) { appAlert(e.message); }
  });
  view.querySelectorAll(".st-card").forEach((el) => {
    el.addEventListener("click", () => {
      openExternal(el.dataset.url).catch(() => {});
    });
  });
  revealOnScroll([...view.querySelectorAll(".st-card")]);
}
