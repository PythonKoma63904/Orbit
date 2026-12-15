// Backlog — "the pile". One continuous surface: a full-bleed piece of tonight's
// key art that DISSOLVES into a wall of every unfinished game you own.
//
// The shape came out of a design review, after four others were rejected (a card
// deck, three written shapes, a head-to-head duel, and four versions of an
// "orbit" control). What survived, in the reviewers' words:
//   · the wall IS the screen — hundreds of covers, bright, bleeding off the edges
//   · the artwork never dims: it was at brightness(.42) so the hero could be
//     the bright thing, which painted the whole collection mud
//   · the page takes its COLOUR from tonight's game; purple is only the rest state
//   · the copy is the best thing on the page, so it is display type
//   · no controls on the artwork beyond Play — "epic is a hierarchy, not a finish"
//   · nothing pops up on hover, ever (an explicit instruction, twice)
// Pure logic stays in backlog-derive.js; this is render + wiring only.
import { bulkGames, getGame, getGames, getSettings, getTags, launchGame, installGame,
         openExternal } from "../api.js";
import { patchCopies } from "../context-menu.js";
import { appAlert, appChoice, appConfirm } from "../dialogs.js";
import { offerUndo, dismissUndo } from "../undo-bar.js";
import { renderSidebarNav } from "../nav.js";
import { onViewGone } from "../router.js";
import { presetFilter } from "./library.js";
import { artSrc, mediaUrl, WIDTHS, focusOf, focusStyle, focusStyleFor } from "../game-art.js";
import { icon } from "../icons.js";
import { attachHoverCard, hoverCardHTML } from "../hover-card.js";
import { extractAccent } from "../art-color.js";
import { applyArtAccent, clearArtAccent, motionReduced } from "../theme.js";
// the WHOLE element, not coverFallbackHTML's inner spans: without the wrapper
// the art-less games came out as raw blue underlined link text (the tile
// is an <a>), because every `.cover-fallback` rule needs that class to match
import { coverFallback } from "../cover-fallback.js";
import { effectiveSecs } from "../game-signals.js";
import { amnestyPlan, pileGames, PILE_SORTS, sortPile, MOODS, applyMood,
         effectivePlaytime, backlogPool } from "../backlog-derive.js";
import { esc, cssUrl, formatPlaytime, firstSentence } from "../text.js";
import { PLAYER_CHIPS, fitsPlayers, partyWords, playersLabel, playersState }
  from "../players-derive.js";

// Covers are painted between 58px and 180px wide; the originals are 600×900 and
// average ~596 KB, so the wall would otherwise pull ~135 MB and decode about
// half a gigabyte of RGBA to draw thumbnails. 300px covers every wall size.
// the wall's own size; every other surface goes through WIDTHS
const THUMB = (p) => mediaUrl(p, WIDTHS.cover);

/* The three wall sizes, named as what they ARE (a review note: "what
   sthe difference between the 2 anyway when we have Read mode (btw bad name)").

   The note was right, and the honest answer is embarrassing: "Browse" and "Read"
   differed ONLY in tile width — Read pinned 132px, Browse computed 58-120px —
   and on a pile of 24 or fewer they produce *identical* walls. "Read" never
   described a mode; it described bigger covers. So they are named as sizes now,
   which is all they ever were.

   "Fit all" is the one with a distinct job: it sizes tiles so the whole pile
   lands on one screen with no scrolling. */
const ZOOMS = [["all", "Fit all"], ["browse", "Small"], ["read", "Large"]];

// The voice. This is the part of the page three separate reviewers named as the
// best thing in it, so it is set as display type rather than a caption.
function heroLine(g) {
  const secs = effectivePlaytime(g);
  const hltb = g.hltb_main_secs || 0;
  if (!secs) {
    const score = Math.max((g.user_rating || 0) * 20, g.rating || 0);
    if (score >= 88) return `Critics gave it ${Math.round(score)}. You've never opened it.`;
    return "You bought it and never opened it.";
  }
  if (hltb && hltb > secs * 1.2) {
    return `${formatPlaytime(secs)} in, and then you drifted off.`;
  }
  return `You were into this once — ${formatPlaytime(secs)} of it.`;
}

function heroFacts(g) {
  const secs = effectivePlaytime(g);
  return [g.installed ? "Ready to play" : "Needs installing",
          g.hltb_main_secs ? `about ${formatPlaytime(g.hltb_main_secs)} to finish` : null,
          secs ? `${formatPlaytime(secs)} played` : "never played"]
    .filter(Boolean).join("  ·  ");
}

export async function renderBacklog(view) {
  getGames().then(async (all) => {
    const hidden = await getGames(true).catch(() => []);
    if (!view.isConnected) return;
    renderSidebarNav({
      games: all, hiddenGames: hidden, active: { kind: "backlog" },
      goLibrary: (next) => { presetFilter(next); location.hash = "#/library"; },
    });
  });

  view.innerHTML = `
    <div class="backlog" id="bl-root">
      <div class="bl-wash"></div>
      <section class="bl-stage" id="bl-stage">
        <div class="bl-art" id="bl-artA"></div>
        <div class="bl-art" id="bl-artB"></div>
        <div class="bl-shade"></div>
        <div class="bl-body">
          <div class="bl-kicker">Tonight</div>
          <img class="bl-logo" id="bl-logo" alt="" hidden>
          <h1 class="bl-title" id="bl-title"></h1>
          <p class="bl-line" id="bl-line"></p>
          <p class="bl-facts" id="bl-facts"></p>
          <div class="bl-acts">
            <button class="primary" id="bl-play"></button>
            <button id="bl-next">Not tonight</button>
            <span class="bl-off" id="bl-off"></span>
          </div>
        </div>
      </section>
      <section class="bl-wallwrap">
        <!-- ONE sticky block, not two sticky siblings: see app.css -->
        <div class="bl-sticky">
        <div class="bl-head">
          <h2 id="bl-h">The pile</h2>
          <div class="bl-read" id="bl-read">everything you own and haven't finished</div>
          <div class="bl-zoom" id="bl-zoom">${ZOOMS.map(([id, label]) =>
            `<button class="bl-opt${id === "browse" ? " on" : ""}"
               data-zoom="${id}">${esc(label)}</button>`).join("")}</div>
        </div>
        <!-- "How many of you tonight?": ABOVE the moods, as the user
             approved it. Hidden when nothing in the pile is played with
             anyone — a question with no answer is the near-empty section the
             taste rule hides. -->
        <div class="bl-party" id="bl-party" hidden>
          <span class="bl-party-q">${icon("users", { size: 14 })}How many of you tonight?</span>
          <div class="bl-party-n" id="bl-party-n">${PLAYER_CHIPS.map((c) =>
            `<button class="bl-opt" data-party="${c.n}">${esc(c.label)}</button>`).join("")}</div>
          <span class="bl-party-read" id="bl-party-read"></span>
        </div>
        <div class="bl-bar">
          <div class="bl-sorts" id="bl-sorts">${PILE_SORTS.map((s, i) =>
            `<button class="bl-opt${i === 0 ? " on" : ""}"
               data-sort="${s.id}">${esc(s.label)}</button>`).join("")}</div>
          <span class="bl-sep"></span>
          <div class="bl-moods" id="bl-moods">${MOODS.map((m) =>
            `<button class="bl-opt" data-mood="${m.id}">${esc(m.label)}</button>`).join("")}</div>
          <!-- Requested in review: "Make that also be a Filtering
               Option in the Backlog." Filled in once /api/tags lands, and it
               stays empty (with its separator hidden) when nothing in the pile
               is tagged. -->
          <span class="bl-sep" id="bl-tagsep" hidden></span>
          <div class="bl-tags" id="bl-tags"></div>
          <span class="bl-sep"></span>
          <!-- Amnesty (w3-abandoned-amnesty): the same "take it off the pile"
               write as the hero's button, for a sitting rather than a game. -->
          <button class="bl-opt" id="bl-amnesty"
            data-tip="Pick several games and take them all off the pile at once">Clear out…</button>
        </div>
        </div>
        <!-- Large is a READING view (check-74): "a big Horizontal Card at the
             Left and at the Right theres a Trailer, Screenshots, Description".
             It sits above the wall rather than replacing it, so moving through
             the pile still drives what you are reading. -->
        <div class="bl-read-panel" id="bl-readpanel" hidden></div>
        <div class="bl-wall" id="bl-wall"></div>
        <div class="bl-empty" id="bl-empty" hidden></div>
      </section>
    </div>`;

  const root = view.querySelector("#bl-root");
  let games = [];
  try { games = await getGames(); }
  catch {
    if (view.isConnected) {
      view.querySelector("#bl-wall").innerHTML =
        `<p class="hint">Couldn't load your library.</p>`;
    }
    return;
  }
  if (!view.isConnected) return;
  const settings = await getSettings().catch(() => ({}));
  // names + colours for the tag filter; an offline failure just means the row
  // stays empty, which is the same as having no tags
  const tags = await getTags().catch(() => []);
  const display = settings.display ?? {};
  // the user's per-surface art choices, for the Large reading panel's big card
  const gameArt = settings.game_art ?? {};
  if (!view.isConnected) return;
  games = backlogPool(games, display);

  const wall = view.querySelector("#bl-wall");
  const stage = view.querySelector("#bl-stage");
  const readout = view.querySelector("#bl-read");
  const emptyBox = view.querySelector("#bl-empty");
  const artA = view.querySelector("#bl-artA"), artB = view.querySelector("#bl-artB");
  let front = artA;
  let sortId = PILE_SORTS[0].id, mood = null, zoom = "browse", pick = 0;
  let tagId = null;                      // the tag filter, or null for all
  let party = 0;                         // "how many of you": 0 = any
  const gone = new Set();

  const shown = () => sortPile(
    applyMood(pileGames(games), mood)
      .filter((g) => tagId == null || (g.tag_ids ?? []).includes(tagId))
      .filter((g) => !party || fitsPlayers(g, party))
      .filter((g) => !gone.has(g.id)), sortId);

  // ---- filter by tag ------------------------------------------------------
  // Requested in review (a note beside a yes is a change request): "Make
  // that also be a Filtering Option in the Backlog."
  //
  // Until now the pile could only be ORDERED — four sorts, plus the mood chips,
  // which are a taxonomy orbit guesses at out of IGDB genres. A tag is the one
  // axis you wrote yourself, and it is the same colour that now rings the cover
  // on the library wall, so the two halves of this card read as one idea
  // instead of two features that happen to share a word.
  //
  // Two deliberate restraints:
  //   * only tags that are on something IN THE PILE get a button. A chip for a
  //     tag with nothing behind it is the near-empty section the taste rule
  //     says to hide, and the separator goes with it.
  //   * single-select and toggling, exactly like the moods it sits beside. A
  //     second selection model in the same bar would be two answers to "how do
  //     these controls work", and the bar is already three groups wide.
  // The dot is `.nav-dot` — the app's existing "a tag's colour, as a dot",
  // already used by the sidebar's Tags folder. Not a second one.
  const tagRow = view.querySelector("#bl-tags");
  const tagSep = view.querySelector("#bl-tagsep");
  function paintTags() {
    const live = new Set();
    for (const g of pileGames(games)) for (const id of g.tag_ids ?? []) live.add(id);
    const usable = tags.filter((t) => live.has(t.id));
    tagSep.hidden = !usable.length;
    tagRow.innerHTML = usable.map((t) =>
      `<button class="bl-opt${t.id === tagId ? " on" : ""}" data-tag="${t.id}"
         ><span class="nav-dot" style="background:${esc(t.color)}"></span>${
         esc(t.name)}</button>`).join("");
  }
  paintTags();

  // ---- how many of you tonight -----------------------------------
  // A chip keeps the games that take at least that many — players-derive.js,
  // the one answer the Library filter and couch mode read too. A game IGDB has
  // no number for is NOT on the narrowed wall (it might not fit); the line
  // beside the chips names those instead, as links to the page where the user types
  // the number once. The covers stay clean (no badge, nothing dimmed).
  const partyRow = view.querySelector("#bl-party");
  const partyRead = view.querySelector("#bl-party-read");
  partyRow.hidden = !pileGames(games).some((g) =>
    fitsPlayers(g, 2) || playersState(g) === "unknown");
  function paintParty() {
    view.querySelectorAll("#bl-party-n .bl-opt").forEach((b) =>
      b.classList.toggle("on", Number(b.dataset.party) === party));
    if (!party) { partyRead.textContent = ""; return; }
    const pile = pileGames(games).filter((g) => !gone.has(g.id));
    const fit = pile.filter((g) => fitsPlayers(g, party)).length;
    const unknown = pile.filter((g) => playersState(g) === "unknown");
    const names = unknown.slice(0, 3).map((g) =>
      `<a href="#/game/${g.id}">${esc(g.title)}</a>`).join(", ");
    partyRead.innerHTML = `<b>${fit}</b> game${fit === 1 ? "" : "s"} for ${
      esc(partyWords(party))} of you${unknown.length ? ` · <span class="bl-party-q2">?</span> ${
      unknown.length} ${unknown.length === 1 ? "doesn't" : "don't"} say how many: ${names}${
      unknown.length > 3 ? ` and ${unknown.length - 3} more` : ""}` : ""}`;
  }

  // ---- the wall -----------------------------------------------------------
  // Solve for the largest cover at which every game still fits the window.
  // Closed form is awkward (columns and rows both depend on the width), so walk
  // it down once per resize — exact, and cheap enough at 90 iterations.
  function fitAll(n, avail, room, gap) {
    for (let w = 180; w >= 40; w -= 1) {
      const cols = Math.max(1, Math.floor((avail + gap) / (w + gap)));
      if (Math.ceil(n / cols) * (Math.round(w * 1.5) + gap) <= room) return w;
    }
    return 40;
  }
  function tileSize(n) {
    const gap = 6, avail = wall.clientWidth || 1200;
    // "Fit all" FIRST: it is a promise about the whole pile, and the small-pile
    // sizes below used to answer before it was asked — 9 to 24 games came back
    // at a fixed 132px whether they fitted or not. fitAll caps at 180px itself.
    if (zoom === "all") {
      // MEASURE the room left under the hero rather than assuming it. The old
      // `innerHeight - 150` was a guess that only held while "All" deleted the
      // hero; with the hero staying (as the review asked) a guess would push
      // the last row off the bottom, which is the one thing this size exists
      // to prevent. Measured from the TOP of the page (+ the scroll), or the
      // size depended on how far down you happened to be when you clicked it.
      const top = wall.getBoundingClientRect().top + view.scrollTop;
      const room = Math.max(220, innerHeight - top - 40);
      const w = fitAll(n, avail, room, gap);
      return [w, Math.round(w * 1.5)];
    }
    if (n <= 8) return [180, 270];
    if (n <= 24) return [132, 198];
    if (zoom === "read") return [132, 198];
    const cols = Math.max(12, Math.min(26, Math.round(avail / 82)));
    const w = Math.max(58, Math.min(120, Math.floor((avail - (cols - 1) * gap) / cols)));
    return [w, Math.round(w * 1.5)];
  }
  function sizeWall() {
    if (!root.isConnected) return;
    const [w, h] = tileSize(shown().length);
    wall.style.setProperty("--bl-tile-w", `${w}px`);
    wall.style.setProperty("--bl-tile-h", `${h}px`);
  }

  // A cover is a LINK to its game — the only route from this page to a game
  // page, and the only thing here a keyboard or the couch can focus.
  function tile(g) {
    const el = document.createElement("a");
    el.className = "bl-tile";
    el.href = `#/game/${g.id}`;
    el.dataset.id = g.id;
    el.setAttribute("aria-label", g.title);
    el.innerHTML = g.cover_path
      ? `<img loading="lazy" decoding="async" src="${THUMB(g.cover_path)}"
          style="${focusStyle(g, g.cover_path)}" alt="">`
      : coverFallback(g.title, "", "bl-fallback");
    return el;
  }

  // "The pile · 12 games" once a mood or a tag narrows it (qa30-backlog-count):
  // the sidebar's Backlog number is the whole pile, so a narrowed wall had no
  // count of its own. Written here because every change to the wall comes
  // through paintWall — a filter, a game taken off, "Show everything".
  const heading = view.querySelector("#bl-h");
  function paintWall() {
    const list = shown();
    wall.replaceChildren(...list.map(tile));
    heading.textContent = mood || tagId != null || party
      ? `The pile · ${list.length} game${list.length === 1 ? "" : "s"}` : "The pile";
    paintParty();                     // its count follows the pile (a game taken off)
    sizeWall();
    // every tile here is a NEW element, so a selection made before a re-sort
    // has to be put back on it — otherwise changing the sort mid-amnesty
    // silently unticks everything while the count kept saying 23
    if (amnesty) paintPicks();
  }

  // FLIP, but only when motion is allowed: motion.css can zero a CSS animation
  // and cannot touch el.animate(), so with reduce-motion on the hovers died
  // while hundreds of covers still flew across the screen.
  function reflow(mutate) {
    if (motionReduced()) { mutate(); sizeWall(); return; }
    const before = new Map();
    for (const el of wall.children) before.set(el.dataset.id, el.getBoundingClientRect());
    mutate();
    sizeWall();
    for (const el of wall.children) {
      const a = before.get(el.dataset.id);
      if (!a || !a.width) continue;            // it was hidden: {0,0,0,0}
      const b = el.getBoundingClientRect();
      const dx = a.left - b.left, dy = a.top - b.top;
      if (!dx && !dy) continue;
      el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }],
                 { duration: 520, easing: "cubic-bezier(.22,.9,.28,1)" });
    }
  }

  // ---- the stage ----------------------------------------------------------
  function showEmpty() {
    const anyLeft = pileGames(games).some((g) => !gone.has(g.id));
    emptyBox.innerHTML = anyLeft
      ? `<h3>Nothing matches that.</h3>
         <p>No games in your pile fit that filter.</p>
         <button class="ghost" id="bl-clear">Show everything</button>`
      : `<h3>That's the lot.</h3>
         <p>Your pile is empty — there is genuinely nothing left in it.</p>`;
    emptyBox.hidden = false;
    stage.hidden = true;
    const clear = view.querySelector("#bl-clear");
    if (clear) clear.addEventListener("click", () => {
      // "Show everything" means every narrowing control, not just the moods —
      // a tag filter left on after this button would leave you looking at an
      // empty wall you were just told had been cleared
      mood = null;
      tagId = null;
      party = 0;
      view.querySelectorAll("#bl-moods .bl-opt, #bl-tags .bl-opt")
        .forEach((b) => b.classList.remove("on"));
      pick = 0;
      reflow(paintWall);
      stageGame(shown()[0]);
    });
  }

  // Which cover the hero is currently showing. Without this the hero changes
  // and nothing on the wall says which tile did it.
  //
  // Not while you are picking for amnesty: `.staged` is the very outline a
  // PICKED cover wears, so the cover under your pointer looked selected in the
  // middle of a bulk "Not for me". In that mode the ring means picked, only.
  function markPicked() {
    const list = shown();
    const id = !amnesty && list[pick] && list[pick].id;
    for (const el of wall.querySelectorAll(".bl-tile")) {
      el.classList.toggle("staged", +el.dataset.id === id);
    }
  }
  // the hero's cover, lifted and ringed — same rule as `.staged` above
  function markLit(g) {
    for (const el of wall.children) {
      el.classList.toggle("lit", !amnesty && !!g && +el.dataset.id === g.id);
    }
  }

  // The Large-mode reading panel. Built from what the pile already loaded, so
  // moving across covers reads instantly; the trailer is a LINK, not an
  // embedded player, because one iframe per hovered cover is a network request
  // per cover and nothing like the instant thing you are picturing.
  const shotsHTML = (paths) => paths.map((sp) =>
    `<img loading="lazy" src="${esc(mediaUrl(sp, WIDTHS.card))}" alt="">`).join("");
  function paintReadPanel(g) {
    const panel = view.querySelector("#bl-readpanel");
    if (!panel) return;
    panel.hidden = zoom !== "read";
    if (panel.hidden || !g) return;
    // `/api/games` rows carry no screenshots — only the single-game read
    // does — so the strip is filled in below once that answers.
    const shots = (g.screenshots || []).slice(0, 6);
    // `videos` is a JSON list of YouTube ids (igdb.py writes `video_id`s, not
    // objects): reading `.video_id` off a string left every trailer link blank
    const videos = (() => {
      try { return JSON.parse(g.videos || "[]"); } catch { return []; }
    })();
    const vid = String((videos[0] && (videos[0].video_id || videos[0].id))
      || videos[0] || "");
    const wide = artSrc(g, "home", gameArt);
    panel.innerHTML = `
      <div class="brp-card">
        ${wide ? `<img class="brp-art" src="${esc(wide)}"
                   style="${focusStyleFor(g, "home", gameArt)}" alt="">`
               : '<div class="brp-art brp-ph"></div>'}
        <div class="brp-shade"></div>
        <div class="brp-cardin">
          ${g.logo_path
            ? `<img class="brp-logo" src="${esc(mediaUrl(g.logo_path, WIDTHS.logo))}" alt="${esc(g.title)}">`
            : `<h3 class="brp-title">${esc(g.title)}</h3>`}
          <p class="brp-facts">${esc(heroFacts(g))}</p>
        </div>
      </div>
      <div class="brp-side">
        <p class="brp-desc">${esc(firstSentence(g.summary)
          || "No description yet — orbit will fill this in when it fetches details.")}</p>
        <div class="brp-shots"${shots.length ? "" : " hidden"}>${shotsHTML(shots)}</div>
        <div class="brp-meta">
          ${g.developer ? `<span>${esc(g.developer)}</span>` : ""}
          ${g.release_date ? `<span>${esc(String(g.release_date).slice(0, 4))}</span>` : ""}
          ${g.rating ? `<span>${Math.round(g.rating)} / 100</span>` : ""}
          ${g.hltb_main_secs
            ? `<span>${esc(formatPlaytime(g.hltb_main_secs))} to beat</span>` : ""}
        </div>
        ${vid
          ? `<a class="brp-trailer" href="#" data-vid="${esc(vid)}">
               ${icon("play", { size: 14 })} Watch the trailer</a>`
          : ""}
      </div>`;
    if (!shots.length) {
      panel.dataset.gid = g.id;
      getGame(g.id).then((full) => {
        // you may have moved on to another cover (or another page) meanwhile
        if (!panel.isConnected || panel.dataset.gid !== String(g.id)) return;
        const more = ((full && full.screenshots) || []).slice(0, 6);
        const box = panel.querySelector(".brp-shots");
        if (!box || !more.length) return;
        box.innerHTML = shotsHTML(more);
        box.hidden = false;
      }).catch(() => {});
    }
    const tr = panel.querySelector(".brp-trailer");
    if (tr) {
      tr.addEventListener("click", (ev) => {
        ev.preventDefault();
        openExternal(`https://www.youtube.com/watch?v=${tr.dataset.vid}`)
          .catch(() => {});
      });
    }
  }

  async function stageGame(g) {
    // Finishing your backlog is this feature WORKING. It used to be the one
    // path with no UI: an empty pile threw on the hero's artwork lookup.
    if (!g) { showEmpty(); return; }
    emptyBox.hidden = true;
    stage.hidden = false;
    const url = g.background_path || g.cover_path;
    if (url) {
      const back = front === artA ? artB : artA;
      // path built first, then wrapped: the hygiene guard wants cssUrl() as the
      // very first thing inside the CSS url(), and nesting a second template
      // literal in there puts an interpolation ahead of it
      const src = mediaUrl(url, WIDTHS.hero);
      back.style.backgroundImage = `url("${cssUrl(src)}")`;
      back.style.backgroundPosition = focusOf(g, url);
      back.classList.add("on");
      front.classList.remove("on");
      front = back;
    }
    const logo = view.querySelector("#bl-logo"), title = view.querySelector("#bl-title");
    logo.hidden = !g.logo_path;
    if (g.logo_path) logo.src = mediaUrl(g.logo_path, WIDTHS.logo);
    title.hidden = !!g.logo_path;
    title.textContent = g.title;
    view.querySelector("#bl-line").textContent = heroLine(g);
    view.querySelector("#bl-facts").textContent = heroFacts(g);
    paintReadPanel(g);
    view.querySelector("#bl-play").innerHTML = g.installed
      ? `${icon("play", { size: 15, fill: true })} Play`
      : `${icon("download", { size: 15 })} Install`;
    view.querySelector("#bl-off").innerHTML =
      `${esc(g.title)} is on your pile — <button id="bl-offbtn">take it off</button>`;
    markLit(g);

    // the page takes its colour from the artwork, scoped to this view so the
    // sidebar keeps the user's accent (the same scope Home uses)
    const accent = await extractAccent(mediaUrl(g.cover_path, WIDTHS.thumb));
    if (!root.isConnected) return;
    if (accent) applyArtAccent(accent, root); else clearArtAccent(root);
  }

  // ---- taking a game off the pile -----------------------------------------
  // "Finished it" and "Not for me" are ONE action with a two-way reason: the
  // pile shrinks either way, only the recorded verdict differs. It goes through
  // appChoice so the irreversible half finally gets asked about.
  async function takeOff(g) {
    const choice = await appChoice({
      title: `Take ${g.title} off the pile?`,
      message: "It comes off either way — this is just what to record.",
      previewSrc: mediaUrl(g.cover_path, WIDTHS.card) || null,
      options: [{ label: "Finished it", value: "completed", kind: "primary" },
                { label: "Not for me", value: "abandoned" }],
    });
    if (!choice || choice === "__cancel" || !root.isConnected) return;
    try {
      // every row behind the tile — a merged game is one game (context-menu.js)
      await patchCopies(g, { completion_status: choice });
    } catch (err) { appAlert(err.message); return; }
    if (!root.isConnected) return;
    const local = games.find((x) => x.id === g.id);
    if (local) local.completion_status = choice;
    gone.add(g.id);                        // by ID, never by index
    // …and out of an amnesty selection: it stayed counted ("23 selected") and
    // a bulk verdict would have written over the one you had just recorded
    if (chosen.delete(g.id)) amnestyBar();
    const el = wall.querySelector(`[data-id="${g.id}"]`);
    if (el) el.classList.add("leaving");
    setTimeout(() => { if (root.isConnected) reflow(paintWall); }, 260);
    const list = shown();
    markPicked();
    // the game that just left may have been the last one carrying its tag —
    // a button for a tag with nothing behind it filters the wall to nothing
    paintTags();
    stageGame(list[Math.min(pick, list.length - 1)]);
  }

  // ---- amnesty: many at once (w3-abandoned-amnesty) ------------------------
  //
  // The same write as `takeOff` and the same two verdicts — what is different
  // is the scale. A sitting can touch two hundred rows, so this one has to say
  // out loud what it is about to do, name the games, and be able to put them
  // back; and because it is a MODE, the wall stops opening game pages while it
  // is on.
  let amnesty = false;
  const chosen = new Set();               // by id — never by index (see takeOff)

  function amnestyBar() {
    // The id the router already tidies away on every route change, so the bar
    // cannot follow you to Settings with live buttons on it.
    let bar = document.getElementById("bulk-bar");
    if (!amnesty) { if (bar) bar.remove(); return; }
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "bulk-bar";
      bar.className = "bulk-bar";
      document.body.append(bar);
      bar.addEventListener("click", onBarClick);
    }
    const n = chosen.size;
    const off = n ? "" : " disabled";
    bar.innerHTML = `<span class="bulk-count">${n} selected</span>
      <button data-amn="all">Select all ${shown().length}</button>
      <button data-amn="none"${off}>Clear</button>
      <button data-amn="completed"${off}>${icon("check", { size: 14 })} Finished them</button>
      <button data-amn="abandoned" class="danger"${off}>${icon("x", { size: 14 })} Not for me</button>
      <button data-amn="off" data-bulk-done>Done</button>`;
  }

  function paintPicks() {
    for (const el of wall.querySelectorAll(".bl-tile")) {
      el.classList.toggle("picked", chosen.has(+el.dataset.id));
    }
    amnestyBar();
  }

  function enterAmnesty() {
    amnesty = true;
    dismissUndo();                        // both bars live in the same spot
    root.classList.add("bl-picking");
    view.querySelector("#bl-amnesty")?.classList.add("on");
    markPicked();                         // the hero's rings come off the wall
    markLit(null);
    paintPicks();
  }

  function exitAmnesty() {
    amnesty = false;
    chosen.clear();
    root.classList.remove("bl-picking");
    view.querySelector("#bl-amnesty")?.classList.remove("on");
    for (const el of wall.querySelectorAll(".bl-tile.picked")) {
      el.classList.remove("picked");
    }
    markPicked();                         // …and go back on the hero's cover
    markLit(shown()[pick]);
    amnestyBar();
  }

  function onBarClick(ev) {
    const btn = ev.target.closest("[data-amn]");
    if (!btn || btn.disabled) return;
    const what = btn.dataset.amn;
    if (what === "off") return exitAmnesty();
    if (what === "all") {
      // everything the wall is SHOWING — a mood filter narrows this, which is
      // the point: "clear out everything I'll never play" is a sweep, and the
      // confirm names what it caught before anything is written
      for (const g of shown()) chosen.add(g.id);
      return paintPicks();
    }
    if (what === "none") { chosen.clear(); return paintPicks(); }
    runAmnesty(what);
  }

  async function runAmnesty(status) {
    const plan = amnestyPlan(games, [...chosen], status);
    if (!plan.count) return;
    const record = status === "completed" ? "Finished it" : "Not for me";
    const many = plan.count === 1 ? "" : "s";
    const byId = new Map(games.map((g) => [g.id, g]));
    // WHICH games, as covers (a round-24 note). The names used to be run
    // together into the sentence — six of them, dot-separated — which is the
    // hardest possible way to check a selection you had just made by looking at
    // artwork. The dialog draws them; the paragraph is left to say what the
    // write actually DOES.
    const picked = plan.ids.map((id) => byId.get(id)).filter(Boolean)
      .map((g) => ({ title: g.title, cover: THUMB(g.cover_path) || null }));
    // Everything an irreversible bulk write owes you: how many, WHICH, what
    // gets written, what does not happen, and both ways back.
    const ok = await appConfirm(
      `orbit records ${plan.count === 1 ? "it" : "each of them"} as "${record}" `
      + "and they leave the pile straight away. Nothing is deleted and no game "
      + "files are touched — you can undo this for a few seconds, or change any "
      + "game later on its own page.",
      { title: `Take ${plan.count} game${many} off the pile?`,
        items: picked,
        yes: `Mark as "${record}"`, danger: status === "abandoned" });
    if (!ok || !root.isConnected) return;
    // What each TILE showed, for the undo's repaint: `plan.restore` speaks in
    // rows, one per store a merged game is owned on, which is what the server
    // needs and not what the wall draws.
    const before = new Map(plan.ids.map((id) => [id, byId.get(id)?.completion_status]));
    try { await bulkGames(plan.writes, "completion", status); }
    catch (err) { appAlert(err.message); return; }
    if (!root.isConnected) return;

    for (const id of plan.ids) {
      gone.add(id);
      const g = byId.get(id);
      if (g) g.completion_status = status;
    }
    // The sitting ends with the write: the undo bar takes this bar's place at
    // the bottom of the screen, and pressing "Clear out…" starts another.
    exitAmnesty();
    pick = 0;
    reflow(paintWall);
    stageGame(shown()[0]);
    offerUndo(`${plan.count} game${many} taken off the pile`, async () => {
      // one call per PREVIOUS status — restoring them all to "unset" would
      // quietly forget which ones you had marked "plan" or "playing"
      for (const grp of plan.restore) {
        await bulkGames(grp.ids, "completion", grp.status);
      }
      if (!root.isConnected) return;
      for (const [id, was] of before) {
        gone.delete(id);
        const g = byId.get(id);
        if (g) g.completion_status = was;
      }
      pick = 0;
      reflow(paintWall);
      stageGame(shown()[0]);
    }, { onError: (err) => appAlert(err.message) });
  }

  // ---- wiring -------------------------------------------------------------
  root.addEventListener("click", async (e) => {
    if (e.target.closest("#bl-amnesty")) {
      amnesty ? exitAmnesty() : enterAmnesty();
      return;
    }
    const tile = amnesty && e.target.closest(".bl-tile");
    if (tile) {
      e.preventDefault();          // the tile is an <a>: no game page while picking
      const id = +tile.dataset.id;
      if (chosen.has(id)) chosen.delete(id); else chosen.add(id);
      tile.classList.toggle("picked", chosen.has(id));
      amnestyBar();
      return;
    }
    const opt = e.target.closest("[data-sort],[data-mood],[data-zoom],[data-tag],[data-party]");
    if (opt) {
      if (opt.dataset.sort) {
        sortId = opt.dataset.sort;
        view.querySelectorAll("#bl-sorts .bl-opt")
          .forEach((b) => b.classList.toggle("on", b === opt));
        readout.textContent = PILE_SORTS.find((s) => s.id === sortId).note;
      } else if (opt.dataset.tag) {
        // scoped to #bl-tags for the same reason the moods are scoped to
        // #bl-moods: every group in this bar is built from .bl-opt, and an
        // unscoped query once blanked the active sort while the wall stayed
        // sorted by it
        const id = Number(opt.dataset.tag);
        tagId = tagId === id ? null : id;
        view.querySelectorAll("#bl-tags .bl-opt").forEach((b) =>
          b.classList.toggle("on", Number(b.dataset.tag) === tagId));
      } else if (opt.dataset.party) {
        // single-select and toggling, exactly like the moods below it
        const n = Number(opt.dataset.party);
        party = party === n ? 0 : n;
      } else if (opt.dataset.mood) {
        mood = mood === opt.dataset.mood ? null : opt.dataset.mood;
        // scoped: the sorts carry .bl-opt too, and an unscoped query blanked
        // the active sort while the wall stayed sorted by it
        view.querySelectorAll("#bl-moods .bl-opt")
          .forEach((b) => b.classList.toggle("on", b.dataset.mood === mood));
      } else {
        zoom = opt.dataset.zoom;
        // The hero used to be collapsed to zero height in "All". It was asked
        // for on every size ("same hero banner i wanna keep on all"), so the
        // class now only tells the layout to tighten up, never to remove it.
        root.classList.toggle("bl-zoomed-all", zoom === "all");
        view.querySelectorAll("#bl-zoom .bl-opt")
          .forEach((b) => b.classList.toggle("on", b === opt));
      }
      pick = 0;
      reflow(paintWall);
      stageGame(shown()[0]);
      return;
    }
    const cur = shown()[Math.min(pick, Math.max(0, shown().length - 1))];
    if (e.target.closest("#bl-offbtn")) { e.preventDefault(); if (cur) takeOff(cur); return; }
    if (e.target.closest("#bl-next")) {
      const list = shown();
      if (!list.length) return;
      pick = (pick + 1) % list.length;
      markPicked();
      stageGame(list[pick]);
      return;
    }
    if (e.target.closest("#bl-play")) {
      if (!cur) return;
      try { cur.installed ? await launchGame(cur.id) : await installGame(cur.id); }
      catch (err) { (await import("../repair.js")).launchFailed(cur, err); }
    }
  });

  // Pointing at a cover writes the line that is already on the page — nothing
  // appears OVER the artwork (an earlier instruction) — and now also brings
  // that game up on the hero: "you shall be able to highlight the Game and see
  // then it at the Hero Banner... Like you go through big pile and check out
  // games that look good" (check-54).
  //
  // Three things this has to get right:
  //   * a DWELL, so sweeping the mouse across a whole wall does not strobe the
  //     hero art through every one of them;
  //   * `pick` moves WITH it — Play / Not tonight read `pick`, so staging a
  //     game without moving it would leave the buttons acting on a different
  //     game than the one you are looking at. That is the whole risk here;
  //   * it STAYS on the last one you pointed at. Snapping back on mouseleave
  //     would undo the requested behaviour the moment you reach for Play.
  let hoverStage = null;
  // BOTH events: a pointer-only input (pen, touch, some remote-desktop and
  // WebView paths) never fires `mouseover`, and this was reported doing nothing
  // at all on a real machine while it worked under a real pointer here. Listening
  // to both costs nothing — `stageFromTile` is idempotent.
  const stageFromTile = (e) => {
    const el = e.target.closest(".bl-tile");
    if (!el) return;
    const g = games.find((x) => x.id === +el.dataset.id);
    if (!g) return;
    readout.innerHTML = `<b>${esc(g.title)}</b> · ${esc(heroFacts(g))}`;
    clearTimeout(hoverStage);
    hoverStage = setTimeout(() => {
      const list = shown();
      const at = list.findIndex((x) => x.id === g.id);
      if (at < 0) return;                 // filtered out under the pointer
      // Already the one on the banner? Do nothing. Every pointer event over a
      // tile lands here, and re-staging the same game re-runs the artwork
      // crossfade for no reason — which re-lays the page out and closes the
      // hover card that had just opened over it. The two features fought each
      // other until this line existed.
      if (list[pick] && list[pick].id === g.id) return;
      pick = at;
      markPicked();
      stageGame(g);
    }, 180);
  };
  wall.addEventListener("mouseover", stageFromTile);
  wall.addEventListener("pointerover", stageFromTile);
  // keyboard reaches it too — tabbing the covers is the only way through this
  // wall without a mouse, and it should drive the hero exactly the same way
  wall.addEventListener("focusin", stageFromTile);

  wall.addEventListener("mouseleave", () => {
    clearTimeout(hoverStage);
    readout.textContent = PILE_SORTS.find((s) => s.id === sortId).note;
  });

  // #view is replaced per route, so a window listener outlives the view and
  // keeps writing to a detached wall. This used to unbind itself from INSIDE
  // the handler, which only helps if another resize ever arrives — on a
  // desktop window that sits at one size all evening it never does, so a
  // listener piled up per visit. onViewGone fires on the router's exit.
  const onResize = () => { if (root.isConnected) sizeWall(); };
  addEventListener("resize", onResize);
  onViewGone(root, () => removeEventListener("resize", onResize));

  paintWall();
  stageGame(shown()[0]);

  // The card requested ON THIS PAGE (check-73: "I wanted this on the
  // Backlog") — the same singleton the library covers use, so this is a caller
  // of hover-card.js and not a third hover surface. It answers from data
  // already loaded, which is why it can appear while the banner is still
  // settling behind it.
  attachHoverCard(wall, ".bl-tile", (el) => {
    const g = games.find((x) => x.id === +el.dataset.id);
    if (!g) return "";
    const rows = [];
    let genres = [];
    try { genres = JSON.parse(g.genres || "[]"); } catch { /* bad blob */ }
    if (genres.length) {
      rows.push({ icon: icon("layers", { size: 13 }),
                  text: genres.slice(0, 3).join(" · ") });
    }
    // On the pile the useful number is how long it will TAKE, not how long you
    // have played — these are the games you have not finished.
    if (g.hltb_main_secs) {
      rows.push({ icon: icon("clock", { size: 13 }),
                  text: `${formatPlaytime(g.hltb_main_secs)} to beat` });
    }
    const secs = effectiveSecs(g);
    if (secs) {
      rows.push({ icon: icon("play", { size: 13 }),
                  text: `${formatPlaytime(secs)} in already` });
    }
    if (g.rating) {
      rows.push({ icon: icon("star", { size: 13 }),
                  text: `${Math.round(g.rating)} / 100` });
    }
    // how many can play it — the "?" said here too, where the user is looking
    const players = playersLabel(g);
    if (players) {
      rows.push({ icon: icon("users", { size: 13 }),
                  text: playersState(g) === "unknown"
                    ? "? players — type it once on its page" : players });
    }
    rows.push({ icon: icon(g.installed ? "check" : "download", { size: 13 }),
                text: g.installed ? "Ready to play" : "Needs installing" });
    return hoverCardHTML({
      title: g.title,
      body: firstSentence(g.summary) || "",
      bodyMuted: !g.summary,
      rows,
    });
  });

}
