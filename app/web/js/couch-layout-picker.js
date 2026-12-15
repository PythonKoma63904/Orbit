// Settings → Couch mode → "Choose and preview…": the three
// layouts, each shown LIVE in the real couch (/couch-preview.html, one iframe
// at a time, the user's library and art), and "Use this layout" to keep one. The
// preview is scaled to the dialog's room with explicit pixels — no ratio.
// A layout that has not shipped draws Guide (couch/shells/index.js READY); the
// setting still keeps what the user chose, and the dialog says so.
import { appPanel } from "./dialogs.js";
import { setPref, pref } from "./couch-prefs.js";
import { patchSettings } from "./api.js";
import { isAsleep, onSleepChange } from "./idle.js";
import { LAYOUTS } from "./couch-menu-derive.js";
import { READY } from "./couch/shells/index.js";

// The couch's design size (the TV's 1280×800 the chooser was approved at).
const PREVIEW_W = 1280, PREVIEW_H = 800;
// Room the dialog leaves beside and below the preview: the card column with
// its gap, the overlay and modal padding, and the title, note and buttons.
const SIDE = 364, BELOW = 264;

let live = null;   // the open chooser: { dialog, stage, frame, wanted, applied, timer }

const prefApi = { patchSettings };

/** The scale that fits the couch's design size in the room the dialog gives it. */
export function previewScale(winW, winH) {
  const k = Math.min((winW - SIDE) / PREVIEW_W, (winH - BELOW) / PREVIEW_H);
  return Math.max(0.2, Math.min(1, k));
}

// The dialog's width is set in pixels too: a shrink-to-fit modal is capped at
// half the window (fixed positioning), and the preview would spill.
// The card column is 240px, its gap 20px, the modal's own padding 22px a side.
const CARDS_W = 240, GAP = 20, PAD = 22;
function fitStage() {
  if (!live) return;
  const k = previewScale(window.innerWidth, window.innerHeight);
  const sw = Math.round(PREVIEW_W * k), sh = Math.round(PREVIEW_H * k);
  live.stage.style.width = `${sw}px`;
  live.stage.style.height = `${sh}px`;
  live.dialog.style.width = `${CARDS_W + GAP + sw + 2 * PAD}px`;
  if (live.frame) live.frame.style.transform = `scale(${k})`;
}

function mountFrame() {
  if (!live || live.frame || isAsleep()) return;
  const frame = document.createElement("iframe");
  frame.className = "lp-frame";
  frame.setAttribute("aria-label", "Live preview of the couch");
  frame.src = `/couch-preview.html?shell=${encodeURIComponent(live.wanted)}`;
  frame.style.width = `${PREVIEW_W}px`;
  frame.style.height = `${PREVIEW_H}px`;
  live.stage.append(frame);
  live.frame = frame;
  live.applied = live.wanted;
  fitStage();
}

// The frame boots on its own (its module loads its library); until it has, a
// pick is remembered in `wanted` and applied the moment the couch is there.
function applyWanted() {
  if (!live?.frame) return;
  const w = live.frame.contentWindow;
  if (w?.couchPreview) {
    if (live.applied !== live.wanted) {
      w.couchPreview.setShell(live.wanted);
      live.applied = live.wanted;
    }
    return;
  }
  clearTimeout(live.timer);
  live.timer = setTimeout(applyWanted, 60);
}

// A sleeping screen (idle.js) costs nothing: the frame is taken down while
// the app is asleep and put back when it wakes. Subscribed ONCE, at module
// level — a subscription per dialog would pile up.
onSleepChange(() => {
  if (!live) return;
  if (isAsleep() && live.frame) { live.frame.remove(); live.frame = null; }
  else if (!isAsleep()) mountFrame();
});

/**
 * Open the chooser. Resolves to the layout the user kept (`"rail"|"bands"|"guide"`)
 * or null. `onUse(id)` runs after the setting is saved.
 */
export function openLayoutPicker({ onUse } = {}) {
  const saved = LAYOUTS.some((l) => l.id === pref("layout")) ? pref("layout") : "rail";
  const cards = LAYOUTS.map((l) => `<button type="button" class="lp-card${
      l.id === saved ? " on" : ""}" data-pick="${l.id}" aria-pressed="${l.id === saved}">
      <b>${l.label}</b><span>${l.tagline}</span></button>`).join("");
  const note = LAYOUTS.filter((l) => !READY.has(l.id)).map((l) => l.label);
  const p = appPanel({
    title: "Couch layout",
    modalClass: "lp-modal",
    bodyHTML: `<div class="lp">
      <div class="lp-cards" role="group" aria-label="Couch layouts">${cards}</div>
      <div class="lp-stage" id="lp-stage"></div>
      <p class="hint lp-note">${note.length
        ? `${note.join(" and ")} ${note.length > 1 ? "are" : "is"} not finished yet: they draw Guide until they ship. Your choice is kept.`
        : "Live preview of your own library. Pick one, then Use this layout."}</p>
    </div>`,
    buttons: [{ label: "Use this layout", value: "__use", kind: "primary" }],
  });
  const dlg = document.getElementById("app-dialog");
  live = { dialog: dlg.querySelector(".modal"), stage: dlg.querySelector("#lp-stage"),
           frame: null, wanted: saved, applied: null, timer: 0 };
  for (const b of dlg.querySelectorAll("[data-pick]")) {
    b.addEventListener("click", () => {
      live.wanted = b.dataset.pick;
      for (const x of dlg.querySelectorAll("[data-pick]")) {
        x.classList.toggle("on", x === b);
        x.setAttribute("aria-pressed", String(x === b));
      }
      if (live.frame) applyWanted();
      else mountFrame();
    });
  }
  window.addEventListener("resize", fitStage);
  mountFrame();
  if (!live.frame) live.stage.textContent = "The preview is paused while the screen is asleep.";
  if (live.frame) applyWanted();
  return p.then(async (v) => {
    const kept = live?.wanted;
    clearTimeout(live?.timer);
    live?.frame?.remove();
    window.removeEventListener("resize", fitStage);
    live = null;
    if (v !== "__use") return null;
    await setPref("layout", kept, prefApi);
    onUse?.(kept);
    return kept;
  });
}
