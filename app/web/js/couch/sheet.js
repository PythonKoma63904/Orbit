// THE couch sheet — today's ☰ list overlay, generalised: the Quick menu, the
// wallpaper picker and the wishlist "Remove it?" question are all one list on
// one layer (kind "list"). Lines are `{label, do}`; a line with `hold` is HELD
// to fire (the power lines), never pressed. Later additions fill it with More
// sheets and pickers through the same openList().
// Moved verbatim out of views/fullscreen.js.
import { holdStep } from "../fs-input.js";
import { esc } from "../text.js";
import { orbitMark } from "../orbit-mark.js";
import { blip } from "./parts.js";

export function install(c) {
  const { view, root } = c;
  // what the open list shows — read by the menu that fills it
  const sheet = { heading: "", focus: 0, items: [] };

  /** Open the list as a layer. `items` may be a function, called once the
   *  layer is on the stack (the menu's lines ask what it was opened about). */
  function openList({ heading, focus = 0, items, entry = {} }) {
    sheet.heading = heading;
    sheet.focus = focus;
    if (!(typeof items === "function")) sheet.items = items;
    const e = c.stack.push({ kind: "list", layer: true, ...entry });
    if (typeof items === "function") sheet.items = items();
    renderList();
    return e;
  }

  function renderList() {
    let ov = view.querySelector("#fs-list");
    if (!ov) { ov = document.createElement("div"); ov.id = "fs-list"; ov.className = "fs-list-ov"; root.appendChild(ov); }
    const running = c.stack.screen("list")?.running;
    const ring = `<span class="fs-hold-ring" aria-hidden="true"><svg viewBox="0 0 24 24">
      <circle class="track" cx="12" cy="12" r="10" pathLength="100"/>
      <circle class="fill" cx="12" cy="12" r="10" pathLength="100"/></svg></span>`;
    const item = (it, i) => {
      const cls = `fs-list-item${it.hold ? " fs-hold" : ""}${i === sheet.focus ? " focus" : ""}`
        + (it.blocked ? " blocked" : "");
      return `<button class="${cls}" data-i="${i}"${it.id ? ` data-act="${esc(it.id)}"` : ""}${it.blocked ? ' aria-disabled="true"' : ""}>${
        esc(it.label)}${it.hold && !it.blocked ? ring : ""}</button>`;
    };
    const head = (it, i) => it.hold && !sheet.items[i - 1]?.hold
      ? `<div class="fs-list-sep" role="separator"></div>${running
        ? `<p class="fs-list-note">${esc(running.title)} is still running — quit it first.</p>` : ""}`
      : "";
    // Quick access (Guide) is the right-hand drawer: the same lines, with the
    // header (the mark and the word) and the four cards above them.
    const drawer = !!c.stack.screen("list")?.drawer;
    ov.className = drawer ? "fs-list-ov fs-quick" : "fs-list-ov";
    const top = drawer
      ? `<header class="fs-quick-head">${orbitMark({ size: 26 })}<span class="fs-quick-word">orbit</span>
          <h2>${esc(sheet.heading)}</h2></header>${c.stack.screen("list")?.cards || ""}`
      : `<h2>${esc(sheet.heading)}</h2>`;
    ov.innerHTML = `<div class="fs-list-card${drawer ? " fs-quick-drawer" : ""}">${top}
      ${sheet.items.map((it, i) => head(it, i) + item(it, i)).join("")}</div>`;
    ov.hidden = false;
    // a tap beside the card (the dim, or the rest of the window) is "never
    // mind" — B by touch; a tap on the card itself is not
    ov.onclick = (e) => { if (!e.target.closest(".fs-list-card")) c.onBack(); };
    for (const b of ov.querySelectorAll(".fs-list-item"))
      b.addEventListener("click", () => { sheet.focus = Number(b.dataset.i); sheet.items[sheet.focus].do?.(); });
    // a power line is held by a finger or a mouse button too — down arms it,
    // up (anywhere in couch, see the root listeners) or sliding off lets go
    for (const b of ov.querySelectorAll(".fs-list-item.fs-hold")) {
      b.addEventListener("pointerdown", () => {
        sheet.focus = Number(b.dataset.i);
        for (const x of ov.querySelectorAll(".fs-list-item"))
          x.classList.toggle("focus", x === b);
        c.renderActbar();
        startHold("pointer");
      });
      b.addEventListener("pointerleave", () => releaseHold("pointer"));
    }
    ov.querySelector(".fs-list-item.focus")?.scrollIntoView({ block: "nearest" });
    c.renderActbar();
    root.focus();   // keep keys on the shell so Esc/B reliably closes the menu
  }
  function closeList() {
    const ov = view.querySelector("#fs-list");
    if (ov) ov.hidden = true;
    sheet.cancel = null;
    c.stack.drop("list");
    c.renderActbar();
    root.focus();
  }

  // ---------- held lines: hold to confirm ----------
  // The hold rides on the list's own stack entry, like the game it was opened
  // about: closing the list drops it, and nothing beside the stack remembers.
  // A press on a held line arms the ring (or, when it is blocked, refuses).
  // True when the focused line is a held line, so the caller does nothing else.
  // A key's auto-repeat never arms one: a fired hold needs a new press.
  function startHold(src, repeat = false) {
    if (!c.at("list")) return false;
    const it = sheet.items[sheet.focus];
    if (!it?.hold) return false;
    const entry = c.stack.top();
    if (repeat || entry.hold) return true;
    if (it.blocked) { blip("back"); return true; }
    entry.hold = { i: sheet.focus, src, start: performance.now() };
    blip("select");
    return true;
  }
  function releaseHold(src) {
    const h = c.stack.screen("list")?.hold;
    if (h && h.src === src) h.up = true;
  }
  function paintHold(i, progress) {
    const b = view.querySelector(`#fs-list .fs-list-item[data-i="${i}"]`);
    if (!b) return;
    b.style.setProperty("--hold", String(progress));
    b.classList.toggle("holding", progress > 0);
  }
  // Every frame (from the pad poll, which runs with or without a pad).
  // `padA` is whether the first pad's A is down right now.
  function tickHold(padA) {
    const entry = c.stack.screen("list");
    const h = entry?.hold;
    if (!h) return;
    const it = sheet.items[h.i];
    const down = c.at("list") && it?.hold && !it.blocked
      && (h.src === "pad" ? padA : !h.up);
    const r = holdStep(h, down, performance.now());
    entry.hold = r.hold;
    paintHold(h.i, r.progress);
    if (r.fire) it.fire?.();
  }

  Object.assign(c, { sheet, openList, renderList, closeList, startHold, releaseHold, tickHold });

  return [{
    kind: "list",
    layer: true,
    features: [],
    render: renderList,
    onDir(_c, dir) {
      const held = c.stack.top().hold;
      if (held) { paintHold(held.i, 0); c.stack.top().hold = null; }
      if (dir === "up") sheet.focus = Math.max(0, sheet.focus - 1);
      if (dir === "down") sheet.focus = Math.min(sheet.items.length - 1, sheet.focus + 1);
      // a line may act on focus (the ☰ Layout sheet swaps the shell live)
      sheet.items[sheet.focus]?.focus?.();
      renderList();
      return true;
    },
    onSelect() { sheet.items[sheet.focus]?.do(); },
    // B (or a tap on the dim area) closes the list. A line that changed
    // something live leaves `cancel` behind to put it back.
    onBack() { const cancel = sheet.cancel; closeList(); cancel?.(); return true; },
    hints: (_c, _e, h, GLY) => {
      // a held line is HELD, so its hint is a hint, not a tap target (a tap
      // is a press and a release — it could never fill the ring)
      const it = sheet.items[sheet.focus];
      return (it?.hold ? (it.blocked ? "" : h(null, GLY.select, it.holdHint))
        : h("select", GLY.select, "Choose")) + h("back", GLY.back, "Close");
    },
  }];
}
