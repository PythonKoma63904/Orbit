// Pure helpers for the sidebar's static frame + collapsible folders (no DOM) —
// Node-tested (nav-folders.test.mjs). nav.js owns the DOM; the open/closed math,
// the active->folder mapping, and the always-show-frame logic live here so they
// stay unit-testable (like home-order.js / pick.js).

// The collapsible groups, in the fixed order they appear under the frame.
// "folders" = the user's own sources (linked folders + manual adds) — split
// out of Launchers per the feedback round ("my manual imported games and
// folders are being counted as launchers???"). "hidden" gives the Hidden row
// its own category at the bottom instead of floating uncategorised.
export const FOLDER_ORDER =
  ["launchers", "folders", "collections", "tags", "saved_views", "hidden"];

// Which folder (if any) owns the currently-active view, so it can auto-open.
// active.kind is set by renderSidebarNav (provider|collection|tag|smart|...).
// `isMine(providerId)` (optional) says a provider row lives under "My folders"
// instead of Launchers — passed in so this module keeps zero imports.
export function folderForActive(active, isMine = null) {
  switch (active?.kind) {
    case "provider":   return isMine && isMine(active.id) ? "folders" : "launchers";
    case "collection": return "collections";
    case "tag":        return "tags";
    case "hidden":     return "hidden";
    default:           return null;   // home/all/installed/backlog/favorite/saved view
  }
}

// A folder is shown open when it is in the saved-open list.
export function isOpen(savedList, id) {
  return Array.isArray(savedList) && savedList.includes(id);
}

// Return a NEW saved-open list with `id` set open/closed (caller persists it).
// Never mutates the input; de-dupes.
export function setOpen(savedList, id, shouldOpen) {
  const list = (Array.isArray(savedList) ? savedList : []).filter((x) => x !== id);
  if (shouldOpen) list.push(id);
  return list;
}

// On a real navigation (the active view's folder differs from the one we last
// auto-opened), open that folder ONCE by seeding it into the saved list — so the
// highlighted row is visible, yet the user can still collapse it and have it stay
// collapsed across the library's 2 s poll re-renders ("remembered"). Returns the
// SAME list reference when nothing changes; a NEW seeded list when it opens one.
export function autoOpen(savedList, activeFolder, lastActiveFolder) {
  const list = Array.isArray(savedList) ? savedList : [];
  if (activeFolder && activeFolder !== lastActiveFolder && !list.includes(activeFolder))
    return setOpen(list, activeFolder, true);
  return list;
}

// The static frame rows, always in this order, always present. A row at 0 still
// renders (empty:true -> dimmed in place). Favorites/Backlog honour the
// Settings -> Sidebar toggles (an absent pref counts as on); the rest are
// unconditional. Each row carries the icon name + filter kind nav.js wires up.
// Store and Backlog route to their own pages (nav.js maps those kinds to a
// hash); `backlogCount` / `finishedCount` are caller-computed (backlog-derive
// stays out of this module so it keeps zero imports for the data:-URL test
// loader), each falling back to a plain status count when not given.
export function frameItems({ games, navPrefs = {}, backlogCount = null,
                             finishedCount = null }) {
  const count = (pred) => games.filter(pred).length;
  const fav = count((g) => g.favorite);
  const inst = count((g) => g.installed);
  const back = backlogCount ?? count(
    (g) => g.completion_status === "plan" || g.completion_status === "playing");
  // the fallback spells out what backlog-derive's FINISHED_STATUSES holds, for
  // the same reason `back`'s does: this module imports nothing. `abandoned` is
  // deliberately not in it — the pile lets it go, this wall does not take it.
  const done = finishedCount ?? count(
    (g) => g.completion_status === "beaten" || g.completion_status === "completed");
  const rows = [];
  // Home is a page like any other and it has to be possible to switch it off
  // (idea-no-home): some people live on the wall and never want a start screen.
  // When it goes, the brand mark and the start page both fall back to the
  // library — see applyNav() in theme.js and the boot block in app.js, because
  // a hidden Home you can still be dropped onto is worse than no switch.
  if (navPrefs.home !== false)
    rows.push({ kind: "home", label: "Home", icon: "home", count: null, empty: false });
  // Store is the one page that shows things you do NOT own, and it was the
  // only frame row with no switch. Hiding it hides the destination, not the
  // deals/free-game alerts — those still collect under the bell.
  if (navPrefs.store !== false)
    rows.push({ kind: "store", label: "Store", icon: "tag", count: null, empty: false });
  rows.push({ kind: "all", label: "All games", icon: "library",
              count: games.length, empty: games.length === 0 });
  if (navPrefs.favorites !== false)
    rows.push({ kind: "favorite", label: "Favorites", icon: "heart", count: fav, empty: fav === 0 });
  rows.push({ kind: "installed", label: "Installed", icon: "check", count: inst, empty: inst === 0 });
  if (navPrefs.backlog !== false)
    rows.push({ kind: "backlog", label: "Backlog", icon: "layers", count: back, empty: back === 0 });
  // The far end of the same shelf (w3-whats-left). The Backlog is what you have
  // not finished; this is what you have, and it had no place anywhere in the app
  // — the `completion` facet could express it and nothing ever pointed at it.
  if (navPrefs.finished !== false)
    rows.push({ kind: "finished", label: "Finished", icon: "trophy", count: done, empty: done === 0 });
  return rows;
}
