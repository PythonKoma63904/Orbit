// Global toast stack (bottom-right, app-wide) — "pop ups should come up
// anywhere in the app" (built for price-drop alerts; reusable for any
// notification). Vanilla, no deps; reduce-motion safe (the data-attribute
// switch in motion.css freezes the slide-in animation).
import { icon } from "./icons.js";
import { esc } from "./text.js";

function box() {
  let el = document.getElementById("toasts");
  if (!el) {
    el = document.createElement("div");
    el.id = "toasts";
    document.body.append(el);
  }
  return el;
}

// ONE AT A TIME (round 9). Several notices can land in the same tick —
// a freebie, a price drop, a release — and they used to pile up the moment
// they arrived, which read as the app shouting. They queue now: the next one
// appears when the current one is dismissed or times out.
const queue = [];
let showing = false;

// showToast({title, body, img, icon, onClick, onShown, ttl}) → the toast element,
// or null if it was queued behind another one.
// Click anywhere (except the close button) runs onClick and closes.
// `onShown` runs once the toast is really ON SCREEN — immediately, or when a
// queued one gets its turn. The notice tick acks a notice from there, never at
// the moment it was merely handed over (S16: a toast that was only queued, or a
// tray balloon that never went up, was marked seen and lost to the bell).
export function showToast(opts = {}) {
  if (showing) { queue.push(opts); return null; }
  showing = true;
  return build(opts);
}

function next() {
  showing = false;
  const n = queue.shift();
  if (n) { showing = true; build(n); }
}

function build({ title, body = "", img = null, icon: iconName = null,
                 onClick = null, onShown = null, ttl = 10000 } = {}) {
  const el = document.createElement("div");
  el.className = "app-toast";
  el.setAttribute("role", "status");
  el.innerHTML = `
    ${img ? `<img src="${esc(img)}" alt="">` : ""}
    ${!img && iconName ? `<span class="app-toast-ic">${icon(iconName,
      { size: 18 })}</span>` : ""}
    <div class="app-toast-txt">
      <div class="app-toast-title">${esc(title)}</div>
      ${body ? `<div class="app-toast-body">${esc(body)}</div>` : ""}
    </div>
    <button class="app-toast-x" aria-label="Dismiss">${icon("x", { size: 14 })}</button>`;
  let closed = false;
  const close = () => {
    if (closed) return;                 // ✕ then the ttl must not double-fire
    closed = true;
    el.classList.add("out");
    setTimeout(() => { el.remove(); next(); }, 250);
  };
  el.querySelector(".app-toast-x").addEventListener("click", (ev) => {
    ev.stopPropagation();
    close();
  });
  if (onClick) {
    el.classList.add("clicky");
    el.addEventListener("click", () => { onClick(); close(); });
  }
  box().append(el);
  setTimeout(close, ttl);
  // a faulty callback must not take the toast (or the queue behind it) with it
  try { onShown?.(el); } catch { /* the toast is up; that is what matters */ }
  return el;
}
