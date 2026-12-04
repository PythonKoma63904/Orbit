// The router's "where was I?" memory, as pure logic (no DOM, no timers) so a
// Node test can pin it down. router.js wires it to `#view`'s scrollTop.
//
// The rule: going BACK returns to the exact scroll spot, up
// to three pages deep; anything older starts fresh at the top.
//
// It is a real back/forward history, because that is the thing the rule is
// about. The first version kept ONE list of pages left behind and restored
// whichever of the last three matched the hash being opened — so a plain link
// to a page you had left two pages earlier (Settings → Library) also dropped
// you halfway down it, which nobody asked for and the comment above it denied.
// Now only the page directly behind (back) or directly ahead (forward) counts.
export function makeScrollTrail(max = 3) {
  let back = [];            // [{hash, y}] pages behind us, newest last
  let ahead = [];           // [{hash, y}] pages we backed out of, newest last

  return {
    /**
     * Move from page `from` (scrolled to `y`) to page `to`.
     * Returns the scroll spot to restore on `to`, or null for "start at top".
     */
    go(from, y, to) {
      if (from === null) return null;                    // first page of the session
      const here = { hash: from, y };
      if (back.length && back[back.length - 1].hash === to) {        // BACK
        const spot = back.pop();
        ahead.push(here);
        return spot.y;
      }
      if (ahead.length && ahead[ahead.length - 1].hash === to) {     // FORWARD
        const spot = ahead.pop();
        back.push(here);
        return spot.y;
      }
      back.push(here);                                   // somewhere new
      if (back.length > max) back.shift();
      ahead = [];                                        // …which ends any forward trail
      return null;
    },
  };
}
