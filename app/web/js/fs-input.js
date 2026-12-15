// Fullscreen ("couch mode") focus model — PURE, no DOM. Keyboard arrows and the
// gamepad d-pad/stick both feed this, so the navigation logic is one testable
// unit (like search.js / filters.js). Given the focused index, a direction, the
// column count and item count, return the next index (clamped, edge-aware).
export function moveFocus(index, dir, cols, count) {
  if (count <= 0) return 0;
  const i = Math.max(0, Math.min(count - 1, index));
  const col = i % cols;
  let next = i;
  if (dir === "left" && col !== 0) next = i - 1;
  else if (dir === "right" && col !== cols - 1 && i + 1 < count) next = i + 1;
  else if (dir === "up" && i - cols >= 0) next = i - cols;
  else if (dir === "down" && i + cols < count) next = i + cols;
  else if (dir === "home") next = 0;
  else if (dir === "end") next = count - 1;
  return Math.max(0, Math.min(count - 1, next));
}

// Shelf navigation for the couch Home (a vertical stack of horizontal rows of
// varying length). Pure: given the focused {row, col}, a direction and the per-
// row item counts, return the next {row, col} (clamped; col carried across rows
// but clamped to the new row's length). Empty rows are skipped vertically.
export function moveShelfFocus(pos, dir, lengths) {
  const rows = lengths.length;
  if (rows === 0) return { row: 0, col: 0 };
  let row = Math.max(0, Math.min(rows - 1, pos.row));
  let col = Math.max(0, pos.col);
  const clampCol = (r) => Math.max(0, Math.min((lengths[r] || 1) - 1, col));
  if (dir === "left") return { row, col: Math.max(0, col - 1) };
  if (dir === "right") return { row, col: Math.min((lengths[row] || 1) - 1, col + 1) };
  if (dir === "up") {
    for (let r = row - 1; r >= 0; r--) if (lengths[r] > 0) return { row: r, col: clampCol(r) };
    return { row, col: clampCol(row) };
  }
  if (dir === "down") {
    for (let r = row + 1; r < rows; r++) if (lengths[r] > 0) return { row: r, col: clampCol(r) };
    return { row, col: clampCol(row) };
  }
  return { row, col: clampCol(row) };
}

// Held-direction auto-repeat (DAS — "delayed auto shift"). A keyboard gets OS
// key-repeat for free when you hold an arrow, but the Gamepad API only reports
// raw button state — so without this, holding a stick/d-pad moves exactly ONE
// cell and crossing a long shelf means tapping N times (the "slow af" feel).
// Pure: given the currently-held direction (or null), the prior repeat clock
// {dir, next}, and the current time, return { move, clock }. The caller emits the
// FIRST move on the press edge (and arms the clock); this only decides REPEATS:
// the first repeat lands `delay` ms after the press, then every `interval` ms.
export function dasRepeat(heldDir, clock, now, delay = 300, interval = 85) {
  if (!heldDir) return { move: false, clock: { dir: null, next: 0 } };
  if (heldDir !== (clock && clock.dir)) return { move: false, clock: { dir: heldDir, next: now + delay } };
  if (now >= clock.next) return { move: true, clock: { dir: heldDir, next: now + interval } };
  return { move: false, clock };
}

// How many controllers are connected (the play-together row). Couch is still
// DRIVEN by exactly one pad — the poll takes the first one, as it always has —
// and this only COUNTS, so a second controller can bring the "play together on
// this screen" row in without ever being able to steer the UI. `getGamepads()`
// is a fixed-length list with null in the empty slots, and a slot can briefly
// hold a pad that reports `connected: false` while it is being dropped.
export function padCount(pads) {
  return [...(pads || [])].filter((p) => p && p.connected !== false).length;
}

// Which button-glyph set to show, from the connected pad's id string. PlayStation
// pads (DualSense/DualShock/Sony) → "ps"; everything else → "xbox" (the default).
// A DualShock 4 over Bluetooth often reports only "Wireless Controller (... Vendor:
// 054c Product: ...)" with no "dualshock" word, so we also match Sony's USB vendor
// id 054c — otherwise a real PS pad would show Xbox A/B/X/Y glyphs.
export function padStyle(id) {
  return /dualsense|dualshock|playstation|sony|\bps[345]\b|\b054c\b/i.test(id || "") ? "ps" : "xbox";
}

// The button labels for a glyph set: select(A/✕), back(B/○), details(X/□),
// search+mute(Y/△), the FAVOURITE trigger (LT/L2), the search keyboard's
// symbols trigger (RT/R2) and the tab bumpers (LB·RB / L1·R1). The last two
// were written into the hint row as literal "RT" and "LB·RB", so a DualSense
// user was told about buttons the pad does not have — every name a hint
// prints comes from here.
//
// Why the left trigger for favourite: the four face buttons are all
// spoken for on every couch screen — A opens, B goes back, X opens details, Y
// is search on a browse screen and the trailer's mute everywhere else — and
// reusing one of them would mean the same button doing two things depending on
// where you are, which is exactly the confusion the action bar exists to stop.
// LT/L2 is free on every screen, exists on both pads, and sits opposite RT
// (already the search keyboard's symbols page), so the pair reads as one idea.
export function glyphSet(style) {
  return style === "ps"
    ? { select: "✕", back: "○", x: "□", y: "△", fav: "L2", sym: "R2", tabs: "L1·R1" }
    : { select: "A", back: "B", x: "X", y: "Y", fav: "LT", sym: "RT", tabs: "LB·RB" };
}

// ---- fitting couch Home to the screen ------------------------------
// Two pure answers that the couch view measures its way into. Pixels, never a
// ratio: the view hands CSS the numbers these return.

// The tab row never wraps. At 1280×720 its eleven tabs went to a second line,
// which pushed the hero and the shelves down 41px and left the clock floating
// 20px above Search/Menu. When the tabs need more room than the row has, they
// leave it from the END — genre tabs first, then the fixed ones — but never
// Home (0) and never the tab you are on. More (the genre picker) is how a
// hidden genre is reached, and LB/RB still visit every tab in order: a hidden
// tab shows itself the moment it becomes the active one.
//   widths[i] — tab i's width · extra — the More button's (0 if absent)
//   gap — the row's flex gap · avail — the row's width · active — tab index
// Returns the Set of tab indices to hide.
export function tabsToHide(widths, extra, gap, avail, active) {
  const hide = new Set();
  const used = () => {
    const shown = widths.filter((_, i) => !hide.has(i));
    const n = shown.length + (extra > 0 ? 1 : 0);
    return shown.reduce((s, w) => s + w, 0) + extra + gap * Math.max(0, n - 1);
  };
  for (let i = widths.length - 1; i >= 1 && used() > avail; i--)
    if (i !== active) hide.add(i);
  return hide;
}

// How much couch mode grows to fill the screen it is on. Every couch length is
// written for a 1920×1080 picture, but Windows gives a 4K TV 100% scaling more
// often than you would hope: the page is then 3840×2160 CSS px and tabs, cards
// and type come out half size. The scale is the SMALLER of width/1920 and
// height/1080 (so an ultrawide or a tall window never overgrows), never below 1
// (a 1280×720 window keeps the layout `heroFit` already fits) and floored to a
// 0.05 step so a few pixels of window chrome do not blur the whole UI. A 4K TV
// at 200% is 1920×1080 CSS px → exactly 1: it looks as it always did.
// Applied in ONE place — `applyCouchScale` in views/fullscreen.js sets CSS
// `zoom` on <html> — so every couch surface, and the dialogs and toasts above
// it, grow together; no length elsewhere carries a scale of its own.
// ONLY at ~100% Windows scaling (`dpr` under 1.25). That is the case a 4K TV
// at 100% reports; at 150% a 4K TV already reports 2560×1440 CSS px and
// looks the way it always has, so it is left alone rather than grown
// 1.3× — a change to a look nobody asked to change.
export function couchScale(width, height, dpr = 1) {
  if (dpr >= 1.25) return 1;
  const s = Math.min(width / 1920, height / 1080);
  return s > 1 ? Math.floor(s * 20) / 20 : 1;
}

// How tall the Home hero may be, and what it can still hold at that height.
// `natural` is what the approved layout gives it (403px at 1920×1080, where
// the focused shelf has room to spare); `room` is the most it can have and
// still leave the focused shelf's card — ring and all — clear of the action
// bar. At 1280×720 that is ~134px at the Medium card, and a 240px hero with
// 286px of content had clipped its logo top, its hint, and half the card.
// The hero gives way first and sheds lines from the bottom of their
// importance as it shrinks:
//   full — logo, pills, facts, summary, hint (1920×1080 is this, unchanged)
//   lean — no summary
//   slim — the logo and the pills (Resume, Not installed, controller)
//   none — no hero: the card the user asked to see big beats a strip too thin to
//          say anything, and the backdrop still carries the game's art.
// Returns { height, tier, logo }: `height` is null when the hero keeps its
// natural size (nothing is overridden), `logo` the logo's max-height in px
// (null = the stylesheet's own). The budgets are the hero's own CSS: 9px gaps,
// a 28px pill row, an 18px facts line, a 20px hint, 12px to spare.
export function heroFit(natural, room) {
  const h = Math.max(0, Math.floor(Math.min(natural, room)));
  const tier = h >= 305 ? "full" : h >= 215 ? "lean" : h >= 96 ? "slim" : "none";
  const logo = tier === "lean" ? Math.min(150, h - 105)
    : tier === "slim" ? Math.min(150, h - 49) : null;
  return { height: room < natural ? h : null, tier, logo };
}

// How wide the cover wall's detail panel may be. The wall is a grid of
// FIXED tracks beside a 380px panel, so at 1280 wide —
// a handheld at 150%/200%, a 1080p TV at 150% — the Medium wall fitted two
// columns with 242px of nothing between it and the panel, giving up a column
// for 48px. When narrowing the panel (never below `minPanel`) buys the next
// column, this returns that panel width in px; otherwise null, and the
// stylesheet's 380 stands — the approved 1920 wall is never touched.
//   stageW — the stage's width · card — the track (card width) · gap — the
//   column gap · pad — the wall's side padding (each side)
export function wallFit(stageW, card, gap, pad, panel = 380, minPanel = 280) {
  const cols = (w) => Math.max(1, Math.floor((w - 2 * pad + gap) / (card + gap)));
  const n = cols(stageW - panel);
  const p = Math.floor(stageW - ((n + 1) * card + n * gap + 2 * pad));
  return p >= minPanel && p < panel ? p : null;
}

// Couch top-nav ring step. The ring is the real tabs [0..tabCount-1] plus an
// OPTIONAL trailing "More" stop (the genre-overflow button). `current` is
// { tab: i } or { more: true }; `delta` is +1 (RB / Tab) or -1 (LB / Shift-Tab).
// Returns { tab: i } for a real tab or { more: true } for the More stop, so the
// bumpers can reach "More" exactly like they already cycle tabs. Pure.
export function navStep(current, delta, tabCount, hasMore) {
  const ring = tabCount + (hasMore ? 1 : 0);
  if (ring <= 0) return { tab: 0 };
  const moreIdx = tabCount;                       // the More slot (valid iff hasMore)
  const pos = current && current.more ? moreIdx
    : Math.max(0, Math.min(tabCount - 1, (current && current.tab) || 0));
  const next = (((pos + delta) % ring) + ring) % ring;
  return hasMore && next === moreIdx ? { more: true } : { tab: next };
}

// ---- the STAGE STACK ------------------------------------------------------
// Couch mode is a STACK of screens, not a bag of booleans. The top of the stack
// is what you are looking at; the entries under it are, in order, what B goes
// back to. Six flags used to hold that between them — `mode`, `achOpen`,
// `subWall`, `overlayReturn`, `shotOpen`, `exitConfirm` — plus `detailGame` and
// `achGame` doing double duty as "is that screen up?", and every function that
// replaced the stage had to remember, by hand, to clear the ones it covered.
// It didn't: three presses (X, ☰ → Achievements, ☰ → B) killed the arrows and
// left LT hearting the game whose page you had walked away from.
//
// An entry is a plain object `{ kind, … }` carrying whatever that screen is
// about — `game` for a game page, `sub` for a "Show all" wall. Two markers
// change how the stack treats it:
//   browse: true — a screen you browse FROM (a tab's own screen, and the
//                  achievements screen that sits on top of one). open() pops
//                  back down to the nearest of these.
//   layer:  true — floats ABOVE the stage instead of replacing it (an overlay,
//                  the ☰ menu, a screenshot lightbox, the exit prompt), so what
//                  it covers is still painted and stageTop() looks past it.
//
// Three ways in, because couch has exactly three kinds of transition:
//   push(e)  — a layer, or a screen sitting on this one (one game's ach list).
//   open(e)  — a screen that REPLACES the stage over the browse view (the game
//              page, search, the genre grid, a sub-wall): everything above the
//              browse layer is gone, because this screen painted over it.
//   tab(e)   — a tab press: the stack IS this screen; nothing survives it.
// Pure — no DOM, no globals — so the whole model is unit-tested in Node.
export function makeStage(base) {
  let stack = [{ browse: true, ...base }];
  const top = () => stack[stack.length - 1];
  // How deep the browse view goes: the tab's screen, plus the achievements
  // screen when that is open on top of it.
  const browseDepth = () => {
    for (let i = stack.length - 1; i >= 0; i--) if (stack[i].browse) return i + 1;
    return 1;
  };
  return {
    top,
    // The bottom entry — the tab's own screen. Only `tab` replaces it, so
    // whatever rides on it (a shell's own focus, `zone`) lives as long as
    // the tab it was set on.
    base: () => stack[0],
    kind: () => top().kind,
    kinds: () => stack.map((s) => s.kind),
    // The screen the stage is PAINTING, ignoring any layer floating over it.
    stageTop: () => {
      for (let i = stack.length - 1; i >= 0; i--) if (!stack[i].layer) return stack[i];
      return stack[0];
    },
    // A screen anywhere on the stack, or null once it has been popped — an
    // async handler's "is the screen I started this for still here?".
    screen: (kind) => stack.find((s) => s.kind === kind) || null,
    push: (e) => { stack.push(e); return top(); },
    open: (e) => { stack.length = browseDepth(); stack.push(e); return top(); },
    browse: (e) => { stack.length = 1; stack.push({ browse: true, ...e }); return top(); },
    tab: (e) => { stack = [{ browse: true, ...e }]; return top(); },
    pop: () => { if (stack.length > 1) stack.pop(); return top(); },
    // Take a screen out wherever it sits — a layer dismissed by its own timer,
    // or closed while something else floated over it. Never removes the base.
    drop: (kind) => {
      stack = stack.filter((s, i) => i === 0 || s.kind !== kind);
      return top();
    },
  };
}

// Hold to confirm (the couch power lines: Sleep / Restart / Shut
// down). A press arms `{ start }`; every frame asks "still held?" and gets back
// how full the ring is. Let go before the ring is full and NOTHING happens — a
// brush of A on the way down the menu must never turn the PC off. Full fires
// exactly once and disarms, so holding on past it cannot fire again; the next
// one needs a new press. Pure — the pad, Enter and a finger all feed it.
export const HOLD_MS = 1000;
export function holdStep(hold, down, now, ms = HOLD_MS) {
  if (!hold || !down) return { hold: null, progress: 0, fire: false };
  const progress = Math.max(0, Math.min(1, (now - hold.start) / ms));
  return progress >= 1 ? { hold: null, progress: 1, fire: true }
    : { hold, progress, fire: false };
}

// Map a keyboard event key to a focus direction (or null). Enter/Escape are
// actions, handled by the caller.
export function keyToDir(key) {
  switch (key) {
    case "ArrowLeft": return "left";
    case "ArrowRight": return "right";
    case "ArrowUp": return "up";
    case "ArrowDown": return "down";
    case "Home": return "home";
    case "End": return "end";
    default: return null;
  }
}

// Translate a Gamepad snapshot into discrete events since the last poll. Returns
// { dir, action, tab, x, y, lt, rt, start, view, wake } — all edge-triggered against
// `prev` (the caller threads `out.state` back in as the next `prev`). dir is a
// movement; action is "select" | "back" | null; the rest are booleans (one
// press = one event). Standard mapping: d-pad 12–15 + left stick = movement;
// A(0)=select, B(1)=back, X(2), Y(3), LB(4)/RB(5)=tabs, LT(6)=favourite, RT(7),
// Start(9)=menu. ALL face/menu buttons are edge-triggered HERE so the poll can't
// accidentally re-fire them per frame.
// `wake` is ANY new press — every button, View(8), the stick clicks (10/11) and
// Guide(16) included — or either stick leaving its deadzone. The idle
// slideshow only woke for the buttons that DO something, so View, a stick
// click or the right stick left it running under the user's thumb.
export function gamepadEvent(pad, prev) {
  const out = { dir: null, action: null, tab: null, x: false, y: false, start: false,
                lt: false, rt: false, view: false, wake: false, state: {} };
  if (!pad) return out;
  const btn = (n) => !!(pad.buttons[n] && pad.buttons[n].pressed);
  const ax = pad.axes || [];
  const DZ = 0.5;
  // Analog stick: only the DOMINANT axis counts, so a near-horizontal push can't
  // ALSO trip up/down (or vice-versa). Without this a slightly-diagonal "right"
  // registered as up/down and movement felt like "I press right, nothing happens,
  // then it jumps" (the couch nav bug). The d-pad (12–15) stays fully 8-way.
  const axX = ax[0] || 0, axY = ax[1] || 0;
  const horiz = Math.abs(axX) >= Math.abs(axY);
  const up = btn(12) || (!horiz && axY < -DZ);
  const down = btn(13) || (!horiz && axY > DZ);
  const left = btn(14) || (horiz && axX < -DZ);
  const right = btn(15) || (horiz && axX > DZ);
  const a = btn(0), b = btn(1), lb = btn(4), rb = btn(5), x = btn(2), y = btn(3), start = btn(9);
  const lt = btn(6), rt = btn(7), view = btn(8);
  // one bit per button / per stick axis past the deadzone, so a press is new
  // even while another button is still held
  const held = pad.buttons.reduce((m, bt, i) => (bt && bt.pressed ? m | (1 << i) : m), 0);
  const sticks = ax.reduce((m, v, i) => (Math.abs(v || 0) > DZ ? m | (1 << i) : m), 0);
  out.state = { up, down, left, right, a, b, lb, rb, x, y, start, lt, rt, view, held, sticks };
  const p = prev || {};
  out.wake = !!((held & ~(p.held || 0)) || (sticks & ~(p.sticks || 0)));
  if (up && !p.up) out.dir = "up";
  else if (down && !p.down) out.dir = "down";
  else if (left && !p.left) out.dir = "left";
  else if (right && !p.right) out.dir = "right";
  if (a && !p.a) out.action = "select";
  else if (b && !p.b) out.action = "back";
  if (rb && !p.rb) out.tab = "next";          // shoulder buttons switch filter
  else if (lb && !p.lb) out.tab = "prev";
  if (x && !p.x) out.x = true;                 // X = details (edge)
  if (y && !p.y) out.y = true;                 // Y = search (edge)
  if (start && !p.start) out.start = true;     // Start = quick menu (edge)
  if (lt && !p.lt) out.lt = true;              // LT(6) = favourite (edge)
  if (rt && !p.rt) out.rt = true;              // RT(7) = symbols page in search (edge)
  if (view && !p.view) out.view = true;        // View(8) = the layout's way around (edge)
  return out;
}
