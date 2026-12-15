// The five Looks — pure, Node-tested (tests/js/looks.test.mjs). No DOM, no
// imports, so the loader in the test can pull it off disk as a data: URL
// (mirrors home-order.js / nav-folders.js).
//
// A Look is NOT a new layer in the cascade. It is a named combination of the
// `display` keys that already exist, so picking one writes the same settings
// the individual dials write and nothing new has to be re-proved against the
// design rules. Which Look is lit is computed from the dials (`currentLook`);
// the name is not stored — `display.look` was, and nothing ever read it.
//
// Why they exist: theme(5) x accent(8) x art tint(2) x cover size(3) x
// titles(2) x motion(3) is 1,440 combinations and about one of them had ever
// been looked at. Five is a number that can actually be verified.

export const LOOKS = [
  {
    id: "cinema",
    name: "Cinema",
    sub: "The art leads",
    blurb: "Every page takes its colour from the game you're looking at. "
         + "Big covers, no titles — the wall is nothing but artwork.",
    keys: { theme: "midnight", art_accent: true, accent: "",
            poster_size: "l", show_titles: false, reduce_motion: "off" },
  },
  {
    id: "oled",
    name: "OLED",
    sub: "True black",
    blurb: "Made for a panel where black is really black. Medium covers with "
         + "their titles underneath.",
    keys: { theme: "oled", art_accent: true, accent: "",
            poster_size: "m", show_titles: true, reduce_motion: "off" },
  },
  {
    id: "midnight",
    name: "Midnight",
    sub: "One steady colour",
    blurb: "orbit keeps its own purple everywhere instead of picking up each "
         + "game's colour. Nothing shifts as you browse.",
    keys: { theme: "midnight", art_accent: false, accent: "",
            poster_size: "m", show_titles: false, reduce_motion: "off" },
  },
  {
    id: "daylight",
    name: "Daylight",
    sub: "For a bright room",
    blurb: "The light theme, with artwork colour still coming through.",
    keys: { theme: "light", art_accent: true, accent: "",
            poster_size: "m", show_titles: true, reduce_motion: "off" },
  },
  {
    id: "quiet",
    name: "Quiet",
    sub: "Small and still",
    blurb: "The most games on screen at once and the least movement — small "
         + "covers, everything labelled, animation turned down.",
    keys: { theme: "midnight", art_accent: false, accent: "",
            poster_size: "s", show_titles: true, reduce_motion: "on" },
  },
];

// Every key any Look controls. Used to compare a display object against a Look
// without caring about the dozens of settings a Look says nothing about.
export const LOOK_KEYS = ["theme", "art_accent", "accent", "poster_size",
                          "show_titles", "reduce_motion"];

export function lookById(id) {
  return LOOKS.find((l) => l.id === id) || null;
}

// ---- "Put everything back to how orbit ships" --------------------------
//
// The hard part of a reset is not resetting — it is being exact about what it
// does NOT touch, because the button sits next to the library and there is no
// undo. So the two lists are written out and tested against each other: they
// must not overlap, and together they must account for every `display` key
// (a key in neither is a key nobody decided about, which is how a reset
// quietly eats something one release later).
//
// PRESENTATION — how orbit draws itself. Reset puts these back.
export const RESET_KEYS = [
  // `accents` goes WITH `accent`, not with the library choices: resetting the
  // live colour while keeping the per-theme memory would put the old accent
  // straight back the next time the user switched theme, which reads as a reset that
  // didn't take.
  "theme", "accent", "accents", "art_accent", "reduce_motion",
  // …and whether the orbit logo turns — a motion choice too
  "logo_motion",
  "poster_size", "show_titles", "library_view", "shelf_style", "default_sort",
  "hero_trailer", "notifications", "start_page", "sidebar_w",
  // both cover-caption switches are presentation, and they sit beside
  // show_titles for the same reason it does: this is how orbit DRAWS the wall,
  // not a fact about the library
  "clean_covers", "logo_titles",
  // …and whether the badges on them are frosted glass or plain
  "glass_badges",
  // …and whether one plays its animated version under the pointer
  // Off is the shipped look, and it is a motion choice, so it
  // goes back with `reduce_motion` and the trailers
  "moving_covers",
  // How wide the rail is, whether it is there at all, and whether the places
  // live along the top instead (topbar-nav) are the same question — where the
  // places go — so they answer to the same button.
  "wall_only", "nav_style",
  // Which shop news is allowed to interrupt the user. It sits beside
  // `notifications` — both are about orbit's own noise, not about the games.
  "store_alerts",
  "wishlist_sort", "launch_splash", "merge_duplicates",
  // Group by is the sort's sibling — how orbit lays out the wall,
  // not a fact about the library — so it goes back to "Nothing" with it
  "library_group",
];

// What the reset's confirm dialog says it resets, It named
// seven things while RESET_KEYS reset twenty (S13), so the sentence is built
// from this and looks.test.mjs checks it covers every reset key exactly once.
export const RESET_GROUPS = [
  ["the theme, the accent colour and the artwork tint",
   ["theme", "accent", "accents", "art_accent"]],
  ["cover size, titles (and logo titles), \"Nothing on the artwork\" and the frosted glass on covers",
   ["poster_size", "show_titles", "logo_titles", "clean_covers", "glass_badges"]],
  ["grid, list or shelf, the shelf's style, how the library and the wishlist are sorted, how the library is grouped, and merged duplicates",
   ["library_view", "shelf_style", "default_sort", "wishlist_sort", "library_group", "merge_duplicates"]],
  ["motion, the orbit logo's motion, moving covers, Home's trailers and the launch splash screen",
   ["reduce_motion", "logo_motion", "moving_covers", "hero_trailer", "launch_splash"]],
  ["the start page, the sidebar's width, wall-only and where the places live",
   ["start_page", "sidebar_w", "wall_only", "nav_style"]],
  ["how notifications pop up and which shop alerts may speak up",
   ["notifications", "store_alerts"]],
];

// Choices about the user's own library. Reset must never touch these, even
// though they live in the same `display` object.
export const KEEP_KEYS = [
  "nav",                 // which sidebar sections were switched off
  "hidden_providers",    // which launchers were hidden
  "pinned_collections",  // what the user pinned
  "home_excluded",       // games the user told Home to stop offering
  "home_rows",           // which Home shelves the user wants
  "home_order",          // the order the user put them in
  // Couch preferences are the TV's own behaviour, with their own menu on the
  // sofa — where couch opens, whether it makes noise, when the slideshow
  // starts. A desktop button called "put the LOOKS back" silently changing
  // them would be a surprise a controller user finds days later.
  "couch",
];

/**
 * The patch that restores presentation to the shipped values.
 * `defaults` is DEFAULT_SETTINGS.display, fetched from the server so there is
 * never a second copy of the schema in the client.
 */
export function resetPatch(defaults = {}) {
  const patch = {};
  for (const key of RESET_KEYS) {
    if (key in defaults) patch[key] = defaults[key];
  }
  return patch;
}

/**
 * The patch a Look writes. A plain copy — callers merge it into `display`,
 * together with `rememberAccent` for the Look's theme (a Look that set
 * `accent: ""` but left the per-theme memory alone brought the old colour
 * back the next time the user switched theme.
 */
export function lookPatch(id) {
  const look = lookById(id);
  return look ? { ...look.keys } : null;
}

/**
 * Which Look the given display settings ARE, or null.
 *
 * Deliberately computed from the settings themselves rather than trusted from
 * `display.look`: change one dial afterwards and the chip must stop being
 * highlighted, with no "custom" badge and no diffing UI. The stored name is
 * only a hint, and a stale one is harmless because this never reads it.
 *
 * Absent keys fall back to the app's defaults so a settings.json written
 * before Looks existed can still match one.
 */
const DEFAULTS = { theme: "midnight", art_accent: true, accent: "",
                   poster_size: "m", show_titles: false, reduce_motion: "off" };

export function currentLook(display = {}) {
  for (const look of LOOKS) {
    let all = true;
    for (const key of LOOK_KEYS) {
      const have = display[key] === undefined ? DEFAULTS[key] : display[key];
      // art_accent and show_titles are tri-state in the wild (true/false/absent)
      const want = look.keys[key];
      const same = typeof want === "boolean"
        ? Boolean(have) === want
        : (have || "") === (want || "");
      if (!same) { all = false; break; }
    }
    if (all) return look.id;
  }
  return null;
}


/* ── the accent, remembered per theme (idea-accent-per-theme) ─────────────
   `display.accent` is ONE colour, so a violet picked for the black theme came
   along to Daylight, where it was chosen against a completely different
   background. `display.accents` is the memory — {theme: colour} — while
   `accent` stays the single live value every other reader already uses, so
   nothing downstream changes.

   The distinction that matters: a theme with NO remembered accent falls back
   to the current one, but a theme that remembers the EMPTY string means "the
   default for this theme" and must not fall back. hasOwnProperty, not `||`. */

export function accentFor(display = {}, theme) {
  const map = (display && display.accents) || {};
  const key = theme || display.theme || "midnight";
  return Object.prototype.hasOwnProperty.call(map, key)
    ? (map[key] || "") : (display.accent || "");
}

/** The settings patch for "the user picked this colour while on this theme". */
export function rememberAccent(display = {}, theme, color) {
  const key = theme || display.theme || "midnight";
  return {
    accent: color || "",
    accents: { ...((display && display.accents) || {}), [key]: color || "" },
  };
}
