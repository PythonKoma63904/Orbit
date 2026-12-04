// The ONE trailer player — the Home hero, couch mode, the game page and the
// wishlist page all mount their trailer through playTrailer().
//
// Why it exists: YouTube answers an embed in orbit's window — a WebView with
// no Google login — with "Sign in to confirm you're not a bot" (seen in a
// real screenshot), and four surfaces each had their own <iframe> to
// show that wall in. Steam serves its trailers as HLS from its own CDN, which
// WebView2 plays natively with no login and no wall, so:
//   1. Steam's own trailer (`/api/<owner>/trailer`) when the game has one;
//   2. the IGDB YouTube id when it hasn't;
//   3. nothing — the still art stays.
// Whichever plays, it stays INVISIBLE until it is really playing, and a player
// that never starts (offline, a 429, YouTube's bot wall) is removed. A surface
// that was asked to play (the game page's Play button) gets `onFail` so it can
// offer "Watch on YouTube" instead of a dead frame.

import { openExternal } from "./api.js";

const HLS_OK = (() => {
  try { return document.createElement("video").canPlayType("application/vnd.apple.mpegurl") !== ""; }
  catch { return false; }
})();
const STEAM_GRACE_MS = 8000;     // a CDN stream that hasn't started by now isn't going to
const YOUTUBE_GRACE_MS = 6000;

// Only real trailers are remembered; an empty answer is asked again next time
// (the server caches Steam's answers itself, so that costs a local request).
const found = new Map();
async function steamTrailer(owner) {
  if (!HLS_OK || !owner) return null;
  if (found.has(owner)) return found.get(owner);
  try {
    const res = await fetch(`/api/${owner}/trailer`);
    const t = res.ok ? await res.json() : null;
    if (t?.hls) { found.set(owner, t); return t; }
  } catch { /* offline: no trailer this time */ }
  return null;
}

/** The thumbnail of a game's Steam trailer, or null — for a poster frame. */
export async function trailerThumb(owner) {
  return (await steamTrailer(owner))?.thumb ?? null;
}

function youtubeSrc(id, { controls, muted, loop }) {
  const v = encodeURIComponent(id);
  const p = new URLSearchParams({ autoplay: "1", rel: "0", modestbranding: "1",
    playsinline: "1", enablejsapi: "1" });
  if (muted) p.set("mute", "1");
  if (loop) { p.set("loop", "1"); p.set("playlist", id); }
  if (!controls) { p.set("controls", "0"); p.set("iv_load_policy", "3"); p.set("disablekb", "1"); }
  return `https://www.youtube-nocookie.com/embed/${v}?${p}`;
}

// Resolve true once `el` is really playing, false if it never does in `ms`.
function whenPlaying(el, ms) {
  return new Promise((resolve) => {
    let done = false, onMsg = null;
    const finish = (ok) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      if (onMsg) removeEventListener("message", onMsg);
      resolve(ok);
    };
    const timer = setTimeout(() => finish(false), ms);
    if (el.tagName === "VIDEO") {
      el.addEventListener("playing", () => finish(true), { once: true });
      el.addEventListener("error", () => finish(false), { once: true });
      return;
    }
    // YouTube's iframe API over postMessage: ask it to talk, then wait for
    // playerState 1 (PLAYING). The bot wall never reports it.
    onMsg = (e) => {
      if (e.source !== el.contentWindow) return;
      let d; try { d = JSON.parse(e.data); } catch { return; }
      const info = d?.info;
      const state = (info && typeof info === "object") ? info.playerState
        : (d?.event === "onStateChange" ? info : undefined);
      if (state === 1) finish(true);
    };
    addEventListener("message", onMsg);
    el.addEventListener("load", () => {
      try { el.contentWindow.postMessage('{"event":"listening"}', "*"); } catch { /* gone */ }
    });
  });
}

function makeVideo(src, { controls, muted, loop }) {
  const v = document.createElement("video");
  v.muted = muted;
  v.loop = loop;
  v.controls = controls;
  v.autoplay = true;
  v.playsInline = true;
  v.preload = "auto";
  v.src = src;
  return v;
}

/**
 * Mount a trailer into `box` (before `before`, if given).
 * @param {object} o
 *   owner     "games/12" | "wishlist/3" — whose Steam trailer to ask for
 *   youtube   the IGDB YouTube id to fall back to, or null
 *   className the class the surface's CSS styles (".on" reveals it)
 *   muted, loop, controls  booleans (defaults: muted, looping, no controls)
 *   stillWanted () => bool — false once the box shows something else
 *   onFail    called when nothing could play
 * @returns Promise<HTMLElement|null> the playing element
 */
export async function playTrailer(box, o) {
  const opts = { muted: true, loop: true, controls: false, ...o };
  const wanted = () => box.isConnected && (!opts.stillWanted || opts.stillWanted());
  const steam = await steamTrailer(opts.owner);
  const tries = [];
  if (steam) tries.push(() => makeVideo(steam.hls, opts));
  if (opts.youtube) tries.push(() => {
    const f = document.createElement("iframe");
    f.allow = "autoplay; encrypted-media; fullscreen";
    f.setAttribute("allowfullscreen", "");
    f.src = youtubeSrc(opts.youtube, opts);
    return f;
  });
  for (const make of tries) {
    if (!wanted()) return null;
    const el = make();
    el.className = opts.className || "";
    el.style.opacity = "0";                // hidden until it really plays
    box.insertBefore(el, opts.before && opts.before.parentNode === box ? opts.before : null);
    const playing = whenPlaying(el, el.tagName === "VIDEO" ? STEAM_GRACE_MS : YOUTUBE_GRACE_MS);
    // `autoplay` alone does not start an HLS <video> in WebView2 (measured:
    // metadata loads, then it sits at 0:00) — start it. With sound it needs
    // the click that asked for it; if that has lapsed, play muted rather than
    // not at all (the controls are right there to unmute).
    if (el.tagName === "VIDEO") {
      el.play().catch(() => { el.muted = true; el.play().catch(() => {}); });
    }
    const ok = await playing;
    if (ok && el.isConnected && wanted()) {
      el.style.opacity = "";
      el.classList.add("on");
      return el;
    }
    el.remove();
  }
  if (wanted()) opts.onFail?.();
  return null;
}

/** Mute or unmute whichever kind of player `el` is. */
export function setTrailerMuted(el, muted) {
  if (!el) return;
  if (el.tagName === "VIDEO") {
    el.muted = muted;
    if (!muted) el.volume = 0.6;
    return;
  }
  const post = (func, args = []) =>
    el.contentWindow?.postMessage(JSON.stringify({ event: "command", func, args }), "*");
  post(muted ? "mute" : "unMute");
  if (!muted) post("setVolume", [60]);
}

/** A "Watch on YouTube" button for a surface whose Play found nothing playable. */
export function watchOnYouTube(id) {
  const b = document.createElement("button");
  b.className = "ghost";
  b.textContent = "Watch the trailer on YouTube";
  b.addEventListener("click", () => openExternal(`https://www.youtube.com/watch?v=${id}`)
    .catch(() => {}));
  return b;
}
