// Couch-mode preferences — one source of truth, and it is settings.json.
//
// They used to live in the app window's own localStorage ("client-only
// toggles, no backend churn"). That reasoning did not survive contact with the
// user's stated priorities: **none of it was in the backup zip**, none of it came back
// on a new PC, and clearing the WebView2 profile lost the lot. Backup and
// transfer of all app data is one of the five things the user asked for at the
// start, so this is a defect, not a preference.
//
// Shape: `settings.display.couch`. The pure parts live here with Node tests
// (tests/js/couch-prefs.test.mjs); the async load/save is a thin shell.
//
// WHY A CACHE: couch mode reads these from inside a 60fps gamepad poll and
// from render paths that cannot await. So the values are loaded once, kept in
// memory, read synchronously, and written through. A read must never become a
// network round-trip on the sofa.

export const COUCH_DEFAULTS = {
  autoEnter: "prompt",        // prompt | always | off
  openOn: "resume",           // resume | lasttab
  hideNoController: false,
  sounds: false,              // the user's call, off by default
  attractIdleMins: 4,         // 0 = never
  attractPool: "all",         // all | favorites | backlog
  // The TV's own Look: "" = whatever the desktop is wearing, or one of the
  // five ids in looks.js, so the living-room screen can stay black while the
  // desktop is Daylight (idea-couch-own-look). Only the COLOURS of a Look
  // cross over — theme and artwork tint. Cover size, titles and motion are
  // desktop dials; couch draws its own cards and has its own menu for the
  // rest. Applied on entry and put back on the way out (views/fullscreen.js).
  look: "",
  // How big the covers are on the sofa . Couch draws its own cards, so this is a
  // couch dial and not the desktop's cover size — three stops, because a TV is
  // looked at from one distance and a fourth would be a slider nobody moves.
  cardSize: "m",              // s | m | l
  // Couch comes back to the front when a game started from it ends
  // (app/couch_return.py), and a handheld opens straight in couch
  // (app/handheld.py starts_in_couch). Both are the rule for every PC.
  returnAfterGame: true,
  handheldStart: true,
  // Which way around couch is drawn: rail | bands | guide.
  // Rail is the default; a shell that has not shipped yet falls back to
  // Guide, today's TV couch (couch/shells/index.js `READY`).
  layout: "rail",
  // The stored names are the snake_case keys written into
  // DEFAULT_SETTINGS (display.couch.shelf_style), so no mapping is needed here.
  // shelf_style: glide | orbit | spines — the Shelf's style (shelfStyleOf).
  // wall_view:   cards (the cover wall, as it always was) | shelf.
  shelf_style: "glide",
  wall_view: "cards",
};

/* The three stops, in pixels, because every couch grid track is an explicit
   length (WebView2 mispaints an intrinsic row). `m` is exactly
   what couch has always drawn, so the default changes nothing.
   `wide` is the 16:9 feature card; both are stated rather than computed from a
   ratio, since `aspect-ratio` is banned. */
export const CARD_SIZES = {
  s: { w: 208, h: 312, ww: 380, wh: 214 },
  m: { w: 256, h: 384, ww: 466, wh: 262 },
  l: { w: 310, h: 465, ww: 564, wh: 317 },
};

export const CARD_SIZE_LABEL = { s: "Small", m: "Medium", l: "Large" };

/** The stop for a stored value, falling back to the shipped one. */
export function cardSize(name) {
  return CARD_SIZES[name] || CARD_SIZES[COUCH_DEFAULTS.cardSize];
}

// The localStorage keys these replace. Kept so an existing install carries its
// choices across instead of silently resetting to defaults — the migration is
// the whole reason a rename like this is safe to do to someone mid-use.
export const LEGACY_KEYS = {
  "couch.autoEnter": "autoEnter",
  "couch.openOn": "openOn",
  "couch.hideNoController": "hideNoController",
  "couch.sounds": "sounds",
  "couch.attractIdleMins": "attractIdleMins",
};

/** Coerce one legacy string into the type the setting actually has. */
export function parseLegacy(key, raw) {
  if (raw === null || raw === undefined || raw === "") return undefined;
  if (key === "hideNoController" || key === "sounds") return raw === "on";
  if (key === "attractIdleMins") {
    const n = Number(raw);
    return Number.isFinite(n) && n >= 0 ? n : undefined;
  }
  return String(raw);
}

/**
 * Merge stored settings over the defaults, folding in legacy localStorage
 * values for any preference **still sitting at its shipped default**.
 *
 * The obvious rule — "legacy only fills a key settings does not have" — is
 * WRONG here, and the headless check is what proved it. `load_settings` on the
 * server DEEP-MERGES the file over `DEFAULT_SETTINGS`, so `display.couch`
 * arrives fully populated even for someone whose settings.json predates the
 * key. Under that rule `stored` is never absent, nothing ever migrates, and
 * every existing install silently resets to defaults on upgrade.
 *
 * "Still at the default" is a safe stand-in for "never chosen" precisely
 * because this key ships in the same release as the migration: nobody can yet
 * have deliberately set one of these to its default value through the new
 * home. And the legacy keys are deleted the moment the write lands, so the
 * question is asked exactly once per machine.
 *
 * @param stored  settings.display.couch (fully populated after the merge)
 * @param legacy  {localStorage key -> raw string}, may be empty
 */
export function mergePrefs(stored, legacy = {}) {
  const out = { ...COUCH_DEFAULTS, ...(stored || {}) };
  const known = stored || {};
  for (const [lsKey, name] of Object.entries(LEGACY_KEYS)) {
    const chosen = name in known && known[name] !== COUCH_DEFAULTS[name];
    if (chosen) continue;                        // a real choice in the new home
    const value = parseLegacy(name, legacy[lsKey]);
    if (value !== undefined) out[name] = value;
  }
  return out;
}

/** Is there a legacy value that would actually change something? */
export function needsMigration(stored, legacy = {}) {
  const merged = mergePrefs(stored, legacy);
  const base = { ...COUCH_DEFAULTS, ...(stored || {}) };
  return Object.values(LEGACY_KEYS).some((name) => merged[name] !== base[name]);
}

/* ---- the live cache (browser only) ------------------------------------ */

let cache = { ...COUCH_DEFAULTS };
let loaded = false;

/** Read one preference synchronously. Safe before load(): returns the default. */
export function pref(name) {
  return cache[name];
}

export function allPrefs() {
  return { ...cache };
}

/**
 * Load from settings, folding in any legacy localStorage values, and write the
 * merged result back once so the migration happens exactly one time.
 * `deps` is injected so the Node tests never touch fetch or localStorage.
 */
export async function loadPrefs({ getSettings, patchSettings, storage } = {}) {
  let settings = {};
  try { settings = (await getSettings()) || {}; } catch { /* offline: defaults */ }
  const stored = settings.display?.couch;
  const legacy = {};
  if (storage) {
    for (const key of Object.keys(LEGACY_KEYS)) {
      try { legacy[key] = storage.getItem(key); } catch { /* disabled */ }
    }
  }
  cache = mergePrefs(stored, legacy);
  loaded = true;
  if (needsMigration(stored, legacy) && patchSettings) {
    try {
      // only the couch group: the server merges it, so nothing else in
      // `display` is sent back from this (by then possibly stale) read
      await patchSettings({ display: { couch: cache } });
      // only clear the old keys once the new home has them
      if (storage) {
        for (const key of Object.keys(LEGACY_KEYS)) {
          try { storage.removeItem(key); } catch { /* ignore */ }
        }
      }
    } catch { /* keep the legacy keys; try again next launch */ }
  }
  return { ...cache };
}

export function isLoaded() { return loaded; }

/** Set one preference: cache first (the UI reads it immediately), then
 *  persist THAT ONE KEY. It used to read the settings and send the whole
 *  `display` back, so the launch-splash box (or any other screen) writing
 *  in between was undone by a couch toggle — and vice versa. */
export async function setPref(name, value, { patchSettings } = {}) {
  cache = { ...cache, [name]: value };
  if (!patchSettings) return cache;
  try {
    await patchSettings({ display: { couch: { [name]: value } } });
  } catch { /* the value the user can see is already applied */ }
  return { ...cache };
}

// test seam — reset the module between Node cases
export function _reset(next) { cache = { ...COUCH_DEFAULTS, ...(next || {}) }; loaded = false; }
