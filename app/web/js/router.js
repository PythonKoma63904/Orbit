import { clearArtAccent } from "./theme.js";
import { createNavProgress } from "./nav-progress.js";
import { dismissUndo } from "./undo-bar.js";
import { paintRunningCards } from "./taskbar.js";
import { clearNavActive, ensureSidebarNav } from "./nav.js";
import { makeScrollTrail } from "./scroll-trail.js";

const routes = new Map();

export function route(prefix, view) { routes.set(prefix, view); }

// Top progress bar — lazily bound to #nav-progress (present by the time the
// first navigation runs). A no-op stub if the element is ever missing.
let progress = null;
function navProgress() {
  if (!progress) {
    const bar = document.getElementById("nav-progress");
    progress = bar ? createNavProgress(bar) : { start() {}, done() {} };
  }
  return progress;
}

// Render a view and RETURN its node + promise so the caller can finish the
// progress bar once the view's data has landed. (Do NOT return the promise into
// startViewTransition's callback: awaiting it there would freeze the old page
// up to the spec's 4s update timeout — see the navigate() note below.)
// `el` is the #view on screen RIGHT NOW — the caller looks it up when the swap
// runs, never earlier (see swap() in navigate()).
function renderInto(el, view, rest) {
  clearArtAccent();               // reset to the user accent; game view re-applies
  document.body.classList.remove("fs-active");  // leave couch mode; fullscreen re-adds it
  // Anything a view parked on <body> instead of inside #view has to go with
  // it: the library's bulk-edit bar (position:fixed, z-index 120) used to
  // follow you to Home, Settings and the game page — with a live Hide button.
  document.getElementById("bulk-bar")?.remove();
  dismissUndo();                  // …and the undo bar, timer included
  // Swap in a FRESH #view instead of blanking the old one. Views all guard
  // their async work with `view.isConnected` ("am I still the page on
  // screen?") — and while the router reused one persistent element that was
  // ALWAYS true, so a metadata refresh finishing after you left repainted a
  // game page over the library, and its colour wash undid the router's reset.
  // Replacing the node makes every one of those guards mean what it says.
  const fresh = document.createElement("main");
  fresh.id = "view";
  el.replaceWith(fresh);
  return { node: fresh, promise: Promise.resolve(view(fresh, rest)) };
}

/**
 * Run `cleanup` once this render's view node has left the page.
 *
 * The one way to undo something global from inside a view. Two hand-rolled
 * versions of this existed and BOTH were wrong in their own way, because the
 * router's exit is easy to mis-model:
 *   · `stats.js` watched `view` for childList changes, but the router does
 *     `el.replaceWith(fresh)` — a mutation on the PARENT. Its callback never
 *     ran once, so a `keydown` handler stayed on `document` per visit.
 *   · `backlog.js` removed its `resize` listener from inside that same
 *     listener, which only helps if a resize ever happens again. On a desktop
 *     window that sits at one size all evening, it never does.
 * Both are the shape "clean up later" without a reliable later. This is it.
 */
export function onViewGone(node, cleanup) {
  if (!node || !node.isConnected) return;   // never mounted; no later to wait for
  // Watch <body>, NOT the node's own parent. `#view` is a direct child of the
  // body and the router swaps it there, so this one target catches the exit no
  // matter how deep the caller's node sits — Stats hands us `#view` itself,
  // the Backlog hands us a div inside it. Asking the caller to know which
  // level mutates is the trap that produced both bugs above.
  const mo = new MutationObserver(() => {
    if (node.isConnected) return;
    mo.disconnect();
    cleanup();
  });
  mo.observe(document.body, { childList: true });
}

/**
 * Change the address bar WITHOUT navigating — for a view that switches something in
 * place and wants a reload or Back to land on it (the Store's tabs).
 *
 * A bare `history.replaceState` leaves `currentHash` naming the page as it was
 * OPENED, so the next navigation files the page it leaves under a hash that is no
 * longer on screen, and Back from there finds no scroll spot to restore (V2-19).
 * Views never call replaceState themselves; this is the one way.
 */
export function replaceHash(hash) {
  const clean = String(hash).replace(/^#?\/?/, "");
  history.replaceState(null, "", `#/${clean}`);
  if (currentHash !== null) currentHash = clean;
}

// Scroll restore: going BACK returns to the exact scroll
// spot, up to 3 pages deep; anything older starts fresh at the top. What counts
// as "back" is scroll-trail.js's job (pure, Node-tested): hashchange carries no
// direction, so it keeps a real back/forward history of its own.
const trail = makeScrollTrail(3);
let currentHash = null;            // the page actually ON SCREEN
let navSeq = 0;                    // the newest navigation asked for

// Re-pin the old spot once the view's data has painted. Late images and
// sections keep shifting the layout for a moment after the first paint
// (it only "puts me roughly at the same spot", as reported), so it re-applies
// for 900 ms — and stops the moment you scroll yourself, by ANY means: wheel,
// touch, a key (PageDown, arrows, Home/End) or a grab of the scrollbar. It used
// to listen for the first two only, so a keyboard scroll in that window was
// yanked back.
// `node` is the view this restore belongs to, captured when it was mounted:
// looking `#view` up here would find whichever page is on screen by then.
const SCROLL_INPUT = ["wheel", "touchstart", "pointerdown", "keydown"];
function restoreOrTop(node, viewPromise, y) {
  viewPromise.catch(() => {}).finally(() => {
    if (!node.isConnected) return;               // you moved on before the data landed
    if (y === null) { requestAnimationFrame(() => { node.scrollTop = 0; }); return; }
    let cancelled = false;
    const cancel = () => { cancelled = true; };
    const opts = { passive: true, capture: true };
    for (const type of SCROLL_INPUT) addEventListener(type, cancel, opts);
    const pin = () => { if (!cancelled && node.isConnected) node.scrollTop = y; };
    requestAnimationFrame(pin);
    for (const ms of [90, 220, 450, 900]) setTimeout(pin, ms);
    setTimeout(() => {
      for (const type of SCROLL_INPUT) removeEventListener(type, cancel, opts);
    }, 1000);
  });
}

// The pages that never build the sidebar themselves (see ensureSidebarNav) kept
// whatever highlight the PREVIOUS page set: open Wishlist from the Backlog and
// the sidebar still said BACKLOG, while the footer's own Wishlist link — static
// markup in index.html — never lit for anything. The footer is marked here, on
// every navigation; a page with a footer link, and the two with no link at all,
// also clear the stale one above. The game page is left alone on purpose: its
// highlight is where you came from. Views that do render the sidebar rebuild
// #nav afterwards and set their own.
const FOOTER = { wishlist: "wishlist", achievements: "achievements",
                 stats: "stats", wallpaper: "wallpaper", settings: "settings" };
const NO_LINK = new Set(["storage", "calendar"]);
function markSidebar(head) {
  const mine = FOOTER[head];
  for (const a of document.querySelectorAll("#sidebar-footer a.nav-item")) {
    a.classList.toggle("active", !!mine && a.getAttribute("href") === `#/${mine}`);
  }
  if (mine || NO_LINK.has(head)) clearNavActive();
}

export function navigate() {
  const hash = location.hash.replace(/^#\/?/, "");
  const [head, ...rest] = hash.split("/");
  const view = routes.get(head) ?? routes.get("");
  const seq = ++navSeq;
  const reduce = document.documentElement.getAttribute("data-reduce-motion") === "on";
  const np = navProgress();
  np.start();                                  // bar appears now, finishes when data lands

  // The swap itself. Under a view transition it does NOT run here: the browser
  // calls back after it has captured the old page, which is later than this
  // function returns — and when two navigations land in one frame, after the
  // second has already been asked for. Two consequences, both of which used to
  // go wrong (two hash changes in one frame left the FIRST page on screen under
  // the second's hash, and clicking the second again did nothing because the
  // hash had not changed):
  //   · it looks `#view` up NOW. Both calls had captured the SAME node; the first
  //     swap replaced it and the second then called .replaceWith() on a node
  //     that was no longer in the page.
  //   · it skips itself when a newer navigation exists — the newer one paints.
  // The scroll trail is read and written here too, so a page that was never
  // shown is never "left".
  let mounted = null;                          // { node, promise, y } once painted
  const swap = () => {
    if (seq !== navSeq) return;
    const old = document.getElementById("view");
    const y = trail.go(currentHash, old ? old.scrollTop : 0, hash);   // #view is the scroller
    currentHash = hash;
    markSidebar(head);
    mounted = { ...renderInto(old, view, rest), y };
  };
  const settle = () => {
    if (!mounted) { np.done(); return; }       // superseded: its start() still needs a done()
    mounted.promise.catch(() => {}).finally(() => {
      np.done();
      // "the view on screen has its data" — the start-up screen waits for the
      // first one of these (boot-splash.js). An event rather than a return
      // value because the view-transition path below returns long before the
      // view has rendered, so there is no promise here for a caller to await.
      document.dispatchEvent(new CustomEvent("orbit:view-ready"));
      paintRunningCards();     // fresh cards, so the running game glows at once
      // Wishlist/Storage/Settings/Calendar/the game page never build a sidebar
      // of their own — opening one of them first left it blank (round 7).
      // No-op once a view has filled it.
      ensureSidebarNav().catch(() => {});
    });
    restoreOrTop(mounted.node, mounted.promise, mounted.y);
  };

  // Native cross-fade/morph when the engine supports it (Chromium/WebView2);
  // otherwise a CSS fade-rise. Both are skipped entirely under reduce-motion.
  if (!reduce && document.startViewTransition) {
    // A view that paints after an async fetch can trip the spec's "DOM update"
    // timeout, which REJECTS the transition's ready/finished promises. Those
    // rejections are benign (the page still renders), but uncaught they surface
    // as "Uncaught (in promise) TimeoutError" on every such navigation. Swallow
    // all three transition promises so navigation never logs a phantom error.
    // The callback runs the swap but returns nothing (never the view promise),
    // so the transition resolves immediately and never awaits the async view.
    const vt = document.startViewTransition(() => { swap(); });
    vt.ready.catch(() => {});
    vt.updateCallbackDone.catch(() => {}).finally(settle);
    vt.finished.catch(() => {});
    return;
  }
  swap();
  settle();
  if (reduce || !mounted) return;
  mounted.node.classList.remove("view-enter");
  void mounted.node.offsetWidth;  // force reflow so the animation restarts
  mounted.node.classList.add("view-enter");
}

export function start() {
  window.addEventListener("hashchange", navigate);
  navigate();
}
