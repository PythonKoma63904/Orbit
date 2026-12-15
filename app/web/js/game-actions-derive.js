// Everything you can do with one game, as data: the couch game page's tabs and
// its More sheet reads this, in the desktop game page's own words.
// Pure. Node suite: tests/js/game-actions-derive.test.mjs.
//
// An action: { id, feature, label, icon, group, kind, enabled, why, ... }
//   feature  the gp-* id it serves (tests/fixtures/couch-features.json)
//   group    the game page tab it lives on: overview | time | achievements |
//            extras | manage (Rail and Bands draw tabs, Guide one scroll)
//   kind     do      — one press does it (the page calls `api`)
//            choice  — picks one of `options` (a sheet), writing `field`
//            prompt  — asks for text or a number (couch's keyboard)
//            page    — jumps to the tab (or screen) that shows it
//            handoff — a Windows window would open: says HANDOFF, one button
//   enabled  false greys it out, `why` says why in plain words
//   danger   asks first (appConfirm through couch's dialog host)
import { hoursPickOptions, TYPED_HOURS_FIELD } from "./game-signals.js";

export { hoursPickOptions };

export const HANDOFF = "Finish this on the desktop";

export const GROUPS = [
  { id: "overview", label: "Overview" }, { id: "time", label: "Your time" },
  { id: "achievements", label: "Achievements" }, { id: "extras", label: "Extras" },
  { id: "manage", label: "Manage" }];

// X on a game page is per layout: Bands jumps to its
// Manage tab, Rail and Guide open the More sheet. The engine offers both.
export const X_ON_GAME = {
  more: { id: "more", label: "More", icon: "more" },
  manage: { id: "manage", label: "Manage", icon: "settings", group: "manage" },
};
export const xOnGamePage = (shellId) => (shellId === "bands" ? X_ON_GAME.manage : X_ON_GAME.more);

export const COMPLETION_LABELS = { unset: "Unset", plan: "Plan to play", playing: "Playing",
  beaten: "Beaten", completed: "Completed", abandoned: "Abandoned" };
const COMPLETION_ORDER = ["unset", "plan", "playing", "beaten", "completed", "abandoned"];

const NOT_HERE = "Not installed on this PC";

function playActions(g) {
  try { return JSON.parse(g.play_actions ?? "[]") || []; } catch { return []; }
}

/**
 * Every action for game `g`, in page order.
 * @param {object} g    the game row (as /api/games/<id> answers)
 * @param {object} ctx  what the page already knows:
 *   nowPlaying  this game is the one running
 *   canRepair   repair.canRepair(g)
 *   refund      refund-derive refundWindow(g) (null when not refundable)
 *   saves       getSaveBackup(id): {config, snapshots} (undefined until it answers)
 *   storePage   a store page URL for the game (card-actions storePage), or null
 */
export function gameActions(g, ctx = {}) {
  const out = [];
  const add = (a) => out.push({ enabled: true, why: "", ...a });

  // ---- overview ----
  if (ctx.nowPlaying)
    add({ id: "end", feature: "gp-play", label: "End session", icon: "x", group: "overview",
          kind: "do", api: "endNowPlaying", danger: true });
  else if (g.installed)
    add({ id: "play", feature: "gp-play", label: "Play", icon: "play", group: "overview",
          kind: "do", api: "launchGame" });
  else if (g.owned)
    add({ id: "install", feature: "gp-play", label: "Install", icon: "download", group: "overview",
          kind: "do", api: "installGame" });
  else
    add({ id: "play", feature: "gp-play", label: "Play", icon: "play", group: "overview",
          kind: "do", api: "launchGame", enabled: false, why: NOT_HERE });
  add({ id: "favorite", feature: "gp-fav", icon: "heart", group: "overview", kind: "do",
        label: g.favorite ? "Remove from favorites" : "Add to favorites",
        field: "favorite", value: !g.favorite, api: "patchGame" });
  add({ id: "status", feature: "gp-status", label: "Set status", icon: "check", group: "overview",
        kind: "choice", field: "completion_status", value: g.completion_status || "unset",
        options: COMPLETION_ORDER.map((v) => ({ value: v, label: COMPLETION_LABELS[v] })),
        api: "patchGame" });
  add({ id: "rating", feature: "gp-rating", label: "Your rating", icon: "star", group: "overview",
        kind: "choice", field: "user_rating", value: g.user_rating ?? null,
        options: [1, 2, 3, 4, 5].map((n) => ({ value: n, label: "★".repeat(n) })), api: "patchGame" });
  add({ id: "players", feature: "gp-players", label: "How many can play?", icon: "users",
        group: "overview", kind: "prompt", field: "players_typed", api: "patchGame" });
  if (ctx.refund)
    add({ id: "refund", feature: "gp-refund", label: "Steam's refund page", icon: "clock",
          group: "overview", kind: "do", api: "openExternal" });
  add({ id: "media", feature: "gp-media", label: "Play trailer", icon: "play", group: "overview",
        kind: "page" });
  add({ id: "similar", feature: "gp-similar", label: "More like this — from your shelf", icon: "grid",
        group: "overview", kind: "page" });

  // ---- your time ----
  const pick = hoursPickOptions(g);
  add({ id: "hours", feature: "gp-hours", label: "Counts everywhere", icon: "clock", group: "time",
        kind: "choice", field: "playtime_pick", value: g.playtime_pick || "",
        options: pick, api: "patchGame", enabled: !!pick,
        why: pick ? "" : "Only one place has hours for this game" });
  add({ id: "add_hours", feature: "gp-hours", label: "Add hours", icon: "edit", group: "time",
        kind: "prompt", field: TYPED_HOURS_FIELD, api: "patchGame" });
  add({ id: "notes", feature: "gp-notes", label: "Add entry", icon: "plus", group: "time",
        kind: "prompt", api: "addJournalEntry" });
  add({ id: "story", feature: "gp-story", label: "Your story", icon: "clock", group: "time",
        kind: "page" });
  add({ id: "hltb", feature: "gp-hltb", label: "How long to beat", icon: "clock", group: "time",
        kind: "page" });

  // ---- achievements ----
  add({ id: "achievements", feature: "gp-achievements", label: "Achievements", icon: "trophy",
        group: "achievements", kind: "page" });

  // ---- extras ----
  add({ id: "dlc", feature: "gp-dlc", label: "DLC & expansions", icon: "layers", group: "extras",
        kind: "page" });
  add({ id: "pcgw", feature: "gp-extras", label: "Open PCGamingWiki", icon: "external",
        group: "extras", kind: "do", api: "openExternal" });
  add({ id: "nexus", feature: "gp-extras", label: "Search Nexus Mods", icon: "puzzle",
        group: "extras", kind: "do", api: "openExternal" });

  // ---- manage ----
  add({ id: "collections", feature: "gp-collections", label: "Add to collection…", icon: "bookmark",
        group: "manage", kind: "choice", api: "updateUserCollectionGames" });
  add({ id: "tags", feature: "gp-tags", label: "Add tag", icon: "tag", group: "manage",
        kind: "choice", api: "setGameTags" });
  add({ id: "my_notes", feature: "gp-notes", label: "My notes", icon: "edit", group: "manage",
        kind: "prompt", field: "notes", api: "patchGame" });
  const saves = ctx.saves;
  if (saves?.config) {
    add({ id: "backup_now", feature: "gp-saves", label: "Back up now", icon: "download",
          group: "manage", kind: "do", api: "runSaveBackup" });
    add({ id: "restore_save", feature: "gp-saves", label: "Restore", icon: "refresh",
          group: "manage", kind: "choice", api: "restoreSaveBackup", danger: true,
          options: (saves.snapshots || []).map((s) => ({ value: s.name, label: s.name })),
          enabled: !!saves.snapshots?.length, why: saves.snapshots?.length ? "" : "No snapshots yet." });
    add({ id: "stop_backup", feature: "gp-saves", label: "Stop backing up", icon: "x",
          group: "manage", kind: "do", api: "removeSaveBackup", danger: true });
  } else {
    add({ id: "setup_backup", feature: "gp-saves", label: "Set up backups", icon: "sparkles",
          group: "manage", kind: "choice", api: "setSaveBackup" });
  }
  // gp-launch: start it one of its other ways; editing them needs a file picker
  playActions(g).forEach((a, i) => add({ id: `launch:${i}`, feature: "gp-launch",
    label: a.name, fromData: true, icon: "play", group: "manage", kind: "do",
    api: "launchGame", index: i, enabled: !!g.installed, why: g.installed ? "" : NOT_HERE }));
  add({ id: "launch_options", feature: "gp-launch", label: "Launch options…", icon: "settings",
        group: "manage", kind: "handoff", hint: HANDOFF });
  add({ id: "edit_info", feature: "gp-edit", label: "Edit info…", icon: "edit", group: "manage",
        kind: "page" });
  add({ id: "fix_match", feature: "gp-edit", label: "Fix match — wrong game?", icon: "search",
        group: "manage", kind: "page" });
  add({ id: "cover", feature: "gp-edit", label: "Change cover…", icon: "image", group: "manage",
        kind: "page" });
  add({ id: "background", feature: "gp-edit", label: "Change background…", icon: "image",
        group: "manage", kind: "page" });
  add({ id: "refresh", feature: "gp-edit", label: "Refresh metadata", icon: "refresh",
        group: "manage", kind: "do", api: "metadataRefresh" });
  add({ id: "repair", feature: "gp-repair", label: "Repair files…", icon: "wrench", group: "manage",
        kind: "do", api: "repairFiles", enabled: !!ctx.canRepair,
        why: ctx.canRepair ? "" : !g.installed ? NOT_HERE
          : "Its launcher doesn't let other apps start a repair" });
  add({ id: "key", feature: "gp-key", label: "Redeem a key", icon: "key", group: "manage",
        kind: "prompt", api: "redeemKey" });
  add({ id: "shortcut", feature: "gp-shortcut", label: "Create desktop shortcut", icon: "external",
        group: "manage", kind: "choice", api: "createShortcut",
        options: [{ value: "desktop", label: "Desktop" }, { value: "start", label: "Start menu" }] });
  const art = !!(g.background_path || g.cover_path);
  add({ id: "wallpaper", feature: "gp-wallpaper", label: "Set as wallpaper", icon: "monitor",
        group: "manage", kind: "page", enabled: art, why: art ? "" : "This game has no picture yet" });
  add({ id: "folder", feature: "gp-folder", label: "Open install folder", icon: "folder",
        group: "manage", kind: "do", api: "openGameFolder", enabled: !!g.install_dir,
        why: g.install_dir ? "" : NOT_HERE });
  add({ id: "store_page", feature: "gp-folder", label: "Open store page", icon: "external",
        group: "manage", kind: "do", api: "openExternal", enabled: !!ctx.storePage,
        why: ctx.storePage ? "" : "orbit has no store page for this game" });
  add({ id: "relink", feature: "gp-folder", label: "Re-link game…", icon: "refresh",
        group: "manage", kind: "handoff", hint: HANDOFF });
  add({ id: "hide", feature: "gp-hide", label: g.hidden ? "Unhide game" : "Hide game", icon: "eyeOff",
        group: "manage", kind: "do", field: "hidden", value: !g.hidden, api: "patchGame" });
  if (g.installed)
    add({ id: "uninstall", feature: "gp-hide", label: "Uninstall…", icon: "trash", group: "manage",
          kind: "do", api: "uninstallGame", danger: true });
  if (g.provider === "manual")
    add({ id: "delete", feature: "gp-hide", label: "Delete game", icon: "trash", group: "manage",
          kind: "do", api: "deleteGame", danger: true });
  return out;
}

/** The actions on one tab. */
export const tabActions = (g, ctx, group) => gameActions(g, ctx).filter((a) => a.group === group);

/** The More sheet: every tab's actions under its heading, empty tabs left out. */
export function moreSheet(g, ctx) {
  const all = gameActions(g, ctx);
  return GROUPS.map((grp) => ({ ...grp, actions: all.filter((a) => a.group === grp.id) }))
    .filter((grp) => grp.actions.length);
}
