// The couch Quick menu (Start / ☰ / `m`): its lines, the power lines, the
// "Set as wallpaper" picker and — in Guide — the Quick access drawer's cards.
// All of it is drawn by the one sheet (kind "list", couch/sheet.js); this module
// decides what the lines say and do. The lines themselves are the pure model
// `couch-menu-derive.js` (words and order); this page only binds each to its action.
// Moved verbatim out of views/fullscreen.js.
import { getPower, powerAction, getWallpaperScreens, setWallpaper, undoWallpaper,
         patchSettings, getNowPlaying, getBattery, getNotices } from "../../api.js";
import { doneTitle, doneBody, screenLines } from "../../wallpaper-derive.js";
import { tonightCount } from "../../players-derive.js";
import { showToast } from "../../toast.js";
import { pref, setPref } from "../../couch-prefs.js";
import { menuItems as menuLines, HOLD_HINT, LAYOUTS } from "../../couch-menu-derive.js";
import { batteryView } from "../../battery-derive.js";
import { runningTasks, nowPlayingId } from "../../taskbar.js";
import { esc } from "../../text.js";
import { couchError, artOf, playtimeLabel } from "../parts.js";
import { tonight } from "./home.js";

// What setPref needs to persist. Bundled once here so a toggle deep in the
// couch menu doesn't have to know how settings are saved — it flips the cached
// value (which is what the screen reads) and the write follows.
const prefApi = { patchSettings };

// The four cards of the Quick access drawer (Guide). Each is a section with a
// `data-card` name the tests and the CSS read; a read that failed says so.
function quickCards({ game, battery, notices, tasks } = {}) {
  const card = (name, title, body) => `<section class="fs-quick-card" data-card="${name}">
    <h3>${esc(title)}</h3>${body}</section>`;
  let now = `<p class="fs-quick-muted">…</p>`;
  if (game !== undefined) {
    now = game
      ? `<div class="fs-quick-now">${artOf(game) ? `<img src="${artOf(game)}" alt="" loading="lazy">` : ""}
          <div><b>${esc(game.title)}</b><span>${esc(playtimeLabel(game) || "")}</span></div></div>`
      : `<p class="fs-quick-muted">Nothing is running.</p>`;
  }
  let bat = `<p class="fs-quick-muted">…</p>`;
  if (battery === null) bat = `<p class="fs-quick-muted">Couldn't read the battery.</p>`;
  else if (battery) {
    const b = batteryView(battery);
    bat = b.show
      ? `<div class="fs-quick-bat${b.low ? " low" : ""}"><span class="bi"><i style="width:${Math.round(parseFloat(b.text))}%"></i></span>
          <b>${esc(b.text)}</b>${b.charging ? "<span>charging</span>" : ""}</div>`
      : `<p class="fs-quick-muted">No battery on this PC.</p>`;
  }
  let note = `<p class="fs-quick-muted">…</p>`;
  if (notices) note = notices.length
    ? notices.slice(0, 3).map((n) => `<p class="fs-quick-note"><b>${esc(n.title)}</b>${
        n.body ? `<span>${esc(n.body)}</span>` : ""}</p>`).join("")
    : `<p class="fs-quick-muted">All caught up.</p>`;
  const scan = tasks === undefined ? `<p class="fs-quick-muted">…</p>`
    : tasks.length ? tasks.map((t) => `<p class="fs-quick-note">${esc(t)}</p>`).join("")
    : `<p class="fs-quick-muted">Nothing is scanning.</p>`;
  return card("now", "Now playing", now) + card("battery", "This PC", bat)
    + card("notices", `Notifications${notices?.length ? ` · ${notices.length} new` : ""}`, note)
    + card("scan", "Scanning", scan);
}

// The ☰ menu is a list (kind "list", sheet.js); its own features are the
// power line (Sleep · Restart · Shut down) that Quick access hosts.
export const menuHomes = { features: ["sys-power"] };

export function install(c) {
  const { sheet } = c;
  // Start opens this list in the drawer's form under Guide; the words depend on the layout
  const heading = () => (c.shell.menuStyle === "drawer" ? "Quick access" : "Quick menu");

  // ---------- LIST overlay (Quick menu) ----------
  function openMenu() {
    c.leaveZone();
    if (c.at("list")) { c.closeList(); return; }   // toggle
    if (c.at("nav")) c.closeNav();                 // one drawer at a time
    // the mouse can reach Menu past the exit prompt; choosing something else
    // is a "stay", and the prompt must not float over the menu
    if (c.at("exit")) c.closeExitConfirm();
    // The game the menu was opened ABOUT rides on the menu's own entry (like
    // the detail/overlay screens keep theirs), asked for BEFORE the push: once
    // the list is on top, focusedGame() only answers for an overlay.
    const game = c.focusedGame();
    const drawer = c.shell.menuStyle === "drawer";
    const want = heading();
    const entry = c.openList({ heading: want, focus: 0, entry: { game, drawer },
                               items: menuItems });
    if (drawer) loadCards(entry);
    // The power lines say which game is still running. Asked once
    // per opening — the server asks again when A is held, so a game started
    // meanwhile is still refused.
    getPower().then((p) => {
      if (c.stack.screen("list") !== entry || sheet.heading !== want) return;
      entry.running = p.running;
      rebuild();
    }).catch(() => {});
  }
  const menuGame = () => c.stack.screen("list")?.game || null;
  const rebuild = () => { sheet.items = menuItems(); c.renderList(); };

  // The lines: couch-menu-derive.js says what each is and its next value; here
  // each line gets the action it has always had; Layout opens the chooser's
  // sheet, which swaps the shell live behind it.
  function menuItems() {
    const entry = c.stack.screen("list") || {};
    const lines = menuLines({
      game: menuGame(),
      genres: c.browseableGenres().length,
      party: tonightCount(tonight.get(), Date.now()),
      prefs: { hideNoController: pref("hideNoController"), cardSize: pref("cardSize"),
               sounds: pref("sounds"), openOn: pref("openOn"),
               attractIdleMins: pref("attractIdleMins"), attractPool: pref("attractPool"),
               layout: pref("layout") },
      running: !!entry.running,
      nowPlaying: nowPlayingId() != null,
    });
    return lines.map(lineItem);
  }
  function lineItem(l) {
    if (l.kind === "hold") return { label: l.label, hold: l.hold, holdHint: HOLD_HINT[l.hold],
      blocked: l.blocked, fire: () => firePower(l.hold, l.doing, l.failed) };
    switch (l.id) {
      case "exit": return { label: l.label, do: () => c.exit() };
      case "achievements": return { label: l.label, do: () => c.openAchievements() };
      case "wallpaper": return { label: l.label, do: () => openWallpaperList(menuGame()) };
      case "genres": return { label: l.label, do: () => c.openGenrePicker() };
      case "close": return { label: l.label, do: () => c.closeList() };
      case "layout": return { label: l.label, do: () => openLayoutSheet() };
      case "settings": return { label: l.label, do: () => c.openSettings() };
      case "nowplaying": return { label: l.label, do: () => c.openPage({ kind: "nowplaying" }) };
      // "How many of you tonight?" — cycles like every line here, and
      // Home behind the menu grows (or loses) its "Tonight, N of you" row as the user
      // presses. It runs out by itself at 6 a.m. (tonightCount).
      case "tonight":
        return { label: l.label, do: () => {
          tonight.set({ n: l.next, at: Date.now() });
          if (c.stageAt("home") && c.dest().id === "home") c.refreshHomeRows();
          rebuild();
        } };
      // the cycle lines: one pref, stepped to `next`, the line repainted in place.
      // Hide-keyboard-only re-filters the view live; card size re-applies the
      // pixel values so the wall change is seen as the user presses.
      case "hideNoController":
        return { label: l.label, do: () => {
          setPref("hideNoController", l.next, prefApi); c.applyKbdFilter(); rebuild(); } };
      case "cardSize":
        return { label: l.label, do: () => {
          setPref("cardSize", l.next, prefApi); c.applyCardSize();
          if (c.stageAt("home")) c.fitHome();
          rebuild(); } };
      case "sounds":
        return { label: l.label, do: () => { setPref("sounds", l.next, prefApi); rebuild(); } };
      case "openOn":
        return { label: l.label, do: () => { setPref("openOn", l.next, prefApi); rebuild(); } };
      case "attractIdleMins":
        return { label: l.label, do: () => { setPref("attractIdleMins", l.next, prefApi); rebuild(); } };
      case "attractPool":
        return { label: l.label, do: () => { setPref("attractPool", l.next, prefApi); rebuild(); } };
      default:
        return { label: l.label, do: () => rebuild() };
    }
  }

  // The drawer's cards: what is running, the PC's battery, the unseen notices,
  // and what the desktop's task strip is doing. Painted in place when they land.
  function loadCards(entry) {
    entry.cards = quickCards({});
    Promise.all([getNowPlaying(), getBattery(), getNotices()].map((p) => p.catch(() => null)))
      .then(([np, bat, notes]) => {
        if (c.stack.screen("list") !== entry) return;
        entry.cards = quickCards({
          game: np ? (np.game || null) : null,
          battery: bat, notices: notes ? (notes.unseen || []) : null,
          tasks: runningTasks(),
        });
        c.renderList();
      });
  }
  // ☰ → Layout: the same list, re-filled. Moving between the three swaps the
  // shell live behind it (engine setShell): the stack and the focused game
  // survive. A keeps the layout (the setting), B or Back puts back the one it
  // came in with — the drawn shell, which is Guide while a layout is unshipped.
  function openLayoutSheet() {
    const came = c.shell.id;
    const saved = pref("layout");
    sheet.heading = "Layout";
    sheet.focus = Math.max(0, LAYOUTS.findIndex((l) => l.id === saved));
    sheet.cancel = () => c.setShell(came);
    sheet.items = [
      ...LAYOUTS.map((l) => ({
        label: `${l.label} · ${l.tagline}`,
        focus: () => c.setShell(l.id),
        do: () => { sheet.cancel = null; setPref("layout", l.id, prefApi); c.closeList(); },
      })),
      { label: "Back", do: () => {
        sheet.cancel?.(); sheet.cancel = null;
        sheet.heading = "Quick menu"; sheet.focus = 0; rebuild(); } },
    ];
    c.renderList();
  }
  async function firePower(hold, doing, failed) {
    c.closeList();
    showToast({ title: doing, icon: "power" });
    try { await powerAction(hold); }
    catch (err) { couchError(failed, err); }
  }

  // ---------- "Set as wallpaper" (the Wallpaper room's couch half) ----------
  // The same list, re-filled: one line per screen with its honest sharpness,
  // one for across all of them, and Back to the menu. The server decides
  // everything about the picture (app/wallpaper.py), exactly as on the desktop.
  let wallpaperUndo = false;   // this couch session changed it: offer it back
  async function openWallpaperList(g) {
    let data;
    try { data = await getWallpaperScreens(g.id); }
    catch (err) { couchError("Couldn't read your screens", err); return; }
    if (menuGame() !== g) return;                  // the menu closed meanwhile
    if (!data.art || !data.screens?.length) {
      couchError("Couldn't set the wallpaper",
                 { message: data.art_error || "orbit can't see any screens right now." });
      return;
    }
    sheet.heading = `Set ${g.title} as wallpaper`;
    sheet.focus = 0;
    sheet.items = [
      ...screenLines(data, { pick: (s) => setCouchWallpaper(g, s.id),
                             span: () => setCouchWallpaper(g, "span") }),
      ...(wallpaperUndo ? [{ label: "Put my old wallpaper back", do: async () => {
        c.closeList();
        try {
          await undoWallpaper();
          wallpaperUndo = false;
          showToast({ title: "Your old wallpaper is back", icon: "monitor" });
        } catch (err) { couchError("Couldn't put it back", err); }
      } }] : []),
      { label: "Back", do: () => {
        sheet.heading = heading(); sheet.focus = 0; rebuild(); } },
    ];
    c.renderList();
  }
  async function setCouchWallpaper(g, target) {
    c.closeList();
    try {
      const res = await setWallpaper(g.id, target);
      wallpaperUndo = true;
      showToast({ title: doneTitle(res.title, res.set), body: doneBody(res.set),
                  icon: "monitor" });
    } catch (err) { couchError("Couldn't set the wallpaper", err); }
  }

  Object.assign(c, { openMenu });
  return [];
}
