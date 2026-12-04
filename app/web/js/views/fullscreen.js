// Couch Mode 2.0 — a console "10-foot" UI over the same Flask API. Centered nav
// with genre tabs; a HERO spotlight + horizontal SHELVES (Home); a cover WALL +
// live DETAIL panel (Library / Controller-ready / Favorites / Backlog / genres);
// an immersive game OVERLAY; an on-screen-keyboard SEARCH; a QUICK MENU. Every
// one of those is an entry on ONE stage stack (`makeStage`, fs-input.js), so
// "what is on screen" and "what does B go back to" are answers the structure
// gives rather than booleans a human has to keep in agreement.
// One focus model fed by keyboard AND the Gamepad API (fs-input.js, pure+tested),
// with on-screen Xbox/PlayStation glyphs and optional navigation sounds.
// Controller *feel* has to be verified live (headless has no pad).
import { getGames, launchGame, toggleFullscreen, openExternal,
         getStoreExtras, getHltb, getAchievements, getDlc, getCollections,
         patchGame, achievementsSummary, getOrbitAchievements,
         getWishlist, addWishlistItem, deleteWishlistItem,
         getStoreFree, getStoreOnsale, getStoreUpcoming,
         patchSettings, getWallpaperScreens, setWallpaper,
         undoWallpaper, getHandheld } from "../api.js";
import { qualityPill, doneTitle, doneBody } from "../wallpaper-derive.js";
import { moveFocus, keyToDir, gamepadEvent, moveShelfFocus, padStyle, glyphSet, dasRepeat, navStep,
         makeStage, heroFit, tabsToHide, couchScale, wallFit } from "../fs-input.js";
import { showToast } from "../toast.js";
import { achievementWall, wallTotals } from "../achievements-derive.js";
import { loadWishlistState, alreadyWishlisted, fmtPrice } from "../store-cards.js";
import { dedupeGames, shuffleSeeded, attractSlides } from "../shelf-util.js";
import { collectionMembers } from "../nav.js";
import { searchGames } from "../search.js";
import { smartSummaries, gamesFor } from "../smart-collections.js";
import { icon } from "../icons.js";
import { CARD_SIZE_LABEL, CARD_SIZES, cardSize, pref, setPref }
  from "../couch-prefs.js";

// What setPref needs to persist. Bundled once here so a toggle deep in the
// couch menu doesn't have to know how settings are saved — it flips the cached
// value (which is what the screen reads) and the write follows.
const prefApi = { patchSettings };

// Labels for the two idle-slideshow lines in the Quick menu. Plain words, not
// numbers with units — this is read from a sofa.
const IDLE_LABEL = { "0": "Off", "4": "After 4 min", "10": "After 10 min",
                     "30": "After 30 min" };
const POOL_LABEL = { all: "Everything", favorites: "Favorites only",
                     backlog: "My backlog" };
import { extractAccent } from "../art-color.js";
import { mediaUrl, WIDTHS } from "../game-art.js";
import { applyArtAccent, artAccentEnabled, clearArtAccent, motionReduced,
         applyTheme, setArtAccentEnabled } from "../theme.js";
import { lookById } from "../looks.js";
import { controllerState, controllerLabel, controllerBadge, visibleGames } from "../controller.js";
import { esc, firstSentence, cssUrl, formatPlaytime, formatDate } from "../text.js";
import { freeCountdown } from "../store-format.js";
import { effectiveSecs, lastPlayedMax } from "../game-signals.js";
import { playTrailer, setTrailerMuted } from "../trailer.js";

function jsonList(s) { try { return JSON.parse(s || "[]"); } catch { return []; } }
function year(g) { return g.release_date ? new Date(g.release_date).getFullYear() : null; }
// `multiplayer` is never falsy: its whole domain is lan|lan_online|online|none|
// unknown (`igdb.derive_multiplayer`). Two facts lines tested it for truth and
// for `!== "none"`, so every single-player game and every "unknown"
// one were labelled Multiplayer (D-1). One question, one answer, every site.
const MULTIPLAYER = new Set(["lan", "lan_online", "online"]);
const isMultiplayer = (g) => MULTIPLAYER.has(g.multiplayer);
// A couch error has to be readable from the sofa and must leave the pad alone.
// The desktop's appAlert does neither here: `.overlay` is the ladder's
// --z-modal (150) and `.fs2` is 500, so it opened UNDER couch mode — invisible
// on the TV, out of the pad's reach — while taking keyboard focus off `.fs2`,
// and then greeted you on the desktop after you left (CO-07). A toast sits on
// --z-toast (800), takes no focus, and goes by itself.
function couchError(title, err) {
  showToast({ title, body: (err && err.message) || String(err || ""), icon: "alert", ttl: 9000 });
}
function ratingLabel(g) {
  if (g.user_rating) return `★ ${g.user_rating}`;
  if (g.rating) return `★ ${(g.rating / 10).toFixed(1)}`;
  return null;
}
function playtimeLabel(g) {
  const s = effectiveSecs(g);   // local OR account-synced hours
  if (!s) return null;
  return `${formatPlaytime(s)} played`;
}
const STATUS_LABEL = { plan: "Plan to play", playing: "Playing", beaten: "Beaten",
  completed: "100%", abandoned: "Abandoned" };

function gameGenres(g) {
  const out = [];
  for (const f of ["genres", "themes", "keywords"])
    for (const x of jsonList(g[f])) out.push(String(x).toLowerCase());
  return out;
}
// Most-common genre/style terms across the library (for the nav tabs).
function topGenres(games, n) {
  const counts = new Map();
  for (const g of games) for (const x of new Set(gameGenres(g)))
    counts.set(x, (counts.get(x) || 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, n).map(([name]) => name);
}
function titleCase(s) { return s.replace(/\b\w/g, (c) => c.toUpperCase()); }

// tiny WebAudio "blip" — off by default (settings display.couch.sounds)
let _actx = null;
function blip(kind) {
  if (!pref("sounds")) return;
  try {
    _actx = _actx || new (window.AudioContext || window.webkitAudioContext)();
    const o = _actx.createOscillator(), g = _actx.createGain();
    o.type = "sine";
    o.frequency.value = kind === "back" ? 320 : kind === "select" ? 660 : 480;
    g.gain.value = 0.04;
    o.connect(g); g.connect(_actx.destination);
    o.start(); o.stop(_actx.currentTime + 0.06);
  } catch { /* audio unavailable — silent */ }
}

const artOf = (g) => mediaUrl(g.background_path || g.cover_path,
                             WIDTHS.hero) || null;

export async function renderFullscreen(view) {
  // hide desktop chrome BEFORE any await so the route's view-transition snapshot
  // is taken with it already gone, then ask for OS fullscreen.
  document.body.classList.add("fs-active");
  // Couch keeps its own look for the length of the session (couch.look). A
  // Look is a named set of `display` keys and nothing new in the cascade, so
  // this writes the same two the desktop dials write — and ONLY the two a TV
  // can see: the theme, and whether pages pick up each game's artwork colour.
  //
  // MEASURED, because "it applied the theme" is not the same as "anything
  // changed" (2026-09-01, headless): couch's stage stays dark under every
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
  const couchLook = lookById(pref("look"));
  const deskTheme = document.documentElement.getAttribute("data-theme");
  const deskArtAccent = artAccentEnabled();
  if (couchLook) {
    applyTheme(couchLook.keys.theme);
    setArtAccentEnabled(couchLook.keys.art_accent);
  }
  // Is this PC a handheld (app/handheld.py, the user's Settings override on top)?
  // Asked now, beside the library, so a handheld's couch is drawn for touch
  // from its first frame instead of re-laying itself out a moment later.
  const handheldP = getHandheld().catch(() => null);
  let allGames = [];
  try { allGames = await getGames(); } catch { /* offline → empty */ }
  // `allGames` is the full library (drives tabs / genre picker / collections —
  // stable). `all` is the DISPLAYED list: optionally hides keyboard-only games
  // (Settings → couch OR the live Quick-menu toggle, same couch.hideNoController key).
  let all = visibleGames(allGames, pref("hideNoController"));
  // C7: collections (Fallout, The Witcher…) for the couch Home "Collections" row.
  let couchColls = [];
  try {
    couchColls = (await getCollections())
      .map((c) => ({ name: c.name, games: collectionMembers(allGames, c) }))
      .filter((c) => c.games.length)
      .map((c) => ({ ...c, cover: (c.games.find((g) => g.background_path)?.background_path)
        || (c.games.find((g) => g.cover_path)?.cover_path) || null }));
  } catch { /* none / offline */ }
  const handheld = await handheldP;
  // Left while those were loading — the mouse back button, a toast click.
  // Nothing below may start: it used to put the DESKTOP into OS fullscreen and
  // leave the clock, battery and attract intervals running on a detached view
  // (CO-14). The router already took `fs-active` away; the Look applied above
  // is ours to hand back — unless couch has been entered again meanwhile, in
  // which case that render owns the screen now.
  if (!view.isConnected) {
    if (couchLook && !location.hash.startsWith("#/fullscreen")) {
      applyTheme(deskTheme);
      setArtAccentEnabled(deskArtAccent);
    }
    return;
  }
  toggleFullscreen(true).catch(() => {});

  // ---- tabs (Home + filtered walls + Store + top genres) -------------------
  // Store is appended AFTER the five original tabs and before the genres, so
  // every tab you already know keeps its position in the LB/RB ring.
  //
  // Achievements is NOT a tab — a round-19 note: "Make it be in the 3 dots
  // menu doesnt need to be at the genres". It opens from the Quick menu (☰)
  // and behaves like the genre picker: a screen ON TOP of whichever tab you
  // were on, which B returns you to.
  const TABS = [
    { id: "home", label: "Home" },
    { id: "library", label: "Library", filter: () => true },
    { id: "controller", label: "Controller-ready", filter: (g) => g.controller_support === "full" },
    { id: "favorites", label: "Favorites", filter: (g) => g.favorite },
    { id: "backlog", label: "Backlog", filter: (g) => ["plan", "playing"].includes(g.completion_status) },
    { id: "store", label: "Store" },
    ...topGenres(allGames, 5).map((name) => ({
      id: "genre:" + name, label: titleCase(name),
      filter: (g) => gameGenres(g).includes(name),
    })),
  ];

  let tabIdx = 0;
  // WHAT IS ON THE STAGE, and what every B goes back to: one stack, not a bag
  // of booleans (`makeStage`, fs-input.js — pure and Node-tested). The base is
  // the active tab's own screen and is replaced at the bottom of this file once
  // the resume/last-tab preference has been read.
  const stack = makeStage({ kind: "home" });
  // Two questions, never one: `at` is "what is on TOP?" — what the pad is
  // driving, which may be a layer (the ☰ list, a lightbox, the exit prompt) —
  // and `stageAt` is "what is PAINTED under the layers?". Anything that draws
  // or loads the stage asks the second. Asking the first is how a ☰ toggle
  // repainted Home from under the menu as "No games yet." with a black
  // backdrop (CO-01), and how a store that finished loading under the menu
  // stayed on "Loading…" for good (CO-12).
  const at = (...kinds) => kinds.includes(stack.kind());
  const stageAt = (...kinds) => kinds.includes(stack.stageTop().kind);
  // The three screens that are ABOUT a game keep it on their own entry, so a
  // screen that has been replaced cannot leave its game behind for the next
  // press to find (that is exactly what LT hearting the wrong cover was).
  const detailGame = () => stack.screen("detail")?.game || null;
  const achGame = () => stack.screen("achgame")?.game || null;
  const overlayGame = () => stack.screen("overlay")?.game || null;
  let moreFocus = false;       // the top-nav "More ▾" button is bumper-focused
  let homePos = { row: 0, col: 0 };
  let shelves = [];
  let wallList = [], wallFocus = 0, wallTitle = "";
  let listItems = [], listFocus = 0, listTitle = "";
  let kbPos = { row: 0, col: 0 }, query = "", kbPage = "letters";
  let searchZone = "keyboard", resPos = 0;   // R3: focus the results grid vs the keyboard
  let genreChoices = [], genrePos = 0;   // C10: full-screen genre grid
  // A (round 19): the Achievements screen — orbit's own row + the game wall,
  // two zones like search's keyboard/results split. One game's list opens as an
  // "achgame" screen pushed on top of it.
  let achWall = [], achTotals = null, achOrbit = null;
  let achZone = "wall", achFocus = 0, orbitFocus = 0, achLoaded = false;
  let achItems = [], achItemFocus = 0;
  // C (round 19): the Store screen — shelves of wishlist + store rows.
  let storeRows = [], storePos = { row: 0, col: 0 }, storeLoaded = false, storeReady = false,
    storeArrived = false;
  let detailPos = { row: 0, col: 0 };
  let homeSettle = 0;           // C9: defer hero/backdrop work until focus settles
  let wallSettle = 0;           // R2: same idea for the cover-wall detail panel
  let pstyle = "xbox", GLY = glyphSet("xbox");
  let gpPrev = {}, gpRaf = 0, bgId = null, trailerTimer = 0, trailerGen = 0, trailerMuted = true;
  let dasClock = { dir: null, next: 0 };   // held-direction auto-repeat clock
  // Every button name painted OUTSIDE the action bar goes through these two,
  // tagged with which glyph it is, so a pad-style change repaints all of them
  // at once (`repaintGlyphs`). The header's Search glyph was a literal "Y"
  // that nothing ever re-rendered — a DualSense player was told to press a
  // button the pad hasn't got (CO-09) — and the hero, the wall panel, the
  // overlay buttons and the exit prompt only changed when they happened to be
  // rebuilt.
  const glyKbd = (name, id) =>
    `<kbd class="fs-gly"${id ? ` id="${id}"` : ""} data-gly="${name}">${GLY[name]}</kbd>`;
  const glyText = (name) => `<span data-gly="${name}">${GLY[name]}</span>`;

  // `.touch` — couch drawn for a finger as well as a pad (r35): the hint row
  // becomes a row of buttons that LOOK like buttons, the overlay gains a Back,
  // and the small header/prompt controls get a finger-sized hit area. On from
  // the start on a handheld; on any other PC from its first touch (markTouch).
  // Nothing about it moves the layout, so turning it on mid-session cannot
  // shift a card out from under the finger that turned it on.
  view.innerHTML = `
    <div class="fs2${handheld && handheld.handheld ? " touch" : ""}" tabindex="0">
      <div class="fs-bg" id="fs-bg"></div>
      <div class="fs-bg-shade"></div>
      <header class="fs-nav">
        <span class="fs-brand">orbit</span>
        <nav class="fs-tabs" id="fs-tabs"></nav>
        <button class="fs-navbtn" id="fs-search">${icon("search", { size: 17 })} Search
          ${glyKbd("y", "gly-y")}</button>
        <button class="fs-navbtn" id="fs-menu">${icon("list", { size: 17 })} Menu</button>
        <span class="fs-batt" id="fs-batt" hidden><span class="bi"><i></i></span><span id="fs-batt-pct"></span></span>
      </header>
      <div class="fs-stage" id="fs-stage"></div>
      <footer class="fs-actbar" id="fs-actbar"></footer>
      <!-- The clock is a SIBLING of the header, not part of it (w3-tv-clock:
           "couch mode shows the time, always"). It used to live in .fs-nav at
           z-index 6, and every full-bleed layer here is appended to .fs2 above
           that — the detail overlay (10), the ☰ list (20), the screenshot
           lightbox (30) and the attract screensaver (60) each hid it. Still
           ONE clock element, just on a layer nothing covers. -->
      <span class="fs-clock" id="fs-clock"></span>
    </div>`;

  const root = view.querySelector(".fs2");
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
  // resized under you. `cols()` measures live layout, so wall navigation
  // follows the new width with no arithmetic of its own.
  function applyCardSize() {
    const s = cardSize(pref("cardSize"));
    root.style.setProperty("--fs-cw", `${s.w}px`);
    root.style.setProperty("--fs-ch", `${s.h}px`);
    root.style.setProperty("--fs-cww", `${s.ww}px`);
    root.style.setProperty("--fs-cwh", `${s.wh}px`);
  }
  applyCardSize();
  const bg = view.querySelector("#fs-bg");
  const stage = view.querySelector("#fs-stage");
  const tabsEl = view.querySelector("#fs-tabs");

  // clock
  const clockEl = view.querySelector("#fs-clock");
  const tickClock = () => {
    clockEl.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  };
  tickClock();
  const clockTimer = setInterval(tickClock, 15000);

  // wave 8: controller battery pill (XInput reports coarse steps: 0 empty …
  // 3 full). Wired pads hide it; ≤1 turns the fill red and pulses.
  const battEl = view.querySelector("#fs-batt");
  const battTick = async () => {
    try {
      const r = await fetch("/api/controller/battery");
      const { battery } = await r.json();
      if (!battery || battery.wired) { battEl.hidden = true; return; }
      const pct = ["empty", "low", "medium", "full"][battery.level] || "";
      battEl.querySelector("#fs-batt-pct").textContent = pct;
      battEl.querySelector(".bi i").style.width =
        `${Math.max(8, (battery.level / 3) * 100)}%`;
      battEl.classList.toggle("low", battery.level <= 1);
      battEl.hidden = false;
    } catch { battEl.hidden = true; }
  };
  battTick();
  const battTimer = setInterval(battTick, 60000);

  // ---- attract mode: idle → a slow slideshow of the library's hero
  // art; ANY input returns exactly where you were. Hand-tuned pace (5–8 s
  // band → 6.5 s). How long "idle" is, and which games it shows, are the
  // settings `display.couch.attractIdleMins` (default 4, 0 = off) and
  // `attractPool` — ☰ menu and Settings → Automation → Couch mode, both
  // through couch-prefs.js.
  const ATTRACT_SLIDE_MS = 6500;
  const attractIdleMs = () => {
    const mins = Number(pref("attractIdleMins"));
    return Number.isFinite(mins) && mins > 0 ? mins * 60000 : 0;
  };
  let lastInput = performance.now();
  let attractEl = null;
  let attractCycle = 0;
  let attractIdx = 0;
  const attractTimer = setInterval(() => {
    const idle = attractIdleMs();
    if (!idle || attractEl || document.hidden) return;
    // watching ≠ idle — and an overlay is being watched with the ☰ menu or a
    // lightbox over it too, so this asks the whole stack, not its top (the
    // screensaver used to start over an unmuted overlay trailer, CO-15)
    if (stack.screen("overlay") || stageAt("detail")) return;
    if (motionReduced()) return;                          // a slideshow IS motion
    if (performance.now() - lastInput >= idle) startAttract();
  }, 5000);
  function startAttract() {
    const slides = attractSlides(allGames, new Date().toDateString(),
                                 40, pref("attractPool"));
    if (slides.length < 2) return;
    // The Home hero's trailer is a looping YouTube embed: under an opaque
    // screensaver it went on decoding video for nobody, for as long as you were
    // away. Take it down; dismissAttract() puts it back (CO-15).
    clearTimeout(trailerTimer);
    stage.querySelectorAll(".fs-trailer").forEach((f) => f.remove());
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
    attractCycle = setInterval(show, ATTRACT_SLIDE_MS);
  }
  function dismissAttract() {
    if (!attractEl) return false;
    clearInterval(attractCycle);
    attractEl.remove();
    attractEl = null;
    if (view.isConnected && stageAt("home")) setHeroMedia(stageGame());   // its trailer, back
    return true;
  }
  // record activity; returns true when the input only woke the screensaver
  // (so the caller swallows it instead of acting on the UI underneath)
  function bumpInput() {
    lastInput = performance.now();
    return dismissAttract();
  }
  root.addEventListener("pointermove", () => { bumpInput(); }, { passive: true });
  root.addEventListener("pointerdown", (e) => {
    // a finger (or a pen) on the screen: couch is being used by touch now
    if (e.pointerType === "touch" || e.pointerType === "pen") root.classList.add("touch");
    bumpInput();
  }, { passive: true });

  // Genres the nav can't fit as fixed tabs (beyond the top 5) — reachable via
  // the More▾ button and the quick menu so the whole library is browsable.
  function browseableGenres() {
    const shown = new Set(TABS.filter((t) => t.id.startsWith("genre:")).map((t) => t.id.slice(6)));
    // top ~24 library terms minus the ones already shown as tabs — enough to
    // reach the rest of your library without a 50-item wall.
    return topGenres(allGames, 24).filter((name) => !shown.has(name));
  }
  const moreHTML = () =>
    `<button class="fs-more${moreFocus ? " focus" : ""}" id="fs-more">More <span class="fs-more-caret">▾</span></button>`;
  function renderTabs() {
    tabsEl.innerHTML = TABS.map((t, i) =>
      `<button data-i="${i}" class="${!moreFocus && i === tabIdx ? "on" : ""}">${esc(t.label)}</button>`).join("");
    if (browseableGenres().length) tabsEl.insertAdjacentHTML("beforeend", moreHTML());
    fitTabs();
    for (const b of tabsEl.querySelectorAll("button[data-i]"))
      b.addEventListener("click", () => switchTab(Number(b.dataset.i)));
    tabsEl.querySelector("#fs-more")?.addEventListener("click", () => openGenrePicker());
  }
  // One line of tabs, always (`tabsToHide`, fs-input.js). Measured, because
  // the labels are your genres and the row is whatever the TV leaves it.
  function fitTabs() {
    const btns = [...tabsEl.querySelectorAll("button[data-i]")];
    btns.forEach((b) => { b.hidden = false; });
    const gap = parseFloat(getComputedStyle(tabsEl).columnGap) || 0;
    const avail = tabsEl.clientWidth;
    const widths = btns.map((b) => b.offsetWidth);
    const moreW = () => tabsEl.querySelector("#fs-more")?.offsetWidth || 0;
    let hide = tabsToHide(widths, moreW(), gap, avail, tabIdx);
    // A hidden tab needs a way in besides LB/RB: More opens the genre picker,
    // which lists every genre. Add it if the library had none to overflow.
    if (hide.size && !tabsEl.querySelector("#fs-more")) {
      tabsEl.insertAdjacentHTML("beforeend", moreHTML());
      hide = tabsToHide(widths, moreW(), gap, avail, tabIdx);
    }
    for (const i of hide) btns[i].hidden = true;
  }

  // Live keyboard-only re-filter (the Quick-menu toggle). Recompute the displayed
  // list from the full library and re-render the current browse view so the change
  // is instant — no exit/re-enter. (renderHome/renderWall clamp the focus index.)
  function applyKbdFilter() {
    all = visibleGames(allGames, pref("hideNoController"));
    renderStage();
  }

  // Bumpers (LB/RB) and Tab cycle the nav ring: real tabs + a trailing "More"
  // stop (when overflow genres exist). Landing on a tab switches content; landing
  // on More just focuses it (A then opens the genre picker).
  function cycleNav(delta) {
    if (at("exit")) return;          // the exit prompt owns the input while it is up
    const hasMore = !!tabsEl.querySelector("#fs-more");
    const step = navStep(moreFocus ? { more: true } : { tab: tabIdx }, delta, TABS.length, hasMore);
    if (step.more) { moreFocus = true; renderTabs(); renderActbar(); blip("move"); }
    else switchTab(step.tab);
  }

  // ---- background wash from the focused game ----
  // Swapping the full-screen blurred backdrop (+ extracting an accent) is the
  // expensive part of couch nav; debounce it so flying through a shelf coalesces
  // into ONE repaint when focus settles instead of one per card (kills the lag).
  let washTimer = 0;
  function washBg(g, immediate = false) {
    washArt(g ? artOf(g) : null, g ? g.id : null, immediate);
  }
  // Round 19: the store screen washes off a REMOTE capsule (a Steam CDN url),
  // which has no game id and taints the accent canvas — extractAccent already
  // returns null for that, so the backdrop still changes and the accent simply
  // doesn't follow. Same debounce, same race guard, one implementation.
  function washImage(url, immediate = false) { washArt(url, url, immediate); }
  function washArt(art, key, immediate = false) {
    bgId = key ?? null;              // track the latest target right away (race guard)
    clearTimeout(washTimer);
    const run = () => {
      bg.style.backgroundImage = art ? `url('${cssUrl(art)}')` : "none";
      if (art) extractAccent(art).then((rgb) => {
        if (rgb && view.isConnected && bgId === (key ?? null)) applyArtAccent(rgb, root);
      });
    };
    if (immediate) run();
    else washTimer = setTimeout(run, 130);
  }

  // The game the STAGE is showing — what the hero, the wall's panel, the
  // backdrop and the stage's own trailer describe. It asks `stageAt`, never the
  // top of the stack: with the ☰ menu open over Home the top is a list, and a
  // repaint from under it (☰ → Hide keyboard-only games) asked "which game?",
  // got null, and painted "No games yet." over a black backdrop that stayed
  // after B (CO-01). On a "Show all" card (col past the real games) it clamps
  // to the last real game, and on a collection card it is a stand-in, so the
  // hero and backdrop always have art to show.
  function stageGame() {
    if (stageAt("detail")) return detailGame();
    if (stageAt("achgame")) return achGame();
    if (stageAt("ach")) return achZone === "wall" ? (achWall[achFocus]?.game || null) : null;
    if (stageAt("store")) return null;          // a store/wishlist row is not a library game
    // Only a result that HAS the focus: with the on-screen keyboard focused,
    // `results[0]` is a card you are not on, and LT used to heart it — typing
    // "fifa" on a real keyboard favourited a game twice over (CO-08).
    if (stageAt("search")) return searchZone === "results" ? (searchResults()[resPos] || null) : null;
    if (stageAt("home")) {
      const s = shelves[homePos.row];
      if (!s) return null;
      if (s.kind === "collections") {           // synthetic so hero/backdrop work
        const it = s.items[Math.min(homePos.col, s.items.length - 1)];
        return it ? { _coll: true, id: "coll", title: it.name, installed: true,
          cover_path: it.games.find((g) => g.cover_path)?.cover_path || null,
          background_path: it.cover, summary: `${it.games.length} games in this collection` } : null;
      }
      return s.games[Math.min(homePos.col, s.games.length - 1)] || null;
    }
    if (stageAt("wall")) return wallList[wallFocus] || null;
    return null;
  }
  // The game a PRESS acts on — LT hearts it, X opens its page, A opens its
  // overlay. Only ever a real game the focus ring is on:
  //  · a layer on top (the ☰ list, a lightbox, the exit prompt) owns the pad,
  //    so only an overlay's game survives under it — the one it describes;
  //  · a "Show all" card is not a game — the clamp above made LT heart, and X
  //    open, the row's last hidden game (CO-05);
  //  · a collection card is not a game — X opened a game page for the
  //    stand-in, with a live Play button for id "coll" (CO-06).
  function focusedGame() {
    if (stack.top().layer) return overlayGame();
    if (stageAt("home") && isShowAllFocus()) return null;
    const g = stageGame();
    return g && !g._coll ? g : null;
  }
  // C5: is the home focus on a shelf's trailing "Show all" card?
  function isShowAllFocus() {
    const s = shelves[homePos.row];
    return !!(s && s.showAll && homePos.col >= s.games.length);
  }

  // ---------- HOME (hero + shelves) ----------
  const SHELF_CAP = 12;     // C5: show ≤12 cards in a row; the rest is behind "Show all"
  // Cap a shelf to SHELF_CAP cards; the full (deduped) list rides along as `full`
  // and `showAll` flags a trailing "Show all" card that opens it as a wall.
  function capShelf(label, list, style) {
    const games = dedupeGames(list);
    return { label, style: style || "poster", full: games,
      games: games.slice(0, SHELF_CAP), showAll: games.length > SHELF_CAP };
  }
  function buildShelves() {
    // account-aware: a game played only on Steam still belongs in "Recent"
    const recent = all.filter((g) => lastPlayedMax(g))
      .sort((a, b) => (lastPlayedMax(b) || "").localeCompare(lastPlayedMax(a) || ""));
    const added = [...all].sort((a, b) => (b.added_at || "").localeCompare(a.added_at || ""));
    const ctrl = all.filter((g) => g.controller_support === "full");
    const favs = all.filter((g) => g.favorite);
    const backlog = all.filter((g) => ["plan", "playing"].includes(g.completion_status));
    // style: "poster" (tall covers) or "wide" (16:9 cinematic key-art cards) so
    // the home varies like a real console home instead of identical poster strips.
    const defs = [
      ["Continue playing", recent, "poster"], ["Recently added", added, "wide"],
      ["Controller-ready", ctrl, "poster"], ["Favorites", favs, "wide"],
      ["From your backlog", backlog, "poster"],
    ];
    // Smart auto-collections ride along on couch home too — only the non-empty
    // ones, just before "All games".
    for (const s of smartSummaries(all))
      defs.push([s.label, gamesFor(s.id, all), "poster"]);
    defs.push(["All games", all, "poster"]);
    // C6 dedupe + C5 cap. Home rows keep their meaningful order (just deduped).
    const shelves = defs.filter(([, list]) => list.length)
      .map(([label, list, style]) => capShelf(label, list, style));
    // C7: a Collections row (Fallout, The Witcher…) — special cards that open the
    // collection as a wall. Slotted just before "All games".
    if (couchColls.length) {
      const row = { label: "Collections", kind: "collections", style: "wide", items: couchColls };
      shelves.splice(Math.max(0, shelves.length - 1), 0, row);
    }
    return shelves;
  }

  // A genre tab → "All <genre>" on top, then sub-shelves that cross-cut it
  // (Controller-ready, Multiplayer, and the granular sub-genres present).
  function buildGenreShelves(name) {
    const base = all.filter((g) => gameGenres(g).includes(name));
    const defs = [[`All ${titleCase(name)}`, base]];
    const cr = base.filter((g) => g.controller_support === "full");
    if (cr.length) defs.push(["Controller-ready", cr]);
    const mp = base.filter((g) => g.multiplayer && !["none", "unknown"].includes(g.multiplayer));
    if (mp.length) defs.push([`${titleCase(name)} · Multiplayer`, mp]);
    const sub = new Map();
    for (const g of base) for (const x of new Set(gameGenres(g)))
      if (x !== name) sub.set(x, (sub.get(x) || 0) + 1);
    for (const [s] of [...sub.entries()].filter(([, n]) => n >= 2)
        .sort((a, b) => b[1] - a[1]).slice(0, 6))
      defs.push([titleCase(s), base.filter((g) => gameGenres(g).includes(s))]);
    // C6: dedupe + SHUFFLE (seeded per label, stable in a session) so the
    // cross-cut sub-shelves don't read as mirror images of "All". C5: cap + show-all.
    return defs.filter(([, l]) => l.length).map(([label, list]) =>
      capShelf(label, shuffleSeeded(dedupeGames(list), label + name)));
  }

  const isShelfTab = () => TABS[tabIdx].id === "home" || TABS[tabIdx].id.startsWith("genre:");
  // The browse mode a tab lands in. Every "am I on a shelf or a wall?" question
  // in this file asks THIS — round 19 added two tabs that are neither, and a
  // ternary repeated in eight places is how the couch ends up in a phantom mode
  // (the audit-5 bug this file's test suite was written for).
  function tabMode() {
    const id = TABS[tabIdx].id;
    if (id === "store") return "store";
    return isShelfTab() ? "home" : "wall";
  }

  // ---- the stage stack, driven ---------------------------------------------
  // "What am I going back to?" and "what is under this layer?" used to be three
  // hand-maintained answers (browseMode / stageMode / returnToBrowse) reading
  // flags that every screen had to remember to clear. They are one structure
  // now, and the four functions below are the only things that move it.

  // A screen that REPLACES the stage has to take the layers floating over it
  // down as well — an overlay, the ☰ menu and a lightbox all paint above the
  // stage, so leaving one behind means rendering a new screen underneath a
  // visible old one. Three call sites used to do this by hand and each forgot a
  // different one (☰ → Achievements from an open overlay rendered the wall
  // beneath it; a tab click left the menu on screen).
  function hideLayers() {
    const ov = view.querySelector("#fs-overlay");
    if (ov) { ov.hidden = true; ov.querySelector(".fs-trailer")?.remove(); }
    const list = view.querySelector("#fs-list");
    if (list) list.hidden = true;
    const lb = view.querySelector("#fs-shotbox");
    if (lb) lb.hidden = true;
    removeExitPrompt();
    clearTimeout(trailerTimer);
  }
  function openScreen(entry) { hideLayers(); stack.open(entry); }
  function tabScreen(entry) { hideLayers(); stack.tab(entry); }
  // Paint the screen the stage is showing (looking past any transient layer).
  // Everything that used to call renderTab()/returnToBrowse() comes here, so a
  // repaint can never disagree with what is actually on the stack.
  function renderStage() {
    const s = stack.stageTop();
    if (s.kind === "store") renderStore();
    else if (s.kind === "ach") renderAch();
    else if (s.kind === "achgame") renderAchGame();
    else if (s.kind === "detail") paintDetail(s.game);
    else if (s.kind === "search") renderSearch();
    else if (s.kind === "genres") renderGenreGrid();
    else if (s.kind === "wall") renderWall(!!s.keep);
    else renderHome();
  }
  // Take the screen on top down and paint whatever it was covering. A transient
  // layer never replaced the stage, so closing one leaves the paint alone — a
  // re-render there would restart the hero trailer and lose the row's scroll.
  function popStage() {
    const gone = stack.top();
    stack.pop();
    if (!gone.layer) renderStage();
  }

  function shelvesForTab() {
    const tab = TABS[tabIdx];
    return tab.id.startsWith("genre:") ? buildGenreShelves(tab.id.slice(6)) : buildShelves();
  }

  function renderHome() {
    shelves = shelvesForTab();
    if (homePos.row >= shelves.length) homePos = { row: 0, col: 0 };
    const g = stageGame();
    stage.className = "fs-stage fs-home";
    stage.innerHTML = `
      <section class="fs-hero" id="fs-hero">
        <div class="fs-hero-art" id="fs-hero-art"></div>
        <div class="fs-hero-scrim"></div>
        <div class="fs-hero-body" id="fs-hero-body">${heroHTML(g)}</div>
      </section>
      <div class="fs-shelves" id="fs-shelves">${shelves.map((s, r) => `
        <div class="fs-shelf">
          <h3>${esc(s.label)}</h3>
          <div class="fs-row${s.style === "wide" ? " wide" : ""}" data-row="${r}">${
            s.kind === "collections"
              ? s.items.map((it, c) => collCardHTML(it, c, r === homePos.row && c === homePos.col)).join("")
              : s.games.map((gm, c) =>
                  (s.style === "wide" ? wideCardHTML : cardHTML)(gm, r === homePos.row && c === homePos.col)).join("")
                + (s.showAll ? showAllCardHTML(s, r) : "")}</div>
        </div>`).join("")}</div>`;
    wireCards();
    fitHome();
    washBg(g, true);          // initial render — paint the backdrop immediately
    setHeroMedia(g);
    scrollShelfIntoView();
  }

  // ---- Home, fitted to the screen it is on (CO-04) --------------------------
  // The focused shelf is parked SHELF_ANCHOR px under the hero, and its card's
  // focus ring has to end clear of the action bar. At 1920×1080 there is room
  // to spare and nothing here changes a pixel; at 1280×720 — a 1080p TV at
  // 150% — the hero gives way, in px handed to CSS and through
  // `heroFit` (fs-input.js), which also says what the hero still has room to
  // say. Runs on every Home render, on a card-size change and on a resize: the
  // first render happens BEFORE the OS fullscreen lands, at the desktop
  // window's size.
  const SHELF_ANCHOR = 14;   // scrollShelfIntoView's gap above the focused shelf
  const BAR_CLEAR = 8;       // the ring stops this far above the action bar
  function fitHome() {
    const hero = stage.querySelector("#fs-hero");
    // the tallest card the stage can focus: a poster row's, when there is one
    const card = stage.querySelector(".fs-row:not(.wide) .fs-card")
      || stage.querySelector(".fs-row .fs-card");
    if (!hero || !card) return;
    // measure the approved size with nothing of ours applied (a hidden hero
    // measures 0 and would stay hidden on a TV that has since grown)
    root.style.removeProperty("--fs-hero-h");
    delete root.dataset.hero;
    const natural = hero.offsetHeight;          // what the approved layout gives it here
    const shelf = card.closest(".fs-shelf");
    // `.fs-card.focus` is scale(1.09) translateY(-4px) with a 6px halo, so the
    // ring ends 0.045·h − 4.36 + 6.54 below the card's layout box (offsetTop is
    // transform-free; the tripwire in test_ui_couch measures the real ring).
    const h = card.offsetHeight;
    const below = SHELF_ANCHOR + (card.offsetTop - shelf.offsetTop) + h * 1.045 + 2.18 + BAR_CLEAR;
    const fit = heroFit(natural, stage.clientHeight - below);
    if (fit.height != null) root.style.setProperty("--fs-hero-h", `${fit.height}px`);
    if (fit.logo != null) root.style.setProperty("--fs-hero-logo", `${fit.logo}px`);
    else root.style.removeProperty("--fs-hero-logo");
    root.dataset.hero = fit.tier;
  }

  // Recognizable hero art (the game's key art behind the logo) + a debounced
  // muted trailer that fades in once focus settles (like the desktop home hero).
  function setHeroMedia(g) {
    const artEl = stage.querySelector("#fs-hero-art");
    const heroEl = stage.querySelector("#fs-hero");
    if (!artEl || !g) return;
    const art = artOf(g);
    artEl.style.backgroundImage = art ? `url('${cssUrl(art)}')` : "none";
    mountTrailer(heroEl, g, stage.querySelector(".fs-hero-scrim"));
  }

  function mountTrailer(box, g, beforeEl, muteHint = false) {
    clearTimeout(trailerTimer);
    box?.querySelector(".fs-trailer")?.remove();
    box?.querySelector(".fs-mute-hint")?.remove();
    trailerMuted = true;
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
        // R3.3: a visible "Y · Unmute" affordance on the trailer (overlay/detail —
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
    return `${icon(trailerMuted ? "mute" : "volume", { size: 15 })}
      ${glyKbd("y")} ${trailerMuted ? "Unmute" : "Mute"}`;
  }
  // the trailer the current view is showing (overlay's and detail's are separate
  // DOM nodes — don't toggle the hidden overlay trailer while on the detail page).
  function currentTrailer() {
    if (at("overlay")) return view.querySelector("#fs-overlay .fs-trailer");
    if (at("detail")) return view.querySelector(".fs-dp-hero .fs-trailer");
    return view.querySelector(".fs-trailer");
  }
  // R3: toggle the focused trailer's audio (Y) — a Steam <video> or a YouTube
  // iframe, trailer.js knows which. A user gesture, so unmute is allowed.
  function toggleTrailerMute() {
    const f = currentTrailer();
    if (!f) return;
    trailerMuted = !trailerMuted;
    setTrailerMuted(f, trailerMuted);
    const hint = f.parentElement?.querySelector(".fs-mute-hint");
    if (hint) hint.innerHTML = muteHintInner();
    renderActbar();
  }

  function heroHTML(g) {
    if (!g) return `<div class="fs-hero-empty">No games yet.</div>`;
    if (g._coll) return `
      <h1 class="fs-hero-title">${esc(g.title)}</h1>
      <p class="fs-hero-facts">Collection</p>
      <p class="fs-hero-summary">${esc(g.summary)}</p>
      <p class="fs-hero-hint">${glyText("select")} Open</p>`;
    const cs = controllerState(g);
    // raw here — the facts line escapes ONCE below (pre-escaping painted a
    // literal &#39; for genres like "Beat 'em up")
    const genres = jsonList(g.genres).slice(0, 3).join(" · ");
    const facts = [year(g), g.developer, genres, ratingLabel(g), playtimeLabel(g)]
      .filter(Boolean).map(esc).join("&nbsp;·&nbsp;");
    // D: the one game couch mode opens on says so, with the date, so "where I
    // was" is a fact on screen and not something you have to remember.
    const resumeOn = g.id === lastPlayedGame()?.id ? formatDate(lastPlayedMax(g)) : null;
    return `
      ${g.logo_path ? `<img class="fs-hero-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                    : `<h1 class="fs-hero-title">${esc(g.title)}</h1>`}
      <div class="fs-hero-meta">
        <span class="fs-ctrlpill ctrl-${cs}">${icon(cs === "none" ? "keyboard" : "gamepad", { size: 16 })} ${esc(controllerLabel(cs))}</span>
        ${g.favorite ? favChipHTML() : ""}
        ${resumeOn ? `<span class="fs-hero-resume">${icon("clock", { size: 14 })} Resume · last played ${esc(resumeOn)}</span>` : ""}
        ${g.installed ? "" : `<span class="fs-hero-ni">Not installed</span>`}
      </div>
      <p class="fs-hero-facts">${facts}</p>
      ${g.summary ? `<p class="fs-hero-summary">${esc(firstSentence(g.summary))}</p>` : ""}
      <p class="fs-hero-hint">${glyText("select")} Open&nbsp;&nbsp;${glyText("x")} Details</p>`;
  }

  // B (round 19): the heart the pad can now toggle. Top-RIGHT is the only free
  // lane on a couch card — top-left is "Not installed", bottom-right is the
  // controller badge, bottom is the caption — and it is the same lane the
  // desktop poster puts its heart in.
  const favBadgeHTML = (g) => g.favorite
    ? `<span class="fs-fav-badge">${icon("heart", { fill: true, size: 15 })}</span>` : "";

  function cardHTML(g, focused) {
    const kbd = controllerState(g) === "none";
    return `<article class="fs-card${focused ? " focus" : ""}${kbd ? " kbd-only" : ""}"
        data-id="${g.id}">
      ${g.cover_path ? `<img loading="lazy" src="${mediaUrl(g.cover_path, WIDTHS.cover)}" alt="">`
                     : `<div class="ph"><span>${esc(g.title)}</span></div>`}
      ${kbd ? `<div class="fs-kbd-dim"></div>
        <div class="fs-kbd-core" data-tip="${esc(controllerLabel("none"))}">${icon("gamepad", { size: 26 })}<span class="fs-kbd-slash"></span></div>`
            : controllerBadge(g)}
      ${g.installed ? "" : `<span class="fs-card-badge">Not installed</span>`}
      ${favBadgeHTML(g)}
      <div class="fs-card-cap"><span>${esc(g.title)}</span></div>
    </article>`;
  }

  // C5: trailing "Show all (N)" card — the last focusable item in a capped row;
  // activating it opens the shelf's full list as a wall.
  function showAllCardHTML(s, r) {
    const focused = r === homePos.row && homePos.col === s.games.length;
    return `<article class="fs-card${s.style === "wide" ? " wide" : ""} fs-showall${focused ? " focus" : ""}" data-showall="1">
      <div class="fs-showall-inner">${icon("arrowRight", { size: 36 })}
        <span>Show all</span><small>${s.full.length}</small></div>
    </article>`;
  }

  // C7: a collection card (cover key-art + name + count) — opens the collection.
  function collCardHTML(item, idx, focused) {
    return `<article class="fs-card wide fs-collcard${focused ? " focus" : ""}" data-coll="${idx}">
      ${item.cover ? `<img loading="lazy" src="${mediaUrl(item.cover, WIDTHS.cover)}" alt="">`
                   : `<div class="ph"><span>${esc(item.name)}</span></div>`}
      <div class="fs-coll-shade"></div>
      <div class="fs-coll-cap"><span>${esc(item.name)}</span><small>${item.games.length} games</small></div>
    </article>`;
  }

  // Wide 16:9 cinematic card (key art + logo/title overlay) for "feature" rows.
  function wideCardHTML(g, focused) {
    const kbd = controllerState(g) === "none";
    const art = mediaUrl(g.background_path || g.cover_path, WIDTHS.home)
      || null;
    return `<article class="fs-card wide${focused ? " focus" : ""}${kbd ? " kbd-only" : ""}"
        data-id="${g.id}">
      ${art ? `<img loading="lazy" src="${art}" alt="">`
            : `<div class="ph"><span>${esc(g.title)}</span></div>`}
      ${kbd ? `<div class="fs-kbd-dim"></div>
        <div class="fs-kbd-core" data-tip="${esc(controllerLabel("none"))}">${icon("gamepad", { size: 26 })}<span class="fs-kbd-slash"></span></div>`
            : controllerBadge(g)}
      ${g.installed ? "" : `<span class="fs-card-badge">Not installed</span>`}
      ${favBadgeHTML(g)}
      ${g.logo_path ? `<img class="fs-wide-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="${esc(g.title)}">`
                    : `<div class="fs-card-cap fs-wide-cap"><span>${esc(g.title)}</span></div>`}
    </article>`;
  }

  function refreshHero() {
    const body = stage.querySelector("#fs-hero-body");
    const g = stageGame();
    if (body) body.innerHTML = heroHTML(g);
    setHeroMedia(g);
  }
  function paintHomeFocus() {
    stage.querySelectorAll(".fs-card.focus").forEach((el) => el.classList.remove("focus"));
    const row = stage.querySelector(`.fs-row[data-row="${homePos.row}"]`);
    const card = row?.children[homePos.col];
    if (card) { card.classList.add("focus"); centerCardInRow(row, card); }
    scrollShelfIntoView();
    renderActbar();           // cheap, and it says what LT/X do on THIS card
    // C9: the focus move (class swap + row/shelf scroll) is instant; defer the
    // expensive hero rebuild + backdrop wash + trailer mount until focus SETTLES,
    // so scrubbing a shelf doesn't rebuild the hero / reset the trailer / extract
    // an art accent on every single cell (the "extremely laggy" report).
    clearTimeout(homeSettle);
    homeSettle = setTimeout(() => {
      if (stageAt("home")) { refreshHero(); washBg(stageGame()); }
    }, 150);
  }
  // Every scroll couch makes in code honours the in-app "Reduce motion" switch
  // (F11). `behavior: "smooth"` is a JS option, so the stylesheet's reduced-
  // motion rules could never reach it — nine call sites glided anyway.
  const scrollMode = () => (motionReduced() ? "auto" : "smooth");
  // Horizontal-only: keep the focused card centered in its own row scroller.
  // (Don't use scrollIntoView here — its block:"nearest" would also nudge the
  // vertical shelves scroll and fight scrollShelfIntoView below.)
  function centerCardInRow(row, card) {
    if (!row || !card) return;
    const left = card.offsetLeft - (row.clientWidth - card.clientWidth) / 2;
    row.scrollTo({ left: Math.max(0, left), behavior: scrollMode() });
  }
  // Vertical: anchor the focused shelf to the TOP of the shelves area (like a
  // console home — Big Picture / PS5). block:"nearest" did a minimal scroll that
  // left the shelf ABOVE the focused one clipped to a thin caption sliver.
  function scrollShelfIntoView(row = homePos.row) {
    const shelvesEl = stage.querySelector("#fs-shelves");
    const shelf = stage.querySelector(`.fs-row[data-row="${row}"]`)?.closest(".fs-shelf");
    if (!shelvesEl || !shelf) return;
    shelvesEl.scrollTo({ top: Math.max(0, shelf.offsetTop - SHELF_ANCHOR), behavior: scrollMode() });
  }

  // ---------- WALL (grid + detail panel) ----------
  // `keepList` true → render the already-set wallList/wallTitle (a "Show all"
  // sub-wall, C5); otherwise derive from the active tab.
  const WALL_FIRST = 30;   // two screens of a 1920x1080 wall (5x3), past the focused card
  const WALL_CHUNK = 20;   // then this many per frame (~15 ms on a fast CPU)
  function renderWall(keepList) {
    const entry = stack.stageTop();
    if (!keepList) {
      const tab = TABS[tabIdx];
      wallList = all.filter(tab.filter || (() => true));
      wallTitle = tab.label;
      // back from a wall opened over this one (a search's "Done" wall): its
      // own focus was set aside on its entry, so B lands where you were
      if (entry.focus != null) { wallFocus = entry.focus; delete entry.focus; }
    }
    // A titled sub-wall ("Show all", a collection, a search's "Done") is a
    // screen in its own right, so whether this is one is a property of the
    // entry on the stack, not a flag left lying about after the screen has gone.
    const sub = !!entry.sub;
    if (wallFocus >= wallList.length) wallFocus = Math.max(0, wallList.length - 1);
    stage.className = "fs-stage fs-wallview" + (sub ? " subwall" : "");
    // The first screens of cards now, the rest a frame at a time (growWall).
    // Building a few-hundred-game Library in one string blocked the tab switch
    // ~70 ms on a fast CPU and 450-560 ms at 4x slowdown — long enough to
    // swallow an LB/RB tap (QA r31 P14).
    const first = Math.max(WALL_FIRST, wallFocus + WALL_FIRST);
    stage.innerHTML = `
      ${sub ? `<div class="fs-subwall-title">${esc(wallTitle)}</div>` : ""}
      <div class="fs-wall" id="fs-wall">${wallList.length
        ? wallList.slice(0, first).map((g, i) => cardHTML(g, i === wallFocus)).join("")
        : `<div class="fs-empty">No games here.</div>`}</div>
      <aside class="fs-detail" id="fs-detail">${detailHTML(stageGame())}</aside>`;
    fitWall();
    wireCards();
    const wall = stage.querySelector("#fs-wall");
    const more = () => {
      // gone (a tab press, a game page, a new wall) — the new screen owns the stage
      if (!wall.isConnected) return;
      if (growWall(WALL_CHUNK)) requestAnimationFrame(more);
    };
    requestAnimationFrame(more);
    washBg(stageGame());
    // re-assert focus once the grid has actually laid out — fixes an initial
    // "first move does nothing / jumps" glitch when cols() is read too early.
    requestAnimationFrame(() => { if (stageAt("wall")) paintWallFocus(); });
  }
  // The panel beside the wall narrows (never below 280px) when that buys the
  // wall the column it was a few pixels short of — at 1280 wide, a handheld's
  // usual width, Medium covers went from two columns beside a 242px gap to
  // three (`wallFit`, fs-input.js). Px handed to CSS, like every couch length;
  // at 1920 it is never set and the approved wall is what it always was.
  function fitWall() {
    const wall = stage.querySelector("#fs-wall");
    if (!wall) return;
    const cs = getComputedStyle(wall);
    const p = wallFit(stage.clientWidth, cardSize(pref("cardSize")).w,
      parseFloat(cs.columnGap) || 0, parseFloat(cs.paddingLeft) || 0);
    if (p == null) root.style.removeProperty("--fs-det-w");
    else root.style.setProperty("--fs-det-w", `${p}px`);
  }
  // Append up to `n` more of wallList's cards to the wall on stage; true while
  // some are still missing. Focus can outrun the frames (a held stick), so
  // paintWallFocus calls it with no limit before it looks a card up by index.
  function growWall(n = Infinity) {
    const wall = stage.querySelector("#fs-wall");
    if (!wall) return false;
    const have = wall.querySelectorAll(".fs-card").length;
    if (have >= wallList.length) return false;
    const next = wallList.slice(have, have + n);
    wall.insertAdjacentHTML("beforeend",
      next.map((g, k) => cardHTML(g, have + k === wallFocus)).join(""));
    wireCards([...wall.querySelectorAll(".fs-card")].slice(have));
    return have + next.length < wallList.length;
  }
  // C5/C7: open an arbitrary list of games as a wall titled `label` (from a shelf's
  // "Show all" or a collection card). B returns to Home.
  function openShelfAll(list, label) {
    wallList = dedupeGames(list || []);
    wallTitle = label || "";
    wallFocus = 0;
    openScreen({ kind: "wall", sub: true, keep: true });
    renderWall(true);
    renderActbar();
    blip("select");
  }
  function detailHTML(g) {
    if (!g) return "";
    const cs = controllerState(g);
    const genres = jsonList(g.genres).slice(0, 3).join(" · ");   // facts escapes once
    const facts = [year(g), g.developer, genres, ratingLabel(g), playtimeLabel(g),
      STATUS_LABEL[g.completion_status]].filter(Boolean).map(esc).join("&nbsp;·&nbsp;");
    return `
      ${g.logo_path ? `<img class="fs-det-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                    : `<h2 class="fs-det-title">${esc(g.title)}</h2>`}
      <span class="fs-ctrlpill ctrl-${cs}">${icon(cs === "none" ? "keyboard" : "gamepad", { size: 15 })} ${esc(controllerLabel(cs))}</span>
      ${g.favorite ? favChipHTML() : ""}
      <p class="fs-det-facts">${facts}</p>
      ${g.summary ? `<p class="fs-det-summary">${esc(g.summary)}</p>` : ""}
      <p class="fs-hero-hint">${glyText("select")} Open&nbsp;&nbsp;${glyText("x")} Details</p>`;
  }
  function cols() {
    const wall = stage.querySelector("#fs-wall");
    const cards = wall ? [...wall.querySelectorAll(".fs-card")] : [];
    if (cards.length < 2) return 1;
    // R2: offsetTop (LAYOUT position), NOT getBoundingClientRect — the focused
    // card's scale(1.09) shifts its visual top, which used to corrupt the column
    // count (the "go right does nothing, then jumps 4 right" wall-nav glitch).
    const top = cards[0].offsetTop;
    let n = 0;
    for (const c of cards) { if (c.offsetTop === top) n++; else break; }
    return Math.max(1, n);
  }
  function paintWallFocus() {
    if (wallFocus >= stage.querySelectorAll(".fs-card").length) growWall();
    const cards = stage.querySelectorAll(".fs-card");
    cards.forEach((c, i) => c.classList.toggle("focus", i === wallFocus));
    cards[wallFocus]?.scrollIntoView({ block: "nearest", behavior: scrollMode() });
    renderActbar();
    // R2/C9: the focus ring + scroll are instant; defer the detail-panel rebuild +
    // backdrop wash until focus settles so fast scrubbing stays smooth.
    clearTimeout(wallSettle);
    wallSettle = setTimeout(() => {
      if (!stageAt("wall")) return;
      const det = stage.querySelector("#fs-detail");
      if (det) det.innerHTML = detailHTML(stageGame());
      washBg(stageGame());
    }, 130);
  }

  function wireCards(cards = stage.querySelectorAll(".fs-card")) {
    for (const el of cards) {
      el.addEventListener("click", () => {
        // The exit prompt is the one layer that does not cover the stage, so a
        // card can be clicked while it is up: that is a "stay", not a click on
        // the screen underneath a live prompt.
        if (at("exit")) closeExitConfirm();
        if (el.dataset.showall) {                       // C5: "Show all" card
          const r = Number(el.closest(".fs-row")?.dataset.row);
          const s = shelves[r];
          if (s) { homePos = { row: r, col: s.games.length }; openShelfAll(s.full, s.label); }
          return;
        }
        if (el.dataset.coll != null) {                  // C7: collection card
          const r = Number(el.closest(".fs-row")?.dataset.row);
          const it = shelves[r]?.items?.[Number(el.dataset.coll)];
          if (it) { homePos = { row: r, col: Number(el.dataset.coll) }; openShelfAll(it.games, it.name); }
          return;
        }
        const id = Number(el.dataset.id);
        if (stageAt("home")) {
          for (let r = 0; r < shelves.length; r++) {
            const c = shelves[r].games.findIndex((g) => g.id === id);
            if (c >= 0) { homePos = { row: r, col: c }; break; }
          }
          paintHomeFocus();
        } else {
          wallFocus = wallList.findIndex((g) => g.id === id);
          paintWallFocus();
        }
        openOverlay();
      });
    }
  }

  // ---------- A: ACHIEVEMENTS on the TV -------------------------------------
  // The desktop screen is views/achievements.js. The ORDER is not re-derived
  // here: `achievementWall` / `wallTotals` are the same pure module that screen
  // imports, so "closest to finished" cannot come to mean two things — and games
  // with no list are left off entirely, because a screen of empty cards is the
  // failure mode of this page.
  //
  // Two zones, the pattern the search screen already uses (keyboard vs results):
  // orbit's own nine are library-wide, so they get their OWN row and are never
  // blended into a game's list; the games are a wall below. ↑ off the wall's top
  // row lands on the orbit row, ↓ comes back.
  let achProgress = null;               // /achievements/summary's `games` map
  async function loadAchievements() {
    if (achLoaded) return;
    achLoaded = true;
    const [summary, orbit] = await Promise.all([
      achievementsSummary().catch(() => ({})),
      getOrbitAchievements().catch(() => null),
    ]);
    if (!view.isConnected) return;
    achProgress = summary.games || {};
    achOrbit = orbit;
    // the STAGE, not the top: if the ☰ menu was opened while this loaded, the
    // list is on top and the screen under it stayed on "Counting…" for good (CO-12)
    if (stageAt("ach")) renderAch();
  }
  const orbitItems = () => achOrbit?.items || [];

  function renderAch() {
    achWall = achievementWall(all, achProgress || {});
    achTotals = wallTotals(achWall);
    if (achFocus >= achWall.length) achFocus = Math.max(0, achWall.length - 1);
    const orb = orbitItems();
    if (!orb.length) achZone = "wall";
    if (!achWall.length && orb.length) achZone = "orbit";
    const pct = achTotals.total
      ? Math.round((achTotals.unlocked / achTotals.total) * 100) : 0;
    stage.className = "fs-stage fs-achview";
    stage.innerHTML = achProgress === null
      ? `<div class="fs-empty">Counting what you've finished…</div>`
      : `<div class="fs-ach-scroll" id="fs-shelves">
        ${orb.length ? `<section class="fs-shelf fs-ach-sec">
          <h3>orbit's own <span>${achOrbit.unlocked} of ${achOrbit.total}</span></h3>
          <div class="fs-row fs-orbit-row" data-row="0">${orb.map((a, i) =>
            orbitTileHTML(a, achZone === "orbit" && i === orbitFocus)).join("")}</div>
        </section>` : ""}
        ${achWall.length ? `<section class="fs-shelf fs-ach-sec">
          <h3>Closest to finished <span>${achTotals.games} games ·
            ${achTotals.unlocked} of ${achTotals.total} unlocked ·
            ${achTotals.done} finished · ${pct}% overall</span></h3>
          <div class="fs-ach-wall" id="fs-ach-wall">${achWall.map((e, i) =>
            achCardHTML(e, achZone === "wall" && i === achFocus)).join("")}</div>
        </section>`
        : `<div class="fs-empty">No achievement list yet for any of your games —
             they load when you open a game's page.</div>`}
      </div>`;
    for (const el of stage.querySelectorAll("#fs-ach-wall .fs-card"))
      el.addEventListener("click", () => {
        achZone = "wall";
        achFocus = achWall.findIndex((e) => e.game.id === Number(el.dataset.id));
        paintAchFocus();
        openAchGame(achWall[achFocus]);
      });
    washBg(stageGame(), true);
    requestAnimationFrame(() => { if (stageAt("ach")) paintAchFocus(); });
    renderActbar();
  }

  // A game's card: the cover is the content, the progress is the frame. The bar
  // and its count sit IN the card (this screen's whole subject is the number),
  // the crown takes the top-left lane and the heart the top-right one.
  function achCardHTML(e, focused) {
    const g = e.game;
    return `<article class="fs-card fs-ach-card${focused ? " focus" : ""}"
        data-id="${g.id}">
      ${g.cover_path ? `<img loading="lazy" src="${mediaUrl(g.cover_path, WIDTHS.cover)}" alt="">`
                     : `<div class="ph"><span>${esc(g.title)}</span></div>`}
      <div class="fs-ach-shade"></div>
      ${e.done ? `<span class="fs-ach-crown">${icon("trophy", { size: 14 })}</span>` : ""}
      ${favBadgeHTML(g)}
      <div class="fs-ach-cap">
        <span class="fs-ach-ttl">${esc(g.title)}</span>
        <div class="fs-ach-bar"><i style="width:${e.pct}%"></i></div>
        <span class="fs-ach-num">${e.unlocked} of ${e.total} · ${e.pct}%</span>
      </div>
    </article>`;
  }
  function orbitTileHTML(a, focused) {
    const when = a.unlocked ? formatDate(a.unlocked_at) : null;
    return `<article class="fs-orbit-tile${a.unlocked ? "" : " locked"}${focused ? " focus" : ""}">
      <span class="fs-orbit-ic">${icon(a.icon || "trophy", { size: 22 })}</span>
      <div class="fs-orbit-txt">
        <b>${esc(a.name)}</b>
        <span>${esc(a.desc)}</span>
        <i>${when ? esc(when) : "Locked"}</i>
      </div>
    </article>`;
  }
  function achCols() {
    const wall = stage.querySelector("#fs-ach-wall");
    const cards = wall ? [...wall.querySelectorAll(".fs-card")] : [];
    if (cards.length < 2) return 1;
    const top = cards[0].offsetTop;   // LAYOUT position — the focus scale moves the visual one
    let n = 0;
    for (const c of cards) { if (c.offsetTop === top) n++; else break; }
    return Math.max(1, n);
  }
  function paintAchFocus() {
    stage.querySelectorAll("#fs-ach-wall .fs-card").forEach((c, i) =>
      c.classList.toggle("focus", achZone === "wall" && i === achFocus));
    const tiles = stage.querySelectorAll(".fs-orbit-tile");
    tiles.forEach((t, i) => t.classList.toggle("focus", achZone === "orbit" && i === orbitFocus));
    if (achZone === "orbit") {
      const row = stage.querySelector(".fs-orbit-row");
      centerCardInRow(row, tiles[orbitFocus]);
      scrollShelfIntoView(0);
    } else {
      stage.querySelectorAll("#fs-ach-wall .fs-card")[achFocus]
        ?.scrollIntoView({ block: "nearest", behavior: scrollMode() });
    }
    renderActbar();
    clearTimeout(wallSettle);
    wallSettle = setTimeout(() => { if (stageAt("ach")) washBg(stageGame()); }, 130);
  }

  // One game's list, opened from the wall. A grid of tiles big enough to read
  // from a sofa — name, what you did for it, and when.
  async function openAchGame(entry) {
    if (!entry) return;
    const g = entry.game;
    achItems = []; achItemFocus = 0;
    // One game's list sits ON the achievements wall — push, so B comes back to
    // it. The pushed entry is also the async guard below: if anything replaced
    // this screen while the fetch was in flight, it is no longer on the stack.
    const screen = stack.push({ kind: "achgame", game: g, note: "Loading the list…" });
    renderAchGame();
    blip("select");
    const data = await getAchievements(g.id).catch(() => ({}));
    if (!view.isConnected || stack.screen("achgame") !== screen) return;
    achItems = data.items || [];
    screen.note = achItems.length ? null : (data.reason || "No list for this game.");
    renderAchGame();
  }
  function renderAchGame() {
    const s = stack.screen("achgame");
    if (!s) return;
    const g = s.game, note = s.note;
    const got = achItems.filter((a) => a.unlocked).length;
    if (achItemFocus >= achItems.length) achItemFocus = Math.max(0, achItems.length - 1);
    stage.className = "fs-stage fs-achgame";
    stage.innerHTML = `
      <header class="fs-achg-head">
        ${g.logo_path ? `<img class="fs-achg-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                      : `<h2>${esc(g.title)}</h2>`}
        <p>${note ? esc(note) : `${got} of ${achItems.length} unlocked ·
          ${Math.round((got / achItems.length) * 100)}%`}</p>
      </header>
      <div class="fs-achg-grid" id="fs-achg-grid">${achItems.map((a, i) =>
        achItemHTML(a, i === achItemFocus)).join("")}</div>`;
    renderActbar();
    root.focus();
  }
  function achItemHTML(a, focused) {
    const when = a.unlocked ? formatDate(a.unlocked_at) : null;
    return `<article class="fs-achg-item${a.unlocked ? "" : " locked"}${focused ? " focus" : ""}">
      ${a.icon ? `<img class="fs-achg-ic" loading="lazy" src="${esc(a.icon)}" alt="">`
               : `<span class="fs-achg-ic noart">${icon("trophy", { size: 22 })}</span>`}
      <div class="fs-achg-txt">
        <b>${esc(a.name)}</b>
        <span>${esc(a.desc || (a.unlocked ? "Steam gives no description for this one."
          : "Hidden — Steam won't say what this one is until you unlock it."))}</span>
      </div>
      <span class="fs-achg-when">${when ? esc(when) : ""}</span>
    </article>`;
  }
  function achGameCols() {
    const grid = stage.querySelector("#fs-achg-grid");
    const tiles = grid ? [...grid.querySelectorAll(".fs-achg-item")] : [];
    if (tiles.length < 2) return 1;
    const top = tiles[0].offsetTop;
    let n = 0;
    for (const t of tiles) { if (t.offsetTop === top) n++; else break; }
    return Math.max(1, n);
  }
  function paintAchGameFocus() {
    const tiles = stage.querySelectorAll(".fs-achg-item");
    tiles.forEach((t, i) => t.classList.toggle("focus", i === achItemFocus));
    tiles[achItemFocus]?.scrollIntoView({ block: "nearest", behavior: scrollMode() });
  }
  function closeAchGame() {
    achItems = [];
    popStage();
    root.focus();
  }
  // Opened from the Quick menu (☰), not from a tab. It sits ON TOP of whichever
  // tab you were on — the same shape as the genre picker — so B puts you back
  // exactly where you were instead of on Home. `browse()` says both halves of
  // that at once: it replaces everything the tab was carrying (a game page, a
  // sub-wall, an open overlay) AND registers itself as a browse screen, so a
  // game page opened from here comes back to IT rather than to the tab.
  function openAchievements() {
    if (moreFocus) { moreFocus = false; renderTabs(); }
    hideLayers();
    stack.browse({ kind: "ach" });
    achItems = [];
    achZone = "wall"; achFocus = 0; orbitFocus = 0;
    renderAch();
    loadAchievements();
    blip("select");
    root.focus();
  }
  function closeAchievements() {
    popStage();
    renderActbar();
    root.focus();
  }

  // ---------- C: WISHLIST / STORE on the TV ---------------------------------
  // Shelves, not a wall: the same `.fs-shelf`/`.fs-row` components Home uses, so
  // the edge fade, the focus-lift reserve and the whole-card fit come with them
  // rather than being written a second time. A row with nothing in it is not
  // rendered at all.
  //
  // ONE button per action, and LT means the same thing it means on a game card:
  // "put this on / take this off my list". A opens the store page.
  async function loadStore() {
    if (storeLoaded) return;
    storeLoaded = true;
    await loadWishlistState();          // so ＋ starts as ✓ where it should
    const [wl, free, sale, soon] = await Promise.all([
      getWishlist().catch(() => []),
      getStoreFree().catch(() => ({})),
      getStoreOnsale(0).catch(() => ({ deals: [] })),
      getStoreUpcoming().catch(() => ({ upcoming: [] })),
    ]);
    if (!view.isConnected) return;
    storeRows = buildStoreRows(wl, free, sale, soon);
    storeReady = true;
    if (stageAt("store")) renderStore();          // the stage, not the top (CO-12)
  }
  // One shape for every card on this screen, so a single builder paints all four
  // rows and there is no second wishlist card to drift.
  function wishItem(it) {
    const price = it.last_price_cents != null
      ? `${it.last_price_cut ? `−${it.last_price_cut}% ` : ""}${fmtPrice(it.last_price_cents, it.currency)}`
      : null;
    return { kind: "wish", id: it.id, title: it.title, url: it.url,
      art: mediaUrl(it.cover_path, WIDTHS.cover) || null,
      cut: it.last_price_cut || 0, price, sale: !!it.last_price_cut,
      flag: it.tier === "someday" ? "Someday" : "★ Must",
      someday: it.tier === "someday",
      note: it.owned ? "In your library" : it.last_price_shop || null };
  }
  // "Free" IS the price on a free card. The first cut printed `was €17.99` in
  // the price slot, which reads as what it costs — the one number on the card
  // saying the wrong thing.
  const freeItem = (o) => ({ kind: "free", title: o.title, url: o.store_url,
    art: o.image || null, free: true, price: "Free", sale: true,
    note: [o.was ? `was ${o.was}` : null, freeCountdown(o.end) || null]
      .filter(Boolean).join(" · ") || null,
    owned: !!o.owned });
  const dealItem = (d) => ({ kind: "deal", title: d.name, url: d.store_url,
    art: d.image || null, cut: d.discount_percent || 0, sale: !!d.discount_percent,
    price: fmtPrice(d.final_price, d.currency) || null,
    note: d.original_price && d.discount_percent
      ? `was ${fmtPrice(d.original_price, d.currency)}` : null });
  const comingItem = (o) => ({ kind: "coming", title: o.name, url: o.store_url,
    art: o.image || null, note: o.release_date || "Coming soon" });

  // Card SHAPE follows the artwork, the same way couch Home alternates poster
  // and wide rows. A wishlist entry carries a portrait IGDB cover; everything
  // that comes from a store carries a 16:9 capsule, and `object-fit: cover` in
  // a 256×384 portrait box crops that to a middle slice — measured on real
  // rows, "SKYWARD REALMS: IRON TIDE" became "KYWARD REALM" and two dark
  // capsules rendered as black rectangles. Same family as round 17's stretched
  // logo: art has a shape, and the box has to be that shape.
  function buildStoreRows(wl, free, sale, soon) {
    const rows = [];
    const push = (label, items, wide) => {
      if (items.length) rows.push({ label, items, wide: !!wide });
    };
    push("Your wishlist", (wl || []).map(wishItem));
    push("Free to grab", [...(free.epic_now || []), ...(free.steam || []),
      ...(free.gog || [])].map(freeItem), true);
    push("On sale", (sale.deals || []).slice(0, 24).map(dealItem), true);
    push("Coming soon", (soon.upcoming || []).slice(0, 24).map(comingItem), true);
    return rows;
  }
  const storeFocused = () => storeRows[storePos.row]?.items[storePos.col] || null;
  // Is this card already on the wishlist? A wishlist card trivially is; a store
  // card asks the shared set in store-cards.js (the desktop's single source).
  const onWishlist = (it) => !!it && (it.kind === "wish" || alreadyWishlisted(it.title));

  function renderStore() {
    if (storePos.row >= storeRows.length) storePos = { row: 0, col: 0 };
    stage.className = "fs-stage fs-storeview";
    // Still fetching: shelves of placeholder cards in the real cards' own
    // classes and sizes, so the page holds its shape and the cards fill in
    // instead of the whole screen popping in under a line of text (stop 83).
    // `storeLoaded` flips when the fetch STARTS, so it can't tell "loading"
    // from "empty" — a re-render mid-fetch used to say "Nothing to show".
    if (!storeReady) {
      stage.innerHTML = storeSkeletonHTML();
      renderActbar();
      return;
    }
    // The first real paint fades in, card by card along each row — once;
    // a re-render after LT or a focus move must not replay it.
    const arrive = !storeArrived;
    storeArrived = true;
    stage.innerHTML = !storeRows.length
      ? `<div class="fs-empty">Nothing to show — add something to your wishlist, or check back when a sale is on.</div>`
      : `<div class="fs-shelves fs-store-shelves${arrive ? " arrive" : ""}" id="fs-shelves">${storeRows.map((r, ri) => `
          <div class="fs-shelf">
            <h3>${esc(r.label)}</h3>
            <div class="fs-row${r.wide ? " wide" : ""}" data-row="${ri}">${r.items.map((it, ci) =>
              storeCardHTML(it, ci, r.wide, ri === storePos.row && ci === storePos.col)).join("")}</div>
          </div>`).join("")}</div>`;
    // A store's capsule URL that 404s painted the browser's broken-image icon
    // on a TV-sized card. Fall back to the title placeholder an art-less card
    // already wears.
    for (const img of stage.querySelectorAll(".fs-wl-card > img"))
      img.addEventListener("error", () => {
        const ph = document.createElement("div");
        ph.className = "ph";
        ph.innerHTML = `<span>${esc(img.closest(".fs-wl-card")
          ?.querySelector(".fs-wl-ttl")?.textContent ?? "")}</span>`;
        img.replaceWith(ph);
      }, { once: true });
    for (const el of stage.querySelectorAll(".fs-wl-card"))
      el.addEventListener("click", () => {
        storePos = { row: Number(el.closest(".fs-row").dataset.row),
                     col: Number(el.dataset.col) };
        paintStoreFocus();
        openStoreItem();
      });
    scrollShelfIntoView(storePos.row);
    washImage(storeFocused()?.art || null, true);
    renderActbar();
  }
  function storeSkeletonHTML() {
    const shelf = (n, wide) => `
      <div class="fs-shelf">
        <h3><span class="skel fs-skel-h"></span></h3>
        <div class="fs-row${wide ? " wide" : ""}">${Array.from({ length: n }, (_, i) =>
          `<article class="fs-card fs-wl-card${wide ? " wide" : ""} fs-skel" style="--i:${i}"
             aria-hidden="true"><div class="skel"></div></article>`).join("")}</div>
      </div>`;
    return `<div class="fs-shelves fs-store-shelves fs-store-loading">${
      shelf(9, false)}${shelf(6, true)}${shelf(6, true)}</div>`;
  }
  // The worst-case card carries all four of them at once: a cut badge top-left,
  // a flag top-right, and — in ONE flex row, so they cannot land on each other —
  // a price and a note. The price is `flex: none`: a number is never the thing
  // that gets ellipsised (half a price is a WRONG price); the title yields.
  function storeCardHTML(it, ci, wide, focused) {
    const flag = it.kind === "wish" ? it.flag
      : onWishlist(it) ? "✓ Wishlisted" : "";
    return `<article class="fs-card fs-wl-card${wide ? " wide" : ""}${focused ? " focus" : ""}"
        data-col="${ci}" style="--i:${Math.min(ci, 8)}">
      ${it.art ? `<img loading="lazy" src="${esc(it.art)}" alt="">`
               : `<div class="ph"><span>${esc(it.title)}</span></div>`}
      <div class="fs-wl-shade"></div>
      ${it.free ? `<span class="fs-wl-cut fs-wl-free">FREE</span>`
        : it.cut ? `<span class="fs-wl-cut">−${it.cut}%</span>` : ""}
      ${flag ? `<span class="fs-wl-flag${it.someday ? " someday" : ""}">${esc(flag)}</span>` : ""}
      <div class="fs-wl-cap">
        <span class="fs-wl-ttl">${esc(it.title)}</span>
        <div class="fs-wl-meta">
          ${it.price ? `<b class="fs-wl-price${it.sale ? " on-sale" : ""}">${esc(it.price)}</b>` : ""}
          ${it.note ? `<span class="fs-wl-note">${esc(it.note)}</span>` : ""}
        </div>
      </div>
    </article>`;
  }
  function paintStoreFocus() {
    stage.querySelectorAll(".fs-wl-card.focus").forEach((el) => el.classList.remove("focus"));
    const row = stage.querySelector(`.fs-row[data-row="${storePos.row}"]`);
    const card = row?.children[storePos.col];
    if (card) { card.classList.add("focus"); centerCardInRow(row, card); }
    scrollShelfIntoView(storePos.row);
    renderActbar();
    clearTimeout(wallSettle);
    wallSettle = setTimeout(() => {
      if (stageAt("store")) washImage(storeFocused()?.art || null);
    }, 150);
  }
  function openStoreItem() {
    const it = storeFocused();
    if (!it || !it.url) return;
    blip("select");
    openExternal(it.url).catch((err) => couchError("Couldn't open the store page", err));
  }
  // LT on this screen: add a store card to the wishlist, or take a wishlist card
  // off it. Same field, same rows, same endpoints the desktop wishlist writes.
  async function toggleWishlist() {
    const it = storeFocused();
    if (!it || favBusy) return;
    if (it.kind === "wish") { confirmUnwish(it); return; }
    if (onWishlist(it)) { blip("back"); return; }
    favBusy = true;
    try {
      await addWishlistItem({ title: it.title, url: it.url, cover_url: it.art });
      await loadWishlistState();
      blip("select");
      renderStore();
    } catch (err) { couchError("Couldn't add it to your wishlist", err); }
    finally { favBusy = false; }
  }
  // Destructive, so it asks first — through the couch's OWN list overlay, which
  // the pad can drive. A desktop modal cannot be reached from here: `.overlay`
  // is the stacking ladder's --z-modal (150) and `.fs2` is 500, so it would open
  // *underneath* couch mode (errors go to a toast instead: couchError).
  function confirmUnwish(it) {
    listTitle = `Remove "${it.title}" from your wishlist?`;
    listFocus = 1;
    listItems = [
      { label: "Remove it", do: async () => {
        closeList();
        try {
          await deleteWishlistItem(it.id);
          await loadWishlistState();
          const wl = await getWishlist().catch(() => []);
          const rest = storeRows.filter((r) => r.label !== "Your wishlist");
          const wish = (wl || []).map(wishItem);
          storeRows = wish.length ? [{ label: "Your wishlist", items: wish }, ...rest] : rest;
          storePos = { row: 0, col: 0 };
          renderStore();
        } catch (err) { couchError("Couldn't take it off your wishlist", err); }
      } },
      { label: "Keep it", do: () => closeList() },
    ];
    stack.push({ kind: "list", layer: true });
    renderList();
  }

  // ---------- OVERLAY (immersive game detail) ----------
  function openOverlay() {
    if (moreFocus) { moreFocus = false; renderTabs(); }
    const g = focusedGame();
    if (!g) return;
    // A layer: it paints over the stage rather than replacing it, so the screen
    // it was opened from is still there and IS what B returns to. (Remembering
    // that in a variable left a search-opened overlay closing into a phantom
    // home/wall — dead arrows, and the next B popped the exit prompt.)
    stack.push({ kind: "overlay", game: g, layer: true });
    const art = artOf(g);
    const cs = controllerState(g);
    const genres = jsonList(g.genres).slice(0, 3).join(", ");
    const facts = [year(g), g.developer, genres, ratingLabel(g), playtimeLabel(g),
      isMultiplayer(g) ? "Multiplayer" : null, STATUS_LABEL[g.completion_status]].filter(Boolean);
    let ov = view.querySelector("#fs-overlay");
    if (!ov) { ov = document.createElement("div"); ov.id = "fs-overlay"; ov.className = "fs-overlay"; root.appendChild(ov); }
    // C2: the trailer (or key-art fallback) fills the screen; title/badges/facts
    // and the Play/Details actions collapse into a slim gradient bar at the bottom.
    // The overlay covers the action bar, so by touch it had no way back at all
    // (r35): `.fs-ov-back`, top-left, is drawn only in `.touch` — a pad has B.
    ov.innerHTML = `
      <div class="fs-ov-bg"${art ? ` style="background-image:url('${cssUrl(art)}')"` : ""}></div>
      <div class="fs-ov-grad"></div>
      <div class="fs-ov-bar">
        <div class="fs-ov-bar-main">
          ${g.logo_path ? `<img class="fs-ov-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                        : `<h1>${esc(g.title)}</h1>`}
          <div class="fs-ov-bar-meta">
            <span class="fs-ctrlpill ctrl-${cs}">${icon(cs === "none" ? "keyboard" : "gamepad", { size: 16 })} ${esc(controllerLabel(cs))}</span>
            ${g.favorite ? favChipHTML() : ""}
            ${g.installed ? "" : `<span class="fs-hero-ni">Not installed</span>`}
          </div>
          <p class="fs-ov-facts">${facts.map(esc).join("&nbsp;·&nbsp;")}</p>
        </div>
        <div class="fs-ov-actions">
          <button class="fs-ov-play" ${g.installed ? "" : "disabled"}>
            ${icon("play", { fill: true })} ${g.installed ? "Play" : "Not installed"} ${glyKbd("select")}</button>
          <button class="fs-ov-more">${icon("more")} Details ${glyKbd("x")}</button>
        </div>
      </div>
      <button class="fs-ov-back">${icon("back", { size: 17 })} Back ${glyKbd("back")}</button>`;
    ov.hidden = false;
    // bind by class, not id — the nav's genre "More▾" button already owns id="fs-more"
    ov.querySelector(".fs-ov-play")?.addEventListener("click", playFocused);
    ov.querySelector(".fs-ov-more")?.addEventListener("click", () => openCouchDetail(g));
    ov.querySelector(".fs-ov-back")?.addEventListener("click", () => onBack());
    mountTrailer(ov, g, ov.querySelector(".fs-ov-grad"), true);   // trailer + Y mute hint
    renderActbar();
  }
  function closeOverlay() {
    const ov = view.querySelector("#fs-overlay");
    if (ov) { ov.hidden = true; ov.querySelector(".fs-trailer")?.remove(); }
    clearTimeout(trailerTimer);
    stack.drop("overlay");
    renderActbar();
    root.focus();
  }
  async function playFocused() {
    const g = detailGame() || overlayGame() || focusedGame();
    if (!g || !g.installed) return;
    try { await launchGame(g.id); } catch (err) { couchError("Couldn't start the game", err); }
  }

  // ---------- B: favourite with the pad (LT / L2, or `f` on a keyboard) ------
  // ONE heart, ONE list. This writes the same `favorite` field through the same
  // PATCH the desktop poster's heart uses, so the Favorites tab, the library
  // wall and the sidebar count all agree without a second code path.
  //
  // The objects in `allGames`, `all`, `shelves`, `wallList` and `achWall` are
  // the SAME objects — those lists are filtered views, not copies — so flipping
  // the field once is enough for every screen that reads it.
  let favBusy = false;
  const favChipHTML = () =>
    `<span class="fs-fav-chip">${icon("heart", { fill: true, size: 14 })} Favorite</span>`;

  async function toggleFavorite() {
    if (at("store")) { toggleWishlist(); return; }        // same button, this screen's list
    const g = focusedGame();
    if (!g || g._coll || favBusy) return;
    favBusy = true;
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
    } finally { favBusy = false; }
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

  // ---------- D: what couch mode opens on -----------------------------------
  // The requested "resume row" already exists and was already approved:
  // "Continue playing" is the FIRST row of couch Home, every game with any play
  // history, newest first. Building a second one would be the same idea
  // implemented twice — this codebase's most expensive recurring defect.
  //
  // What did NOT exist is landing on it. Couch restored the last TAB and always
  // reset focus to the first card of the first row, so leaving from the Library
  // wall meant coming back to a wall of covers. `couch.openOn` = "resume"
  // (default) lands on the game you last played; "lasttab" is the old behaviour.
  // It changes where you land, so it is a setting — Quick menu and Settings.
  const openOnPref = () => pref("openOn");
  // The last thing you played, account-synced history included (game-signals is
  // the only place that question is answered).
  function lastPlayedGame() {
    let best = null;
    for (const g of all) {
      const t = lastPlayedMax(g);
      if (t && (!best || t > lastPlayedMax(best))) best = g;
    }
    return best;
  }
  // Put the home focus on a specific game (wherever it sits in the shelves).
  function focusHomeGame(g) {
    if (!g) return false;
    for (let r = 0; r < shelves.length; r++) {
      const c = (shelves[r].games || []).findIndex((x) => x.id === g.id);
      if (c >= 0) {
        homePos = { row: r, col: c };
        paintHomeFocus();
        refreshHero();
        washBg(g, true);
        return true;
      }
    }
    return false;
  }

  // ---------- DETAIL (full game page, IN couch — no jump to desktop) ----------
  function playActions(g) { try { return JSON.parse(g.play_actions || "[]"); } catch { return []; } }

  function openCouchDetail(g) {
    if (moreFocus) { moreFocus = false; renderTabs(); }
    if (!g) return;
    // The game page COVERS the browse view, so everything that was stacked on
    // it — an overlay, a game's achievement list, a sub-wall, search — is gone
    // with the stage it was painted on. B lands on the browse screen underneath
    // (the tab, or the achievements wall when that is what you were browsing).
    openScreen({ kind: "detail", game: g });
    achItems = [];
    detailPos = { row: 0, col: 0 };
    paintDetail(g);
  }

  function paintDetail(g) {
    const art = artOf(g);
    const cs = controllerState(g);
    // a studio that publishes its own game was printed twice ("Lantern Forge
    // Games · Lantern Forge Games")
    const facts = [year(g), g.developer, g.publisher !== g.developer ? g.publisher : null,
      jsonList(g.genres).slice(0, 4).join(", "), ratingLabel(g), playtimeLabel(g),
      isMultiplayer(g) ? "Multiplayer" : null,
      STATUS_LABEL[g.completion_status]].filter(Boolean);
    const acts = playActions(g);
    stage.className = "fs-stage fs-detailview";
    stage.innerHTML = `
      <div class="fs-dp" id="fs-dp">
        <div class="fs-dp-hero">
          <div class="fs-dp-art" id="fs-dp-art"${art ? ` style="background-image:url('${cssUrl(art)}')"` : ""}></div>
          <div class="fs-dp-shade"></div>
          <div class="fs-dp-head">
            ${g.logo_path ? `<img class="fs-dp-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                          : `<h1 class="fs-dp-title">${esc(g.title)}</h1>`}
            <span class="fs-ctrlpill ctrl-${cs}">${icon(cs === "none" ? "keyboard" : "gamepad", { size: 17 })} ${esc(controllerLabel(cs))}</span>
            ${g.favorite ? favChipHTML() : ""}
            <p class="fs-dp-facts">${facts.map(esc).join("&nbsp;·&nbsp;")}</p>
            <div class="fs-dp-actions" id="fs-dp-actions">
              <button class="fs-dp-btn fs-dp-play" data-act="play" ${g.installed ? "" : "disabled"}>
                ${icon("play", { fill: true })} ${g.installed ? "Play" : "Not installed"}</button>
              ${acts.map((a, i) => `<button class="fs-dp-btn" data-act="${i}">${icon("play")} ${esc(a.name)}</button>`).join("")}
            </div>
          </div>
        </div>
        <div class="fs-dp-body">
          ${g.summary ? `<p class="fs-dp-summary">${esc(g.summary)}</p>` : ""}
          <div id="fs-dp-extras" class="fs-dp-extras"></div>
        </div>
      </div>`;
    bindDetailActions();
    paintDetailFocus();
    washBg(g, true);          // initial render — paint the backdrop immediately
    mountTrailer(stage.querySelector(".fs-dp-hero"), g, stage.querySelector(".fs-dp-shade"), true);
    loadDetailExtras(g);
    renderActbar();
    root.focus();
  }

  function bindDetailActions() {
    for (const b of stage.querySelectorAll(".fs-dp-btn")) {
      b.addEventListener("click", () => {
        const a = b.dataset.act;
        if (a === "play") return playFocused();
        launchGame(detailGame().id, Number(a))
          .catch((err) => couchError("Couldn't start the game", err));
      });
    }
  }
  // Focusable rows on the detail page: the action buttons, then (once loaded)
  // the screenshot row, then the DLC row. Navigated as a stack of rows so the
  // controller can reach + activate the thumbnails (moveShelfFocus, like Home).
  function detailRows() {
    const rows = [];
    const grab = (sel) => [...stage.querySelectorAll(sel)];
    const btns = grab(".fs-dp-actions .fs-dp-btn"); if (btns.length) rows.push(btns);
    const shots = grab(".fs-dp-shot"); if (shots.length) rows.push(shots);
    const dlc = grab(".fs-dp-dlc"); if (dlc.length) rows.push(dlc);
    return rows;
  }
  function paintDetailFocus() {
    const rows = detailRows();
    if (!rows.length) return;
    if (detailPos.row >= rows.length) detailPos.row = rows.length - 1;
    if (detailPos.col >= rows[detailPos.row].length) detailPos.col = rows[detailPos.row].length - 1;
    stage.querySelectorAll(".fs-dp-foc").forEach((e) => e.classList.remove("fs-dp-foc"));
    const el = rows[detailPos.row][detailPos.col];
    if (!el) return;
    el.classList.add("fs-dp-foc");
    // C3: scroll the focused thumb's OWN strip horizontally (never the page —
    // scrollIntoView({inline:center}) used to scroll the whole couch view right).
    const strip = el.closest(".fs-dp-shots");
    if (strip) strip.scrollTo({ left: Math.max(0, el.offsetLeft - (strip.clientWidth - el.clientWidth) / 2), behavior: scrollMode() });
    el.scrollIntoView({ block: "nearest", behavior: scrollMode() });   // vertical only
  }
  function activateDetail() {
    const rows = detailRows();
    const el = rows[detailPos.row]?.[detailPos.col];
    if (!el) return;
    if (el.dataset.shot) openShot(el.dataset.shot);
    else if (el.dataset.url) openExternal(el.dataset.url).catch(() => {});
    else el.click();   // an action button
  }

  // Async extras (screenshots / reviews / Metacritic / achievements / HLTB / DLC),
  // same endpoints the desktop game page uses; injected when they resolve.
  async function loadDetailExtras(g) {
    const box = stage.querySelector("#fs-dp-extras");
    if (!box) return;
    const [extras, ach, hltb, dlc] = await Promise.all([
      getStoreExtras(g.id).catch(() => ({})),
      getAchievements(g.id).catch(() => ({})),
      getHltb(g.id).catch(() => ({})),
      getDlc(g.id).catch(() => []),
    ]);
    if (!box.isConnected || detailGame()?.id !== g.id) return;
    let html = "";
    const chips = [];
    if (extras.players != null) chips.push(`${extras.players.toLocaleString()} playing now`);
    if (extras.review) chips.push(`${extras.review.percent}% ${esc(extras.review.desc || "")}`);
    if (extras.metacritic) chips.push(`Metacritic ${extras.metacritic}`);
    if (hltb && hltb.main_secs) chips.push(`~${Math.round(hltb.main_secs / 3600)}h to beat`);
    if (chips.length) html += `<div class="fs-dp-chips">${chips.map((c) => `<span>${esc(c)}</span>`).join("")}</div>`;
    if (ach && ach.total) {
      const pct = Math.round((ach.unlocked / ach.total) * 100);
      html += `<div class="fs-dp-sec"><h3>Achievements — ${ach.unlocked}/${ach.total}</h3>
        <div class="fs-dp-achbar"><span style="width:${pct}%"></span></div></div>`;
    }
    const shots = extras.screenshots || [];
    if (shots.length) html += `<div class="fs-dp-sec"><h3>Screenshots</h3>
      <div class="fs-dp-shots">${shots.slice(0, 12).map((s) =>
        `<img class="fs-dp-shot" loading="lazy" src="${esc(s)}" data-shot="${esc(s)}" alt="">`).join("")}</div></div>`;
    // C4: a dedicated DLC & Expansions row — each card opens its store page (or
    // the game's store page as a fallback). Cover-art tile, or a text tile if no art.
    if (dlc && dlc.length) html += `<div class="fs-dp-sec"><h3>DLC &amp; Expansions</h3>
      <div class="fs-dp-shots">${dlc.slice(0, 12).map((d) => {
        const url = d.url || g.store_url || "";
        return d.cover
          ? `<img class="fs-dp-dlc" loading="lazy" src="${esc(d.cover)}" data-url="${esc(url)}"
               alt="${esc(d.name || "")}">`
          : `<div class="fs-dp-dlc fs-dp-dlc-text" data-url="${esc(url)}" data-tip="${esc(d.name || "")}"><span>${esc(d.name || "DLC")}</span></div>`;
      }).join("")}</div></div>`;
    box.innerHTML = html;
    // mouse: click a screenshot → lightbox; a DLC → its store page
    for (const im of box.querySelectorAll(".fs-dp-shot"))
      im.addEventListener("click", () => openShot(im.dataset.shot));
    for (const im of box.querySelectorAll(".fs-dp-dlc"))
      im.addEventListener("click", () => im.dataset.url && openExternal(im.dataset.url).catch(() => {}));
    paintDetailFocus();
  }

  function openShot(src) {
    if (!src) return;
    let lb = view.querySelector("#fs-shotbox");
    if (!lb) { lb = document.createElement("div"); lb.id = "fs-shotbox"; lb.className = "fs-shotbox"; root.appendChild(lb); }
    lb.innerHTML = `<img src="${esc(src)}" alt="">`;
    lb.hidden = false;
    stack.push({ kind: "shot", layer: true });
    lb.onclick = closeShot;
    renderActbar(); root.focus();
  }
  function closeShot() {
    const lb = view.querySelector("#fs-shotbox");
    if (lb) lb.hidden = true;
    stack.drop("shot");
    renderActbar(); root.focus();
  }

  function closeDetail() {
    clearTimeout(trailerTimer);
    popStage();
    renderActbar();
    root.focus();
  }

  // ---------- SEARCH (on-screen keyboard) ----------
  // C11: a clean, strictly-aligned grid keyboard with a letters page + a symbols
  // page. Function row toggles the page + space/⌫/done. Controller shortcuts:
  // A type · X ⌫ · Y space · RT symbols · B close.
  const KB_LETTERS = [
    "qwertyuiop".split(""),
    "asdfghjkl".split(""),
    "zxcvbnm".split(""),
    ["#+=", "space", "⌫", "done"],
  ];
  const KB_SYMBOLS = [
    "1234567890".split(""),
    "-/:;()&@\"".split(""),
    ".,?!'+#%".split(""),
    ["abc", "space", "⌫", "done"],
  ];
  const KB = () => (kbPage === "symbols" ? KB_SYMBOLS : KB_LETTERS);
  const KB_FN = new Set(["space", "⌫", "done", "#+=", "abc"]);
  const kbLabel = (k) => k === "space" ? "Space" : k === "done" ? "Done" : k;
  function toggleKbPage() { kbPage = kbPage === "symbols" ? "letters" : "symbols"; renderSearch(); }
  function openSearch() {
    if (moreFocus) { moreFocus = false; renderTabs(); }
    openScreen({ kind: "search" });
    kbPage = "letters"; kbPos = { row: 0, col: 0 };
    searchZone = "keyboard"; resPos = 0;
    renderSearch();
    root.focus();
  }
  function searchResults() {
    return query.trim() ? searchGames(all, query.trim()).list.slice(0, 40) : [];
  }
  // The result cards are sized to sit above the on-screen keyboard (176×264
  // fits two rows at 1920×1080). On a 1280×720 TV the space above the
  // keyboard is ~230px, and the cards — focus ring included — were cut in half
  // by it. So the card takes what the row has, in px (never a ratio, iron
  // rule 1); unset, the stylesheet's 176×264 stands, as at 1080.
  function fitSearch() {
    const box = stage.querySelector("#fs-search-results");
    if (!box) return;
    const cs = getComputedStyle(box);
    const room = box.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    const h = Math.floor(Math.min(264, room));
    if (h < 264 && h > 60) {
      root.style.setProperty("--fs-res-h", `${h}px`);
      root.style.setProperty("--fs-res-w", `${Math.round(h * 2 / 3)}px`);
    } else {
      root.style.removeProperty("--fs-res-h");
      root.style.removeProperty("--fs-res-w");
    }
  }
  function renderSearch() {
    const res = searchResults();
    if (resPos >= res.length) resPos = Math.max(0, res.length - 1);
    stage.className = "fs-stage fs-searchview";
    stage.innerHTML = `
      <div class="fs-search-top">
        <div class="fs-search-box">${icon("search", { size: 20 })}<span>${esc(query) || '<i>Type to search…</i>'}</span></div>
        <div class="fs-search-results" id="fs-search-results">${res.length
          ? res.slice(0, 30).map((g, i) => cardHTML(g, searchZone === "results" && i === resPos)).join("")
          : (query.trim() ? `<div class="fs-empty">No matches.</div>` : "")}</div>
      </div>
      <div class="fs-keyboard" id="fs-keyboard">${KB().map((row, r) => `
        <div class="fs-kbrow" data-row="${r}">${row.map((k, c) =>
          `<button class="fs-key${KB_FN.has(k) ? " fn" : ""}${k === "space" ? " space" : ""}${searchZone === "keyboard" && r === kbPos.row && c === kbPos.col ? " focus" : ""}"
             data-r="${r}" data-c="${c}">${esc(kbLabel(k))}</button>`).join("")}</div>`).join("")}</div>`;
    fitSearch();
    for (const b of stage.querySelectorAll(".fs-key"))
      b.addEventListener("click", () => { searchZone = "keyboard"; kbPos = { row: Number(b.dataset.r), col: Number(b.dataset.c) }; pressKey(); });
    // R3: results are clickable too (and reachable by ↑ from the keyboard)
    // a click puts the focus ON the result first, as ↑ + A would — only a
    // result in the results zone is a game a press can act on (CO-08)
    [...stage.querySelectorAll("#fs-search-results .fs-card")].forEach((el, i) =>
      el.addEventListener("click", () => { searchZone = "results"; resPos = i; openSearchResult(); }));
    if (searchZone === "results")
      stage.querySelector("#fs-search-results .fs-card.focus")?.scrollIntoView({ block: "nearest", behavior: scrollMode() });
    renderActbar();
  }
  function resCols() {
    const cards = [...stage.querySelectorAll("#fs-search-results .fs-card")];
    if (cards.length < 2) return 1;
    const top = cards[0].offsetTop; let n = 0;
    for (const c of cards) { if (c.offsetTop === top) n++; else break; }
    return Math.max(1, n);
  }
  // The overlay is a LAYER, so search stays on the stack under it and is what
  // B returns to. (It used to "prime" `wallList`/`wallFocus` with the results
  // first, for an X→detail path that reads the overlay's own game anyway — and
  // that threw away the focus of the wall you had searched FROM, CO-11.)
  function openSearchResult() {
    if (searchResults()[resPos]) openOverlay();
  }
  function pressKey() {
    const k = KB()[kbPos.row]?.[kbPos.col];
    if (k == null) return;
    if (k === "⌫") query = query.slice(0, -1);
    else if (k === "space") query += " ";
    else if (k === "#+=" || k === "abc") { toggleKbPage(); return; }
    else if (k === "done") { const r = searchResults(); if (r.length) { enterSearchWall(r); return; } }
    else query += k;
    searchZone = "keyboard"; resPos = 0;   // typing keeps you on the keyboard
    blip("move");
    renderSearch();
  }
  // "Done" turns the results into a wall, replacing search's stage — the SAME
  // wall renderer, not a second one written out beside it — and a titled
  // sub-wall like "Show all": B takes it down and shows what it was opened
  // over. As a bare `{kind: "wall"}` it looked like a tab's own wall, so B
  // "went Home" from the Library tab and the "Search: …" title never painted
  // (CO-03). The wall it covers keeps its focus on its own entry.
  function enterSearchWall(res) {
    const base = stack.screen("wall");
    if (base && base.browse) base.focus = wallFocus;
    wallList = res; wallFocus = 0; wallTitle = `Search: ${query.trim()}`;
    openScreen({ kind: "wall", sub: true, keep: true });
    renderWall(true);
    renderActbar();
  }

  // ---------- LIST overlay (Quick menu) ----------
  function openMenu() {
    if (moreFocus) { moreFocus = false; renderTabs(); }
    if (at("list")) { closeList(); return; }   // toggle
    // the mouse can reach Menu past the exit prompt; choosing something else
    // is a "stay", and the prompt must not float over the menu
    if (at("exit")) closeExitConfirm();
    // The game the menu was opened ABOUT rides on the menu's own entry (like
    // the detail/overlay screens keep theirs), asked for BEFORE the push: once
    // the list is on top, focusedGame() only answers for an overlay.
    const game = focusedGame();
    listTitle = "Quick menu"; listFocus = 0;
    stack.push({ kind: "list", layer: true, game });
    buildMenuItems();
    renderList();
  }
  const menuGame = () => stack.screen("list")?.game || null;
  function buildMenuItems() {
    const soundOn = pref("sounds");
    const hideKbd = pref("hideNoController");
    listItems = [
      { label: "Back to library (desktop)", do: () => exit() },
      // A round-19 note: the achievements screen belongs in this menu, not in
      // the tab row beside the genres.
      { label: "Achievements", do: () => openAchievements() },
      // The wallpaper review's catch, in its approved words: "Dragging needs a
      // mouse. Couch mode would get a simple 'set on screen 1 / 2' instead." A menu line,
      // not a button — the pad's map is full.
      ...(menuGame()?.background_path || menuGame()?.cover_path
        ? [{ label: `Set ${menuGame().title} as wallpaper…`,
             do: () => openWallpaperList(menuGame()) }] : []),
      ...(browseableGenres().length
        ? [{ label: "Browse all genres…", do: () => openGenrePicker() }] : []),
      { label: `Hide keyboard-only games: ${hideKbd ? "On" : "Off"}`,
        // flip the SHARED couch.hideNoController key, re-filter the view live, then
        // rebuild + re-render the menu in place so it shows the new state.
        do: () => {
          setPref("hideNoController", !hideKbd, prefApi);
          applyKbdFilter();
          buildMenuItems();
          renderList();
        } },
      // "Yes make it a Setting in the Menu" (idea-couch-card-size). Cycles like
      // every other line here — one press per change, reachable from a
      // thumbstick — and re-applies the pixel values immediately so you SEE
      // the wall behind the menu change size as you press.
      { label: `Card size: ${CARD_SIZE_LABEL[pref("cardSize")] || "Medium"}`,
        do: () => {
          const order = Object.keys(CARD_SIZES);
          const at = order.indexOf(pref("cardSize"));
          setPref("cardSize", order[(at + 1) % order.length], prefApi);
          applyCardSize();
          if (stageAt("home")) fitHome();   // a bigger card leaves the hero less room
          buildMenuItems(); renderList();
        } },
      { label: `Navigation sounds: ${soundOn ? "On" : "Off"}`,
        // toggle + re-render IN PLACE (don't call openMenu — that would toggle the
        // whole menu closed); the menu stays open showing the new state.
        do: () => { setPref("sounds", !soundOn, prefApi); buildMenuItems(); renderList(); } },
      // D: it changes where you LAND, so it is yours to choose — here and in
      // Settings → Automation → Couch mode (the same setting, both surfaces).
      { label: `Open couch on: ${openOnPref() === "resume"
          ? "The last thing I played" : "The tab I left"}`,
        do: () => {
          setPref("openOn", openOnPref() === "resume" ? "lasttab" : "resume", prefApi);
          buildMenuItems(); renderList();
        } },
      // The idle slideshow had NO control anywhere in the app — it started
      // after 4 minutes and the only way to stop it was turning all animation
      // down. Both lines cycle rather
      // than opening a sub-menu: one press per change, from a thumbstick.
      { label: `Idle slideshow: ${IDLE_LABEL[String(pref("attractIdleMins"))]
          || `After ${pref("attractIdleMins")} min`}`,
        do: () => {
          const order = [4, 10, 30, 0];
          const at = order.indexOf(Number(pref("attractIdleMins")));
          setPref("attractIdleMins", order[(at + 1) % order.length], prefApi);
          buildMenuItems(); renderList();
        } },
      ...(Number(pref("attractIdleMins")) > 0 ? [{
        label: `Slideshow shows: ${POOL_LABEL[pref("attractPool")] || "Everything"}`,
        do: () => {
          const order = ["all", "favorites", "backlog"];
          const at = order.indexOf(pref("attractPool"));
          setPref("attractPool", order[(at + 1) % order.length], prefApi);
          buildMenuItems(); renderList();
        } }] : []),
      { label: "Close menu", do: () => closeList() },
    ];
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
    const verdict = (fit) => (fit?.soft ? `a little soft (${qualityPill(fit).text})` : "sharp");
    const many = data.screens.length > 1;
    listTitle = `Set ${g.title} as wallpaper`;
    listFocus = 0;
    listItems = [
      ...data.screens.map((s, i) => ({
        label: `On screen ${i + 1} · ${s.name}${s.primary ? " (main)" : ""} · ${verdict(s.fit)}`,
        do: () => setCouchWallpaper(g, s.id) })),
      ...(many ? [{
        label: `Across ${data.screens.length === 2 ? "both" : "all"} screens · ${
          verdict(data.screens.find((s) => s.span?.soft)?.span || data.screens[0].span)}`,
        do: () => setCouchWallpaper(g, "span") }] : []),
      ...(wallpaperUndo ? [{ label: "Put my old wallpaper back", do: async () => {
        closeList();
        try {
          await undoWallpaper();
          wallpaperUndo = false;
          showToast({ title: "Your old wallpaper is back", icon: "monitor" });
        } catch (err) { couchError("Couldn't put it back", err); }
      } }] : []),
      { label: "Back", do: () => {
        listTitle = "Quick menu"; listFocus = 0; buildMenuItems(); renderList(); } },
    ];
    renderList();
  }
  async function setCouchWallpaper(g, target) {
    closeList();
    try {
      const res = await setWallpaper(g.id, target);
      wallpaperUndo = true;
      showToast({ title: doneTitle(res.title, res.set), body: doneBody(res.set),
                  icon: "monitor" });
    } catch (err) { couchError("Couldn't set the wallpaper", err); }
  }

  function renderList() {
    let ov = view.querySelector("#fs-list");
    if (!ov) { ov = document.createElement("div"); ov.id = "fs-list"; ov.className = "fs-list-ov"; root.appendChild(ov); }
    ov.innerHTML = `<div class="fs-list-card"><h2>${esc(listTitle)}</h2>
      ${listItems.map((it, i) => `<button class="fs-list-item${i === listFocus ? " focus" : ""}" data-i="${i}">${esc(it.label)}</button>`).join("")}</div>`;
    ov.hidden = false;
    // a tap on the dim area around the card is "never mind" — B by touch (r35)
    ov.onclick = (e) => { if (e.target === ov) onBack(); };
    for (const b of ov.querySelectorAll(".fs-list-item"))
      b.addEventListener("click", () => { listFocus = Number(b.dataset.i); listItems[listFocus].do(); });
    ov.querySelector(".fs-list-item.focus")?.scrollIntoView({ block: "nearest" });
    renderActbar();
    root.focus();   // keep keys on the shell so Esc/B reliably closes the menu
  }
  function closeList() {
    const ov = view.querySelector("#fs-list");
    if (ov) ov.hidden = true;
    stack.drop("list");
    renderActbar();
    root.focus();
  }

  // ---------- genre overflow picker (reuses the controller-navigable list) ----
  const genreTab = (name) => ({ id: "genre:" + name, label: titleCase(name),
    filter: (g) => gameGenres(g).includes(name) });
  // C10: real genres + themes as a full-screen grid (NOT keywords — those are
  // hundreds of noisy Steam tags like "Pax West 2017" / "Steam Cloud").
  function allGenresByCount() {
    const counts = new Map();
    for (const g of allGames) {
      const terms = new Set();
      for (const f of ["genres", "themes"])
        for (const x of jsonList(g[f])) terms.add(String(x).toLowerCase());
      for (const x of terms) counts.set(x, (counts.get(x) || 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));   // [name, count]
  }
  function openGenrePicker() {
    if (moreFocus) { moreFocus = false; renderTabs(); }
    const pairs = allGenresByCount();
    if (!pairs.length) { closeList(); return; }
    genreChoices = pairs.map(([name]) => name);
    genrePos = 0;
    openScreen({ kind: "genres" });    // also dismisses the ☰ menu that opened it
    renderGenreGrid(new Map(pairs));
  }
  function renderGenreGrid(counts) {
    counts = counts || new Map(allGenresByCount());
    stage.className = "fs-stage fs-genres";
    stage.innerHTML = `<h2 class="fs-genre-head">Browse genres</h2>
      <div class="fs-genre-grid" id="fs-genre-grid">${genreChoices.map((name, i) =>
        `<button class="fs-genre-tile${i === genrePos ? " focus" : ""}" data-i="${i}">
          <span class="fs-genre-name">${esc(titleCase(name))}</span>
          <span class="fs-genre-count">${counts.get(name) || 0}</span></button>`).join("")}</div>`;
    for (const b of stage.querySelectorAll(".fs-genre-tile"))
      b.addEventListener("click", () => { genrePos = Number(b.dataset.i); pickGenre(genreChoices[genrePos]); });
    renderActbar(); root.focus();
  }
  function genreCols() {
    const grid = stage.querySelector("#fs-genre-grid");
    const tiles = grid ? [...grid.querySelectorAll(".fs-genre-tile")] : [];
    if (tiles.length < 2) return 1;
    // offsetTop (layout), NOT getBoundingClientRect — the focused tile's
    // translateY(-2px) would otherwise make it look like its own row (cols=1).
    const top = tiles[0].offsetTop; let n = 0;
    for (const t of tiles) { if (t.offsetTop === top) n++; else break; }
    return Math.max(1, n);
  }
  function paintGenreFocus() {
    const tiles = stage.querySelectorAll(".fs-genre-tile");
    tiles.forEach((t, i) => t.classList.toggle("focus", i === genrePos));
    tiles[genrePos]?.scrollIntoView({ block: "nearest" });
  }
  function closeGenres() {
    popStage();
    renderActbar(); root.focus();
  }
  function pickGenre(name) {
    switchTab(genreTabIndex(name));
  }
  // A genre picked from More gets ONE extra tab slot after the fixed tabs and
  // the top five, and the next pick replaces it. Every pick used to push a new
  // permanent tab — three picks, three more tabs on the ring for the session
  // (CO-17).
  const BASE_TABS = TABS.length;
  function genreTabIndex(name) {
    const idx = TABS.findIndex((t) => t.id === "genre:" + name);
    if (idx >= 0) return idx;
    TABS[BASE_TABS] = genreTab(name);
    return BASE_TABS;
  }

  // ---------- action bar (glyph hints) ----------
  // Every hint names a button, so every hint IS one (r35): a tap — or a click —
  // on "B Back" does exactly what B does, through the same handlers the pad
  // and the keyboard call. That is couch's touch Back on every screen whose
  // action bar is visible, and the only way a finger reaches LT's heart, X's
  // details or Start's menu. Drawn as plain hints until `.touch` styles them
  // as buttons, so the TV's approved row does not change by a pixel.
  const BAR_ACTS = {
    select: () => onSelect(), back: () => onBack(), x: () => onAux("x"),
    y: () => onAux("y"), fav: () => toggleFavorite(), menu: () => openMenu(),
    tabs: () => cycleNav(1), sym: () => { if (at("search")) toggleKbPage(); },
    up: () => onDir("up"),
  };
  view.querySelector("#fs-actbar").addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]");
    if (!b || bumpInput()) return;
    BAR_ACTS[b.dataset.act]?.();
    root.focus();   // keys stay on the shell, as after every couch click
  });
  function renderActbar() {
    const bar = view.querySelector("#fs-actbar");
    // `h(act, glyph, label)` is a hint that does BAR_ACTS[act] when tapped; a
    // hint with no act (↕↔ Navigate) is only a hint.
    const g = (act, m) => act
      ? `<button type="button" class="fs-act" data-act="${act}"><kbd class="fs-gly">${m}</kbd>`
      : `<span class="fs-act"><kbd class="fs-gly">${m}</kbd>`;
    const h = (act, m, label) => `${g(act, m)} ${label}${act ? "</button>" : "</span>"}`;
    let html;
    if (at("exit"))
      html = h("select", GLY.select, "Exit to desktop") + h("back", GLY.back, "Stay in couch");
    else if (at("shot"))
      html = h("back", GLY.back, "Close");
    else if (at("overlay"))
      html = h("select", GLY.select, "Play") + h("x", GLY.x, "Details")
        + h("y", GLY.y, trailerMuted ? "Unmute" : "Mute") + h("fav", GLY.fav, favLabel())
        + h("back", GLY.back, "Back");
    else if (at("detail"))
      html = h("select", GLY.select, "Select") + h(null, "↕↔", "Navigate")
        + h("y", GLY.y, trailerMuted ? "Unmute" : "Mute") + h("fav", GLY.fav, favLabel())
        + h("back", GLY.back, "Back") + h("menu", "☰", "Menu");
    else if (at("store"))
      html = h("select", GLY.select, "Open store page") + h("fav", GLY.fav, wishLabel())
        + h(null, "↕↔", "Browse") + h("back", GLY.back, "Home") + h("tabs", GLY.tabs, "Tabs")
        + h("menu", "☰", "Menu");
    else if (at("ach"))
      html = (achZone === "wall" ? h("select", GLY.select, "See the list") : "")
        + (focusedGame() ? h("fav", GLY.fav, favLabel()) : "")
        + h(null, "↕↔", "Navigate")
        + h("back", GLY.back, "Back") + h("tabs", GLY.tabs, "Tabs") + h("menu", "☰", "Menu");
    else if (at("achgame"))
      html = h(null, "↕↔", "Navigate") + h("back", GLY.back, "Back");
    else if (at("search"))
      html = searchZone === "results"
        ? h("select", GLY.select, "Open") + h(null, "↕↔", "Cards") + h("fav", GLY.fav, favLabel())
          + h("back", GLY.back, "Close")
        : h("select", GLY.select, "Type") + h("x", GLY.x, "⌫") + h("y", GLY.y, "Space")
          + h("sym", GLY.sym, "#+=") + h("up", "↑", "Results") + h("back", GLY.back, "Close");
    else if (at("genres"))
      html = h("select", GLY.select, "Pick") + h(null, "↕↔", "Navigate") + h("back", GLY.back, "Close");
    else if (at("list"))
      html = h("select", GLY.select, "Choose") + h("back", GLY.back, "Close");
    else if (moreFocus)
      html = h("select", GLY.select, "Browse genres") + h("tabs", GLY.tabs, "Tabs")
        + h("back", GLY.back, "Back");
    else {
      // Only name what a press will do HERE: on a "Show all" or a collection
      // card there is no game for X to open or LT to heart (CO-05/06). And B
      // goes back to what a sub-wall covers, Home from a tab, out from Home.
      const game = focusedGame();
      const open = stageAt("home") && isShowAllFocus() ? "Show all" : "Open";
      const back = at("home") ? "Exit" : stack.kinds().length > 1 ? "Back" : "Home";
      html = h("select", GLY.select, open)
        + (game ? h("x", GLY.x, "Details") + h("fav", GLY.fav, favLabel()) : "")
        + h("back", GLY.back, back)
        + h("tabs", GLY.tabs, "Tabs") + h("y", GLY.y, "Search") + h("menu", "☰", "Menu");
    }
    bar.innerHTML = html + `<span class="fs-act fs-padname">${pstyle === "ps" ? "PlayStation" : "Xbox"} pad</span>`;
  }
  // A pad-style change repaints every button name on screen at once: the
  // action bar is rebuilt, and everything outside it was tagged by glyKbd /
  // glyText with WHICH glyph it shows (CO-09).
  function repaintGlyphs() {
    for (const el of view.querySelectorAll("[data-gly]"))
      el.textContent = GLY[el.dataset.gly] ?? el.textContent;
    renderActbar();
  }
  // The hint row says what the button will DO next, not what the thing is —
  // "Favorite" on a game you haven't hearted, "Unfavorite" on one you have.
  function favLabel() {
    const g = focusedGame();
    return g && g.favorite ? "Unfavorite" : "Favorite";
  }
  function wishLabel() {
    const it = storeFocused();
    if (!it) return "Wishlist";
    if (it.kind === "wish") return "Remove from wishlist";
    return onWishlist(it) ? "On your wishlist" : "Add to wishlist";
  }

  // ---------- tab switch + teardown ----------
  function switchTab(i) {
    moreFocus = false;
    tabIdx = (i + TABS.length) % TABS.length;
    localStorage.setItem("couch.lastTab", TABS[tabIdx].id);   // resume here next time
    renderTabs();
    // A tab press replaces the stage outright: the sub-wall, the achievements
    // screen, a game page, an open overlay — all gone, in one line, instead of
    // the six hand-written "clear this too"s that used to drift apart.
    tabScreen({ kind: tabMode() });
    achItems = [];
    if (at("home")) { homePos = { row: 0, col: 0 }; renderHome(); }
    else if (at("store")) { storePos = { row: 0, col: 0 }; renderStore(); loadStore(); }
    else { wallFocus = 0; renderWall(); }
    renderActbar();
    blip("move");
  }
  function teardown() {
    window.removeEventListener("hashchange", onHashLeave);
    window.removeEventListener("resize", applyCouchScale);
    for (const p of ["zoom", "--zvh", "--zvw"]) deskRoot.style.removeProperty(p);
    cancelAnimationFrame(gpRaf);
    clearInterval(clockTimer);
    clearInterval(battTimer);
    clearInterval(attractTimer);
    dismissAttract();
    clearTimeout(trailerTimer);
    clearTimeout(washTimer);
    clearTimeout(homeSettle);
    clearTimeout(wallSettle);
    removeExitPrompt();
    fitWatch.disconnect();
    clearArtAccent(root);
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
  window.addEventListener("hashchange", onHashLeave);
  // Couch first renders at the desktop window's size and THEN goes fullscreen,
  // and a TV can change what it reports; the tab row and Home's hero are
  // measured, so they are measured again whenever the shell's size changes.
  // An observer on `.fs2` itself, not a window listener (one per visit would
  // stack), and teardown() disconnects it.
  const fitWatch = new ResizeObserver(() => {
    if (!view.isConnected) return;
    fitTabs();
    if (stageAt("home")) fitHome();
    if (stageAt("search")) fitSearch();
    if (stageAt("wall")) fitWall();
  });
  fitWatch.observe(root);
  function exit() {
    teardown();
    location.hash = "#/";
    // R5: tell app.js we left couch so it re-arms the controller offer (with a
    // cooldown) — the pad shouldn't feel "dead" on the desktop after exiting.
    window.dispatchEvent(new Event("couch-exited"));
  }

  // Exit confirmation — a dismissible "Exit couch mode?" prompt. CRITICAL (R5.1):
  // this is driven by the ONE shared gamepad poll below (via onBack/onSelect), NOT
  // its own rAF loop. The old design ran a second poll with its own gpPrev; a
  // rAF-ordering race let the B that cancelled the dialog ALSO read as a fresh
  // "back" in the shell poll and immediately re-open it ("decline re-prompts").
  // One edge-detector ⇒ one B-press is exactly one transition, no re-prompt.
  //
  // It is a LAYER on the stage stack, so it lives inside `.fs2` and goes the
  // way every layer goes: `hideLayers()` takes it down with the rest when a
  // screen replaces the stage. It used to be a <body> child that only its own
  // two buttons removed — a tab press (keyboard Tab, a mouse click on a tab,
  // Search or a ☰ item) reset the stack under it and left it painted, with A
  // then opening a game behind "Exit couch mode?"; Esc → Home → Esc made a
  // second one with the same id, and Cancel only ever removed the first (CO-02).
  let exitConfirmTimer = 0;
  function openExitConfirm() {
    if (at("exit")) return;
    removeExitPrompt();
    stack.push({ kind: "exit", layer: true });
    const el = document.createElement("div");
    el.className = "couch-offer";
    el.id = "fs-exit-confirm";
    el.setAttribute("data-test", "exit-confirmation");
    el.innerHTML = `<span>Exit couch mode?</span>
      <button id="fs-exit-yes" class="primary">Exit <kbd data-gly="select">${GLY.select}</kbd></button>
      <button id="fs-exit-no">Cancel <kbd data-gly="back">${GLY.back}</kbd></button>`;
    root.appendChild(el);
    el.querySelector("#fs-exit-yes").addEventListener("click", () => { closeExitConfirm(); exit(); });
    el.querySelector("#fs-exit-no").addEventListener("click", () => closeExitConfirm());
    exitConfirmTimer = setTimeout(() => closeExitConfirm(), 10000);   // auto-dismiss
    renderActbar();
  }
  // The prompt's DOM and its timer, without touching the stack — for callers
  // that are replacing the stack anyway (hideLayers, teardown).
  function removeExitPrompt() {
    clearTimeout(exitConfirmTimer);
    view.querySelectorAll("#fs-exit-confirm").forEach((el) => el.remove());
  }
  function closeExitConfirm() {
    // `drop`, not `pop`: this also fires from the 10s auto-dismiss, by which
    // time a mouse could have opened something over the prompt.
    stack.drop("exit");
    removeExitPrompt();
    renderActbar();
    root.focus();
  }

  // ---------- input dispatch ----------
  function onDir(dir, repeat = false) {
    if (moreFocus) { moreFocus = false; renderTabs(); }   // a direction drops nav focus, then moves content
    if (at("home")) {
      // a collections row's length = its item count; normal rows +1 for "Show all" (C5/C7)
      homePos = moveShelfFocus(homePos, dir, shelves.map((s) =>
        s.kind === "collections" ? s.items.length : s.games.length + (s.showAll ? 1 : 0)));
      paintHomeFocus();
    } else if (at("wall")) {
      wallFocus = moveFocus(wallFocus, dir, cols(), wallList.length);
      paintWallFocus();
    } else if (at("search")) {
      // R3: two zones — the results grid (top) and the keyboard. ↑ off the top
      // keyboard row jumps to the results; ↓ off the bottom results row returns.
      const res = searchResults();
      if (searchZone === "results") {
        if (dir === "down" && resPos + resCols() >= res.length) { searchZone = "keyboard"; renderSearch(); return; }
        resPos = moveFocus(resPos, dir, resCols(), res.length);
        renderSearch();
      } else {
        if (dir === "up" && kbPos.row === 0 && res.length) { searchZone = "results"; resPos = 0; renderSearch(); return; }
        kbPos = moveShelfFocus(kbPos, dir, KB().map((r) => r.length));
        stage.querySelectorAll(".fs-key").forEach((b) =>
          b.classList.toggle("focus", Number(b.dataset.r) === kbPos.row && Number(b.dataset.c) === kbPos.col));
      }
    } else if (at("store")) {
      storePos = moveShelfFocus(storePos, dir, storeRows.map((r) => r.items.length));
      paintStoreFocus();
    } else if (at("ach")) {
      // Two zones: the orbit row on top, the game wall below. ↑ off the wall's
      // FIRST row crosses to the row; ↓ from the row comes back.
      const orb = orbitItems().length;
      if (achZone === "orbit") {
        if (dir === "down" && achWall.length) { achZone = "wall"; }
        else orbitFocus = moveFocus(orbitFocus, dir, orb, orb);
      } else {
        const c = achCols();
        if (dir === "up" && achFocus < c && orb) achZone = "orbit";
        else achFocus = moveFocus(achFocus, dir, c, achWall.length);
      }
      paintAchFocus();
    } else if (at("achgame")) {
      achItemFocus = moveFocus(achItemFocus, dir, achGameCols(), achItems.length);
      paintAchGameFocus();
    } else if (at("genres")) {
      genrePos = moveFocus(genrePos, dir, genreCols(), genreChoices.length);
      paintGenreFocus();
    } else if (at("list")) {
      if (dir === "up") listFocus = Math.max(0, listFocus - 1);
      if (dir === "down") listFocus = Math.min(listItems.length - 1, listFocus + 1);
      renderList();
    } else if (at("detail")) {
      const rows = detailRows();
      const next = rows.length ? moveShelfFocus(detailPos, dir, rows.map((r) => r.length)) : detailPos;
      if (next.row === detailPos.row && next.col === detailPos.col && (dir === "up" || dir === "down")) {
        stage.querySelector("#fs-dp")?.scrollBy({ top: dir === "up" ? -280 : 280, behavior: scrollMode() });
      } else { detailPos = next; paintDetailFocus(); }
    }
    if (!at("overlay") && !repeat) blip("move");   // don't stutter the blip while auto-repeating
  }
  function onSelect() {
    if (at("exit")) { closeExitConfirm(); exit(); return; }   // A = confirm exit
    if (at("shot")) { closeShot(); return; }
    if (moreFocus) { openGenrePicker(); return; }            // A on More → genre picker
    blip("select");
    if (at("overlay")) playFocused();
    else if (at("store")) openStoreItem();
    else if (at("ach")) { if (achZone === "wall") openAchGame(achWall[achFocus]); }
    else if (at("achgame")) { /* the list is a read: nothing to open */ }
    else if (at("search")) { searchZone === "results" ? openSearchResult() : pressKey(); }
    else if (at("genres")) pickGenre(genreChoices[genrePos]);
    else if (at("list")) listItems[listFocus]?.do();
    else if (at("detail")) activateDetail();
    else if (at("home") && shelves[homePos.row]?.kind === "collections") {
      const it = shelves[homePos.row].items[homePos.col];
      if (it) openShelfAll(it.games, it.name);
    }
    else if (at("home") && isShowAllFocus())
      openShelfAll(shelves[homePos.row].full, shelves[homePos.row].label);
    else openOverlay();
  }
  // B pops the stack. Every branch here is "take this screen down"; the stack
  // decides what is underneath, which is why none of them names a destination.
  function onBack() {
    if (at("exit")) { closeExitConfirm(); return; }   // B = cancel the exit prompt
    if (at("shot")) { closeShot(); return; }
    if (moreFocus) { moreFocus = false; renderTabs(); renderActbar(); blip("back"); return; }
    blip("back");
    if (at("overlay")) closeOverlay();
    else if (at("detail")) closeDetail();
    else if (at("achgame")) closeAchGame();
    else if (at("search")) { popStage(); renderActbar(); }
    else if (at("genres")) closeGenres();
    else if (at("list")) closeList();
    else if (at("ach")) closeAchievements();
    else if (at("home")) openExitConfirm();           // the base of every stack
    // a sub-wall ("Show all", a collection, a search's "Done") → whatever it
    // was opened over, focus and all (it used to reset Home to row 0, CO-13)
    else if (stack.kinds().length > 1) { popStage(); renderActbar(); }
    else switchTab(0);                  // a tab's own wall or store → Home
  }
  function onAux(which) {            // X = details, Y = search — but in SEARCH: X=⌫, Y=space
    if (at("search")) {
      if (which === "x") { query = query.slice(0, -1); blip("move"); renderSearch(); }
      else if (which === "y") { query += " "; blip("move"); renderSearch(); }
      return;
    }
    if (which === "x") {
      const g = focusedGame();          // only ever a real game (CO-05/06)
      if (g && !at("detail")) openCouchDetail(g);
    }
    if (which === "y" && at("home", "wall", "store", "ach")) openSearch();
    if (which === "y" && at("overlay", "detail")) toggleTrailerMute();   // R3: (un)mute the trailer
  }

  // A real keyboard types into couch search. Only x, y and f used to do
  // anything there — as the pad's ⌫, space and favourite — so typing "fifa"
  // hearted a game twice and searched for nothing (CO-08).
  function typeIntoSearch(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return false;
    if (e.key === "Backspace") query = query.slice(0, -1);
    else if (e.key.length === 1) query += e.key;
    else return false;
    searchZone = "keyboard"; resPos = 0;   // typing keeps you on the keyboard, like A does
    blip("move");
    renderSearch();
    return true;
  }
  root.addEventListener("keydown", (e) => {
    if (bumpInput()) { e.preventDefault(); return; }   // woke the screensaver
    const dir = keyToDir(e.key);
    if (dir) { e.preventDefault(); onDir(dir); return; }
    if (e.key === "Enter") { e.preventDefault(); onSelect(); }
    else if (e.key === "Escape") { e.preventDefault(); onBack(); }
    else if (e.key === "Tab") { e.preventDefault(); cycleNav(e.shiftKey ? -1 : 1); }
    else if (at("search") && typeIntoSearch(e)) e.preventDefault();
    else if (e.key === "x" || e.key === "X") onAux("x");
    else if (e.key === "y" || e.key === "Y") onAux("y");
    // `f` is LT's keyboard twin, so couch mode stays fully usable without a pad
    // (and so the emulated-pad probe has a second way in).
    else if (e.key === "f" || e.key === "F") toggleFavorite();
    // `m` is Start's twin, named for what it opens like `f` is: without it the
    // Quick menu — Achievements, genres, Back to desktop — needed a pad or a
    // mouse (QA r31 P14). In search the letter types instead (handled above).
    else if (e.key === "m" || e.key === "M") openMenu();
  });
  view.querySelector("#fs-search").addEventListener("click", () => openSearch());
  view.querySelector("#fs-menu").addEventListener("click", () => openMenu());

  function pollGamepad() {
    if (!view.isConnected) return;
    const pad = [...(navigator.getGamepads ? navigator.getGamepads() : [])].find((p) => p);
    if (pad) {
      const want = padStyle(pad.id);
      if (want !== pstyle) { pstyle = want; GLY = glyphSet(pstyle); repaintGlyphs(); }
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
      if (ev.action === "select") onSelect();
      else if (ev.action === "back") onBack();
      if (ev.tab) cycleNav(ev.tab === "next" ? 1 : -1);
      // X=details, Y=search, Start=quick menu — all edge-triggered in gamepadEvent
      // (the old per-frame check re-fired every frame the button was held → the
      // Start button rapidly flickered the menu open/closed).
      if (ev.x) onAux("x");
      if (ev.y) onAux("y");
      if (ev.lt) toggleFavorite();                      // B: LT/L2 → the list button
      if (ev.rt && at("search")) toggleKbPage();        // C11: RT → symbols page
      if (ev.start) openMenu();
    }
    gpRaf = requestAnimationFrame(pollGamepad);
  }
  gpRaf = requestAnimationFrame(pollGamepad);

  // D: where couch mode opens. "resume" (the default) lands on Home with the
  // game you last played already focused — its art in the hero, one press from
  // playing. "lasttab" is the old console-style behaviour: the tab you left,
  // top-left card (incl. an overflow genre).
  const resumeTarget = openOnPref() === "resume" ? lastPlayedGame() : null;
  if (!resumeTarget) {
    const savedTab = localStorage.getItem("couch.lastTab");
    if (savedTab) {
      let idx = TABS.findIndex((t) => t.id === savedTab);
      if (idx < 0 && savedTab.startsWith("genre:")
          && allGames.some((g) => gameGenres(g).includes(savedTab.slice(6))))
        idx = genreTabIndex(savedTab.slice(6));       // the one picked-genre slot
      if (idx > 0) tabIdx = idx;
    }
  }
  renderTabs();
  stack.tab({ kind: tabMode() });
  renderStage();
  if (at("store")) loadStore();
  if (resumeTarget) focusHomeGame(resumeTarget);
  renderActbar();
  root.focus();
}
