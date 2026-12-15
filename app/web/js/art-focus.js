// "Choose the focus" — the art chooser's second step.
//
// Every place that crops a picture (couch mode's 16:9 screen, the game page,
// Home's banner, a cover cut to a square) used to keep its middle. The user drags a
// dot onto what should stay in view, once, and every crop of THAT picture
// follows it (`game-art.js` `focusOf` — the one helper every surface reads).
//
// Drawn into a panel the caller owns (the game page's art chooser): the whole
// picture with the dot and the 16:9 frame couch mode will keep, five presets,
// and the picture as four real crops, live. Pointer, touch and arrow keys all
// move the dot; nothing is saved until "Save".
import { icon } from "./icons.js";
import { esc } from "./text.js";
import { setArtFocus } from "./api.js";
import { mediaUrl, WIDTHS, focusPoint, pointAt, nudge, cropBox, FOCUS_PRESETS } from "./game-art.js";

// The crops the user will actually meet, as fixed pixel frames (no
// aspect-ratio). Couch is the screen's 16:9; the game page's banner fills a
// window, about 16:10; a cover is 2:3; the list rows and the sidebar are square.
const FRAMES = [
  { label: "Couch mode", w: 160, h: 90 },
  { label: "Game page", w: 144, h: 90 },
  { label: "Cover", w: 60, h: 90 },
  { label: "Thumbnail", w: 90, h: 90 },
];

/**
 * Draw the step into `panel`. Resolves nothing itself; calls `onSaved(game)`
 * with the fresh game row after a save, and `onBack()` for Back.
 */
export function mountFocusStep(panel, { game, path, onSaved, onBack }) {
  const saved = focusPoint(game, path);
  let point = saved || [50, 50];
  const src = mediaUrl(path, WIDTHS.hero);
  panel.innerHTML = `
    <p class="hint af-lead">Drag the dot onto what should stay in view — every
      place that crops this picture keeps it in the frame.</p>
    <div class="af-stage">
      <span class="af-clip">
        <img class="af-pic" src="${esc(src)}" alt="" draggable="false">
        <span class="af-crop" aria-hidden="true"></span></span>
      <button class="af-dot" role="slider" aria-label="Focus point"></button>
    </div>
    <div class="af-presets">${FOCUS_PRESETS.map(([name], i) =>
      `<button class="af-preset" data-i="${i}">${esc(name)}</button>`).join("")}</div>
    <div class="af-previews">${FRAMES.map((f) => `
      <figure class="af-prev">
        <span class="af-frame" style="width:${f.w}px;height:${f.h}px">
          <img src="${esc(src)}" alt="" draggable="false"></span>
        <figcaption>${esc(f.label)}</figcaption>
      </figure>`).join("")}</div>
    <p class="hint af-err" hidden></p>
    <div class="row af-row">
      <button class="af-save">${icon("check", { size: 15 })} Save</button>
      <button class="ghost af-back">Back</button>
      <button class="ghost af-auto"${saved ? "" : " hidden"}
        data-tip="Every place crops this picture its own way again">Back to automatic</button>
    </div>`;
  const pic = panel.querySelector(".af-pic");
  const dot = panel.querySelector(".af-dot");
  const crop = panel.querySelector(".af-crop");
  const previews = [...panel.querySelectorAll(".af-frame img")];
  const err = panel.querySelector(".af-err");

  const paint = () => {
    const [x, y] = point;
    dot.style.left = `${x}%`;
    dot.style.top = `${y}%`;
    dot.setAttribute("aria-valuetext", `${Math.round(x)}% across, ${Math.round(y)}% down`);
    for (const img of previews) img.style.objectPosition = `${x}% ${y}%`;
    const b = cropBox(pic.naturalWidth, pic.naturalHeight, 16, 9, point);
    Object.assign(crop.style, { left: `${b.left}%`, top: `${b.top}%`,
                                width: `${b.width}%`, height: `${b.height}%` });
  };
  pic.addEventListener("load", paint);
  paint();

  // pointer (mouse, pen and touch alike): grab anywhere on the picture
  let dragging = false;
  const stage = panel.querySelector(".af-stage");
  const moveTo = (ev) => { point = pointAt(pic.getBoundingClientRect(), ev.clientX, ev.clientY); paint(); };
  stage.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    dragging = true;
    stage.setPointerCapture?.(ev.pointerId);
    moveTo(ev);
    dot.focus({ preventScroll: true });
    ev.preventDefault();
  });
  stage.addEventListener("pointermove", (ev) => { if (dragging) moveTo(ev); });
  const stop = () => { dragging = false; };
  stage.addEventListener("pointerup", stop);
  stage.addEventListener("pointercancel", stop);
  dot.addEventListener("keydown", (ev) => {
    const next = nudge(point, ev.key, ev.shiftKey);
    if (next === point) return;
    ev.preventDefault();
    point = next;
    paint();
  });
  for (const b of panel.querySelectorAll(".af-preset")) {
    b.addEventListener("click", () => {
      point = FOCUS_PRESETS[Number(b.dataset.i)][1](point);
      paint();
    });
  }

  const send = async (value) => {
    err.hidden = true;
    try {
      onSaved(await setArtFocus(game.id, path, value));
    } catch (e) {
      err.textContent = e.message;
      err.hidden = false;
    }
  };
  panel.querySelector(".af-save").addEventListener("click", () => send(point));
  panel.querySelector(".af-auto").addEventListener("click", () => send(null));
  panel.querySelector(".af-back").addEventListener("click", () => onBack());
}
