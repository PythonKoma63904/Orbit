// "Free up space" (wave 8) — installed games, heaviest first, with real
// measured sizes. Uninstalling stays with each launcher (orbit links there).
import { mediaUrl, WIDTHS } from "../game-art.js";
import { getStorage, measureStorage } from "../api.js";
import { appAlert } from "../dialogs.js";
import { lastPlayedMax } from "../game-signals.js";
import { icon } from "../icons.js";
import { errorPane } from "../loading.js";
import { revealOnScroll } from "../reveal.js";
import { esc } from "../text.js";
import { formatSize, barPercent, storageStats } from "../storage-derive.js";

// account-aware: this page nudges you to delete things, so a game with 300 h
// on Steam must never read as "never played" just because orbit didn't time it
const quiet = (g) => {
  const last = lastPlayedMax(g);
  if (!last) return "never played";
  const days = (Date.now() - new Date(last)) / 86400000;
  if (days > 90) return `quiet for ${Math.round(days / 30)} months`;
  if (days > 21) return `quiet for ${Math.round(days / 7)} weeks`;
  return "played recently";
};

export async function renderStorage(view) {
  const { loadingPane } = await import("../loading.js");
  view.innerHTML = loadingPane("Weighing your installs…");
  let games;
  try {
    ({ games } = await getStorage());
  } catch (err) {
    // a raw fetch with no `res.ok` check used to hand `undefined` games to the
    // template, and the router swallows the rejection — the loading pane stayed
    // on screen for good (V2-12)
    if (!view.isConnected) return;
    view.innerHTML = errorPane(`Couldn't load your installs. ${err.message}`);
    view.querySelector("[data-retry]")
      ?.addEventListener("click", () => renderStorage(view));
    return;
  }
  if (!view.isConnected) return;
  // rows that share another row's folder measure the SAME bytes — count once
  const { total, biggest, unmeasured } = storageStats(games);

  view.innerHTML = `
    <header id="topbar">
      <button id="back" class="icon-btn">${icon("back")}</button>
      <h1 class="view-title">Free up space</h1>
      <span class="spacer"></span>
      <span class="hint">${games.length} install${games.length === 1 ? "" : "s"} · ≈ ${formatSize(total)} measured</span>
      ${unmeasured ? `<button id="st-measure" class="ghost">Measure ${unmeasured}
        missing (can take a minute)</button>` : ""}
    </header>
    <div id="st-list">
      ${games.map((g) => `
        <a class="st-row" href="#/game/${g.id}">
          ${g.cover_path ? `<img loading="lazy" src="${mediaUrl(g.cover_path, WIDTHS.thumb)}" alt="">`
            : `<span class="st-noart"></span>`}
          <div class="st-t"><b>${esc(g.title)}</b>
            <span>${g.shares_folder_with
              ? `shares ${esc(g.shares_folder_with)}'s folder`
              : quiet(g)}</span></div>
          <div class="st-bar"><i style="width:${g.shares_folder_with
            ? 0 : barPercent(g.install_size_bytes, biggest)}%"></i></div>
          <b class="st-gb">${g.shares_folder_with
            ? "—" : formatSize(g.install_size_bytes)}</b>
        </a>`).join("")}
    </div>
    <p class="hint" style="padding:8px 4px">Click a game to open its page —
      uninstalling stays with its own launcher, orbit never deletes game
      files. Sizes refresh on the scheduled scan. Every install is listed on
      its own, so a demo or a test build counts here even where the sidebar's
      Installed shows it as one game with the full version.</p>`;
  view.querySelector("#back").addEventListener("click", () => history.back());
  view.querySelector("#st-measure")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Measuring…";
    try {
      await measureStorage();
    } catch (err) {
      // it used to be `.catch(() => {})` and a re-render, which showed the very
      // same "Measure N missing" button as if nothing had happened
      appAlert(err.message);
      btn.disabled = false;
      btn.textContent = label;
      return;
    }
    if (view.isConnected) renderStorage(view);
  });
  revealOnScroll([...view.querySelectorAll(".st-row")]);
}
