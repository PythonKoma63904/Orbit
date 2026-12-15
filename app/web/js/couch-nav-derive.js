// Every place couch can take the user, in ONE list: the three shells
// only decide where the way around lives — Rail's rail + panel, Bands' five
// groups, Guide's Everything drawer and tab ring are projections of
// `destinations()`, and the Node guard holds them to the same ids, so no
// shell can lose a page. Pure. Node suite: tests/js/couch-nav-derive.test.mjs.
//
// A destination: { id, kind, source?, label, icon, section, group, count,
//                  badge, line, rail }
//   id       what `window.__couch.go(id)` and the shells' focus remember:
//            a page is its kind ("stats"); a wall is "wall:<source>" with
//            source all | favorites | installed | finished | hidden |
//            provider:<id> | collection:<key> | tag:<id> | view:<id>
//   kind     the stage kind its page registers (`stack.tab({kind, source})`)
//   section  the desktop sidebar's section — Rail's panel, Guide's drawer
//   group    Play · Library · Store · You · System — Bands' bar
//   count    the number the sidebar shows (null where it shows none)
//   badge    something new: a number, or true for a dot
//   line     Guide's live line under the name (null for none)
//   rail     pinned on Rail's icon rail (hidden from the sidebar → not)
import { frameItems } from "./nav-folders.js";

export const SECTIONS = [
  { id: "main", label: null }, { id: "launchers", label: "Launchers" },
  { id: "folders", label: "My folders" }, { id: "collections", label: "Collections" },
  { id: "tags", label: "Tags" }, { id: "saved_views", label: "Saved views" },
  { id: "hidden", label: "Hidden" }, { id: "pages", label: null }, { id: "more", label: "More" }];

export const GROUPS = [
  { id: "play", label: "Play" }, { id: "library", label: "Library" },
  { id: "store", label: "Store" }, { id: "you", label: "You" }, { id: "system", label: "System" }];

const games = (n) => (n === 1 ? "1 game" : `${n} games`);

// The pages that are places of their own: a place whose kind is one of these
// opens that screen (settings, notifications, what's new, and the five shelf
// pages). Rail, Guide and Bands read this one list.
export const SHELF_KINDS = new Set(["discover", "backlog", "calendar", "storage", "wallpaper"]);
export const SCREEN_PLACES = new Set(["settings", "notifications", "whatsnew", ...SHELF_KINDS]);

// The desktop frame rows (nav-folders) → couch places.
const FRAME = {
  home: { id: "home", kind: "home", group: "play", pref: "home" },
  store: { id: "store", kind: "store", group: "store", pref: "store" },
  all: { id: "wall:all", kind: "wall", source: "all", group: "library" },
  favorite: { id: "wall:favorites", kind: "wall", source: "favorites", group: "library", pref: "favorites" },
  installed: { id: "wall:installed", kind: "wall", source: "installed", group: "library" },
  backlog: { id: "backlog", kind: "backlog", group: "play", pref: "backlog" },
  finished: { id: "wall:finished", kind: "wall", source: "finished", group: "library", pref: "finished" },
};

// The sidebar footer's pages, then the pages the sidebar reaches some other
// way (Home's links, the bell, the version pill, Y).
const PAGES = [
  ["wishlist", "Wishlist", "heart", "store", "pages", "wishlist"],
  ["achievements", "Achievements", "trophy", "you", "pages"],
  ["stats", "Stats", "stats", "you", "pages", "stats"],
  ["wallpaper", "Wallpaper", "monitor", "you", "pages"],
  ["settings", "Settings", "settings", "system", "pages"],
  ["discover", "Discover", "dice", "play", "more"],
  ["calendar", "Calendar", "calendar", "store", "more"],
  ["storage", "Storage", "folder", "you", "more"],
  ["notifications", "Notifications", "bell", "system", "more"],
  ["whatsnew", "What's new", "rocket", "system", "more"],
  ["search", "Search", "search", "play", "more"],
];

/**
 * @param {object} d
 *   games        the visible library rows (hidden ones are not in it)
 *   hiddenCount  how many games are hidden (the Hidden place shows only then)
 *   collections  [{key, name, count}] — "user:<id>" and the smart/franchise keys
 *   tags         [{id, name, count}]
 *   views        [{id, name}] — saved views
 *   wishlist     wishlist rows (a cut price counts as on sale)
 *   notices      unread notices (the bell)
 *   update       an orbit update is ready
 *   navPrefs     display.nav — what the user hid from the sidebar leaves Rail's
 *                icon rail, never couch: every place stays reachable
 *   providerLabel, isMine  labels.js providerLabel / isCustomSource
 */
export function destinations({ games: rows = [], hiddenCount = 0, collections = [], tags = [],
  views = [], wishlist = [], notices = 0, update = false, navPrefs = {},
  providerLabel = (id) => id, isMine = () => false } = {}) {
  const out = [];
  const add = (x) => out.push({ count: null, badge: null, line: null, rail: false, ...x });

  for (const f of frameItems({ games: rows, navPrefs: {} })) {
    const m = FRAME[f.kind];
    const { pref, ...place } = m;
    add({ ...place, label: f.label, icon: f.icon, section: "main", count: f.count,
          rail: !pref || navPrefs[pref] !== false,
          line: f.count == null ? null
            : f.kind === "backlog" ? `${f.count} in the pile` : games(f.count) });
  }

  // Recently added: the whole library, newest first (a wall, not a page — the
  // same source every shell reads from couch-library-derive wallSpec).
  add({ id: "wall:recent", kind: "wall", source: "recent", label: "Recently added",
        icon: "sparkles", group: "library", section: "more", count: null });

  const perStore = new Map();
  for (const g of rows) for (const p of g._providers ?? [g.provider]) {
    if (p) perStore.set(p, (perStore.get(p) || 0) + 1);
  }
  [...perStore].map(([p, n]) => ({ p, n, label: providerLabel(p) }))
    .sort((a, b) => a.label.localeCompare(b.label))
    .forEach(({ p, n, label }) => add({ id: `wall:provider:${p}`, kind: "wall",
      source: `provider:${p}`, label, icon: "gamepad", group: "library",
      section: isMine(p) ? "folders" : "launchers", count: n, line: games(n) }));

  add({ id: "collections", kind: "collections", label: "Collections", icon: "layers",
        group: "library", section: "collections", count: collections.length,
        rail: navPrefs.collections !== false });
  for (const c of collections)
    add({ id: `wall:collection:${c.key}`, kind: "wall", source: `collection:${c.key}`,
          label: c.name, icon: "bookmark", group: "library", section: "collections",
          count: c.count ?? null, line: c.count == null ? null : games(c.count) });
  for (const t of tags)
    add({ id: `wall:tag:${t.id}`, kind: "wall", source: `tag:${t.id}`, label: t.name,
          icon: "tag", group: "library", section: "tags", count: t.count ?? null,
          line: t.count == null ? null : games(t.count) });
  for (const v of views)
    add({ id: `wall:view:${v.id}`, kind: "wall", source: `view:${v.id}`, label: v.name,
          icon: "filter", group: "library", section: "saved_views" });
  if (hiddenCount > 0)
    add({ id: "wall:hidden", kind: "wall", source: "hidden", label: "Hidden games", icon: "eyeOff",
          group: "library", section: "hidden", count: hiddenCount, line: games(hiddenCount) });

  const onSale = wishlist.filter((w) => Number(w.last_price_cut) > 0).length;
  for (const [id, label, icon, group, section, pref] of PAGES) {
    const x = { id, kind: id, label, icon, group, section, rail: section === "pages"
      && (!pref || navPrefs[pref] !== false) };
    if (id === "wishlist") Object.assign(x, { count: wishlist.length,
      line: onSale ? `${onSale} on sale` : games(wishlist.length) });
    if (id === "notifications") Object.assign(x, { badge: notices > 0 ? notices : null,
      line: notices > 0 ? `${notices} new` : "All caught up" });
    if (id === "whatsnew" && update) Object.assign(x, { badge: true, line: "An update is ready" });
    if (id === "search") x.rail = true;
    add(x);
  }
  return out;
}

const bySection = (dests) => SECTIONS
  .map((s) => ({ ...s, items: dests.filter((d) => d.section === s.id) }))
  .filter((s) => s.items.length);

/** Rail: the icon rail (pinned places) and the labelled panel (all of them). */
export function railItems(dests) {
  return { rail: dests.filter((d) => d.rail), panel: bySection(dests) };
}

/** Bands: the five groups, each badged when anything in it is. */
export function bandGroups(dests) {
  return GROUPS.map((g) => {
    const items = dests.filter((d) => d.group === g.id);
    const nums = items.map((d) => d.badge).filter((b) => typeof b === "number");
    const badge = nums.length ? nums.reduce((a, b) => a + b, 0)
      : items.some((d) => d.badge) ? true : null;
    return { ...g, badge, items };
  });
}

/** Guide: Everything, sidebar-grouped — each place keeps its live `line`. */
export const guideSections = (dests) => bySection(dests);

const titleCase = (s) => s.replace(/\b\w/g, (c) => c.toUpperCase());

/** Guide's header ring — today's TABS (Home, Library, Controller-ready,
 *  Favorites, Backlog, Store, then the top genres), each naming its place. */
export function tabRing(genres = []) {
  return [
    { id: "home", label: "Home", dest: "home" },
    { id: "library", label: "Library", dest: "wall:all" },
    { id: "controller", label: "Controller-ready", dest: "wall:controller" },
    { id: "favorites", label: "Favorites", dest: "wall:favorites" },
    { id: "backlog", label: "Backlog", dest: "wall:backlog" },
    { id: "store", label: "Store", dest: "store" },
    ...genres.map((name) => ({ id: `genre:${name}`, label: titleCase(name), dest: `wall:genre:${name}` })),
  ];
}
