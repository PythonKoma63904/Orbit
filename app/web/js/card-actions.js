// Shared hover actions for a game card — so a card is favourite-able and
// launchable EVERYWHERE it appears (home shelves, collections, …), not only in
// the library. Mirrors the library poster: a Favourite heart + a primary
// Play (installed) / Install (owned-not-installed) button, plus the right-click
// context menu. Cards opt in by appending cardActionsHTML(g) inside a
// position:relative card and calling wireCardActions(el, g) after setting innerHTML.
import { icon } from "./icons.js";
import { appAlert, appConfirm, appPrompt, appChoice } from "./dialogs.js";
import { launchGame, installGame } from "./api.js";
import { showContextMenu, patchCopies } from "./context-menu.js";

// A quiet "~Nh" time-to-beat chip for a card's bottom-left corner. This is
// How-Long-To-Beat data (how long the GAME takes), never the user's own playtime.
// When only the completionist time is known it says so, instead of claiming
// Skyward Realms Online takes "~1200h to beat" (round 6, option A).
export function hltbChip(g) {
  const main = Number(g.hltb_main_secs) || 0;
  const full = Number(g.hltb_full_secs) || 0;
  const secs = main || full;
  if (!secs) return "";
  const h = Math.round(secs / 3600);
  const to100 = !main && full;
  return `<span class="hltb-chip" data-tip="How long the game takes: ≈ ${h} hours `
    + `${to100 ? "to 100% it" : "to finish the story"} — not your playtime">`
    + `~${h}h${to100 ? " to 100%" : ""}</span>`;
}

// The unlock count on a cover (round 10, `r10-where` D — it is the only one of
// the four surfaces that puts something permanent on the artwork, and it was
// asked for anyway).
//
// It shares the TOP-LEFT lane with the store badge, which is the only lane
// with room at every poster size: the heart owns the top-right, the controller
// badge the bottom-right, and the bottom-left is the hover lane the
// time-to-beat chip was moved into in round 9. Hidden at 0 of 0 — a count on a
// game orbit has no list for is noise on a picture.
// `progress` is one entry of /api/achievements/summary's `games` map.
export function achievementChip(progress) {
  const total = Number(progress?.total) || 0;
  if (total <= 0) return "";
  const unlocked = Math.min(Number(progress?.unlocked) || 0, total);
  return `<span class="ach-chip${unlocked >= total ? " done" : ""}"
    >${unlocked}/${total}</span>`;
}

export function cardActionsHTML(g, size = 16) {
  const ownedNotInstalled = !g.installed && g.owned;
  const primary = g.installed
    ? `<button class="card-act card-play" data-tip="Play" aria-label="Play">${icon("play", { fill: true, size })}</button>`
    : ownedNotInstalled
      ? `<button class="card-act card-install" data-tip="Install" aria-label="Install">${icon("download", { size })}</button>`
      : "";   // not owned & not installed → no primary (just the heart)
  return `<button class="card-fav${g.favorite ? " on" : ""}" data-tip="Favorite" aria-label="Favorite">`
    + `${icon("heart", { fill: !!g.favorite, size: 15 })}</button>${primary}`;
}

export function wireCardActions(el, g, onChange = null) {
  // Home shelves and collection tiles pass no onChange, so a right-click
  // Favorite/Hide changed the server and nothing on screen. Default to
  // repainting this one card (the library passes its own full refresh).
  const changed = onChange || (() => {
    if (g.hidden) { el.remove(); return; }
    const fav = el.querySelector(".card-fav");
    if (fav) {
      fav.classList.toggle("on", !!g.favorite);
      fav.innerHTML = icon("heart", { fill: !!g.favorite, size: 15 });
    }
  });
  el.querySelector(".card-play")?.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    try { await launchGame(g.id); } catch (err) { appAlert(err.message); }
  });
  el.querySelector(".card-install")?.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    try { await installGame(g.id); } catch (err) { appAlert(err.message); }
  });
  // FE-5: the value is decided ONCE, before the request, and a second click
  // while it runs is ignored. Both clicks of a double-click used to send
  // `!g.favorite` from the same stale `g`, then each flipped it on landing — so
  // the server said ♥ and the card said nothing. Every copy behind a merged
  // card gets the heart (Home's tiles are merged), or the other copy keeps the
  // old answer and wins the next merge.
  let favBusy = false;
  el.querySelector(".card-fav")?.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    ev.preventDefault();
    if (favBusy) return;
    favBusy = true;
    const btn = ev.currentTarget;        // currentTarget is null after the await
    const want = !g.favorite;
    try {
      await patchCopies(g, { favorite: want });
      g.favorite = want;
      btn.classList.toggle("on", want);
      btn.innerHTML = icon("heart", { fill: want, size: 15 });
    } catch (err) { appAlert(err.message); }
    finally { favBusy = false; }
  });
  el.addEventListener("contextmenu", (ev) => {
    ev.preventDefault();
    showContextMenu(ev.clientX, ev.clientY, g, changed);
  });
}
