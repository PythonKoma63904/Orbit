// Couch Mode: the couch engine (carved out of
// views/fullscreen.js with no change in behaviour). A console "10-foot" UI
// over the same Flask API: one engine, a SHELL that decides where the way
// around lives (couch/shells/, `display.couch.layout`), and one module per
// screen (couch/pages/). Every screen is an entry on ONE stage stack
// (`makeStage`, fs-input.js), so "what is on screen" and "what does B go back
// to" are answers the structure gives rather than booleans a human has to
// keep in agreement — and every intent goes to the page on top of that stack
// (`PAGES[kind]`), then the shell, then the engine's default.
// One focus model fed by keyboard AND the Gamepad API (fs-input.js, pure+tested),
// with on-screen Xbox/PlayStation glyphs and optional navigation sounds.
// Controller *feel* is verified live on hardware (headless has no pad).
// The map of it all: docs/architecture.md.
import { toggleFullscreen, launchGame, patchGame } from "../api.js";
import { keyToDir, gamepadEvent, padStyle, glyphSet, dasRepeat, makeStage, couchScale }
  from "../fs-input.js";
import { attractSlides } from "../shelf-util.js";
import { cardSize, pref } from "../couch-prefs.js";
import { isAsleep } from "../idle.js";
import { extractAccent } from "../art-color.js";
import { mediaUrl, WIDTHS, focusOf } from "../game-art.js";
import { applyArtAccent, artAccentEnabled, clearArtAccent, motionReduced,
         applyTheme, setArtAccentEnabled } from "../theme.js";
import { lookById } from "../looks.js";
import { visibleGames } from "../controller.js";
import { esc, cssUrl } from "../text.js";
import { playTrailer, setTrailerMuted } from "../trailer.js";
import { focusCover } from "../moving-covers.js";
import { icon } from "../icons.js";
import { jsonList, blip, couchError, artOf, posOf, favBadgeHTML, favChipHTML } from "./parts.js";
import { loadCouchData } from "./data.js";
import { startChrome } from "./chrome.js";
import { SHELLS, shellFor } from "./shells/index.js";
import { install as sheetPage } from "./sheet.js";
import { install as homePage } from "./pages/home.js";
import { install as wallPage } from "./pages/wall.js";
import { install as collectionsPage } from "./pages/collections.js";
import { install as overlayPage } from "./pages/overlay.js";
import { install as gamePage } from "./pages/game.js";
import { install as shotPage } from "./pages/shot.js";
import { install as searchPage } from "./pages/search.js";
import { install as genresPage } from "./pages/genres.js";
import { install as achievementsPage } from "./pages/achievements.js";
import { install as storePage } from "./pages/store.js";
import { install as wishlistPage } from "./pages/wishlist.js";
import { install as wishlistGamePage } from "./pages/wishlist-game.js";
import { install as statsPage } from "./pages/stats.js";
import { install as menuPage } from "./pages/menu.js";
import { install as navPage } from "./pages/nav.js";
import { install as exitPage } from "./pages/exit.js";
import { install as askPage } from "./ask.js";
import { install as settingsPage } from "./pages/settings.js";
import { install as notificationsPage } from "./pages/notifications.js";
import { install as whatsNewPage } from "./pages/whatsnew.js";
import { install as nowPlayingPage } from "./pages/nowplaying.js";
import { install as outcomePage } from "./pages/outcome.js";
import { install as discoverPage } from "./pages/discover.js";
import { install as backlogPage } from "./pages/backlog.js";
import { install as calendarPage } from "./pages/calendar.js";
import { install as storagePage } from "./pages/storage.js";
import { install as wallpaperPage } from "./pages/wallpaper.js";
import { setDialogHost } from "../dialogs.js";

// Every page module, in install order. A module returns the page(s) it owns —
// `{ kind, render, onDir, onSelect, … }`, the frozen interface in
// docs/architecture.md — and puts the openers other pages call
// (openOverlay, openSearch, …) on the shared context.
const PAGE_MODULES = [sheetPage, homePage, wallPage, collectionsPage, overlayPage, gamePage, shotPage,
  searchPage, genresPage, achievementsPage, storePage, wishlistPage, wishlistGamePage, statsPage,
  menuPage, exitPage, askPage, navPage,
  settingsPage, notificationsPage, whatsNewPage, nowPlayingPage, outcomePage,
  discoverPage, backlogPage, calendarPage, storagePage, wallpaperPage];

export async function renderCouch(view, opts = {}) {
  // `opts.preview` (/couch-preview.html): the same couch,
  // drawn for the layout chooser's live preview. NO side effects — no OS
  // fullscreen, no Look, no pad, keys or taps, no trailer, sound, attract, no
  // dialog host, no test door, no localStorage. It only GETs the library.
  const preview = !!opts.preview;
  // hide desktop chrome BEFORE any await so the route's view-transition snapshot
  // is taken with it already gone, then ask for OS fullscreen.
  if (!preview) document.body.classList.add("fs-active");
  // Couch keeps its own look for the length of the session (couch.look). A
  // Look is a named set of `display` keys and nothing new in the cascade, so
  // this writes the same two the desktop dials write — and ONLY the two a TV
  // can see: the theme, and whether pages pick up each game's artwork colour.
  //
  // MEASURED, because "it applied the theme" is not the same as "anything
  // changed" (headless): couch's stage stays dark under every
  // theme, so what a Look actually moves on a TV is
  //   · the black level — OLED paints rgb(0,0,0), midnight/light rgb(19,20,23)
  //   · the accent — art_accent on makes the active tab the GAME's colour
  //     (measured rgb(99,191,64) on a green cover), off keeps orbit's purple
  // Without the second one "Cinema" and "Midnight" would be the same choice
  // here (both are the midnight theme), which is a dead option on a menu. Do
  // not "fix" the dark stage to follow a light theme — a 10-foot UI is built
  // around artwork on black, and that has never been on the to-do list.
  //
  // Applied before the `--fs-ring` snapshot below, which reads --accent — a
  // theme preset can change it. Put back in teardown(), which runs on the Exit
  // flow AND on any hash that leaves couch.
  const couchLook = preview ? null : lookById(pref("look"));
  const deskTheme = document.documentElement.getAttribute("data-theme");
  const deskArtAccent = artAccentEnabled();
  if (couchLook) {
    applyTheme(couchLook.keys.theme);
    setArtAccentEnabled(couchLook.keys.art_accent);
  }
  const { allGames, couchColls, handheld, tags, views, hiddenGames, navPrefs, display } = await loadCouchData();
  // Left while those were loading — the mouse back button, a toast click.
  // Nothing below may start: it used to put the DESKTOP into OS fullscreen and
  // leave the clock, battery and attract intervals running on a detached view
  // The router already took `fs-active` away; the Look applied above
  // is ours to hand back — unless couch has been entered again meanwhile, in
  // which case that render owns the screen now.
  if (!view.isConnected) {
    if (couchLook && !location.hash.startsWith("#/fullscreen")) {
      applyTheme(deskTheme);
      setArtAccentEnabled(deskArtAccent);
    }
    return;
  }
  if (!preview) toggleFullscreen(true).catch(() => {});

  // WHAT IS ON THE STAGE, and what every B goes back to: one stack, not a bag
  // of booleans (`makeStage`, fs-input.js — pure and Node-tested). The base is
  // the active destination's own screen and is replaced at the bottom of this
  // file once the resume/last-tab preference has been read.
  const stack = makeStage({ kind: "home" });
  // Two questions, never one: `at` is "what is on TOP?" — what the pad is
  // driving, which may be a layer (the ☰ list, a lightbox, the exit prompt) —
  // and `stageAt` is "what is PAINTED under the layers?". Anything that draws
  // or loads the stage asks the second. Asking the first is how a ☰ toggle
  // repainted Home from under the menu as "No games yet." with a black
  // backdrop, and how a store that finished loading under the menu
  // stayed on "Loading…" for good.
  const at = (...kinds) => kinds.includes(stack.kind());
  const stageAt = (...kinds) => kinds.includes(stack.stageTop().kind);
  // The three screens that are ABOUT a game keep it on their own entry, so a
  // screen that has been replaced cannot leave its game behind for the next
  // press to find (that is exactly what LT hearting the wrong cover was).
  const detailGame = () => stack.screen("detail")?.game || null;
  const overlayGame = () => stack.screen("overlay")?.game || null;

  // THE context every shell and page works through. Its mutable fields are
  // the few facts more than one page reads; everything else a page keeps in
  // its own closure.
  const c = {
    view, opts, stack, at, stageAt, detailGame, overlayGame, allGames, couchColls, preview,
    hiddenGames,               // the hidden games (the Hidden wall; bulk Hide/Show moves them)
    display,                   // the desktop display settings (merge_duplicates for the Backlog pool)
    nav: { tags, views, navPrefs },   // the desktop sidebar's lists (Rail's panel)
    // `allGames` is the full library (drives tabs / genre picker / collections —
    // stable). `all` is the DISPLAYED list: optionally hides keyboard-only games
    // (Settings → couch OR the live Quick-menu toggle, same couch.hideNoController key).
    all: visibleGames(allGames, pref("hideNoController")),
    pstyle: "xbox", GLY: glyphSet("xbox"),
    trailerMuted: true,
    wallSettle: 0,      // the wall/achievements/store "focus settled" timer
    favBusy: false,     // a heart or a wishlist write is in flight
  };
  const PAGES = {};
  const page = () => PAGES[stack.kind()] || PAGES.home;
  const teardowns = [];
  c.onTeardown = (fn) => teardowns.push(fn);

  // Every button name painted OUTSIDE the action bar goes through these two,
  // tagged with which glyph it is, so a pad-style change repaints all of them
  // at once (`repaintGlyphs`). The header's Search glyph was a literal "Y"
  // that nothing ever re-rendered — a DualSense user was told to press a
  // button the pad hasn't got — and the hero, the wall panel, the
  // overlay buttons and the exit prompt only changed when they happened to be
  // rebuilt.
  c.glyKbd = (name, id) =>
    `<kbd class="fs-gly"${id ? ` id="${id}"` : ""} data-gly="${name}">${c.GLY[name]}</kbd>`;
  c.glyText = (name) => `<span data-gly="${name}">${c.GLY[name]}</span>`;

  // `.touch` — couch drawn for a finger as well as a pad: the hint row
  // becomes a row of buttons that LOOK like buttons, the overlay gains a Back,
  // and the small header/prompt controls get a finger-sized hit area. On from
  // the start on a handheld; on any other PC from its first touch (markTouch).
  // Nothing about it moves the layout, so turning it on mid-session cannot
  // shift a card out from under the finger that turned it on.
  view.innerHTML = `
    <div class="fs2${handheld && handheld.handheld ? " touch" : ""}" tabindex="0">
      <div class="fs-bg" id="fs-bg"></div>
      <div class="fs-bg-shade"></div>
    </div>`;
  const root = view.querySelector(".fs2");
  const bg = view.querySelector("#fs-bg");
  c.root = root;
  // The shell draws the frame — header, stage, hint row, clock — and says
  // where the stage and the hint row are.
  // `let`: setShell() swaps the layout under the stack (below). `stage` is the
  // ONE stage element for the couch's life — pages capture it at install, so a
  // swap adopts it into the new frame rather than replacing it.
  let shell = SHELLS[shellFor(opts.shell || pref("layout"))](c);
  c.shell = shell;
  let frame = shell.mount(c);
  let stage = frame.stageEl;
  let barEl = frame.barEl;
  c.stage = stage;
  c.barEl = barEl;
  root.dataset.shell = shell.id;

  // Verify-2: the focus ring must recolour INSTANTLY on every move. The art-wash
  // (applyArtAccent) rewrites --accent/--accent-soft on `root` per game, but it's
  // debounced ~130ms — so a ring keyed off --accent showed the PREVIOUS game's
  // colour until the wash landed ("the neon hover has a delay"). Snapshot the
  // user's stable theme accent into --fs-ring, which the wash never touches.
  const userAccent = (getComputedStyle(document.documentElement)
    .getPropertyValue("--accent") || "").trim() || "#8c6bdf";
  root.style.setProperty("--fs-ring", userAccent);

  // Grow with the screen (couchScale, fs-input.js): CSS `zoom` on <html>, so the
  // 1080p layout is laid out in 1920×1080 zoomed px and painted k× as big.
  // `vh`/`vw` are NOT zoomed in Chromium, so the handful of couch/dialog rules
  // that use them read `--zvh`/`--zvw` (px of the zoomed viewport, set here).
  // The ResizeObserver on `.fs2` below re-fits tabs and Home when it changes.
  const deskRoot = document.documentElement;
  function applyCouchScale() {
    const k = couchScale(window.innerWidth, window.innerHeight, window.devicePixelRatio || 1);
    if (k === 1) {
      for (const p of ["zoom", "--zvh", "--zvw"]) deskRoot.style.removeProperty(p);
      return;
    }
    deskRoot.style.setProperty("zoom", String(k));
    deskRoot.style.setProperty("--zvh", `${window.innerHeight / k / 100}px`);
    deskRoot.style.setProperty("--zvw", `${window.innerWidth / k / 100}px`);
  }
  applyCouchScale();
  window.addEventListener("resize", applyCouchScale);

  // Card size (☰ → Card size, idea-couch-card-size): hand CSS a PIXEL value,
  // never a ratio — every couch track is an explicit length.
  // Set before the first shelf paints so nothing is drawn at one size and
  // resized under the user. A wall's column count measures live layout, so wall
  // navigation follows the new width with no arithmetic of its own.
  function applyCardSize() {
    const s = cardSize(pref("cardSize"));
    root.style.setProperty("--fs-cw", `${s.w}px`);
    root.style.setProperty("--fs-ch", `${s.h}px`);
    root.style.setProperty("--fs-cww", `${s.ww}px`);
    root.style.setProperty("--fs-cwh", `${s.wh}px`);
  }
  applyCardSize();

  let chrome = startChrome({ ...frame, preview });

  // ---- attract mode: idle → a slow slideshow of the library's hero
  // art; ANY input returns exactly where you were. Tuned pace (5–8 s
  // band → 6.5 s). How long "idle" is, and which games it shows, are the
  // settings `display.couch.attractIdleMins` (default 4, 0 = off) and
  // `attractPool` — ☰ menu and Settings → Automation → Couch mode, both
  // through couch-prefs.js.
  let trailerTimer = 0, trailerGen = 0;
  const ATTRACT_SLIDE_MS = 6500;
  const attractIdleMs = () => {
    const mins = Number(pref("attractIdleMins"));
    return Number.isFinite(mins) && mins > 0 ? mins * 60000 : 0;
  };
  let lastInput = performance.now();
  let attractEl = null;
  let attractCycle = 0;
  let attractIdx = 0;
  const attractTimer = preview ? 0 : setInterval(() => {
    const idle = attractIdleMs();
    // asleep (idle.js) is nobody watching: a screensaver never starts for them
    if (!idle || attractEl || document.hidden || isAsleep()) return;
    // watching ≠ idle — and an overlay is being watched with the ☰ menu or a
    // lightbox over it too, so this asks the whole stack, not its top (the
    // screensaver used to start over an unmuted overlay trailer)
    if (stack.screen("overlay") || stageAt("detail")) return;
    if (motionReduced()) return;                          // a slideshow IS motion
    if (performance.now() - lastInput >= idle) startAttract();
  }, 5000);
  function startAttract() {
    const slides = attractSlides(allGames, new Date().toDateString(),
                                 40, pref("attractPool"));
    if (slides.length < 2) return;
    // The Home hero's trailer is a looping YouTube embed: under an opaque
    // screensaver it went on decoding video for nobody, for as long as the user was
    // away. Take it down; dismissAttract() puts it back.
    clearTimeout(trailerTimer);
    stage.querySelectorAll(".fs-trailer").forEach((f) => f.remove());
    focusCover(null);                       // ...and the moving cover with it
    attractEl = document.createElement("div");
    attractEl.className = "fs-attract";
    attractEl.innerHTML =
      '<div class="fs-att-hint">press any button to return</div>';
    root.append(attractEl);
    attractIdx = 0;
    const show = () => {
      const s = slides[attractIdx % slides.length];
      attractIdx += 1;
      const slide = document.createElement("div");
      slide.className = "fs-att-slide";
      slide.style.backgroundImage = `url('${cssUrl(mediaUrl(s.art, WIDTHS.hero))}')`;
      slide.style.backgroundPosition = focusOf(s, s.art);
      slide.innerHTML = s.logo
        ? `<img class="fs-att-logo" src="${esc(mediaUrl(s.logo, WIDTHS.logo))}" alt="">`
        : `<div class="fs-att-title">${esc(s.title)}</div>`;
      attractEl.append(slide);
      requestAnimationFrame(() => slide.classList.add("in"));
      // keep at most the outgoing + incoming slide in the DOM
      [...attractEl.querySelectorAll(".fs-att-slide")].slice(0, -2)
        .forEach((el) => el.remove());
    };
    show();
    // the slideshow holds its slide while asleep and moves on once awake
    attractCycle = setInterval(() => { if (!isAsleep()) show(); }, ATTRACT_SLIDE_MS);
  }
  function dismissAttract() {
    if (!attractEl) return false;
    clearInterval(attractCycle);
    attractEl.remove();
    attractEl = null;
    if (view.isConnected && stageAt("home")) c.setHeroMedia(stageGame());   // its trailer, back
    if (view.isConnected) syncMovingCover();
    return true;
  }
  // record activity; returns true when the input only woke the screensaver
  // (so the caller swallows it instead of acting on the UI underneath)
  function bumpInput() {
    lastInput = performance.now();
    return dismissAttract();
  }
  if (!preview) {
    root.addEventListener("pointermove", () => { bumpInput(); }, { passive: true });
    root.addEventListener("pointerdown", (e) => {
      // a finger (or a pen) on the screen: couch is being used by touch now
      if (e.pointerType === "touch" || e.pointerType === "pen") root.classList.add("touch");
      bumpInput();
    }, { passive: true });
  }

  // Live keyboard-only re-filter (the Quick-menu toggle). Recompute the displayed
  // list from the full library and re-render the current browse view so the change
  // is instant — no exit/re-enter. (renderHome/renderWall clamp the focus index.)
  function applyKbdFilter() {
    c.all = visibleGames(allGames, pref("hideNoController"));
    renderStage();
  }

  // ---- background wash from the focused game ----
  // Swapping the full-screen blurred backdrop (+ extracting an accent) is the
  // expensive part of couch nav; debounce it so flying through a shelf coalesces
  // into ONE repaint when focus settles instead of one per card (kills the lag).
  let washTimer = 0, bgId = null;
  function washBg(g, immediate = false) {
    washArt(g ? artOf(g) : null, g ? g.id : null, immediate, g ? posOf(g) : "");
  }
  // The store screen washes off a REMOTE capsule (a Steam CDN url),
  // which has no game id and taints the accent canvas — extractAccent already
  // returns null for that, so the backdrop still changes and the accent simply
  // doesn't follow. Same debounce, same race guard, one implementation.
  function washImage(url, immediate = false) { washArt(url, url, immediate); }
  function washArt(art, key, immediate = false, pos = "") {
    bgId = key ?? null;              // track the latest target right away (race guard)
    clearTimeout(washTimer);
    const run = () => {
      bg.style.backgroundImage = art ? `url('${cssUrl(art)}')` : "none";
      bg.style.backgroundPosition = pos;
      if (art) extractAccent(art).then((rgb) => {
        if (rgb && view.isConnected && bgId === (key ?? null)) applyArtAccent(rgb, root);
      });
    };
    if (immediate) run();
    else washTimer = setTimeout(run, 130);
  }

  // The game the STAGE is showing — what the hero, the wall's panel, the
  // backdrop and the stage's own trailer describe. It asks the page that is
  // PAINTED (`stageTop`), never the top of the stack: with the ☰ menu open over
  // Home the top is a list, and a repaint from under it (☰ → Hide keyboard-only
  // games) asked "which game?", got null, and painted "No games yet." over a
  // black backdrop that stayed after B. Home's answer clamps a "Show
  // all" card to the last real game and makes a stand-in for a collection
  // card, so the hero and backdrop always have art to show.
  function stageGame() {
    return PAGES[stack.stageTop().kind]?.stageGame?.(c) ?? null;
  }
  // The game a PRESS acts on — LT hearts it, X opens its page, A opens its
  // overlay. Only ever a real game the focus ring is on:
  //  · a layer on top (the ☰ list, a lightbox, the exit prompt) owns the pad,
  //    so only an overlay's game survives under it — the one it describes;
  //  · a "Show all" card is not a game — the clamp made LT heart, and X
  //    open, the row's last hidden game (home's `focusedGame`);
  //  · a collection card is not a game — X opened a game page for the
  //    stand-in, with a live Play button for id "coll".
  function focusedGame() {
    if (stack.top().layer) return overlayGame();
    const p = PAGES[stack.stageTop().kind];
    const g = p?.focusedGame ? p.focusedGame(c) : stageGame();
    return g && !g._coll ? g : null;
  }

  // ---- the stage stack, driven ---------------------------------------------
  // "What am I going back to?" and "what is under this layer?" used to be three
  // hand-maintained answers (browseMode / stageMode / returnToBrowse) reading
  // flags that every screen had to remember to clear. They are one structure
  // now, and the functions below are the only things that move it.

  // A screen that REPLACES the stage has to take the layers floating over it
  // down as well — an overlay, the ☰ menu and a lightbox all paint above the
  // stage, so leaving one behind means rendering a new screen underneath a
  // visible old one. Three call sites used to do this by hand and each forgot a
  // different one (☰ → Achievements from an open overlay rendered the wall
  // beneath it; a tab click left the menu on screen).
  function hideLayers() {
    shell.hideLayers?.(c);          // a shell's own layer (Bands' map) goes too
    const ov = view.querySelector("#fs-overlay");
    if (ov) { ov.hidden = true; ov.querySelector(".fs-trailer")?.remove(); }
    const list = view.querySelector("#fs-list");
    if (list) list.hidden = true;
    const nav = view.querySelector("#fs-nav-ov");
    if (nav) nav.hidden = true;
    const lb = view.querySelector("#fs-shotbox");
    if (lb) lb.hidden = true;
    c.removeExitPrompt();
    clearTimeout(trailerTimer);
  }
  function openScreen(entry) { hideLayers(); stack.open(entry); }
  // A page opened over the browse view and PAINTED (openScreen alone only pushes):
  // its `enter` is a fresh visit, as enterTab does for a destination.
  function openPage(entry) {
    openScreen(entry);
    const p = PAGES[entry.kind];
    (p?.enter || p?.render)?.(c, stack.stageTop());
    renderActbar();
  }
  function tabScreen(entry) { hideLayers(); stack.tab(entry); }
  // Paint the screen the stage is showing (looking past any transient layer).
  // Every repaint comes here, so it can never disagree with what is actually
  // on the stack. A kind with no page paints Home, as it always did.
  function renderStage() {
    const s = stack.stageTop();
    (PAGES[s.kind] || PAGES.home).render(c, s);
  }
  // Take the screen on top down and paint whatever it was covering. A transient
  // layer never replaced the stage, so closing one leaves the paint alone — a
  // re-render there would restart the hero trailer and lose the row's scroll.
  function popStage() {
    const gone = stack.top();
    stack.pop();
    if (!gone.layer) renderStage();
  }
  // A destination's own screen replaces the whole stack (a tab press, a nav
  // jump): the sub-wall, the achievements screen, a game page, an open overlay
  // — all gone, in one line, instead of the six hand-written "clear this
  // too"s that used to drift apart. The page starts fresh (`enter`).
  function enterTab(kind) {
    tabScreen({ kind });
    c.forgetAchList();
    const p = PAGES[kind] || PAGES.home;
    (p.enter || p.render)(c, stack.top());
    renderActbar();
    blip("move");
  }

  // ---- trailers (the hero's, the overlay's and the game page's) ------------
  function mountTrailer(box, g, beforeEl, muteHint = false) {
    if (preview) return;                      // no trailers in the chooser's preview
    clearTimeout(trailerTimer);
    box?.querySelector(".fs-trailer")?.remove();
    box?.querySelector(".fs-mute-hint")?.remove();
    c.trailerMuted = true;
    const videos = jsonList(g.videos);
    // Reduced motion: skip the autoplaying trailer (the still key-art shows
    // instead) — a video is motion the CSS reduce-motion switch can't stop.
    if (!box || !navigator.onLine || motionReduced()) return;
    const gid = g.id;
    // the game this BOX shows: the overlay's own, or the stage's
    const owner = () => (box.id === "fs-overlay" ? overlayGame() : stageGame());
    const gen = ++trailerGen;               // a newer mount makes this one stale
    trailerTimer = setTimeout(() => {
      const wanted = () => gen === trailerGen && view.isConnected && box.isConnected
        && owner()?.id === gid && !attractEl;   // nobody watches under the screensaver
      if (!wanted()) return;
      // Steam's own trailer first, YouTube as fallback, invisible until it
      // really plays (trailer.js) — YouTube's "not a bot" wall never shows.
      playTrailer(box, { owner: `games/${gid}`, youtube: videos[0] ?? null,
        className: "fs-trailer", before: beforeEl, stillWanted: wanted }).then((f) => {
        // A visible "Y · Unmute" affordance on the trailer (overlay/detail —
        // the views where Y toggles audio), so it's discoverable, not hidden in
        // the action bar. Only once there is a trailer to unmute.
        if (!f || !muteHint) return;
        const hint = document.createElement("div");
        hint.className = "fs-mute-hint";
        hint.innerHTML = muteHintInner();
        hint.addEventListener("click", toggleTrailerMute);
        box.appendChild(hint);
        setTimeout(() => { if (hint.isConnected) hint.classList.add("on"); }, 60);
      });
    }, 1100);
  }
  function muteHintInner() {
    return `${icon(c.trailerMuted ? "mute" : "volume", { size: 15 })}
      ${c.glyKbd("y")} ${c.trailerMuted ? "Unmute" : "Mute"}`;
  }
  // the trailer the current view is showing (overlay's and detail's are separate
  // DOM nodes — don't toggle the hidden overlay trailer while on the detail page).
  function currentTrailer() {
    if (at("overlay")) return view.querySelector("#fs-overlay .fs-trailer");
    if (at("detail")) return view.querySelector(".fs-dp-hero .fs-trailer");
    return view.querySelector(".fs-trailer");
  }
  // Toggle the focused trailer's audio (Y) — a Steam <video> or a YouTube
  // iframe, trailer.js knows which. A user gesture, so unmute is allowed.
  function toggleTrailerMute() {
    const f = currentTrailer();
    if (!f) return;
    c.trailerMuted = !c.trailerMuted;
    setTrailerMuted(f, c.trailerMuted);
    const hint = f.parentElement?.querySelector(".fs-mute-hint");
    if (hint) hint.innerHTML = muteHintInner();
    renderActbar();
  }

  async function playFocused() {
    const g = detailGame() || overlayGame() || focusedGame();
    if (!g || !g.installed) return;
    try { await launchGame(g.id, { via: "couch" }); } catch (err) { couchError("Couldn't start the game", err); }
  }

  // ---------- B: favourite with the pad (LT / L2, or `f` on a keyboard) ------
  // ONE heart, ONE list. This writes the same `favorite` field through the same
  // PATCH the desktop poster's heart uses, so the Favorites tab, the library
  // wall and the sidebar count all agree without a second code path.
  //
  // The objects in `allGames`, `all`, Home's shelves, the wall's list and the
  // achievements wall are the SAME objects — those lists are filtered views,
  // not copies — so flipping the field once is enough for every screen.
  async function toggleFavorite() {
    const p = page();
    if (p.onList) { p.onList(c); return; }       // same button, this screen's list
    const g = focusedGame();
    if (!g || g._coll || c.favBusy) return;
    c.favBusy = true;
    const next = !g.favorite;
    g.favorite = next;                  // optimistic: the TV has to feel instant
    paintFavorite(g);
    blip(next ? "select" : "back");
    try {
      await patchGame(g.id, { favorite: next });
    } catch (err) {
      g.favorite = !next;               // put it back, and say why once
      paintFavorite(g);
      couchError("Couldn't save that favorite", err);
    } finally { c.favBusy = false; }
  }
  // Repaint in place rather than re-rendering: a re-render would restart the
  // hero trailer and throw away the row's scroll position mid-browse.
  function paintFavorite(g) {
    for (const el of view.querySelectorAll(`.fs-card[data-id="${g.id}"]`)) {
      el.querySelector(".fs-fav-badge")?.remove();
      if (g.favorite) el.insertAdjacentHTML("beforeend", favBadgeHTML(g));
    }
    // Every surface that describes the focused game carries a controller pill;
    // the chip sits directly after it, so one rule covers hero, wall panel,
    // overlay bar and the in-couch detail page.
    for (const box of view.querySelectorAll(
      ".fs-hero-meta, .fs-ov-bar-meta, .fs-detail, .fs-dp-head")) {
      box.querySelector(".fs-fav-chip")?.remove();
      if (g.favorite) box.querySelector(".fs-ctrlpill")
        ?.insertAdjacentHTML("afterend", favChipHTML());
    }
    renderActbar();
  }

  // ---------- action bar (glyph hints) ----------
  // Every hint names a button, so every hint IS one: a tap — or a click —
  // on "B Back" does exactly what B does, through the same handlers the pad
  // and the keyboard call. That is couch's touch Back on every screen whose
  // action bar is visible, and the only way a finger reaches LT's heart, X's
  // details or Start's menu. Drawn as plain hints until `.touch` styles them
  // as buttons, so the TV's approved row does not change by a pixel.
  const BAR_ACTS = {
    select: () => onSelect(), back: () => onBack(), x: () => onAux("x"),
    y: () => onAux("y"), fav: () => toggleFavorite(), menu: () => c.openMenu(),
    tabs: () => bumper(1), sym: () => page().onSymbols?.(c),
    up: () => onDir("up"), view: () => onView(),
    more: () => { if (at("detail")) c.openGameMore?.(); },
  };
  // Bound ONCE, on `.fs2` (which lives as long as couch does), and asked
  // whether the tap landed on the CURRENT action bar — a layout swap replaces
  // the bar, and a listener per bar would stack (test_swapping_shells…).
  root.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-act]");
    if (!b || !barEl.contains(b) || bumpInput()) return;
    BAR_ACTS[b.dataset.act]?.();
    root.focus();   // keys stay on the shell, as after every couch click
  });
  // `hint(act, glyph, label)` is a hint that does BAR_ACTS[act] when tapped; a
  // hint with no act (↕↔ Navigate) is only a hint.
  function hint(act, m, label) {
    const g = act
      ? `<button type="button" class="fs-act" data-act="${act}"><kbd class="fs-gly">${m}</kbd>`
      : `<span class="fs-act"><kbd class="fs-gly">${m}</kbd>`;
    return `${g} ${label}${act ? "</button>" : "</span>"}`;
  }
  // Home's and the wall's row (the browse screens). Only name what a press
  // will do HERE: on a "Show all" or a collection card there is no game for X
  // to open or LT to heart. And B goes back to what a sub-wall
  // covers, Home from a tab, out from Home. With the shell's own focus up
  // (Guide's More stop) the row is the shell's.
  function browseHints(open) {
    if (shell.zoneFocused?.()) return shell.zoneHints(hint, c.GLY);
    const GLY = c.GLY, h = hint;
    const game = focusedGame();
    const back = at("home") ? "Exit" : stack.kinds().length > 1 ? "Back" : "Home";
    return h("select", GLY.select, open)
      + (game ? h("x", GLY.x, "Details") + h("fav", GLY.fav, favLabel()) : "")
      + h("back", GLY.back, back)
      + h("tabs", GLY.tabs, "Tabs") + h("y", GLY.y, "Search") + h("menu", "☰", "Menu");
  }
  function renderActbar() {
    const html = page().hints(c, stack.top(), hint, c.GLY);
    // A shell that owns View says what it does (Bands: the map); Guide has none.
    const viewHint = shell.viewHint ? hint("view", icon("map", { size: 14 }), shell.viewHint) : "";
    barEl.innerHTML = html + viewHint + `<span class="fs-act fs-padname">${c.pstyle === "ps" ? "PlayStation" : "Xbox"} pad</span>`;
    // the drawers stop above the bar (couch.css `bottom: var(--fs-bar-h)`)
    root.style.setProperty("--fs-bar-h", barEl.offsetHeight + "px");
    // Every focus move and every screen change ends here, so this is where
    // the focused cover is told it may move.
    syncMovingCover();
    // The shell paints what the stack says (Rail's panel, its header tabs) on
    // every change, so a layer that was dropped under it can never linger.
    shell.paint?.(c);
  }
  // Settings → "Moving covers" (off by default): the focused portrait card
  // plays its animated cover. A layer on top (the menu, an overlay, the exit
  // prompt) or the slideshow covers the stage, so nothing under it plays; a
  // wide card is a banner, and banners stay still.
  function syncMovingCover() {
    focusCover(attractEl || stack.top().layer ? null
      : view.querySelector(".fs-card.focus[data-id]:not(.wide)"));
  }
  // A pad-style change repaints every button name on screen at once: the
  // action bar is rebuilt, and everything outside it was tagged by glyKbd /
  // glyText with WHICH glyph it shows.
  function repaintGlyphs() {
    for (const el of view.querySelectorAll("[data-gly]"))
      el.textContent = c.GLY[el.dataset.gly] ?? el.textContent;
    renderActbar();
  }
  // The hint row says what the button will DO next, not what the thing is —
  // "Favorite" on a game the user hasn't hearted, "Unfavorite" on one they have.
  function favLabel() {
    const g = focusedGame();
    return g && g.favorite ? "Unfavorite" : "Favorite";
  }

  // ---------- teardown ----------
  function teardown() {
    setDialogHost(null);
    window.removeEventListener("hashchange", onHashLeave);
    window.removeEventListener("resize", applyCouchScale);
    for (const p of ["zoom", "--zvh", "--zvw"]) deskRoot.style.removeProperty(p);
    cancelAnimationFrame(gpRaf);
    chrome.stop();
    clearInterval(attractTimer);
    dismissAttract();
    clearTimeout(trailerTimer);
    clearTimeout(washTimer);
    for (const fn of teardowns) fn();
    clearTimeout(c.wallSettle);
    c.removeExitPrompt();
    fitWatch.disconnect();
    shell.unmount(c);
    clearArtAccent(root);
    if (window.__couch === door) delete window.__couch;
    // Hand the desktop its own look back. Idempotent, which matters: teardown
    // runs from the Exit flow and again from onHashLeave.
    if (couchLook) {
      applyTheme(deskTheme);
      setArtAccentEnabled(deskArtAccent);
    }
    document.body.classList.remove("fs-active");
    toggleFullscreen(false).catch(() => {});
  }
  // Couch can be left WITHOUT the Exit flow — the mouse back button, a toast
  // click, anything that changes the hash. The router swaps the view, but the
  // clock/battery/attract intervals lived on: run teardown on any hash that
  // leaves couch (idempotent — the Exit path removes this listener first).
  function onHashLeave() {
    if (!location.hash.startsWith("#/fullscreen")) teardown();
  }
  if (!preview) window.addEventListener("hashchange", onHashLeave);
  // The question host (dialogs.js): while couch is up, dialogs are asked here.
  if (!preview) setDialogHost((req) => c.ask(req));
  // Couch first renders at the desktop window's size and THEN goes fullscreen,
  // and a TV can change what it reports; the shell's nav and the page on stage
  // are measured, so they are measured again whenever the shell's size changes.
  // An observer on `.fs2` itself, not a window listener (one per visit would
  // stack), and teardown() disconnects it.
  const fitWatch = new ResizeObserver(() => {
    if (!view.isConnected) return;
    shell.fit?.(c);
    PAGES[stack.stageTop().kind]?.fit?.(c);
  });
  fitWatch.observe(root);
  // `to`: where the desktop lands (the Settings hand-offs name a tab, §5 of the plan)
  function exit(to = "#/") {
    teardown();
    location.hash = to;
    // Tell app.js we left couch so it re-arms the controller offer (with a
    // cooldown) — the pad shouldn't feel "dead" on the desktop after exiting.
    window.dispatchEvent(new Event("couch-exited"));
  }

  // ---------- layouts: swap the shell under the stack ----
  // The new shell draws the SAME stack: its base screen stays on the same
  // destination (`start` with `dest`), the layers and the focused game survive.
  // A layout that has not shipped draws Guide (shellFor). The old shell is
  // unmounted FIRST, its frame removed, and the stage element adopted by the
  // new frame — pages captured it at install and must never paint a detached one.
  const requested = [];
  function setShell(layout) {
    requested.push(layout);
    const id = shellFor(layout);
    if (id === shell.id) return id;
    const dest = shell.dest(c)?.id ?? null;
    shell.unmount(c);
    stage.remove();
    for (const el of root.querySelectorAll(":scope > [data-frame]")) el.remove();
    shell = SHELLS[id](c);
    c.shell = shell;
    root.dataset.shell = id;
    frame = shell.mount(c);
    frame.stageEl.replaceWith(stage);
    barEl = frame.barEl;
    c.barEl = barEl;
    chrome.stop();
    chrome = startChrome({ ...frame, preview });
    shell.start(c, { resume: true, dest });
    renderStage();
    renderActbar();
    shell.fit?.(c);
    return id;
  }

  // ---------- input dispatch: page on top → shell → engine default ----------
  function onDir(dir, repeat = false) {
    // A shell that holds its own focus (Bands' page row) takes the direction
    // first; the page underneath does not move while it has it.
    if (shell.zoneDir?.(dir, c)) return;
    shell.leaveZone(c);          // a direction drops the shell's focus, then moves content
    const p = page();
    const r = p.onDir?.(c, dir);
    if (r === "edge") shell.edge(dir, c);
    if (!p.quietDir && !repeat) blip("move");   // don't stutter the blip while auto-repeating
  }
  function onSelect() {
    const p = page();
    if (p.modal) { p.onSelect(c); return; }     // the exit prompt, the lightbox
    if (shell.zoneFocused?.()) { shell.zoneSelect(c); return; }
    blip("select");
    p.onSelect(c);
  }
  // B pops the stack. Every page's answer is "take this screen down"; the stack
  // decides what is underneath, which is why none of them names a destination.
  // A page with no answer of its own is a browse screen: a sub-wall ("Show
  // all", a collection, a search's "Done") goes back to whatever it was opened
  // over, focus and all (it used to reset Home to row 0); a
  // destination's own wall or store goes Home.
  function onBack() {
    const p = page();
    if (p.modal) { p.onBack(c); return; }
    if (shell.zoneFocused?.()) { shell.zoneBack(c); return; }
    blip("back");
    if (p.onBack?.(c)) return;
    if (stack.kinds().length > 1) { popStage(); renderActbar(); }
    else c.go("home");
  }
  // X = details, Y = search (a page says what they mean on it: search types
  // with them, the overlay and the game page mute their trailer).
  function auxX() {
    const g = focusedGame();          // only ever a real game
    if (g && !at("detail")) c.openCouchDetail(g);
  }
  function onAux(which) {
    // A shell may bind X on a game page to something of its own (Bands: its
    // Manage tab, §14.4); the other shells keep the page's own answer.
    if (which === "x" && at("detail") && shell.xOnDetail) { shell.xOnDetail(c); return; }
    const p = page();
    if (p.onAux) p.onAux(c, which);
    else if (which === "x") auxX();
  }
  // LB/RB: the shell's ring, or a page's own tabs where the shell says so.
  function bumper(delta) {
    const who = shell.bumpers(stack.top());
    if (who === "shell") { shell.tab(delta, c); return; }
    if (who !== "page") return;
    const p = page(), entry = stack.top();
    const tabs = p.tabs?.(c, entry) || [];
    if (!tabs.length) return;
    const i = Math.max(0, tabs.findIndex((t) => t.id === entry.tab));
    entry.tab = tabs[(i + delta + tabs.length) % tabs.length].id;
    renderStage(); renderActbar(); blip("move");
  }
  // View (pad button 8, `v`, the `view` hint): the layout's way around.
  function onView() { shell.view(c); }

  Object.assign(c, {
    stage, barEl, stageGame, focusedGame, hideLayers, openScreen, tabScreen, renderStage, setShell,
    hasPage: (kind) => !!PAGES[kind],
    popStage, enterTab, washBg, washImage, mountTrailer, toggleTrailerMute, playFocused,
    applyCardSize, applyKbdFilter, renderActbar, browseHints, favLabel, auxX, exit, openPage,
    exitTo: (hash) => exit(hash),
    onBack, onSelect, stopTrailer: () => clearTimeout(trailerTimer),
    dest: () => shell.dest(c),
    go: (destId) => shell.go(destId, c),
    leaveZone: () => shell.leaveZone(c),
    browseableGenres: () => shell.moreGenres?.(c) ?? [],
    // The STAGE's page tabs (what LB/RB cycle, when the page on top is the stage
    // itself), for a shell that shows them in its header, and a press on one.
    pageTabs: () => {
      const e = stack.stageTop();
      return (PAGES[e.kind] || {}).tabs?.(c, e) || [];
    },
    pickTab(id) {
      const entry = stack.stageTop();
      if (entry.tab === id) return;
      entry.tab = id;
      renderStage(); renderActbar(); blip("move");
    },
  });
  for (const install of PAGE_MODULES)
    for (const p of install(c)) PAGES[p.kind] = p;
  // A shell's own screens (Bands' map is a layer kind only its shell knows).
  for (const p of shell.pages?.(c) ?? []) PAGES[p.kind] = p;

  if (!preview) bindKeys();
  function bindKeys() {
  root.addEventListener("keydown", (e) => {
    if (bumpInput()) { e.preventDefault(); return; }   // woke the screensaver
    const dir = keyToDir(e.key);
    if (dir) { e.preventDefault(); onDir(dir); return; }
    if (e.key === "Enter") { e.preventDefault(); if (!c.startHold("key", e.repeat)) onSelect(); }
    else if (e.key === "Escape") { e.preventDefault(); onBack(); }
    else if (e.key === "Tab") { e.preventDefault(); bumper(e.shiftKey ? -1 : 1); }
    // A real keyboard types into a page that takes text (search) — the letters
    // below are only shortcuts everywhere else.
    else if (page().typeKey?.(e)) e.preventDefault();
    else if (e.key === "x" || e.key === "X") onAux("x");
    else if (e.key === "y" || e.key === "Y") onAux("y");
    // `f` is LT's keyboard twin, so couch mode stays fully usable without a pad
    // (and so the emulated-pad probe has a second way in).
    else if (e.key === "f" || e.key === "F") toggleFavorite();
    // `m` is Start's twin, named for what it opens like `f` is: without it the
    // Quick menu — Achievements, genres, Back to desktop — needed a pad or a
    // mouse. In search the letter types instead (handled above).
    else if (e.key === "m" || e.key === "M") c.openMenu();
    // `v` is View's twin — in search it types, like `f`/`m`.
    else if (e.key === "v" || e.key === "V") onView();
  });
  root.addEventListener("keyup", (e) => { if (e.key === "Enter") c.releaseHold("key"); });
  root.addEventListener("pointerup", () => c.releaseHold("pointer"));
  root.addEventListener("pointercancel", () => c.releaseHold("pointer"));
  }

  let gpPrev = {}, gpRaf = 0;
  let dasClock = { dir: null, next: 0 };   // held-direction auto-repeat clock
  function pollGamepad() {
    if (!view.isConnected) return;
    c.tickHold(!!gpPrev?.a);             // a power line's ring, pad or not
    const list = [...(navigator.getGamepads ? navigator.getGamepads() : [])];
    c.countPads(list);                   // every pad COUNTS (the sofa row)…
    const pad = list.find((p) => p);     // …the first one still DRIVES
    if (pad) {
      const want = padStyle(pad.id);
      if (want !== c.pstyle) { c.pstyle = want; c.GLY = glyphSet(c.pstyle); repaintGlyphs(); }
      const ev = gamepadEvent(pad, gpPrev);
      gpPrev = ev.state;
      // ANY new press or stick push wakes/keeps the screen — View, Guide and a
      // stick click included (`ev.wake`); a press that only dismissed the
      // attract slideshow is swallowed (never acts on the UI beneath)
      if (ev.wake && bumpInput()) {
        gpRaf = requestAnimationFrame(pollGamepad); return;
      }
      // The exit-confirm dialog is driven through this SAME poll (onBack/onSelect
      // below): A confirms, B cancels — and because there's one gpPrev, the B that
      // cancels can't also re-open it. Movement/aux are gated while it's open.
      if (at("exit")) {
        if (ev.action === "select") onSelect();
        else if (ev.action === "back") onBack();
        gpRaf = requestAnimationFrame(pollGamepad); return;
      }
      // Movement: first move on the press edge, then auto-repeat while a direction
      // is HELD (the Gamepad API has no OS key-repeat — without this, holding the
      // stick moves one cell and a long shelf feels "slow af" to cross).
      const now = performance.now();
      if (ev.dir) { onDir(ev.dir); dasClock = { dir: ev.dir, next: now + 300 }; }
      else {
        const held = ev.state.up ? "up" : ev.state.down ? "down"
          : ev.state.left ? "left" : ev.state.right ? "right" : null;
        const r = dasRepeat(held, dasClock, now);
        dasClock = r.clock;
        if (r.move) onDir(held, true);
      }
      if (ev.action === "select") { if (!c.startHold("pad")) onSelect(); }
      else if (ev.action === "back") onBack();
      if (ev.tab) bumper(ev.tab === "next" ? 1 : -1);
      // X=details, Y=search, Start=quick menu — all edge-triggered in gamepadEvent
      // (the old per-frame check re-fired every frame the button was held → the
      // Start button rapidly flickered the menu open/closed).
      if (ev.x) onAux("x");
      if (ev.y) onAux("y");
      if (ev.lt) toggleFavorite();                      // B: LT/L2 → the list button
      if (ev.rt) page().onSymbols?.(c);                 // C11: RT → symbols page (search)
      if (ev.start) c.openMenu();
      if (ev.view) onView();                            // View(8): the layout's way around
    }
    gpRaf = requestAnimationFrame(pollGamepad);
  }
  if (!preview) gpRaf = requestAnimationFrame(pollGamepad);

  // The test door: what is on the stack, a jump to any
  // destination, which shell is drawn, and every destination it can reach.
  // tests/couch_shell_net.py walks it; nothing in the app calls it.
  const EXTRA_DESTS = { achievements: () => c.openAchievements(), genres: () => c.openGenrePicker(),
    search: () => c.openSearch(), menu: () => c.openMenu(),
    overlay: () => c.openOverlay(), game: () => c.openCouchDetail(focusedGame()),
    settings: () => c.openSettings(), notifications: () => c.openPage({ kind: "notifications" }),
    whatsnew: () => c.openPage({ kind: "whatsnew" }) };
  // reached by the net and by search, never a map entry (the map lists dests())
  const PLACE_ONLY = { nowplaying: () => c.openPage({ kind: "nowplaying" }) };
  const door = {
    kinds: () => stack.kinds(),
    tab: () => stack.top().tab ?? null,
    shell: () => shell.id,
    setShell,
    requested: () => requested.slice(),
    focusedId: () => focusedGame()?.id ?? null,
    pages: () => Object.keys(PAGES),
    dests: () => [...new Set([...shell.dests(c), ...Object.keys(EXTRA_DESTS)])],
    // every place the shell's way around can take the user (Guide's Everything drawer
    // lists more than its tab ring): the coverage net walks these
    places: () => [...new Set([...(shell.navPlaces ? shell.navPlaces({}).map((d) => d.id) : []),
      ...shell.dests(c), ...Object.keys(EXTRA_DESTS), ...Object.keys(PLACE_ONLY)])],
    gameActions: () => c.gameActionIds?.() ?? [],
    go(destId) {
      if (EXTRA_DESTS[destId]) EXTRA_DESTS[destId]();
      else if (PLACE_ONLY[destId]) PLACE_ONLY[destId]();
      else c.go(destId);
      return stack.kinds();
    },
  };
  if (!preview) window.__couch = door;

  // D: where couch mode opens. "resume" (the default) lands on Home with the
  // game last played already focused — its art in the hero, one press from
  // playing. "lasttab" is the old console-style behaviour: the tab you left,
  // top-left card (incl. an overflow genre).
  const resumeTarget = !preview && pref("openOn") === "resume" ? c.lastPlayedGame() : null;
  stack.tab({ kind: shell.start(c, { resume: preview || !!resumeTarget }) });
  renderStage();
  if (at("store")) c.loadStore();
  if (resumeTarget) c.focusHomeGame(resumeTarget);
  renderActbar();
  if (preview) {
    // the chooser's preview is driven by its dialog, not by a pad
    window.couchPreview = { setShell, shell: () => shell.id };
  } else root.focus();
}
