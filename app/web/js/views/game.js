import { appAlert, appConfirm, appPrompt, appChoice } from "../dialogs.js";
import { addJournalEntry, applyArt, applyArtSurface, artOptions, createUserCollection, deleteGame,
         deleteJournalEntry, getAchievements, getCaptures, getDlc, getDlcPrices, setManualAchievement,
         getGame, getHltb, getJournal, getSettings, patchSettings,
         getSaveBackup, getStoreExtras, getUserCollections,
         installGame, launchGame, localizeGameArt, matchGame, metadataRefresh, metadataSearch,
         metadataStatus, openExternal, openGameFolder, patchGame, pickFile,
         pickFolder, relinkGame, removeSaveBackup, resetInfo, restoreSaveBackup,
         runSaveBackup, setSaveBackup, updateUserCollectionGames } from "../api.js";
import { providerLabel } from "../labels.js";
import { icon } from "../icons.js";
import { sourceBadge } from "../brands.js";
import { controllerState, controllerShort, controllerLabel } from "../controller.js";
import { extractAccent } from "../art-color.js";
import { effectiveSecs, lastPlayedMax } from "../game-signals.js";
import { applyArtAccent } from "../theme.js";
import { artSrc, setArt, isCustom, hasRemoteArt, mediaUrl, WIDTHS } from "../game-art.js";
import { onViewGone } from "../router.js";
import { mountTagEditor } from "../tag-editor.js";
import { revealOnScroll } from "../reveal.js";
import { playTrailer, trailerThumb, watchOnYouTube } from "../trailer.js";
import { attachStripNav } from "../strip-nav.js";
import { attachHoverCard, hoverCardHTML } from "../hover-card.js";
import { esc, cssUrl, formatPlaytime, formatDate } from "../text.js";
import { fmtMoney } from "../money.js";

const MP_LABELS = { none: "Singleplayer only", lan: "LAN multiplayer",
  online: "Online multiplayer", lan_online: "LAN + Online", unknown: "Unknown" };
const CTRL_LABELS = { unknown: "Controller: unknown", full: "Controller: full",
  partial: "Controller: partial", none: "Controller: none (keyboard only)" };
const COMPLETION_LABELS = { unset: "Unset", plan: "Plan to play",
  playing: "Playing", beaten: "Beaten", completed: "Completed",
  abandoned: "Abandoned" };
const COMPLETION_ORDER = ["unset", "plan", "playing", "beaten", "completed", "abandoned"];

const fmtDur = (secs) => formatPlaytime(secs) ?? "—";
const fmtDate = (iso) => formatDate(iso) ?? "—";

function num(n) { return Number(n).toLocaleString(); }

function stars(rating) {
  if (rating == null) return "";
  const filled = Math.round(rating / 20);
  // IGDB's `rating` is its users + critics blend. It used to say "critic score"
  // while the rail's own Critics row (`critics_rating`) showed a different number
  // for the same game — 54 beside 68 on Clockwork Captain (V2-04).
  return `<span class="stars" data-tip="${Math.round(rating)}/100 rating (users + critics)">`
    + "★".repeat(filled) + "☆".repeat(5 - filled) + "</span>";
}

function milestones(g) {
  const out = [];
  // account-aware (unlike "Your time here" right above, which deliberately
  // shows only what orbit timed): a Steam game with 300 h synced was earning
  // no trophies at all while the rail next to it printed "300 h on Steam"
  const secs = effectiveSecs(g);
  for (const hours of [10, 50, 100, 300]) {
    if (secs >= hours * 3600) {
      out.push(`<li class="milestone">${icon("trophy", { size: 15 })} Reached ${hours} hours played</li>`);
    }
  }
  return out.reverse().join("");
}

function activityFeed(g) {
  const sessions = g.sessions.map((s) =>
    `<li>${icon("play", { fill: true, size: 13 })} Played for <b>${fmtDur(s.duration_secs)}</b>
        <time>${fmtDate(s.ended_at)}</time></li>`).join("");
  const added = `<li>${icon("plus", { size: 14 })} Added to library <time>${fmtDate(g.added_at)}</time></li>`;
  return milestones(g) + sessions + added;
}

// Right-rail "quick facts" rows (release, dev, pub, genre, style, critics).
// The developer is a LINK to their studio page (wave 4, resolved by name).
function factRows(g) {
  const rows = [
    ["Release", g.release_date],
    ["Developer", g.developer, "dev-link"],
    ["Publisher", g.publisher],
    ["Genre", JSON.parse(g.genres ?? "[]").join(", ") || null],
    ["Style", JSON.parse(g.themes ?? "[]").join(", ") || null],
    ["Critics", g.critics_rating ? `${Math.round(g.critics_rating)} / 100` : null],
    ["On disk", g.install_size_bytes
      ? `${(g.install_size_bytes / 1e9).toFixed(1)} GB` : null],
  ];
  return rows.filter(([, v]) => v)
    .map(([k, v, cls]) => `<div class="fact-row"><span>${k}</span><b${cls
      ? ` class="${cls}" data-tip="See everything this studio made"` : ""}>${esc(v)}</b></div>`)
    .join("") || `<div class="rail-empty">No details yet — Refresh metadata from the ⋯ menu.</div>`;
}

// "Your story" (wave 5) — your own history with this one game.
// Facts orbit can't know simply don't render (honest by design).
function storyRows(g) {
  const rows = [];
  if (g.added_at) {
    rows.push(["In your library since", fmtDate(g.added_at)]);
  }
  // from EVERY session (the server's summary), not the newest fifty
  if (g.longest_session_secs > 0) {
    rows.push(["Longest sitting here", fmtDur(g.longest_session_secs)]);
  }
  rows.push(["Journal notes", `<span id="story-journal">–</span>`]);
  rows.push(["Your captures", `<span id="story-captures">–</span>`]);
  return rows.map(([k, v]) =>
    `<div class="fact-row"><span>${k}</span><b>${v}</b></div>`).join("");
}

// "Your time here" — honest about empty data (it looked like cards weren't
// loading, because there's almost no playtime; Epic/GOG/Battle.net don't report hours).
// Wave 8 adds ✎ hand-added hours (folder games / offline play) — shown as
// yours, never mixed into tracked sessions.
function timeBlock(g) {
  const played = g.total_playtime_secs > 0;
  const acct = g.account_playtime_secs;
  let html = played
    ? `<div class="rail-stat big"><b>${fmtDur(g.total_playtime_secs)}</b><span>played here</span></div>`
    : `<div class="rail-empty">Not played here yet.</div>`;
  // League: orbit records its matches AND its client (lobby, queue, champ
  // select). The client figure is the time OUTSIDE matches, so the two add up
  // and no minute is shown twice; the Settings switch picks which one
  // "played here" (and every other page) counts.
  const split = g.playtime_split;
  if (split) {
    html += `<div class="rail-stat"><b>${fmtDur(split.match_secs)}</b><span>in matches</span></div>`;
    html += `<div class="rail-stat"><b>${fmtDur(split.client_secs)}</b><span>in the client, outside matches</span></div>`;
    html += `<div class="rail-why">${split.counts_client
      ? "“Played here” counts both."
      : "“Played here” counts matches only."} Change it in Settings › Automation.</div>`;
  }
  if (g.manual_playtime_secs > 0) {
    html += `<div class="rail-stat"><b>${fmtDur(g.manual_playtime_secs)}</b><span>added by you</span></div>`;
  }
  if (acct) {
    html += `<div class="rail-stat"><b>${fmtDur(acct)}</b><span>on ${esc(providerLabel(g.provider))}</span></div>`;
  } else if (!played) {
    html += `<div class="rail-why">${g.provider === "steam"
      ? "Launch it here to start tracking your hours."
      : `${providerLabel(g.provider)} doesn't report playtime — launch it here to track time.`}</div>`;
  }
  // the NEWER of orbit's own and the account's date — `??` took orbit's whenever it
  // existed, so a Steam session after it was ignored (a game showed an older
  // date than Steam's own) — and the same one definition every other page reads
  html += `<div class="rail-stat sm"><b>${fmtDate(lastPlayedMax(g))}</b><span>last played</span></div>`;
  // every launch, counted by the server — `g.sessions` is the newest fifty
  // sittings only, so its length stopped at 50
  html += `<div class="rail-stat sm"><b>${num(g.session_count)}</b><span>${
    g.session_count === 1 ? "session" : "sessions"}</span></div>`;
  return html;
}

// d = {name, cover, url, shape} (unified by the /dlc endpoint — IGDB or Steam).
// A Steam DLC's picture is its 460x215 header: drawn in a poster tile it lost
// two thirds of itself, so a "wide" one gets a tile its own shape.
function dlcCard(d) {
  const el = document.createElement("article");
  el.className = `mini-poster dlc-card${d.shape === "wide" ? " wide" : ""}`;
  el.dataset.tip = d.name || "";
  el.innerHTML = (d.cover
    ? `<img loading="lazy" src="${esc(d.cover)}" alt="">`
    : `<div class="ph"><span>${esc(d.name)}</span></div>`)
    + `<div class="mini-cap">${esc(d.name)}</div>`;
  if (d.url) {
    el.addEventListener("click", async () => {
      try { await openExternal(d.url); } catch (err) { appAlert(err.message); }
    });
  }
  return el;
}

// The newest renderGame() call is the only one allowed to paint. ~11 call sites
// re-draw the page into the SAME #view after an edit, and every fire-and-forget
// fetch below queries `view` AFTER its await — so a slow answer from the previous
// draw landed in the new one (two price chips on every DLC card). `view.isConnected`
// cannot see that: the node is the same one (V2-11).
let renderSeq = 0;

// Document listeners of whichever game page is on screen. renderGame() re-draws
// into the same #view, so a listener bound per draw would stack; this keeps ONE set
// and drops it when the page goes (the rule: no per-render document listeners).
let unbindPage = null;
let boundView = null;
function bindPageListeners(view, bind) {
  unbindPage?.();
  unbindPage = bind();
  if (boundView !== view) {
    boundView = view;
    onViewGone(view, () => { unbindPage?.(); unbindPage = null; boundView = null; });
  }
}

export async function renderGame(view, params) {
  const id = Number(params[0]);
  const gen = ++renderSeq;
  const stale = () => gen !== renderSeq || !view.isConnected;
  const { loadingPane } = await import("../loading.js");
  if (stale()) return;
  view.innerHTML = loadingPane();
  let g;
  try { g = await getGame(id); } catch { if (!stale()) location.hash = "#/"; return; }
  if (stale()) return;
  const playActions = JSON.parse(g.play_actions ?? "[]");

  // the game's OWN page uses the `hero` surface — a picture chosen for a Home
  // card must not follow you here, which is the whole point of the split
  let gameArt = {};
  try { gameArt = (await getSettings()).game_art ?? {}; } catch { /* defaults */ }
  if (stale()) return;
  let hero = artSrc(g, "hero", gameArt) || null;
  // Deliberately NOT resized: screenshots average 71 KB (measured over a
  // couple of thousand of them), so there is nothing to win — and these same URLs
  // are what the lightbox opens, where the whole picture IS the point.
  const shots = (g.screenshots ?? []).map((p) => mediaUrl(p));
  const videos = JSON.parse(g.videos ?? "[]");

  // gallery media: the trailer (click-to-play) first, then screenshots
  const media = [];
  if (videos.length) {
    media.push({ type: "video", id: videos[0],
      thumb: `https://i.ytimg.com/vi/${esc(videos[0])}/hqdefault.jpg` });
  }
  for (const s of shots) media.push({ type: "shot", src: s, thumb: s });

  const cta = g.installed
    ? `<button id="play" class="play-big" data-tip="Launch ${esc(g.title)}">${icon("play", { fill: true })} Play</button>`
    : g.owned
      ? `<button id="install" class="play-big" data-tip="Send to ${esc(providerLabel(g.provider))} to download">${icon("download")} Install</button>`
      : `<button id="play" class="play-big" disabled data-tip="Not installed on this PC">${icon("play", { fill: true })} Play</button>`;

  view.innerHTML = `
  <div class="game-page">
    <div class="hero${hero ? "" : " hero-fallback"}"
         ${hero ? `style="background-image:url('${cssUrl(hero)}')"` : ""}></div>
    <div class="hero-shade"></div>
    <div class="game-content">
      <header class="game-top">
        <button id="back" class="back-pill" data-tip="Back to where you were">${icon("back", { size: 16 })} Back</button>
        <div class="game-top-actions">
          <div class="edit-menu">
            <button id="edit-btn" class="icon-btn" data-tip="More actions">${icon("more")}</button>
            <div id="edit-dropdown" hidden>
              <button id="refresh-meta">${icon("refresh", { size: 15 })} Refresh metadata</button>
              <button id="fix-match">${icon("search", { size: 15 })} Fix match — wrong game?</button>
              <div class="menu-sep"></div>
              <button id="change-cover">${icon("image", { size: 15 })} Change cover…</button>
              <button id="change-bg">${icon("image", { size: 15 })} Change background…</button>
              <button id="edit-info">${icon("edit", { size: 15 })} Edit info…</button>
              <button id="manage-collections">${icon("bookmark", { size: 15 })} Add to collection…</button>
              <button id="open-folder">${icon("folder", { size: 15 })} Open install folder</button>
              <button id="relink-game">${icon("refresh", { size: 15 })} Re-link game…</button>
              <button id="launch-opts">${icon("settings", { size: 15 })} Launch options…</button>
              <button id="make-shortcut">${icon("external", { size: 15 })} Create desktop shortcut</button>
              <button id="toggle-hidden">${icon("eyeOff", { size: 15 })} ${g.hidden ? "Unhide game" : "Hide game"}</button>
              ${g.provider === "manual"
                ? `<button id="delete-game" class="danger">${icon("trash", { size: 15 })} Delete game</button>` : ""}
            </div>
          </div>
        </div>
      </header>

      <div class="game-head">
        ${sourceBadge(g.provider)}
        ${g.logo_path ? `<img class="game-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="${esc(g.title)}">`
                      : `<h1>${esc(g.title)}</h1>`}
        <div class="game-sub">
          ${stars(g.rating)}
          <span class="my-rating" data-tip="Your rating">${[1, 2, 3, 4, 5].map((n) =>
            `<button class="my-star${(g.user_rating ?? 0) >= n ? " set" : ""}"
                     data-n="${n}">★</button>`).join("")}</span>
          <span class="chip">${esc(providerLabel(g.provider))}</span>
          <span class="chip ctrl-chip ctrl-${controllerState(g)}" data-tip="${esc(controllerLabel(controllerState(g)))}">${
            icon(controllerState(g) === "none" ? "keyboard" : "gamepad", { size: 14 })} ${esc(controllerShort(controllerState(g)))}</span>
          ${/* The tip goes on a WRAPPER, never on the <select> itself: a
                replaced element renders no ::after at all, so both of these
                explained themselves to nobody for as long as they have
                existed (the no-native-OS-surface family, found round 13 by the
                clipped-tooltip sweep). The ids stay put, so the handlers
                below never notice. */""}
          <span class="tip-wrap" data-tip="Multiplayer support (you can correct this)">
            <select id="mp">${Object.entries(MP_LABELS).map(([v, label]) =>
            `<option value="${v}" ${g.multiplayer === v ? "selected" : ""}>${label}</option>`).join("")}
            </select></span>
          <span class="tip-wrap" data-tip="Controller support (auto-filled from Steam; you can correct it)">
            <select id="ctrl">${Object.entries(CTRL_LABELS).map(([v, label]) =>
            `<option value="${v}" ${(g.controller_support ?? "unknown") === v ? "selected" : ""}>${label}</option>`).join("")}
            </select></span>
          ${g.match_status === "needs_review"
            ? '<span class="chip warn-chip">match needs review</span>' : ""}
        </div>
        <div class="game-cta">${cta}
          <button id="fav-toggle" class="fav-btn${g.favorite ? " on" : ""}"
            data-tip="${g.favorite ? "Remove from favorites" : "Add to favorites"}">${icon("heart", { fill: !!g.favorite })}</button>
          ${/* Set as wallpaper: your art on your desktop, beside Play (the
                approved concept). Only where there is a banner to put there. */""}
          ${hero ? `<button id="wallpaper-btn" class="wp-btn"
            data-tip="Put this picture on your desktop">${icon("monitor")} Set as wallpaper</button>` : ""}
          ${playActions.map((a, i) => `<button class="play-action" data-i="${i}"
            data-tip="Launch ${esc(a.name)}">${esc(a.name)}</button>`).join("")}
        </div>
        <div class="game-tags" id="game-tags"></div>
        <div class="completion-seg" id="completion" data-tip="Your progress with this game">
          ${COMPLETION_ORDER.map((v) => `<button data-v="${v}"
            class="${g.completion_status === v ? "on" : ""}">${esc(COMPLETION_LABELS[v])}</button>`).join("")}
        </div>
        <div class="jr-ribbon" id="jr-ribbon" hidden></div>
      </div>

      <div class="game-main">
        <div class="game-left">
        <div class="game-gallery">
          ${media.length ? `
            <div class="gallery-feature" id="gallery-feature"></div>
            <div class="strip-wrap"><div class="gallery-film" id="gallery-film"></div></div>`
            : `<div class="gallery-empty">${icon("image", { size: 30 })}
                 <p>No screenshots or trailer yet</p>
                 <span>Refresh metadata from the ⋯ menu to fetch media.</span></div>`}
        </div>

        ${g.summary ? `<section class="panel about-panel">
          <h2>About this game</h2>
          <p class="summary">${esc(g.summary)}</p>
        </section>` : ""}

        <section class="panel" id="updates-section" hidden>
          <h2>Updates</h2>
          <div id="updates-list"></div>
        </section>

        <section class="panel dlc-section" id="dlc-section" hidden>
          <h2>DLC &amp; expansions</h2>
          <div class="strip-wrap"><div class="home-strip dlc-strip" id="dlc-strip"></div></div>
        </section>

        <section class="panel" id="similar-section" hidden>
          <h2>More like this — from your shelf</h2>
          <div class="strip-wrap"><div class="home-strip sim-strip" id="similar-strip"></div></div>
        </section>

        <section class="panel ach-section" id="ach-section" hidden>
          <h2>Achievements <span class="ach-count" id="ach-count"></span></h2>
          <div class="ach-bar"><span id="ach-fill"></span></div>
          <p class="ach-note" id="ach-note" hidden></p>
          <div class="ach-grid" id="ach-grid"></div>
        </section>

        <section class="panel cap-section" id="cap-section" hidden>
          <h2>Your captures <span class="jr-hint" id="cap-count"></span></h2>
          <div class="cap-grid" id="cap-grid"></div>
          <button id="cap-more" class="ghost" hidden>Show all</button>
        </section>

        <section class="panel journal-panel">
          <h2>Journal <span class="jr-hint">notes to your future self — where you
            left off, what's next</span></h2>
          <div class="jr-composer">
            <div class="jr-chips">
              <button class="jr-chip on" data-kind="left_off">Where I left off</button>
              <button class="jr-chip" data-kind="next">What's next</button>
              <button class="jr-chip" data-kind="idea">Idea</button>
            </div>
            <textarea id="jr-text" rows="2"
              placeholder="e.g. Docked at Tangaroa — the engine blueprint is in the barrel by the crane."></textarea>
            <button id="jr-save">${icon("plus", { size: 14 })} Add entry</button>
          </div>
          <div id="jr-entries" class="jr-entries"></div>
        </section>

        <section class="panel notes-panel">
          <h2>My notes</h2>
          <textarea id="game-notes" class="game-notes"
            placeholder="Private notes — builds, where you left off, mod lists…">${esc(g.notes ?? "")}</textarea>
        </section>

        <section class="panel save-bk-panel">
          <h2>Save backups</h2>
          <div id="save-bk-body"></div>
        </section>

        <section class="panel activity-panel">
          <h2>Activity</h2>
          <ul class="activity">${activityFeed(g)}</ul>
        </section>
        </div>

        <aside class="game-rail">
          <section class="rail-card">
            <h3>Your time here</h3>
            ${timeBlock(g)}
            <button id="add-hours" class="ghost" style="margin-top:8px"
              data-tip="Folder games and offline play escape tracking — correct it by hand">
              ✎ Add hours</button>
          </section>
          <section class="rail-card live-card" id="live-extras" hidden>
            <h3>On Steam</h3>
            <div class="live-body"></div>
          </section>
          <section class="rail-card" id="hltb-card" hidden>
            <h3>How long to beat</h3>
            <div class="hltb-body"></div>
          </section>
          <section class="rail-card">
            <h3>Details</h3>
            <div class="facts">${factRows(g)}</div>
          </section>
          <section class="rail-card" id="story-card">
            <h3>Your story</h3>
            <div class="story-body">${storyRows(g)}</div>
          </section>
          <section class="rail-card" id="pcgw-card" hidden>
            <h3>Fixes &amp; extras</h3>
            <div class="pcgw-body"></div>
          </section>
        </aside>
      </div>
    </div>

    <div id="art-modal" class="overlay" hidden>
      <div class="modal art-modal">
        <h2 id="art-modal-title">Choose art</h2>
        ${/* Where a background applies. A review note: "i only want this backround
             when im in the game Card or for example just seing it on home row."
             Shown for backgrounds only — a cover is the same picture wherever
             it appears, so asking there would be a question with one answer. */""}
        <div id="art-where" class="art-where" hidden>
          <span class="aw-lbl">Use it</span>
          <span class="aw-seg">
            <button class="aw-opt active" data-surface="all">Everywhere</button>
            <button class="aw-opt" data-surface="hero">Only on this page</button>
            <button class="aw-opt" data-surface="home">Only on big Home cards</button>
            <button class="aw-opt" data-surface="card">Only on small cards</button>
          </span>
        </div>
        <ul id="art-grid" class="art-grid"></ul>
        <p id="art-hint" class="hint"></p>
        <div class="row">
          <button id="art-close" class="ghost">Close</button>
          <button id="art-reset" class="ghost" hidden>Back to automatic</button>
        </div>
      </div>
    </div>
    <div id="info-modal" class="overlay" hidden>
      <div class="modal">
        <h2>Edit info</h2>
        ${/* The values are filled by fillInfoForm() — on draw AND on every open — so
              Cancel can't leave typed text behind for the next Save to lock (V2-08). */""}
        <label>Title <input id="ed-title"></label>
        <label>Release date <input id="ed-release" placeholder="2024-08-20"></label>
        <label>Developer <input id="ed-dev"></label>
        <label>Publisher <input id="ed-pub"></label>
        <label>Genres <input id="ed-genres" placeholder="comma, separated"></label>
        <label>Summary <textarea id="ed-summary" rows="4"></textarea></label>
        <label>Sort as <input id="ed-sortas" placeholder="e.g. Witcher 3 (blank = automatic)"></label>
        <p id="ed-error" class="hint"></p>
        <div class="row">
          <button id="ed-save">Save</button>
          <button id="ed-cancel" class="ghost">Cancel</button>
          <span class="spacer"></span>
          <button id="ed-reset" class="ghost" data-tip="Forget all manual edits and chosen art, then refetch">Reset to fetched data</button>
        </div>
      </div>
    </div>
    <div id="lightbox" hidden><img alt=""></div>
    <div id="match-modal" hidden>
      <div class="modal">
        <h2>Fix match</h2>
        <input id="match-q" type="search" value="${esc(g.title)}">
        <ul id="match-results"></ul>
        <button id="match-close" class="ghost">Close</button>
      </div>
    </div>
    <div id="coll-modal" class="overlay" hidden>
      <div class="modal">
        <h2>Add to collections</h2>
        <ul id="coll-list" class="coll-pick"></ul>
        <div class="row">
          <input id="coll-new" placeholder="New collection name…">
          <button id="coll-create">Create &amp; add</button>
        </div>
        <button id="coll-close" class="ghost">Done</button>
      </div>
    </div>
    <div id="launchopts-modal" class="overlay" hidden>
      <div class="modal">
        <h2>Launch options</h2>
        <label>Launch arguments
          <input id="lo-args" placeholder="-windowed -dx11" value="${esc(g.launch_args ?? "")}"></label>
        <label class="check-row"><input type="checkbox" id="lo-nosplash"
          ${g.no_splash ? "checked" : ""}> <span>Skip the launch splash for this
          game <span class="hint">(for games that boot instantly)</span></span></label>
        <p class="label">Extra play buttons — e.g. a config tool or mod
          launcher that shows up next to Play</p>
        <div id="lo-actions"></div>
        <div class="row">
          <button id="lo-add" class="ghost">+ Pick a program…</button>
          <button id="lo-add-url" class="ghost">+ Add a web link</button>
        </div>
        <p class="label">Sidekick apps — started WITH the game (Discord, a mod
          manager…), skipped if already running</p>
        <div id="lo-kicks"></div>
        <button id="lo-kick-add" class="ghost">+ Pick an app…</button>
        <p id="lo-error" class="hint"></p>
        <div class="row">
          <button id="lo-save">Save</button>
          <button id="lo-cancel" class="ghost">Cancel</button>
        </div>
      </div>
    </div>
  </div>`;

  // wash the whole page in the game's own colour (cleared on navigation away).
  // The ?v= stamp is the row's own updated_at: replacing a custom background
  // reuses the same filename, and the colour is memoised by URL — the page
  // kept the previous artwork's tint until orbit restarted.
  const washPage = () => {
    if (!hero) return;
    const stamp = encodeURIComponent(g.updated_at || "");
    extractAccent(hero.includes("?") ? hero : `${hero}?v=${stamp}`)
      .then((rgb) => { if (rgb && !stale()) applyArtAccent(rgb); });
  };
  washPage();

  // V2-02: a per-place choice saved the OLD way is the artwork site's URL — a
  // cross-origin picture taints the canvas the wash above is read from (so this
  // page never got one) and is blank offline. Move every such choice onto disk,
  // once, in the background: a slow or dead network never holds the page, and a
  // download that fails just leaves the URL, which works while you are online.
  if (hasRemoteArt(gameArt)) {
    localizeGameArt().then(({ game_art }) => {
      if (stale() || !game_art) return;
      gameArt = game_art;
      const fresh = artSrc(g, "hero", gameArt) || null;
      if (fresh && fresh !== hero) {
        hero = fresh;
        view.querySelector(".hero")?.style.setProperty(
          "background-image", `url('${cssUrl(hero)}')`);
        washPage();
      }
    }).catch(() => { /* fail-soft */ });
  }

  // the Edit-info form always opens on the game's CURRENT values (V2-08)
  const fillInfoForm = () => {
    const set = (sel, v) => { view.querySelector(sel).value = v ?? ""; };
    set("#ed-title", g.title);
    set("#ed-release", g.release_date);
    set("#ed-dev", g.developer);
    set("#ed-pub", g.publisher);
    set("#ed-genres", JSON.parse(g.genres ?? "[]").join(", "));
    set("#ed-summary", g.summary);
    set("#ed-sortas", g.sort_as);
    view.querySelector("#ed-error").textContent = "";
  };
  fillInfoForm();

  mountTagEditor(view.querySelector("#game-tags"), id);

  const openLightbox = (src) => {
    const box = view.querySelector("#lightbox");
    box.querySelector("img").src = src;
    box.hidden = false;
  };

  // ---- media gallery: feature pane + thumbnail filmstrip (Steam-style) ----
  const feature = view.querySelector("#gallery-feature");
  const film = view.querySelector("#gallery-film");
  if (feature && film) {
    let shown = 0;                          // which tile the feature pane shows
    const showFeature = (idx, play = false) => {
      shown = idx;
      const m = media[idx];
      if (m.type === "video") {
        feature.innerHTML = `<div class="feature-poster" style="background-image:url('${cssUrl(m.thumb)}')">
          <button class="feature-playbtn" data-tip="Play trailer">${icon("play", { fill: true, size: 26 })}</button></div>`;
        const poster = feature.querySelector(".feature-poster");
        poster.querySelector(".feature-playbtn")
          .addEventListener("click", () => showFeature(idx, true));
        if (play) {
          // The poster stays up until the trailer really plays — Steam's own
          // first, YouTube as fallback (trailer.js). If neither starts (offline,
          // YouTube's "not a bot" wall) the button becomes the way out instead.
          poster.classList.add("loading");
          playTrailer(feature, { owner: `games/${id}`, youtube: m.id,
            className: "feature-video", muted: false, loop: false, controls: true,
            stillWanted: () => !stale() && shown === idx && poster.isConnected,
            onFail: () => {
              poster.classList.remove("loading");
              poster.replaceChildren(m.id ? watchOnYouTube(m.id)
                : Object.assign(document.createElement("span"),
                  { className: "feature-none", textContent: "The trailer couldn't be played right now." }));
            } }).then((el) => { if (el) poster.remove(); });
        }
      } else {
        feature.innerHTML = `<img class="feature-img" src="${esc(m.src)}" alt="">`;
        feature.querySelector(".feature-img").addEventListener("click", () => openLightbox(m.src));
      }
      [...film.children].forEach((c, i) => c.classList.toggle("active", i === idx));
    };
    const paintFilm = () => film.replaceChildren(...media.map((m, i) => {
      const t = document.createElement("button");
      t.className = "film-thumb" + (m.type === "video" ? " is-video" : "");
      t.innerHTML = `<img loading="lazy" src="${esc(m.thumb)}" alt="">`
        + (m.type === "video" ? `<span class="film-play">${icon("play", { fill: true, size: 15 })}</span>` : "");
      t.addEventListener("click", () => showFeature(i));
      return t;
    }));
    paintFilm();
    showFeature(0);
    attachStripNav(film);
    // Steam's trailer, when the game has one, takes the trailer tile: its own
    // thumbnail instead of YouTube's, or a trailer tile where there was none.
    trailerThumb(`games/${id}`).then((thumb) => {
      if (!thumb || stale() || !film.isConnected) return;
      const busy = feature.querySelector(".feature-video, .feature-poster.loading");
      if (media[0]?.type === "video") media[0].thumb = thumb;
      else { media.unshift({ type: "video", id: null, thumb }); shown += 1; }
      paintFilm();
      // Repaint the pane only while it shows the trailer tile at rest; never
      // under a trailer that is playing, or over a screenshot you picked.
      if (shown === 0 && !busy) showFeature(0);
      else [...film.children].forEach((c, i) => c.classList.toggle("active", i === shown));
    });
  }

  // ---- DLC strip: IGDB dlcs/expansions, or live-resolved Steam add-ons ----
  // A quiet best-price chip lands on each card once ITAD answers (S11).
  const priceDlcStrip = async (list, strip) => {
    const prices = await getDlcPrices(list.map((d) => d.name)).catch(() => ({}));
    if (stale()) return;
    [...strip.children].forEach((el, i) => {
      const p = prices[list[i]?.name];
      if (!p || p.cents == null || el.querySelector(".dlc-price")) return;
      const tag = document.createElement("span");
      tag.className = "dlc-price" + (p.cut ? " cut" : "");
      tag.textContent = fmtMoney(p.cents)
        + (p.cut ? ` · −${p.cut}%` : "");
      el.append(tag);
    });
  };
  getDlc(id).then((list) => {
    if (stale() || !list || !list.length) return;
    const strip = view.querySelector("#dlc-strip");
    strip.replaceChildren(...list.map(dlcCard));
    // one source per list (IGDB or Steam), so the strip takes its shape too
    strip.classList.toggle("wide", list.some((d) => d.shape === "wide"));
    view.querySelector("#dlc-section").hidden = false;
    attachStripNav(strip);
    priceDlcStrip(list, strip);           // fail-soft, lands async
  }).catch(() => { /* fail-soft: the page is complete without DLC */ });

  // ---- save-game backups ----
  async function renderSaveBackups() {
    const body = view.querySelector("#save-bk-body");
    if (!body) return;
    let data;
    try { data = await getSaveBackup(id); } catch { return; }
    if (stale()) return;
    if (!data.config) {
      body.innerHTML = `<p class="hint">Snapshot this game's saves (on exit +
        on demand, no cloud). orbit finds the save folder for you.</p>
        <button id="sb-setup">${icon("sparkles", { size: 15 })} Set up backups</button>`;
      // Round 2: no more digging through folders — orbit looks the
      // save location up (PCGamingWiki) and offers what actually exists;
      // Browse stays as the fallback.
      body.querySelector("#sb-setup").addEventListener("click", async () => {
        const btn = body.querySelector("#sb-setup");
        btn.disabled = true;
        btn.textContent = "Looking for the save folder…";
        let found = [];
        try {
          const { getSaveCandidates } = await import("../api.js");
          found = (await getSaveCandidates(id)).candidates || [];
        } catch { /* fall through to Browse */ }
        btn.disabled = false;
        btn.innerHTML = `${icon("sparkles", { size: 15 })} Set up backups`;
        try {
          let path = null;
          if (found.length) {
            path = await appChoice({
              title: "Found this game's saves",
              message: "Pick the folder to back up:",
              options: [
                ...found.map((p, i) => ({ label: p, value: p,
                                          kind: i === 0 ? "primary" : "" })),
                { label: "Browse myself…", value: "__browse" },
              ],
            });
            if (!path) return;
          }
          if (!path || path === "__browse") {
            const p = await pickFolder();
            if (!p.path) return;
            path = p.path;
          }
          await setSaveBackup(id, path);
          renderSaveBackups();
        } catch (err) { appAlert(err.message); }
      });
      return;
    }
    const snaps = data.snapshots.map((sn) =>
      `<li><span>${esc(sn.replace(".zip", ""))}</span>
         <button class="sb-restore" data-s="${esc(sn)}">Restore</button></li>`).join("");
    body.innerHTML = `<p class="hint">Saves folder: <code>${esc(data.config.save_path)}</code></p>
      <div class="row">
        <button id="sb-now">${icon("download", { size: 15 })} Back up now</button>
        <button id="sb-stop" class="ghost">Stop backing up</button>
      </div>
      <ul class="sb-list">${snaps || '<li class="hint">No snapshots yet.</li>'}</ul>`;
    body.querySelector("#sb-now").addEventListener("click", async () => {
      try { await runSaveBackup(id); renderSaveBackups(); } catch (err) { appAlert(err.message); }
    });
    body.querySelector("#sb-stop").addEventListener("click", async () => {
      try { await removeSaveBackup(id); renderSaveBackups(); } catch (err) { appAlert(err.message); }
    });
    for (const b of body.querySelectorAll(".sb-restore")) {
      b.addEventListener("click", async () => {
        if (!await appConfirm("Restore this snapshot? Your current saves are"
                              + " backed up first.", { yes: "Restore" })) return;
        try { await restoreSaveBackup(id, b.dataset.s); appAlert("Restored ✓"); }
        catch (err) { appAlert(err.message); }
      });
    }
  }
  renderSaveBackups();

  // ---- more like this — from your shelf (wave 5, pure + local) ----
  Promise.all([import("../api.js"), import("../similar.js")])
    .then(async ([{ getGames }, { similarShelf }]) => {
      const all = await getGames();
      if (stale()) return;
      const like = similarShelf(g, all);
      if (!like.length) return;
      const strip = view.querySelector("#similar-strip");
      strip.replaceChildren(...like.map((o) => {
        const el = document.createElement("article");
        el.className = "poster sim-card";
        el.innerHTML = o.cover_path
          ? `<img class="poster-art" loading="lazy" src="${mediaUrl(o.cover_path, WIDTHS.cover)}" alt="">
             <span class="sim-name">${esc(o.title)}</span>`
          : `<div class="poster-art placeholder"><span>${esc(o.title)}</span></div>`;
        el.addEventListener("click", () => { location.hash = `#/game/${o.id}`; });
        return el;
      }));
      view.querySelector("#similar-section").hidden = false;
      attachStripNav(strip);
    }).catch(() => { /* fail-soft */ });

  // ---- fixes & extras (wave 5): PCGamingWiki page + Nexus search ----
  import("../api.js").then(({ getPcgw }) => getPcgw(id)).then((res) => {
    if (stale() || !res || !res.url) return;
    const body = view.querySelector(".pcgw-body");
    body.innerHTML = `
      <p class="pcgw-blurb">Save locations, tweaks and known fixes for
        ${esc(g.title)} on the community wiki.</p>
      <div class="pcgw-chips">
        <button class="ghost" id="pcgw-open">Open PCGamingWiki</button>
        <button class="ghost" id="pcgw-nexus">Search Nexus Mods</button>
      </div>`;
    body.querySelector("#pcgw-open").addEventListener("click",
      () => openExternal(res.url).catch(() => {}));
    body.querySelector("#pcgw-nexus").addEventListener("click",
      () => openExternal("https://www.nexusmods.com/search?keyword="
        + encodeURIComponent(g.title)).catch(() => {}));
    view.querySelector("#pcgw-card").hidden = false;
  }).catch(() => { /* fail-soft */ });

  // ---- updates (wave 5): this game's dev announcements, newest first ----
  import("../api.js").then(({ getGameNews }) => getGameNews(id)).then((res) => {
    if (stale() || !res || !res.news?.length) return;
    const list = view.querySelector("#updates-list");
    list.replaceChildren(...res.news.map((n) => {
      const el = document.createElement("article");
      el.className = "upd-item";
      el.innerHTML = `
        <button class="upd-head">
          <b>${esc(n.title)}</b>
          <time>${fmtDate(new Date((n.date || 0) * 1000))}</time>
        </button>
        <div class="upd-body" hidden>
          <p>${esc(n.body || "")}</p>
          ${n.url ? `<button class="ghost upd-full">Read the full notes</button>` : ""}
        </div>`;
      el.querySelector(".upd-head").addEventListener("click", () => {
        const b = el.querySelector(".upd-body");
        b.hidden = !b.hidden;
      });
      el.querySelector(".upd-full")?.addEventListener("click",
        () => openExternal(n.url).catch(() => {}));
      return el;
    }));
    view.querySelector("#updates-section").hidden = false;
  }).catch(() => { /* fail-soft */ });

  // ---- journal + capture counts into "Your story" (wave 5) ----
  getJournal(id).then((res) => {
    if (stale()) return;
    const el = view.querySelector("#story-journal");
    if (el) el.textContent = String((res.entries || res || []).length || 0);
  }).catch(() => {});

  // ---- your captures (wave 5 adds Game Bar CLIPS + set-as-art) ----
  getCaptures(id).then((res) => {
    if (stale()) return;
    const storyEl = view.querySelector("#story-captures");
    if (storyEl) storyEl.textContent = String(res?.total || 0);
    if (!res || !res.total) return;
    const grid = view.querySelector("#cap-grid");
    const lightbox = view.querySelector("#lightbox");
    const FIRST = 12;
    // One actions popup per capture (set as background / hide / delete in a
    // popup, orbit-styled). Hide keeps the file; Delete
    // removes it from disk after a confirm.
    const capActions = async (c) => {
      const isImage = c.kind !== "video";
      const act = await appChoice({
        title: "This capture",
        message: c.name,
        previewSrc: isImage ? `/api/games/${id}/captures/${c.i}` : null,
        options: [
          ...(isImage ? [{ label: "★ Set as background", value: "bg", kind: "primary" }] : []),
          { label: "Hide from orbit", value: "hide" },
          { label: "Delete the file", value: "del", kind: "danger" },
        ],
      });
      if (!act) return;
      try {
        if (act === "bg") {
          const { setCaptureBackground } = await import("../api.js");
          await setCaptureBackground(id, c.i, c.name);
          location.reload();
          return;
        }
        if (act === "del" && !(await appConfirm(
          `Really delete "${c.name}" from your disk? This can't be undone.`,
          { title: "Delete capture", yes: "Delete it", danger: true }))) return;
        const { hideCapture, deleteCapture } = await import("../api.js");
        // pass the name too: the server checks it still sits at that index
        await (act === "del" ? deleteCapture(id, c.i, c.name)
                             : hideCapture(id, c.i, c.name));
        renderGame(view, params);
      } catch (err) { appAlert(err.message); }
    };
    const renderCaps = (n) => {
      grid.replaceChildren(...res.captures.slice(0, n).map((c) => {
        const src = `/api/games/${id}/captures/${c.i}`;
        const cell = document.createElement("div");
        cell.className = "cap-cell";
        if (c.kind === "video") {
          cell.innerHTML = `<video controls preload="metadata"
            src="${src}"></video>`;
        } else {
          const img = document.createElement("img");
          img.loading = "lazy";
          img.src = src;
          img.alt = "";
          img.addEventListener("click", () => {
            lightbox.querySelector("img").src = img.src;
            lightbox.hidden = false;
          });
          cell.append(img);
        }
        // the date, on the tile itself: "delete this one" was a guess
        // before, and there is no undo for a deleted file (round 6)
        if (c.taken_at) {
          const when = document.createElement("span");
          when.className = "cap-when";
          const d = new Date(c.taken_at);
          when.textContent = Number.isFinite(d.getTime())
            ? d.toLocaleString(undefined, { day: "numeric", month: "short",
                                            hour: "2-digit", minute: "2-digit" })
            : "";
          if (when.textContent) cell.append(when);
        }
        const btn = document.createElement("button");
        btn.className = "cap-setart";
        btn.textContent = "⋯ Actions";
        btn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          capActions(c);
        });
        cell.append(btn);
        return cell;
      }));
    };
    renderCaps(FIRST);
    view.querySelector("#cap-count").textContent =
      `${res.total} from Steam F12 / Game Bar`;
    const more = view.querySelector("#cap-more");
    if (res.total > FIRST) {
      more.hidden = false;
      more.textContent = `Show all ${res.total}`;
      more.addEventListener("click", () => {
        renderCaps(res.total);
        more.hidden = true;
      }, { once: true });
    }
    view.querySelector("#cap-section").hidden = false;
  }).catch(() => { /* fail-soft */ });

  // ---- journal: timestamped "note to your future self" entries ----
  const JR_LABELS = { left_off: "Where I left off", next: "What's next",
                      idea: "Idea", note: "Note" };
  const jrDate = (iso) => new Date(iso).toLocaleDateString(undefined,
    { year: "numeric", month: "short", day: "numeric" })
    + " · " + new Date(iso).toLocaleTimeString([],
      { hour: "2-digit", minute: "2-digit" });
  let jrKind = "left_off";
  for (const chip of view.querySelectorAll(".jr-chip")) {
    chip.addEventListener("click", () => {
      jrKind = chip.dataset.kind;
      view.querySelectorAll(".jr-chip").forEach(
        (c) => c.classList.toggle("on", c === chip));
    });
  }
  function renderJournal(entries) {
    const box = view.querySelector("#jr-entries");
    if (!box) return;
    box.replaceChildren(...entries.map((e) => {
      const el = document.createElement("div");
      el.className = "jr-entry";
      el.innerHTML = `
        <div class="jr-when"><span>${jrDate(e.created_at)} · ${JR_LABELS[e.kind] || "Note"}</span>
          <button class="jr-del" data-tip="Delete entry">${icon("x", { size: 13 })}</button></div>
        <div class="jr-body">${esc(e.body)}</div>`;
      el.querySelector(".jr-del").addEventListener("click", async () => {
        try { await deleteJournalEntry(id, e.id); loadJournal(); }
        catch (err) { appAlert(err.message); }
      });
      return el;
    }));
    // "where was I?" — the newest entry resurfaces under the Play button once
    // the game has been idle 3+ weeks (the coming-back-after-months case)
    const ribbon = view.querySelector("#jr-ribbon");
    const last = lastPlayedMax(g);      // a game played yesterday on Steam is not idle
    const idleDays = last ? (Date.now() - new Date(last).getTime()) / 86400000
                          : Infinity;
    if (entries.length && idleDays >= 21) {
      const e = entries[0];
      ribbon.innerHTML = `${icon("bookmark", { size: 14 })}
        <b>${esc(JR_LABELS[e.kind] || "Note")}</b> (${jrDate(e.created_at)}):
        ${esc(e.body.length > 160 ? e.body.slice(0, 157) + "…" : e.body)}`;
      ribbon.hidden = false;
    } else {
      ribbon.hidden = true;
    }
  }
  async function loadJournal() {
    try {
      const entries = await getJournal(id);
      if (!stale()) renderJournal(entries);
    } catch { /* fail-soft */ }
  }
  view.querySelector("#jr-save")?.addEventListener("click", async () => {
    const ta = view.querySelector("#jr-text");
    const text = ta.value.trim();
    if (!text) return;
    try {
      await addJournalEntry(id, { kind: jrKind, body: text });
      ta.value = "";
      loadJournal();
    } catch (err) { appAlert(err.message); }
  });
  loadJournal();

  // ---- achievements (three sources, fail-soft, cached server-side) ----
  // The LIST is public, so this fills in for a GOG copy or a CD too; what
  // differs is where the unlocks come from. Steam's are polled while you play;
  // anything else you tick yourself, which is the only thing that can work for
  // a DRM-free build (it emits nothing at all for anything to detect).
  // The list the hover card reads back, kept beside the tiles rather than
  // stuffed into data- attributes: a description can be a paragraph and four
  // fields on hundreds of tiles is a lot of DOM for something only one of them shows.
  let achItems = [];
  function paintAchievements(a) {
    const section = view.querySelector("#ach-section");
    const grid = view.querySelector("#ach-grid");
    const note = view.querySelector("#ach-note");
    if (!a || !a.total) {
      // An empty panel that says nothing is the version that was useless.
      if (!a || !a.reason) return;
      view.querySelector("#ach-count").textContent = "";
      view.querySelector("#ach-fill").style.width = "0%";
      grid.replaceChildren();
      note.textContent = a.reason;
      note.hidden = false;
      section.hidden = false;
      return;
    }
    note.hidden = true;
    // The percentage as well as the count, for EVERY game — a disc copy whose
    // unlocks are all hand ticks gets the same sentence as a Steam one
    // (round 10: it must not look second-class).
    const pct = Math.round((a.unlocked / a.total) * 100);
    view.querySelector("#ach-count").textContent =
      `${a.unlocked} / ${a.total} · ${pct}%`;
    view.querySelector("#ach-fill").style.width = `${pct}%`;
    // Every one of them. This used to be `.slice(0, 60)`, which silently threw
    // away the other 77 of Terraria's 137 and 581 of Lantern Drift's 641 —
    // in schema order, so which 60 survived was arbitrary, and the heading
    // above kept counting all of them (round 13).
    achItems = a.items || [];
    grid.replaceChildren(...achItems.map((it, i) => {
      const el = document.createElement("button");
      el.type = "button";
      // "steam" came off the Web API, "steam_local" off Steam's own cache on
      // this PC. Both are Steam saying so — neither is yours to untick.
      const fromSteam = it.source === "steam" || it.source === "steam_local";
      el.className = "ach-item" + (it.unlocked ? "" : " locked")
        + (it.source === "manual" ? " by-hand" : "");
      el.dataset.name = it.api_name || "";
      el.dataset.i = i;
      // No icon (offline before the cache is warm, or a game whose art won't
      // load) → the trophy, never the name. A 50-character achievement title
      // in a 56px box renders as "The Long Wav" — clipped mid-word, in every
      // tile (round 10, caught in the crop, invisible to every static check).
      // The full name is on the hover card either way.
      el.innerHTML = it.icon
        ? `<img loading="lazy" src="${esc(it.icon)}" alt="">`
        : icon("trophy", { size: 24 });
      // Steam's own unlocks are not the user's to untick — they are a fact,
      // not an opinion. Everything else toggles. (Unticking a local one would
      // also be pointless: the next poll reads the same file and puts it back.)
      if (!fromSteam) el.dataset.canTick = "1";
      return el;
    }));
    section.hidden = false;
  }

  // The requested hover card: name · what you did to get it · when · how
  // many other players have it. `[data-tip]` is one line of plain text and
  // could never carry four fields, so this goes through the app's rich card
  // (js/hover-card.js) — see the note at the top of that file for why that is
  // a second component rather than a bigger tooltip.
  function achCard(el) {
    const it = achItems[Number(el.dataset.i)];
    if (!it) return "";
    const rows = [];
    // Two shapes reach this field: a unix second when it came off Steam's
    // snapshot, an ISO string when it was merged out of orbit's own unlocks
    // table. formatDate takes both (round 13); it used to take only one.
    const when = formatDate(it.unlocked_at);
    if (it.unlocked) {
      rows.push({ icon: icon("check", { size: 13 }),
                  text: when ? `Unlocked ${when}` : "Unlocked" });
    }
    if (it.source === "manual") {
      rows.push({ icon: icon("edit", { size: 13 }), text: "You ticked this" });
    } else if (it.source === "steam_local") {
      rows.push({ icon: icon("trophy", { size: 13 }),
                  text: "From Steam, off this PC" });
    } else if (!it.unlocked && el.dataset.canTick) {
      rows.push({ icon: icon("edit", { size: 13 }),
                  text: "Click the tile to tick it off" });
    }
    // Rarity is fetched once with the list and cached with it — never on
    // hover. Absent means absent: a missing line, never "0%" and never a
    // blank row (a game orbit has no Steam appid for has no rarity at all).
    if (typeof it.rarity === "number") {
      // Steam reports a genuinely brutal achievement as "0.0", and printing
      // "0% of players have this" reads as a broken number rather than as the
      // rarest thing in the game. One decimal below ten, whole numbers above.
      rows.push({ icon: icon("users", { size: 13 }),
                  text: it.rarity < 0.1
                    ? "Under 0.1% of players have this"
                    : `${it.rarity >= 10 ? Math.round(it.rarity)
                      : Math.round(it.rarity * 10) / 10}% of players have this` });
    }
    // Steam WITHHOLDS a hidden achievement's description until you unlock it,
    // so "what to do" is genuinely unavailable for some of them — hundreds of
    // Lantern Drift's locked entries in a real library. Saying so beats a
    // card with a blank gap where the instruction should be.
    return hoverCardHTML({
      title: it.name,
      body: it.desc || (it.unlocked
        ? "Steam gives no description for this one."
        : "Hidden — Steam won't say what this one is until you unlock it."),
      bodyMuted: !it.desc,
      rows,
    });
  }
  attachHoverCard(view.querySelector("#ach-grid"), ".ach-item", achCard);

  getAchievements(id).then((a) => {
    if (stale()) return;
    paintAchievements(a);
  }).catch(() => { /* fail-soft */ });

  view.querySelector("#ach-grid").addEventListener("click", async (ev) => {
    const el = ev.target.closest(".ach-item[data-can-tick]");
    if (!el || !el.dataset.name) return;
    const now = !el.classList.contains("locked");
    try {
      await setManualAchievement(id, el.dataset.name, !now);
      const fresh = await getAchievements(id);
      if (!stale()) paintAchievements(fresh);
    } catch { /* fail-soft: the panel just doesn't change */ }
  });

  // ---- how long to beat (fail-soft, cached server-side) ----
  getHltb(id).then((h) => {
    if (stale() || !h
        || !(h.main_secs || h.main_extra_secs || h.completionist_secs)) return;
    const row = (label, secs) => secs
      ? `<div class="hltb-row"><span>${label}</span><b>${fmtDur(secs)}</b></div>` : "";
    const html = row("Main story", h.main_secs)
      + row("Main + extra", h.main_extra_secs)
      + row("Completionist", h.completionist_secs);
    if (html) {
      view.querySelector("#hltb-card .hltb-body").innerHTML = html;
      view.querySelector("#hltb-card").hidden = false;
    }
  }).catch(() => { /* fail-soft */ });

  // ---- live Steam extras (players / reviews / metacritic), async + fail-soft ----
  if (g.provider === "steam") {
    getStoreExtras(id).then((x) => {
      if (stale() || !x) return;
      const parts = [];
      if (x.players != null) {
        parts.push(`<div class="live-stat">${icon("users", { size: 16 })}<b>${num(x.players)}</b><span>playing now</span></div>`);
      }
      if (x.review) {
        parts.push(`<div class="live-review">
          <div class="live-review-head"><b>${x.review.percent}%</b> ${esc(x.review.desc ?? "")}</div>
          <div class="review-bar"><span style="width:${x.review.percent}%"></span></div>
          <span class="review-count">${num(x.review.total)} reviews</span></div>`);
      }
      if (x.metacritic) {
        parts.push(`<div class="live-stat"><b class="metascore">${x.metacritic}</b><span>Metacritic</span></div>`);
      }
      if (parts.length) {
        view.querySelector("#live-extras .live-body").innerHTML = parts.join("");
        view.querySelector("#live-extras").hidden = false;
      }
    }).catch(() => { /* fail-soft: the page is complete without it */ });
  }

  // ---- handlers (unchanged behaviour from the previous page) ----
  view.querySelector("#back").addEventListener("click", () => { history.back(); });
  // wave 8: hand-add missed hours (kept separate from tracked sessions)
  view.querySelector("#add-hours")?.addEventListener("click", async () => {
    const current = g.manual_playtime_secs
      ? (g.manual_playtime_secs / 3600).toFixed(1) : "";
    const raw = await appPrompt({
      title: "Add hours",
      label: `Hours to record for "${g.title}" (played offline / before orbit).`,
      value: current, placeholder: "12.5",
      hint: "Replaces the previous hand-added value; empty clears it." });
    if (raw === null) return;
    const hours = raw.trim() === "" ? null : Number(raw.replace(",", "."));
    if (hours !== null && (!Number.isFinite(hours) || hours < 0)) {
      appAlert("Enter hours like 12.5 (or leave empty to clear).");
      return;
    }
    try {
      await patchGame(id, { manual_playtime_secs:
        hours === null ? null : Math.round(hours * 3600) });
      renderGame(view, params);
    } catch (err) { appAlert(err.message); }
  });
  // wave 4: developer name → studio page (resolved by name). A miss now
  // SAYS so instead of doing nothing (the report: "click → nothing happens").
  view.querySelector(".dev-link")?.addEventListener("click", async (ev) => {
    const name = ev.currentTarget.textContent.trim();
    try {
      const { resolveStudio } = await import("../api.js");
      const { id: cid } = await resolveStudio(name);
      if (cid) location.hash = `#/studio/${cid}?n=${encodeURIComponent(name)}`;
      else appAlert(`Couldn't find "${name}" in the game database.`);
    } catch { appAlert("Studio lookup needs your IGDB keys (Settings → General) and an internet connection."); }
  });
  // content panels fade/rise in as you scroll down the page (Stats-style polish)
  revealOnScroll([...view.querySelectorAll(".panel")].filter((p) => !p.hidden));
  view.querySelector("#play")?.addEventListener("click", async () => {
    try { await launchGame(id); }
    catch (err) {
      // dead path → offer to re-link to the moved .exe
      if (/re-link|Executable not found/i.test(err.message)
          && await appConfirm(err.message + "\n\nPick the game's new .exe now?",
                              { yes: "Pick the .exe" })) {
        try {
          const p = await pickFile();
          if (p.path) { await relinkGame(id, p.path); renderGame(view, params); }
        } catch (e2) { appAlert(e2.message); }
      } else { appAlert(err.message); }
    }
  });
  view.querySelector("#install")?.addEventListener("click", async () => {
    try { await installGame(id); } catch (err) { appAlert(err.message); }
  });
  view.querySelector("#ctrl").addEventListener("change", async (ev) => {
    try { await patchGame(id, { controller_support: ev.target.value }); }
    catch (err) { appAlert(err.message); }
  });
  view.querySelector("#mp").addEventListener("change", async (ev) => {
    try { await patchGame(id, { multiplayer: ev.target.value }); }
    catch (err) { appAlert(err.message); }
  });
  for (const b of view.querySelectorAll("#completion button")) {
    b.addEventListener("click", async () => {
      try {
        await patchGame(id, { completion_status: b.dataset.v });
        for (const x of view.querySelectorAll("#completion button"))
          x.classList.toggle("on", x === b);
        g.completion_status = b.dataset.v;
      } catch (err) { appAlert(err.message); }
    });
  }
  view.querySelector("#fav-toggle")?.addEventListener("click", async () => {
    try {
      const r = await patchGame(id, { favorite: !g.favorite });
      g.favorite = !!r.favorite;
      const btn = view.querySelector("#fav-toggle");
      btn.classList.toggle("on", g.favorite);
      btn.innerHTML = icon("heart", { fill: g.favorite });
      btn.dataset.tip = g.favorite ? "Remove from favorites" : "Add to favorites";
    } catch (err) { appAlert(err.message); }
  });
  view.querySelector("#wallpaper-btn")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const { openWallpaperPicker } = await import("../wallpaper-picker.js");
    openWallpaperPicker(g, { onBusy: (on) => {
      btn.disabled = on;
      btn.classList.toggle("busy", on);
    } });
  });
  view.querySelector("#game-notes")?.addEventListener("blur", async (ev) => {
    if (ev.target.value === (g.notes ?? "")) return;
    try { const r = await patchGame(id, { notes: ev.target.value }); g.notes = r.notes; }
    catch (err) { appAlert(err.message); }
  });
  view.querySelector("#refresh-meta").addEventListener("click", async () => {
    try { await metadataRefresh({ game_id: id }); waitAndReload(view, params); }
    catch (err) { appAlert(err.message); }
  });
  const dropdown = view.querySelector("#edit-dropdown");
  view.querySelector("#edit-btn").addEventListener("click", () => {
    dropdown.hidden = !dropdown.hidden;
  });
  // …and it closes the way every menu does: a click anywhere else, or Escape. It
  // used to close only through its own button or by picking something (V2-09).
  bindPageListeners(view, () => {
    const onDocClick = (ev) => {
      if (!dropdown.hidden && !ev.target.closest(".edit-menu")) dropdown.hidden = true;
    };
    const onKey = (ev) => { if (ev.key === "Escape") dropdown.hidden = true; };
    document.addEventListener("click", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("click", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  });
  view.querySelector("#toggle-hidden").addEventListener("click", async () => {
    try {
      await patchGame(id, { hidden: !g.hidden });
      g.hidden ? renderGame(view, params) : (location.hash = "#/");
    } catch (err) { appAlert(err.message); }
  });
  const artModal = view.querySelector("#art-modal");
  // Which surface the next pick applies to. Starts at "Everywhere" every time
  // the page is drawn — a sticky choice here would silently send the next
  // background to Home only, weeks later, with nothing on screen saying so.
  let artSurface = "all";
  const openArtChooser = async (kind) => {
    dropdown.hidden = true;
    const grid = view.querySelector("#art-grid");
    const hint = view.querySelector("#art-hint");
    const where = view.querySelector("#art-where");
    const resetBtn = view.querySelector("#art-reset");
    // Shown for both kinds now. It used to be backgrounds only, on the grounds
    // that "a cover is the same picture wherever it appears" — which stopped
    // being true when the small Home card became its own surface (check-69).
    // That card is portrait, so a COVER is what you would want to vary there.
    where.hidden = false;
    // "Back to automatic" only appears once there IS a hand-picked choice for
    // the selected place — offering it otherwise is a button that does nothing
    const refreshReset = () => {
      resetBtn.hidden = artSurface === "all"
        || !isCustom({ id }, artSurface, gameArt);
    };
    for (const b of where.querySelectorAll(".aw-opt")) {
      b.onclick = () => {
        artSurface = b.dataset.surface;
        for (const o of where.querySelectorAll(".aw-opt"))
          o.classList.toggle("active", o === b);
        refreshReset();
      };
    }
    refreshReset();
    view.querySelector("#art-modal-title").textContent =
      kind === "cover" ? "Choose a cover" : "Choose a background";
    grid.className = `art-grid kind-${kind}`;
    grid.innerHTML = "";
    hint.textContent = "Looking for alternatives…";
    artModal.hidden = false;
    try {
      const options = await artOptions(id, kind);
      hint.textContent = options.length
        ? "" : "No alternatives found for this game.";
      grid.replaceChildren(...options.map((opt) => {
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.innerHTML = `<img loading="lazy" src="${esc(opt.thumb)}" alt="">`;
        btn.addEventListener("click", async () => {
          try {
            hint.textContent = "Downloading…";
            if (artSurface !== "all") {
              // a per-surface choice does NOT replace the game's background —
              // it is remembered for one place only, so the other surfaces keep
              // whatever they already had. The server downloads it into media/
              // and records the LOCAL path: the artwork site's URL would taint
              // the colour-wash canvas and leave the hero blank offline (V2-02)
              await applyArtSurface(id, artSurface, opt.url);
            } else {
              await applyArt(id, kind, opt.url);
            }
            artModal.hidden = true;
            renderGame(view, params);
          } catch (err) { hint.textContent = err.message; }
        });
        li.append(btn);
        return li;
      }));
    } catch (err) { hint.textContent = err.message; }
  };
  view.querySelector("#change-cover").addEventListener("click", () => openArtChooser("cover"));
  view.querySelector("#change-bg").addEventListener("click", () => openArtChooser("background"));
  view.querySelector("#art-close").addEventListener("click", () => { artModal.hidden = true; });
  view.querySelector("#art-reset").addEventListener("click", async () => {
    const hint = view.querySelector("#art-hint");
    try {
      // read inside the settings queue: the map is replaced whole, so it is
      // built from the settings as they are when this write's turn comes
      await patchSettings((s) => ({
        game_art: setArt(s.game_art ?? {}, id, artSurface, "") }));
      artModal.hidden = true;
      renderGame(view, params);
    } catch (err) { hint.textContent = err.message; }
  });

  const infoModal = view.querySelector("#info-modal");
  view.querySelector("#edit-info").addEventListener("click", () => {
    dropdown.hidden = true;
    fillInfoForm();                 // never reopen on what a Cancelled edit left typed
    infoModal.hidden = false;
  });
  view.querySelector("#ed-cancel").addEventListener("click", () => { infoModal.hidden = true; });
  view.querySelector("#ed-save").addEventListener("click", async () => {
    const val = (sel) => view.querySelector(sel).value.trim();
    // only send what changed — saving locks a field against refetches
    const body = {};
    if (val("#ed-title") !== g.title) body.title = val("#ed-title");
    if (val("#ed-release") !== (g.release_date ?? "")) body.release_date = val("#ed-release") || null;
    if (val("#ed-dev") !== (g.developer ?? "")) body.developer = val("#ed-dev") || null;
    if (val("#ed-pub") !== (g.publisher ?? "")) body.publisher = val("#ed-pub") || null;
    if (val("#ed-summary") !== (g.summary ?? "")) body.summary = val("#ed-summary") || null;
    const genres = val("#ed-genres") ? val("#ed-genres").split(",")
      .map((s) => s.trim()).filter(Boolean) : [];
    if (genres.join(", ") !== JSON.parse(g.genres ?? "[]").join(", ")) body.genres = genres;
    if (val("#ed-sortas") !== (g.sort_as ?? "")) body.sort_as = val("#ed-sortas") || null;
    try {
      if (Object.keys(body).length) await patchGame(id, body);
      renderGame(view, params);
    } catch (err) { view.querySelector("#ed-error").textContent = err.message; }
  });
  view.querySelector("#ed-reset").addEventListener("click", async () => {
    if (!await appConfirm("Forget all manual edits and chosen art for this"
                          + " game, then refetch everything?",
                          { yes: "Reset & refetch", danger: true })) return;
    try {
      await resetInfo(id);
      infoModal.hidden = true;
      waitAndReload(view, params);
    } catch (err) { view.querySelector("#ed-error").textContent = err.message; }
  });

  view.querySelector("#delete-game")?.addEventListener("click", async () => {
    if (!await appConfirm(`Really delete "${g.title}"? Its play history and save`
                          + " snapshots go with it — this can't be undone.",
                          { yes: "Delete", danger: true })) return;
    try { await deleteGame(id); location.hash = "#/"; }
    catch (err) { appAlert(err.message); }
  });

  // ---- Add-to-collection modal ----
  const collModal = view.querySelector("#coll-modal");
  async function renderCollList() {
    const list = view.querySelector("#coll-list");
    const all = await getUserCollections().catch(() => []);
    if (!all.length) {
      list.innerHTML = `<li class="hint">No collections yet — create one below.</li>`;
      return;
    }
    const mine = new Set((g.user_collections ?? []).map((c) => c.id));
    list.replaceChildren(...all.map((c) => {
      const li = document.createElement("li");
      li.innerHTML = `<label><input type="checkbox" ${mine.has(c.id) ? "checked" : ""}> ${esc(c.name)}</label>`;
      li.querySelector("input").addEventListener("change", async (ev) => {
        try {
          await updateUserCollectionGames(c.id, [id], ev.target.checked ? "add" : "remove");
          g.user_collections = ev.target.checked
            ? [...(g.user_collections ?? []), { id: c.id, name: c.name }]
            : (g.user_collections ?? []).filter((x) => x.id !== c.id);
        } catch (err) { appAlert(err.message); ev.target.checked = !ev.target.checked; }
      });
      return li;
    }));
  }
  view.querySelector("#manage-collections").addEventListener("click", async () => {
    dropdown.hidden = true;
    await renderCollList();
    collModal.hidden = false;
  });
  view.querySelector("#coll-create").addEventListener("click", async () => {
    const name = view.querySelector("#coll-new").value.trim();
    if (!name) return;
    try {
      const c = await createUserCollection(name);
      await updateUserCollectionGames(c.id, [id], "add");
      g.user_collections = [...(g.user_collections ?? []), { id: c.id, name: c.name }];
      view.querySelector("#coll-new").value = "";
      await renderCollList();
    } catch (err) { appAlert(err.message); }
  });
  view.querySelector("#coll-close").addEventListener("click", () => { collModal.hidden = true; });

  view.querySelector("#open-folder").addEventListener("click", async () => {
    dropdown.hidden = true;
    try { await openGameFolder(id); } catch (err) { appAlert(err.message); }
  });
  // wave 7: a .url shortcut that launches THROUGH orbit (orbit://launch/…).
  // S13: pick where it goes — Desktop stays the default.
  view.querySelector("#make-shortcut").addEventListener("click", async () => {
    dropdown.hidden = true;
    try {
      const where = await appChoice({
        title: "Create shortcut",
        message: "Where should the shortcut go?",
        options: [
          { label: "Desktop", value: "desktop", kind: "primary" },
          { label: "Start menu", value: "startmenu" },
          { label: "Choose a folder…", value: "custom" },
        ],
      });
      if (!where) return;
      let path = null;
      if (where === "custom") {
        const picked = await pickFolder();
        if (!picked.path) return;
        path = picked.path;
      }
      const { createShortcut } = await import("../api.js");
      const res = await createShortcut(id, where, path);
      appAlert(`Shortcut created:\n${res.created}\n\nIt launches through orbit — splash, playtime and Discord all still work.`);
    } catch (err) { appAlert(err.message); }
  });

  view.querySelector("#relink-game").addEventListener("click", async () => {
    dropdown.hidden = true;
    try {
      const p = await pickFile();
      if (p.path) { await relinkGame(id, p.path); renderGame(view, params); }
    } catch (err) { appAlert(err.message); }
  });
  for (const b of view.querySelectorAll(".play-action")) {
    b.addEventListener("click", async () => {
      try { await launchGame(id, Number(b.dataset.i)); }
      catch (err) { appAlert(err.message); }
    });
  }

  // ---- Launch options editor (args + alternate play actions) ----
  // S15: browse-first flow (pick the program, the name fills itself)
  // and real labelled buttons instead of the tiny folder icon.
  const launchModal = view.querySelector("#launchopts-modal");
  const nameFromPath = (p) => {
    const base = String(p || "").split(/[\\/]/).pop().replace(/\.[^.]+$/, "");
    return base ? base[0].toUpperCase() + base.slice(1) : "";
  };
  let editActions = [];
  function renderActionsEditor() {
    const box = view.querySelector("#lo-actions");
    box.replaceChildren(...editActions.map((a, i) => {
      const row = document.createElement("div");
      row.className = "lo-card";
      row.innerHTML = `<div class="lo-line">
          <input class="lo-name" placeholder="Button label (e.g. Map editor)" value="${esc(a.name || "")}">
          <button class="lo-del ghost" data-tip="Remove this action">Remove</button>
        </div>
        <div class="lo-line">
          <input class="lo-target" placeholder="Program or web address" value="${esc(a.target || "")}">
          <button class="lo-browse ghost">Browse…</button>
        </div>
        <div class="lo-line">
          <input class="lo-aargs" placeholder="Extra arguments (optional)" value="${esc(a.args || "")}">
        </div>`;
      row.querySelector(".lo-name").addEventListener("input", (e) => { editActions[i].name = e.target.value; });
      row.querySelector(".lo-target").addEventListener("input", (e) => {
        editActions[i].target = e.target.value;
        editActions[i].is_uri = /^https?:\/\//i.test(e.target.value);
      });
      row.querySelector(".lo-aargs").addEventListener("input", (e) => { editActions[i].args = e.target.value; });
      row.querySelector(".lo-browse").addEventListener("click", async () => {
        try {
          const p = await pickFile();
          if (p.path) {
            editActions[i].target = p.path;
            editActions[i].is_uri = false;
            if (!(editActions[i].name || "").trim())
              editActions[i].name = nameFromPath(p.path);
            renderActionsEditor();
          }
        } catch { /* cancelled */ }
      });
      row.querySelector(".lo-del").addEventListener("click", () => { editActions.splice(i, 1); renderActionsEditor(); });
      return row;
    }));
  }
  // wave 7: sidekick apps editor (started with the launch; optional close)
  let editKicks = [];
  function renderKicksEditor() {
    const box = view.querySelector("#lo-kicks");
    box.replaceChildren(...editKicks.map((k, i) => {
      const row = document.createElement("div");
      row.className = "lo-card";
      row.innerHTML = `<div class="lo-line">
          <input class="lo-name" placeholder="Name (e.g. Discord)" value="${esc(k.name || "")}">
          <button class="lo-del ghost" data-tip="Remove this app">Remove</button>
        </div>
        <div class="lo-line">
          <input class="lo-target" placeholder="C:\\…\\app.exe" value="${esc(k.target || "")}">
          <button class="lo-browse ghost">Browse…</button>
        </div>
        <label class="check-row lo-close"><input type="checkbox"
          ${k.close_on_exit ? "checked" : ""}> Close it again when the game exits</label>`;
      row.querySelector(".lo-name").addEventListener("input", (e) => { editKicks[i].name = e.target.value; });
      row.querySelector(".lo-target").addEventListener("input", (e) => { editKicks[i].target = e.target.value; });
      row.querySelector(".lo-close input").addEventListener("change", (e) => { editKicks[i].close_on_exit = e.target.checked; });
      row.querySelector(".lo-browse").addEventListener("click", async () => {
        try {
          const p = await pickFile();
          if (p.path) {
            editKicks[i].target = p.path;
            if (!(editKicks[i].name || "").trim())
              editKicks[i].name = nameFromPath(p.path);
            renderKicksEditor();
          }
        } catch { /* cancelled */ }
      });
      row.querySelector(".lo-del").addEventListener("click", () => { editKicks.splice(i, 1); renderKicksEditor(); });
      return row;
    }));
  }
  // Browse-first: picking the app IS the add — the name fills itself from
  // the file name and stays editable.
  view.querySelector("#lo-kick-add").addEventListener("click", async () => {
    try {
      const p = await pickFile();
      if (!p.path) return;
      editKicks.push({ name: nameFromPath(p.path), target: p.path,
                       close_on_exit: false });
      renderKicksEditor();
    } catch { /* cancelled */ }
  });

  view.querySelector("#launch-opts").addEventListener("click", () => {
    dropdown.hidden = true;
    editActions = JSON.parse(g.play_actions ?? "[]").map((a) => ({ ...a }));
    editKicks = JSON.parse(g.sidekicks ?? "[]").map((k) => ({ ...k }));
    view.querySelector("#lo-args").value = g.launch_args ?? "";
    view.querySelector("#lo-error").textContent = "";
    renderActionsEditor();
    renderKicksEditor();
    launchModal.hidden = false;
  });
  view.querySelector("#lo-add").addEventListener("click", async () => {
    try {
      const p = await pickFile();
      if (!p.path) return;
      editActions.push({ name: nameFromPath(p.path), target: p.path,
                         args: "", is_uri: false });
      renderActionsEditor();
    } catch { /* cancelled */ }
  });
  view.querySelector("#lo-add-url").addEventListener("click", async () => {
    const url = await appPrompt({ title: "Add a web link",
      label: "Web address to open (e.g. the game's mod site)",
      placeholder: "https://…" });
    if (!url || !url.trim()) return;
    const full = /^https?:\/\//i.test(url) ? url.trim() : `https://${url.trim()}`;
    let name = "Website";
    try { name = new URL(full).hostname.replace(/^www\./, ""); } catch { /* keep default */ }
    editActions.push({ name, target: full, args: "", is_uri: true });
    renderActionsEditor();
  });
  view.querySelector("#lo-cancel").addEventListener("click", () => { launchModal.hidden = true; });
  view.querySelector("#lo-save").addEventListener("click", async () => {
    const clean = editActions.filter((a) => (a.name || "").trim() && (a.target || "").trim());
    try {
      await patchGame(id, { launch_args: view.querySelector("#lo-args").value,
        play_actions: clean,
        sidekicks: editKicks.filter((k) => (k.target || "").trim()),
        no_splash: view.querySelector("#lo-nosplash").checked });
      launchModal.hidden = true;
      renderGame(view, params);
    } catch (err) { view.querySelector("#lo-error").textContent = err.message; }
  });
  for (const star of view.querySelectorAll(".my-star")) {
    star.addEventListener("click", async () => {
      const n = Number(star.dataset.n);
      try {
        await patchGame(id, { user_rating: n === g.user_rating ? null : n });
        renderGame(view, params);
      } catch (err) { appAlert(err.message); }
    });
  }

  view.querySelector("#lightbox").addEventListener("click", (ev) => {
    ev.currentTarget.hidden = true;
  });

  const modal = view.querySelector("#match-modal");
  view.querySelector("#fix-match").addEventListener("click", () => {
    dropdown.hidden = true;
    modal.hidden = false;
    runSearch();
  });
  // #/game/<id>/fix opens straight into the box, already searching for the
  // game's own name — that's what Settings → Fetch queue's "Fix match" links
  // to (r7-match-list). The queue used to list the games orbit couldn't match
  // and then leave you with nowhere to go.
  if (params[1] === "fix") {
    modal.hidden = false;
    runSearch();
    view.querySelector("#match-q").focus();
  }
  view.querySelector("#match-close").addEventListener("click", () => {
    modal.hidden = true;
  });
  let searchTimer = null;
  view.querySelector("#match-q").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(runSearch, 400);
  });

  async function runSearch() {
    const list = view.querySelector("#match-results");
    list.innerHTML = "<li>Searching…</li>";
    try {
      const results = await metadataSearch(view.querySelector("#match-q").value);
      list.replaceChildren(...results.map((r) => {
        const li = document.createElement("li");
        const year = r.year ? new Date(r.year * 1000).getFullYear() : "";
        li.innerHTML = `${r.cover_url ? `<img src="${esc(r.cover_url)}" alt="">`
                                      : "<span class='noart'></span>"}
          <span>${esc(r.name)} <i>${year}</i></span>`;
        li.addEventListener("click", async () => {
          try {
            await matchGame(id, r.igdb_id);
          } catch (err) {
            // it used to be an unhandled rejection and nothing on screen: say what
            // went wrong IN the list, and leave the modal open to try another (V2-13)
            list.innerHTML = `<li class="match-error">${esc(err.message)}</li>`;
            return;
          }
          modal.hidden = true;
          waitAndReload(view, params);
        });
        return li;
      }));
    } catch (err) { list.innerHTML = `<li>${esc(err.message)}</li>`; }
  }
}

let reloadTimer = null;
function waitAndReload(view, params) {
  // Progress is shown by the single app-wide indicator — the bottom task tray
  // (taskbar.js shows "Fetching metadata" while pending > 0) — so the page
  // doesn't add a second, overlapping cue. ONE poll at a time: Refresh and then
  // Fix match used to start two, and each re-drew the page when it finished.
  clearInterval(reloadTimer);
  const timer = reloadTimer = setInterval(async () => {
    if (!view.isConnected) { clearInterval(timer); return; }
    let s;
    try { s = await metadataStatus(); } catch { return; }   // transient — retry
    if (s.pending === 0) {
      clearInterval(timer);
      renderGame(view, params);
    }
  }, 1500);
}
