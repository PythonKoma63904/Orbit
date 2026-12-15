// Home — a Netflix/Steam-style start screen: a hero carousel on top, then a
// MIX of shelves (cinematic wide cards, poster strips, and a live store-deals
// shelf) so it isn't just "hero + endless identical cards".
import { artSrc, mediaUrl, WIDTHS, focusStyleFor } from "../game-art.js";
import { getGames, getSettings, getDeals, getStoreFree, getStoreNews, getStoreUpcoming, getStorePrices, getCollections, getWishlistDrops, launchGame, installGame, openExternal } from "../api.js";
import { appAlert, appConfirm, appPrompt, appChoice } from "../dialogs.js";
import { presetFilter } from "./library.js";
import { renderSidebarNav, collectionMembers, collectionKeyspec } from "../nav.js";
import { icon } from "../icons.js";
import { sourceBadge } from "../brands.js";
import { providerLabel } from "../labels.js";
import { extractAccent } from "../art-color.js";
import { applyArtAccent, clearArtAccent, motionReduced } from "../theme.js";
import { recommend } from "../recommend.js";
import { pileGames, played, backlogPool } from "../backlog-derive.js";
import { esc, firstSentence, cssUrl, formatPlaytime, localIso } from "../text.js";
import { coverFallback } from "../cover-fallback.js";
import { playedAny, lastPlayedMax } from "../game-signals.js";
import { justOutOfEarlyAccess } from "../early-access-derive.js";
import { orderRows, dedupeShelves } from "../home-order.js";
import { cardActionsHTML, wireCardActions, hltbChip } from "../card-actions.js";
import { revealOnScroll } from "../reveal.js";
import { playTrailer } from "../trailer.js";
import { isAsleep } from "../idle.js";
import { attachStripNav, attachStripNavAll } from "../strip-nav.js";
import { skeletonCards, freeBandSkeleton } from "../loading.js";
import { freeCard, nextFreeCard, dealCard, fmtPrice, comingCard, applyKeyPrices,
         loadWishlistState } from "../store-cards.js";
import { genreCounts, rankUpcoming } from "../store-derive.js";
import { fmtMoney } from "../money.js";

const DAY = 86400e3;

// Fisher-Yates — a shuffled COPY (never mutate the source list).
function shuffle(list) {
  const a = [...list];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

// Real play history = local tracking OR hours synced from the account, so a game
// you only ever played on Steam still counts (game-signals.js, the one source).
const lastPlayed = lastPlayedMax;

// null-safe DESCENDING string compare. added_at / updated_at_provider can be
// null on an edge row, and null.localeCompare(...) throws — which would blow up
// the whole Home render for one bad game.
const descStr = (a, b) => String(b ?? "").localeCompare(String(a ?? ""));

// [key, label, style, select] — style: "poster" | "wide"
const ROW_DEFS = [
  ["continue_playing", "Jump back in", "wide", (gs) =>
    gs.filter((g) => lastPlayed(g))
      .sort((a, b) => descStr(lastPlayed(a), lastPlayed(b)))],
  ["untouched", "You haven't touched these yet", "poster", (gs) =>
    gs.filter((g) => !playedAny(g))
      .sort((a, b) => descStr(a.added_at, b.added_at))],
  ["top_rated", "Top rated in your library", "poster", (gs) =>
    gs.filter((g) => (g.user_rating ?? 0) >= 4 || (g.rating ?? 0) >= 80)
      .sort((a, b) => score(b) - score(a))],
  ["updated", "Freshly updated", "poster", (gs) =>
    gs.filter((g) => g.updated_at_provider
        && Date.now() - new Date(g.updated_at_provider).getTime() < 14 * DAY)
      .sort((a, b) => descStr(a.updated_at_provider, b.updated_at_provider))],
  ["added", "Recently added", "poster", (gs) =>
    [...gs].sort((a, b) => descStr(a.added_at, b.added_at))],
];

// combined rating score so a hand-rated 5★ outranks a merely well-reviewed game
function score(g) { return (g.user_rating ?? 0) * 20 + (g.rating ?? 0) / 5; }

// First sentence of the summary — a complete thought for the hero pitch.
// Shared with couch mode via text.js so both banners read identically.
function pitch(g) { return firstSentence(g.summary); }

function miniPoster(g) {
  const el = document.createElement("article");
  el.className = "mini-poster";
  el.dataset.gid = g.id;      // the taskbar paints the running-game glow
  // eager (not lazy): these strips scroll horizontally, and a lazy <img> off
  // the right edge stays blank until scrolled — the "cards not loaded on the
  // right" report (screenshot 2). Covers are small local files, so just paint.
  // the SMALL Home card is its own surface — a picture that works at 320px
  // wide is often unusable cropped to 140px portrait (check-69)
  const art = artSrc(g, "card", gameArt);
  el.innerHTML = (art
    ? `<img decoding="async" src="${art}" style="${focusStyleFor(g, "card", gameArt)}" alt="">`
    : coverFallback(g.title, providerLabel(g.provider), "ph"))
    + sourceBadge(g.provider)
    + hltbChip(g)
    + cardActionsHTML(g)
    + `<div class="mini-cap">${esc(g.title)}</div>`;
  el.addEventListener("click", () => { location.hash = `#/game/${g.id}`; });
  wireCardActions(el, g);
  return el;
}

/* "Where you left off" — one game, on its own key art, above everything.
   Absent unless you have actually been away (resume-derive.js decides, and is
   the only place that decides). The journal note is the point: it is the one
   sentence orbit holds that you cannot reconstruct from a cover. */
async function mountResumeBand(rows, games) {
  const { resumeCandidate, agoPhrase } = await import("../resume-derive.js");
  const hit = resumeCandidate(games, new Date());
  if (!hit || !rows.isConnected) return;
  const { game, daysAgo, seconds } = hit;

  // The newest journal entry, if there is one. Fetched only once we KNOW the
  // band is showing — most of the time it isn't, and this is a per-game call.
  let note = "";
  try {
    const { getJournal } = await import("../api.js");
    const entries = await getJournal(game.id);
    note = (entries || []).map((e) => (e.body || e.text || "").trim())
      .find(Boolean) || "";
  } catch { /* no note is the common case, not an error */ }
  if (!rows.isConnected) return;

  const art = artSrc(game, "hero", gameArt);
  const el = document.createElement("section");
  el.className = "resume-band";
  el.innerHTML = `
    ${art ? `<span class="rb-art"><img src="${esc(art)}"
      style="${focusStyleFor(game, "hero", gameArt)}" alt=""></span>` : ""}
    <span class="rb-shade"></span>
    <span class="rb-in">
      <span class="rb-eyebrow">Where you left off</span>
      <b class="rb-title">${esc(game.title)}</b>
      <span class="rb-meta">${esc(agoPhrase(daysAgo))} · ${
        esc(formatPlaytime(seconds))} in</span>
      ${note ? `<span class="rb-note">“${esc(note.slice(0, 160))}${
        note.length > 160 ? "…" : ""}”</span>` : ""}
      <span class="rb-actions">
        <button class="rb-play">${icon("play", { size: 16 })} Continue</button>
        <a class="rb-open" href="#/game/${game.id}">Open its page</a>
      </span>
    </span>`;
  el.querySelector(".rb-play").addEventListener("click", () => {
    launchGame(game.id).catch(() => { location.hash = `#/game/${game.id}`; });
  });
  rows.prepend(el);
}

// cinematic landscape card (background art + logo/title + play) for "Jump back in"
function wideCard(g) {
  const art = artSrc(g, "home", gameArt) || null;
  const el = document.createElement("article");
  el.className = "wide-card";
  el.dataset.gid = g.id;      // the taskbar paints the running-game glow
  el.innerHTML = `
    ${art ? `<img class="wide-art" decoding="async" src="${art}"
              style="${focusStyleFor(g, "home", gameArt)}" alt="">`
          : '<div class="wide-art ph"></div>'}
    <div class="wide-shade"></div>
    ${sourceBadge(g.provider)}
    ${g.logo_path
      ? `<img class="wide-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="${esc(g.title)}">`
      : `<h3 class="wide-title">${esc(g.title)}</h3>`}
    ${cardActionsHTML(g)}`;
  el.addEventListener("click", () => { location.hash = `#/game/${g.id}`; });
  wireCardActions(el, g);
  return el;
}

// A collection card for the Home "Collections" shelf — cover key-art (first
// member with art) + name + count; opens the collection page.
function collectionCard(coll, members, lead = null) {
  // the user's chosen lead art wins over the first-member default
  const art = lead
    || members.find((g) => g.background_path)?.background_path
    || members.find((g) => g.cover_path)?.cover_path || null;
  const src = art
    ? mediaUrl(art, WIDTHS.home) : null;
  const el = document.createElement("article");
  el.className = "wide-card coll-card";
  el.innerHTML = `
    ${src ? `<img class="wide-art" decoding="async" src="${src}" alt="">`
          : '<div class="wide-art ph"></div>'}
    <div class="wide-shade"></div>
    <h3 class="wide-title">${esc(coll.name)}</h3>
    <span class="coll-card-count">${members.length} games</span>`;
  el.addEventListener("click", () => { location.hash = `#/collection/${collectionKeyspec(coll)}`; });
  return el;
}

// "Free to grab" band — Epic free-now + Steam-free + GOG as headline cards, plus
// a "free next week" strip. Returns null when there's nothing free to show.
function freeBand(data) {
  const headline = [...(data.epic_now || []), ...(data.steam || []), ...(data.gog || [])];
  const next = data.epic_next || [];
  if (!headline.length && !next.length) return null;
  const section = document.createElement("section");
  section.className = "home-row free-row";
  section.innerHTML = `<h2>${icon("sparkles", { size: 18 })} Free to grab</h2>
    <div class="free-wrap">
      <div class="free-grid"></div>
      ${next.length ? `<p class="next-label">Free next week · grab them before they rotate</p>
                       <div class="next-strip"></div>` : ""}
    </div>`;
  section.querySelector(".free-grid").append(...headline.map(freeCard));
  if (next.length) section.querySelector(".next-strip").append(...next.map(nextFreeCard));
  return section;
}

const STRIP_CLASS = { wide: "wide-strip", deal: "deal-strip" };
const ROW_CLASS = { wide: "wide-row", deal: "deal-row" };

// A skeleton shelf (heading + ghost tiles) to hold an async slot's place while
// its data is in flight, so the row doesn't silently pop in later. Matches the
// real shelf shape so the layout doesn't jump when the real cards land.
function skeletonRowHTML(label, variant, n, style) {
  return `<section class="home-row ${ROW_CLASS[style] ?? ""}">
    <h2>${esc(label)}</h2>
    <div class="strip-wrap">
      <div class="home-strip ${STRIP_CLASS[style] ?? ""}">${skeletonCards(n, variant)}</div>
    </div></section>`;
}

function buildRow(label, style, cards, seeAll, seeAllLabel = "All games") {
  const section = document.createElement("section");
  section.className = "home-row" + (ROW_CLASS[style] ? ` ${ROW_CLASS[style]}` : "");
  section.innerHTML = `<h2>${esc(label)}
    ${seeAll ? `<button class="see-all">${esc(seeAllLabel)} ${icon("arrowRight", { size: 15 })}</button>` : ""}</h2>
    <div class="strip-wrap">
      <button class="strip-nav prev" aria-label="Scroll left" hidden>${icon("chevronLeft", { size: 24 })}</button>
      <div class="home-strip ${STRIP_CLASS[style] ?? ""}"></div>
      <button class="strip-nav next" aria-label="Scroll right">${icon("chevronRight", { size: 24 })}</button>
    </div>`;
  const strip = section.querySelector(".home-strip");
  strip.append(...cards);
  if (seeAll) section.querySelector(".see-all").addEventListener("click", seeAll);
  attachStripNav(strip);
  return section;
}

// the hero box outlives its slides, so its observer is per-BOX, not per-slide
let heroRO = null;

function renderHero(box, g, trailerOn) {
  const bg = artSrc(g, "hero", gameArt) || null;
  // "Out of Early Access": the week a game reached 1.0 it leads the
  // banner, and says why it is there
  const fresh = justOutOfEarlyAccess([g]).length > 0;
  box.innerHTML = `
    <div class="home-hero-bg"${bg ? ` style="background-image:url('${cssUrl(bg)}');${
      focusStyleFor(g, "hero", gameArt, "background-position")}"` : ""}></div>
    <div class="home-hero-shade"></div>
    <div class="home-hero-content">
      ${fresh ? `<p class="home-hero-eyebrow">${icon("rocket", { size: 14 })}
        Out of Early Access</p>` : ""}
      ${g.logo_path
        ? `<img class="home-hero-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="${esc(g.title)}">`
        : `<h1>${esc(g.title)}</h1>`}
      ${pitch(g) ? `<p class="home-hero-pitch">${esc(pitch(g))}</p>` : ""}
      <div class="home-hero-actions">
        <button class="play-big">${g.installed
          ? `${icon("play", { fill: true })} Play`
          : `${icon("download")} Install`}</button>
        <button class="ghost hero-more">More</button>
      </div>
    </div>`;
  // Primary CTA adapts to the game's state: a hero pick is usually an UNTOUCHED
  // (often not-installed) game, so a permanently-disabled "Play" used to sit dead
  // on every slide. Installed → launch; owned-but-not-installed → install (same
  // pairing as the library posters).
  box.querySelector(".play-big").addEventListener("click", async () => {
    try { await (g.installed ? launchGame(g.id) : installGame(g.id)); }
    catch (err) { (await import("../repair.js")).launchFailed(g, err); }
  });
  box.querySelector(".hero-more").addEventListener("click", () => {
    location.hash = `#/game/${g.id}`;
  });
  // (The banner-click-to-open handler is bound ONCE by the caller: this
  // function re-runs for every slide on the same box, so binding it here
  // stacked one listener per slide — each pushing its own history entry, so
  // Back walked through the slides you had watched instead of leaving.)

  const videos = JSON.parse(g.videos ?? "[]");
  // Reduced motion: keep the still key-art instead of the autoplaying trailer
  // (a video is motion the CSS reduce-motion switch can't stop).
  if (trailerOn && navigator.onLine && !motionReduced()) {
    setTimeout(() => {
      const mine = () => box.dataset.gameId === String(g.id);
      if (!box.isConnected || !mine()) return;
      // Steam's own trailer first, the YouTube id as fallback, nothing shown
      // until it really plays (trailer.js — YouTube's "not a bot" wall).
      playTrailer(box, { owner: `games/${g.id}`, youtube: videos[0] ?? null,
        className: "hero-trailer", before: box.querySelector(".home-hero-shade"),
        stillWanted: mine }).then((el) => {
        if (!el) return;
        el.style.left = "50%";
        el.style.top = "50%";
        el.style.transform = "translate(-50%, -50%)";
        // cover the hero box in BOTH dimensions, crop the smaller overflow,
        // centre it — no hard top/bottom cut from a width-only fit. re-fit on
        // resize so it keeps covering when the window changes size.
        const fit = () => {
          const w = box.clientWidth, bh = box.clientHeight;
          let vw = w, vh = Math.ceil((w * 9) / 16);
          if (vh < bh) { vh = bh; vw = Math.ceil((bh * 16) / 9); }
          el.style.width = `${vw}px`;
          el.style.height = `${vh}px`;
        };
        fit();
        if ("ResizeObserver" in window) {
          // `box` is #home-hero and SURVIVES every slide — only its contents are
          // replaced. Observing it per slide piled up one live observer every
          // 12 s (≈300 an hour on an idle Home), each pinning the dead player of
          // the slide before it. One observer, torn down with its trailer.
          heroRO?.disconnect();
          heroRO = new ResizeObserver(() => {
            if (!el.isConnected) { heroRO?.disconnect(); heroRO = null; return; }
            fit();
          });
          heroRO.observe(box);
        }
      });
    }, 1200);
  }
}

// A lazy shelf (Free to grab, On sale, Coming soon): fetched — art and all —
// only once it scrolls within 600px. Until then its skeleton HOLDS STILL: the
// shimmer is a background-position animation, so even below the fold it
// repainted Home sixty times a second for as long as the page sat open, and
// these shelves sit unfetched until the user scrolls (9% of the main thread on
// an idle Home). It starts shimmering at the
// same 600px the fetch starts at, so the skeleton the user does see is moving.
function whenNear(slot, load) {
  if (!("IntersectionObserver" in window)) { load(); return; }   // very old engines
  slot.classList.add("skel-far");
  const io = new IntersectionObserver((entries, obs) => {
    if (!entries.some((e) => e.isIntersecting)) return;
    obs.disconnect();
    slot.classList.remove("skel-far");
    load();
  }, { rootMargin: "600px" });
  io.observe(slot);
}

// The per-surface art choices (settings.game_art), refreshed each render.
// Module-scoped rather than threaded through eight call sites — the card
// builders below are called from several places and none of them owns settings.
let gameArt = {};

export async function renderHome(view) {
  let display = {};
  try {
    const s = await getSettings();
    display = s.display ?? {};
    gameArt = s.game_art ?? {};
  } catch { /* defaults */ }
  const rowsOn = display.home_rows ?? {};
  const [allCopies, hiddenGames] = await Promise.all([getGames(), getGames(true)]);
  // so every ＋Wishlist button on this page starts honest
  loadWishlistState();
  // "Merge the same game owned on several stores" is app-wide: the library
  // grid, the backlog and couch all honour it, but Home built every shelf off
  // the raw rows — so an ARK owned four times filled half a row, and the hero
  // could serve the same game as two slides. backlogPool is that shared rule
  // (it also picks the installed copy as the launch target).
  const { backlogPool } = await import("../backlog-derive.js");
  // "Not interested" (right-click a shelf card): still in the library, just
  // never offered here again. Merged FIRST, then dropped if ANY copy is on the
  // list: filtering the raw rows dropped one store's copy and the merge served
  // the other, so a game owned twice came straight back.
  const offHome = new Set(display.home_excluded || []);
  const games = backlogPool(allCopies, display)
    .filter((g) => !(g._ids ?? [g.id]).some((id) => offHome.has(id)));
  // Three awaits above: if the user has already moved on, this Home is detached and
  // must not repaint the sidebar of whatever page the user is on now.
  if (!view.isConnected) return;
  renderSidebarNav({
    games: allCopies, hiddenGames, active: { kind: "home" },
    goLibrary: (next) => { presetFilter(next); location.hash = "#/library"; },
  });

  // Empty library → a friendly call to action instead of a blank page (the
  // sidebar above still renders, so "Add game"/Scan stay reachable there too).
  if (!games.length) {
    view.innerHTML = `<div class="home"><div class="home-empty">
      ${icon("library", { size: 46 })}
      <h2>Your library is empty</h2>
      <p>Scan your launchers or add a game by hand to get started.</p>
      <button class="play-big" id="home-empty-go">Open your library ${icon("arrowRight", { size: 16 })}</button>
    </div></div>`;
    view.querySelector("#home-empty-go").addEventListener("click",
      () => { location.hash = "#/library"; });
    return;
  }

  // hero picks: prefer UNTOUCHED games with real landscape key art (discover what
  // you own; key art frames the hero best), then SHUFFLE so a different set shows
  // each visit. The whole set is loaded up front (all dots present from the
  // start — no jarring mid-scroll "+3 dots") and the carousel loops SEAMLESSLY
  // (wrap last→first / first→last), so it scrolls forever.
  // FIVE, not twelve: twelve dots read as a progress bar for a
  // job you didn't start, and nobody watches a banner that far. The shuffle
  // means a different five every visit, so nothing is lost.
  const HERO_SLIDES = 5;
  const keyArt = games.filter((g) => g.background_path);
  const arted = keyArt.length >= HERO_SLIDES
    ? keyArt : games.filter((g) => g.background_path || g.cover_path);
  const untouched = arted.filter((g) => !playedAny(g));   // incl. account history
  const pool = untouched.length >= HERO_SLIDES ? untouched : arted;
  // A game that left Early Access this week goes FIRST — played
  // or not, it is the day to come back. The shuffled five fill the rest.
  const fresh = justOutOfEarlyAccess(games)
    .filter((g) => g.background_path || g.cover_path);
  const picks = [...fresh, ...shuffle(pool).filter((g) => !fresh.includes(g))]
    .slice(0, HERO_SLIDES);

  const multi = picks.length > 1;
  view.innerHTML = `
    <div class="home">
      ${picks.length ? `
        <div class="home-hero-wrap">
          <section class="home-hero" id="home-hero"></section>
          ${multi ? `
            <button class="hero-nav prev" aria-label="Previous">${icon("chevronLeft", { size: 26 })}</button>
            <button class="hero-nav next" aria-label="Next">${icon("chevronRight", { size: 26 })}</button>
            <div class="hero-dots">${picks.map((_, k) =>
              `<button class="hero-dot" data-k="${k}" aria-label="Slide ${k + 1}"></button>`).join("")}</div>` : ""}
        </div>` : ""}
      <div class="home-search-row">
        <input id="home-search" type="search"
          placeholder="Search your library…" aria-label="Search your library">
      </div>
      <div id="home-rows"></div>
    </div>`;
  // Now-playing lives in the bottom task strip + a neon border on the
  // running game's cards — no bar here any more.

  // Home search: typing filters the shelves LIVE — cards
  // that don't match fade out and empty rows fold away; Enter still jumps
  // to the library with the query pre-applied (window.__presetSearch).
  const homeSearch = view.querySelector("#home-search");
  const applyHomeFilter = () => {
    const q = homeSearch.value.trim().toLowerCase();
    for (const row of view.querySelectorAll("#home-rows .home-row")) {
      let any = false;
      const strips = row.querySelectorAll(".home-strip, .free-grid, .next-strip");
      for (const strip of strips) {
        for (const card of strip.children) {
          const hit = !q
            || (card.title || card.textContent || "").toLowerCase().includes(q);
          card.classList.toggle("hs-hide", !hit);
          if (hit) any = true;
        }
      }
      row.hidden = Boolean(q) && strips.length > 0 && !any;
    }
  };
  homeSearch.addEventListener("input", applyHomeFilter);
  // shelves land async — a row that arrives AFTER typing must obey the
  // query too (childList only: class/hidden toggles don't re-trigger)
  new MutationObserver(() => {
    if (homeSearch.value.trim()) applyHomeFilter();
  }).observe(view.querySelector("#home-rows"),
             { childList: true, subtree: true });
  homeSearch.addEventListener("keydown", (ev) => {
    const q = homeSearch.value.trim();
    if (ev.key === "Enter" && q) {
      window.__presetSearch = q;
      location.hash = "#/library";
    }
  });

  if (picks.length) {
    const heroBox = view.querySelector("#home-hero");
    const wrap = view.querySelector(".home-hero-wrap");
    const dots = [...view.querySelectorAll(".hero-dot")];
    let i = 0;
    let timer = null;
    const washHero = (g) => {
      const art = artSrc(g, "hero", gameArt) || null;
      wrap.dataset.heroId = String(g.id);
      extractAccent(art).then((rgb) => {
        if (!wrap.isConnected || wrap.dataset.heroId !== String(g.id)) return;
        rgb ? applyArtAccent(rgb, wrap) : clearArtAccent(wrap);
      });
    };
    const show = () => {
      heroBox.dataset.gameId = String(picks[i].id);
      renderHero(heroBox, picks[i], display.hero_trailer !== false);
      washHero(picks[i]);
      dots.forEach((d, k) => d.classList.toggle("active", k === i));
    };
    const go = (n) => { i = (n + picks.length) % picks.length; show(); };  // seamless wrap
    const startAuto = () => {
      clearInterval(timer);
      if (!multi) return;
      timer = setInterval(() => {
        // Historically #view was REUSED by the router (it only cleared
        // innerHTML), so view.isConnected was always true — this guard never
        // fired and every visit to Home left another 12 s timer running
        // forever, each holding its dead Home DOM. The router replaces the
        // node now, so either check works; asking Home's own box stays the
        // more direct question and costs nothing.
        if (!heroBox.isConnected) { clearInterval(timer); return; }
        if (isAsleep()) return;   // nobody is looking: hold this slide (idle.js)
        go(i + 1);
      }, 12000); // slow auto-advance
    };
    // Clicking the banner/trailer itself opens the game page
    // (the buttons keep their own actions; the trailer iframe is
    // pointer-events:none so the click lands here). Bound once, reads the
    // slide currently on screen.
    heroBox.style.cursor = "pointer";
    heroBox.addEventListener("click", (ev) => {
      if (ev.target.closest("button, a, .hero-nav, .hero-dots")) return;
      const gid = heroBox.dataset.gameId;
      if (gid) location.hash = `#/game/${gid}`;
    });
    show();
    startAuto();
    if (multi) {
      view.querySelector(".hero-nav.prev").addEventListener("click", () => { go(i - 1); startAuto(); });
      view.querySelector(".hero-nav.next").addEventListener("click", () => { go(i + 1); startAuto(); });
      for (const d of dots) {
        d.addEventListener("click", () => { go(Number(d.dataset.k)); startAuto(); });
      }
      wrap.addEventListener("mouseenter", () => clearInterval(timer)); // pause on hover
      wrap.addEventListener("mouseleave", startAuto);
    }
  }

  const rows = view.querySelector("#home-rows");
  const heroId = picks.length ? picks[0].id : null;
  const seeAll = () => { presetFilter({ kind: "all" }); location.hash = "#/library"; };

  // Build every shelf into a key→section map, then append in the
  // declared order (home-order.js). The layout is single-sourced there, so a
  // reorder is one line — not a tangle of insertBefore() calls.
  // Collect every library shelf's GAME LIST first (cards come later): the
  // de-duplication below has to run in DISPLAY order, and the display order
  // isn't known until home-order.js has had its say (the user's
  // Home had "Make a dent" and "Top rated" showing all 12 of the same games).
  const plans = {};
  for (const [key, label, style, select] of ROW_DEFS) {
    if (rowsOn[key] === false) continue;
    // shelves now scroll horizontally, so carry a deep row (~24) and let the
    // scroll — "All games →" still jumps to the full library.
    const list = select(games).filter((g) => g.id !== heroId)
      .slice(0, style === "wide" ? 16 : 24);
    if (!list.length) continue;
    plans[key] = { key, label, style, list, seeAll };
  }

  // "Because you played X" — local recommender (unplayed games in your top
  // genres). No network; shows only when there's taste data + suggestions.
  if (rowsOn.recommended !== false) {
    const rec = recommend(games);
    const recList = rec.list.filter((g) => g.id !== heroId);
    if (recList.length) {
      plans.recommended = { key: "recommended", label: `Because you like ${rec.genre}`,
        style: "poster", list: recList, seeAll };
    }
  }

  // "Make a dent" — the Backlog teaser (Batch B): untouched pile picks from the
  // already-loaded list, linking into #/backlog. Drops out when the pile is empty.
  if (rowsOn.backlog !== false) {
    const pile = pileGames(backlogPool(games, display))
      .filter((g) => g.id !== heroId && !played(g)).slice(0, 12);
    if (pile.length) {
      plans.backlog = { key: "backlog", label: "Make a dent — from your pile",
        style: "poster", list: pile,
        seeAll: () => { location.hash = "#/backlog"; }, seeAllLabel: "Open the backlog" };
    }
  }

  // Favorites shelf (cinematic wide cards) — only if the user has favorites.
  // The user's order pulls this up to the 5th row (right after "untouched").
  if (rowsOn.favorites !== false) {
    const favs = games.filter((g) => g.favorite);
    if (favs.length) {
      plans.favorites = { key: "favorites", label: "Favorites", style: "wide",
        list: favs.slice(0, 16),
        seeAll: () => { presetFilter({ kind: "favorite" }); location.hash = "#/library"; },
        seeAllLabel: "All favorites" };
    }
  }

  // Thin the discovery shelves in the order they will actually appear, then
  // build the cards. Identity shelves (Jump back in, Favorites) keep every
  // game; a discovery shelf left with fewer than three drops out entirely.
  const built = {};
  for (const plan of dedupeShelves(
      orderRows(plans, display.home_order).map((k) => plans[k]))) {
    built[plan.key] = buildRow(plan.label, plan.style,
      plan.list.map(plan.style === "wide" ? wideCard : miniPoster),
      plan.seeAll, plan.seeAllLabel ?? "All games");
  }

  // store deals — async + fail-soft, never blocks the page. LAZY: the fetch
  // (and its images) only fire once the slot scrolls near the viewport, so
  // nothing is preloaded. Games the user already owns on Steam are filtered out.
  // A placeholder slot holds its declared position (home-order.js — row 6, just
  // under Favourites) and the real row replaces it in place once loaded.
  let freeSlot = null;
  if (rowsOn.free !== false && navigator.onLine) {
    freeSlot = document.createElement("div");
    // the band's own shape, not a strip of deal tiles 
    freeSlot.innerHTML = freeBandSkeleton();
    built.free = freeSlot;
  }

  let dealsSlot = null;
  if (rowsOn.deals !== false && navigator.onLine) {
    dealsSlot = document.createElement("div");
    dealsSlot.innerHTML = skeletonRowHTML("On sale now · Steam", "skel-deal", 5, "deal");
    attachStripNavAll(dealsSlot, ".home-strip");   // so the placeholder fits too
    built.deals = dealsSlot;
  }

  let comingSlot = null;
  if (rowsOn.coming !== false && navigator.onLine) {
    comingSlot = document.createElement("div");
    comingSlot.innerHTML = skeletonRowHTML("Coming soon · picked for you", "skel-deal", 5, "deal");
    attachStripNavAll(comingSlot, ".home-strip");
    built.coming = comingSlot;
  }

  // Wishlist price drops — DB-only feed (the ITAD check runs on the
  // scan cycle), so no skeleton slot: the row appears only when a drop exists.
  let dropsSlot = null;
  if (rowsOn.wishlist_drops !== false) {
    dropsSlot = document.createElement("div");
    built.wishlist_drops = dropsSlot;
  }

  // Coming up: wishlist release dates + studio releases, next 60
  // days. DB + cached endpoints — appears only when something's coming.
  let comingUpSlot = null;
  if (rowsOn.coming_up !== false) {
    comingUpSlot = document.createElement("div");
    built.coming_up = comingUpSlot;
  }

  // "What changed" Home row REMOVED —
  // updates live in each game page's Updates panel instead.

  // Collections (Fallout, The Witcher…) — async + fail-soft. Like deals, a
  // placeholder slot holds its declared position (the user's order LEADS the
  // shelves with Collections) and the real row replaces it once the data lands.
  let collectionsSlot = null;
  if (rowsOn.collections !== false) {
    collectionsSlot = document.createElement("div");
    collectionsSlot.innerHTML = skeletonRowHTML("Collections", "skel-wide", 4, "wide");
    built.collections = collectionsSlot;
  }

  // Append every built shelf in the declared order (absent keys drop out);
  // the user's own order (Settings → Home) wins when set.
  for (const key of orderRows(built, display.home_order)) rows.append(built[key]);

  // "Where you left off" goes ABOVE every shelf, and only when it has
  // something true to say . Not in `home_order`: it is not a
  // shelf the user arranges, it is an answer to "where was I" that is absent most of
  // the time. Built last, inserted first, so a slow journal fetch can never
  // hold up the rest of Home.
  mountResumeBand(rows, allCopies);
  // each shelf fades + rises in as you scroll to it (Stats-style polish)
  revealOnScroll([...rows.children]);

  if (freeSlot) {
    const loadFree = () => {
      getStoreFree().then((data) => {
        if (!view.isConnected) return;
        const band = freeBand(data);
        if (!band) { freeSlot.remove(); return; }
        freeSlot.replaceWith(band);
        revealOnScroll([band]);
      }).catch(() => freeSlot.remove());
    };
    whenNear(freeSlot, loadFree);
  }

  if (comingSlot) {
    const loadComing = () => {
      getStoreUpcoming().then(({ upcoming }) => {
        if (!view.isConnected) return;
        const ranked = rankUpcoming(upcoming || [], genreCounts(games)).slice(0, 12);
        if (!ranked.length) { comingSlot.remove(); return; }
        const row = buildRow("Coming soon · picked for you", "deal",
          ranked.map(comingCard), () => { location.hash = "#/store/coming"; }, "See all");
        comingSlot.replaceWith(row);
        revealOnScroll([row]);
      }).catch(() => comingSlot.remove());
    };
    whenNear(comingSlot, loadComing);
  }

  if (dealsSlot) {
    // the RAW rows: a merged tile keeps only one copy's identity, and if the
    // installed copy is the Epic one its Steam appid would drop out of this
    // set and orbit would advertise a deal on a game the user already owns
    const ownedSteamIds = new Set(
      allCopies.filter((g) => g.provider === "steam" && g.provider_game_id != null)
        .map((g) => String(g.provider_game_id)));
    const loadDeals = () => {
      getDeals().then(({ deals }) => {
        if (!view.isConnected) return;
        const fresh = (deals || []).filter((d) => !ownedSteamIds.has(String(d.appid)));
        if (!fresh.length) { dealsSlot.remove(); return; }
        const shown = fresh.slice(0, 40);
        const dealRow = buildRow("On sale now · Steam", "deal",
          shown.map(dealCard), null);
        dealsSlot.replaceWith(dealRow);
        revealOnScroll([dealRow]);
        const ids = shown.map((d) => d.appid).filter(Boolean);
        if (ids.length) getStorePrices(ids)
          .then(({ prices }) => applyKeyPrices(dealRow, prices)).catch(() => {});
      }).catch(() => dealsSlot.remove());
    };
    whenNear(dealsSlot, loadDeals);
  }

  if (dropsSlot) {
    getWishlistDrops().then(({ active }) => {
      if (!dropsSlot.isConnected) return;
      if (!active || !active.length) { dropsSlot.remove(); return; }
      const cards = active.slice(0, 16).map((it) => {
        const el = dealCard({
          appid: null, name: it.title,
          discount_percent: it.last_price_cut || 0,
          final_price: it.last_price_cents,
          original_price: it.last_regular_cents,
          currency: it.currency,
          image: mediaUrl(it.cover_path, WIDTHS.card) || null,
          store_url: it.last_price_url,
        });
        el.querySelector(".deal-wish")?.remove();   // it IS the wishlist
        if (it.alert_active && it.alert_below_cents != null
            && it.last_price_cents <= it.alert_below_cents) {
          const chip = document.createElement("span");
          chip.className = "deal-below";
          chip.textContent = `below your ${fmtMoney(it.alert_below_cents, it.currency, { whole: true })}`;
          el.append(chip);
        }
        return el;
      });
      const row = buildRow("Price drops · from your wishlist", "deal", cards,
        () => { location.hash = "#/wishlist"; }, "Wishlist");
      dropsSlot.replaceWith(row);
      revealOnScroll([row]);
    }).catch(() => dropsSlot.remove());
  }

  // Coming up — release dates ahead, linking to the calendar page.
  if (comingUpSlot) {
    Promise.all([
      import("../calendar-derive.js"),
      import("./calendar.js"),
    ]).then(async ([{ upcomingWindow }, { gatherEvents }]) => {
      const events = await gatherEvents();
      if (!comingUpSlot.isConnected) return;
      const today = localIso();           // the machine's day, not UTC's (F7)
      const soon = upcomingWindow(events, today);
      if (!soon.length) { comingUpSlot.remove(); return; }
      const cards = soon.map((e) => {
        const el = document.createElement("article");
        el.className = "comingup-card";
        el.innerHTML = `
          ${e.cover ? `<img loading="lazy" src="${esc(mediaUrl(e.cover, WIDTHS.card))}" alt="">` : ""}
          <div class="cu-meta"><b>${esc(e.title)}</b>
            <span>${new Date(e.date).toLocaleDateString("en-GB",
              { day: "numeric", month: "short" })}${e.company
              ? ` · ${esc(e.company)}` : " · wishlist"}</span></div>`;
        el.addEventListener("click", () => { location.hash = "#/calendar"; });
        return el;
      });
      const row = buildRow("Coming up", "deal", cards,
        () => { location.hash = "#/calendar"; }, "Calendar");
      comingUpSlot.replaceWith(row);
      revealOnScroll([row]);
    }).catch(() => comingUpSlot.remove());
  }

  // Collections shelf (Hades II, Celeste…) — fill its leading slot once
  // the data resolves (cards open the collection), or drop the slot if none.
  if (collectionsSlot) {
    Promise.all([getCollections(),
                 getSettings().catch(() => ({}))]).then(([colls, s]) => {
      if (!collectionsSlot.isConnected) return;
      const leads = s.collection_leads ?? {};
      const cards = (Array.isArray(colls) ? colls : [])
        .map((c) => ({ c, members: collectionMembers(games, c) }))
        .filter((x) => x.members.length)
        .map(({ c, members }) => collectionCard(c, members,
          leads[collectionKeyspec(c)]));
      if (cards.length) {
        const collRow = buildRow("Collections", "wide", cards, null);
        collectionsSlot.replaceWith(collRow);
        revealOnScroll([collRow]);
      } else collectionsSlot.remove();
    }).catch(() => collectionsSlot.remove());
  }
}
