// orbit's own drop-down: the last native OS surface, replaced.
//
// A `<select>`'s CLOSED box can be styled; its open LIST cannot — Windows draws
// that popup itself and ignores every CSS rule you write, including
// `option { background }`, which is why round 15's attempt changed nothing.
// It was reported three times ("Bad looking dropdown menu especially
// because windowsxp dropdown", "windowsxp dropdown", "looks extremely bad"):
// a square light-grey list box with a system font and a hard OS shadow, on a
// pure-black app.
//
// **The `<select>` stays in the DOM.** It keeps the id, the value, and every
// `change` listener already wired to it — twelve of them across four views, in
// code this module never touches. All that changes is that it is hidden and a
// button plus a listbox drive it. That is the same "keep every id, move only
// the element" trick the library toolbar regroup used, and it is why this
// lands without editing a single view.
//
// The open list is a SINGLETON on <body>, not a child of the control. A list
// rendered inside the toolbar would be clipped by the first ancestor with a
// hidden overflow — the lesson the cover tooltips taught twice.
import { icon } from "./icons.js";
import { esc } from "./text.js";

let pop = null;          // the one open list
let owner = null;        // the .sel-btn it belongs to

function popup() {
  if (!pop) {
    pop = document.createElement("div");
    pop.className = "sel-pop";
    pop.setAttribute("role", "listbox");
    pop.hidden = true;
    document.body.appendChild(pop);
  }
  return pop;
}

function close() {
  if (pop) pop.hidden = true;
  if (owner) owner.setAttribute("aria-expanded", "false");
  owner = null;
}

function place(btn) {
  const p = popup();
  const r = btn.getBoundingClientRect();
  const box = p.getBoundingClientRect();
  const EDGE = 8;
  let top = r.bottom + 6;
  if (top + box.height > innerHeight - EDGE) {
    top = Math.max(EDGE, r.top - box.height - 6);   // flip above
  }
  let left = Math.min(r.left, innerWidth - box.width - EDGE);
  p.style.top = `${Math.round(top)}px`;
  p.style.left = `${Math.round(Math.max(EDGE, left))}px`;
  p.style.minWidth = `${Math.round(r.width)}px`;
}

function open(btn, sel) {
  const p = popup();
  p.innerHTML = [...sel.options].map((o, i) =>
    `<div class="sel-opt${o.selected ? " on" : ""}" role="option"
       aria-selected="${o.selected}" data-i="${i}">${esc(o.text)}</div>`).join("");
  p.hidden = false;
  owner = btn;
  btn.setAttribute("aria-expanded", "true");
  place(btn);
  p.querySelector(".sel-opt.on")?.scrollIntoView({ block: "nearest" });

  p.onclick = (ev) => {
    const row = ev.target.closest(".sel-opt");
    if (!row) return;
    pick(sel, Number(row.dataset.i));
    close();
    btn.focus();
  };
}

function pick(sel, index) {
  if (index < 0 || index >= sel.options.length) return;
  if (sel.selectedIndex === index) return;
  sel.selectedIndex = index;
  // The views listen for `change` on the <select>, exactly as before.
  sel.dispatchEvent(new Event("change", { bubbles: true }));
  sel.dispatchEvent(new Event("input", { bubbles: true }));
}

function label(btn, sel) {
  const text = sel.options[sel.selectedIndex]?.text ?? "";
  btn.querySelector(".sel-txt").textContent = text;
}

function upgrade(sel) {
  if (sel.dataset.orbitSelect === "1" || sel.multiple || sel.size > 1) return;
  sel.dataset.orbitSelect = "1";

  const wrap = document.createElement("span");
  wrap.className = "sel-wrap";
  sel.parentNode.insertBefore(wrap, sel);
  wrap.appendChild(sel);

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "sel-btn";
  btn.setAttribute("aria-haspopup", "listbox");
  btn.setAttribute("aria-expanded", "false");
  btn.innerHTML = `<span class="sel-txt"></span>${icon("chevronDown", { size: 15 })}`;
  wrap.appendChild(btn);
  label(btn, sel);

  // The native control stays for state and events, and stays out of the way:
  // no tab stop, no pointer, no paint. Not `display: none` — a hidden control
  // is excluded from form APIs some code may still use.
  sel.classList.add("sel-native");
  sel.tabIndex = -1;
  sel.setAttribute("aria-hidden", "true");

  btn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    if (owner === btn) return close();
    close();
    open(btn, sel);
  });
  btn.addEventListener("keydown", (ev) => {
    const step = ev.key === "ArrowDown" ? 1 : ev.key === "ArrowUp" ? -1 : 0;
    if (step) {
      ev.preventDefault();
      // With the list shut, the arrows step the value the way a native select
      // does; with it open they move the highlight.
      if (owner !== btn) return pick(sel, sel.selectedIndex + step);
      const rows = [...popup().querySelectorAll(".sel-opt")];
      const at = rows.findIndex((r) => r.classList.contains("hl"))
        ?? sel.selectedIndex;
      const next = Math.max(0, Math.min(rows.length - 1,
        (at < 0 ? sel.selectedIndex : at) + step));
      rows.forEach((r, i) => r.classList.toggle("hl", i === next));
      rows[next]?.scrollIntoView({ block: "nearest" });
      return;
    }
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      if (owner !== btn) return open(btn, sel);
      const hl = popup().querySelector(".sel-opt.hl");
      if (hl) pick(sel, Number(hl.dataset.i));
      close();
    }
    if (ev.key === "Escape" && owner === btn) close();
  });
  // Anything that changes the value elsewhere (a preset, a reset) must still
  // show on the button.
  sel.addEventListener("change", () => label(btn, sel));
}

/** Upgrade every plain `<select>` under `root`. Safe to call repeatedly. */
export function enhanceSelects(root = document) {
  for (const sel of root.querySelectorAll("select:not([data-orbit-select])")) {
    upgrade(sel);
  }
}

/** Watch for views that render later, so no future `<select>` is missed —
 *  the ban is only as wide as the thing that enforces it. */
export function watchSelects() {
  enhanceSelects();
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; enhanceSelects(); });
  }).observe(document.body, { childList: true, subtree: true });
}

addEventListener("click", () => close());
addEventListener("hashchange", () => close());
// Any scroll closes it — except its OWN list's: wheeling through a long list,
// or scrolling the selected option into view as it opens, is not "the user
// went elsewhere". (The scroll event is captured, so `target` is what scrolled.)
addEventListener("scroll", (ev) => {
  if (pop?.contains(ev.target)) return;
  close();
}, true);
addEventListener("keydown", (ev) => { if (ev.key === "Escape") close(); });
