// Scroll-reveal: elements fade + rise into view as you scroll to them, lightly
// staggered so a group "pops in" one after another. Brings the Stats-style
// cinematic feel to the rest of the app.
//
// SAFE BY DESIGN: the hiding is added by JS (the `.reveal-armed` class), so if
// this code never runs the content shows normally — it can't blank a page. It
// no-ops under reduced motion and where IntersectionObserver is missing, reveals
// in-view elements immediately (standard IO initial-intersection), and a long
// safety timer force-reveals anything left so nothing can stay invisible.
import { motionReduced } from "./theme.js";

export function revealOnScroll(elements, { stagger = 60, gap = 18 } = {}) {
  const els = [...(elements || [])].filter(Boolean);
  if (!els.length || motionReduced() || !("IntersectionObserver" in window)) return;
  els.forEach((el, i) => {
    el.classList.add("reveal-armed");
    el.style.setProperty("--reveal-delay", `${Math.min(i, 6) * stagger}ms`);
    el.style.setProperty("--reveal-gap", `${gap}px`);
  });
  const io = new IntersectionObserver((entries, obs) => {
    for (const e of entries) {
      if (e.isIntersecting) { e.target.classList.add("reveal-in"); obs.unobserve(e.target); }
    }
  }, { rootMargin: "0px 0px -7% 0px", threshold: 0.04 });
  els.forEach((el) => io.observe(el));
  // belt-and-braces: never leave content hidden if the observer somehow misses
  setTimeout(() => { els.forEach((el) => el.classList.add("reveal-in")); io.disconnect(); }, 10000);
}
