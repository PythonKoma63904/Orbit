// The rich hover card — orbit's ONE popover that carries more than a line.
//
// **Why this is a second component and not a bigger `[data-tip]`** (round 13;
// see also docs/web-ui.md, because "one implementation per concept" is the
// house law and a second one has to justify itself):
//
//   `[data-tip]` is a CSS `::after` with `content: attr(data-tip)`. It can
//   show ONE line of plain text and nothing else — no second line, no date,
//   no markup — and that is exactly right for the ~70 callers it already has
//   ("Play", "Favorite", "Back to where you were", "Add to wishlist").
//   Growing it into an element popover would mean migrating every one of
//   those, i.e. repainting every button in the app, and paying a JS node per
//   label to gain nothing. So the split is by JOB, not by surface:
//     · one line of text  → `[data-tip]`
//     · more than a line  → this
//   There is no third. Anything that wants a title plus detail comes here,
//   whatever screen it is on.
//
// The card is a SINGLETON appended to <body>: one node for the whole app, not
// one per tile — a 641-achievement grid would otherwise build 641 popovers.
import { esc } from "./text.js";

// The same hover-HOLD as [data-tip]. Long enough that crossing a grid on the
// way somewhere else shows nothing; short enough not to be the Windows
// tooltip's ~1s, which is what "hovering takes too long" was about.
const DWELL = 400;

let card = null;
let anchor = null;
let timer = 0;
// root → (selector → build). Keeps `attachHoverCard` idempotent across the
// re-renders a view does, without holding a strong reference to a dead node.
const ATTACHED = new WeakMap();

function node() {
  if (!card) {
    card = document.createElement("div");
    card.className = "hcard";
    card.hidden = true;
    document.body.appendChild(card);
  }
  return card;
}

// Which (root, selector) pair the visible-or-pending card belongs to. One
// singleton card serves every caller, so without this the LAST attachment to
// see a pointerout cancels a card another one just scheduled.
let owner = null;

function hide() {
  clearTimeout(timer);
  timer = 0;
  anchor = null;
  owner = null;
  if (card) card.hidden = true;
}

// Above the anchor by preference: the pointer is under a small tile, and a
// card below it would sit on the cursor. Falls to below when there is no room,
// and is clamped so it can never leave the window on either side.
function place(a) {
  const c = node();
  const r = a.getBoundingClientRect();
  const box = c.getBoundingClientRect();
  const GAP = 10;
  const EDGE = 8;
  let top = r.top - box.height - GAP;
  if (top < EDGE) top = r.bottom + GAP;
  let left = r.left + r.width / 2 - box.width / 2;
  left = Math.max(EDGE, Math.min(left, window.innerWidth - box.width - EDGE));
  c.style.top = `${Math.round(top)}px`;
  c.style.left = `${Math.round(left)}px`;
}

function open(a, build) {
  // The grid can be re-rendered under an open card (a hand tick repaints the
  // whole list); an orphaned anchor has no position worth reading.
  if (!a.isConnected) return hide();
  const html = build(a);
  if (!html) return hide();
  const c = node();
  c.innerHTML = html;
  c.hidden = false;          // must be laid out before it can be measured
  place(a);
  anchor = a;
}

/**
 * Give every `selector` inside `root` a rich hover card.
 *
 * `build(el)` returns the card's inner HTML — the caller escapes its own
 * values with esc(), the same contract as every other template in the app —
 * or "" for an element that should not get a card.
 *
 * Listeners live on `root`, so they die with the view (`#view` is replaced per
 * route). The three global escape hatches below are registered once for the
 * whole app.
 */
export function attachHoverCard(root, selector, build) {
  // Idempotent: views re-render, and `update()` calling this on the same grid
  // every time would stack a listener per repaint. One attach per (root,
  // selector) pair — the newest `build` wins, since a re-render may close over
  // fresher data.
  //
  // A WeakMap, not `dataset`: a DOMStringMap key must be a valid `data-*`
  // name, so `root.dataset["hc:[data-tip]"] = "1"` THROWS — which blanked the
  // game page the first time this guard was written.
  let mounted = ATTACHED.get(root);
  if (!mounted) ATTACHED.set(root, mounted = new Map());
  if (mounted.has(selector)) {
    mounted.set(selector, build);          // newer data, same listeners
    return;
  }
  mounted.set(selector, build);
  const enter = (ev, instant) => {
    const a = ev.target.closest?.(selector);
    if (!a || !root.contains(a) || a === anchor) return;
    clearTimeout(timer);
    // Already showing one? Swap straight over. Serving the dwell again on
    // every tile makes scanning a grid feel broken rather than careful.
    const fn = ATTACHED.get(root)?.get(selector) || build;
    owner = { root, selector };
    if (instant || (card && !card.hidden)) open(a, fn);
    else timer = setTimeout(() => open(a, fn), DWELL);
  };
  root.addEventListener("pointerover", (ev) => enter(ev, false));
  root.addEventListener("pointerout", (ev) => {
    // ONLY the attachment that owns the card may take it away.
    //
    // `attachTipCard(document.body)` routes every [data-tip] through this same
    // singleton, so its pointerout fires for movement anywhere on the page.
    // Without this guard it saw the pointer leave some non-[data-tip] element,
    // called hide(), and hide() cleared the timer a DIFFERENT root had just
    // set — so a card scheduled on the library wall or the Backlog could never
    // survive its own dwell. It was reported twice (wanted on the Backlog,
    // and "doesn't work at all"); it looked fine in tests because a
    // synthetic pointerover generates no pointerout at all.
    if (owner && (owner.root !== root || owner.selector !== selector)) return;
    const to = ev.relatedTarget;
    if (!to || !root.contains(to) || !to.closest?.(selector)) hide();
  });
  // Keyboard reaches it too, like [data-tip]'s :focus-visible — and a
  // deliberate Tab should not have to sit out a dwell meant for a stray mouse.
  root.addEventListener("focusin", (ev) => enter(ev, true));
  root.addEventListener("focusout", hide);
}

// A card is pinned to a viewport position, so anything that moves the page
// under it must close it rather than let it drift.
//
// A PENDING one is deliberately left alone: `place()` reads a fresh rect at
// show time, so a page that settles under the pointer during the dwell — a
// lazy image landing, a reveal animation, the user's own scroll to the row
// they want — must not eat the card they are waiting for. Cancelling on any scroll made the
// card unreachable for every row below the fold in the first CDP drive.
addEventListener("scroll", () => { if (card && !card.hidden) hide(); }, true);
addEventListener("hashchange", hide);
addEventListener("keydown", (ev) => { if (ev.key === "Escape") hide(); });

/** Build a card body from a title, a body line and any number of meta rows.
 *  Shared so a second caller can't invent a second layout. Values are escaped
 *  here; `rows` carry their own icon markup.
 *
 *  `extra` is trailing raw markup for the one thing a text row cannot be — a
 *  PICTURE (the wishlist's price sparkline). It is appended last so it can
 *  never break the title/desc/meta stack above it, and the caller escapes its
 *  own values, the same contract as `rows[].icon` and every other template in
 *  the app. It exists here rather than as a second hover component because
 *  this file is the only place allowed to build one
 *  (`test_the_rich_hover_card_is_built_in_one_place`), and "the second one is
 *  a decision, the third one is drift". */
export function hoverCardHTML({ title, body, bodyMuted = false, rows = [],
                               extra = "" }) {
  return `<div class="hcard-title">${esc(title ?? "")}</div>`
    + (body ? `<div class="hcard-desc${bodyMuted ? " muted" : ""}">${esc(body)}</div>` : "")
    + (rows.length
      ? `<div class="hcard-meta">${rows.map(
        (r) => `<div class="hcard-row">${r.icon}<span>${esc(r.text)}</span></div>`)
        .join("")}</div>`
      : "")
    + (extra || "");
}

/**
 * Route every `[data-tip]` inside `root` through this card instead of its own
 * CSS `::after`.
 *
 * Why it exists (round 16): a `::after` is a child of its element, so ANY
 * ancestor with `overflow: hidden` clips it — and `.poster` is `overflow:
 * hidden` for its rounded corners. Every tooltip on a library cover was being
 * sliced at the card's edge; the heart's hover text was reported cut off, and
 * the crop shows "Favorit" + a cut 'e'.
 *
 * This is NOT a third hover surface. It is the same singleton, rendered as a
 * plain one-liner, for the places `[data-tip]` physically cannot work. The
 * markup does not change — every `data-tip` stays exactly where it is — so
 * there is one place to write a label and one component that shows it.
 */
export function attachTipCard(root) {
  attachHoverCard(root, "[data-tip]", (el) => {
    const text = el.dataset.tip;
    return text ? `<div class="hcard-title hcard-line">${esc(text)}</div>` : "";
  });
}
