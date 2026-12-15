// The Shelf engine.
//
// ONE engine mounts ONE style into a stage. It owns everything that is not a
// look: the focus index, the window of covers in the DOM, the pool of cover
// elements, the input listeners, the info block, the scrubber, the details
// strip, the hero crossfade, the idle answer and reduced motion. A style is the
// frozen object (dims, layout, visible, build, decor, info, placeInfo)
// and never sees the DOM beyond the elements it is handed.
//
// Rules this file keeps:
//   · listeners are bound ONCE per mount on the stage and removed at unmount —
//     never on window/document, never per render;
//   · a timer is scheduled only while awake, and sleeping cancels every pending
//     one (js/idle.js) — the one module-level subscription below is the only
//     idle wiring;
//   · transitions animate transform and opacity only (shelf.css);
//   · a cover that leaves the window goes back to the pool and is re-used for
//     the next cover that enters it; no element is created per key press.
//
// The pure helpers at the top are what the Node tests pin; the DOM part below
// them is what tests/test_ui_shelf_engine.py drives in headless Edge.
import { isAsleep, onSleepChange } from "../idle.js";
import { motionReduced } from "../theme.js";   // the ONE reduced-motion answer (Settings → Motion)
// The Shelf's pure maths (focus, window, wheel/flick, re-sort, scrubber) live in
// ONE place, shelf-derive.js, and are tested there. The engine only uses them.
import {
  clampFocus, visibleWindow, wheelSteps, flickSteps, keepFocus, scrubberTicks,
} from "../shelf-derive.js";

export const HERO_SETTLE_MS = 120;   // a hero waits this long for focus to settle
export const PAGE = 8;

// ---------------------------------------------------------------- pure

/**
 * What a focus move does to the DOM: `keep` (already there, same element),
 * `enter` (needs an element — taken from the pool) and `leave` (gives its
 * element back). Only the edge of the window ever enters or leaves.
 */
export function planWindow(prevIdxs, wantIdxs) {
  const prev = new Set(prevIdxs);
  const want = new Set(wantIdxs);
  return {
    keep: wantIdxs.filter((i) => prev.has(i)),
    enter: wantIdxs.filter((i) => !prev.has(i)),
    leave: prevIdxs.filter((i) => !want.has(i)),
  };
}

/**
 * A key → what it asks for. Enter is `act` (the engine decides: couch opens the
 * game, the desktop toggles the strip — a stray Enter never plays a game).
 */
export function intentForKey(key) {
  switch (key) {
    case "ArrowLeft": return { step: -1 };
    case "ArrowRight": return { step: 1 };
    case "PageUp": return { step: -PAGE };
    case "PageDown": return { step: PAGE };
    case "Home": return { to: "first" };
    case "End": return { to: "last" };
    case "Enter": return { act: true };
    case "Escape": return { close: true };
    default: return null;
  }
}

/**
 * Timers that obey idle. `schedule` refuses while asleep (returns 0, schedules
 * nothing); `cancel` drops every pending one — called when the window sleeps.
 * The clock is injected so the Node test can fake it.
 */
export function makeTimers(deps) {
  const ids = new Set();
  return {
    schedule(fn, ms) {
      if (deps.isAsleep()) return 0;
      const id = deps.setTimeout(() => { ids.delete(id); fn(); }, ms);
      ids.add(id);
      return id;
    },
    cancel() {
      for (const id of ids) deps.clearTimeout(id);
      ids.clear();
    },
    get pending() { return ids.size; },
  };
}

// ---------------------------------------------------------------- mount

const live = new Set();   // every mounted engine; idle reaches them through one subscription

onSleepChange((asleep) => {
  if (!asleep) return;
  for (const m of live) m.sleep();
});

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

/**
 * Mount `style` into `host` over `games` (an array of game objects with `id`
 * and `title`). Returns a handle; `unmount()` removes every listener and
 * timer the mount made.
 *
 * opts: { style, games, focus?, couch?, top?, bot?, heroOf?(game)→url,
 *         onOpen?(game), onPlay?(game), onActivate?(game) }
 */
export function mountShelf(host, opts) {
  let style = opts.style;
  let games = opts.games || [];
  const couch = !!opts.couch;
  let focus = clampFocus(opts.focus || 0, games.length);
  let D = null;
  let B = null;
  let stripOpen = false;
  let curHero = null;
  let alive = true;
  let drag = null;
  let wheelAcc = 0;

  // ---- the DOM the engine owns
  const stage = el("div", "shelf-stage");
  stage.tabIndex = 0;
  const heroA = el("img", "shelf-hero");
  const heroB = el("img", "shelf-hero");
  heroA.alt = ""; heroB.alt = "";
  const shade = el("div", "shelf-shade");
  // The covers' container is the perspective element: the styles' planks, floor and
  // ring are its FIRST children, so they share the covers' 3D space (planks under covers).
  const covers = el("div", "shelf-covers");
  stage.classList.toggle("shelf-couch", couch);   // the couch sizes of the look (shelf-*.css)
  let decorEls = [];
  const info = el("div", "shelf-info");
  const scrub = el("div", "shelf-scrub");
  const strip = el("div", "shelf-strip");
  const stripTitle = el("span", "shelf-strip-title");
  const playBtn = el("button", "shelf-strip-play", "Play");
  const pageBtn = el("button", "shelf-strip-page", "Game page");
  const closeBtn = el("button", "shelf-strip-close", "Close");
  strip.append(stripTitle, playBtn, pageBtn, closeBtn);
  stage.append(heroA, heroB, shade, covers, info, scrub, strip);
  host.replaceChildren(stage);

  const timers = makeTimers({
    isAsleep,
    setTimeout: (f, ms) => setTimeout(f, ms),
    clearTimeout: (id) => clearTimeout(id),
  });
  const pool = [];                 // detached cover elements, ready for re-use
  const active = new Map();        // index → cover element in the DOM
  let ro = null;

  // ---- sizing and the style's dims
  function measure() {
    const w = host.clientWidth || 1, h = host.clientHeight || 1;
    B = { w, h, top: opts.top || 0, bot: opts.bot || 0, couch };
    D = style.dims(B);
    covers.style.perspective = D.P + "px";
    covers.style.perspectiveOrigin = `${D.cx}px ${D.eyeY}px`;
    syncMotion();
  }

  // The app's one answer: Settings → Motion (theme.js). Read on every render, so a
  // change takes effect on the next move; the CSS turns every transition off.
  function syncMotion() {
    if (motionReduced()) stage.dataset.reduce = "";
    else delete stage.dataset.reduce;
  }

  // Layouts return ABSOLUTE tx/ty (the design's convention): a cover sits at the
  // origin and place() moves it. Centring is the layout's job, not dress()'s.
  // The element's SIZE is the style's (build sets it: a Glide cover is cw wide, a
  // Spines box is spineW wide); the engine only places it at the origin.
  function dress(e) {
    e.style.left = "0px";
    e.style.top = "0px";
  }

  // The look children a style builds (the element contract, see styles/shared.js):
  // `.shelf-shade`, `.shelf-lit` and, for Glide, `.shelf-refl`. Bound on every
  // build AND every refill, because a refill swaps the children out.
  function bindLook(e) {
    e._shade = e.querySelector(".shelf-shade");
    e._lit = e.querySelector(".shelf-lit");
    e._refl = e.querySelector(".shelf-refl");
    return e;
  }

  // The ONE place the look is painted: the layout's numbers become opacities.
  // The shade grows with distance, the lit ring is on for the focus alone.
  function paintLook(e, L) {
    if (e._shade) e._shade.style.opacity = String(L.shade);
    if (e._lit) e._lit.style.opacity = String(L.lit);
    if (e._refl && L.refl !== undefined) e._refl.style.opacity = String(L.refl);
  }

  function place(e, offset) {
    const L = style.layout(offset, D);
    e.style.transform = `translate3d(${L.tx}px, ${L.ty}px, ${L.z}px) rotateY(${L.ry}deg)`;
    e.style.opacity = String(L.o);
    e.style.zIndex = String(L.zi);
    paintLook(e, L);
    e.classList.toggle("is-lit", !!L.lit);
  }

  function coverFor(game) {
    const fresh = bindLook(style.build(game, D));
    fresh.classList.add("shelf-cover");
    fresh.dataset.gid = String(game.id);
    dress(fresh);
    return fresh;
  }

  // A pooled element takes a new game's content; the outer element is kept.
  function refill(e, game) {
    const fresh = style.build(game, D);
    e.replaceChildren(...fresh.childNodes);
    e.className = fresh.className;
    e.style.width = fresh.style.width;
    e.style.height = fresh.style.height;
    e.classList.add("shelf-cover");
    e.dataset.gid = String(game.id);
    bindLook(e);
    dress(e);
  }

  // The styles take NAMED layers (glide: floor; orbit: ring, floor; spines: track,
  // floor). The engine makes them fresh on every decorate and puts them first in
  // the covers, so no caller needs an adapter.
  function decorate() {
    for (const old of decorEls) old.remove();
    const floor = el("div", "shelf-floor-layer");
    const ring = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const track = el("div", "shelf-track-layer");
    decorEls = [floor, ring, track];
    covers.prepend(floor, ring, track);
    style.decor(D, { floor, ring, track });
  }

  // ---- the DOM follows the focus
  function renderCovers() {
    const want = visibleWindow(focus, games.length, style.visible(D));
    const plan = planWindow([...active.keys()], want);
    for (const i of plan.leave) {
      const e = active.get(i);
      e.remove();
      active.delete(i);
      pool.push(e);
    }
    for (const i of plan.enter) {
      const e = pool.pop();
      if (e) refill(e, games[i]);
      const next = e || coverFor(games[i]);
      active.set(i, next);
      covers.append(next);
    }
    for (const i of want) place(active.get(i), i - focus);
  }

  function renderInfo() {
    const g = games[focus];
    if (!g) { info.replaceChildren(); return; }
    info.innerHTML = style.info(g, D);
    const p = style.placeInfo(D);
    info.style.left = p.left + "px";
    info.style.top = p.top + "px";
    info.style.width = p.width + "px";
  }

  function renderStrip() {
    const g = games[focus];
    stripTitle.textContent = g ? g.title : "";
    strip.classList.toggle("is-open", stripOpen && !!g);
  }

  function renderScrub() {
    scrub.replaceChildren();
    const n = games.length;
    if (n < 2) return;
    // at most one tick per pixel column — 300 games cost at most `w` marks
    for (const t of scrubberTicks(n, scrub.clientWidth || B.w)) {
      const tick = el("div", "shelf-tick");
      tick.style.left = t.col + "px";
      scrub.append(tick);
    }
  }

  function heroFor(g) {
    return g && opts.heroOf ? opts.heroOf(g) || null : null;
  }

  // The hero crossfades behind the stage: the incoming layer decodes first,
  // then takes the `is-on` class. A late decode for an older focus is dropped.
  function showHero() {
    const url = heroFor(games[focus]);
    if (url === curHero) return;
    curHero = url;
    if (!url) {
      heroA.classList.remove("is-on");
      heroB.classList.remove("is-on");
      return;
    }
    timers.schedule(() => loadHero(url), HERO_SETTLE_MS);
  }

  function loadHero(url) {
    if (!alive || curHero !== url) return;
    const incoming = heroA.classList.contains("is-on") ? heroB : heroA;
    const outgoing = incoming === heroA ? heroB : heroA;
    incoming.src = url;
    const swap = () => {
      if (!alive || curHero !== url) return;
      incoming.classList.add("is-on");
      outgoing.classList.remove("is-on");
    };
    if (incoming.decode) incoming.decode().then(swap, () => {});   // a failed decode is not remembered
    else swap();
  }

  function renderAll() {
    syncMotion();
    renderCovers();
    renderInfo();
    renderStrip();
    showHero();
  }

  function setFocus(i) {
    const next = clampFocus(i, games.length);
    if (next === focus && games.length) return;
    focus = next;
    renderAll();
  }

  // ---- input: bound ONCE per mount, on the stage and its children
  function onKey(ev) {
    const it = intentForKey(ev.key);
    if (!it) return;
    ev.preventDefault();
    if (it.step) setFocus(focus + it.step);
    else if (it.to === "first") setFocus(0);
    else if (it.to === "last") setFocus(games.length - 1);
    else if (it.act) {
      const g = games[focus];
      if (!g) return;
      if (couch && opts.onActivate) opts.onActivate(g);
      else { stripOpen = !stripOpen; renderStrip(); }
    } else if (it.close) { stripOpen = false; renderStrip(); }
  }

  function onWheel(ev) {
    const delta = Math.abs(ev.deltaX) > Math.abs(ev.deltaY) ? ev.deltaX : ev.deltaY;
    const r = wheelSteps(wheelAcc, delta);
    wheelAcc = r.rest;
    if (r.steps) setFocus(focus + r.steps);
  }

  function stepPx() { return D ? Math.max(1, D.cw * 0.8) : 80; }

  function onPointerDown(ev) {
    const e = ev.target.closest && ev.target.closest(".shelf-cover");
    if (!e) return;
    drag = { x: ev.clientX, last: ev.clientX, t: ev.timeStamp, gid: e.dataset.gid, moved: 0, carry: 0, v: 0 };
  }

  function onPointerMove(ev) {
    if (!drag) return;
    const dx = ev.clientX - drag.last;
    const dt = Math.max(1, ev.timeStamp - drag.t);
    drag.v = dx / dt;
    drag.last = ev.clientX;
    drag.t = ev.timeStamp;
    drag.moved += Math.abs(dx);
    drag.carry += dx;
    const k = Math.trunc(-drag.carry / stepPx());
    if (k) { drag.carry += k * stepPx(); setFocus(focus + k); }
  }

  function onPointerEnd() {
    if (!drag) return;
    const d = drag;
    drag = null;
    if (d.moved < 6) {
      // a click: a neighbour takes focus, the focused cover opens its strip
      const hit = games.findIndex((g) => String(g.id) === d.gid);
      if (hit < 0) return;
      if (hit !== focus) setFocus(hit);
      else { stripOpen = !stripOpen; renderStrip(); }
      return;
    }
    const k = flickSteps(d.v, stepPx());
    if (k) setFocus(focus + k);
  }

  function onScrub(ev) {
    if (!games.length) return;
    const r = scrub.getBoundingClientRect();
    const f = (ev.clientX - r.left) / Math.max(1, r.width);
    setFocus(Math.round(Math.max(0, Math.min(1, f)) * (games.length - 1)));
  }

  function onStripClick(ev) {
    const g = games[focus];
    if (!g) return;
    if (ev.target === playBtn && opts.onPlay) opts.onPlay(g);
    else if (ev.target === pageBtn && opts.onOpen) opts.onOpen(g);
    else if (ev.target === closeBtn) { stripOpen = false; renderStrip(); }
  }

  stage.addEventListener("keydown", onKey);
  stage.addEventListener("wheel", onWheel, { passive: true });
  covers.addEventListener("pointerdown", onPointerDown);
  stage.addEventListener("pointermove", onPointerMove);
  stage.addEventListener("pointerup", onPointerEnd);
  stage.addEventListener("pointercancel", onPointerEnd);
  scrub.addEventListener("pointerdown", onScrub);
  strip.addEventListener("click", onStripClick);

  // ---- idle and lifecycle
  function sleep() {
    timers.cancel();
    curHero = null;                 // the next focus asks for its hero again
    heroA.removeAttribute("src");   // drop the decoded picture while nobody looks
    heroB.removeAttribute("src");
    heroA.classList.remove("is-on");
    heroB.classList.remove("is-on");
  }

  const handle = {
    get focus() { return focus; },
    get focused() { return games[focus] || null; },
    get strip() { return stripOpen; },
    /** The focused game's id (the re-sort keeps it: see setGames). */
    focusId() { return games[focus] ? games[focus].id : null; },
    focusIndex(i) { setFocus(i); },
    focusGame(id) {
      const i = games.findIndex((g) => g.id === id);
      if (i >= 0) setFocus(i);
    },
    /** A new ordered list: the focused game stays focused if it is still there. */
    setGames(list) {
      const before = games;
      games = list || [];
      focus = keepFocus(before, games, focus);
      for (const e of active.values()) { e.remove(); pool.push(e); }
      active.clear();
      renderScrub();
      renderAll();
    },
    setStyle(next) {
      style = next;
      measure();
      decorate();
      pool.length = 0;             // the old style's elements are not re-used
      for (const e of active.values()) e.remove();
      active.clear();
      renderScrub();
      renderAll();
    },
    sleep,
    unmount() {
      if (!alive) return;
      alive = false;
      live.delete(handle);
      timers.cancel();
      ro?.disconnect();
      stage.removeEventListener("keydown", onKey);
      stage.removeEventListener("wheel", onWheel);
      covers.removeEventListener("pointerdown", onPointerDown);
      stage.removeEventListener("pointermove", onPointerMove);
      stage.removeEventListener("pointerup", onPointerEnd);
      stage.removeEventListener("pointercancel", onPointerEnd);
      scrub.removeEventListener("pointerdown", onScrub);
      strip.removeEventListener("click", onStripClick);
      stage.remove();
    },
    /** The DOM this mount draws, for the tests. */
    stage,
  };

  live.add(handle);
  measure();
  decorate();
  renderScrub();
  renderAll();
  if (typeof ResizeObserver === "function") {
    ro = new ResizeObserver(() => {
      if (!alive) return;
      measure();
      decorate();
      for (const [i, e] of active) { dress(e); place(e, i - focus); }
      renderScrub();
      // the info block is placed from the dims too: a live resize left it at the
      // old window's top (sweep 1920x1080 → 1280x720: its bottom 200px off the stage)
      renderInfo();
    });
    ro.observe(host);
  }
  return handle;
}
