import { appAlert, appConfirm, appPrompt, appChoice, appColor } from "../dialogs.js";
import { getGames, getSettings, metadataRefresh, metadataQueue, controllerRefresh,
         benchedGames, retryBenched, deleteTag, deleteUserCollection, deleteView,
         getTags, getUserCollections, getViews, keepGame, renameTag,
         renameUserCollection, renameView, unlaunchableGames,
         patchSettings, saveDisplay, openExternal, getFolders, addFolder,
         renameFolder, removeFolder,
         scanFolders, pickFolder, pickFile, backupStatus, exportBackup,
         importBackup, getClientTime, setClientTime, getRegion, getHandheld,
         getGalaxyHours, importGalaxyHours,
         checkWishlistPrices, getUpdate, checkUpdate, getCouchDevices } from "../api.js";
import { deviceOptions, deviceName } from "../couch-devices-derive.js";
import { updateView } from "../update-derive.js";
import { restartToUpdate } from "../update.js";
import { isAsleep } from "../idle.js";
import { setRegion } from "../money.js";
import { mountConnections } from "./connections.js";
import { mountKeyAssistant } from "../key-assistant.js";
import { wallpaperSectionHTML, wireWallpaper } from "./settings-wallpaper.js";
import { icon } from "../icons.js";
import { applyAccent, applyReduceMotion, applyTheme, setUserAccent,
         setArtAccentEnabled, clearArtAccent, applyCleanCovers,
         applyWallOnly, applyGlassBadges } from "../theme.js";
import { applyDisplay, applyLogoMotion } from "../display-apply.js";
import { applyNavStyle } from "../topbar.js";
import { setMovingCovers } from "../moving-covers.js";
import { onViewGone } from "../router.js";
import { LOOKS, lookById, lookPatch, currentLook, resetPatch, RESET_GROUPS,
         accentFor, rememberAccent } from "../looks.js";
import { pref, setPref } from "../couch-prefs.js";
import { providerLabel, registerSources } from "../labels.js";
import { reviewFolderCandidates } from "../folder-review.js";
import { refreshSidebarNav } from "../nav.js";
import { esc, formatDate } from "../text.js";
import { openLayoutPicker } from "../couch-layout-picker.js";
import { layoutLabel } from "../couch-menu-derive.js";
import { mediaUrl, WIDTHS, focusStyle } from "../game-art.js";

// "Moving covers": the hint says the cost in plain numbers — measured in the
// real window on a copy of a full library. The 4 MB and the
// 200 MB are app/moving_covers.py's; test_moving_covers.py checks they match.
const MOVING_COVERS_HINT = `The cover your mouse rests on — or the one you
  pick in couch mode — plays its animated version from SteamGridDB, where it
  has one. Off by default because it costs: each one is a download the first
  time you point at it (up to 4 MB, about 2.7 MB on average; orbit keeps up to
  200 MB of them and forgets the ones you point at least), and while one plays
  it takes about a fifth of one processor core and around 50 MB of memory —
  back to nothing the moment you move away. Never while a game is running or
  with reduced motion. Uses your SteamGridDB key.`;

const TABS = [
  ["general", "General", "settings"],
  ["queue", "Fetch queue", "refresh"],
  ["connections", "Connections", "plug"],
  ["display", "Display", "grid"],
  ["appearance", "Appearance", "droplet"],
  ["home", "Home", "home"],
  ["library", "Your library", "library"],
  ["folders", "Game folders", "folder"],
  ["automation", "Automation", "refresh"],
  ["data", "Backup & data", "download"],
  ["about", "About", "library"],
];

const ROW_LABELS = {
  collections: "Collections",
  continue_playing: "Jump back in", untouched: "You haven't touched yet",
  favorites: "Favorites", free: "Free to grab",
  top_rated: "Top rated", recommended: "Because you played…",
  updated: "Freshly updated", added: "Recently added",
  deals: "On sale now (Steam deals)",
  wishlist_drops: "Price drops (your wishlist)",
  coming_up: "Coming up (release dates)",
  coming: "Coming soon (picked for you)",
  backlog: "Make a dent (backlog picks)",
};

function ext(url, label) {
  return `<a href="#" class="ext-link" data-ext="${url}">${label}</a>`;
}

// internal link to another page/tab — looks like the purple accent text but
// navigates the SPA when clicked
function link(hash, label) {
  return `<a href="${hash}" class="int-link">${label}</a>`;
}

export async function renderSettings(view, params) {
  // `#/settings/<anything unknown>` drew General with NO tab lit
  const asked = params && params[0];
  const active = TABS.some(([id]) => id === asked) ? asked : "general";
  view.innerHTML = `
    <div class="settings settings-page">
      <header id="topbar"><button id="back" class="icon-btn">${icon("back")}</button>
        <h1>Settings</h1></header>
      <div class="settings-layout">
        <nav class="settings-nav">
          ${TABS.map(([id, label, ic]) =>
            `<a class="settings-tab${id === active ? " active" : ""}"
                href="#/settings/${id}">${icon(ic)} ${label}</a>`).join("")}
        </nav>
        <div class="settings-panel" id="settings-panel"></div>
      </div>
    </div>`;
  view.querySelector("#back").addEventListener("click", () => { location.hash = "#/"; });
  const panel = view.querySelector("#settings-panel");
  panel.addEventListener("click", (ev) => {
    const a = ev.target.closest(".ext-link");
    if (a) { ev.preventDefault(); openExternal(a.dataset.ext).catch(() => {}); }
  });

  if (active === "connections") { mountConnections(panel); return; }
  if (active === "queue") { renderFetchQueue(panel); return; }
  const s = await getSettings();
  if (active === "display") renderDisplay(panel, s);
  else if (active === "appearance") renderAppearance(panel, s);
  else if (active === "home") renderHomeTab(panel, s);
  else if (active === "library") renderLibraryTab(panel);
  else if (active === "folders") renderFolders(panel);
  else if (active === "automation") renderAutomation(panel, s);
  else if (active === "data") renderData(panel);
  else if (active === "about") renderAbout(panel);
  else renderGeneral(panel, s);
}

// The sidebar sections that can be switched off, in the order they appear in
// the sidebar itself. `nav.js` / `nav-folders.js` honour every one of these.
// [key, label, icon, note] — the ICON is the one that section wears in the
// sidebar itself (check-64 asked for the icons themselves beside the
// checkboxes so it is easier to read). With them the list reads as the
// sidebar you are editing; without them it is eight words in a column.
const NAV_SECTIONS = [
  ["home", "Home", "home", "the start screen; off means orbit opens on your library"],
  ["store", "Store", "tag", "the only page showing games you don't own"],
  ["favorites", "Favorites", "heart", ""],
  ["backlog", "Backlog", "layers", ""],
  ["finished", "Finished", "trophy", "the games you marked beaten or completed"],
  ["collections", "Collections", "folder", ""],
  ["tags", "Tags", "bookmark", ""],
  ["saved_views", "Saved views", "filter", ""],
  ["wishlist", "Wishlist", "heart", ""],
  ["stats", "Stats", "stats", ""],
];

// Every write here sends ONLY what it changed, through the one settings queue
// in api.js (`saveDisplay` / `patchSettings`). PUT /api/settings merges it into
// the file as it is now, so a control can no longer send back a stale copy of
// the rest of `display` — which is how a sidebar resize, a Home toggle or a
// couch preference used to undo each other.

const SORTS = [["title", "Title"], ["last_played", "Last played"],
  ["playtime", "Playtime"], ["release", "Release date"],
  ["added", "Recently added"], ["my_rating", "My rating"]];

function renderAppearance(panel, s) {
  const d = s.display ?? {};
  d.accent ??= ""; d.start_page ??= "home"; d.reduce_motion ??= "off";
  d.theme ??= "midnight"; d.art_accent ??= true;
  d.nav_style ??= "sidebar";
  // Every section the sidebar actually honours — it honoured seven and this
  // list offered three, and not the same three, so Favorites and Backlog were
  // permanent rows with no switch anywhere in the app (knobs-sidebar).
  // Store joins them (idea-hide-store).
  d.nav = { collections: true, wishlist: true, stats: true, tags: true,
            saved_views: true, favorites: true, backlog: true, store: true,
            finished: true,
            ...(d.nav ?? {}) };
  const hiddenProv = new Set(d.hidden_providers ?? []);
  const PRESETS = ["", "#3b82f6", "#22c55e", "#ef4444", "#f59e0b", "#ec4899",
                   "#14b8a6"];
  panel.innerHTML = `
    <section class="panel">
      <h2>Look</h2>
      <p class="hint">One click sets the theme, the artwork tint, the cover
        size and the motion together — combinations that have been checked as a
        whole. Everything below stays available for nudging one of them.</p>
      <div class="look-row" id="look-row"></div>
      <p class="hint look-blurb" id="look-blurb"></p>
      <div class="row" style="margin-top:6px">
        <button id="look-reset" class="ghost">${icon("refresh")} Put the looks
          back how orbit ships</button>
        <span id="look-reset-status" class="hint"></span>
      </div>
      <p class="hint">Only how things look — your games, folders, tags, lists,
        hidden sections, Home rows and API keys are all left alone.</p>
    </section>
    <section class="panel">
      <h2>Theme</h2>
      <label>App theme
        <select id="theme-select">
          <option value="midnight" ${d.theme === "midnight" ? "selected" : ""}>Midnight (default)</option>
          <option value="oled" ${d.theme === "oled" ? "selected" : ""}>OLED black</option>
          <option value="nebula" ${d.theme === "nebula" ? "selected" : ""}>Nebula</option>
          <option value="light" ${d.theme === "light" ? "selected" : ""}>Light</option>
          <option value="contrast" ${d.theme === "contrast" ? "selected" : ""}>High contrast</option>
        </select></label>
      <p class="hint">Your accent colour still applies on top of the theme.</p>
    </section>
    <section class="panel">
      <h2>Accent colour</h2>
      <div class="accent-row">
        ${PRESETS.map((val) => `<button class="accent-dot${
          (d.accent || "") === val ? " active" : ""}" data-accent="${val}"
          style="background:${val || "var(--accent-default)"}" data-tip="${
          val || "This theme's own colour"}"></button>`).join("")}
        <button class="accent-custom" id="accent-custom"
          data-value="${d.accent || ""}"><span class="ac-chip"
          style="background:${d.accent || "var(--accent-default)"}"></span>Custom…</button>
      </div>
      <label class="check-row" style="margin-top:12px"><input type="checkbox"
        id="clean-covers" ${d.clean_covers ? "checked" : ""}> Nothing on the
        artwork</label>
      <p class="hint">Hides the store badge, the time-to-beat chip, the
        controller mark and the heart on every cover. The buttons that appear
        when you point at a card all stay.</p>
      <label class="check-row" style="margin-top:12px"><input type="checkbox"
        id="glass-badges" ${d.glass_badges !== false ? "checked" : ""}> Frosted
        glass on covers</label>
      <p class="hint">Turn off to save some CPU on large libraries; badges get
        a plain background instead.</p>
      <label class="check-row" style="margin-top:12px"><input type="checkbox"
        id="moving-covers" ${d.moving_covers ? "checked" : ""}> Moving
        covers</label>
      <p class="hint" id="moving-covers-hint">${MOVING_COVERS_HINT}</p>
      <label class="check-row" style="margin-top:12px"><input type="checkbox"
        id="art-accent" ${d.art_accent !== false ? "checked" : ""}> Tint the app
        with each game's artwork</label>
      <p class="hint">On: pages pick up colour from the game you're viewing.
        Off: your accent colour above is used everywhere.</p>
    </section>
    <section class="panel">
      <h2>Start page</h2>
      <label>Open the app on
        <select id="start-page">
          <option value="home" ${d.start_page !== "library" ? "selected" : ""}>Home (default)</option>
          <option value="library" ${d.start_page === "library" ? "selected" : ""}>Library</option>
        </select></label>
    </section>
    <section class="panel">
      <h2>Navigation</h2>
      <label>Navigation
        <select id="nav-style">
          <option value="sidebar" ${d.nav_style !== "topbar" ? "selected" : ""}>Sidebar (default)</option>
          <option value="topbar" ${d.nav_style === "topbar" ? "selected" : ""}>Top bar</option>
        </select></label>
      <p class="hint">Top bar puts every place along the top of the window and
        gives your games the whole width. The sidebar settings below still
        decide which places show, in either one.</p>
    </section>
    <section class="panel">
      <h2>Sidebar</h2>
      <label class="check-row"><input type="checkbox" id="wall-only"
        ${d.wall_only ? "checked" : ""}> Wall-only — take the sidebar away
        completely</label>
      <p class="hint" style="margin:4px 0 14px">Your covers get the whole
        window. To bring it back: press <b>Ctrl+B</b>, or click the little tab
        on the left edge of the screen — it is there the whole time the sidebar
        is away.</p>
      <p class="hint">Hide sections you don't use. A hidden section only leaves
        the sidebar — nothing in it is deleted, and it comes straight back when
        you tick it again.</p>
      ${NAV_SECTIONS.map(([key, label, ic, note]) =>
        `<label class="check-row nav-row"><input type="checkbox" class="nav-toggle"
          data-nav="${key}" ${d.nav[key] !== false ? "checked" : ""}>
          <span class="nav-ic">${icon(ic, { size: 15 })}</span><span>${label}${
          note ? ` <span class="hint">(${note})</span>` : ""}</span></label>`).join("")}
      <p class="hint" style="margin:12px 0 6px">Launchers</p>
      <div id="prov-toggles"></div>
    </section>
    <section class="panel">
      <h2>Notifications</h2>
      <label>Price drops, freebies &amp; release days
        <select id="notif-style">
          <option value="toast" ${(d.notifications ?? "toast") === "toast" ? "selected" : ""}>Pop up inside orbit (default)</option>
          <option value="windows" ${d.notifications === "windows" ? "selected" : ""}>Windows notification (works while gaming)</option>
          <option value="silent" ${d.notifications === "silent" ? "selected" : ""}>Silent — only the sidebar bell collects them</option>
        </select></label>
      <p class="hint">Whatever you pick, everything stays reviewable under the
        bell at the top of the sidebar.</p>
      <label style="margin-top:14px">What the shops may tell you about
        <select id="store-alerts">
          <option value="deals" ${(d.store_alerts ?? "deals") === "deals" ? "selected" : ""}>Free games and deals over 50% (default)</option>
          <option value="free" ${d.store_alerts === "free" ? "selected" : ""}>Free games only</option>
          <option value="off" ${d.store_alerts === "off" ? "selected" : ""}>Nothing — no store alerts at all</option>
        </select></label>
      <p class="hint">Giveaways, a wishlist game gone free, bundles and price
        drops. A price you set yourself with the bell on a wishlist card always
        gets through — unless you pick "Nothing", which really does mean
        nothing. Release days and achievements are not store news and are never
        affected. Your wishlist and Home's price-drop row still show
        everything; this only decides what speaks up.</p>
    </section>
    <section class="panel">
      <h2>Motion</h2>
      <label>Animations
        <select id="reduce-motion">
          <option value="off" ${d.reduce_motion === "off" ? "selected" : ""}>On — full motion (default)</option>
          <option value="system" ${d.reduce_motion === "system" ? "selected" : ""}>Follow Windows setting</option>
          <option value="on" ${d.reduce_motion === "on" ? "selected" : ""}>Reduced — minimal motion</option>
        </select></label>
      <p class="hint">"Reduced" calms animations across the app. "Full motion"
        keeps them on even if Windows has animations turned off.</p>
      <label>orbit logo
        <select id="logo-motion">
          <option value="moving" ${d.logo_motion !== "still" ? "selected" : ""}>Moving (default)</option>
          <option value="still" ${d.logo_motion === "still" ? "selected" : ""}>Still</option>
        </select></label>
      <p class="hint">"Still" stops the orbit logo in the sidebar from turning.
        The loading marks keep moving, so you can still see when orbit is
        working.</p>
    </section>`;
  // `d` (this pane's copy) is updated first, so the pane re-reads its own
  // answer at once; only the PATCH goes to the server, queued in api.js. It
  // used to send the whole `d`, which carried this pane's stale sidebar width
  // over a resize made since.
  const save = (patch) => {
    Object.assign(d, patch);
    return saveDisplay(patch).catch((e) => appAlert(e.message));
  };
  // preview = instant, no network; setAccent also persists. The custom colour
  // input fires "input" continuously while you drag the Windows colour dialog,
  // so we preview live but DEBOUNCE the save (and persist the final value on
  // "change") instead of firing a PUT per step.
  const previewAccent = (val) => {
    applyAccent(val);
    panel.querySelectorAll(".accent-dot").forEach((b) =>
      b.classList.toggle("active", b.dataset.accent === (val || "")));
  };
  // setUserAccent, not applyAccent: theme.js remembers the chosen colour and
  // every page that washes itself in a game's artwork restores THAT on the way
  // out (clearArtAccent). Settings only ever painted the inline variables, so
  // the remembered colour stayed whatever boot had loaded — leave Settings and
  // the first art page put the old accent straight back. It looked like the
  // choice hadn't saved (it had; that's why a restart "fixed" it) and it made
  // the artwork-tint checkbox look dead, because switching it off restored the
  // stale colour too.
  const setAccent = (val) => {
    previewAccent(val);
    setUserAccent(val);
    // remember it against the theme it was chosen ON, so switching theme and
    // coming back brings this colour with it (idea-accent-per-theme)
    const patch = rememberAccent(d, d.theme, val);
    Object.assign(d, patch);
    save(patch);
  };
  // ---- the five Looks ------------------------------------------------
  // A Look writes the dials below and nothing else, so the rest of this pane
  // stays the single source for each individual setting. `paintLooks` reads
  // the settings back rather than the stored name, which is what makes
  // "nudge a dial and the chip goes out" free instead of a diffing UI.
  const lookRow = panel.querySelector("#look-row");
  const lookBlurb = panel.querySelector("#look-blurb");
  const paintLooks = () => {
    const active = currentLook(d);
    lookRow.innerHTML = LOOKS.map((l) => `
      <button class="look-chip${l.id === active ? " active" : ""}"
        data-look="${l.id}" data-theme-preview="${l.keys.theme}">
        <span class="lc-swatch"></span>
        <span class="lc-t"><b>${esc(l.name)}</b><span>${esc(l.sub)}</span></span>
      </button>`).join("");
    lookBlurb.textContent = active
      ? (lookById(active) || {}).blurb || ""
      : "Your settings aren't one of these right now — pick one to start from,"
        + " or carry on tuning below.";
    for (const b of lookRow.querySelectorAll(".look-chip")) {
      b.addEventListener("click", () => applyLook(b.dataset.look));
    }
  };
  const applyLook = (id) => {
    const keys = lookPatch(id);
    if (!keys) return;
    // ...and the accent it sets is remembered FOR ITS THEME: writing only
    // `accent: ""` left the old per-theme colour behind, and it came back the
    // next time the user switched theme
    const patch = { ...keys, ...rememberAccent(d, keys.theme, keys.accent) };
    save(patch);                       // one write, every key the Look owns
    applyTheme(patch.theme);
    setUserAccent(patch.accent);
    setArtAccentEnabled(patch.art_accent);
    clearArtAccent();
    applyReduceMotion(patch.reduce_motion);
    // re-render the pane so every control below shows the Look's values
    renderAppearance(panel, { display: d });
  };
  paintLooks();

  // Reset the PRESENTATION only. The defaults come from the server
  // (`/api/settings/defaults`) rather than a second copy of the schema in JS —
  // which of the user's settings survive is decided in looks.js and guarded by
  // test_looks_js.py, so this handler only has to ask and apply.
  panel.querySelector("#look-reset").addEventListener("click", async () => {
    const status = panel.querySelector("#look-reset-status");
    // Every setting the button resets, in the user's words (looks.js RESET_GROUPS,
    // Node-tested against RESET_KEYS) — it named seven and reset twenty.
    if (!await appConfirm(
      "Put the look of orbit back to how it ships?\n\nThese go back to "
      + "their defaults:\n" + RESET_GROUPS.map(([words]) => `• ${words[0]
        .toUpperCase()}${words.slice(1)}`).join("\n")
      + "\n\nYour games, folders, tags, saved views, collections, hidden "
      + "sidebar sections, Home rows, couch mode and API keys are NOT "
      + "touched.", { yes: "Put it back" })) return;
    try {
      const { getSettingsDefaults } = await import("../api.js");
      const defaults = (await getSettingsDefaults()).display || {};
      const patch = resetPatch(defaults);
      await saveDisplay(patch);
      Object.assign(d, patch);
      // ALL of it on screen now — the sidebar width, wall-only and clean
      // covers were reset in the file and stayed as they were until a
      // restart. The same function boot uses.
      applyDisplay(d);
      status.textContent = "Back to the shipped look.";
      renderAppearance(panel, { display: d });
    } catch (err) { status.textContent = err.message; }
  });

  panel.querySelectorAll(".accent-dot").forEach((b) =>
    b.addEventListener("click", () => setAccent(b.dataset.accent)));
  // orbit's own picker, not the OS one — see appColor in dialogs.js
  const customBtn = panel.querySelector("#accent-custom");
  customBtn.addEventListener("click", async () => {
    // the theme's own colour when the user hasn't picked one — read from the
    // stylesheet, not restated here (Nebula's is not Midnight's)
    const start = customBtn.dataset.value || getComputedStyle(
      document.documentElement).getPropertyValue("--accent-default").trim();
    const picked = await appColor({ title: "Accent colour", value: start });
    if (!picked) return;
    customBtn.dataset.value = picked;
    customBtn.querySelector(".ac-chip").style.background = picked;
    setAccent(picked);
  });
  panel.querySelector("#clean-covers").addEventListener("change", (e) => {
    save({ clean_covers: e.target.checked });
    applyCleanCovers(e.target.checked);      // live, no reload
  });
  panel.querySelector("#glass-badges").addEventListener("change", (e) => {
    save({ glass_badges: e.target.checked });
    applyGlassBadges(e.target.checked);      // live, no reload
  });
  panel.querySelector("#moving-covers").addEventListener("change", (e) => {
    save({ moving_covers: e.target.checked });
    setMovingCovers(e.target.checked);       // live, no reload
  });
  // Same shape as clean-covers: this pane's serialised `save`, then apply.
  // NOT sidebar-resize.js's setWallOnly — that one does its own read/modify/
  // write for Ctrl+B and the edge tab, which have no pane to serialise with,
  // and letting it race a `save()` here is how the other controls on this
  // screen once lost each other's values.
  panel.querySelector("#wall-only").addEventListener("change", (e) => {
    save({ wall_only: e.target.checked });
    applyWallOnly(e.target.checked);
  });
  // Put the rail back or take it away, live. The bar and the rail are both
  // painted already, so nothing is re-read: only the layout changes.
  panel.querySelector("#nav-style").addEventListener("change", (e) => {
    save({ nav_style: e.target.value });
    applyNavStyle(e.target.value);
  });
  panel.querySelector("#art-accent").addEventListener("change", (e) => {
    save({ art_accent: e.target.checked });
    setArtAccentEnabled(e.target.checked);
    clearArtAccent();                    // restore the manual accent immediately
  });
  panel.querySelector("#theme-select").addEventListener("change", (e) => {
    // a theme brings its own remembered accent back with it
    const theme = e.target.value;
    const accent = accentFor(d, theme);
    d.theme = theme; d.accent = accent;
    save({ theme, accent });
    applyTheme(theme);
    setUserAccent(accent);
    previewAccent(accent);
  });
  panel.querySelector("#start-page").addEventListener("change",
    (e) => save({ start_page: e.target.value }));
  panel.querySelector("#notif-style").addEventListener("change",
    (e) => save({ notifications: e.target.value }));
  panel.querySelector("#store-alerts").addEventListener("change",
    (e) => save({ store_alerts: e.target.value }));
  panel.querySelector("#reduce-motion").addEventListener("change", (e) => {
    save({ reduce_motion: e.target.value });
    applyReduceMotion(e.target.value);
  });
  panel.querySelector("#logo-motion").addEventListener("change", (e) => {
    save({ logo_motion: e.target.value });
    applyLogoMotion(e.target.value);
  });
  for (const box of panel.querySelectorAll(".nav-toggle")) {
    box.addEventListener("change", (e) => {
      // Update the local copy BEFORE the write, not in the PUT's .then(). Each
      // handler builds a whole `nav` object from `d.nav`, so while a save is in
      // flight every other checkbox is still reading the pre-save value and
      // sends it back — tick three boxes quickly and only the last one sticks.
      // Measured: unticking Store, Favorites and Backlog in one go saved
      // Backlog alone. `save` sends the complete `d`, so with `d` current the
      // last write is also the correct one.
      d.nav = { ...d.nav, [e.target.dataset.nav]: e.target.checked };
      save({ nav: d.nav });
    });
  }
  getGames().then((games) => {
    const provs = [...new Set(games.map((g) => g.provider))].sort();
    panel.querySelector("#prov-toggles").innerHTML = provs.map((p) =>
      `<label class="check-row"><input type="checkbox" class="prov-toggle"
        data-prov="${p}" ${hiddenProv.has(p) ? "" : "checked"}> ${providerLabel(p)}</label>`).join("")
      || '<p class="hint">No launchers yet — scan first.</p>';
    panel.querySelectorAll(".prov-toggle").forEach((t) =>
      t.addEventListener("change", () => save({
        hidden_providers: [...panel.querySelectorAll(".prov-toggle")]
          .filter((x) => !x.checked).map((x) => x.dataset.prov) })));
  }).catch(() => {});
}

// Automation → Updates: the switch, one line saying where orbit's own
// update stands, and one button whose job follows that line
// (update-derive.js). While something moves by itself (a check, a download)
// the line asks again every second — every five while nobody is looking —
// and stops the moment the panel is gone.
function wireUpdates(panel) {
  const line = panel.querySelector("#upd-line");
  const btn = panel.querySelector("#upd-act");
  let current = null;
  let timer = 0;
  const paint = (st) => {
    if (!panel.isConnected || !st) return;
    current = st;
    const v = updateView(st);
    line.textContent = v.text;
    line.classList.toggle("warn", v.tone === "warn");
    btn.textContent = v.button.label;
    btn.disabled = !v.button.action;
    if (v.busy && !timer) {
      timer = setTimeout(() => {
        timer = 0;
        getUpdate().then(paint).catch(() => {});
      }, isAsleep() ? 5000 : 1000);
    }
  };
  const check = async () => {
    paint({ ...current, state: "checking", message: null });
    try {
      paint(await checkUpdate());
    } catch (err) {
      paint({ ...current, state: "error", message: err.message });
    }
  };
  getUpdate().then(paint).catch(() => {});
  btn.addEventListener("click", async () => {
    const action = updateView(current).button.action;
    if (action === "page") openExternal(current.page).catch(() => {});
    else if (action === "install") paint(await restartToUpdate(current));
    else if (action === "check") check();
  });
  panel.querySelector("#upd-auto").addEventListener("change", async (ev) => {
    try {
      await patchSettings({ auto_update: ev.target.checked });
    } catch (err) {
      ev.target.checked = !ev.target.checked;
      line.textContent = err.message;
      line.classList.add("warn");
      return;
    }
    // switched on: look right away rather than in a few hours
    if (ev.target.checked) check();
    else getUpdate().then(paint).catch(() => {});
  });
}

function renderAutomation(panel, s) {
  const a = { on_start: true, interval_hours: 6, include_account_sync: true,
              ...(s.auto_scan ?? {}) };
  const tray = { minimize_on_launch: true, release_while_playing: false,
                 ...(s.tray ?? {}) };
  // the launchers orbit closes again after a game it had to start them for
  // (app/launcher_close.py) — Steam off: the one people keep open on purpose
  const closeL = { epic: true, ubisoft: true, battlenet: true, steam: false,
                   ...(s.close_launchers ?? {}) };
  const LAUNCHER_TICKS = [["epic", "Epic Games Launcher"],
                          ["ubisoft", "Ubisoft Connect"],
                          ["battlenet", "Battle.net"], ["steam", "Steam"]];
  // couch auto-enter is display.couch.autoEnter in settings.json (couch-prefs.js):
  // tri-state prompt|always|off, matching app.js. Default "prompt".
  const couchAuto = pref("autoEnter");
  const couchHideKbd = pref("hideNoController");
  // The two couch switches the desktop never had a row for
  // (settings-model.js lists them; the couch Settings page writes the same keys)
  const couchReturn = pref("returnAfterGame");
  const couchHandheldStart = pref("handheldStart");
  // Where couch mode lands. The same setting as the couch Quick
  // menu's own toggle, so the two surfaces can never disagree.
  const couchOpenOn = pref("openOn");
  // "" = wear whatever the desktop is wearing (idea-couch-own-look).
  const couchLook = pref("look");
  // the couch cover wall, or the Shelf (display.couch.wall_view)
  const couchWallView = pref("wall_view");
  panel.innerHTML = `
    <section class="panel">
      <h2>Automatic scanning</h2>
      <p class="hint">Find newly installed (and owned) games without pressing
        Scan yourself. While you play a game it waits, and catches up about a
        minute after you quit.</p>
      <label class="check-row"><input type="checkbox" id="as-onstart"
        ${a.on_start ? "checked" : ""}> Scan when the app starts</label>
      <label>Re-scan every
        <span class="row-inline">
          <input id="as-interval" type="number" min="0" max="168"
                 value="${a.interval_hours}" style="width:90px">
          <span class="hint">hours (0 = never)</span>
        </span></label>
      <label class="check-row"><input type="checkbox" id="as-sync"
        ${a.include_account_sync ? "checked" : ""}> <span>Also sync connected
        accounts on each scan <span class="hint">(uses the internet)</span></span></label>
      <p id="as-status" class="hint"></p>
    </section>
    <section class="panel">
      <h2>While gaming</h2>
      <p class="hint">Keep orbit out of the way when you launch a game.</p>
      <label class="check-row"><input type="checkbox" id="tray-min"
        ${tray.minimize_on_launch ? "checked" : ""}> <span>Minimize to the tray
        when I launch a game <span class="hint">(reopen from the tray icon;
        playtime keeps tracking)</span></span></label>
      <label class="check-row"><input type="checkbox" id="tray-release"
        ${tray.release_while_playing ? "checked" : ""}> <span>Close the hidden
        window while I play <span class="hint">(frees about 1 GB for the game;
        orbit stays in the tray and keeps recording your playtime — click the
        tray icon and it's back in about a second)</span></span></label>
      <label class="check-row"><input type="checkbox" id="launch-splash"
        ${(s.display ?? {}).launch_splash !== false ? "checked" : ""}> <span>Show
        a splash screen while a game launches <span class="hint">(the game's
        art covers Steam's launch popups; Esc closes it — per-game off-switch
        in Launch options)</span></span></label>
      <label class="check-row"><input type="checkbox" id="launch-quiet"
        ${s.launch_quietly !== false ? "checked" : ""}> <span>Start launchers
        quietly <span class="hint">(Steam starts in the tray when it isn't
        running, so its window doesn't jump forward; the game starts the same)</span></span></label>
      <p class="hint" style="margin:10px 0 4px">Close a launcher orbit had to
        open for a game, a minute after the game ends — never one you already
        had open:</p>
      ${LAUNCHER_TICKS.map(([key, name]) => `<label class="check-row"><input
        type="checkbox" class="close-launcher" data-key="${key}"
        ${closeL[key] ? "checked" : ""}> ${name}</label>`).join("")}
    </section>
    <section class="panel" id="ct-panel" hidden>
      <h2 id="ct-title">League of Legends playtime</h2>
      <p class="hint">orbit records two things: your time <b>in matches</b>,
        and your time <b>in the client</b> — lobby, queue, champ select and
        the after-game screens. The game's page always shows both. This
        switch decides which one is its playtime everywhere else: library
        cards, Home, Stats and badges.</p>
      <label class="check-row"><input type="checkbox" id="ct-counts"> <span>Count
        time in the client too <span class="hint">(Off: only matches count.
        On: the whole time it's open counts, matches included — no minute is
        counted twice)</span></span></label>
      <p class="hint" id="ct-status"></p>
    </section>
    <section class="panel">
      <h2>Discord</h2>
      <p class="hint">Show what you're playing as your Discord status — works
        for ANY game orbit launches, and only talks to the Discord app on this
        PC.</p>
      <label class="check-row"><input type="checkbox" id="dc-enabled"
        ${(s.discord ?? {}).enabled ? "checked" : ""}> Show "Now Playing" on
        Discord</label>
      <label>Discord application ID
        <input id="dc-appid" placeholder="e.g. 1234567890123456789"
          value="${esc((s.discord ?? {}).app_id ?? "")}" style="width:280px"></label>
      <p class="hint">One-time setup: open ${ext("https://discord.com/developers/applications",
        "discord.com/developers")} → <b>New Application</b> → name it
        <b>orbit</b> (that name is what Discord shows after "Playing") →
        copy the <b>Application ID</b> here. Free, no bot, nothing else.</p>
    </section>
    ${wallpaperSectionHTML(s)}
    <section class="panel">
      <h2>Start with Windows</h2>
      <label class="check-row"><input type="checkbox" id="auto-start">
        <span>Start orbit when Windows starts
        <span class="hint">(quietly, in the tray — alerts work without
        opening anything)</span></span></label>
      <label class="check-row"><input type="checkbox" id="auto-couch">
        <span>Boot into couch mode when a controller is on
        <span class="hint">(power on, grab the pad, play)</span></span></label>
      <p class="hint" id="auto-status" style="margin:4px 0 0"></p>
    </section>
    <section class="panel" id="upd-panel">
      <h2>Updates</h2>
      <p class="hint">New versions of orbit come from its page on GitHub. Your
        library and settings stay as they are.</p>
      <label class="check-row"><input type="checkbox" id="upd-auto"
        ${s.auto_update ? "checked" : ""}> Update orbit automatically</label>
      <p class="hint upd-why">It looks every few hours, downloads a new
        version in the background and installs it when you close orbit. It
        never restarts orbit in the middle of a game.</p>
      <p class="hint upd-line" id="upd-line" role="status"></p>
      <div class="row"><button id="upd-act" class="ghost">Check now</button></div>
    </section>
    <section class="panel">
      <h2>Global hotkeys</h2>
      <p class="hint">Work anywhere on Windows — even while a game is running.
        Pick combos that clash with nothing (Ctrl+Alt+letter is safe;
        changes apply after an orbit restart).</p>
      <label class="check-row"><input type="checkbox" id="hk-enabled"
        ${(s.hotkeys ?? {}).enabled !== false ? "checked" : ""}> Enable global
        hotkeys</label>
      <label>Quick journal note <input id="hk-journal" style="width:160px"
        value="${esc((s.hotkeys ?? {}).journal ?? "ctrl+alt+j")}"></label>
      <p class="field-error" id="hk-journal-error" role="alert" hidden></p>
      <p class="hint" style="margin:2px 0 8px">Pops a tiny note box over the
        game — Enter saves into that game's journal; the camera button drops a screenshot
        straight into its captures. Win+Alt+R clips auto-import too.</p>
      <label>Summon orbit <input id="hk-summon" style="width:160px"
        value="${esc((s.hotkeys ?? {}).summon ?? "ctrl+alt+o")}"></label>
      <p class="field-error" id="hk-summon-error" role="alert" hidden></p>
      <p class="hint" style="margin:2px 0 8px">A small search box over anything —
        type a game, Enter launches it through orbit.</p>
      <label>Open couch mode <input id="hk-couch" style="width:160px"
        value="${esc((s.hotkeys ?? {}).couch ?? "ctrl+alt+c")}"></label>
      <p class="field-error" id="hk-couch-error" role="alert" hidden></p>
      <p class="hint" style="margin:2px 0 0">Brings orbit forward in couch mode
        from anywhere — over a game, from the tray. On a handheld, give it a
        back button (see Couch mode below). F13–F24 work on their own: no
        keyboard has them.</p>
    </section>
    <section class="panel">
      <h2>Couch mode</h2>
      <p class="hint">Lean back and play with a controller on the big screen.</p>
      <label>This PC
        <select id="couch-handheld">
          <option value="auto" ${(s.handheld ?? "auto") === "auto" ? "selected" : ""}>Work it out by itself (default)</option>
          <option value="handheld" ${s.handheld === "handheld" ? "selected" : ""}>Is a handheld — MSI Claw, Legion Go, ROG Ally…</option>
          <option value="desktop" ${s.handheld === "desktop" ? "selected" : ""}>Is a desktop or a laptop</option>
        </select></label>
      <p class="hint" id="hh-status" style="margin:4px 0 0"></p>
      <label>When a controller connects
        <select id="couch-autoenter">
          <option value="prompt" ${couchAuto === "prompt" ? "selected" : ""}>Ask me — show a popup (default)</option>
          <option value="always" ${couchAuto === "always" ? "selected" : ""}>Enter couch mode automatically</option>
          <option value="off" ${couchAuto === "off" ? "selected" : ""}>Do nothing — stay on the desktop</option>
        </select></label>
      <p class="hint" style="margin:4px 0 0">"Ask me" pops a dismissible prompt you confirm with A&nbsp;/&nbsp;✕.</p>
      <label>When couch mode opens
        <select id="couch-open-on">
          <option value="resume" ${couchOpenOn === "resume" ? "selected" : ""}>Go to the last game I played (default)</option>
          <option value="lasttab" ${couchOpenOn === "lasttab" ? "selected" : ""}>Go back to the tab I left</option>
        </select></label>
      <p class="hint" style="margin:4px 0 0">Either way you land on your library —
        this only decides what is already selected when it opens.</p>
      <label class="check-row"><input type="checkbox" id="couch-hide-kbd"
        ${couchHideKbd ? "checked" : ""}> <span>Hide keyboard-only games in couch
        mode <span class="hint">(games with no controller support)</span></span></label>
      <label class="check-row"><input type="checkbox" id="couch-return"
        ${couchReturn ? "checked" : ""}> <span>Bring couch mode back after a game it started
        <span class="hint">(when the game closes)</span></span></label>
      <label class="check-row"><input type="checkbox" id="couch-handheld-start"
        ${couchHandheldStart ? "checked" : ""}> <span>A handheld opens straight in couch mode</span></label>
      <div class="couch-layout-row">
        <span>Layout: <b id="couch-layout-now">${esc(layoutLabel(pref("layout")))}</b></span>
        <button type="button" id="couch-layout-open">Choose and preview…</button>
        <span class="hint">Rail, Bands or Guide: Rail is the default. Look at each one live, with your own library.</span>
      </div>
      <label>Couch mode's own look
        <select id="couch-look">
          <option value="" ${couchLook ? "" : "selected"}>The same as the desktop (default)</option>
          ${LOOKS.map((l) => `<option value="${l.id}" ${couchLook === l.id
            ? "selected" : ""}>${esc(l.name)} — ${esc(l.sub)}</option>`).join("")}
        </select></label>
      <p class="hint" style="margin:4px 0 0">Lets the living room keep its own
        colours while the desktop wears something else — OLED black on the TV,
        say, with Daylight on the PC. Couch mode always draws its own dark
        stage: what a look changes there is how black it is, and whether the
        highlight takes each game's own colour or keeps orbit's purple. Its own
        menu still owns the sounds and the slideshow.</p>
      <label>Couch library
        <select id="couch-wall-view">
          <option value="cards" ${couchWallView === "shelf" ? "" : "selected"}>Covers (default)</option>
          <option value="shelf" ${couchWallView === "shelf" ? "selected" : ""}>Shelf</option>
        </select></label>
      <div id="couch-devices"></div>
    </section>`;
  const save = async () => {
    const auto = {
      on_start: panel.querySelector("#as-onstart").checked,
      interval_hours: Math.max(0, Math.min(168,
        parseInt(panel.querySelector("#as-interval").value, 10) || 0)),
      include_account_sync: panel.querySelector("#as-sync").checked,
    };
    // show what is saved, not what was typed: 999 is 168, -3 is 0
    panel.querySelector("#as-interval").value = auto.interval_hours;
    try {
      await patchSettings({ auto_scan: auto });
      panel.querySelector("#as-status").textContent = "Saved ✓";
    } catch (err) { panel.querySelector("#as-status").textContent = err.message; }
  };
  for (const sel of ["#as-onstart", "#as-sync", "#as-interval"]) {
    panel.querySelector(sel).addEventListener("change", save);
  }
  panel.querySelector("#tray-min").addEventListener("change", async (ev) => {
    try {
      await patchSettings({ tray: { minimize_on_launch: ev.target.checked } });
      panel.querySelector("#as-status").textContent = "Saved ✓";
    } catch (err) { panel.querySelector("#as-status").textContent = err.message; }
  });
  panel.querySelector("#tray-release").addEventListener("change", async (ev) => {
    try {
      await patchSettings({ tray: { release_while_playing: ev.target.checked } });
      panel.querySelector("#as-status").textContent = "Saved ✓";
    } catch (err) { panel.querySelector("#as-status").textContent = err.message; }
  });
  for (const box of panel.querySelectorAll(".close-launcher")) {
    box.addEventListener("change", async () => {
      try {
        await patchSettings({ close_launchers: { [box.dataset.key]: box.checked } });
        panel.querySelector("#as-status").textContent = "Saved ✓";
      } catch (err) { panel.querySelector("#as-status").textContent = err.message; }
    });
  }
  panel.querySelector("#launch-quiet").addEventListener("change", async (ev) => {
    try {
      await patchSettings({ launch_quietly: ev.target.checked });
      panel.querySelector("#as-status").textContent = "Saved ✓";
    } catch (err) { panel.querySelector("#as-status").textContent = err.message; }
  });
  panel.querySelector("#launch-splash").addEventListener("change", async (ev) => {
    try {
      // just this one key: the render-time `display` it used to send back
      // undid any couch preference set on this same page since
      await saveDisplay({ launch_splash: ev.target.checked });
      panel.querySelector("#as-status").textContent = "Saved ✓";
    } catch (err) { panel.querySelector("#as-status").textContent = err.message; }
  });
  // League's client time: the switch lives in the library itself,
  // beside the sessions it decides about. Shown only when there is a game
  // with a client to count (League of Legends).
  (async () => {
    try {
      const ct = await getClientTime();
      if (!panel.isConnected || !ct.games.length) return;
      panel.querySelector("#ct-title").textContent = `${ct.games.join(" · ")} playtime`;
      panel.querySelector("#ct-counts").checked = ct.counts;
      panel.querySelector("#ct-panel").hidden = false;
    } catch { /* offline: the section simply stays hidden */ }
  })();
  panel.querySelector("#ct-counts").addEventListener("change", async (ev) => {
    const status = panel.querySelector("#ct-status");
    try {
      const ct = await setClientTime(ev.target.checked);
      ev.target.checked = ct.counts;
      status.textContent = "Saved ✓";
    } catch (err) {
      ev.target.checked = !ev.target.checked;
      status.textContent = err.message;
    }
  });
  // Start-with-Windows (a per-user Run entry; no admin)
  (async () => {
    try {
      const { getAutostart } = await import("../api.js");
      const cur = await getAutostart();
      panel.querySelector("#auto-start").checked = !!cur.enabled;
      panel.querySelector("#auto-couch").checked = !!cur.boot_to_couch;
    } catch { /* fail-soft */ }
  })();
  const saveAutostart = async () => {
    try {
      const { setAutostart } = await import("../api.js");
      await setAutostart({
        enabled: panel.querySelector("#auto-start").checked,
        boot_to_couch: panel.querySelector("#auto-couch").checked,
      });
      panel.querySelector("#auto-status").textContent = "Saved ✓";
    } catch (err) {
      panel.querySelector("#auto-status").textContent = err.message;
    }
  };
  panel.querySelector("#auto-start").addEventListener("change", saveAutostart);
  panel.querySelector("#auto-couch").addEventListener("change", saveAutostart);
  wireWallpaper(panel, s);
  wireUpdates(panel);

  // S5: a combo the listener can't register used to save with "Saved ✓" and
  // then never fire. The SERVER decides (config._check_hotkeys asks
  // hotkeys.parse_hotkey — the one definition); a refusal is said under the
  // field it is about and nothing is saved. An emptied field goes back to the
  // standard combo, visibly: the server's answer is written into it.
  const status = panel.querySelector("#as-status");
  const saveHotkey = async (name) => {
    const input = panel.querySelector(`#hk-${name}`);
    const error = panel.querySelector(`#hk-${name}-error`);
    const typed = input.value.trim();
    try {
      const saved = await patchSettings({ hotkeys: { [name]: typed || null } });
      for (const n of ["journal", "summon", "couch"]) {
        panel.querySelector(`#hk-${n}`).removeAttribute("aria-invalid");
        panel.querySelector(`#hk-${n}-error`).hidden = true;
      }
      input.value = saved.hotkeys[name];
      status.textContent = typed
        ? "Saved ✓ — hotkey changes apply after restarting orbit"
        : `Left empty, so it's back to the standard ${saved.hotkeys[name]} — `
          + "applies after restarting orbit";
    } catch (err) {
      input.setAttribute("aria-invalid", "true");
      error.textContent = `${err.message} — not saved.`;
      error.hidden = false;
      status.textContent = "";
    }
  };
  panel.querySelector("#hk-journal").addEventListener("change", () => saveHotkey("journal"));
  panel.querySelector("#hk-summon").addEventListener("change", () => saveHotkey("summon"));
  panel.querySelector("#hk-couch").addEventListener("change", () => saveHotkey("couch"));
  panel.querySelector("#hk-enabled").addEventListener("change", async (ev) => {
    try {
      await patchSettings({ hotkeys: { enabled: ev.target.checked } });
      status.textContent = "Saved ✓ — hotkey changes apply after restarting orbit";
    } catch (err) { status.textContent = err.message; }
  });
  const saveDiscord = async () => {
    const discord = {
      enabled: panel.querySelector("#dc-enabled").checked,
      app_id: panel.querySelector("#dc-appid").value.trim(),
    };
    try {
      await patchSettings({ discord });
      s.discord = discord;
      panel.querySelector("#as-status").textContent = "Saved ✓";
    } catch (err) { panel.querySelector("#as-status").textContent = err.message; }
  };
  panel.querySelector("#dc-enabled").addEventListener("change", saveDiscord);
  panel.querySelector("#dc-appid").addEventListener("change", saveDiscord);
  panel.querySelector("#couch-autoenter").addEventListener("change", (ev) => {
    setPref("autoEnter", ev.target.value, { patchSettings });
    panel.querySelector("#as-status").textContent = "Saved ✓";
  });
  panel.querySelector("#couch-open-on").addEventListener("change", (ev) => {
    setPref("openOn", ev.target.value, { patchSettings });
    panel.querySelector("#as-status").textContent = "Saved ✓";
  });
  panel.querySelector("#couch-layout-open").addEventListener("click", () => {
    openLayoutPicker({ onUse: (id) => {
      panel.querySelector("#couch-layout-now").textContent = layoutLabel(id);
      panel.querySelector("#as-status").textContent = "Saved ✓";
    } });
  });
  panel.querySelector("#couch-return").addEventListener("change", (ev) => {
    setPref("returnAfterGame", ev.target.checked, { patchSettings });
    panel.querySelector("#as-status").textContent = "Saved ✓";
  });
  panel.querySelector("#couch-handheld-start").addEventListener("change", (ev) => {
    setPref("handheldStart", ev.target.checked, { patchSettings });
    panel.querySelector("#as-status").textContent = "Saved ✓";
  });
  panel.querySelector("#couch-hide-kbd").addEventListener("change", (ev) => {
    setPref("hideNoController", ev.target.checked, { patchSettings });
    panel.querySelector("#as-status").textContent = "Saved ✓ (re-enter couch to apply)";
  });
  // Is this PC a handheld? What the detector found, what that changes,
  // and who owns the device's extra buttons — said in words, under the picker.
  const hhStatus = async () => {
    const el = panel.querySelector("#hh-status");
    try {
      const h = await getHandheld();
      if (!panel.isConnected) return;
      el.textContent = handheldHint(h, (s.hotkeys ?? {}).couch ?? "ctrl+alt+c");
    } catch { el.textContent = ""; }
  };
  hhStatus();
  panel.querySelector("#couch-handheld").addEventListener("change", async (ev) => {
    try {
      await patchSettings({ handheld: ev.target.value });
      panel.querySelector("#as-status").textContent = "Saved ✓";
      hhStatus();
    } catch (err) { panel.querySelector("#as-status").textContent = err.message; }
  });
  panel.querySelector("#couch-look").addEventListener("change", (ev) => {
    setPref("look", ev.target.value, { patchSettings });
    panel.querySelector("#as-status").textContent = "Saved ✓";
  });
  panel.querySelector("#couch-wall-view").addEventListener("change", (ev) => {
    setPref("wall_view", ev.target.value, { patchSettings });
    panel.querySelector("#as-status").textContent = "Saved ✓";
  });
  wireCouchDevices(panel, s);
}

// Couch mode picks its screen and its sound, and can put both back
// (app/couch_devices.py). The lists are this PC's devices right now, by name —
// drawn once they arrive, so the drop-downs are made whole (js/select.js
// upgrades them as they land) instead of filled in after.
async function wireCouchDevices(panel, s) {
  const cd = { screen: "", screen_name: "", sound: "", sound_name: "", put_back: true,
               ...(s.couch_devices ?? {}) };
  let dev = { screens: [], sounds: [] };
  try { dev = await getCouchDevices(); } catch { /* offline: "leave it" only */ }
  const box = panel.querySelector("#couch-devices");
  if (!box?.isConnected) return;
  const opts = (rows) => rows.map((r) => `<option value="${esc(r.value)}"${
    r.selected ? " selected" : ""}>${esc(r.label)}</option>`).join("");
  box.innerHTML = `
    <label>Open couch mode on
      <select id="couch-screen">${opts(deviceOptions(dev.screens, cd.screen,
        cd.screen_name, "The screen orbit is on (default)"))}</select></label>
    <label>Play couch mode's sound through
      <select id="couch-sound">${opts(deviceOptions(dev.sounds, cd.sound,
        cd.sound_name, "Whatever Windows is using (default)"))}</select></label>
    <label class="check-row"><input type="checkbox" id="couch-put-back"
      ${cd.put_back ? "checked" : ""}> <span>Put both back when I leave couch mode
      <span class="hint">(orbit's window where it was, the sound on what was
      playing it)</span></span></label>
    <p class="hint" style="margin:4px 0 0">Happens only as couch mode opens and
      closes. A TV appears here while it is plugged in; a screen or speaker that
      isn't there tonight is skipped, and couch mode opens where orbit is.</p>`;
  const status = panel.querySelector("#as-status");
  const save = async (patch) => {
    try {
      await patchSettings({ couch_devices: patch });
      status.textContent = "Saved ✓ — used the next time couch mode opens";
    } catch (err) { status.textContent = err.message; }
  };
  box.querySelector("#couch-screen").addEventListener("change", (ev) => save({
    screen: ev.target.value,
    screen_name: ev.target.value
      && (deviceName(dev.screens, ev.target.value) || cd.screen_name) }));
  box.querySelector("#couch-sound").addEventListener("change", (ev) => save({
    sound: ev.target.value,
    sound_name: ev.target.value
      && (deviceName(dev.sounds, ev.target.value) || cd.sound_name) }));
  box.querySelector("#couch-put-back").addEventListener("change", (ev) =>
    save({ put_back: ev.target.checked }));
}

// What "This PC" means, in plain words. `h` is GET /api/handheld.
function handheldHint(h, couchKey) {
  const found = h.device ? `Found: ${h.device}. ` : "";
  if (!h.handheld)
    return h.device
      ? `${found}You've said it's not a handheld, so couch mode draws its controls `
        + "for a finger only once you touch the screen."
      : "This PC doesn't look like a handheld. Couch mode still draws its controls "
        + "for a finger by itself the first time you touch the screen.";
  const ex = h.extras;
  const buttons = ex ? `${ex.app}: give ${ex.buttons ? `${ex.buttons}` : "a back button"} `
    + `the key ${couchKey.toUpperCase()} (the "Open couch mode" hotkey above) to jump `
    + "into couch mode from anywhere." : "";
  return `${found}Couch mode is drawn for your thumbs from the start — the bottom `
    + "row becomes buttons you can tap, with a Back on every screen. "
    + (buttons ? `The extra buttons belong to ${buttons}` : "");
}

function renderData(panel) {
  panel.innerHTML = `
    <section class="panel">
      <h2>Disk space</h2>
      <p class="hint">See what your installed games weigh and what's been
        quiet for months — ${link("#/storage", "open Free up space")}.</p>
    </section>
    <section class="panel">
      <h2>Backup &amp; transfer</h2>
      <p class="hint">Save your whole library — games, artwork, settings — to one
        zip, for safety or to move orbit to another PC.</p>
      <!-- what has changed since the last zip (idea-backup-diff). Filled in
           after the answer lands, so the panel never flashes a wrong line. -->
      <p class="bk-diff" id="bk-diff" hidden></p>
      <label class="check-row"><input type="checkbox" id="bk-secrets">
        Include my API keys in the backup</label>
      <div class="row">
        <button id="bk-export">${icon("download")} Export backup…</button>
        <span id="bk-export-status" class="hint"></span>
      </div>
    </section>
    <section class="panel">
      <h2>Save-game snapshots</h2>
      <p class="hint">Where per-game save snapshots are stored (each game
        page has "Set up backups" — orbit finds the save folder for you).
        Leave empty to keep them in orbit's data folder.</p>
      <div class="row">
        <input id="sbdest" placeholder="(orbit's data folder)" style="flex:1">
        <button id="sbdest-browse" class="ghost">Browse…</button>
      </div>
      <label>Keep
        <span class="row-inline">
          <input id="sbkeep" type="number" min="1" max="50" value="5"
                 style="width:80px">
          <span class="hint">snapshots per game — older ones are deleted as new
            ones are made</span>
        </span></label>
      <span id="sbdest-status" class="hint"></span>
    </section>
    <section class="panel">
      <h2>Restore from a backup</h2>
      <p class="hint">Replaces your current library with the one in the backup.
        Your game files on disk are not touched.</p>
      <div class="row">
        <input id="bk-path" placeholder="path to a backup .zip" style="flex:1">
        <button id="bk-browse" class="ghost">Browse…</button>
      </div>
      <!-- On by default: a restore that cannot bring the old settings back
           the way they were is a problem. What
           happens to each kind of setting: backup.restored_settings. -->
      <label class="check-row"><input type="checkbox" id="bk-settings" checked>
        Also restore my settings</label>
      <p class="hint">Theme, sidebar, Home rows, game folders and every other
        choice go back to how they were in the backup. API keys the backup
        doesn't include stay as they are on this PC.</p>
      <p class="hint" style="margin-top:10px">Account logins are never part of
        a backup — on a new PC, sign in again under
        ${link("#/settings/connections", "Connections")}.</p>
      <div class="row">
        <button id="bk-import" class="danger">Restore (replace library)</button>
        <span id="bk-import-status" class="hint"></span>
      </div>
    </section>`;
  // save-snapshot output folder
  const sbInput = panel.querySelector("#sbdest");
  const sbStatus = panel.querySelector("#sbdest-status");
  const sbKeep = panel.querySelector("#sbkeep");
  let sbConf = { keep: 5, dest: "" };
  getSettings().then((s) => {
    sbConf = { keep: 5, dest: "", ...(s.save_backup ?? {}) };
    sbInput.value = sbConf.dest || "";
    sbKeep.value = sbConf.keep;
  }).catch(() => {});
  // `keep` was documented as a setting, fixed at 5, and reachable only by
  // hand-editing settings.json (idea-snapshot-count).
  sbKeep.addEventListener("change", async () => {
    const keep = Math.max(1, Math.min(50, parseInt(sbKeep.value, 10) || 5));
    sbKeep.value = keep;
    try {
      sbConf = { ...sbConf, keep };
      await patchSettings({ save_backup: { keep } });
      sbStatus.textContent = `Keeping the newest ${keep} snapshots of each game.`;
    } catch (err) { sbStatus.textContent = err.message; }
  });
  // The server checks the folder (save_backup.folder_problem): it must be a
  // full path orbit can create and write into. "New snapshots land there"
  // used to be said for any typo; a refusal is said, and not saved.
  const saveSbDest = async (dest) => {
    try {
      await patchSettings({ save_backup: { dest } });
      sbConf = { ...sbConf, dest };
      sbInput.removeAttribute("aria-invalid");
      sbStatus.textContent = dest
        ? `New snapshots land in ${dest} from now on.` : "Back to the data folder.";
    } catch (err) {
      sbInput.setAttribute("aria-invalid", "true");
      sbStatus.textContent = `${err.message} Nothing was changed — snapshots `
        + `still go to ${sbConf.dest || "orbit's data folder"}.`;
    }
  };
  panel.querySelector("#sbdest-browse").addEventListener("click", async () => {
    try {
      const p = await pickFolder();
      if (p.path) { sbInput.value = p.path; saveSbDest(p.path); }
    } catch (err) { sbStatus.textContent = err.message; }
  });
  sbInput.addEventListener("change", () => saveSbDest(sbInput.value.trim()));

  // "14 new games, 3 collections, settings changed, since the last zip."
  // Re-read after an export, because the answer it gives is then "nothing" —
  // which is the whole point of having just pressed the button.
  const diffEl = panel.querySelector("#bk-diff");
  const paintDiff = async () => {
    try {
      const { backupDiffLine } = await import("../backup-diff-derive.js");
      const line = backupDiffLine(await backupStatus());
      if (!diffEl.isConnected) return;          // user left while it was in flight
      diffEl.textContent = line;
      diffEl.hidden = false;
    } catch { diffEl.hidden = true; }           // no line beats a wrong line
  };
  paintDiff();

  // One export at a time: a double-click used to start two in the same minute,
  // and they tripped over each other's temp files (audit PERS-15).
  const exportBtn = panel.querySelector("#bk-export");
  exportBtn.addEventListener("click", async () => {
    const status = panel.querySelector("#bk-export-status");
    exportBtn.disabled = true;
    status.textContent = "Exporting…";
    try {
      const r = await exportBackup({
        include_secrets: panel.querySelector("#bk-secrets").checked });
      status.textContent = "Saved to " + r.path;
      paintDiff();
    } catch (err) { status.textContent = err.message; }
    finally { exportBtn.disabled = false; }
  });
  panel.querySelector("#bk-browse").addEventListener("click", async () => {
    try {
      const p = await pickFile("backup");
      if (p.path) panel.querySelector("#bk-path").value = p.path;
    } catch (err) { panel.querySelector("#bk-import-status").textContent = err.message; }
  });
  const importBtn = panel.querySelector("#bk-import");
  importBtn.addEventListener("click", async () => {
    const path = panel.querySelector("#bk-path").value.trim();
    const status = panel.querySelector("#bk-import-status");
    if (!path) { status.textContent = "Pick a backup file first."; return; }
    const withSettings = panel.querySelector("#bk-settings").checked;
    if (!await appConfirm(withSettings
        ? "Replace your current library and your settings with this backup?"
          + " This can't be undone."
        : "Replace your current library with this backup? Your settings stay"
          + " as they are. This can't be undone.",
        { yes: withSettings ? "Replace everything" : "Replace library",
          danger: true }))
      return;
    importBtn.disabled = true;
    status.textContent = "Restoring…";
    try {
      const r = await importBackup({ path, restore_settings: withSettings });
      status.textContent = "";
      const { restoreDoneLine } = await import("../backup-diff-derive.js");
      // Said in a dialog, not the status line: the reload that puts the
      // restored theme, sidebar and Home on screen wipes this page.
      await appAlert(restoreDoneLine(r, withSettings), { title: "Restored" });
      location.reload();
    } catch (err) {
      status.textContent = err.message;
      importBtn.disabled = false;
    }
  });
}

/* ── "Your library" tab ───────────────────────────────────────
   Two things that had no home before: the entries launchers report that
   aren't games, and rename/delete for the three list kinds (the backend
   could do it from day one; nothing ever called it). */
async function renderLibraryTab(panel) {
  panel.innerHTML = `
    <section class="panel" id="junk-panel" hidden>
      <h2>These don't look like games</h2>
      <p class="hint">Launchers report a few things that aren't games — the
        Battle.net app itself, add-ons like Cyberpunk's REDmod. orbit found
        these with no way to start them. Hide the ones that aren't games;
        Keep tells orbit to stop asking.</p>
      <div id="junk-list" class="junk-list"></div>
    </section>
    <section class="panel" id="hours-panel">
      <h2>Hours from other launchers</h2>
      <p class="hint">GOG Galaxy keeps the hours you played on Xbox, Epic and
        the other platforms it's connected to. orbit reads them from Galaxy's
        own file on this PC — no sign-in, nothing online. Each game adds up the
        hours of every launcher (press the hours on its page to see them, or
        pick one there); hours you added yourself are never changed, and games
        only Galaxy knows join your library.</p>
      <div class="row">
        <button id="galaxy-import">${icon("download")} Bring in hours from GOG Galaxy</button>
        <span id="galaxy-status" class="hint"></span>
      </div>
    </section>
    <section class="panel">
      <h2>Your lists</h2>
      <p class="hint">Tags, saved views and the collections you made
        yourself. Renaming or deleting one never touches the games in it.</p>
      <div id="lists-box"></div>
    </section>`;

  // One button for every hour GOG Galaxy knows; re-runnable
  const galaxyBtn = panel.querySelector("#galaxy-import");
  const galaxyStatus = panel.querySelector("#galaxy-status");
  const gamesWord = (n) => `${n} ${n === 1 ? "game" : "games"}`;
  const drawGalaxy = (st) => {
    galaxyBtn.disabled = !st.installed;
    galaxyStatus.textContent = !st.installed
      ? "GOG Galaxy isn't installed on this PC."
      : st.last ? `Last brought in ${formatDate(st.last.imported_at)}`
        + ` — hours for ${gamesWord(st.last.games)}.` : "";
  };
  getGalaxyHours().then(drawGalaxy).catch(() => { /* offline: the row stays as drawn */ });
  galaxyBtn.addEventListener("click", async () => {
    galaxyBtn.disabled = true;
    galaxyStatus.textContent = "Reading GOG Galaxy…";
    try {
      const res = await importGalaxyHours();
      galaxyStatus.textContent = `Done — hours for ${gamesWord(res.games)}`
        + (res.added ? `; ${gamesWord(res.added)} only Galaxy knew joined your library.` : ".");
      if (res.added) refreshSidebarNav({ games: true });
    } catch (err) {
      galaxyStatus.textContent = err.message;
    } finally {
      galaxyBtn.disabled = false;
    }
  });

  const junkPanel = panel.querySelector("#junk-panel");
  const junkList = panel.querySelector("#junk-list");
  const drawJunk = async () => {
    let games = [];
    try {
      ({ games } = await unlaunchableGames());
    } catch { /* offline: the section simply stays hidden */ }
    junkPanel.hidden = !games.length;
    junkList.replaceChildren(...games.map((g) => {
      const row = document.createElement("div");
      row.className = "junk-row";
      row.innerHTML = `
        ${g.cover_path
          ? `<img loading="lazy" src="${esc(mediaUrl(g.cover_path, WIDTHS.thumb))}"
              style="${focusStyle(g, g.cover_path)}" alt="">`
          : '<span class="junk-noart"></span>'}
        <div class="junk-t"><b>${esc(g.title)}</b>
          <span>${esc(providerLabel(g.provider))} · no way to launch it</span></div>
        <button class="ghost" data-hide>${icon("eyeOff", { size: 14 })} Hide</button>
        <button class="ghost" data-keep>Keep</button>`;
      row.querySelector("[data-hide]").addEventListener("click", async () => {
        try {
          const { patchGame } = await import("../api.js");
          await patchGame(g.id, { hidden: true });
          drawJunk();
        } catch (err) { appAlert(err.message); }
      });
      row.querySelector("[data-keep]").addEventListener("click", async () => {
        try { await keepGame(g.id); drawJunk(); }
        catch (err) { appAlert(err.message); }
      });
      return row;
    }));
  };
  drawJunk();

  const box = panel.querySelector("#lists-box");
  const drawLists = async () => {
    const [tags, views, colls] = await Promise.all([
      getTags().catch(() => []), getViews().catch(() => []),
      getUserCollections().catch(() => []),
    ]);
    const KINDS = [
      ["Tags", tags, renameTag, deleteTag,
       "Its games keep their other tags."],
      ["Saved views", views, renameView, deleteView,
       "Only the saved filter goes away."],
      ["Collections you made", colls, renameUserCollection, deleteUserCollection,
       "The games stay in your library."],
    ];
    box.replaceChildren(...KINDS.filter(([, items]) => items.length)
      .map(([label, items, rename, remove, warn]) => {
        const sec = document.createElement("div");
        sec.className = "lists-group";
        sec.innerHTML = `<h3>${label}</h3>`;
        for (const it of items) {
          const row = document.createElement("div");
          row.className = "lists-row";
          row.innerHTML = `<b>${esc(it.name)}</b>
            <button class="ghost" data-ren>Rename</button>
            <button class="ghost danger" data-del>Delete</button>`;
          row.querySelector("[data-ren]").addEventListener("click", async () => {
            const name = await appPrompt({ title: "Rename",
              label: `New name for “${it.name}”:`, value: it.name });
            if (!name || !name.trim() || name.trim() === it.name) return;
            try { await rename(it.id, name.trim()); drawLists(); }
            catch (err) { appAlert(err.message); }
          });
          row.querySelector("[data-del]").addEventListener("click", async () => {
            if (!await appConfirm(`Delete “${it.name}”? ${warn}`,
                                  { yes: "Delete", danger: true })) return;
            try { await remove(it.id); drawLists(); }
            catch (err) { appAlert(err.message); }
          });
          sec.append(row);
        }
        return sec;
      }));
    if (!box.children.length) {
      const p = document.createElement("p");
      p.className = "hint";
      p.textContent = "Nothing yet — tag a game, or save a filter as a view,"
        + " and it shows up here.";
      box.append(p);
    }
  };
  drawLists();
}

async function renderFolders(panel) {
  panel.innerHTML = `
    <section class="panel">
      <h2>Game folders</h2>
      <p class="hint">Link a folder that holds games (e.g. <b>C:\\Games</b>).
        Each subfolder inside becomes a game — covers and details are fetched
        automatically — and the folder shows up as its own category in the
        sidebar. Rename a category any time.</p>
      <div class="row">
        <button id="fld-add">${icon("plus")} Add folder</button>
        <button id="fld-scan" class="ghost">${icon("refresh")} Scan folders</button>
        <span id="fld-status" class="hint"></span>
      </div>
      <div id="fld-list" class="folder-list"></div>
    </section>`;
  const status = panel.querySelector("#fld-status");
  // After a change, the sidebar too: it lists every folder with its count,
  // and the hint above promises the new one shows up there.
  const changed = async () => { await draw(); refreshSidebarNav({ games: true }); };

  const draw = async () => {
    let folders = [];
    try { folders = await getFolders(); } catch { /* offline */ }
    registerSources(Object.fromEntries(folders.map((f) => [f.id, f.name])));
    const list = panel.querySelector("#fld-list");
    if (!folders.length) {
      list.innerHTML = `<p class="hint">No folders linked yet.</p>`;
      return;
    }
    list.innerHTML = folders.map((f) => `
      <div class="folder-row${f.enabled ? "" : " disabled"}" data-id="${esc(f.id)}">
        <span class="folder-ic">${icon("folder")}</span>
        <input class="folder-name" value="${esc(f.name)}" ${f.enabled ? "" : "disabled"}>
        <span class="folder-path" data-tip="${esc(f.path)}">${esc(f.path)}</span>
        <span class="chip">${f.count} ${f.count === 1 ? "game" : "games"}</span>
        ${f.enabled ? "" : `<button class="ghost folder-resume">Resume</button>`}
        <button class="icon-btn folder-remove" data-tip="Remove folder &amp; delete its games" data-tip-side="left">${icon("trash")}</button>
      </div>`).join("");
    for (const inp of list.querySelectorAll(".folder-name")) {
      inp.addEventListener("change", async (ev) => {
        const id = ev.target.closest(".folder-row").dataset.id;
        try { await renameFolder(id, ev.target.value.trim() || "Folder"); await changed(); }
        catch (err) { status.textContent = err.message; }
      });
    }
    for (const b of list.querySelectorAll(".folder-remove")) {
      b.addEventListener("click", async (ev) => {
        const row = ev.target.closest(".folder-row");
        const id = row.dataset.id;
        const name = row.querySelector(".folder-name").value.trim() || "this folder";
        const count = row.querySelector(".chip").textContent.trim();
        if (!await appConfirm(`Remove "${name}" and delete its ${count} from orbit?\n\n`
          + "Your game files on disk are NOT touched — this only removes them from"
          + " the library (with their play history and save snapshots).",
          { yes: "Remove folder", danger: true }))
          return;
        try { await removeFolder(id); await changed(); }
        catch (err) { status.textContent = err.message; }
      });
    }
    for (const b of list.querySelectorAll(".folder-resume")) {
      b.addEventListener("click", async (ev) => {
        const row = ev.target.closest(".folder-row");
        try {
          await addFolder({ path: row.querySelector(".folder-path").textContent });
          await changed();
        } catch (err) { status.textContent = err.message; }
      });
    }
  };

  panel.querySelector("#fld-add").addEventListener("click", async () => {
    let path = "";
    try { path = (await pickFolder()).path || ""; }
    catch {
      path = await appPrompt({ title: "Link a folder",
        label: "Paste the full folder path:",
        placeholder: "C:\\Games" }) || "";
    }
    if (!path) return;
    status.textContent = "Scanning…";
    try {
      const r = await addFolder({ path });
      await draw();   // the folder row appears even before games are confirmed
      const added = await reviewFolderCandidates(r.candidates);
      status.textContent = r.candidates.length
        ? `Added ${added} of ${r.candidates.length} found in ${r.folder.name}.`
        : `No games found in ${r.folder.name}.`;
      await changed();
    } catch (err) { status.textContent = err.message; }
  });

  panel.querySelector("#fld-scan").addEventListener("click", async () => {
    status.textContent = "Scanning…";
    try {
      const r = await scanFolders();
      const added = await reviewFolderCandidates(r.candidates);
      status.textContent = r.candidates.length
        ? `Added ${added} new ${added === 1 ? "game" : "games"}.`
        : "No new games found.";
      await changed();
    } catch (err) { status.textContent = err.message; }
  });

  await draw();
}

const FQ_STAGE = {
  starting: "starting…", matching: "matching", details: "fetching details",
  artwork: "fetching artwork", saving: "saving", controller: "controller",
};
const FQ_MODE = { full: "Full fetch", controller: "Controller only", missing: "Missing info" };
const FQ_OUTCOME = { matched: "Newly matched", reused: "Already matched · refreshed",
  review: "Matched · needs review", unmatched: "No catalogue match",
  controller: "Controller support",
  // SteamGridDB without IGDB keys: art only, never a match
  art: "Artwork only (no IGDB keys)", art_kept: "Artwork already here",
  no_art: "No SteamGridDB art found" };

const FQ_FILTERS = [["all", "All"], ["active", "Active"], ["queued", "Queued"],
                    ["done", "Done"], ["error", "Failed"]];

// The Fetch-queue settings tab.
function renderFetchQueue(panel) {
  panel.innerHTML = `
    <section class="panel">
      <h2>Fetch queue</h2>
      <p class="hint" style="margin-top:0">What metadata is being pulled — covers, genres and
        details from IGDB &amp; SteamGridDB. Filter by status; click a game for details.</p>
      <div class="fq-filters" id="fq-filters"></div>
      <p class="hint" id="fq-summary" style="margin:10px 0 0"></p>
      <div id="fq-list" class="fq-list"></div>
    </section>
    <section class="panel" id="fqb-panel" hidden>
      <div class="fqb-head">
        <div>
          <h2 style="margin:0">Couldn’t match</h2>
          <p class="hint" style="margin:6px 0 0">These games failed to find a catalogue match
            after a few automatic tries, so the app stopped re-pulling them on every launch.
            Open one to pick the right game by hand, or hit Retry if the catalogue might have it
            now. A game that matches drops off this list automatically.</p>
        </div>
        <button id="fqb-retry-all" class="ghost">${icon("refresh")} Retry all</button>
      </div>
      <div id="fqb-list" class="fq-list"></div>
    </section>`;
  mountFetchQueue(panel);
  mountBenched(panel);
}

// The "Couldn't match" section under the queue: games benched after STRIKE_LIMIT
// failed auto-fetches. Hidden when empty (a near-empty section is hidden). Polls slowly — these
// change rarely. Retry resets a game's strikes + re-queues it.
function mountBenched(panel) {
  const wrap = panel.querySelector("#fqb-panel");
  const list = panel.querySelector("#fqb-list");
  const retryAll = panel.querySelector("#fqb-retry-all");
  if (!wrap || !list || !retryAll) return;
  const REASON = { unmatched: "no catalogue match", needs_review: "match needs review" };
  const render = (benched) => {
    wrap.hidden = benched.length === 0;
    retryAll.hidden = benched.length < 2;   // pointless for a single game
    list.innerHTML = benched.map((g) => {
      const thumb = g.cover_path
        ? `<img class="fq-thumb" loading="lazy" src="${esc(mediaUrl(g.cover_path, WIDTHS.thumb))}"
            style="${focusStyle(g, g.cover_path)}" alt="">`
        : `<div class="fq-thumb fq-ph"></div>`;
      const tries = `${g.match_strikes} tr${g.match_strikes === 1 ? "y" : "ies"}`;
      const sub = `${esc(providerLabel(g.provider))} · gave up after ${tries} · ${REASON[g.match_status] || esc(g.match_status)}`;
      return `<div class="fq-row fqb-row" data-id="${g.id}">
        ${thumb}
        <span class="fq-main"><span class="fq-name">${esc(g.title)}</span>
          <span class="fq-sub">${sub}</span></span>
        <span class="fqb-actions">
          <!-- match list: the list used to be a dead end — it told you a
               game couldn't be matched and gave you nowhere to go. This opens
               the Fix match box already searching for the title. -->
          <a class="fqb-fix" href="#/game/${g.id}/fix">Fix match</a>
          <a class="int-link" href="#/game/${g.id}">Open →</a>
          <button class="ghost fqb-retry" data-id="${g.id}">Retry</button>
        </span>
      </div>`;
    }).join("");
  };
  const tick = async () => {
    if (!panel.isConnected) return;
    try {
      const body = await benchedGames();
      if (panel.isConnected) render(body.benched || []);
    } catch { /* transient — next tick catches up */ }
    if (panel.isConnected) setTimeout(tick, 3000);
  };
  list.addEventListener("click", async (ev) => {
    const btn = ev.target.closest(".fqb-retry");
    if (!btn) return;
    btn.disabled = true; btn.textContent = "Retrying…";
    try { await retryBenched({ game_id: Number(btn.dataset.id) }); } catch { /* */ }
    tick();
  });
  retryAll.addEventListener("click", async () => {
    retryAll.disabled = true;
    try { await retryBenched({}); } catch { /* */ } finally { retryAll.disabled = false; }
    tick();
  });
  tick();
}

// Polls /api/metadata/queue, shows the active job + what's waiting + recent
// results as a flat list filterable by status, each row expandable for detail.
// Self-cancels when the pane is replaced (panel.isConnected goes false).
function mountFetchQueue(panel) {
  const filtersEl = panel.querySelector("#fq-filters");
  const summary = panel.querySelector("#fq-summary");
  const list = panel.querySelector("#fq-list");
  if (!filtersEl || !list) return;
  let byId = new Map();
  let filter = "all";
  let last = null;            // last queue state, to re-render on a filter click
  const expanded = new Set(); // ids whose detail is open — survive the 1.8s re-render
  const thumb = (g) => g.cover_path
    ? `<img class="fq-thumb" loading="lazy" src="${esc(mediaUrl(g.cover_path, WIDTHS.thumb))}"
        style="${focusStyle(g, g.cover_path)}" alt="">`
    : `<div class="fq-thumb fq-ph"></div>`;
  const row = (it) => {
    const g = byId.get(it.id) || {};
    const name = esc(g.title || `Game #${it.id}`);
    const badge = it.status === "active" ? esc(FQ_STAGE[it.stage] || it.stage || "working")
      : it.status === "queued" ? "queued" : it.status === "error" ? "failed" : "done";
    // a second line where it helps: the failure reason (so you can diagnose at a
    // glance) and the mode on a finished row.
    const sub = it.status === "error"
      ? `<span class="fq-sub fq-err">${esc(String(it.error || "couldn't match this title").slice(0, 90))}</span>`
      : it.status === "done"
        ? `<span class="fq-sub">${esc(FQ_MODE[it.mode] || it.mode || "full")}${g.cover_path ? " · cover ✓" : ""}</span>`
        : "";
    const bar = it.status === "active" ? `<div class="fq-bar"><i></i></div>` : "";
    // Rich detail from the per-job report (history rows). Active/queued rows have
    // no report yet, so fall back to the game row.
    const r = it.report;
    const lines = [];
    if (r) {
      lines.push(`<b>${esc(FQ_OUTCOME[r.outcome] || r.outcome || "—")}</b>`);
      if (r.source && r.source.length) lines.push(`Source: ${esc(r.source.join(" · "))}`);
      const art = r.art || {};
      const got = [];
      for (const k of ["cover", "hero", "logo"]) if (art[k]) got.push(`${k} <em>(${esc(art[k])})</em>`);
      if (art.screenshots) {
        const sn = art.screenshots.new || 0, sr = art.screenshots.reused || 0;
        got.push(`${sn + sr} screenshots <em>(${sn} new)</em>`);
      }
      if (r.genres) got.push(`${r.genres} genres`);
      if (r.controller) got.push(`controller: ${esc(r.controller)}`);
      if (got.length) lines.push(`Fetched: ${got.join(" · ")}`);
      const loc = (r.paths && (r.paths.cover || r.paths.hero || r.paths.logo)) || null;
      if (loc) lines.push(`Saved to: <code>media/${esc(loc)}</code>`);
    } else {
      let genres = []; try { genres = JSON.parse(g.genres || "[]"); } catch { /* */ }
      lines.push(`Mode: ${esc(FQ_MODE[it.mode] || it.mode || "full")}`);
      if (g.match_status) lines.push(`Current match: ${esc(g.match_status)}`);
      lines.push(`Cover ${g.cover_path ? "✓" : "—"} · Genres ${genres.length}`);
    }
    if (it.took != null) lines.push(`Took ${it.took}s`);
    if (it.at) lines.push(`Finished ${new Date(it.at * 1000).toLocaleTimeString()}`);
    if (it.error) lines.push(`<span class="fq-err">Error: ${esc(String(it.error))}</span>`);
    const det = lines.join("<br>");
    return `<div class="fq-row fq-${it.status}" data-id="${it.id}">
      <button class="fq-head" type="button">${thumb(g)}
        <span class="fq-main"><span class="fq-name">${name}</span>${sub}</span>
        <span class="fq-badge fq-b-${it.status}">${badge}</span></button>
      ${bar}
      <div class="fq-detail" ${expanded.has(it.id) ? "" : "hidden"}><span>${det}</span>
        <a class="int-link" href="#/game/${it.id}">Open game →</a></div>
    </div>`;
  };
  const itemsOf = (qs) => {
    const out = [];
    if (qs.active) out.push({ id: qs.active.id, mode: qs.active.mode, status: "active", stage: qs.active.stage });
    for (const q of qs.queued) out.push({ id: q.id, mode: q.mode, status: "queued" });
    for (const h of qs.history) out.push({ id: h.id, mode: h.mode,
      status: h.status === "error" ? "error" : "done", error: h.error, at: h.at });
    return out;
  };
  const render = (qs) => {
    last = qs;
    const all = itemsOf(qs);
    const count = { active: qs.active ? 1 : 0, queued: qs.queued_total || 0, done: 0, error: 0 };
    for (const it of all) if (it.status === "done" || it.status === "error") count[it.status]++;
    count.all = count.active + count.queued + count.done + count.error;
    filtersEl.innerHTML = FQ_FILTERS.map(([k, label]) =>
      `<button class="fq-chip${filter === k ? " on" : ""}" data-f="${k}">${label}`
      + `<span class="fq-chip-n">${count[k] ?? 0}</span></button>`).join("");
    const inQ = (qs.queued_total || 0) + (qs.active ? 1 : 0);
    summary.textContent = inQ
      ? `${inQ} in the queue · ${qs.done} done · ${qs.errors} failed this session`
      : `Idle · ${qs.done} done · ${qs.errors} failed this session`;
    let shown = filter === "all" ? all : all.filter((it) => it.status === filter);
    if (filter === "all") {   // keep the finished list from burying the live items
      const live = shown.filter((it) => it.status === "active" || it.status === "queued");
      const fin = shown.filter((it) => it.status === "done" || it.status === "error").slice(0, 12);
      shown = [...live, ...fin];
    }
    const more = (filter === "all" || filter === "queued") && qs.queued_total > qs.queued.length
      ? `<p class="hint" style="padding:4px 6px">…and ${qs.queued_total - qs.queued.length} more queued</p>` : "";
    list.innerHTML = (shown.map(row).join("") + more)
      || `<div class="fq-empty">${icon(filter === "error" ? "check" : "check", { size: 26 })}
          <p>${filter === "all" ? "Nothing in the queue." : `No ${filter === "error" ? "failed" : filter} games.`}</p>
          <p class="hint">Pull missing info from ${link("#/settings/general", "General")}.</p></div>`;
  };
  filtersEl.addEventListener("click", (ev) => {
    const chip = ev.target.closest(".fq-chip");
    if (!chip) return;
    filter = chip.dataset.f;
    if (last) render(last);   // re-filter immediately with the data we have
  });
  list.addEventListener("click", (ev) => {
    const head = ev.target.closest(".fq-head");
    if (!head) return;
    const rowEl = head.closest(".fq-row");
    const det = rowEl?.querySelector(".fq-detail");
    if (!det) return;
    det.hidden = !det.hidden;
    // remember the open/closed state by game id so the 1.8s re-render (when a new
    // game enters the queue) doesn't snap the detail you're reading shut again.
    const id = Number(rowEl.dataset.id);
    if (det.hidden) expanded.delete(id); else expanded.add(id);
  });
  const tick = async () => {
    if (!panel.isConnected) return;          // pane replaced → stop polling
    try {
      const [qs, games] = await Promise.all([metadataQueue(), getGames()]);
      byId = new Map(games.map((g) => [g.id, g]));
      if (panel.isConnected) render(qs);
    } catch { /* transient — next tick catches up */ }
    if (panel.isConnected) setTimeout(tick, 1800);
  };
  tick();
}

function renderGeneral(panel, s) {
  panel.innerHTML = `
    <section class="panel">
      <h2>Metadata API keys <span class="hint">(free, one-time setup)</span></h2>
      <p class="hint">Each key works on its own. With both, SteamGridDB's art
        comes first and IGDB fills in the details and anything it lacks.</p>
      <div id="key-cards"></div>
      <label class="check-row"><input type="checkbox" id="official-only"
             ${s.official_stores_only ? "checked" : ""}>
        Official stores only — ignore key resellers when checking prices
        (wishlist alerts and the Store page alike)</label>
      <label id="region-row" style="margin-top:14px">Prices for
        <select id="region-sel" disabled><option>Reading your region…</option></select></label>
      <p class="hint" id="region-note">Which country's prices the Store, the
        deals, the price compare and your wishlist ask the shops for.</p>
      <div class="row">
        <button id="save">${icon("check")} Save</button>
        <button id="fetch-missing" class="ghost">${icon("refresh")} Fetch missing game info</button>
        <button id="fetch-controller" class="ghost">${icon("gamepad")} Fetch controller support (fast)</button>
        <span id="status" class="hint"></span>
      </div>
      <p class="hint">“Fetch missing game info” only pulls games still without a
        cover, genres or a match — the rest are already up to date, so it’s
        quick. Use “Re-fetch everything” after an app update if you want every
        game re-pulled from scratch.</p>
      <div class="row">
        <button id="fetch-all" class="ghost">Re-fetch everything</button>
      </div>
      <p class="hint" style="margin-top:10px">Watch progress live in the
        ${link("#/settings/queue", "Fetch queue")} tab.</p>
    </section>`;
  // S4. This is the one tab with a Save button (keys are pasted, not
  // toggled), and three things went wrong around it: the checkbox below only
  // stuck if Save was pressed too; the Fetch buttons ran on the SAVED keys,
  // so pasting keys and pressing Fetch answered "API keys not configured";
  // and typed keys vanished without a word on leaving. Now the checkbox saves
  // itself, a Fetch saves typed keys first, and leaving with unsaved keys
  // says so.
  // The boxes are the API key assistant's (js/key-assistant.js): a key it
  // recognises — copied in the browser, or pasted — is saved at once, just
  // that key; a key TYPED by hand still waits for Save, as before.
  const KEY_FIELDS = ["igdb_client_id", "igdb_client_secret", "sgdb_api_key",
    "itad_api_key"];
  const saved = Object.fromEntries(KEY_FIELDS.map((k) => [k, s[k] || ""]));
  const keyCards = mountKeyAssistant(panel.querySelector("#key-cards"), {
    values: s,
    ids: { igdb_client_id: "igdb-id", igdb_client_secret: "igdb-secret",
           sgdb_api_key: "sgdb-key", itad_api_key: "itad-key" },
    onFill: async (key, value) => {
      if (saved[key] !== value) {
        await patchSettings({ [key]: value });
        saved[key] = value;
      }
      return true;
    },
  });
  const typedKeys = () => keyCards.values();
  const unsaved = () => KEY_FIELDS.some((k) => typedKeys()[k] !== saved[k]);
  const saveKeys = async () => {
    const keys = typedKeys();
    await patchSettings(keys);
    Object.assign(saved, keys);
  };
  panel.querySelector("#save").addEventListener("click", async () => {
    const status = panel.querySelector("#status");
    try {
      await saveKeys();
      status.textContent = "Saved ✓";
    } catch (err) { status.textContent = err.message; }
  });
  panel.querySelector("#official-only").addEventListener("change", async (ev) => {
    const status = panel.querySelector("#status");
    try {
      await patchSettings({ official_stores_only: ev.target.checked });
      status.textContent = "Saved ✓";
    } catch (err) { status.textContent = err.message; }
  });
  // Whose prices orbit shows. "Follow Windows" is the default: it reads the
  // Region setting of this PC (Windows Settings -> Time & language -> Language &
  // region -> Country or region). A country picked here wins over Windows.
  const regionSel = panel.querySelector("#region-sel");
  const regionNote = panel.querySelector("#region-note");
  let filling = false;
  const fillRegion = (r) => {
    const follow = r.windows ? `Follow Windows (${r.windows_name})`
      : "Follow Windows (not readable, so Germany)";
    regionSel.innerHTML = `<option value="">${esc(follow)}</option>`
      + r.choices.map((c) => `<option value="${esc(c.code)}">${esc(c.name)} · ${esc(c.currency)}</option>`).join("");
    regionSel.value = r.following ? "" : r.country;
    regionSel.disabled = false;
    // the drop-down button (select.js) only re-labels itself on `change`
    filling = true;
    regionSel.dispatchEvent(new Event("change", { bubbles: true }));
    filling = false;
    regionNote.textContent = `Showing ${r.country_name} prices in ${r.currency}. `
      + "Nothing is converted: wishlist prices are fetched again in the new "
      + "currency, and a price alert you set in another currency waits (paused) "
      + "until you switch back or set a new one.";
  };
  getRegion().then((r) => { if (panel.isConnected) fillRegion(r); })
    .catch(() => { regionSel.innerHTML = "<option>Unavailable</option>"; });
  regionSel.addEventListener("change", async () => {
    if (filling) return;
    const status = panel.querySelector("#status");
    try {
      await patchSettings({ store_region: regionSel.value });
      const r = await getRegion();
      setRegion(r);                 // every price drawn from now on
      fillRegion(r);
      // the wishlist forgot the old country's prices; fetch the new ones now
      // instead of leaving the cards blank until the next scan cycle
      checkWishlistPrices().catch(() => {});
      status.textContent = "Saved ✓";
    } catch (err) { status.textContent = err.message; }
  });
  // a Fetch acts on the keys on screen, not the last ones saved
  const keysFirst = async () => { if (unsaved()) await saveKeys(); };
  onViewGone(panel, () => {
    if (!unsaved()) return;
    import("../toast.js").then(({ showToast }) => showToast({
      title: "Your API keys weren't saved",
      body: "You typed keys in Settings → General but didn't press Save, so "
        + "orbit is still using the old ones.", ttl: 9000 })).catch(() => {});
  });
  panel.querySelector("#fetch-missing").addEventListener("click", async () => {
    const status = panel.querySelector("#status");
    try {
      await keysFirst();
      const r = await metadataRefresh({ missing: true });
      status.textContent = r.queued
        ? `Fetching info for ${r.queued} game${r.queued === 1 ? "" : "s"} that were missing covers, genres or a match — the rest were already complete and skipped.`
        : "Everything already has its covers, genres and details — nothing to fetch.";
    } catch (err) { status.textContent = err.message; }
  });
  panel.querySelector("#fetch-all").addEventListener("click", async () => {
    const status = panel.querySelector("#status");
    try {
      await keysFirst();
      const r = await metadataRefresh({ all: true });
      status.textContent = `Re-fetching all ${r.queued} games — covers, genres & details (incl. new style tags) will update shortly.`;
    } catch (err) { status.textContent = err.message; }
  });
  panel.querySelector("#fetch-controller").addEventListener("click", async () => {
    const status = panel.querySelector("#status");
    try {
      await keysFirst();
      const r = await controllerRefresh();
      status.textContent = `Fetching controller support for ${r.queued} Steam games — the badges will fill in shortly (much faster than a full refresh).`;
    } catch (err) { status.textContent = err.message; }
  });
}

function bindDisplay(panel, d, pairs) {
  for (const [sel, key] of pairs) {
    const node = panel.querySelector(sel);
    node.addEventListener("change", (ev) => {
      const value = ev.target.type === "checkbox" ? ev.target.checked : ev.target.value;
      // only the one key, through the one queue (api.js)
      d[key] = value;
      saveDisplay({ [key]: value }).catch((err) => appAlert(err.message));
    });
  }
}

// The Shelf's three looks, named as the design names them.
const SHELF_STYLE_OPTIONS = [["glide", "Glide (default)"], ["orbit", "Orbit"], ["spines", "Spines"]];

function renderDisplay(panel, s) {
  const d = s.display ?? {};
  d.poster_size ??= "m"; d.library_view ??= "grid"; d.shelf_style ??= "glide";
  d.show_titles ??= false; d.merge_duplicates ??= true;
  d.default_sort ??= "title";
  panel.innerHTML = `
    <section class="panel">
      <h2>Display</h2>
      <label>Poster size
        <select id="poster-size">
          <option value="s" ${d.poster_size === "s" ? "selected" : ""}>Small</option>
          <option value="m" ${d.poster_size === "m" ? "selected" : ""}>Medium (default)</option>
          <option value="l" ${d.poster_size === "l" ? "selected" : ""}>Large</option>
        </select></label>
      <label>Library opens as
        <select id="library-view">
          <option value="grid" ${d.library_view === "grid" ? "selected" : ""}>Cover grid (default)</option>
          <option value="list" ${d.library_view === "list" ? "selected" : ""}>List</option>
          <option value="shelf" ${d.library_view === "shelf" ? "selected" : ""}>Shelf</option>
        </select></label>
      <label>Shelf style
        <select id="shelf-style">${SHELF_STYLE_OPTIONS.map(([v, label]) =>
          `<option value="${v}" ${d.shelf_style === v ? "selected" : ""}>${label}</option>`).join("")}
        </select></label>
      <label>Library sorts by
        <select id="default-sort">${SORTS.map(([v, label]) =>
          `<option value="${v}" ${d.default_sort === v ? "selected" : ""}>${label}</option>`).join("")}
        </select></label>
      <label class="check-row"><input type="checkbox" id="show-titles"
        ${d.show_titles ? "checked" : ""}> Show titles under posters</label>
      <label class="check-row"><input type="checkbox" id="merge-duplicates"
        ${d.merge_duplicates ? "checked" : ""}> Merge the same game owned on
        several platforms into one tile</label>
      ${/* The "N/M" count on a cover, and its switch, are gone. It was
             added on request and later taken off on request. The number
             still lives on the Achievements screen and on the game's own page,
             so nothing is lost; the wall is pure artwork. Bring it back by
             restoring `achievementChip(achProgress[g.id])` in library.js. */""}
      <p class="hint">Changes apply the next time you open the library.</p>
    </section>`;
  bindDisplay(panel, d, [["#poster-size", "poster_size"],
    ["#library-view", "library_view"], ["#shelf-style", "shelf_style"],
    ["#default-sort", "default_sort"],
    ["#show-titles", "show_titles"], ["#merge-duplicates", "merge_duplicates"],
  ]);
}

function renderHomeTab(panel, s) {
  const d = s.display ?? {};
  d.hero_trailer ??= true;
  d.home_rows = { collections: true, continue_playing: true, untouched: true,
                  favorites: true, free: true, top_rated: true,
                  recommended: true, updated: true, added: true, deals: true,
                  wishlist_drops: true, coming_up: true, coming: true,
                  backlog: true, ...(d.home_rows ?? {}) };
  panel.innerHTML = `
    <section class="panel">
      <h2>Home page</h2>
      <label class="check-row"><input type="checkbox" id="hero-trailer"
        ${d.hero_trailer ? "checked" : ""}> Play trailers in the hero banner</label>
      <p class="hint" style="margin:4px 0 12px">When off, the banner shows
        artwork only (no internet needed).</p>
      <p class="hint" style="margin-bottom:8px">Show these rows:</p>
      ${Object.entries(ROW_LABELS).map(([key, label]) =>
        `<label class="check-row"><input type="checkbox" class="home-row-toggle"
          data-row="${key}" ${d.home_rows[key] ? "checked" : ""}> ${label}</label>`).join("")}
    </section>
    <section class="panel">
      <h2>Row order</h2>
      ${/* A development label once reached the screen here.
            Nothing in the UI names orbit's own development. */""}
      <p class="hint" style="margin-bottom:8px">Arrange Home yourself
        — ↑/↓ moves a shelf; the order applies instantly on the next Home
        visit. Reset brings back the standard order.</p>
      <div id="home-order-list"></div>
      <button id="home-order-reset" class="ghost" style="margin-top:8px">
        Reset to the standard order</button>
    </section>
    <section class="panel" id="off-home-panel"
      ${(d.home_excluded || []).length ? "" : "hidden"}>
      <h2>Not interested</h2>
      <p class="hint" style="margin-bottom:8px">Games you told Home to stop
        offering (right-click a card on Home). They are still in your
        library.</p>
      <div id="off-home-list"></div>
      <button id="off-home-clear" class="ghost" style="margin-top:8px">
        Show them on Home again</button>
    </section>`;
  // S1: these sent `{...d, home_rows}` and updated `d` only AFTER the PUT, so
  // two quick ticks each sent the rows from before the other — the second
  // undid the first. Now each sends only its own key, through the one queue.
  panel.querySelector("#hero-trailer").addEventListener("change", (ev) => {
    d.hero_trailer = ev.target.checked;
    saveDisplay({ hero_trailer: ev.target.checked })
      .catch((err) => appAlert(err.message));
  });
  for (const box of panel.querySelectorAll(".home-row-toggle")) {
    box.addEventListener("change", (ev) => {
      d.home_rows = { ...d.home_rows, [ev.target.dataset.row]: ev.target.checked };
      saveDisplay({ home_rows: { [ev.target.dataset.row]: ev.target.checked } })
        .catch((err) => appAlert(err.message));
    });
  }

  // The "not interested" list, with the titles spelled out so it
  // isn't a mystery box of ids
  (async () => {
    const ids = d.home_excluded || [];
    if (!ids.length) return;
    const listEl = panel.querySelector("#off-home-list");
    let names = ids.map((id) => `#${id}`);
    try {
      const { getGames } = await import("../api.js");
      const byId = new Map((await getGames()).map((g) => [g.id, g.title]));
      names = ids.map((id) => byId.get(id) || `#${id}`);
    } catch { /* ids are honest enough offline */ }
    listEl.textContent = names.join(" · ");
    panel.querySelector("#off-home-clear").addEventListener("click", async () => {
      try {
        await saveDisplay({ home_excluded: [] });
        d.home_excluded = [];
        panel.querySelector("#off-home-panel").hidden = true;
      } catch (err) { appAlert(err.message); }
    });
  })();

  // The user's own shelf order (home-order.js merges unknowns back)
  (async () => {
    const { HOME_ROW_ORDER, orderRows } = await import("../home-order.js");
    const listEl = panel.querySelector("#home-order-list");
    let order = orderRows(HOME_ROW_ORDER, d.home_order);
    const saveOrder = () => {
      d.home_order = [...order];
      saveDisplay({ home_order: [...order] }).catch((err) => appAlert(err.message));
    };
    const paint = () => {
      listEl.replaceChildren(...order.map((key, i) => {
        const row = document.createElement("div");
        row.className = "ho-row";
        row.innerHTML = `<b>${ROW_LABELS[key] || key}</b>
          <button class="icon-btn ho-up" ${i === 0 ? "disabled" : ""}>↑</button>
          <button class="icon-btn ho-down" ${i === order.length - 1 ? "disabled" : ""}>↓</button>`;
        row.querySelector(".ho-up").addEventListener("click", () => {
          [order[i - 1], order[i]] = [order[i], order[i - 1]];
          paint(); saveOrder();
        });
        row.querySelector(".ho-down").addEventListener("click", () => {
          [order[i + 1], order[i]] = [order[i], order[i + 1]];
          paint(); saveOrder();
        });
        return row;
      }));
    };
    paint();
    panel.querySelector("#home-order-reset").addEventListener("click", () => {
      order = [...HOME_ROW_ORDER];
      paint();
      d.home_order = null;              // null = the standard order
      saveDisplay({ home_order: null }).catch((e) => appAlert(e.message));
    });
  })();
}

function renderAbout(panel) {
  panel.innerHTML = `
    <section class="panel">
      <h2>About orbit</h2>
      <p class="hint">Your games from every launcher, in one place. Built with
        Python + Flask + plain web tech — everything runs locally on your PC and
        your data never leaves it (no accounts, no cloud; your library stays on
        this machine).</p>
      <p class="hint">Connect platforms under the
        ${link("#/settings/connections", "Connections")} tab, then head to your
        ${link("#/library", "library")} and hit <b>Scan launchers</b> to pull in
        installed games. Tune the look under
        ${link("#/settings/appearance", "Appearance")} and the start screen under
        ${link("#/settings/home", "Home")}.</p>
    </section>`;
}
