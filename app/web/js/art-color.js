// Pull one vibrant accent colour from a game's artwork.
// Vanilla canvas; /media images are same-origin so the canvas is NOT tainted.
import { atWidth } from "./game-art.js";

const _cache = new Map();

// The sample is drawn into a 32x32 canvas (below), so the picture only ever
// needs to be big enough to survive that. Callers hand us whatever `src` their
// surface uses — the Home hero passes a 1600px banner, the Backlog passed a
// full-size cover — and every one of those was a multi-megabyte download and
// decode to read 1024 pixels. 96px is already three times what the canvas
// keeps.
const SAMPLE_W = 96;

export function extractAccent(url) {
  if (!url) return Promise.resolve(null);
  url = atWidth(url, SAMPLE_W);
  if (_cache.has(url)) return Promise.resolve(_cache.get(url));
  return new Promise((resolve) => {
    const img = new Image();
    img.decoding = "async";
    img.onload = () => {
      let out = null;
      try {
        const c = document.createElement("canvas");
        c.width = 32; c.height = 32;
        const ctx = c.getContext("2d", { willReadFrequently: true });
        ctx.drawImage(img, 0, 0, 32, 32);
        out = pickVibrant(ctx.getImageData(0, 0, 32, 32).data);
      } catch { out = null; }
      _cache.set(url, out); resolve(out);
    };
    img.onerror = () => { _cache.set(url, null); resolve(null); };
    img.src = url;
  });
}

// Pure: given RGBA bytes, return {r,g,b} (bright/saturated) or null.
export function pickVibrant(data) {
  const buckets = new Map();
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] < 128) continue;
    const [h, s, l] = rgbToHsl(data[i], data[i + 1], data[i + 2]);
    if (l < 0.12 || l > 0.92 || s < 0.22) continue; // skip black/white/grey
    const key = `${Math.round(h * 24)}|${Math.round(s * 3)}|${Math.round(l * 3)}`;
    const e = buckets.get(key) || { r: 0, g: 0, b: 0, n: 0, score: 0 };
    e.r += data[i]; e.g += data[i + 1]; e.b += data[i + 2]; e.n++;
    e.score += s * (1 - Math.abs(l - 0.5));
    buckets.set(key, e);
  }
  let best = null;
  for (const e of buckets.values()) {
    const w = e.score * Math.sqrt(e.n);
    if (!best || w > best.w) best = { e, w };
  }
  if (!best) return null;
  const e = best.e;
  return nudge(Math.round(e.r / e.n), Math.round(e.g / e.n), Math.round(e.b / e.n));
}

function nudge(r, g, b) {            // make it readable on dark UI
  let [h, s, l] = rgbToHsl(r, g, b);
  s = Math.min(1, Math.max(s, 0.5));
  l = Math.min(0.66, Math.max(l, 0.5));
  return hslToRgb(h, s, l);
}

function rgbToHsl(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  let h = 0; const l = (mx + mn) / 2;
  const s = d === 0 ? 0 : d / (1 - Math.abs(2 * l - 1));
  if (d !== 0) {
    if (mx === r) h = ((g - b) / d) % 6;
    else if (mx === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h /= 6; if (h < 0) h += 1;
  }
  return [h, s, l];
}

function hslToRgb(h, s, l) {
  const c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs((h * 6) % 2 - 1));
  const m = l - c / 2; let r = 0, g = 0, b = 0;
  const seg = Math.floor(h * 6);
  if (seg === 0) [r, g, b] = [c, x, 0];
  else if (seg === 1) [r, g, b] = [x, c, 0];
  else if (seg === 2) [r, g, b] = [0, c, x];
  else if (seg === 3) [r, g, b] = [0, x, c];
  else if (seg === 4) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  return { r: Math.round((r + m) * 255), g: Math.round((g + m) * 255),
           b: Math.round((b + m) * 255) };
}
