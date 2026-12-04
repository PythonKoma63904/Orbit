// A slim top progress bar for navigation + async view loads (YouTube/GitHub
// style). The router calls start() when a view begins rendering and done() when
// its data has landed. Reference-counted so overlapping loads don't end the bar
// early. Driven via a single bar element; unit-tested with a fake element.

export function createNavProgress(bar) {
  let active = 0;
  let hideTimer = null;
  return {
    start() {
      clearTimeout(hideTimer);
      active += 1;
      if (active > 1) return;          // already running — keep trickling
      bar.classList.add("on");
      bar.style.width = "8%";
      // trickle toward ~75% so the bar feels alive before done() lands
      if (typeof requestAnimationFrame === "function") {
        requestAnimationFrame(() => {
          if (bar.classList.contains("on")) bar.style.width = "75%";
        });
      }
    },
    done() {
      if (active > 0) active -= 1;
      if (active > 0) return;           // other loads still running
      bar.style.width = "100%";
      hideTimer = setTimeout(() => {
        bar.classList.remove("on");
        bar.style.width = "0%";
      }, 260);
    },
    get active() { return active; },
  };
}
