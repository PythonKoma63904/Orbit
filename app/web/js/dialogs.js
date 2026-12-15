// Orbit-styled dialogs: NATIVE alert()/confirm()/
// prompt() ARE BANNED app-wide — they render as raw browser chrome
// ("127.0.0.1 says…") and broke the look twice. These are the one true
// replacement: promise-based, Esc/backdrop cancels, Enter confirms, and
// they reuse the app's .overlay/.modal design tokens.
import { coverFallback } from "./cover-fallback.js";
import { icon } from "./icons.js";
import { esc } from "./text.js";

/**
 * The games a dialog is ABOUT, shown as cover + title, with the explanation
 * under them.
 *
 * A confirm that is only prose makes the user check the names against a wall of
 * covers they were just looking at; the artwork is what the user recognises. Capped,
 * because this is a dialog and not a list view — the rest are counted.
 *
 * @param items [{ title, cover }] — `cover` a media URL, or null for a game
 *              with no artwork (drawn by the one cover-fallback, not a second
 *              placeholder invented here).
 */
const ITEM_CAP = 5;

function itemsHTML(items) {
  if (!items || !items.length) return "";
  const shown = items.slice(0, ITEM_CAP);
  const rest = items.length - shown.length;
  return `<div class="dlg-items">
    ${shown.map((it) => `<div class="dlg-item">
      ${it.cover
        ? `<img class="dlg-item-art" src="${esc(it.cover)}" alt="">`
        : coverFallback(it.title, "", "dlg-item-art")}
      <span class="dlg-item-title">${esc(it.title)}</span>
    </div>`).join("")}
    ${rest > 0 ? `<p class="dlg-item-more">and ${rest} more</p>` : ""}
  </div>`;
}

// Settles the dialog that is on screen (null when there is none) — see open().
let settleOpen = null;

/**
 * Moves the keyboard into a window that has just opened, and returns the way
 * back: call it when the window closes and focus goes where it was. Without it
 * focus drops to <body> and Tab starts again from the top of the page — or,
 * for a window that never took focus (the version window), Tab
 * walks the page UNDER the scrim and Enter acts on it.
 */
export function focusInto(target) {
  const returnTo = document.activeElement;
  target?.focus({ preventScroll: true });
  return () => {
    if (returnTo && returnTo !== document.body && returnTo.isConnected) {
      returnTo.focus({ preventScroll: true });
    }
  };
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), '
  + "select:not([disabled]), textarea:not([disabled]), "
  + '[tabindex]:not([tabindex="-1"])';

/**
 * Tab and Shift+Tab go round `root`'s own controls and never leave it. The
 * app-wide key handler (app.js) calls this with the pop-up on top, so every
 * one of them — these dialogs, the version window, Add a game, the art
 * picker — holds the keyboard the same way.
 */
export function keepTabIn(root, ev) {
  const stops = [...root.querySelectorAll(FOCUSABLE)]
    .filter((el) => el.getClientRects().length);   // drawn, not display:none
  if (!stops.length) return;
  const i = stops.indexOf(document.activeElement);
  const step = ev.shiftKey ? -1 : 1;
  ev.preventDefault();
  stops[i < 0 ? (step > 0 ? 0 : stops.length - 1)
    : (i + step + stops.length) % stops.length].focus();
}

// The dialog HOST. While couch mode is up, every question
// in this file is asked inside couch — `couch/ask.js` draws it as a layer on
// the couch stack — and never as the desktop overlay, which sits under couch
// (`--z-modal` 150 < `.fs2` 500). The host is a function taking the request
// and returning the same promise a desktop dialog would: a value, or null.
// `null` removes the host (couch's teardown). One host at a time.
let dialogHost = null;
export function setDialogHost(host) {
  dialogHost = typeof host === "function" ? host : null;
}

function open({ title, bodyHTML, buttons, focusSel, previewSrc,
                previewTall = false, items = [], modalClass = "" }) {
  if (dialogHost) {
    return dialogHost({ kind: "panel", title, bodyHTML, buttons, focusSel,
                        previewSrc, previewTall, items, modalClass });
  }
  return new Promise((resolve) => {
    // One dialog at a time: a second one REPLACES the first. But the first
    // one's caller is awaiting it, so it is answered "cancelled" (null — what
    // Esc gives) rather than dropped; dropping it left that caller waiting
    // forever and its cleanup never ran.
    settleOpen?.(null);
    document.getElementById("app-dialog")?.remove();
    const overlay = document.createElement("div");
    overlay.id = "app-dialog";
    overlay.className = "overlay";
    overlay.innerHTML = `
      <div class="modal dlg${previewSrc ? " has-preview" : ""}${
        previewSrc && previewTall ? " tall" : ""}${
        items.length ? " has-items" : ""}${modalClass ? ` ${esc(modalClass)}` : ""}">
        ${title ? `<h2>${esc(title)}</h2>` : ""}
        ${previewSrc ? `<img class="dlg-preview" src="${esc(previewSrc)}" alt="">` : ""}
        ${itemsHTML(items)}
        ${bodyHTML}
        <div class="row dlg-row">
          ${buttons.map((b) => `<button data-v="${esc(String(b.value))}"
            class="${esc(b.kind || "")}">${esc(b.label)}</button>`).join("")}
        </div>
      </div>`;
    let finished = false;
    let giveBack = () => {};
    const done = (v) => {
      if (finished) return;
      finished = true;
      if (settleOpen === done) settleOpen = null;
      overlay.remove();
      giveBack();
      resolve(v);
    };
    settleOpen = done;
    overlay.addEventListener("click", (ev) => {
      if (ev.target === overlay) done(null);
    });
    overlay.querySelectorAll("[data-v]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const v = btn.dataset.v;
        const input = overlay.querySelector(".dlg-input");
        done(v === "__ok" ? (input ? input.value : true)
          : v === "__cancel" ? null : v);
      });
    });
    overlay.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") { ev.stopPropagation(); done(null); }
      if (ev.key === "Enter" && !ev.shiftKey
          && !ev.target.matches("textarea")) {
        // a focused button fires its own click on Enter; and a choice
        // dialog (no __ok button) must resolve an explicit option, never
        // a bare `true`
        if (ev.target.matches("[data-v]")) return;
        ev.preventDefault();
        if (!overlay.querySelector('[data-v="__ok"]')) return;
        const input = overlay.querySelector(".dlg-input");
        done(input ? input.value : true);
      }
    });
    document.body.append(overlay);
    // Where the keyboard was is taken here, AFTER the remove() above: a
    // dialog this one replaced has already given focus back.
    giveBack = focusInto(overlay.querySelector(focusSel || "[data-v]") || overlay);
  });
}

// Every dialog states its button kinds EXPLICITLY. They used to rely on a
// generic "first button in a .row is the primary" CSS rule, which also
// outranked `.dlg-row button.danger` — so `danger: true` never painted
// anything red in ten delete/remove/replace flows.
// appAlert("message") — fire-and-forget is fine.
export function appAlert(message, { title = "orbit" } = {}) {
  return open({
    title,
    bodyHTML: `<p class="dlg-msg">${esc(message)}</p>`,
    buttons: [{ label: "OK", value: "__ok", kind: "primary" }],
  });
}

// await appConfirm("question") -> true/false
// `items` ([{title, cover}]) puts the games being decided about at the TOP of
// the dialog as cover + name, with the explanation under them — as on the
// amnesty confirm. Everything else about the dialog is unchanged,
// so no existing confirm moves.
export async function appConfirm(message, { title = "Are you sure?",
                                            yes = "Yes", no = "Cancel",
                                            danger = false, items = [] } = {}) {
  const v = await open({
    title,
    items,
    bodyHTML: `<p class="dlg-msg">${esc(message)}</p>`,
    buttons: [{ label: yes, value: "__ok", kind: danger ? "danger" : "primary" },
              { label: no, value: "__cancel", kind: "ghost" }],
  });
  return v !== null;
}

// await appPrompt({title, label, value, placeholder, hint}) -> string | null
export function appPrompt({ title = "orbit", label = "", value = "",
                            placeholder = "", hint = "" } = {}) {
  return open({
    title,
    bodyHTML: `
      ${label ? `<p class="dlg-msg">${esc(label)}</p>` : ""}
      <input class="dlg-input" value="${esc(value)}"
        placeholder="${esc(placeholder)}">
      ${hint ? `<p class="hint">${esc(hint)}</p>` : ""}`,
    buttons: [{ label: "OK", value: "__ok", kind: "primary" },
              { label: "Cancel", value: "__cancel", kind: "ghost" }],
    focusSel: ".dlg-input",
  });
}

// await appChoice({title, message, options: [{label, value, kind}], previewSrc,
//                  previewTall, cancel})
//   -> value | null. `previewSrc` shows the thing being decided about in big
//   (e.g. the capture the actions apply to); `previewTall` is for a PORTRAIT
//   picture (the year image), which in the wide landscape frame would shrink
//   to a thumbnail. `cancel` renames the always-present way out — "Cancel"
//   reads as undo, and some of these dialogs are showing a thing that is
//   already done. `items` ([{title, cover}]) puts the game being decided
//   about at the top as cover + name, exactly as appConfirm does.
export function appChoice({ title = "orbit", message = "", options = [],
                            previewSrc = null, previewTall = false,
                            cancel = "Cancel", items = [] } = {}) {
  return open({
    title,
    previewSrc,
    previewTall,
    items,
    bodyHTML: message ? `<p class="dlg-msg">${esc(message)}</p>` : "",
    buttons: [...options,
              { label: cancel, value: "__cancel", kind: "ghost" }],
  });
}

// await appPanel({title, bodyHTML, buttons, modalClass}) -> value | null
//
// A dialog whose body a caller draws itself — the wallpaper picker's map of
// the screens. Everything else is the one dialog: Esc, the backdrop and the
// global Esc handler all resolve it, focus comes back where it was, and any
// element in `bodyHTML` carrying `data-v` is an answer just like a button in
// the row (a screen on the map is a `<button data-v="<screen id>">`). The
// dialog is in the document by the time this returns, so the caller can wire
// hover previews onto `#app-dialog` before awaiting it.
export function appPanel({ title = "orbit", bodyHTML = "", buttons = [],
                           modalClass = "", cancel = "Cancel",
                           focusSel = '[data-v="__cancel"]' } = {}) {
  // Focus starts on Cancel, not on the first answer: a focused answer that
  // lights up (a screen on the map) would look chosen before the user chose it.
  return open({
    title,
    bodyHTML,
    modalClass,
    focusSel,
    buttons: [...buttons, { label: cancel, value: "__cancel", kind: "ghost" }],
  });
}

// await appColor({title, value}) -> "#rrggbb" | null
//
// An orbit-styled colour picker. `<input type="color">` opens the NATIVE
// Windows colour dialog inside WebView2 — the last OS dialog left in the app,
// against the standing rule that every user-facing surface is orbit's own
// (alert/confirm/prompt were removed for the same reason), and a user hit a
// state where the app stopped taking clicks after using it. Three sliders and a hex field, all in-page.
export function appColor({ title = "Pick a colour", value = "#8c6bdf" } = {}) {
  // couch's host draws a swatch grid instead of these sliders (couch/ask.js)
  if (dialogHost) return dialogHost({ kind: "color", title, value });
  const [h0, s0, l0] = hexToHsl(value) || [258, 62, 65];
  const p = open({
    title,
    bodyHTML: `
      <div class="dlg-color">
        <div class="dc-preview" id="dc-preview"></div>
        <label class="dc-row">Hue
          <input type="range" id="dc-h" min="0" max="360" value="${h0}"
                 class="dc-hue"></label>
        <label class="dc-row">Strength
          <input type="range" id="dc-s" min="10" max="100" value="${s0}"></label>
        <label class="dc-row">Brightness
          <input type="range" id="dc-l" min="25" max="85" value="${l0}"></label>
        <label class="dc-row">Hex
          <input class="dlg-input dc-hex" id="dc-hex" value="${esc(value)}"
                 spellcheck="false" maxlength="7"></label>
      </div>`,
    buttons: [{ label: "Use this colour", value: "__ok", kind: "primary" },
              { label: "Cancel", value: "__cancel", kind: "ghost" }],
  });
  const $ = (id) => document.getElementById(id);
  // Track the live value in a closure. `open()` resolves AFTER the dialog is
  // torn out of the DOM, so reading the field at that point gets null and the
  // picker silently applied the colour you started with.
  let current = value;
  const paint = (hex) => {
    current = hex;
    $("dc-preview").style.background = hex;
    $("dc-preview").textContent = hex;
  };
  const fromSliders = () => {
    const hex = hslToHex(+$("dc-h").value, +$("dc-s").value, +$("dc-l").value);
    $("dc-hex").value = hex;
    paint(hex);
  };
  for (const id of ["dc-h", "dc-s", "dc-l"])
    $(id).addEventListener("input", fromSliders);
  $("dc-hex").addEventListener("input", (e) => {
    const v = e.target.value.trim();
    if (!/^#[0-9a-f]{6}$/i.test(v)) return;
    const hsl = hexToHsl(v);
    if (!hsl) return;
    [$("dc-h").value, $("dc-s").value, $("dc-l").value] = hsl;
    paint(v);
  });
  paint(value);
  // `open()` resolves __ok as the value of the .dlg-input it finds — which
  // here is the hex field — so it never hands back the literal "__ok".
  // Anything that isn't a cancel (null, from Cancel / Esc / the backdrop)
  // means "use it".
  return p.then((r) => (r === null ? null : current));
}

function hexToHsl(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || "").trim());
  if (!m) return null;
  const n = parseInt(m[1], 16);
  const r = ((n >> 16) & 255) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  const l = (mx + mn) / 2;
  let h = 0, s = 0;
  if (d) {
    s = d / (1 - Math.abs(2 * l - 1));
    h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
    h *= 60;
    if (h < 0) h += 360;
  }
  return [Math.round(h), Math.round(s * 100), Math.round(l * 100)];
}

function hslToHex(h, s, l) {
  s /= 100; l /= 100;
  const c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs((h / 60) % 2 - 1));
  const m = l - c / 2;
  const [r, g, b] = h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x]
    : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  const hx = (v) => Math.round((v + m) * 255).toString(16).padStart(2, "0");
  return `#${hx(r)}${hx(g)}${hx(b)}`;
}
