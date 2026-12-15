// Spines — "Games stand on a shelf spine-out, with the logo down the side. The one you
// pick slides out and turns to show its cover." Numbers are the design's
// figures, kept as they were.
//
// Pure: dims(), layout() touch no DOM. build/decor/info are the DOM code.
import { esc, cssUrl } from "../../text.js";
import { effectiveSecs } from "../../game-signals.js";
import { focusStyleFor, mediaUrl } from "../../game-art.js";
import { clamp, coverHTML, coverSrc, metaHTML } from "./shared.js";

const blurb = "Games stand on a shelf spine-out, with the logo down the side. The one you pick slides out and turns to show its cover.";

// The box is ch tall and cw deep-ish; the spine is the thin face toward the viewer.
// The height shrinks in 10 px steps until the label and the scrubber fit the stage,
// and stops at the 170 px floor (the test pins both).
function dims(B) {
  const { w, h, top, bot, couch } = B;
  const scrubH = 46, labelH = couch ? 104 : 84, lipH = 16;
  let ch = clamp(Math.round((h - top - bot) * 0.6), 170, couch ? 600 : 560);
  for (;;) {
    const cw = Math.round((ch * 2) / 3), spineW = clamp(Math.round(cw * 0.19), 36, 64);
    const pull = Math.round(cw * 0.5), lift = Math.round(ch * 0.05), P = 1700;
    const k = P / (P - pull), eyeOff = ch * 1.1;
    let baseY = top + 22 + eyeOff - (eyeOff - lift - ch) * k;
    const pulledBottom = () => baseY - eyeOff + (eyeOff - lift) * k;
    const labelTop = () => Math.max(baseY + lipH + 10, pulledBottom() + 10);
    const spare = h - bot - (labelTop() + labelH + scrubH + 6);
    if (spare >= 0 || ch <= 170) {
      baseY += Math.max(0, spare) * 0.4;
      return {
        ...B, cx: w / 2, cw, ch, spineW, pull, lift, P,
        eyeY: baseY - eyeOff, baseY: Math.round(baseY), lipH, gap: 14, sp: 3,
        infoTop: Math.round(labelTop()), labelH, scrubH, infoH: labelH,
        vis: Math.ceil(w / 2 / (spineW + 3)) + 2, stepPx: spineW + 3, keep: baseY + lipH,
      };
    }
    ch -= 10;
  }
}

// Only the focused box (d = 0) is pulled toward the viewer; the rest sit on the shelf.
// t is 0 on the focus and 1 from one step out; far counts the covers beyond that.
function layout(d, D) {
  const a = Math.abs(d), s = Math.sign(d), t = Math.min(a, 1), far = Math.max(0, a - 1);
  const x = s * (t * (D.cw / 2 + D.gap + D.spineW / 2) + far * (D.spineW + D.sp));
  return {
    tx: D.cx + x - D.spineW / 2,
    ty: D.baseY - D.ch - D.lift * (1 - t),
    z: (1 - t) * (D.pull - D.spineW / 2) + t * (-D.cw / 2),
    ry: -90 * (1 - t), o: 1,
    zi: 1000 - Math.round(a * 10),
    shade: t * (0.1 + Math.min(0.4, far * 0.025)), lit: 1 - t,
  };
}

// One box: the spine (front), the cover (turned out to the right), the back and top.
function build(game, D) {
  const el = document.createElement("div");
  el.className = "shelf-item shelf-box";
  el.style.width = D.spineW + "px";
  el.style.height = D.ch + "px";
  const hours = effectiveSecs(game) / 3600;
  const hTxt = Math.round(hours) >= 1 ? `${Math.round(hours)} h` : "new";
  const art = coverSrc(game, D);
  const pos = focusStyleFor(game, "cover", D.art || {}, "background-position");
  const spineBg = art ? `background-image:url('${cssUrl(art)}');background-size:auto 100%;${pos};` : "";
  const logoSrc = game.logo ? mediaUrl(game.logo) : "";
  const logo = logoSrc
    ? `<img class="shelf-sp-logo" src="${esc(logoSrc)}" alt="" draggable="false" style="width:${D.ch * 0.7}px;height:${D.spineW * 0.74}px;transform:translate(-50%,-50%) rotate(-90deg)">`
    : `<div class="shelf-sp-title">${esc(game.title)}</div>`;
  el.innerHTML = `<div class="shelf-f shelf-spine" style="width:${D.spineW}px;height:${D.ch}px;${spineBg}transform:translateZ(${D.cw / 2}px)">${logo}`
    + `${game.installed ? '<i class="shelf-sp-inst"></i>' : ""}<span class="shelf-sp-h">${hTxt}</span><div class="shelf-shade"></div></div>`
    + `<div class="shelf-f shelf-cover-face" style="left:${(D.spineW - D.cw) / 2}px;width:${D.cw}px;height:${D.ch}px;transform:rotateY(90deg) translateZ(${D.spineW / 2}px)">${coverHTML(game, D)}<div class="shelf-lit"></div></div>`
    + `<div class="shelf-f shelf-back" style="left:${(D.spineW - D.cw) / 2}px;width:${D.cw}px;height:${D.ch}px;transform:rotateY(-90deg) translateZ(${D.spineW / 2}px)"></div>`
    + `<div class="shelf-f shelf-topf" style="top:${(D.ch - D.cw) / 2}px;width:${D.spineW}px;height:${D.cw}px;transform:rotateX(90deg) translateZ(${D.ch / 2}px)"></div>`;
  return el;
}

// The shelf: a plank top, its lip and the glow under the row, all on the track.
// Nothing sits on the floor, so it is emptied.
function decor(D, { track, floor }) {
  floor.innerHTML = "";
  const W2 = D.w * 1.6, dep = D.cw + 30, L = D.cx - W2 / 2;
  track.insertAdjacentHTML("afterbegin", `
      <div class="shelf-plank-top" style="z-index:1;left:${L}px;top:${D.baseY - dep / 2}px;width:${W2}px;height:${dep}px;transform:translate3d(0,0,${-dep / 2 + 6}px) rotateX(90deg)"></div>
      <div class="shelf-plank-lip" style="z-index:2;left:${L}px;top:${D.baseY}px;width:${W2}px;height:${D.lipH}px;transform:translate3d(0,0,6px)"></div>
      <div class="shelf-plank-glow" style="z-index:3;left:${D.cx - D.cw}px;top:${D.baseY - 26}px;width:${D.cw * 2}px;height:52px"></div>`);
}

function info(game) {
  return `<div class="shelf-info-spines"><div class="shelf-ttl">${esc(game.title)}</div>${metaHTML(game)}</div>`;
}

function placeInfo(D) {
  const w = Math.min(560, D.w - 40);
  return { left: D.cx - w / 2, top: Math.min(D.infoTop, D.h - D.bot - D.infoH), width: w };
}

export default {
  id: "spines",
  label: "Spines",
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
