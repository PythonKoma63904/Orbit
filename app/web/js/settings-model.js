// Couch's Settings, as data: every set-* group of the desktop's Settings as a
// section of rows, so pages/settings.js draws and writes them without a
// second copy of what each switch means. Pure, no imports (the Python guard
// loads it into Node on its own).
//
// A row: { id, path, kind, label, options?, min?, max?, unit?, api?, desktop? }
//   kind   toggle | choice | number | action | handoff
//   path   the dotted DEFAULT_SETTINGS key it reads and writes (a PATCH of
//          that key alone — the desktop's own write), or null when the value
//          lives behind its own endpoint (`api`) or the row only DOES something
//   label  the desktop's own words for it (views/settings.js and the modules it
//          mounts; couch-only prefs use couch's own ☰ words, couch-menu-derive)
//   options  [{value, label}] for a fixed choice; `optionsFrom` names the
//          source of a choice only known at run time (looks, region, devices)
//   handoff  a job a Windows window or a browser has to do: the row says
//          HANDOFF and its one button lands on `desktop`, that Settings tab
// Guards: tests/js/settings-model.test.mjs, tests/test_settings_model.py.
//
// The couch keys (display.couch.layout, returnAfterGame, handheldStart,
// display.logo_motion) are rows here too, and the desktop has a switch for each
// of the two that had none (views/settings.js, Automation → Couch mode).

export const HANDOFF = "Finish this on the desktop";

// The Shelf's three styles, in the order they are offered. The values are
// shelf-derive.js SHELF_STYLES (tests/test_shelf_settings.py checks they match);
// this file cannot import it, because the Node loader reads it off disk.
export const SHELF_STYLE_OPTIONS = [["glide", "Glide (default)"],
  ["orbit", "Orbit"], ["spines", "Spines"]];

const tab = (t) => `#/settings/${t}`;
const toggle = (path, label, extra = {}) => ({ id: path, path, kind: "toggle", label, ...extra });
const choice = (path, label, options, extra = {}) => ({
  id: path, path, kind: "choice", label,
  options: options && options.map(([value, l]) => ({ value, label: l })), ...extra });
const action = (id, label, api, extra = {}) => ({ id, path: null, kind: "action", label, api, ...extra });
const handoff = (id, label, desktop, extra = {}) => ({
  id, path: null, kind: "handoff", label, desktop, hint: HANDOFF, ...extra });

const HOME_ROWS = [
  ["continue_playing", "Jump back in"], ["untouched", "You haven't touched yet"],
  ["favorites", "Favorites"], ["free", "Free to grab"], ["top_rated", "Top rated"],
  ["recommended", "Because you played…"], ["updated", "Freshly updated"],
  ["added", "Recently added"], ["deals", "On sale now (Steam deals)"],
  ["wishlist_drops", "Price drops (your wishlist)"], ["coming_up", "Coming up (release dates)"],
  ["coming", "Coming soon (picked for you)"], ["backlog", "Make a dent (backlog picks)"],
  ["collections", "Collections"],
];
const NAV = [["home", "Home"], ["store", "Store"], ["favorites", "Favorites"],
  ["backlog", "Backlog"], ["finished", "Finished"], ["collections", "Collections"],
  ["tags", "Tags"], ["saved_views", "Saved views"], ["wishlist", "Wishlist"], ["stats", "Stats"]];

export const SECTIONS = [
  { id: "look", feature: "set-look", label: "Look", desktop: tab("appearance"), rows: [
    choice("display.theme", "App theme", [["midnight", "Midnight (default)"],
      ["oled", "OLED black"], ["nebula", "Nebula"], ["light", "Light"], ["contrast", "High contrast"]]),
    action("accent", "Custom…", "appColor", { writes: "display.accent" }),
    toggle("display.art_accent", "Tint the app with each game's artwork"),
    toggle("display.clean_covers", "Nothing on the artwork"),
    toggle("display.glass_badges", "Frosted glass on covers"),
    toggle("display.moving_covers", "Moving covers"),
    choice("display.logo_motion", "orbit logo", [["moving", "Moving (default)"],
      ["still", "Still"]]),
    choice("display.reduce_motion", "Animations", [["off", "On — full motion (default)"],
      ["system", "Follow Windows setting"], ["on", "Reduced — minimal motion"]]),
    choice("display.couch.look", "Couch mode's own look", null, { optionsFrom: "looks" }),
    choice("display.couch.wall_view", "Couch library", [["cards", "Covers (default)"],
      ["shelf", "Shelf"]]),
    choice("display.couch.shelf_style", "Shelf style", SHELF_STYLE_OPTIONS),
  ] },
  { id: "home", feature: "set-home", label: "Home", desktop: tab("home"), rows: [
    choice("display.start_page", "Open the app on", [["home", "Home (default)"], ["library", "Library"]]),
    toggle("display.hero_trailer", "Play trailers in the hero banner"),
    ...HOME_ROWS.map(([k, l]) => toggle(`display.home_rows.${k}`, l)),
    action("home_order", "Reset to the standard order", "saveDisplay", { writes: "display.home_order" }),
    ...NAV.map(([k, l]) => ({ ...toggle(`display.nav.${k}`, l), id: `display.nav.${k}` })),
  ] },
  { id: "folders", feature: "set-folders", label: "Game folders", desktop: tab("folders"), rows: [
    handoff("add_folder", "Add folder", tab("folders")),
    action("scan_folders", "Scan folders", "scanFolders"),
    toggle("auto_scan.on_start", "Scan when the app starts"),
    { id: "auto_scan.interval_hours", path: "auto_scan.interval_hours", kind: "number",
      label: "Re-scan every", min: 0, max: 168, unit: "hours (0 = never)" },
    toggle("auto_scan.include_account_sync", "Also sync connected accounts on each scan"),
    action("fetch_missing", "Fetch missing game info", "metadataRefresh"),
  ] },
  { id: "accounts", feature: "set-accounts", label: "Store accounts", desktop: tab("connections"), rows: [
    action("sync_all", "Sync all", "syncAllAccounts"),
    handoff("sign_in", "Log in…", tab("connections")),
    handoff("api_keys", "Metadata API keys", tab("general")),
    toggle("official_stores_only", "Official stores only — ignore key resellers when checking prices"),
    choice("store_region", "Prices for", null, { optionsFrom: "region" }),
  ] },
  { id: "hours", feature: "set-hours", label: "Hours", desktop: tab("library"), rows: [
    action("galaxy_hours", "Bring in hours from GOG Galaxy", "importGalaxyHours"),
    { id: "client_time", path: null, kind: "toggle", label: "Count time in the client too",
      api: "setClientTime" },
  ] },
  { id: "saves", feature: "set-saves", label: "Save snapshots", desktop: tab("data"), rows: [
    { id: "save_backup.keep", path: "save_backup.keep", kind: "number", label: "Keep",
      min: 1, max: 50, unit: "snapshots per game" },
    handoff("save_dest", "Browse…", tab("data"), { writes: "save_backup.dest" }),
  ] },
  { id: "notify", feature: "set-notify", label: "Notifications", desktop: tab("appearance"), rows: [
    choice("display.notifications", "Price drops, freebies & release days", [
      ["toast", "Pop up inside orbit (default)"], ["windows", "Windows notification (works while gaming)"],
      ["silent", "Silent — only the sidebar bell collects them"]]),
    choice("display.store_alerts", "What the shops may tell you about", [
      ["deals", "Free games and deals over 50% (default)"], ["free", "Free games only"],
      ["off", "Nothing — no store alerts at all"]]),
    toggle("discord.enabled", "Show \"Now Playing\" on Discord"),
    handoff("discord_app_id", "Discord application ID", tab("automation"), { writes: "discord.app_id" }),
  ] },
  { id: "gaming", feature: "set-gaming", label: "While gaming", desktop: tab("automation"), rows: [
    toggle("display.couch.returnAfterGame", "Bring couch mode back after a game it started"),
    toggle("tray.minimize_on_launch", "Minimize to the tray when I launch a game"),
    toggle("tray.release_while_playing", "Close the hidden window while I play"),
    toggle("display.launch_splash", "Show a splash screen while a game launches"),
    toggle("launch_quietly", "Start launchers quietly"),
    toggle("close_launchers.epic", "Epic Games Launcher"),
    toggle("close_launchers.ubisoft", "Ubisoft Connect"),
    toggle("close_launchers.battlenet", "Battle.net"),
    toggle("close_launchers.steam", "Steam"),
  ] },
  { id: "hotkeys", feature: "set-hotkeys", label: "Hotkeys", desktop: tab("automation"), rows: [
    toggle("hotkeys.enabled", "Enable global hotkeys"),
    // a combo needs a real keyboard: with one the page takes the combo (the
    // server checks it as it checks the desktop's); without, it hands off
    ...[["journal", "Quick journal note"], ["summon", "Summon orbit"], ["couch", "Open couch mode"]]
      .map(([k, l]) => handoff(`hotkeys.${k}`, l, tab("automation"),
        { writes: `hotkeys.${k}`, combo: true })),
  ] },
  { id: "couch", feature: "set-couch", label: "Couch mode", desktop: tab("automation"), rows: [
    choice("handheld", "This PC", [["auto", "Work it out by itself (default)"],
      ["handheld", "Is a handheld — MSI Claw, Legion Go, ROG Ally…"],
      ["desktop", "Is a desktop or a laptop"]]),
    choice("display.couch.autoEnter", "When a controller connects", [
      ["prompt", "Ask me — show a popup (default)"], ["always", "Enter couch mode automatically"],
      ["off", "Do nothing — stay on the desktop"]]),
    choice("display.couch.openOn", "When couch mode opens", [
      ["resume", "Go to the last game I played (default)"], ["lasttab", "Go back to the tab I left"]]),
    toggle("display.couch.hideNoController", "Hide keyboard-only games in couch mode"),
    toggle("display.couch.handheldStart", "A handheld opens straight in couch mode"),
    choice("display.couch.layout", "Layout", [["rail", "Rail"],
      ["bands", "Bands"], ["guide", "Guide"]]),
    choice("display.couch.cardSize", "Card size", [["s", "Small"], ["m", "Medium"], ["l", "Large"]]),
    toggle("display.couch.sounds", "Navigation sounds"),
    choice("display.couch.attractIdleMins", "Idle slideshow", [[4, "After 4 min"],
      [10, "After 10 min"], [30, "After 30 min"], [0, "Off"]]),
    choice("display.couch.attractPool", "Slideshow shows", [["all", "Everything"],
      ["favorites", "Favorites only"], ["backlog", "My backlog"]]),
  ] },
  { id: "screen_sound", feature: "set-screen-sound", label: "Screen & speakers", desktop: tab("automation"), rows: [
    choice("couch_devices.screen", "Open couch mode on", null, { optionsFrom: "screens", nameKey: "couch_devices.screen_name" }),
    choice("couch_devices.sound", "Play couch mode's sound through", null, { optionsFrom: "speakers", nameKey: "couch_devices.sound_name" }),
    toggle("couch_devices.put_back", "Put both back when I leave couch mode"),
  ] },
  { id: "backup", feature: "set-backup", label: "Backup", desktop: tab("data"), rows: [
    action("export_backup", "Export backup…", "exportBackup"),
    handoff("restore", "Restore (replace library)", tab("data")),
  ] },
  { id: "updates", feature: "set-updates", label: "Updates & about", desktop: tab("automation"), rows: [
    toggle("auto_update", "Update orbit automatically"),
    action("check_update", "Check now", "checkUpdate"),
    { id: "autostart.enabled", path: null, kind: "toggle", label: "Start orbit when Windows starts",
      api: "setAutostart" },
    { id: "autostart.boot_to_couch", path: null, kind: "toggle",
      label: "Boot into couch mode when a controller is on", api: "setAutostart" },
  ] },
  { id: "cleanup", feature: "set-cleanup", label: "Your lists", desktop: tab("library"), rows: [
    action("retry_benched", "Retry all", "retryBenched"),
    action("home_excluded", "Show them on Home again", "saveDisplay", { writes: "display.home_excluded" }),
    handoff("lists", "Your lists", tab("library")),
  ] },
];

/** Every row, flat, each knowing its section (search reaches settings rows). */
export function allRows() {
  return SECTIONS.flatMap((s) => s.rows.map((r) => ({ ...r, section: s.id })));
}

/** The value at a dotted path of a settings object (undefined when absent). */
export function readPath(settings, path) {
  return String(path).split(".").reduce((o, k) => (o == null ? undefined : o[k]), settings);
}

/** The PATCH body that writes `value` at a dotted path — only that key,
 *  nested, so the server merges it like the desktop's own write. */
export function patchFor(path, value) {
  return String(path).split(".").reduceRight((v, k) => ({ [k]: v }), value);
}

/** The option after the current one (A on a choice row cycles, as ☰ does). */
export function nextOption(row, current) {
  const opts = row.options || [];
  if (!opts.length) return current;
  const i = opts.findIndex((o) => o.value === current);
  return opts[(i + 1) % opts.length].value;
}

/** A number row's value stepped by `delta`, held inside its range. */
export function stepNumber(row, current, delta) {
  const n = Number(current);
  const v = (Number.isFinite(n) ? n : row.min ?? 0) + delta;
  return Math.min(row.max ?? Infinity, Math.max(row.min ?? -Infinity, v));
}
