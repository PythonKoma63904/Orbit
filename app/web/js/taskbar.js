// Bottom task strip (GOG Galaxy style): one row per running operation.
// Lives outside the views so it survives navigation. Two kinds of tasks:
//  - metadata fetches: discovered by polling /api/metadata/status, shown
//    with a real done/total progress bar + the title being processed
//  - in-flight promises (e.g. launcher scan): indeterminate sliding bar,
//    registered via beginTask()/endTask()
// The NOW-PLAYING game floats in its own dock —
// a compact mini-player centered above the bottom edge (cover · pulsing
// title · session minutes · End) — and the running game's cards breathe a
// neon glow via window.__nowPlayingId. The strip only carries real tasks.
import { mediaUrl, WIDTHS, focusStyle } from "./game-art.js";
import { getGame, getNowPlaying, getJustEnded, endNowPlaying, getSettings,
         metadataStatus,
         notifyNative } from "./api.js";
import { effectiveSecs } from "./game-signals.js";
import { isAsleep, onSleepChange } from "./idle.js";
import { esc, formatPlaytime } from "./text.js";

const tasks = new Map(); // id -> {label, detail, done, total} (done==null → indeterminate)
let seq = 0;
let baseDone = null;     // status.done accumulates across runs; remember run start

let nowPlaying = null;   // {id, title, cover_path} | null
let playingSince = null; // Date.now() when we first saw THIS game running
let dockHidden = false;  // ✕ hides the dock until the next game
const playSubs = new Set();

/** The id of the game orbit sees running, or null. */
export function nowPlayingId() { return nowPlaying?.id ?? null; }

/** Call `fn(id | null)` whenever the running game changes. Module-level
 *  callers only, once — like idle.js's onSleepChange (moving-covers.js). */
export function onNowPlaying(fn) { playSubs.add(fn); }

// Subscribers to the task list (couch's chrome shows the running task as a
// progress chip). Module-level callers only, once — every render calls them.
const taskSubs = new Set();
export function onTasks(fn) { taskSubs.add(fn); }

function render() {
  for (const fn of taskSubs) fn(taskSnapshot());
  const bar = document.getElementById("taskbar");
  bar.hidden = tasks.size === 0;
  if (bar.hidden) { bar.replaceChildren(); return; }
  bar.innerHTML = [...tasks.values()].map((t) => {
    const pct = t.done == null ? null
      : Math.round((t.done / Math.max(t.total, 1)) * 100);
    return `<div class="task-row">
      <span class="task-label">${esc(t.label)}</span>
      <div class="task-track">
        <div class="task-fill${pct == null ? " indeterminate" : ""}"
             ${pct == null ? "" : `style="width:${pct}%"`}></div>
      </div>
      ${t.detail ? `<span class="task-detail">${esc(t.detail)}</span>` : ""}
      ${t.done == null ? "" : `<span class="task-count">${t.done} / ${t.total}</span>`}
    </div>`;
  }).join("");
}

// elapsed label for the dock — since WE first saw the game (an app opened
// mid-session undercounts; honest enough for a glance)
function sessionLabel() {
  if (!playingSince) return "playing";
  const mins = Math.floor((Date.now() - playingSince) / 60000);
  if (mins < 1) return "just started";
  if (mins < 60) return `playing · ${mins} min`;
  return `playing · ${Math.floor(mins / 60)} h ${mins % 60} min`;
}

function renderDock() {
  let dock = document.getElementById("np-dock");
  if (!nowPlaying || dockHidden) { dock?.remove(); return; }
  if (!dock) {
    dock = document.createElement("div");
    dock.id = "np-dock";
    // bound ONCE: renderDock re-runs every poll, and re-binding here stacked
    // one navigation listener per 5 seconds (and older ones pointed at the
    // previous game). The inner buttons are recreated by innerHTML, so they
    // bind per render on purpose.
    dock.addEventListener("click", () => {
      if (nowPlaying) location.hash = `#/game/${nowPlaying.id}`;
    });
    document.body.append(dock);
  }
  // orbit's own tip, opening UPWARD — the dock sits on the bottom edge, and a
  // tip below it would fall off the window. This used to be `dock.title`, the
  // Windows tooltip, which made the hover pop-up look bad; its own buttons had to set their own or they inherited it and
  // “End session” claimed it would open a page.
  dock.dataset.tip = `Open ${nowPlaying.title}'s page`;
  dock.dataset.tipSide = "up";
  dock.removeAttribute("title");
  dock.innerHTML = `
    ${nowPlaying.cover_path
      ? `<img class="np-cover" src="${esc(mediaUrl(nowPlaying.cover_path, WIDTHS.thumb))}"
          style="${focusStyle(nowPlaying, nowPlaying.cover_path)}" alt="">` : ""}
    <div class="np-t">
      <b><span class="np-dot"></span>${esc(nowPlaying.title)}</b>
      <span>${esc(sessionLabel())}</span>
    </div>
    <button class="np-end" id="np-end" data-tip-side="up"
      data-tip="Ask the game to close">End session</button>
    <button class="np-x" id="np-hide" data-tip-side="up"
      data-tip="Hide this — the game keeps running">✕</button>`;
  dock.querySelector("#np-hide").addEventListener("click", (ev) => {
    ev.stopPropagation();
    dockHidden = true;
    renderDock();
  });
  dock.querySelector("#np-end").addEventListener("click", async (ev) => {
    ev.stopPropagation();
    const { appConfirm } = await import("./dialogs.js");
    if (!await appConfirm(`Ask ${nowPlaying?.title ?? "the game"} to close?`
        + " Same as clicking its ✕ — its own save prompts still apply.",
        { title: "End session", yes: "Close the game" })) return;
    ev.target.disabled = true;
    await endNowPlaying().catch(() => {});
  });
}

// mark/unmark the running game's cards with the classic neon-green
// `.running` glow (the library already paints its own via its poll; this
// covers Home shelf cards, which carry data-gid). Exported because a route
// change builds brand-new cards: without a repaint right after the view's
// data lands, a running game sat glow-less until the next 5 s poll.
export function paintRunningCards() {
  const id = nowPlaying ? String(nowPlaying.id) : null;
  document.querySelectorAll("[data-gid].running").forEach((el) => {
    if (el.dataset.gid !== id) el.classList.remove("running");
  });
  if (id) {
    document.querySelectorAll(`[data-gid="${id}"]`).forEach((el) =>
      el.classList.add("running"));
  }
}

// "2 h 14 min added to Terraria" — proof the session actually landed. The
// watcher writes it the moment the game's process is gone, so we ask the
// game for its newest session (our own elapsed undercounts when orbit was
// started mid-session). Falls back to what we timed if the write is slow.
// `since` is when WE first saw `prev` running, handed in BY VALUE: the caller
// resets `playingSince` on the very next line, and by the time the awaited
// settings call below returns it was already null — so the "orbit's own
// timing" fallback read 0 seconds and the toast was swallowed every time the
// session row was slow.
async function announceSession(prev, since) {
  const style = (await getSettings().catch(() => ({})))
    .display?.notifications ?? "toast";
  if (style === "silent") return;
  let secs = since ? Math.round((Date.now() - since) / 1000) : 0;
  let total = 0;
  for (const wait of [900, 2500]) {          // the write lands within a tick
    await new Promise((r) => setTimeout(r, wait));
    try {
      const g = await getGame(prev.id);
      const last = (g.sessions || [])[0];
      total = effectiveSecs(g);
      const endedAt = last ? new Date(last.ended_at).getTime() : 0;
      // ...and only the session that ended NOW: a launcher stub that vanished
      // is held by the watcher (not filed), so the newest sitting can be the
      // evening before it — which this used to announce a second time. The
      // 30 s of slack: `ended_at` is the LAST SIGHTING, up to ~25 s before the
      // game drops off now-playing (the watcher's 20 s absence window + a
      // tick), so a page that first saw the game inside that window still
      // gets its notice.
      if (last && Date.now() - endedAt < 10 * 60000
          && (!since || endedAt >= since - 30000)) {
        secs = last.duration_secs;
        break;
      }
    } catch { /* offline — use our own count */ }
  }
  if (secs < 60) return;                     // a false start isn't news
  const spent = formatPlaytime(secs);
  const title = `${spent} added to ${prev.title}`;
  const body = total ? `${formatPlaytime(total)} total · welcome back` : "";
  if (style === "windows" || document.hidden) {
    notifyNative(title, body).catch(() => {});
    return;
  }
  const { showToast } = await import("./toast.js");
  showToast({ title, body,
    img: mediaUrl(prev.cover_path, WIDTHS.thumb) || null,
    onClick: () => { location.hash = `#/game/${prev.id}`; } });
}

async function pollNowPlaying() {
  try {
    const { game } = await getNowPlaying();
    const changed = (game?.id ?? null) !== (nowPlaying?.id ?? null);
    // ANY change ends the game that was running — it exited, or another one
    // took its place. Only the first used to count, so switching straight from
    // one game to the next announced nothing for the one you left.
    const ended = changed ? nowPlaying : null;
    const since = playingSince;
    nowPlaying = game ? { id: game.id, title: game.title,
                          cover_path: game.cover_path,
                          art_focus: game.art_focus } : null;
    window.__nowPlayingId = nowPlaying?.id ?? null;
    if (changed) {
      dockHidden = false;               // a new game un-hides the dock
      if (ended) announceSession(ended, since);
      playingSince = nowPlaying ? Date.now() : null;
      for (const fn of playSubs) {
        try { fn(nowPlayingId()); } catch { /* one must not stop the rest */ }
      }
    }
    // The REQUEST keeps running while hidden on purpose (you are usually in
    // the game when a session ends). The repaint does not: rendering the dock
    // and sweeping ~300 posters for the running-game glow, every 5 s, into a
    // window nobody is looking at, is the one thing here that costs anything.
    if (document.hidden && !changed) return;
    renderDock();                        // refreshes the minute label too
    paintRunningCards();
  } catch { /* transient */ }
}

// "Close the hidden window while I play" (Settings → Automation): orbit let
// go of this window during the game and made it again once the session was
// filed. This page never saw the game running, so it asks the server — once;
// the answer is cleared, so a reload can't announce it twice — and says
// "2 h added to …" exactly as a page that had watched it would.
function announceEndedWhileAway() {
  getJustEnded()
    .then(({ game: g }) => g && announceSession(
      { id: g.id, title: g.title, cover_path: g.cover_path }, null))
    .catch(() => {});
}

/** The labels of the tasks running now — couch's Quick access reads them. */
export function runningTasks() { return [...tasks.values()].map((t) => t.label); }

/** Show an indeterminate bar until endTask(id) is called. */
export function beginTask(label) {
  const id = `task-${++seq}`;
  tasks.set(id, { label, done: null });
  render();
  return id;
}

export function endTask(id) {
  tasks.delete(id);
  render();
}

function applyMetaStatus(s) {
  if (s.pending > 0) {
    if (baseDone == null) baseDone = s.done; // run starts (or page loaded mid-run)
    const done = s.done - baseDone;
    tasks.set("metadata", {
      label: "Fetching metadata",
      detail: s.current ?? "",
      done,
      total: done + s.pending,
    });
  } else {
    baseDone = null;
    tasks.delete("metadata");
  }
  render();
}

async function poll() {
  if (isAsleep()) return;        // it only feeds the screen, and nobody is looking
  try { applyMetaStatus(await metadataStatus()); }
  catch { /* transient — next poll will catch up */ }
}

/** The running tasks, as the strip shows them — for a surface that draws its own
 *  line (couch's Rail panel). Plain copies: nothing here can change a task. */
export function taskSnapshot() {
  return [...tasks.values()].map(({ label, detail = null, done = null, total = null }) =>
    ({ label, detail, done, total }));
}

export function startTaskbar() {
  setInterval(poll, 2000);
  // keeps polling while hidden: you are usually IN the game (window behind
  // it, or minimized to the tray) exactly when the session ends, and that
  // is the moment worth reporting
  setInterval(pollNowPlaying, 5000);   // react within ~5 s
  // resume immediately when somebody is looking again (idle.js)
  onSleepChange((asleep) => { if (!asleep) { poll(); pollNowPlaying(); } });
  poll();
  pollNowPlaying();
  announceEndedWhileAway();
}

// used by debug probe pages and tests/test_ui_shell_infra.py only — the
// session-toast cases drive a poll by hand instead of waiting out the 5 s timer
export const _testHooks = { applyMetaStatus, pollNowPlaying,
                            announceEndedWhileAway };
