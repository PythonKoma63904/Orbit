// Couch's Notifications: the unseen notices first, then the
// last few already seen — the desktop's bell list, read from the same endpoints
// (getNotices / getNoticesHistory). A notice is marked seen with A, and the first
// row marks them all. A notice's link opens a browser, so it stays on the desktop.
import { getNotices, getNoticesHistory, ackNotice, ackAllNotices } from "../../api.js";
import { esc } from "../../text.js";
import { couchError } from "../parts.js";

const HISTORY_SHOWN = 12;

export function install(c) {
  const { root } = c;

  function rowsOf(e) {
    const all = e.items || [];
    const rows = [];
    if (e.unseen?.length) rows.push({ row: "all", title: "Mark all as seen", body: `${e.unseen.length} new` });
    for (const n of all) rows.push({ row: "notice", n });
    return rows;
  }

  function paint(e) {
    if (c.stack.top() !== e) return;
    const rows = rowsOf(e);
    c.stage.className = "fs-stage fs-notes";
    c.stage.innerHTML = `<h2 class="fs-notes-head">Notifications</h2>
      <ol class="fs-notes-list" id="fs-notes-list">${!e.ready ? `<li class="fs-note-empty">…</li>`
        : !rows.length ? `<li class="fs-note-empty">All caught up. Nothing new from the shops or your library.</li>`
        : rows.map((r, i) => r.row === "all"
          ? `<li class="fs-note-row fs-note-all${i === e.row ? " focus" : ""}" data-i="${i}"><b>${esc(r.title)}</b><span>${esc(r.body)}</span></li>`
          : `<li class="fs-note-row${r.n.seen_at ? "" : " new"}${i === e.row ? " focus" : ""}" data-i="${i}">
              <b>${esc(r.n.title)}</b>${r.n.body ? `<span>${esc(r.n.body)}</span>` : ""}
              <i>${r.n.seen_at ? "Seen" : "New"}</i></li>`).join("")}</ol>`;
    for (const li of c.stage.querySelectorAll(".fs-note-row"))
      li.addEventListener("click", () => { e.row = Number(li.dataset.i); act(e); });
    c.stage.querySelector(".fs-note-row.focus")?.scrollIntoView({ block: "nearest" });
    c.renderActbar();
  }

  async function load(e) {
    if (e.loading) return;
    e.loading = true;
    try {
      const [now, hist] = await Promise.all([getNotices(), getNoticesHistory()]);
      e.unseen = now.unseen || [];
      const seen = (hist.notices || []).filter((n) => n.seen_at).slice(0, HISTORY_SHOWN);
      e.items = [...e.unseen, ...seen];
      e.ready = true;
    } catch (err) {
      e.ready = true; e.items = [];
      couchError("Couldn't read your notifications", err);
    }
    e.loading = false;
    paint(e);
  }

  async function act(e) {
    const r = rowsOf(e)[e.row || 0];
    if (!r) return;
    try {
      if (r.row === "all") await ackAllNotices();
      else if (!r.n.seen_at) await ackNotice(r.n.id);
      else return paint(e);
    } catch (err) { couchError("Couldn't mark them as seen", err); return; }
    e.ready = false; e.loading = false;
    load(e);
  }

  return [{
    kind: "notifications",
    features: ["nav-notifications"],
    render(_c, entry) { if (!entry.ready && !entry.loading) load(entry); else paint(entry); },
    enter(_c, entry) { entry.row = 0; entry.ready = false; load(entry); },
    onDir(_c, dir) {
      const e = c.stack.top();
      const n = rowsOf(e).length;
      e.row = Math.min(n - 1, Math.max(0, (e.row || 0) + (dir === "down" ? 1 : -1)));
      paint(e);
      return true;
    },
    onSelect() { act(c.stack.top()); },
    onBack() { c.popStage(); c.renderActbar(); root.focus(); return true; },
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Mark as seen") + h(null, "↕", "Move") + h("back", GLY.back, "Back"),
  }];
}
