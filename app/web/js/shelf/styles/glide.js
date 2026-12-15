// Glide — the Shelf's default style. "The cover you're on faces you. The rest fan
// away on both sides over a glass floor, in full colour. The game's own logo is
// its title." Numbers are the design's figures
// GLIDE). Every constant below is the design's, so a change is a design question.
//
// Pure: dims() and layout() touch no DOM. decor/build/info are the only DOM code.
import { esc, cssUrl } from "../../text.js";
import { clamp, coverHTML, coverSrc, logoOrTitle, metaHTML } from "./shared.js";

const blurb = "The cover you're on faces you. The rest fan away on both sides over a glass floor, in full colour. The game's own logo is its title.";

function dims(B) {
  const { w, h, top, bot, couch } = B;
  const infoH = couch ? 150 : 112, scrubH = couch ? 66 : 50, pad = 30;
  let ch = clamp(Math.round((h - top - bot - infoH - scrubH - pad) / 1.14), 170, couch ? 640 : 580);
  let cw = Math.round((ch * 2) / 3);
  if (cw * 2.9 > w) { cw = Math.floor(w / 2.9); ch = Math.round(cw * 1.5); }
  const group = ch * 1.14 + infoH;
  const y0 = top + Math.max(pad, (h - top - bot - scrubH - group) / 2);
  const baseY = Math.round(y0 + ch);
  const X1 = cw * 0.8, XS = cw * 0.22;
  return {
    ...B, cx: w / 2, cw, ch, baseY, X1, XS, infoH,
    Z1: cw * 0.55, P: Math.max(1000, cw * 4.4), eyeY: baseY - ch / 2,
    vis: Math.min(14, Math.ceil((w / 2 - X1) / XS) + 1), stepPx: cw * 0.42,
    keep: baseY + ch * 0.1, infoTop: Math.round(baseY + ch * 0.14 + 12),
  };
}

function layout(d, D) {
  const a = Math.abs(d), s = Math.sign(d), t = Math.min(a, 1), far = Math.max(0, a - 1);
  const x = s * (t * D.X1 + far * D.XS);
  const shade = t * 0.56 + Math.min(0.3, far * 0.05);
  return {
    tx: D.cx + x - D.cw / 2, ty: D.baseY - D.ch,
    z: -t * D.Z1 - far * 4, ry: -s * t * 64,
    o: a > D.vis ? Math.max(0, 1 - (a - D.vis)) : 1,
    zi: 1000 - Math.round(a * 10), shade, lit: 1 - t, refl: (1 - shade) * 0.5,
  };
}

// One cover. The reflection is the same picture flipped under the glass floor.
function build(game, D) {
  const el = document.createElement("div");
  el.className = "shelf-item shelf-card";
  el.style.width = D.cw + "px";
  el.style.height = D.ch + "px";
  const url = coverSrc(game, D);
  el.innerHTML = `<div class="shelf-face">${coverHTML(game, D)}<div class="shelf-shade"></div></div>`
    + `<div class="shelf-lit"></div>`
    + (url ? `<div class="shelf-refl" style="background-image:url('${cssUrl(url)}')"></div>` : "");
  return el;
}

// The floor: a glass strip under the row, a pool of light under the focused cover,
// and the horizon line where the glass meets the stage.
function decor(D, { floor }) {
  floor.classList.add("shelf-floor");
  floor.innerHTML = `<div class="shelf-glass" style="top:${D.baseY}px"></div>
      <div class="shelf-pool" style="left:${D.cx - D.cw * 1.4}px;top:${D.baseY - D.ch * 0.1}px;width:${D.cw * 2.8}px;height:${D.ch * 0.2}px"></div>
      <div class="shelf-horizon" style="left:${D.cx - Math.min(D.w / 2, D.cw * 2.2)}px;top:${D.baseY + 2}px;width:${Math.min(D.w, D.cw * 4.4)}px"></div>`;
}

function info(game, D) {
  const lw = Math.min(460, D.w * 0.46), lh = D.couch ? 100 : 72;
  return `<div class="shelf-info-glide">${logoOrTitle(game, `width:${lw}px;height:${lh}px`)}${metaHTML(game)}</div>`;
}

// The info block is the full stage width (its children centre inside it) and is
// clamped so its bottom edge never leaves the stage, whatever the insets.
function placeInfo(D) {
  return { left: 0, top: Math.min(D.infoTop, D.h - D.bot - D.infoH), width: D.w };
}

export default {
  id: "glide",
  label: "Glide",
  blurb,
  dims,
  layout,
  visible: (D) => D.vis,
  build,
  decor,
  info,
  placeInfo,
};
export { dims, layout, build, decor, info, placeInfo };
