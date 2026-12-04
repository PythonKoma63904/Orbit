// One scroll treatment for every card shelf in the app.
//
// Round 7 found three: Home's shelves, the couch rows and "More like this" hid
// the scrollbar and paged with hover arrows; Backlog's four rows and the game
// page's filmstrip showed a fat 10px native bar with no arrows and no fade —
// two of those 600px apart on the SAME page. This is the one implementation:
// hover arrows that hide at each end, plus the `.overflowing` class the CSS
// fade hangs off.
//
// Home built this inline and measured ONCE in a requestAnimationFrame, so a
// shelf whose cards arrive from a later fetch kept the empty shelf's verdict —
// no fade, no arrow, looked like it ended there. Here the state is re-read on
// resize and whenever the strip's contents change.
import { icon } from "./icons.js";

const ARROWS = `
  <button class="strip-nav prev" aria-label="Scroll left" hidden>
    ${icon("chevronLeft", { size: 24 })}</button>
  <button class="strip-nav next" aria-label="Scroll right" hidden>
    ${icon("chevronRight", { size: 24 })}</button>`;

/**
 * Wire a horizontal shelf. `strip` is the scroller; its parent becomes the
 * positioning context for the arrows (one is created if the caller didn't
 * supply `.strip-nav` buttons already). Safe to call twice on the same strip.
 *
 * `fitShort` opts a shelf into filling its row when it has FEWER cards than
 * fit — see `fit()`. It is opt-in and not the default because it changes an
 * approved screen: measured on Home, a one-card deals strip went 300 → 600px
 * and four mini-posters went 140 → 280. Only surfaces whose shelves are
 * routinely short (the Backlog: 4 quick wins, 2 co-op games) want it.
 */
export function attachStripNav(strip, { fitShort = false } = {}) {
  if (!strip || strip.dataset.stripNav === "on") return;
  strip.dataset.stripNav = "on";
  const wrap = strip.parentElement;
  if (!wrap) return;
  wrap.classList.add("strip-wrap");
  let prev = wrap.querySelector(":scope > .strip-nav.prev");
  let next = wrap.querySelector(":scope > .strip-nav.next");
  if (!prev || !next) {
    wrap.insertAdjacentHTML("beforeend", ARROWS);
    prev = wrap.querySelector(":scope > .strip-nav.prev");
    next = wrap.querySelector(":scope > .strip-nav.next");
  }

  // ---- fit whole cards (round 9) ---------------------------------------
  // A shelf used to lay out fixed-width cards and let the last one fall off
  // the edge, so every row ended in a sliced cover and the rows didn't even
  // agree with each other about where they stopped. Now the shelf works out
  // how many cards fit its current width and stretches them a few pixels so a
  // whole number fills it exactly. The natural size stays the minimum, so
  // cards only ever grow, never shrink below their design size.
  const natural = () => {
    if (!strip.dataset.natW) {
      const cs = getComputedStyle(strip);
      strip.dataset.natW = parseFloat(cs.gridAutoColumns) || 0;
      // Backlog's row sizes itself off its cards (cover + a caption), so it
      // declares no row track — take the cover's own height instead. Read
      // once, before anything has been stretched.
      const art = strip.querySelector(".bl-art");
      strip.dataset.natH = parseFloat(cs.gridTemplateRows)
        || (art ? Math.round(art.getBoundingClientRect().height) : 0);
      // The DESIGNED gap, cached with the rest. `fit()` below widens the gap to
      // absorb leftover width, so re-reading `columnGap` on a later pass would
      // measure the widened one and widen it again — the same compounding trap
      // the natural width is cached to avoid.
      strip.dataset.natGap = parseFloat(cs.columnGap) || 0;
    }
    return [+strip.dataset.natW, +strip.dataset.natH, +strip.dataset.natGap];
  };
  const fit = () => {
    const [natW, natH, gap] = natural();
    if (!natW) return;
    const cs = getComputedStyle(strip);
    const avail = strip.clientWidth - (parseFloat(cs.paddingLeft) || 0)
                                    - (parseFloat(cs.paddingRight) || 0);
    if (avail <= 0) return;
    const n = Math.max(1, Math.floor((avail + gap) / (natW + gap)));
    const count = strip.children.length;
    // A shelf with FEWER cards than fit is the other half of rule 7, and it is
    // the one that was reported: "Quick wins · under ~6h showed 5 cards in a
    // 13-wide row", five covers stranded beside 1200px of nothing. Fit the
    // cards it actually has — but never blow a cover up past twice its design
    // size, or two leftovers become a pair of billboards. That is `fitShort`,
    // opt-in, and it keeps its 2x ceiling.
    const short = fitShort && count > 0 && count < n;

    // A FULL shelf is a different problem with the opposite answer. Dividing the
    // leftover width among the cards makes every card bigger than the size the
    // user chose — and worse, the FEWER columns fit, the more each one grows:
    // measured on Home, `.wide-card` (320x180 by design) came out 365px at 2560,
    // 395px at 1920 and 485px at 1280. A narrower window producing BIGGER cards
    // is backwards, and it is exactly what the no-stretching-track rule forbids — that rule was
    // written when a stretching track pushed 180px covers to 206px, i.e. this
    // same 1.14x, and its ruling is "put the slack in the GAPS".
    //
    // So a full shelf keeps its cards at their design size and the leftover
    // widens the gaps instead, up to twice the designed gap; anything past that
    // stays as trailing space, which is the honest "there is more, scroll me"
    // hint a shelf of 16 cards should give anyway (round 23).
    // A single-column shelf has no gaps to put anything in, so there the card
    // itself must fill the width or a fraction of the next one shows. That is
    // the one case where a full shelf still stretches (window under ~950px).
    const cols = short ? count : n;
    const w = short || cols === 1
      ? Math.min(Math.floor((avail - (cols - 1) * gap) / cols), natW * 2)
      : natW;
    if (w < natW) return;               // narrower than one card: leave it
    strip.style.setProperty("--fit-w", `${w}px`);
    if (natH) {
      strip.style.setProperty("--fit-h",
                              `${Math.round(natH * (w / natW))}px`);
    }
    if (!short && cols > 1) {
      // The gap absorbs ALL of it, so `cols` cards plus their gaps fill the
      // shelf exactly and no fraction of a card is ever on screen — the same
      // contract `#grid` already keeps for the library wall.
      //
      // THE GAP IS CAPPED (reported with a screenshot). Round 23 gave
      // the gap the WHOLE remainder so no fraction of a card could ever show.
      // That is fine across four columns and grotesque across two: `extra` is
      // `slack / (cols - 1)`, so a row that fits two cards puts every spare
      // pixel into the ONE gap between them — a reported Home row had a ~500px
      // hole down the middle.
      //
      // Round 23 recorded this as a call still to make and named the alternative:
      // cap the gap and accept a partial card at the right edge as the honest
      // "there is more, scroll me" hint. That call is now made. So the gap grows
      // to at most twice its design value and the rest stays as trailing space.
      const slack = avail - cols * w - (cols - 1) * gap;
      const extra = Math.max(0, Math.min(gap, slack / (cols - 1)));
      strip.style.setProperty("--fit-gap", `${+(gap + extra).toFixed(2)}px`);
    } else {
      strip.style.removeProperty("--fit-gap");
    }
    strip.classList.add("fitted");
  };

  // Page by a whole number of cards, not 80% of the width — otherwise the
  // shelf lands mid-card and undoes the fitting above (round 9).
  const page = () => {
    const cs = getComputedStyle(strip);
    const gap = parseFloat(cs.columnGap) || 0;
    const w = strip.children[0]
      ? strip.children[0].getBoundingClientRect().width : 0;
    if (!w) return Math.max(240, strip.clientWidth * 0.8);
    const avail = strip.clientWidth - (parseFloat(cs.paddingLeft) || 0)
                                    - (parseFloat(cs.paddingRight) || 0);
    const n = Math.max(1, Math.round((avail + gap) / (w + gap)));
    return n * (w + gap);
  };
  prev.addEventListener("click", () => strip.scrollBy({ left: -page(), behavior: "smooth" }));
  next.addEventListener("click", () => strip.scrollBy({ left: page(), behavior: "smooth" }));

  // Sideways wheel/trackpad scrolling is off (round 9 feedback): "its used to
  // scroll down, and would only be inconvenient". The arrows page the shelf.
  strip.addEventListener("wheel", (ev) => {
    if (Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) ev.preventDefault();
  }, { passive: false });

  const update = () => {
    fit();
    const overflows = strip.scrollWidth > strip.clientWidth + 2;
    // only fade/arrow a shelf that actually has more to show, so a short one
    // doesn't put a fade over its own last card
    strip.classList.toggle("overflowing", overflows);
    prev.hidden = !overflows || strip.scrollLeft <= 2;
    next.hidden = !overflows
      || strip.scrollLeft + strip.clientWidth >= strip.scrollWidth - 2;
  };
  strip.addEventListener("scroll", update, { passive: true });
  requestAnimationFrame(update);
  // cards that land later (a lazy shelf, a filter, an art load) must re-decide
  if ("ResizeObserver" in window) {
    // Next frame, not inside the callback: `fit()` resizes the cards, which
    // resizes the strip this observer watches, and a size change made INSIDE
    // the callback is the "ResizeObserver loop completed with undelivered
    // notifications" error — at a column-count boundary under 125% display
    // scaling it fired on every few pixels of a window drag (QA r30, P01).
    let queued = false;
    const ro = new ResizeObserver(() => {
      if (!strip.isConnected) { ro.disconnect(); return; }
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; update(); });
    });
    ro.observe(strip);
  }
  if ("MutationObserver" in window) {
    const mo = new MutationObserver(() => {
      if (!strip.isConnected) { mo.disconnect(); return; }
      update();
    });
    mo.observe(strip, { childList: true });
  }
  return update;
}

/** Wire every shelf inside `root` that isn't wired yet. */
export function attachStripNavAll(root, selector) {
  // NOT `.forEach(attachStripNav)` — forEach passes (el, index, array), so the
  // index lands where attachStripNav's options object goes. It destructures to
  // the right defaults today, which is why this survived; the next option added
  // would have been silently ignored on every shelf wired through here.
  root.querySelectorAll(selector).forEach((el) => attachStripNav(el));
}
