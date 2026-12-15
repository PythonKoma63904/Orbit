import { makeGamesCache } from "./games-cache.js";

const gamesCache = makeGamesCache();

// What the UI shows is `err.message`, verbatim (`appAlert(err.message)`), so
// it has to be a sentence. Two cases never had one: a reply with no JSON body
// used to surface as the HTTP reason phrase ("INTERNAL SERVER ERROR"), and a
// connection that was refused or dropped as the browser's "Failed to fetch".
const NO_ANSWER = "orbit isn't answering right now. Wait a moment and try again"
  + " — if it keeps happening, restart orbit.";
const plainError = (status) => status >= 500
  ? `Something went wrong inside orbit (error ${status}). Try again.`
  : `orbit couldn't do that (error ${status}).`;

async function json(method, url, body) {
  let res;
  try {
    res = await fetch(url, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    // fetch() only rejects when nothing answered at all (orbit's own server is
    // restarting or gone). Nothing here can say which, so it names neither.
    throw new Error(NO_ANSWER);
  }
  if (!res.ok) {
    let message = null, field = null, repair = false;
    try {
      const body = await res.json();
      message = body.error ?? null;
      field = body.field ?? null;     // which input it is about (settings PUT)
      repair = body.repair === true;  // a launch a repair could fix (repair.js)
    } catch { /* not json */ }
    const err = new Error(message || plainError(res.status));
    if (field) err.field = field;
    if (repair) err.repair = true;
    throw err;
  }
  // Any successful mutation may change the game list — drop the cache so the
  // next getGames() is fresh (single choke-point: every write flows through here).
  if (method !== "GET") gamesCache.bust();
  return res.json();
}

export const getGames = (hidden = false) =>
  gamesCache.get(hidden, () =>
    json("GET", hidden ? "/api/games?hidden=1" : "/api/games"));
export const getGame = (id) => json("GET", `/api/games/${id}`);
export const getMovingCover = (id) => json("GET", `/api/games/${id}/moving-cover`);
export const patchGame = (id, body) => json("PATCH", `/api/games/${id}`, body);
export const scanProviders = (provider) =>
  json("POST", provider ? `/api/providers/scan?provider=${encodeURIComponent(provider)}`
                        : "/api/providers/scan");
// launchGame(id), launchGame(id, actionIndex), launchGame(id, {via: "couch"}) —
// couch passes `via: "couch"` so the game's end (or a start that failed) brings
// couch back to the front (app/couch_return.py); nobody else ever does.
export const launchGame = (id, action, opts = {}) => {
  if (action && typeof action === "object") { opts = action; action = null; }
  const body = { ...(action != null ? { action } : {}),
                 ...(opts.via ? { via: opts.via } : {}) };
  return json("POST", `/api/games/${id}/launch`,
              Object.keys(body).length ? body : undefined);
};
// What became of the last Play (app/launch_outcome.py): {state, title,
// message, next, repair, exit_code} — "watching" until it knows, "none" when
// orbit can't watch this game. takeLaunchOutcome() hands the newest finished
// answer from a couch launch over ONCE ({} when there is none).
export const getLaunchOutcome = (id) => json("GET", `/api/games/${id}/launch-outcome`);
export const takeLaunchOutcome = () => json("POST", "/api/launch-outcome/take");
export const getActive = () => json("GET", "/api/playtime/active");
// League's client time: does it count as playtime? (the library holds the switch)
export const getClientTime = () => json("GET", "/api/playtime/client-time");
export const setClientTime = (counts) =>
  json("PUT", "/api/playtime/client-time", { counts });
// Hours from GOG Galaxy's own file: the Settings row's state, and
// "Bring in hours from GOG Galaxy" (re-runnable; reads a copy, nothing online)
export const getGalaxyHours = () => json("GET", "/api/playtime/galaxy");
export const importGalaxyHours = () => json("POST", "/api/playtime/galaxy");
export const getSettings = () => json("GET", "/api/settings");

// ---- settings writes: only what changed, one at a time ---------------------
//
// PUT /api/settings merges what it is sent into settings.json as it is NOW
// (config.apply_patch: a group merges key by key, a list / map / value
// replaces, `null` puts one setting back to its default). So a writer sends
// ONLY the keys it changed. Every screen used to send a whole `display` it had
// read earlier and the last write won: resize the sidebar, tick a box in
// Settings, and the box's write put the old width back (FE-4).
//
// One queue for the whole window, so writes reach the server in the order
// they were made. A FUNCTION instead of an object is called with the settings
// as they are when its turn comes and returns the patch (or null for "nothing
// to do") — that is how a LIST, which can only be replaced whole, gets one
// entry added without a stale copy of the rest. A failed write rejects its own
// promise and never stops the next one.
let settingsQueue = Promise.resolve();

export function patchSettings(patch) {
  const run = settingsQueue.then(async () => {
    const body = typeof patch === "function" ? await patch(await getSettings()) : patch;
    return body ? json("PUT", "/api/settings", body) : null;
  });
  settingsQueue = run.catch(() => {});
  return run;
}

/** Change some `display` settings — only the ones given. A function gets the
 *  current `display` (and the whole settings) and returns the patch. */
export const saveDisplay = (patch) => patchSettings(typeof patch === "function"
  ? async (s) => {
    const p = await patch(s.display ?? {}, s);
    return p ? { display: p } : null;
  }
  : { display: patch });
// What orbit ships with — asked for, never remembered, so "put it back how it
// was" cannot drift from the schema the way a second copy in JS would.
/** Whose prices orbit shows: {country, currency, following, windows, choices…}. */
export const getRegion = () => json("GET", "/api/region");
/** Is this PC a gaming handheld? {device, setting, handheld} (app/handheld.py). */
export const getHandheld = () => json("GET", "/api/handheld");
// {present, percent, charging} — present false on a PC without one (app/battery.py)
export const getBattery = () => json("GET", "/api/battery");
/** Ask ITAD for every wishlist row's price now (a no-op without an ITAD key). */
export const checkWishlistPrices = () => json("POST", "/api/wishlist/check-prices");
export const getSettingsDefaults = () => json("GET", "/api/settings/defaults");
export const metadataStatus = () => json("GET", "/api/metadata/status");
export const metadataQueue = () => json("GET", "/api/metadata/queue");
export const metadataRefresh = (body = {}) => json("POST", "/api/metadata/refresh", body);
export const controllerRefresh = () => json("POST", "/api/metadata/controller-refresh");
export const benchedGames = () => json("GET", "/api/metadata/benched");
export const retryBenched = (body = {}) => json("POST", "/api/metadata/benched/retry", body);
export const metadataSearch = (q) => json("GET", `/api/metadata/search?q=${encodeURIComponent(q)}`);
export const matchGame = (id, igdbId) => json("POST", `/api/games/${id}/match`, { igdb_id: igdbId });
export const addManualGame = (body) => json("POST", "/api/games/manual", body);
export const deleteGame = (id) => json("DELETE", `/api/games/${id}`);
export const getWishlist = () => json("GET", "/api/wishlist");
export const wishlistGame = (id) => json("GET", `/api/wishlist/${id}/game`);
export const addWishlistItem = (b) => json("POST", "/api/wishlist", b);
export const patchWishlistItem = (id, b) => json("PATCH", `/api/wishlist/${id}`, b);
export const deleteWishlistItem = (id) => json("DELETE", `/api/wishlist/${id}`);
export const getCaptures = (id) => json("GET", `/api/games/${id}/captures`);
export const getJournal = (id) => json("GET", `/api/games/${id}/journal`);
export const addJournalEntry = (id, b) => json("POST", `/api/games/${id}/journal`, b);
export const deleteJournalEntry = (id, eid) => json("DELETE", `/api/games/${id}/journal/${eid}`);
export const rematchWishlistPrice = (id) =>
  json("POST", `/api/wishlist/${id}/rematch`);
export const getWishlistDrops = () => json("GET", "/api/wishlist/drops");
export const ackWishlistDrop = (id) => json("POST", "/api/wishlist/drops/ack", { id });
export const importWishlists = () => json("POST", "/api/wishlist/import");
export const getNotices = () => json("GET", "/api/notices");
export const getNoticesHistory = () => json("GET", "/api/notices/history");
export const ackAllNotices = () => json("POST", "/api/notices/ack-all");
export const notifyNative = (title, body) =>
  json("POST", "/api/notify/native", { title, body });
export const getDlcDeals = () => json("GET", "/api/store/dlc-deals");
export const getDlcPrices = (names) => json("GET", "/api/store/dlc-prices?"
  + names.map((n) => `n=${encodeURIComponent(n ?? "")}`).join("&"));
export const getWishlistGamepass = () => json("GET", "/api/wishlist/gamepass");
export const getWishlistDemos = () => json("GET", "/api/wishlist/demos");
export const getWishlistPriceHistory = () =>
  json("GET", "/api/wishlist/price-history");
export const getPcgw = (id) => json("GET", `/api/games/${id}/pcgw`);
export const getSaveCandidates = (id) =>
  json("GET", `/api/games/${id}/save-candidates`);
// `name` is what the page showed for that slot: the server re-globs the
// folder, so a screenshot landing meanwhile shifts every index by one and
// "delete this file" used to delete its neighbour.
export const hideCapture = (id, i, name) =>
  json("POST", `/api/games/${id}/captures/hide`, { i, name });
export const deleteCapture = (id, i, name) =>
  json("POST", `/api/games/${id}/captures/delete`, { i, name });
export const createShortcut = (id, where, path = null) =>
  json("POST", `/api/games/${id}/shortcut`,
    path ? { where, path } : { where });
// orbit's own updates from GitHub (app/updater.py). GET never goes online;
// check asks GitHub once; install starts "Restart and update".
export const getUpdate = () => json("GET", "/api/update");
export const checkUpdate = () => json("POST", "/api/update/check");
export const installUpdate = () => json("POST", "/api/update/install");
export const getAutostart = () => json("GET", "/api/autostart");
export const setAutostart = (b) => json("POST", "/api/autostart", b);
export const getNowPlaying = () => json("GET", "/api/now-playing");
// couch mode's ☰ power lines (app/power.py): is a game still running, and
// sleep | restart | shutdown — refused while one is
export const getPower = () => json("GET", "/api/power");
export const powerAction = (action) => json("POST", "/api/power", { action });
// Settings → Automation → Couch mode: this PC's screens and sound outputs by
// name, right now (app/couch_devices.py)
export const getCouchDevices = () => json("GET", "/api/couch/devices");
// the game that ended while the window was let go — answered once
export const getJustEnded = () => json("POST", "/api/window/just-ended");
export const endNowPlaying = () => json("POST", "/api/now-playing/end");
export const getGameNews = (id) => json("GET", `/api/games/${id}/news`);
export const setCaptureBackground = (id, i, name) =>
  json("POST", `/api/games/${id}/captures/set-background`, { i, name });
export const getStudios = () => json("GET", "/api/studios");
export const unfollowStudio = (id) => json("DELETE", `/api/studios/${id}`);
export const getStudiosUpcoming = () => json("GET", "/api/studios/upcoming");
export const getStudioGames = (id) => json("GET", `/api/studios/${id}/games`);
export const resolveStudio = (name) =>
  json("GET", `/api/studios/resolve?name=${encodeURIComponent(name)}`);
export const ackNotice = (id) => json("POST", "/api/notices/ack", { id });
export const openExternal = (url) => json("POST", "/api/open-url", { url });
// The API key assistant's ear: `since` null takes a baseline (nothing is
// read); after that, a key-shaped word copied since, or null (key-assistant.js)
export const clipboardKey = (since = null) => json("POST", "/api/clipboard/key", { since });
export const pickFile = (kind) =>
  json("POST", kind ? `/api/dialog/pick-file?kind=${kind}` : "/api/dialog/pick-file");
export const exportBackup = (body = {}) => json("POST", "/api/backup/export", body);
// what has changed since the newest zip in the backup folder (counts only —
// the sentence is backup-diff-derive.js)
export const backupStatus = () => json("GET", "/api/backup/status");
export const importBackup = (body) => json("POST", "/api/backup/import", body);
export const artOptions = (id, kind) => json("GET", `/api/games/${id}/art-options?kind=${kind}`);
export const applyArt = (id, kind, url) => json("POST", `/api/games/${id}/art`, { kind, url });
// a picture for ONE place (hero / home / card …): the server downloads it into
// media/ and records the local path — never the artwork site's URL (V2-02)
export const applyArtSurface = (id, surface, url) =>
  json("POST", `/api/games/${id}/art-surface`, { surface, url });
// which part of ONE picture shows: a point in percent, or null for
// "automatic" again. Answers the game row (`art_focus` is on it).
export const setArtFocus = (id, path, point) => json("PUT", `/api/games/${id}/focus`,
  point ? { path, x: point[0], y: point[1] } : { path, x: null });
// one-time: per-place choices saved as a remote URL → files on disk
export const localizeGameArt = () => json("POST", "/api/art/localize");
export const resetInfo = (id) => json("POST", `/api/games/${id}/reset-info`);
export const wishlistArtOptions = (id) => json("GET", `/api/wishlist/${id}/art-options`);
export const applyWishlistArt = (id, url) => json("POST", `/api/wishlist/${id}/art`, { url });
export const getStats = () => json("GET", "/api/stats");
// Your year as one tall PNG. The BODY is stats-derive.js' yearStory() — the
// server paints the user's own artwork into it and answers with where it saved the
// file; `YEAR_IMAGE_SRC` is that file, for the preview.
export const makeYearImage = (story) =>
  json("POST", "/api/stats/year-image", story);
export const revealYearImage = () =>
  json("POST", "/api/stats/year-image/reveal");
export const YEAR_IMAGE_SRC = "/api/stats/year-image";

// the user's art on the desktop (app/wallpaper.py). `getWallpaperScreens(id)` also
// says how that game's picture would sit on each screen and across them.
export const getWallpaperScreens = (gameId) =>
  json("GET", `/api/wallpaper/screens${gameId != null ? `?game=${gameId}` : ""}`);
export const setWallpaper = (gameId, target) =>
  json("POST", "/api/wallpaper", { game_id: gameId, target });
export const undoWallpaper = () => json("POST", "/api/wallpaper/undo");
// rotation + following play (app/wallpaper_auto.py); the switches themselves
// are `settings.wallpaper`, written through patchSettings like any other
export const getWallpaperAuto = () => json("GET", "/api/wallpaper/auto");
export const nextWallpaper = () => json("POST", "/api/wallpaper/auto/next");
// the Wallpaper room's wall: [{id, path}] for every game with a picture on this PC
export const getWallpaperWall = () => json("GET", "/api/wallpaper/wall");
export const getDeals = () => json("GET", "/api/deals");
export const getStoreNews = () => json("GET", "/api/store/news");
export const getStoreFree = () => json("GET", "/api/store/free");
export const getStoreUpcoming = () => json("GET", "/api/store/upcoming");
export const getStoreOnsale = (start = 0) => json("GET", `/api/store/onsale?start=${start}`);
export const getStoreCheap = (start = 0, max = 5) => json("GET", `/api/store/cheap?start=${start}&max=${max}`);
export const getEpicDeals = () => json("GET", "/api/store/epic-deals");
export const getStorePrices = (appids) => json("POST", "/api/store/prices", { appids });
export const getCollections = () => json("GET", "/api/collections");
// keyspec is one or more keys, e.g. "franchise:10" or "franchise:10~franchise:20"
export const getCollection = (keyspec) => json("GET", `/api/collections/${keyspec}`);
export const getCollectionMore = (keyspec) =>
  json("GET", `/api/collections/${keyspec}/more`);
export const getStoreExtras = (id) => json("GET", `/api/games/${id}/store-extras`);
export const getDlc = (id) => json("GET", `/api/games/${id}/dlc`);
// the mods the user switched on, read from the game's own list (app/mods.py)
export const getGameMods = (id) => json("GET", `/api/games/${id}/mods`);
// the picture each save keeps, newest first (app/save_pictures.py)
export const getGameSaves = (id) => json("GET", `/api/games/${id}/saves`);
export const getConnections = () => json("GET", "/api/connections");
export const connectAccount = (id, creds) =>
  json("POST", `/api/connections/${id}/connect`, creds);
export const loginAccount = (id) => json("POST", `/api/connections/${id}/login`);
export const loginWindow = (id) => json("POST", `/api/connections/${id}/login-window`);
export const completeLogin = (id, redirect_url) =>
  json("POST", `/api/connections/${id}/login-complete`, { redirect_url });
export const syncAccount = (id) => json("POST", `/api/connections/${id}/sync`);
export const syncAllAccounts = () => json("POST", "/api/connections/sync-all");
export const disconnectAccount = (id) => json("DELETE", `/api/connections/${id}`);
export const installGame = (id) => json("POST", `/api/games/${id}/install`);
export const getFolders = () => json("GET", "/api/folders");
export const addFolder = (b) => json("POST", "/api/folders", b);
export const renameFolder = (id, name) =>
  json("PATCH", `/api/folders/${encodeURIComponent(id)}`, { name });
export const removeFolder = (id) =>
  json("DELETE", `/api/folders/${encodeURIComponent(id)}`);
export const scanFolders = (id) =>
  json("POST", id ? `/api/folders/scan?id=${encodeURIComponent(id)}`
                  : "/api/folders/scan");
export const confirmFolderGames = (games) =>
  json("POST", "/api/folders/confirm", { games });
export const moveFolderGame = (gameId, candidate) =>
  json("POST", "/api/folders/move", { game_id: gameId, candidate });
export const pickFolder = () => json("POST", "/api/dialog/pick-folder");
export const getTags = () => json("GET", "/api/tags");
export const createTag = (name, color) => json("POST", "/api/tags", { name, color });
export const getGameTags = (id) => json("GET", `/api/games/${id}/tags`);
export const setGameTags = (id, tagIds) =>
  json("PUT", `/api/games/${id}/tags`, { tag_ids: tagIds });
// rename/delete for the three list kinds — the routes existed from day one
// but nothing ever called them ("Your lists" in Settings)
export const renameTag = (id, name) =>
  json("PATCH", `/api/tags/${id}`, { name });
export const deleteTag = (id) => json("DELETE", `/api/tags/${id}`);
export const renameView = (id, name) =>
  json("PATCH", `/api/views/${id}`, { name });
export const deleteView = (id) => json("DELETE", `/api/views/${id}`);
// the order this one collection opens in (0027) — "" clears it back to default
export const setUserCollectionSort = (id, sort) =>
  json("PATCH", `/api/user-collections/${id}`, { sort });
export const renameUserCollection = (id, name) =>
  json("PATCH", `/api/user-collections/${id}`, { name });
export const deleteUserCollection = (id) =>
  json("DELETE", `/api/user-collections/${id}`);
export const getViews = () => json("GET", "/api/views");
export const createView = (name, filter, sort) =>
  json("POST", "/api/views", { name, filter, sort });
export const getUserCollections = () => json("GET", "/api/user-collections");
export const getUserCollection = (id) => json("GET", `/api/user-collections/${id}`);
export const createUserCollection = (name) =>
  json("POST", "/api/user-collections", { name });
export const updateUserCollectionGames = (id, gameIds, op = "add") =>
  json("POST", `/api/user-collections/${id}/games`, { game_ids: gameIds, op });
export const unlaunchableGames = () => json("GET", "/api/games/unlaunchable");
export const keepGame = (id) => json("POST", `/api/games/${id}/keep`);
export const bulkGames = (gameIds, op, value) =>
  json("POST", "/api/games/bulk", { game_ids: gameIds, op, value });
export const relinkGame = (id, exePath) =>
  json("POST", `/api/games/${id}/relink`, { exe_path: exePath });
export const openGameFolder = (id) => json("POST", `/api/games/${id}/open-folder`);
// via "launcher" (Steam/Epic's own uninstall) or "apps" (Windows' Installed apps)
export const uninstallGame = (id, via = "launcher") =>
  json("POST", `/api/games/${id}/uninstall`, { via });
// "Repair files…": Steam validates, GOG Galaxy opens on the game (repair.js)
export const repairGame = (id) => json("POST", `/api/games/${id}/repair`, {});
export const getHltb = (id) => json("GET", `/api/games/${id}/hltb`);
// "Update waiting": {waiting, bytes} from Steam's own content log, or
// {} — and the chip's hand-off to Steam's downloads page
export const getSteamUpdate = (id) => json("GET", `/api/games/${id}/steam-update`);
export const openSteamDownloads = () => json("POST", "/api/steam/downloads", {});
// the "Free up space" page: installs with measured sizes, and the walk that fills
// in the missing ones (it used to be a raw fetch with no res.ok check — V2-12)
export const getStorage = () => json("GET", "/api/storage");
export const measureStorage = () => json("POST", "/api/storage/measure");
export const getAchievements = (id) => json("GET", `/api/games/${id}/achievements`);
export const setManualAchievement = (id, apiName, unlocked) =>
  json("POST", `/api/games/${id}/achievements/${encodeURIComponent(apiName)}`,
       { unlocked });
export const getOrbitAchievements = () => json("GET", "/api/achievements/orbit");
export const achievementsSummary = () => json("GET", "/api/achievements/summary");
export const getGamepassCatalog = () => json("GET", "/api/catalog/gamepass");
export const toggleFullscreen = (on) =>
  json("POST", "/api/window/fullscreen", { on });
export const getSaveBackup = (id) => json("GET", `/api/games/${id}/save-backup`);
export const setSaveBackup = (id, save_path) =>
  json("PUT", `/api/games/${id}/save-backup`, { save_path });
export const removeSaveBackup = (id) => json("DELETE", `/api/games/${id}/save-backup`);
export const runSaveBackup = (id) => json("POST", `/api/games/${id}/save-backup/run`);
export const restoreSaveBackup = (id, snapshot) =>
  json("POST", `/api/games/${id}/save-backup/restore`, { snapshot });
