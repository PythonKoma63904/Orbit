// "Hours by launcher" — the view that opens when the user presses a game's hours
// The hours are the sum of every launcher; this view lists each one
//
// The rows are the server's (`hours_by_launcher` on GET /api/games/<id>,
// games_repo.hours_by_launcher): built from the same grouping as the number
// every other page counts, so the rows here always add up to it. This module
// only draws them — it derives nothing. The window is dialogs.js `appPanel`,
// the one dialog.
import { appPanel } from "./dialogs.js";
import { brandMark } from "./brands.js";
import { icon } from "./icons.js";
import { esc, formatPlaytime } from "./text.js";
import { hoursReporter, hoursSourceLabel, isCustomSource, launcherLabel,
         providerLabel } from "./labels.js";

const dur = (secs) => formatPlaytime(secs) ?? "0 min";

function mark(key) {
  if (key === "orbit") return icon("clock", { size: 18 });
  if (key === "you") return icon("edit", { size: 18 });
  return brandMark(key, { size: 18 })
    ?? icon(isCustomSource(key) ? "folder" : "gamepad", { size: 18 });
}

// Under a launcher's name: who told orbit. One reading says where it came
// from; two readings of one launcher (Steam's own number and GOG Galaxy's
// reading of it) are both shown, and said to count once.
function readingsLine(row, provider) {
  const rs = row.readings || [];
  if (row.key === "orbit") return "Games you started from orbit";
  if (row.key === "you") return "The hours you typed in";
  const who = (r) => (r.source === "account"
    ? `your ${providerLabel(provider)} account` : hoursReporter(r.source));
  if (rs.length === 1) return `From ${who(rs[0])}`;
  return `${rs.map((r) => `${who(r)} ${dur(r.secs)}`).join(" · ")} — the same clock, counted once`;
}

function rowHTML(row, provider, picking) {
  const off = picking && !row.counted_secs;
  return `<li class="hbl-row${off ? " off" : ""}">
    <span class="hbl-mark">${mark(row.key)}</span>
    <span class="hbl-name"><b>${esc(launcherLabel(row.key))}</b>
      <small>${esc(readingsLine(row, provider))}</small></span>
    <span class="hbl-secs">${esc(dur(row.secs))}</span>
  </li>`;
}

// A launcher with nothing recorded has no server row; two are still worth a
// line: orbit's own timing, and the store the game belongs to ("if any").
function emptyHTML(key, why) {
  return `<li class="hbl-row none">
    <span class="hbl-mark">${mark(key)}</span>
    <span class="hbl-name"><b>${esc(launcherLabel(key))}</b>
      <small>${esc(why)}</small></span>
    <span class="hbl-secs">nothing yet</span>
  </li>`;
}

/** The view's body for game `g` (a GET /api/games/<id> answer). */
export function hoursViewHTML(g) {
  const view = g.hours_by_launcher || { total: 0, pick: null, launchers: [] };
  const rows = view.launchers || [];
  const has = new Set(rows.map((r) => r.key));
  const picking = Boolean(view.pick);
  const extra = [];
  if (!has.has("orbit")) extra.push(emptyHTML("orbit", "Start it from orbit and it is timed here"));
  const store = g.provider;
  if (store && !has.has(store) && !isCustomSource(store) && store !== "manual") {
    extra.push(emptyHTML(store, `${providerLabel(store)} hasn't reported any hours`));
  }
  const totalLabel = picking
    ? `Only ${hoursSourceLabel(view.pick, store)} counts — your choice`
    : "All added up";
  return `<div class="hbl">
    <ul class="hbl-list">${rows.map((r) => rowHTML(r, store, picking)).join("")}${
      extra.join("")}</ul>
    <div class="hbl-total"><span>${esc(totalLabel)}</span><b>${esc(dur(view.total))}</b></div>
    <p class="hbl-why">This total is what Stats, covers and sorting count.${
      picking ? " Change it under “Counts everywhere” on the game's page." : ""}</p>
  </div>`;
}

/** Opens the view; resolves when the user closes it. */
export function openHoursView(g) {
  return appPanel({
    title: `${g.title} — hours by launcher`,
    bodyHTML: hoursViewHTML(g),
    modalClass: "hours-view",
    cancel: "Close",
  });
}
