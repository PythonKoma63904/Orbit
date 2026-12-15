// Couch's Now playing: what orbit sees running right now,
// reached from the ☰ menu while a game runs (the chip beside the clock shows the
// same title). Open its page, or end the session the way the desktop's dock does.
import { getNowPlaying, endNowPlaying } from "../../api.js";
import { esc } from "../../text.js";
import { playtimeLabel, couchError } from "../parts.js";

export function install(c) {
  const { root } = c;

  function paint(e) {
    if (c.stack.top() !== e) return;
    const g = e.game;
    c.stage.className = "fs-stage fs-nowplaying";
    const rows = g ? [{ id: "open", label: "Open its page" }, { id: "end", label: "End this session" }] : [];
    c.stage.innerHTML = `<div class="fs-np">
      <h2>Now playing</h2>
      ${!e.ready ? `<p class="fs-np-muted">…</p>`
        : !g ? `<p class="fs-np-muted">Nothing is running that orbit is timing.</p>`
        : `<p class="fs-np-title">${esc(g.title)}</p>${playtimeLabel(g) ? `<p class="fs-np-muted">${esc(playtimeLabel(g))}</p>` : ""}`}
      <ol class="fs-np-rows">${rows.map((r, i) =>
        `<li class="fs-np-row${i === (e.row || 0) ? " focus" : ""}" data-i="${i}" data-id="${r.id}">${esc(r.label)}</li>`).join("")}</ol>
    </div>`;
    for (const li of c.stage.querySelectorAll(".fs-np-row"))
      li.addEventListener("click", () => { e.row = Number(li.dataset.i); act(e); });
    c.renderActbar();
  }

  async function load(e) {
    try { e.game = (await getNowPlaying())?.game || null; }
    catch (err) { e.game = null; couchError("Couldn't read what's running", err); }
    e.ready = true;
    paint(e);
  }

  async function act(e) {
    const id = e.game ? ["open", "end"][e.row || 0] : null;
    if (id === "open") {
      const full = c.allGames.find((x) => x.id === e.game.id);
      if (full) c.openCouchDetail(full);
    } else if (id === "end") {
      try { await endNowPlaying(); e.game = null; } catch (err) { couchError("Couldn't end the session", err); }
      paint(e);
    }
  }

  return [{
    kind: "nowplaying",
    features: ["sys-now-playing"],
    render(_c, entry) { if (!entry.ready) load(entry); else paint(entry); },
    enter(_c, entry) { entry.row = 0; entry.ready = false; load(entry); },
    onDir(_c, dir) {
      const e = c.stack.top();
      e.row = Math.min(1, Math.max(0, (e.row || 0) + (dir === "down" ? 1 : -1)));
      paint(e);
      return true;
    },
    onSelect() { act(c.stack.top()); },
    onBack() { c.popStage(); c.renderActbar(); root.focus(); return true; },
    hints: (_c, e, h, GLY) => (e.game ? h("select", GLY.select, "Choose") + h(null, "↕", "Move") : "")
      + h("back", GLY.back, "Back"),
  }];
}
