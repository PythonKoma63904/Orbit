// Couch's What's new: the newest few announcements from
// /changelog.json, the same file the desktop's version pill opens. Plain words:
// the headline, the one-sentence intro and the notes, with **bold** kept as bold.
import { rich } from "../../changelog-derive.js";
import { esc } from "../../text.js";

const SHOWN = 3;

export function install(c) {
  const { root } = c;
  let log = null;

  function paint() {
    c.stage.className = "fs-stage fs-whatsnew";
    const body = log === null ? `<p class="fs-whatsnew-muted">…</p>`
      : !log.length ? `<p class="fs-whatsnew-muted">Nothing to show yet.</p>`
      : log.slice(0, SHOWN).map((r) => `<article class="fs-whatsnew-entry">
          <header><b>${esc(r.title || `Version ${r.version}`)}</b><span>${esc(r.date || "")}</span></header>
          ${r.intro ? `<p class="fs-whatsnew-intro">${rich(r.intro)}</p>` : ""}
          <ul>${(r.notes || []).map((n) => `<li>${rich(n)}</li>`).join("")}</ul>
        </article>`).join("");
    c.stage.innerHTML = `<h2 class="fs-whatsnew-head">What's new</h2><div class="fs-whatsnew-body" id="fs-whatsnew-body">${body}</div>`;
    c.renderActbar();
  }

  async function load() {
    try { log = await (await fetch("/changelog.json")).json(); }
    catch { log = []; }
    if (c.stack.top()?.kind === "whatsnew") paint();
  }

  return [{
    kind: "whatsnew",
    features: ["nav-whats-new"],
    render() { paint(); if (log === null) load(); },
    enter() { paint(); load(); },
    onDir(_c, dir) {
      const el = c.stage.querySelector("#fs-whatsnew-body");
      if (el) el.scrollTop += dir === "down" ? 80 : dir === "up" ? -80 : 0;
      return true;
    },
    onSelect() {},
    onBack() { c.popStage(); c.renderActbar(); root.focus(); return true; },
    hints: (_c, _e, h, GLY) => h(null, "↕", "Scroll") + h("back", GLY.back, "Back"),
  }];
}

