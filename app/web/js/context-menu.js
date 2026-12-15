import { appAlert, appConfirm, appPrompt, appChoice } from "./dialogs.js";
// Reusable right-click context menu for game cards. Vanilla, no deps.
import { deleteGame, installGame, launchGame, openExternal, openGameFolder,
         patchGame, uninstallGame } from "./api.js";
import { icon } from "./icons.js";
import { canRepair, launchFailed, repairFiles } from "./repair.js";
import { esc } from "./text.js";

const PRETTY = { steam: "Steam", epic: "Epic Games", gog: "GOG",
  xbox: "Xbox", battlenet: "Battle.net", ubisoft: "Ubisoft Connect" };

const STATUS = [["plan", "Plan to play"], ["playing", "Playing"],
  ["beaten", "Beaten"], ["completed", "Completed"], ["abandoned", "Abandoned"],
  ["unset", "Clear status"]];

// Every row behind a card. A tile that merges the same game owned on several
// stores carries them all in `_ids` (backlog-derive mergeCopies); anything
// else is just itself.
export const copyIds = (g) => g._ids ?? [g.id];

// Write one change to EVERY copy behind a card (V3). Writing the tile's own id
// changed one store's row: hiding ARK (Steam + Epic) hid the Steam copy, the
// toast said it was gone, and the Epic copy took the tile over on the next
// refresh. Bulk Hide has always sent every id; this is the same rule for one.
export async function patchCopies(g, body) {
  for (const id of copyIds(g)) await patchGame(id, body);
}

let menu = null;

function closeMenu() { if (menu) { menu.remove(); menu = null; } }
document.addEventListener("click", closeMenu);
document.addEventListener("scroll", closeMenu, true);
window.addEventListener("blur", closeMenu);
// Esc closes the menu, and stops there (O3): the app-wide Esc handler also
// closes overlays, so without the stop one press would take down a dialog
// sitting under the menu as well. Capture phase, so it runs before that one.
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !menu) return;
  e.stopPropagation();
  e.preventDefault();
  closeMenu();
}, true);

function btn(ic, label, onClick, danger = false) {
  const b = document.createElement("button");
  if (danger) b.className = "danger";
  b.innerHTML = `${ic}<span>${esc(label)}</span>`;
  b.addEventListener("click", (e) => { e.stopPropagation(); onClick(); });
  return b;
}
function sep() { const d = document.createElement("div"); d.className = "ctx-sep"; return d; }

// A row that opens a flyout to the right. Six statuses inline made the menu
// tall enough to fill half the window.
function submenu(ic, label, buildRows) {
  const wrap = document.createElement("div");
  wrap.className = "ctx-fly";
  const b = btn(ic, label, () => {});
  b.classList.add("ctx-fly-btn");
  b.insertAdjacentHTML("beforeend", icon("chevronRight", { size: 14 }));
  const panel = document.createElement("div");
  panel.className = "ctx-menu ctx-flyout";
  panel.append(...buildRows());
  panel.addEventListener("click", (e) => e.stopPropagation());
  wrap.append(b, panel);
  return wrap;
}

// Uninstalling belongs to whichever launcher owns the game; these are the two
// that take a documented link for it. Everything else gets an honest choice
// instead of a button that quietly does nothing.
// The LINK is built by the server (`POST /api/games/<id>/uninstall`, from the
// row's own provider id). This list only decides which dialog to show first,
// and test_uninstall_route.py holds it to the server's table. (FE-2: the menu
// used to build `steam://uninstall/…` here and send it to /api/open-url, which
// opens http(s) only — so "Uninstall…" had never once worked.)
const UNINSTALL_BY_LAUNCHER = new Set(["steam", "epic"]);

// A real store PAGE, or nothing. `store_url` on a library row is the launcher's
// INSTALL link (`steam://install/…`, `goggalaxy://…`) — every one of its
// rows — so "Open store page" handed it to /api/open-url and got a 400 for
// every game. Steam's page can be named from the app id; for the rest there is
// no page to open, and an honest menu leaves the row out.
function storePage(g) {
  if (/^https?:\/\//.test(g.store_url || "")) return g.store_url;
  if (g.provider === "steam" && /^\d+$/.test(String(g.provider_game_id || ""))) {
    return `https://store.steampowered.com/app/${g.provider_game_id}/`;
  }
  return null;
}
function subLabel(t) {
  const d = document.createElement("div"); d.className = "ctx-sub"; d.textContent = t; return d;
}

// ---- one hide, three meanings (idea-one-hide) -------------------------------
//
// There have always been two unrelated hides here and nothing on screen said
// so: the `hidden` flag on the game (it leaves the library wall) and
// `display.home_excluded` (it stays in the library; Home just stops offering
// it). They were two rows — "Hide" and "Not interested — keep off Home" — and
// the second one only appeared while you were standing on Home, because next
// to a game in All games it read as nonsense on its own.
//
// The mechanisms are untouched. What changed is that the question is asked
// once, out loud: *where* should this stop showing up? Inside that question
// "Home" is a sensible answer from any page, so the route no longer decides
// what you may say.
//
// Each option TOGGLES its own mechanism, so this is also the way back — a
// menu that can only hide is a one-way door, which is what "Not interested"
// was (undo lived on a different screen, in Settings → Home).
const HIDE_MOVES = {
  home: (offHome, offLib) => [!offHome, offLib],
  library: (offHome, offLib) => [offHome, !offLib],
  everywhere: () => [true, true],
  show: () => [false, false],
};

async function askHide(g, onChange) {
  closeMenu();
  const { getSettings, saveDisplay } = await import("./api.js");
  let display = {};
  try { display = (await getSettings()).display || {}; } catch { /* offline */ }
  const list = new Set(display.home_excluded || []);
  const offHome = copyIds(g).some((id) => list.has(id));
  const offLib = !!g.hidden;
  const pick = await appChoice({
    title: g.title,
    message: "Where should this game stop showing up? Nothing is deleted "
      + "either way — it keeps its playtime, notes and artwork.",
    options: [
      { label: offHome ? "Show it on Home again" : "Hide from Home",
        value: "home" },
      { label: offLib ? "Show it in the library again"
                      : "Hide from the library", value: "library" },
      offHome && offLib
        ? { label: "Show it everywhere again", value: "show" }
        : { label: "Hide everywhere", value: "everywhere" },
    ],
  });
  if (!pick || !HIDE_MOVES[pick]) return;
  const [wantHome, wantLib] = HIDE_MOVES[pick](offHome, offLib);
  // Home drops a game when ANY of its copies is on this list (home.js), so
  // "Show it on Home again" has to clear every copy's id, not just this one
  // (done below, on the list as it is when the write goes).
  try {
    if (wantLib !== offLib) {
      // patch the local copy too: the caller's card and this menu both read
      // `g`, so without it a second visit still offers what you just did
      await patchCopies(g, { hidden: wantLib });
      g.hidden = wantLib;
    }
    if (wantHome !== offHome) {
      // The list read above is from BEFORE the dialog, which can stay open
      // for as long as the user likes; sending it (and the whole `display` it came
      // in) wrote back anything changed meanwhile. The list is re-read inside
      // the settings queue and only it is sent.
      const ids = copyIds(g);
      await saveDisplay((d) => {
        const now = new Set(d.home_excluded || []);
        if (wantHome) now.add(g.id);
        else for (const id of ids) now.delete(id);
        return { home_excluded: [...now] };
      });
    }
  } catch (e) { appAlert(e.message); return; }
  onChange();
  // Say where it went AND where to find it — a hide with no stated way back is
  // the thing "Not interested" got wrong (its undo lived on another screen and
  // nothing said so). Library-hidden games live under the sidebar's Hidden
  // entry, where this same menu will offer to show them again.
  const { showToast } = await import("./toast.js");
  const where = wantLib && wantHome ? "hidden everywhere"
    : wantLib ? "hidden from your library"
      : wantHome ? "hidden from Home" : null;
  const back = wantLib ? "Find it under Hidden in the sidebar and right-click "
                       + "it to bring it back"
    : "Right-click it again to bring it back, or clear the list in "
      + "Settings → Home";
  showToast(where
    ? { title: `${g.title} is ${where}`, body: back, ttl: 6000 }
    : { title: `${g.title} is showing again`, ttl: 4000 });
}

export function showContextMenu(x, y, g, onChange = () => {}) {
  closeMenu();
  menu = document.createElement("div");
  menu.className = "ctx-menu";
  const act = async (fn) => {
    closeMenu();
    try { await fn(); onChange(); } catch (e) { appAlert(e.message); }
  };
  // Patch the server AND the local copy: the caller's card (and this menu the
  // next time you open it) reads `g`, so without this the heart never filled,
  // "Hide" still said "Hide", and a second click un-hid what you just hid.
  // Every copy behind the card, too — a heart or a status is the game's.
  const patch = (body) => act(async () => {
    await patchCopies(g, body);
    Object.assign(g, body);
  });
  const rows = [];
  if (g.installed) {
    rows.push(btn(icon("play", { fill: true, size: 15 }), "Play", async () => {
      closeMenu();
      try { await launchGame(g.id); onChange(); } catch (e) { launchFailed(g, e); }
    }));
  } else if (g.owned) {
    rows.push(btn(icon("download", { size: 15 }), "Install", () => act(() => installGame(g.id))));
  }
  rows.push(btn(icon("arrowRight", { size: 15 }), "Open page",
    () => { closeMenu(); location.hash = `#/game/${g.id}`; }));
  rows.push(sep());
  rows.push(btn(icon("heart", { fill: !!g.favorite, size: 15 }),
    g.favorite ? "Unfavorite" : "Favorite",
    () => patch({ favorite: !g.favorite })));
  rows.push(submenu(icon("check", { size: 15 }), "Set status", () =>
    STATUS.map(([v, label]) => btn(
      icon(g.completion_status === v ? "check" : "clock", { size: 14 }), label,
      () => patch({ completion_status: v })))));
  rows.push(sep());
  rows.push(btn(icon("eyeOff", { size: 15 }),
    g.hidden ? "Hidden — change…" : "Hide…", () => askHide(g, onChange)));
  if (g.install_dir) {
    rows.push(btn(icon("folder", { size: 15 }), "Open folder",
      () => act(() => openGameFolder(g.id))));
  }
  // Uninstall's twin: Steam repairs by link, GOG opens on the game,
  // the rest are told which button to press — repair.js.
  if (canRepair(g)) {
    rows.push(btn(icon("wrench", { size: 15 }), "Repair files…",
      () => { closeMenu(); repairFiles(g); }));
  }
  if (g.installed) {
    rows.push(btn(icon("trash", { size: 15 }), "Uninstall…", async () => {
      closeMenu();
      if (UNINSTALL_BY_LAUNCHER.has(g.provider)) {
        if (!await appConfirm(
            `Uninstall "${g.title}"? ${PRETTY[g.provider] || "The launcher"} `
            + "will ask you to confirm as well. Your saves and your play "
            + "history in orbit are not touched.",
            { title: "Uninstall", yes: "Uninstall", danger: true })) return;
        try { await uninstallGame(g.id); } catch (e) { appAlert(e.message); }
        return;
      }
      // no documented URI for this launcher — say so, and offer the two
      // things that actually help
      const pick = await appChoice({
        title: "Uninstall",
        message: `orbit can't uninstall a ${PRETTY[g.provider] || "game"} `
          + "title directly — that launcher doesn't offer a link for it. "
          + "Do it there, or from Windows' Installed apps.",
        options: [
          ...(g.install_dir
            ? [{ label: "Open the game's folder", value: "folder" }] : []),
          { label: "Open Installed apps", value: "apps" },
        ],
      });
      if (pick === "folder") act(() => openGameFolder(g.id));
      if (pick === "apps") uninstallGame(g.id, "apps")
        .catch((e) => appAlert(e.message));
    }, true));
  }
  const page = storePage(g);
  if (page) {
    rows.push(btn(icon("external", { size: 15 }), "Open store page",
      () => act(() => openExternal(page))));
  }
  if (g.provider === "manual") {
    rows.push(btn(icon("trash", { size: 15 }), "Delete", async () => {
      if (await appConfirm(`Delete "${g.title}"? Its play history and save`
                           + " snapshots go with it.",
                           { yes: "Delete", danger: true })) {
        act(() => deleteGame(g.id));
      }
    }, true));
  }
  menu.append(...rows);
  document.body.append(menu);
  const r = menu.getBoundingClientRect();
  const left = Math.min(x, window.innerWidth - r.width - 8);
  menu.style.left = left + "px";
  menu.style.top = Math.min(y, window.innerHeight - r.height - 8) + "px";
  // a flyout needs ~200px to its right; near the edge it folds back instead
  menu.classList.toggle("near-right",
                        left + r.width + 210 > window.innerWidth);
  // …and near the BOTTOM it opens upward (O1): "Set status" hangs six rows down
  // from its own row and ran ~38px off the window with the menu low on screen.
  // The flyout is display:none until hovered, so measure it shown-but-invisible.
  for (const fly of menu.querySelectorAll(".ctx-fly")) {
    const panel = fly.querySelector(".ctx-flyout");
    panel.style.cssText = "display: block; visibility: hidden";
    const h = panel.offsetHeight;
    panel.style.cssText = "";
    const top = fly.getBoundingClientRect().top - 6;     // .ctx-flyout top: -6px
    fly.classList.toggle("near-bottom", top + h > window.innerHeight - 8);
  }
}
