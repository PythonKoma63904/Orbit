// Unit tests for app/web/js/fs-input.js (pure fullscreen focus model).
// Run: `node tests/js/fs-input.test.mjs`, or via pytest (test_fs_input_js.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/fs-input.js"), "utf8");
const { moveFocus, keyToDir, gamepadEvent, moveShelfFocus, padStyle, glyphSet, dasRepeat, navStep,
        makeStage, tabsToHide, heroFit, couchScale, wallFit, padCount, holdStep, HOLD_MS } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

// grid: 4 cols, 10 items (indices 0..9)
t("right moves within a row", () => assert.equal(moveFocus(0, "right", 4, 10), 1));
t("right stops at the row's right edge", () => assert.equal(moveFocus(3, "right", 4, 10), 3));
t("left stops at the row's left edge", () => assert.equal(moveFocus(4, "left", 4, 10), 4));
t("down moves a row", () => assert.equal(moveFocus(1, "down", 4, 10), 5));
t("up moves a row", () => assert.equal(moveFocus(5, "up", 4, 10), 1));
t("down clamps within count (no orphan past the end)", () =>
  assert.equal(moveFocus(8, "down", 4, 10), 8));   // 8+4=12 >= 10 → stay
t("right stops at last item even mid-row", () =>
  assert.equal(moveFocus(9, "right", 4, 10), 9));
t("home/end jump", () => {
  assert.equal(moveFocus(5, "home", 4, 10), 0);
  assert.equal(moveFocus(0, "end", 4, 10), 9);
});
t("empty grid is safe", () => assert.equal(moveFocus(0, "down", 4, 0), 0));

t("keyToDir maps arrows", () => {
  assert.equal(keyToDir("ArrowRight"), "right");
  assert.equal(keyToDir("ArrowUp"), "up");
  assert.equal(keyToDir("Enter"), null);
});

function pad(buttons = {}, axes = [0, 0]) {
  const arr = Array.from({ length: 16 }, (_, n) => ({ pressed: !!buttons[n] }));
  return { buttons: arr, axes };
}

t("gamepad d-pad right fires once (edge-triggered)", () => {
  const e1 = gamepadEvent(pad({ 15: true }), {});
  assert.equal(e1.dir, "right");
  const e2 = gamepadEvent(pad({ 15: true }), e1.state);   // still held → no repeat
  assert.equal(e2.dir, null);
});
t("gamepad stick down past deadzone", () => {
  assert.equal(gamepadEvent(pad({}, [0, 0.9]), {}).dir, "down");
});
t("analog stick uses the DOMINANT axis only (no diagonal cross-trip)", () => {
  // a mostly-right push (slight downward drift) must read as RIGHT, never down —
  // this is the couch "press right, nothing/then it jumps" fix.
  const e = gamepadEvent(pad({}, [0.7, 0.55]), {});
  assert.equal(e.dir, "right");
  assert.equal(e.state.down, false);
  assert.equal(e.state.right, true);
  // a mostly-down push (slight sideways drift) must read as DOWN, never right
  const e2 = gamepadEvent(pad({}, [0.55, 0.8]), {});
  assert.equal(e2.dir, "down");
  assert.equal(e2.state.right, false);
});
t("gamepad A=select, B=back (edge)", () => {
  assert.equal(gamepadEvent(pad({ 0: true }), {}).action, "select");
  assert.equal(gamepadEvent(pad({ 1: true }), {}).action, "back");
});
t("gamepad bumpers switch tabs (edge)", () => {
  assert.equal(gamepadEvent(pad({ 5: true }), {}).tab, "next");   // RB
  assert.equal(gamepadEvent(pad({ 4: true }), {}).tab, "prev");   // LB
});
t("View (8) is its own edge", () => {
  // the View button: one press is one event, held is nothing,
  // and it is never mistaken for Start (9) or any other button's meaning
  const e1 = gamepadEvent(pad({ 8: true }), {});
  assert.equal(e1.view, true);
  assert.equal(e1.start, false);
  assert.equal(e1.action, null);
  assert.equal(e1.tab, null);
  assert.equal(gamepadEvent(pad({ 8: true }), e1.state).view, false);   // still held
  assert.equal(gamepadEvent(pad({ 9: true }), {}).view, false);         // Start is not View
  assert.equal(gamepadEvent(pad({}), {}).view, false);
});
t("dasRepeat: no repeat until `delay`, then every `interval`; resets on release", () => {
  // a fresh hold arms the clock (no immediate repeat — the caller already moved once)
  let r = dasRepeat("right", { dir: null, next: 0 }, 0);
  assert.equal(r.move, false);
  assert.equal(r.clock.next, 300);            // first repeat armed for t=300
  // still inside the initial delay → no move
  assert.equal(dasRepeat("right", r.clock, 200).move, false);
  // at/after the delay → one move, next armed +interval
  r = dasRepeat("right", r.clock, 300);
  assert.equal(r.move, true);
  assert.equal(r.clock.next, 385);
  // before the next interval → no move; at it → move
  assert.equal(dasRepeat("right", r.clock, 384).move, false);
  assert.equal(dasRepeat("right", r.clock, 385).move, true);
  // a held TAP (released before the delay) never auto-repeats
  assert.equal(dasRepeat(null, r.clock, 386).move, false);
  // changing direction re-arms (no instant repeat on the new dir)
  assert.equal(dasRepeat("up", r.clock, 386).move, false);
});
t("gamepad X/Y/Start are edge-triggered (one press = one event, not per frame)", () => {
  // X=details(2), Y=search(3), Start=menu(9)
  const x1 = gamepadEvent(pad({ 2: true }), {});
  assert.equal(x1.x, true);
  assert.equal(gamepadEvent(pad({ 2: true }), x1.state).x, false);  // still held → no repeat
  const y1 = gamepadEvent(pad({ 3: true }), {});
  assert.equal(y1.y, true);
  assert.equal(gamepadEvent(pad({ 3: true }), y1.state).y, false);
  const s1 = gamepadEvent(pad({ 9: true }), {});
  assert.equal(s1.start, true);
  assert.equal(gamepadEvent(pad({ 9: true }), s1.state).start, false);  // held Start must NOT re-toggle the menu
  // released then pressed again → fires once more
  assert.equal(gamepadEvent(pad({ 9: true }), gamepadEvent(pad({}), s1.state).state).start, true);
  // RT(7) = symbols page in search — edge-triggered like the rest
  const rt1 = gamepadEvent(pad({ 7: true }), {});
  assert.equal(rt1.rt, true);
  assert.equal(gamepadEvent(pad({ 7: true }), rt1.state).rt, false);   // held → no repeat
});
t("LT(6) = favourite, edge-triggered (a held trigger must not spam the API)", () => {
  const lt1 = gamepadEvent(pad({ 6: true }), {});
  assert.equal(lt1.lt, true);
  assert.equal(gamepadEvent(pad({ 6: true }), lt1.state).lt, false);   // held → once only
  // release + press again → fires once more
  const released = gamepadEvent(pad({}), lt1.state).state;
  assert.equal(gamepadEvent(pad({ 6: true }), released).lt, true);
  // and it is its OWN button: LT must never read as RT or as a face button
  assert.equal(lt1.rt, false);
  assert.equal(lt1.action, null);
  assert.equal(gamepadEvent(pad({ 7: true }), {}).lt, false);
});

t("a B held across the frame that opened the exit prompt is ONE press, not two", () => {
  // Couch drives its exit prompt through the one shell poll: the B that
  // opens it is still held on the next frames, and only a release + a new
  // press may read as "back" again — or the prompt cancels itself the instant
  // it appears, or re-opens on the B that cancelled it.
  const open = gamepadEvent(pad({ 1: true }), {});
  assert.equal(open.action, "back");
  let prev = open.state;
  for (let i = 0; i < 5; i++) {                  // the same hold, frame after frame
    const ev = gamepadEvent(pad({ 1: true }), prev);
    assert.equal(ev.action, null);
    prev = ev.state;
  }
  prev = gamepadEvent(pad({}), prev).state;      // released
  assert.equal(gamepadEvent(pad({ 1: true }), prev).action, "back");
});

t("wake: EVERY button and both sticks wake the idle slideshow, once per press", () => {
  // View(8), the stick clicks (10/11) and Guide(16) do nothing on a couch
  // screen, so the old wake list (only the buttons that act) let the
  // screensaver keep running under the player's thumb (CO-15).
  const big = (n) => {                          // a 17-button standard pad
    const p = pad();
    p.buttons = Array.from({ length: 17 }, (_, i) => ({ pressed: i === n }));
    return p;
  };
  for (const n of [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]) {
    const ev = gamepadEvent(big(n), {});
    assert.equal(ev.wake, true, `button ${n} did not wake`);
    assert.equal(gamepadEvent(big(n), ev.state).wake, false, `held button ${n} re-woke`);
  }
  // the RIGHT stick (axes 2/3) — no action of its own, still a touch
  const rs = gamepadEvent(pad({}, [0, 0, 0.9, 0]), {});
  assert.equal(rs.wake, true);
  assert.equal(rs.dir, null, "the right stick must not move the focus");
  assert.equal(gamepadEvent(pad({}, [0, 0, 0.9, 0]), rs.state).wake, false);
  // a NEW press while another is still held is still a new press
  const held = gamepadEvent(pad({ 8: true }), {}).state;
  assert.equal(gamepadEvent(pad({ 8: true, 10: true }), held).wake, true);
  // a resting pad wakes nothing
  assert.equal(gamepadEvent(pad({}), {}).wake, false);
});

// ---- shelf navigation (couch Home: rows of varying length) ----
const LENS = [3, 5, 1];   // three shelves: 3, 5, 1 items
t("shelf right/left within a row", () => {
  assert.deepEqual(moveShelfFocus({ row: 0, col: 0 }, "right", LENS), { row: 0, col: 1 });
  assert.deepEqual(moveShelfFocus({ row: 0, col: 0 }, "left", LENS), { row: 0, col: 0 });
});
t("shelf right stops at row end", () =>
  assert.deepEqual(moveShelfFocus({ row: 0, col: 2 }, "right", LENS), { row: 0, col: 2 }));
t("shelf down carries col but clamps to shorter row", () =>
  assert.deepEqual(moveShelfFocus({ row: 1, col: 4 }, "down", LENS), { row: 2, col: 0 }));
t("shelf up moves a row, col clamped", () =>
  assert.deepEqual(moveShelfFocus({ row: 1, col: 4 }, "up", LENS), { row: 0, col: 2 }));
t("shelf up at top stays", () =>
  assert.deepEqual(moveShelfFocus({ row: 0, col: 1 }, "up", LENS), { row: 0, col: 1 }));
t("shelf down skips empty rows", () =>
  assert.deepEqual(moveShelfFocus({ row: 0, col: 0 }, "down", [2, 0, 4]), { row: 2, col: 0 }));
t("shelf empty is safe", () =>
  assert.deepEqual(moveShelfFocus({ row: 0, col: 0 }, "down", []), { row: 0, col: 0 }));

// ---- pad glyph style ----
t("padStyle detects PlayStation", () => {
  assert.equal(padStyle("DualSense Wireless Controller"), "ps");
  assert.equal(padStyle("Sony DualShock 4"), "ps");
  // a DualShock 4 over Bluetooth often reports only "Wireless Controller" with no
  // "dualshock" word — Sony's vendor id 054c is the reliable tell.
  assert.equal(padStyle("Wireless Controller (STANDARD GAMEPAD Vendor: 054c Product: 09cc)"), "ps");
  assert.equal(padStyle("054C-05C4-Wireless Controller"), "ps");
});
t("padStyle defaults to xbox", () => {
  assert.equal(padStyle("Xbox 360 Controller"), "xbox");
  assert.equal(padStyle(""), "xbox");
  assert.equal(padStyle(undefined), "xbox");
});
t("glyphSet returns the right faces", () => {
  assert.equal(glyphSet("ps").select, "✕");
  assert.equal(glyphSet("xbox").select, "A");
  assert.equal(glyphSet("xbox").y, "Y");
});
t("glyphSet names the favourite trigger for BOTH pads", () => {
  // The hint row prints this glyph. A DualSense showing "LT" would be naming a
  // button that pad does not have — the same class of bug padStyle exists for.
  assert.equal(glyphSet("xbox").fav, "LT");
  assert.equal(glyphSet("ps").fav, "L2");
});
t("glyphSet names the bumpers and the symbols trigger for BOTH pads", () => {
  // They were literal "LB·RB" and "RT" in the hint row on every pad.
  assert.equal(glyphSet("xbox").tabs, "LB·RB");
  assert.equal(glyphSet("ps").tabs, "L1·R1");
  assert.equal(glyphSet("xbox").sym, "RT");
  assert.equal(glyphSet("ps").sym, "R2");
  // and no PlayStation name may be an Xbox one
  const xbox = new Set(Object.values(glyphSet("xbox")));
  for (const v of Object.values(glyphSet("ps")))
    assert.ok(!xbox.has(v), `the PlayStation set says ${v}, an Xbox name`);
});

// --- tabsToHide: the tab row never wraps (CO-04) ---
t("tabsToHide: a row that fits hides nothing", () => {
  assert.deepEqual([...tabsToHide([80, 90, 100], 60, 8, 400, 0)], []);
});
t("tabsToHide: tabs leave from the END until the row fits, More counted", () => {
  // 6 tabs of 100 + More 60, gap 8: 600 + 60 + 6*8 = 708 needed
  const h = tabsToHide([100, 100, 100, 100, 100, 100], 60, 8, 500, 0);
  // 708 → hide 5 (600) → hide 4 (492) — two tabs out, from the end
  assert.deepEqual([...h].sort(), [4, 5]);
});
t("tabsToHide: never the tab you are on, never Home", () => {
  const h = tabsToHide([100, 100, 100, 100, 100, 100], 60, 8, 500, 5);
  assert.ok(!h.has(5), "the active tab left the row");
  assert.deepEqual([...h].sort(), [3, 4]);
  // even a row too narrow for anything keeps Home and the active tab
  const all = tabsToHide([100, 100, 100, 100], 60, 8, 10, 2);
  assert.ok(!all.has(0) && !all.has(2));
  assert.deepEqual([...all].sort(), [1, 3]);
});

// --- heroFit: the Home hero gives way before the focused card does (CO-04) ---
t("heroFit: room to spare keeps the approved hero exactly (1920×1080)", () => {
  // measured: natural 403, room 493 at the Medium card
  assert.deepEqual(heroFit(403, 493), { height: null, tier: "full", logo: null });
});
t("heroFit: a short screen shrinks the hero to the room the card leaves", () => {
  // measured at 1280×720, Medium: room ~134 — the logo and its pills
  const m = heroFit(240, 134.5);
  assert.equal(m.height, 134);
  assert.equal(m.tier, "slim");
  assert.ok(m.logo > 0 && m.logo <= 134 - 37, `a ${m.logo}px logo cannot sit over its pills`);
  // a little more room drops only the summary
  assert.equal(heroFit(300, 250).tier, "lean");
  assert.ok(heroFit(300, 250).logo <= 150);
});
t("heroFit: no room at all means no hero, never a sliver", () => {
  // 1280×720 at the Large card: ~45px would be left
  const l = heroFit(240, 45);
  assert.equal(l.tier, "none");
  assert.equal(heroFit(240, -20).height, 0);
});
t("heroFit: tiers only ever shed as the hero shrinks", () => {
  const order = ["none", "slim", "lean", "full"];
  let last = 0;
  for (let h = 0; h <= 500; h += 5) {
    const i = order.indexOf(heroFit(600, h).tier);
    assert.ok(i >= last, `the tier went back down at ${h}px`);
    last = i;
  }
});

// --- navStep: the couch top-nav ring (tabs + an optional trailing "More") ---
t("navStep: +1 from the last tab lands on More (when hasMore)", () => {
  assert.deepEqual(navStep({ tab: 6 }, 1, 7, true), { more: true });
});
t("navStep: +1 from More wraps to tab 0", () => {
  assert.deepEqual(navStep({ more: true }, 1, 7, true), { tab: 0 });
});
t("navStep: -1 from tab 0 lands on More (when hasMore)", () => {
  assert.deepEqual(navStep({ tab: 0 }, -1, 7, true), { more: true });
});
t("navStep: -1 from More goes to the last tab", () => {
  assert.deepEqual(navStep({ more: true }, -1, 7, true), { tab: 6 });
});
t("navStep: no More → plain modular tab ring", () => {
  assert.deepEqual(navStep({ tab: 6 }, 1, 7, false), { tab: 0 });
  assert.deepEqual(navStep({ tab: 0 }, -1, 7, false), { tab: 6 });
});
t("navStep: single tab + More toggles between the tab and More", () => {
  assert.deepEqual(navStep({ tab: 0 }, 1, 1, true), { more: true });
  assert.deepEqual(navStep({ more: true }, 1, 1, true), { tab: 0 });
});
t("navStep: a mid-ring tab steps to its neighbour", () => {
  assert.deepEqual(navStep({ tab: 2 }, 1, 7, true), { tab: 3 });
  assert.deepEqual(navStep({ tab: 2 }, -1, 7, true), { tab: 1 });
});

// --- makeStage: couch's ONE answer to "what is on the stage / what is back?" -
// These replace six booleans (`mode`, `achOpen`, `subWall`, `overlayReturn`,
// `shotOpen`, `exitConfirm`) plus the flag-duty `detailGame`/`achGame` were
// doing. The rule they existed to enforce — "every function that replaces the
// stage clears the flags of the screens it replaced" — is what open()/tab()
// now do structurally, so the assertions below are that rule, tested.
const HOME = { kind: "home" };

t("stage: a new stack is just the base, and the base is a browse screen", () => {
  const s = makeStage(HOME);
  assert.deepEqual(s.kinds(), ["home"]);
  assert.equal(s.kind(), "home");
  assert.equal(s.stageTop().kind, "home");
  assert.equal(s.top().browse, true);
});

t("stage: base() is the bottom entry, and only a tab replaces it", () => {
  // a shell's own focus (Guide's "More ▾" stop) rides on the
  // base entry, so it lives exactly as long as the tab it was set on
  const s = makeStage(HOME);
  const b = s.base();
  b.zone = "more";
  s.push({ kind: "list", layer: true });
  s.open({ kind: "detail" });
  s.browse({ kind: "ach" });
  assert.equal(s.base(), b);
  assert.equal(s.base().zone, "more");
  s.tab({ kind: "wall" });
  assert.notEqual(s.base(), b);
  assert.equal(s.base().zone, undefined);
  assert.equal(s.base().kind, "wall");
});
t("stage: push layers on, pop takes exactly one off", () => {
  const s = makeStage(HOME);
  s.push({ kind: "overlay", layer: true });
  s.push({ kind: "list", layer: true });
  assert.deepEqual(s.kinds(), ["home", "overlay", "list"]);
  assert.equal(s.pop().kind, "overlay");     // the menu closes ONTO the overlay
  assert.equal(s.pop().kind, "home");
});

t("stage: pop can never empty the stack (there is always a screen)", () => {
  const s = makeStage(HOME);
  s.pop(); s.pop(); s.pop();
  assert.deepEqual(s.kinds(), ["home"]);
});

t("stage: open() replaces everything above the browse layer", () => {
  // a "Show all" sub-wall, then a game's overlay on top of it: opening the game
  // PAGE covers both, so B from the page lands on the browse screen, not on a
  // sub-wall whose DOM is gone.
  const s = makeStage(HOME);
  s.open({ kind: "wall", sub: true });
  s.push({ kind: "overlay", layer: true });
  s.open({ kind: "detail", game: { id: 7 } });
  assert.deepEqual(s.kinds(), ["home", "detail"]);
  assert.equal(s.pop().kind, "home");
});

t("stage: open() keeps the achievements screen — that one IS a browse layer", () => {
  // X from a game's achievement list opens its page; B must come back to the
  // achievements WALL, not to the tab underneath it.
  const s = makeStage({ kind: "wall" });
  s.browse({ kind: "ach" });
  s.push({ kind: "achgame", game: { id: 1 } });
  s.open({ kind: "detail", game: { id: 1 } });
  assert.deepEqual(s.kinds(), ["wall", "ach", "detail"]);
  assert.equal(s.pop().kind, "ach");
  assert.equal(s.pop().kind, "wall");
});

t("stage: browse() sits a screen on the tab and drops what was above it", () => {
  const s = makeStage({ kind: "wall" });
  s.open({ kind: "detail", game: { id: 3 } });
  s.push({ kind: "list", layer: true });
  s.browse({ kind: "ach" });                 // ☰ → Achievements, from a game page
  assert.deepEqual(s.kinds(), ["wall", "ach"]);
  assert.equal(s.screen("detail"), null);    // the page is gone, so its game is
  assert.equal(s.pop().kind, "wall");
});

t("stage: tab() is the whole stack — a tab press leaves nothing behind", () => {
  const s = makeStage(HOME);
  s.browse({ kind: "ach" });
  s.push({ kind: "achgame", game: { id: 2 } });
  s.push({ kind: "list", layer: true });
  s.tab({ kind: "store" });
  assert.deepEqual(s.kinds(), ["store"]);
  assert.equal(s.screen("achgame"), null);
  assert.equal(s.top().browse, true);
});

t("stage: stageTop() looks past the transient layers", () => {
  const s = makeStage(HOME);
  s.open({ kind: "detail", game: { id: 9 } });
  s.push({ kind: "shot", layer: true });
  assert.equal(s.kind(), "shot");            // what is being driven
  assert.equal(s.stageTop().kind, "detail"); // what is PAINTED under it
});

t("stage: screen() finds a screen anywhere, and forgets it the moment it pops", () => {
  const s = makeStage(HOME);
  s.push({ kind: "overlay", layer: true, game: { id: 4 } });
  s.push({ kind: "list", layer: true });
  assert.equal(s.screen("overlay").game.id, 4);   // still under the menu
  s.pop(); s.pop();
  assert.equal(s.screen("overlay"), null);
});

t("stage: drop() removes a layer wherever it sits, and is idempotent", () => {
  // the exit prompt auto-dismisses after 10s — by then something else may be on
  // top of it, and a blind pop would take the wrong screen down.
  const s = makeStage(HOME);
  s.push({ kind: "exit", layer: true });
  s.push({ kind: "list", layer: true });
  s.drop("exit");
  assert.deepEqual(s.kinds(), ["home", "list"]);
  s.drop("exit");
  assert.deepEqual(s.kinds(), ["home", "list"]);
});

t("stage: drop() can never take the base screen away", () => {
  const s = makeStage(HOME);
  s.drop("home");
  assert.deepEqual(s.kinds(), ["home"]);
});

t("stage: the pop chain from couch's deepest screen, layer by layer", () => {
  // tab → achievements → one game's list → its overlay → the quick menu.
  const s = makeStage({ kind: "wall" });
  s.browse({ kind: "ach" });
  s.push({ kind: "achgame", game: { id: 5 } });
  s.push({ kind: "overlay", layer: true, game: { id: 5 } });
  s.push({ kind: "list", layer: true });
  assert.deepEqual(s.kinds(), ["wall", "ach", "achgame", "overlay", "list"]);
  assert.deepEqual(
    [s.pop().kind, s.pop().kind, s.pop().kind, s.pop().kind, s.pop().kind],
    ["overlay", "achgame", "ach", "wall", "wall"]);
});

t("stage: every screen the search key opens pops back to the browse view", () => {
  for (const base of ["home", "wall", "store"]) {
    const s = makeStage({ kind: base });
    for (const screen of ["search", "genres", "detail"]) {
      s.open({ kind: screen });
      assert.equal(s.kind(), screen);
      assert.equal(s.pop().kind, base, `${screen} over ${base}`);
    }
  }
});

// --- couchScale: couch mode grows with the screen (4K TV at 100%) ---
t("couchScale: 1080p, a 4K TV at 200% and anything smaller are untouched", () => {
  assert.equal(couchScale(1920, 1080), 1);
  assert.equal(couchScale(1920, 1080), 1);           // 4K @ 200% reports this
  assert.equal(couchScale(1280, 720), 1);            // 1080p @ 150%: heroFit's job
  assert.equal(couchScale(1400, 900), 1);            // the desktop window
});
t("couchScale: 4K at 100% is double, 1440p a third bigger", () => {
  assert.equal(couchScale(3840, 2160), 2);
  assert.equal(couchScale(2560, 1440), 1.3);          // 1.333 floored to a 0.05 step
});
t("couchScale: only at ~100% Windows scaling — a TV at 150% keeps today's look", () => {
  assert.equal(couchScale(2560, 1440, 1.5), 1);       // 4K TV @ 150%
  assert.equal(couchScale(3840, 2160, 1.25), 1);
  assert.equal(couchScale(3840, 2160, 1), 2);         // the 4K-at-100% case
  assert.equal(couchScale(2560, 1440, 1), 1.3);       // a 1440p screen at 100% grows too
});
t("couchScale: the smaller side decides (ultrawide, tall window never overgrow)", () => {
  assert.equal(couchScale(3440, 1080), 1);
  assert.equal(couchScale(1920, 2160), 1);
  assert.equal(couchScale(3840, 1440), 1.3);
});

// --- handhelds: the built-in pads are Xbox-layout ---------------------
// What Chromium's Gamepad API reports on Windows (Windows.Gaming.Input): a
// known XInput id reads "Xbox 360 Controller (XInput STANDARD GAMEPAD)", an
// unknown one "<the name Windows gives it> (STANDARD GAMEPAD)", a known
// non-XInput one "… (STANDARD GAMEPAD Vendor: vvvv Product: pppp)". None of
// them is a PlayStation pad, and none may be mistaken for one — the Claw's
// vendor id 0db0 and the Legion's 17ef must not trip the Sony 054c test.
t("padStyle: every handheld's built-in pad shows Xbox glyphs", () => {
  for (const id of [
    "Xbox 360 Controller (XInput STANDARD GAMEPAD)",              // ROG Ally (045e:028e)
    "Controller (XBOX 360 For Windows) (STANDARD GAMEPAD)",
    "Legion Controller for Windows (STANDARD GAMEPAD)",           // Legion Go / Go 2
    "Legion Controller for Windows (STANDARD GAMEPAD Vendor: 17ef Product: 6182)",
    "MSI Claw (STANDARD GAMEPAD Vendor: 0db0 Product: 1901)",     // Claw, XInput mode
    "ROG Ally X (STANDARD GAMEPAD Vendor: 0b05 Product: 1b4c)",   // Ally X / Xbox Ally
    "Legion Go S (STANDARD GAMEPAD Vendor: 1a86 Product: e310)",
    "Steam Deck Controller (STANDARD GAMEPAD Vendor: 28de Product: 1205)",
  ]) assert.equal(padStyle(id), "xbox", id);
});

// --- wallFit: the wall never gives up a column for a few pixels -------------
t("wallFit: at 1280 wide the Medium wall gets its third column", () => {
  // stage 1280, card 256, gap 34, side padding 56, panel 380: two columns and
  // 242px of nothing; a 332px panel buys the third
  assert.equal(wallFit(1280, 256, 34, 56), 332);
});
t("wallFit: at 1536 wide (1080p at 125%) the fourth", () => {
  assert.equal(wallFit(1536, 256, 34, 56), 298);
});
t("wallFit: never touches the approved 1920 wall, nor a column it can't afford", () => {
  assert.equal(wallFit(1920, 256, 34, 56), null);   // five columns, as approved
  assert.equal(wallFit(1280, 310, 34, 56), null);   // Large: the third would need a 170px panel
  assert.equal(wallFit(1280, 208, 34, 56), null);   // Small already has three
  assert.equal(wallFit(1707, 256, 34, 56), null);   // Legion Go at 150%: four, room to spare
});
t("wallFit: the panel only ever narrows", () => {
  for (const w of [1024, 1280, 1366, 1440, 1536, 1600, 1707, 1920, 2560])
    for (const c of [208, 256, 310]) {
      const p = wallFit(w, c, 34, 56);
      assert.ok(p === null || (p >= 280 && p < 380), `${w}/${c} → ${p}`);
    }
});

// ---- the sofa row: count every pad, drive with the first --------
t("padCount: getGamepads' empty slots are not controllers", () => {
  assert.equal(padCount([null, null, null, null]), 0);
  assert.equal(padCount([{ id: "a", connected: true }, null, null, null]), 1);
  assert.equal(padCount([null, { id: "a", connected: true }, null,
                         { id: "b", connected: true }]), 2);
});
t("padCount: a pad being dropped no longer counts", () =>
  assert.equal(padCount([{ id: "a", connected: true }, { id: "b", connected: false }]), 1));
t("padCount: no Gamepad API at all is no pads", () => {
  assert.equal(padCount(undefined), 0);
  assert.equal(padCount([]), 0);
});

// ---- hold to confirm (the couch power lines) ----------------------
t("holdStep: the ring fills with time while the button is held", () => {
  const h = { start: 1000 };
  assert.equal(HOLD_MS, 1000);
  const half = holdStep(h, true, 1500);
  assert.equal(half.progress, 0.5);
  assert.equal(half.fire, false);
  assert.equal(half.hold, h);                  // still armed
});
t("holdStep: letting go early does nothing and disarms", () => {
  const r = holdStep({ start: 0 }, false, 990);
  assert.deepEqual(r, { hold: null, progress: 0, fire: false });
});
t("holdStep: a full second fires once, then needs a new press", () => {
  const r = holdStep({ start: 0 }, true, 1000);
  assert.equal(r.fire, true);
  assert.equal(r.progress, 1);
  assert.equal(r.hold, null);
  assert.equal(holdStep(r.hold, true, 5000).fire, false);   // held on: nothing again
});
t("holdStep: nothing armed is nothing", () =>
  assert.deepEqual(holdStep(null, true, 50), { hold: null, progress: 0, fire: false }));
t("holdStep: a clock that reads early never shows a negative ring", () =>
  assert.equal(holdStep({ start: 500 }, true, 400).progress, 0));

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall fs-input tests passed");
