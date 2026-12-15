import { route, start } from "./router.js";
import { bootStep, bootDone } from "./boot-splash.js";
import { hydrateIcons, icon } from "./icons.js";
import { esc } from "./text.js";
import { mountSidebarResizer } from "./sidebar-resize.js";
import { applyDisplay } from "./display-apply.js";
import { watchSelects } from "./select.js";
import { attachTipCard } from "./hover-card.js";
import { applyNav } from "./theme.js";
import { placeChrome } from "./topbar.js";
import { getSettings, patchSettings, getRegion } from "./api.js";
import { setRegion, fmtMoney } from "./money.js";
import { loadPrefs, pref } from "./couch-prefs.js";
import { registerSources } from "./labels.js";
import { startTaskbar } from "./taskbar.js";
// Ctrl+V of a CD key outside a text field opens "Redeem a key" ;
// the module binds its one paste listener when it loads
import "./key-redeem.js";
import { watchIdle } from "./idle.js";
import { initAddGame } from "./add-game.js";
import { focusInto, keepTabIn } from "./dialogs.js";
import { CATS, groupNotes, rich } from "./changelog-derive.js";
import { openPalette, close as closePalette,
         isOpen as paletteOpen } from "./command-palette.js";
import { initBell, closeBellPanel, noticeTitle, askRenamed } from "./notify-bell.js";
import { padStyle, glyphSet } from "./fs-input.js";
import { renderHome } from "./views/home.js";
import { renderLibrary } from "./views/library.js";
import { renderGame } from "./views/game.js";
import { renderSettings } from "./views/settings.js";
import { renderWishlist } from "./views/wishlist.js";
import { renderWishlistGame } from "./views/wishlist-game.js";
import { renderCollection } from "./views/collection.js";
import { renderStats } from "./views/stats.js";
import { renderAchievements } from "./views/achievements.js";
import { renderOnboarding } from "./views/onboarding.js";
import { renderDiscover } from "./views/discover.js";
import { renderStore } from "./views/store.js";
import { renderBacklog } from "./views/backlog.js";
import { renderFullscreen } from "./views/fullscreen.js";
import { renderCalendar } from "./views/calendar.js";
import { renderStudio } from "./views/studio.js";
import { renderStorage } from "./views/storage.js";
import { renderWallpaper } from "./views/wallpaper.js";
import { mediaUrl, WIDTHS } from "./game-art.js";

route("", renderHome);
route("welcome", renderOnboarding);
route("discover", renderDiscover);
route("store", renderStore);
route("backlog", renderBacklog);
route("fullscreen", renderFullscreen);
route("library", renderLibrary);
route("game", renderGame);
route("settings", renderSettings);
route("connections", () => { location.hash = "#/settings/connections"; });
route("wishlist", renderWishlist);
route("wl-game", renderWishlistGame);
route("collection", renderCollection);
route("stats", renderStats);
route("achievements", renderAchievements);
route("calendar", renderCalendar);
route("studio", renderStudio);
route("storage", renderStorage);
route("wallpaper", renderWallpaper);

// boot: apply prefs (accent + start page) BEFORE first render to avoid a flash
(async () => {
  // The start-up screen is already on the window (index.html painted it with
  // the shell). From here it names the step actually in progress; reaching
  // this line at all means the ~70 modules above have finished arriving,
  // which on a cold start is the longest single stretch of the wait.
  bootStep("Reading your settings…", 1);
  // A settings read that FAILS is not a first run. It used to fall back to
  // {} — `onboarded` missing — so a hiccup sent the user to the welcome wizard,
  // whose "Save & continue" then wrote three empty keys over the real ones
  // (settings audit S17). Try a few times; if it still won't answer, start
  // on the defaults but never in the wizard.
  let settings = null;
  for (let tries = 0; tries < 4 && !settings; tries++) {
    try { settings = await getSettings(); }
    catch { await new Promise((r) => setTimeout(r, 250 * (tries + 1))); }
  }
  // whose prices every screen shows (Windows' region, or the user's pick) - before
  // anything can draw a price; a failed read leaves Germany's euros
  try { setRegion(await getRegion()); } catch { /* defaults stand */ }
  const settingsRead = !!settings;
  settings ??= {};
  const display = settings.display ?? {};
  bootStep("Setting up your look…", 2);
  registerSources(Object.fromEntries(
    (settings.scan_roots ?? []).map((r) => [r.id, r.name])));
  applyDisplay(display);          // theme, accent, motion, covers, rail — before paint
  watchIdle();                    // asleep while nobody is looking (idle.js)
  // Couch prefs into memory (and migrated out of localStorage on first run)
  // before anything can ask for one — the gamepad listener below reads them
  // synchronously and cannot await.
  await loadPrefs({ getSettings, patchSettings, storage: window.localStorage });
  if (settingsRead && !settings.onboarded
      && ["", "#", "#/"].includes(location.hash)) {
    location.hash = "#/welcome";                       // first run → wizard
  } else if ((display.start_page === "library"
              || (display.nav ?? {}).home === false)
      && ["", "#", "#/"].includes(location.hash)) {
    // Home switched off also means "don't start me there" — otherwise the
    // first thing the user sees every launch is the page the user turned off.
    location.hash = "#/library";
  }
  // Name the screen actually being built — a first run opens the wizard, not
  // the library, and the line must not claim otherwise.
  const first = location.hash.replace(/^#\/?/, "").split("/")[0];
  bootStep(first === "welcome" ? "Getting you set up…"
    : first === "library" ? "Opening your library…"
    : "Loading your games…", 3);
  // The router says when the first view's data has landed; that is the moment
  // there is something real underneath, so that is when the screen goes.
  document.addEventListener("orbit:view-ready", () => bootDone(), { once: true });
  try {
    start();
  } catch (err) {
    bootDone();      // a broken boot must not leave the user watching a logo spin
    throw err;
  }
  startTaskbar();
  if (!settingsRead) {
    import("./toast.js").then(({ showToast }) => showToast({
      title: "orbit couldn't read your settings",
      body: "It is showing the standard look for now — nothing was changed. "
        + "Restart orbit; if this keeps happening, see the log.", ttl: 10000 }))
      .catch(() => {});
  }
  initAddGame();
  hydrateIcons();
  mountSidebarResizer();
  watchSelects();
  // Every [data-tip] in the app, drawn by the one card that cannot be
  // clipped. Delegated from <body>, so views that render later are covered
  // without each of them having to remember.
  attachTipCard(document.body);
  applyNav(display.nav);
  startDropWatch();
  initChangelog();
  try { initBell(); } catch { /* the bell is a convenience — never the boot */ }
})();

// Version pill + changelog: the pill under the brand
// shows the current version; clicking it opens the WHOLE story — every
// version back to day one, all on one page. Single source of truth:
// /changelog.json (the installer reads the same file).
async function initChangelog() {
  let log = [];
  try { log = await (await fetch("/changelog.json")).json(); } catch { return; }
  if (!Array.isArray(log) || !log.length) return;
  const pill = document.getElementById("version-pill");
  pill.textContent = `v${log[0].version}`;
  pill.hidden = false;
  // The bottom corner sat ON the Settings row (unclickable).
  // Move the pill to be the LAST line of the sidebar footer — its own space,
  // right under Settings, with clear click room.
  placeChrome();                     // the rail's footer, or the top bar's tools
  const modal = document.getElementById("changelog-modal");
  // Notes sorted into New / Changed / Fixed cards: changelog-derive.js.
  // Two-pane window with the "touch warmer"
  // finish: soft tinted bands + coloured icon badges + a small
  // "N new · N changed · N fixed" summary. Tasteful colour, not overdone.
  const rail = document.getElementById("cl-rail");
  const notesPane = document.getElementById("cl-notes");
  document.querySelector(".cl-spark").innerHTML = icon("sparkles", { size: 17 });
  const showVersion = (v) => {
    const { groups, rest } = groupNotes(v.notes);
    const summary = CATS.map(([, label, , key], i) => groups[i].length
      ? `<span class="cl-sum-${key}">${groups[i].length} ${label.toLowerCase()}</span>`
      : "").join("");
    const sections = CATS.map(([, label, ic, key], i) => {
      if (!groups[i].length) return "";
      return `<div class="cl-sec cl-g-${key}">
        <div class="cl-sh">
          <span class="cl-badge cl-b-${key}">${icon(ic, { size: 15 })}</span>
          <span class="cl-lbl">${esc(label)}</span>
          <span class="cl-n">${groups[i].length}</span>
        </div>
        <ul>${groups[i].map((n) => `<li>${rich(n)}</li>`).join("")}</ul>
      </div>`;
    }).join("");
    // Announcement style: a headline, ONE line saying what the update
    // brings, then the cards. Text goes through rich() — escaped, then **bold**.
    notesPane.innerHTML = `
      <h3>${rich(v.title || `Version ${v.version}`)}</h3>
      ${v.intro ? `<p class="cl-intro">${rich(v.intro)}</p>` : ""}
      <p class="cl-vsub">v${esc(v.version)} · ${esc(v.date)}</p>
      ${summary ? `<div class="cl-sum">${summary}</div>` : ""}
      ${sections}
      ${rest.length ? `<div class="cl-sec"><ul>${rest.map((n) =>
        `<li>${rich(n)}</li>`).join("")}</ul></div>` : ""}`;
    notesPane.scrollTop = 0;
  };
  pill.addEventListener("click", () => {
    document.getElementById("cl-current").textContent = `v${log[0].version}`;
    document.getElementById("cl-count").textContent =
      `${log.length} version${log.length === 1 ? "" : "s"} · newest first`;
    rail.replaceChildren(...log.map((v, i) => {
      const b = document.createElement("button");
      b.className = "cl-railbtn" + (i === 0 ? " on" : "");
      b.innerHTML = `v${esc(v.version)}${i === 0
        ? '<span class="cl-latest">Latest</span>' : ""}<span class="d">${esc(v.date)}</span>`;
      b.addEventListener("click", () => {
        rail.querySelectorAll(".cl-railbtn").forEach((x) => x.classList.remove("on"));
        b.classList.add("on");
        showVersion(v);
      });
      return b;
    }));
    showVersion(log[0]);
    modal.hidden = false;
    // The keyboard goes in with it, and back to the pill when it closes —
    // it used to stay on the page under the scrim.
    giveBack = focusInto(document.getElementById("cl-close"));
  });
  let giveBack = () => {};
  // Every way out — Close, the backdrop, and Esc (app-wide, which clicks the
  // backdrop) — comes through here.
  const close = () => { modal.hidden = true; giveBack(); giveBack = () => {}; };
  document.getElementById("cl-close").addEventListener("click", close);
  modal.addEventListener("click", (ev) => {
    if (ev.target === modal) close();
  });
}

// Wishlist price-drop toasts — app-wide, wherever you are. The feed
// route is DB-only (the ITAD check runs on the scan cycle), so polling is
// cheap; each drop toasts once (ack) and re-toasts only on a NEW lower price.
// The notification STYLE is a setting —
//   "toast" (in-app, default) · "windows" (tray balloon) · "silent"
//   (nothing pops; the sidebar bell collects them unread).
function startDropWatch() {
  const tick = async () => {
    if (location.hash.startsWith("#/fullscreen")) return;   // never over couch
    try {
      const { getWishlistDrops, ackWishlistDrop, openExternal, getSettings,
              notifyNative } = await import("./api.js");
      const style = (await getSettings().catch(() => ({})))
        .display?.notifications ?? "toast";
      if (style === "silent") return;   // the bell carries them, unread
      const { showToast } = await import("./toast.js");
      // This tick is the ONE place that pops anything (the scan cycle used to
      // fire its own tray balloon as well, which ignored "silent" and doubled
      // every other style). Minimized to the tray → an in-app toast is a
      // notification nobody can see, so use the balloon then too.
      const native = style === "windows" || document.hidden;
      // `ack` runs ONLY once the notice has really reached the user: the toast is on
      // screen (a queued one counts when its turn comes), or the tray balloon went
      // up (`ok: true`). Anything else stays UNSEEN — for the bell, and for the
      // next tick. It used to be acked the moment it was handed over, so a tray
      // that was not up (`ok: false`) or a toast stuck in the queue lost the
      // notice for good (S16).
      const deliver = (t, ack) => {
        if (native) {
          notifyNative(t.title, t.body)
            .then((r) => { if (r && r.ok) ack(); })
            .catch(() => {});
        } else {
          showToast({ ...t, onShown: ack });
        }
      };
      const { unseen } = await getWishlistDrops();
      for (const it of (unseen || []).slice(0, 3)) {   // never a toast wall
        const price = fmtMoney(it.notified_price_cents, it.currency);
        const below = it.alert_active && it.alert_below_cents != null
          && it.notified_price_cents <= it.alert_below_cents;
        deliver({
          // the note belongs to the TITLE. Written `icon: "bell" + (below…)` it
          // was concatenated onto the icon name instead, so the alert the user asked
          // for lost its headline and `icon()` fell back to a gamepad.
          title: `${it.title} — ${price}`
            + (below ? ` (below your ${fmtMoney(it.alert_below_cents, it.currency, { whole: true })})` : ""),
          icon: "bell",
          body: `${it.last_price_cut ? `−${it.last_price_cut}% · ` : ""}`
            + `${it.last_price_shop || "store"} — click to open the deal`,
          img: mediaUrl(it.cover_path, WIDTHS.thumb) || null,
          onClick: () => { openExternal(it.last_price_url).catch(() => {}); },
        }, () => ackWishlistDrop(it.id).catch(() => {}));
      }
      // generic one-shot notices (release day / freebies /
      // free-right-now / bundle matches) share the same tick + budget
      const { getNotices, ackNotice } = await import("./api.js");
      const feed = await getNotices();
      // QUIET kinds never pop: they wait in the bell, unread (the bell's badge
      // counts them). "Out of Early Access" is news for when the user looks, not an
      // interruption — filtered BEFORE the three-toast budget,
      // or one would eat a slot and never be shown.
      const QUIET = new Set(["early_access"]);
      for (const n of (feed.unseen || []).filter((x) => !QUIET.has(x.kind)).slice(0, 3)) {
        deliver({
          title: noticeTitle(n.title), body: n.body, img: n.image || null,
          // a renamed game folder is a QUESTION, asked in orbit itself — and
          // so is "orbit X is ready" (restart and update now? update.js)
          onClick: n.kind === "moved" ? askRenamed
            : n.kind === "update" ? () => {
              import("./update.js").then((m) => m.restartToUpdate()).catch(() => {});
            }
            : n.url ? () => { openExternal(n.url).catch(() => {}); } : null,
        }, () => ackNotice(n.id).catch(() => {}));
      }
    } catch { /* transient — next tick catches up */ }
  };
  setInterval(tick, 90000);
  setTimeout(tick, 5000);
}

// The overlay painted on top: highest z-index, and on a tie (every `.overlay`
// is 31) the one later in the page — that is what paint order IS, and a dialog
// is appended to <body> when it opens, after the static ones.
function topmostOverlay() {
  let top = null, topZ = -Infinity;
  for (const o of document.querySelectorAll(
      ".overlay:not([hidden]), #lightbox:not([hidden])")) {
    const z = Number.parseInt(getComputedStyle(o).zIndex, 10) || 0;
    if (z >= topZ) { top = o; topZ = z; }
  }
  return top;
}

// Global keyboard shortcuts: Ctrl/Cmd+K command palette, "/" focus search,
// Esc closes the top layer (palette → bell panel → overlay → filter panel →
// a pick-several bar).
document.addEventListener("keydown", (e) => {
  // Tab stays inside the pop-up on top (couch mode moves its own focus and
  // has already claimed the key).
  if (e.key === "Tab" && !e.defaultPrevented) {
    const top = topmostOverlay();
    if (top) keepTabIn(top, e);
    return;
  }
  const t = e.target;
  const typing = ["input", "textarea"].includes((t.tagName || "").toLowerCase())
    || t.isContentEditable;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault(); openPalette(); return;
  }
  if (e.key === "Escape") {
    // ONE press closes ONE thing: the topmost layer. It used to close every
    // open overlay at once (the art picker AND the alert under it), and the
    // palette's Escape took the window it had been opened over along with it.
    if (paletteOpen()) { closePalette(); return; }       // floats above everything
    if (closeBellPanel()) return;
    // An open dropdown answers Escape itself (select.js, a window listener that
    // runs after this one); closing the pop-up it sits in as well is two layers.
    if (document.querySelector(".sel-pop:not([hidden])")) return;
    const top = topmostOverlay();
    if (top) {
      // Close via a synthetic backdrop click first: promise-based overlays
      // (dialogs, art picker, folder review, game picker) resolve their promise
      // in their backdrop-click handler. Blind-hiding them left the awaiting
      // flow frozen when focus sat outside the pop-up (click text → Esc).
      top.click();
      if (top.isConnected && !top.hidden) top.hidden = true;
      return;
    }
    const fp = document.querySelector("#filter-panel");
    if (fp && !fp.hidden) { fp.hidden = true; return; }
    // Then a pick-several mode (library "Select multiple", Backlog "Clear
    // out…"): its bar's own Done, so the view tidies its state the one way.
    document.querySelector("#bulk-bar [data-bulk-done]")?.click();
    return;
  }
  if (typing) return;
  if (e.key === "/") {
    const s = document.querySelector("#search");
    e.preventDefault();
    if (s) s.focus(); else openPalette();
  }
});

// Offer couch mode (which goes OS-fullscreen) when a controller is detected.
// settings display.couch.autoEnter: "prompt" (DEFAULT — a dismissible popup,
// confirmable with A) | "always" (jump straight into fullscreen) | "off".
// Toggleable in Settings → Automation. Never fires if already in couch mode.
let _couchOffer = null;
let _couchOfferActions = null;   // { enter, close } while the offer popup is up
function offerCouchMode() {
  // NOT `const pref = pref(...)`: that shadows the import inside this function
  // and throws on its own initialiser, which would kill couch auto-enter with
  // a ReferenceError only ever reachable with a controller plugged in.
  const mode = pref("autoEnter");
  if (mode === "off" || _couchOffer || location.hash.startsWith("#/fullscreen")) return;
  if (mode === "always") { location.hash = "#/fullscreen"; return; }
  // Show the connected pad's own face-button glyphs (✕/○ for a PlayStation pad,
  // A/B for Xbox) so the prompt matches the controller in the user's hands.
  const padNow = [...(navigator.getGamepads ? navigator.getGamepads() : [])].find((p) => p);
  const GLY = glyphSet(padStyle(padNow?.id));
  const el = document.createElement("div");
  el.className = "couch-offer";
  el.innerHTML = `<span>${icon("gamepad", { size: 18 })} Controller detected — enter couch mode?</span>
    <button id="couch-yes" class="primary">Enter <kbd>${GLY.select}</kbd></button>
    <button id="couch-no">Dismiss <kbd>${GLY.back}</kbd></button>`;
  document.body.appendChild(el);
  _couchOffer = el;
  let prev = false; let ipoll = 0;
  const close = () => { clearInterval(ipoll); clearTimeout(timer); el.remove(); _couchOffer = null; _couchOfferActions = null; };
  const enter = () => { close(); location.hash = "#/fullscreen"; };
  const timer = setTimeout(close, 10000);
  el.querySelector("#couch-yes").addEventListener("click", enter);
  el.querySelector("#couch-no").addEventListener("click", close);
  _couchOfferActions = { enter, close };
  // setInterval, not requestAnimationFrame: rAF is throttled/paused when the
  // window is not focused — which is exactly the state right after leaving couch
  // — so an rAF poll would never see the A/B that confirms the offer. The native
  // XInput watcher (window.__orbitPad) drives confirm/dismiss focus-independently
  // too; this Web poll covers the focused case (e.g. a pad left on at launch).
  ipoll = setInterval(() => {
    const pad = [...(navigator.getGamepads ? navigator.getGamepads() : [])].find((p) => p);
    const a = !!(pad && pad.buttons[0]?.pressed);
    const b = !!(pad && pad.buttons[1]?.pressed);
    if (a && !prev) return enter();
    if (b && !prev) return close();
    prev = a || b;
  }, 80);
}
// Called from the NATIVE XInput watcher (app/controller_watch.py) on desktop
// controller input. The browser Gamepad API is dead while the WebView is
// unfocused (post-couch), so this is the focus-independent path: `mask` is the
// XInput button bitmask — A=0x1000, B=0x2000 (matches controller_watch.PAD_A/B).
const PAD_A = 0x1000, PAD_B = 0x2000;
window.__orbitPad = (mask) => {
  if (location.hash.startsWith("#/fullscreen")) return;   // couch uses the Web Gamepad API
  if (Date.now() < _padCooldownUntil) return;
  if (_couchOfferActions) {                                // offer already up → confirm/dismiss
    if (mask & PAD_A) _couchOfferActions.enter();
    else if (mask & PAD_B) _couchOfferActions.close();
    return;
  }
  offerCouchMode();                                        // otherwise raise the offer
};
// Surface the couch offer when a controller connects, AND keep the pad
// usable on the desktop afterwards — pressing ANY button while on the desktop
// re-offers couch (so the controller never feels "dead" after you exit couch).
// A short cooldown after exiting couch stops the offer popping the instant you
// leave. `gamepadconnected` only fires on connect / first input, so the button
// poll also covers a pad left on at launch and re-entry after exit.
let _padCooldownUntil = 0, _padPrev = false;
function padPoll() {
  if (location.hash.startsWith("#/fullscreen") || _couchOffer) { _padPrev = false; return; }
  if (Date.now() < _padCooldownUntil) return;
  const pad = [...(navigator.getGamepads ? navigator.getGamepads() : [])].find((p) => p && p.connected);
  // a pad IS present — go responsive; back off again when it goes away
  padSchedule(pad ? 120 : 1000);
  const pressed = !!(pad && pad.buttons && pad.buttons.some((b) => b && b.pressed));
  if (pressed && !_padPrev) offerCouchMode();
  _padPrev = pressed;
}
// Poll SLOWLY until a pad is actually seen. This ran at 120 ms forever —
// ~30,000 wakeups an hour, each allocating a fresh array from
// navigator.getGamepads(), on a machine with no controller attached and even
// while the window was minimised. `gamepadconnected` below covers a pad
// plugged in later; the poll exists only for one already on at launch, and a
// second of latency before "press a button for couch mode" is imperceptible.
let _padTimer = 0, _padRate = 0;
function padSchedule(ms) {
  if (ms === _padRate) return;      // called every tick; only re-arm on a change
  _padRate = ms;
  clearInterval(_padTimer);
  _padTimer = setInterval(padPoll, ms);
}
padSchedule(1000);
window.addEventListener("gamepadconnected", () => {
  if (!location.hash.startsWith("#/fullscreen") && !_couchOffer && Date.now() >= _padCooldownUntil)
    offerCouchMode();
});
// After leaving couch, don't immediately re-pop the offer (you just exited on
// purpose) — but the button poll re-arms after a short cooldown so a press brings
// you back. Also pull focus back to the window so the WebView keeps delivering
// gamepad input after the OS-fullscreen toggle (else the pad can feel "dead" on
// the desktop until you click — Verify-3).
window.addEventListener("couch-exited", () => {
  _padCooldownUntil = Date.now() + 2500;
  _padPrev = false;
  try { window.focus(); } catch { /* ignore */ }
});
