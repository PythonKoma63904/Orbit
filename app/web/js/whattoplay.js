// "What should I play?" — a help-me-decide modal over the local picker (pick.js).
// Shows one strong, EXPLAINED suggestion with quick refiners (how long you've
// got, a mood, installed/controller), plus "Try another" to walk the ranked list.
// Mounted once from app.js; opened from the command palette and the library
// toolbar. Vanilla, no deps; reuses the shared .overlay/.modal shell.
import { mediaUrl, WIDTHS, focusStyle } from "./game-art.js";
import { getGames, launchGame } from "./api.js";
import { pickForMe, moods, pruneSnoozed } from "./pick.js";
import { icon } from "./icons.js";
import { esc, cssUrl, formatRating } from "./text.js";
import { playedAny } from "./game-signals.js";

const TIMES = [
  { label: "Any time", minutes: null },
  { label: "~30 min", minutes: 30 },
  { label: "An hour or two", minutes: 90 },
  { label: "Long haul", minutes: 240 },
];

let el, state = null;

function year(g) { return g.release_date ? new Date(g.release_date).getFullYear() : null; }
function firstGenre(g) {
  try { return JSON.parse(g.genres || "[]")[0] || null; } catch { return null; }
}

function build() {
  el = document.createElement("div");
  el.id = "wtp";
  el.className = "overlay wtp-overlay";
  el.hidden = true;
  el.innerHTML = `<div class="modal wtp-modal">
    <header class="wtp-head">
      <h2>${icon("sparkles", { size: 20 })} What should I play?</h2>
      <button class="icon-btn wtp-close" data-tip="Close" data-tip-side="left">${icon("x")}</button>
    </header>
    <div class="wtp-controls">
      <div class="wtp-group" id="wtp-time"></div>
      <div class="wtp-group" id="wtp-mood"></div>
      <div class="wtp-toggles">
        <label class="wtp-toggle"><input type="checkbox" id="wtp-installed" checked> Installed only</label>
        <label class="wtp-toggle"><input type="checkbox" id="wtp-controller"> Controller-ready</label>
      </div>
    </div>
    <div class="wtp-pick" id="wtp-pick"></div>
  </div>`;
  document.body.append(el);
  el.addEventListener("click", (e) => { if (e.target === el) close(); });
  el.querySelector(".wtp-close").addEventListener("click", close);
  el.querySelector("#wtp-installed").addEventListener("change", (e) => {
    state.opts.installedOnly = e.target.checked; reset(); });
  el.querySelector("#wtp-controller").addEventListener("change", (e) => {
    state.opts.controllerOnly = e.target.checked; reset(); });
}

function chip(text, active, attrs = "") {
  return `<button class="wtp-chip${active ? " active" : ""}" ${attrs}>${esc(text)}</button>`;
}

function renderControls() {
  const timeEl = el.querySelector("#wtp-time");
  timeEl.innerHTML = TIMES.map((tm, i) =>
    chip(tm.label, state.opts.minutes === tm.minutes, `data-i="${i}"`)).join("");
  timeEl.querySelectorAll(".wtp-chip").forEach((b) => b.addEventListener("click", () => {
    state.opts.minutes = TIMES[Number(b.dataset.i)].minutes; reset();
  }));

  const moodEl = el.querySelector("#wtp-mood");
  const opts = ["Any mood", ...moods(state.games, 6)];
  moodEl.innerHTML = opts.map((m, i) =>
    chip(m, (i === 0 ? !state.opts.mood : state.opts.mood === m), `data-m="${esc(m)}" data-any="${i === 0}"`)).join("");
  moodEl.querySelectorAll(".wtp-chip").forEach((b) => b.addEventListener("click", () => {
    state.opts.mood = b.dataset.any === "true" ? null : b.dataset.m; reset();
  }));
}

// The one-line answer to "why this one", built from the filters you set
// rather than from the game — it is the sentence above the title.
function eyebrow(opts) {
  const bits = [];
  const t = TIMES.find((x) => x.minutes === opts.minutes);
  if (t && t.minutes) bits.push(`you've got ${t.label.replace(/^~/, "about ")}`);
  if (opts.mood) bits.push(`you're in the mood for ${opts.mood}`);
  if (!bits.length) return "Out of everything you own";
  return `Because ${bits.join(" and ")}`;
}

// How long it takes, in plain words. `formatPlaytime` is for time PLAYED; this
// is time REMAINING, so it says "to finish".
function lengthFact(g) {
  const h = g.hltb_main_secs ? Math.round(g.hltb_main_secs / 3600) : null;
  return h ? `~${h} h to finish` : null;
}

// The panel's promise is that it says WHY. A game can score to the top on
// nothing but "installed and well rated", and then the picker has no reason
// to give — which left the line blank. Say the honest thing instead.
function why(pick) {
  const said = pick.reasons.slice(0, 2).join(". ");
  return said ? `${said}.` : "Nothing else you own fits better right now.";
}

function renderPick() {
  const box = el.querySelector("#wtp-pick");
  const { minutes, mood, installedOnly, controllerOnly } = state.opts;
  const { list } = pickForMe(state.games, { minutes, mood, installedOnly,
    controllerOnly, exclude: new Set([...state.seen, ...state.snoozed]) });
  const pick = list[0];
  if (!pick) {
    state.current = null;
    box.innerHTML = `<div class="wtp-empty">${icon("dice", { size: 28 })}
      <p>Nothing fits those filters.</p><span>Loosen the time, mood, or toggles.</span></div>`;
    return;
  }
  state.current = pick.g;
  const g = pick.g;
  // Key art if orbit has it, else the cover — either way it is the game's own
  // artwork behind the words, not a panel colour (r9d-pick).
  const art = g.background_path || g.cover_path;
  const facts = [
    g.completion_status === "playing" ? "Partway through"
      : g.completion_status === "plan" ? "On your backlog"
      : !playedAny(g) ? "Never played" : null,   // account-aware (game-signals)
    formatRating(g), lengthFact(g), firstGenre(g),   // names its own scale (F13)
    g.installed ? "Installed" : "Not installed",
  ].filter(Boolean).join("  ·  ");
  box.innerHTML = `<article class="wtp-hero${art ? "" : " noart"}">
    ${art ? `<div class="wtp-hero-art"
      style="background-image:url('${cssUrl(mediaUrl(art, WIDTHS.home))}');${
        focusStyle(g, art, "background-position")}"></div>` : ""}
    <div class="wtp-hero-scrim"></div>
    <div class="wtp-hero-body">
      <p class="wtp-eyebrow">${esc(eyebrow(state.opts))}</p>
      <h3 id="wtp-details" role="button" tabindex="0"
        data-tip="Open its page">${esc(g.title)}</h3>
      <p class="wtp-why">${esc(why(pick))}</p>
      <p class="wtp-facts">${esc(facts)}</p>
      <div class="wtp-cta">
        ${g.installed
          ? `<button class="play-big" id="wtp-play">${icon("play", { fill: true })} Play</button>`
          : `<button class="play-big" id="wtp-play">${icon("external")} Open</button>`}
        <button class="ghost" id="wtp-another">${
          icon("refresh", { size: 16 })} Show me another</button>
        <button class="ghost" id="wtp-skip">Not tonight</button>
      </div>
    </div>
    ${g.cover_path ? `<div class="wtp-hero-cover" id="wtp-cover"><img
      src="${esc(mediaUrl(g.cover_path, WIDTHS.card))}"
      style="${focusStyle(g, g.cover_path)}" alt=""></div>` : ""}
  </article>`;
  el.querySelector("#wtp-play").addEventListener("click", playCurrent);
  el.querySelector("#wtp-another").addEventListener("click", another);
  el.querySelector("#wtp-skip").addEventListener("click", notTonight);
  // the title and the cover ARE the way to its page — a fourth button
  // wrapped the action row onto two lines
  const open = () => { close(); location.hash = `#/game/${g.id}`; };
  el.querySelector("#wtp-details").addEventListener("click", open);
  el.querySelector("#wtp-details").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); }
  });
  el.querySelector("#wtp-cover")?.addEventListener("click", open);
}

// "Not tonight": don't offer this one again for a fortnight. Kept in
// localStorage because it is a per-machine mood, not library data.
const SNOOZE_KEY = "wtp.notTonight";
const SNOOZE_DAYS = 14;

function loadSnoozed() {
  let store = null;
  try { store = JSON.parse(localStorage.getItem(SNOOZE_KEY)); } catch { /* junk */ }
  const { kept, ids } = pruneSnoozed(store, Date.now());
  try { localStorage.setItem(SNOOZE_KEY, JSON.stringify(kept)); } catch { /* full */ }
  return ids;
}

function notTonight() {
  const g = state.current;
  if (!g) return;
  state.snoozed.add(g.id);
  let store = {};
  try { store = JSON.parse(localStorage.getItem(SNOOZE_KEY)) || {}; } catch { /* junk */ }
  store[g.id] = Date.now() + SNOOZE_DAYS * 86400000;
  try { localStorage.setItem(SNOOZE_KEY, JSON.stringify(store)); } catch { /* full */ }
  renderPick();
}

async function playCurrent() {
  const g = state.current;
  if (!g) return;
  close();
  if (g.installed) {
    try { await launchGame(g.id); }
    catch { location.hash = `#/game/${g.id}`; }
  } else {
    location.hash = `#/game/${g.id}`;
  }
}

function another() {
  if (state.current) state.seen.add(state.current.id);
  // Walked the whole list? wrap around for an endless "show me another".
  // A game you said "not tonight" to stays out — that is the difference
  // between the two buttons, and wrapping must not quietly undo it.
  const remaining = pickForMe(state.games, { ...state.opts,
    exclude: new Set([...state.seen, ...state.snoozed]) }).list.length;
  if (!remaining) state.seen.clear();
  renderPick();
}

function reset() {           // a filter changed → start the ranked walk over
  state.seen.clear();
  renderControls();
  renderPick();
}

export async function openWhatToPlay() {
  if (!el) build();
  state = { games: [], seen: new Set(), snoozed: loadSnoozed(), current: null,
    opts: { minutes: null, mood: null, installedOnly: true, controllerOnly: false } };
  el.hidden = false;
  el.querySelector("#wtp-installed").checked = true;
  el.querySelector("#wtp-controller").checked = false;
  state.games = await getGames().catch(() => []);
  renderControls();
  renderPick();
}

export function close() { if (el) el.hidden = true; }
export function isOpen() { return !!el && !el.hidden; }
