// dialogs.js questions answered INSIDE couch. While couch is
// up, dialogs.js hands every question here (setDialogHost, wired by engine.js);
// the question is a layer on the stack (kind "ask"), painted inside `.fs2`, and
// the pad, keys and taps answer it — never the desktop overlay under couch.
// The shape of a question and its answers is couch-ask-derive.js (Node-tested).
import { esc } from "../text.js";
import { questionOf, answerOf } from "../couch-ask-derive.js";
import { blip } from "./parts.js";

export function install(c) {
  const { root } = c;
  // The one open question: { resolve, stops, focus }. A stop is anything
  // painted with data-v (an answer) or a text field (.dlg-input).
  let open = null;

  function paint() {
    let el = root.querySelector("#fs-ask");
    if (!el) {
      el = document.createElement("div");
      el.id = "fs-ask";
      el.className = "fs-ask-ov";
      root.appendChild(el);
      // a tap on a stop answers it; a tap on the dim area is B
      el.addEventListener("click", (e) => {
        if (!open) return;
        if (e.target === el) { finish(null); return; }
        const b = e.target.closest("[data-v]");
        if (b && el.contains(b)) finish(b.dataset.v);
      });
    }
    const q = open.q;
    const swatches = q.swatches
      ? `<div class="fs-ask-swatches">${q.swatches.map((hex) =>
          `<button type="button" class="fs-ask-sw" data-v="${esc(hex)}"
             style="background:${esc(hex)}"></button>`).join("")}</div>` : "";
    const items = q.items.length
      ? `<ul class="fs-ask-items">${q.items.map((it) => `<li>${esc(it.title)}</li>`).join("")}</ul>` : "";
    const preview = q.preview ? `<img class="fs-ask-preview" src="${esc(q.preview)}" alt="">` : "";
    const buttons = q.buttons.map((b) =>
      `<button type="button" class="fs-ask-btn${b.kind ? ` ${esc(b.kind)}` : ""}" data-v="${esc(String(b.value))}">${esc(b.label)}</button>`).join("");
    el.innerHTML = `<div class="fs-ask-card">
      <h2>${esc(q.title)}</h2>${preview}${items}${q.bodyHTML}${swatches}
      <div class="fs-ask-row">${buttons}</div></div>`;
    el.hidden = false;
    // the focus ring and the keyboard follow the pad's stop, painted after
    // the card exists (the stops are the card's own answers and fields)
    const stops = collectStops();
    stops.forEach((n, i) => n.classList.toggle("focus", i === open.focus));
    const at = stops[open.focus];
    if (at?.matches(".dlg-input")) at.focus({ preventScroll: true });
    else root.focus();
    c.renderActbar();
  }

  // The answer stops, in the order a pad moves through them: the swatches or
  // the body's own answers and text fields, then the button row.
  function collectStops() {
    const el = root.querySelector("#fs-ask");
    return el ? [...el.querySelectorAll(".fs-ask-card [data-v], .fs-ask-card .dlg-input")] : [];
  }
  function stopAt(i) { return collectStops()[i] || null; }

  function move(delta) {
    const n = collectStops().length;
    if (!n) return;
    open.focus = (open.focus + delta + n) % n;
    paint();
  }

  // Close the question and hand its answer back. `raw` is the answer's data-v
  // ("__ok", "__cancel" or a value), or null for B / a tap on the dim area.
  function finish(raw) {
    if (!open) return;
    const cur = open;
    open = null;
    const v = raw === null ? "__cancel" : raw;
    const input = root.querySelector("#fs-ask .dlg-input");
    const value = answerOf(v, input ? input.value : undefined);
    c.stack.drop("ask");
    const el = root.querySelector("#fs-ask");
    if (el) { el.hidden = true; el.innerHTML = ""; }
    c.renderActbar();
    root.focus();
    blip(v === "__cancel" ? "back" : "select");
    cur.resolve(value);
  }

  /** dialogs.js's host: returns the question's promise. */
  function ask(req) {
    if (open) finish(null);                    // one question at a time, as desktop
    const q = questionOf(req);
    return new Promise((resolve) => {
      open = { resolve, q, focus: 0 };
      c.stack.push({ kind: "ask", layer: true });
      paint();
    });
  }

  const page = {
    kind: "ask",
    layer: true,
    modal: true,
    features: [],
    render: paint,
    onDir(_c, dir) {
      if (dir === "up" || dir === "left") move(-1);
      else move(1);
      return true;
    },
    onSelect() {
      const at = stopAt(open.focus);
      if (!at) return;
      finish(at.matches(".dlg-input") ? "__ok" : at.dataset.v);
    },
    onBack() { finish(null); return true; },
    // a text field takes the letters; Backspace edits it (the engine asks
    // before its shortcuts, so x/y/f/m/v type instead of acting)
    typeKey(e) {
      const at = stopAt(open?.focus ?? -1);
      if (!at?.matches(".dlg-input")) return false;
      if (e.key === "Backspace") at.value = at.value.slice(0, -1);
      else if (e.key.length === 1) at.value += e.key;
      else return false;
      return true;
    },
    hints: (_c, _e, h, GLY) => {
      const at = open ? stopAt(open.focus) : null;
      return (at?.matches(".dlg-input") ? "" : h("select", GLY.select, "Choose"))
        + h("back", GLY.back, "Cancel");
    },
  };

  Object.assign(c, { ask });
  // couch closes while a question is open: the question answers null (the
  // desktop's "cancelled") rather than leaving its caller waiting forever
  c.onTeardown(() => { if (open) finish(null); });
  return [page];
}
