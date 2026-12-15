// Global Ctrl+K command palette: fuzzy-search games + quick "go to" commands +
// surprise me. Mounted once from app.js. Vanilla, no deps.
import { mediaUrl, WIDTHS, focusStyle } from "./game-art.js";
import { getGames, getSettings, launchGame } from "./api.js";
import { lastPlayedMax } from "./game-signals.js";
import { fuzzyScore } from "./search.js";
import { icon } from "./icons.js";
import { openWhatToPlay } from "./whattoplay.js";
import { esc } from "./text.js";

let el, input, list, games = [], rows = [], sel = 0, opened = false;
let homeOff = false;     // display.nav.home === false: the page is switched off
let prevFocus = null;    // whatever had the keyboard when the palette opened

// `hint` is plain text; `hintIcon` is an icons.js NAME drawn by icon(). The
// "What should I play?" row used to pass icon() MARKUP as `hint`, which paint()
// escapes like any other text — so the row ended in a literal "<svg …".
const COMMANDS = [
  { id: "home", label: "Home", hint: "go", run: () => { location.hash = "#/"; } },
  { label: "Library", hint: "go", run: () => { location.hash = "#/library"; } },
  { label: "Stats", hint: "go", run: () => { location.hash = "#/stats"; } },
  { label: "Wishlist", hint: "go", run: () => { location.hash = "#/wishlist"; } },
  { label: "Settings", hint: "go", run: () => { location.hash = "#/settings"; } },
  { label: "What should I play? — a smart pick", hintIcon: "sparkles", run: () => openWhatToPlay() },
  { label: "Surprise me — pick a random game", hint: "▶", run: () => randomGame() },
  { label: "Redeem a key — Steam, GOG, Epic…", hintIcon: "key",
    run: () => import("./key-redeem.js").then((m) => m.askForKey()) },
];

export function randomGame(pool) {
  const src = (pool && pool.length) ? pool : games;
  if (!src.length) return;
  const g = src[Math.floor(Math.random() * src.length)];
  location.hash = `#/game/${g.id}`;
}

function build() {
  el = document.createElement("div");
  el.id = "cmdk";
  el.className = "cmdk-overlay";
  el.hidden = true;
  el.innerHTML = `<div class="cmdk-box">
    <input class="cmdk-input" type="text"
      placeholder="Search games or jump to…  (Esc to close)">
    <ul class="cmdk-list"></ul></div>`;
  document.body.append(el);
  input = el.querySelector(".cmdk-input");
  list = el.querySelector(".cmdk-list");
  input.addEventListener("input", render);
  input.addEventListener("keydown", onKey);
  el.addEventListener("click", (e) => { if (e.target === el) close(); });
}

function render() {
  const q = input.value.trim();
  rows = [];
  for (const c of COMMANDS) {
    if (c.id === "home" && homeOff) continue;   // switched off: not a door to offer
    if (!q || fuzzyScore(q, c.label) >= 0) rows.push({ type: "cmd", ...c });
  }
  const matched = q
    ? games.map((g) => ({ g, s: fuzzyScore(q, g.title) }))
        .filter((x) => x.s >= 0).sort((a, b) => b.s - a.s).slice(0, 8).map((x) => x.g)
    // Nothing typed yet? Show what was last being played, not whatever the API
    // happened to return first (which was alphabetical, so the palette always
    // opened on "Amber Lantern").
    : [...games]
        .sort((a, b) => lastPlayedMax(b) - lastPlayedMax(a))
        .slice(0, 6);
  for (const g of matched) rows.push({ type: "game", g });
  sel = 0;
  paint();
}

function paint() {
  list.replaceChildren(...rows.map((r, i) => {
    const li = document.createElement("li");
    li.className = "cmdk-row" + (i === sel ? " sel" : "");
    li.innerHTML = r.type === "game"
      ? `${r.g.cover_path
          ? `<img class="cmdk-thumb" src="${esc(mediaUrl(r.g.cover_path, WIDTHS.thumb))}"
              style="${focusStyle(r.g, r.g.cover_path)}" alt="">`
          : `<span class="cmdk-ph">${icon("gamepad", { size: 14 })}</span>`}
        <span class="cmdk-label">${esc(r.g.title)}</span>
        <span class="cmdk-hint">${r.g.installed ? "▶ play" : "open"}</span>`
      : `<span class="cmdk-ph">${icon("arrowRight", { size: 14 })}</span>
        <span class="cmdk-label">${esc(r.label)}</span>
        <span class="cmdk-hint">${r.hintIcon ? icon(r.hintIcon, { size: 14 }) : esc(r.hint || "")}</span>`;
    li.addEventListener("click", () => run(i));
    li.addEventListener("mousemove", () => { sel = i; paintSel(); });
    return li;
  }));
}

function paintSel() {
  [...list.children].forEach((c, i) => c.classList.toggle("sel", i === sel));
}

function onKey(e) {
  if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(sel + 1, rows.length - 1); paintSel(); scrollSel(); }
  else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(sel - 1, 0); paintSel(); scrollSel(); }
  else if (e.key === "Enter") { e.preventDefault(); run(sel); }
  // The palette floats over whatever opened it (a dialog, What's new). Escape
  // is ITS key now — stopped here, or it bubbles to the global handler and
  // closes the window underneath as well.
  else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
}

function scrollSel() { list.children[sel]?.scrollIntoView({ block: "nearest" }); }

async function run(i) {
  const r = rows[i];
  if (!r) return;
  close();
  if (r.type === "cmd") { r.run(); return; }
  if (r.g.installed) {
    try { await launchGame(r.g.id); }
    catch { location.hash = `#/game/${r.g.id}`; }
  } else {
    location.hash = `#/game/${r.g.id}`;
  }
}

export async function openPalette() {
  if (!el) build();
  if (!opened) prevFocus = document.activeElement;   // a second Ctrl+K must not remember our own input
  opened = true;
  el.hidden = false;
  input.value = "";
  const [all, settings] = await Promise.all([
    getGames().catch(() => games),
    getSettings().catch(() => ({}))]);
  games = all;
  homeOff = settings.display?.nav?.home === false;
  render();
  input.focus();
}

export function close() {
  if (!el || !opened) return;      // the global Esc handler calls this on every press
  el.hidden = true;
  opened = false;
  // hand the keyboard back, or it drops to <body>
  const back = prevFocus;
  prevFocus = null;
  if (back && back !== document.body && back.isConnected) back.focus({ preventScroll: true });
}
export function isOpen() { return opened; }
